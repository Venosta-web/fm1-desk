import array
import struct
import wave

from fm1desk.rewind import SEGMENT_SECONDS, Rewind, keep
from fm1desk.smf import midi_file_bytes, tempo_from_clock
from fm1desk.takes import list_takes, midi_path, rename_take

RATE = 100  # tiny rate: one second is 100 frames
CH = 2
T0 = 1_800_000_000.0


def tone(seconds: float, value: int = 1000) -> bytes:
    return array.array("h", [value] * int(seconds * RATE) * CH).tobytes()


def frames_of(path):
    with wave.open(str(path)) as w:
        return array.array("h", w.readframes(w.getnframes()))


def feed(rewind, start, seconds, value=1000, step=1.0):
    """Synth audio arriving in one-second chunks, the way pw-record hands it over."""
    t = start
    while t < start + seconds - 1e-9:
        t += step
        rewind.write_audio(tone(step, value), RATE, CH, now=t)


def test_keep_saves_what_the_rewind_holds_with_silence_for_a_gap(tmp_path):
    rewind = Rewind(tmp_path / "rewind", window=15 * 60)
    feed(rewind, T0, 70, value=1000)  # spans several segments
    rewind.end_run()  # unplugged for 20 s
    feed(rewind, T0 + 90, 10, value=2000)
    assert rewind.held(now=T0 + 100) == 100
    path = keep(rewind.plan_keep(now=T0 + 100), tmp_path / "takes")
    samples = frames_of(path)
    assert len(samples) == 100 * RATE * CH
    assert set(samples[: 70 * RATE * CH]) == {1000}
    assert set(samples[70 * RATE * CH: 90 * RATE * CH]) == {0}
    assert set(samples[90 * RATE * CH:]) == {2000}


def test_keep_starts_at_the_window_and_old_segments_go(tmp_path):
    rewind = Rewind(tmp_path / "rewind", window=60)
    feed(rewind, T0, 200)
    rewind.prune(now=T0 + 200)
    assert all(seg.end >= T0 + 140 for seg in rewind.audio)
    assert rewind.held(now=T0 + 200) == 60
    path = keep(rewind.plan_keep(now=T0 + 200), tmp_path / "takes")
    assert len(frames_of(path)) == 60 * RATE * CH


def test_shorter_window_forgets_the_oldest_part_at_once(tmp_path):
    rewind = Rewind(tmp_path / "rewind", window=15 * 60)
    feed(rewind, T0, 5 * SEGMENT_SECONDS)
    before = len(rewind.audio)
    rewind.window = SEGMENT_SECONDS
    rewind.prune(now=T0 + 5 * SEGMENT_SECONDS)
    assert len(rewind.audio) < before
    assert len(list((tmp_path / "rewind").glob("a-*.raw"))) == len(rewind.audio)


def test_rewind_survives_a_restart(tmp_path):
    first = Rewind(tmp_path / "rewind")
    feed(first, T0, 40)
    first.write_midi(T0 + 10, b"\x90\x3c\x64")
    first.close()
    again = Rewind(tmp_path / "rewind")
    assert again.held(now=T0 + 100) == 100  # the time the app was closed counts too
    path = keep(again.plan_keep(now=T0 + 100), tmp_path / "takes")
    assert len(frames_of(path)) == 40 * RATE * CH  # trailing gap: nothing after the last audio
    assert midi_path(path).exists()


def test_turning_off_deletes_what_the_rewind_held(tmp_path):
    rewind = Rewind(tmp_path / "rewind")
    feed(rewind, T0, 40)
    rewind.write_midi(T0 + 1, b"\x90\x3c\x64")
    rewind.clear()
    assert list((tmp_path / "rewind").iterdir()) == []
    assert rewind.plan_keep(now=T0 + 41) is None
    assert rewind.held(now=T0 + 41) == 0


def test_keep_places_the_synth_midi_against_the_audio(tmp_path):
    rewind = Rewind(tmp_path / "rewind", window=60)
    feed(rewind, T0, 120)
    rewind.write_midi(T0 + 30, b"\x90\x3c\x64")  # before the window: left out
    rewind.write_midi(T0 + 90, b"\x90\x40\x64")
    rewind.write_midi(T0 + 91, b"\x80\x40\x00")
    path = keep(rewind.plan_keep(now=T0 + 120), tmp_path / "takes")
    data = midi_path(path).read_bytes()
    assert b"\x90\x3c\x64" not in data
    # 30 s into the Take at 120 BPM and 480 ticks per beat: 28800 ticks
    assert midi_file_bytes([(30.0, b"\x90\x40\x64"), (31.0, b"\x80\x40\x00")]) == data


def test_takes_without_midi_get_no_midi_file(tmp_path):
    rewind = Rewind(tmp_path / "rewind")
    feed(rewind, T0, 5)
    path = keep(rewind.plan_keep(now=T0 + 5), tmp_path / "takes")
    assert not midi_path(path).exists()
    assert list_takes(tmp_path / "takes")[0].has_midi is False


def test_rename_moves_the_midi_too(tmp_path):
    rewind = Rewind(tmp_path / "rewind")
    feed(rewind, T0, 5)
    rewind.write_midi(T0 + 1, b"\x90\x3c\x64")
    path = keep(rewind.plan_keep(now=T0 + 5), tmp_path / "takes")
    assert list_takes(tmp_path / "takes")[0].has_midi
    new = rename_take(path, "riff")
    assert midi_path(new).exists() and not midi_path(path).exists()


def test_tempo_comes_from_the_synth_clock():
    clock = [i * 60 / (128 * 24) for i in range(200)]
    assert tempo_from_clock(clock) == 128
    assert tempo_from_clock(clock[:10]) is None
    data = midi_file_bytes([(t, b"\xf8") for t in clock] + [(0.5, b"\x90\x3c\x64")])
    assert b"\xf8" not in data[22:]  # clock itself is not kept
    tempo = data.index(b"\xff\x51\x03") + 3
    assert int.from_bytes(data[tempo:tempo + 3], "big") == round(60_000_000 / 128)
    assert struct.unpack(">H", data[12:14])[0] == 480
