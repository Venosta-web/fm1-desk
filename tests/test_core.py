import array
import math
import wave
from datetime import datetime

from fm1desk.synth import SynthSource, find_synth
from fm1desk.takes import Take, peak_dbfs, take_filename

FELUCCA = {
    "name": "alsa_input.usb-H__gelton_Instruments_Felucca-00.analog-stereo",
    "sample_specification": "s16le 2ch 48000Hz",
}


def test_finds_felucca_among_other_inputs():
    sources = [
        {"name": "alsa_output.usb-Felucca-00.analog-stereo.monitor", "sample_specification": "s16le 2ch 48000Hz"},
        {"name": "alsa_input.usb-Yamaha_UR22mkII-00.pro-input-0", "sample_specification": "s32le 2ch 48000Hz"},
        FELUCCA,
    ]
    assert find_synth(sources) == SynthSource(FELUCCA["name"], 48000, 2)


def test_finds_hortator_fork():
    src = {"name": "alsa_input.usb-Hortator-00.analog-stereo", "sample_specification": "s16le 2ch 44100Hz"}
    assert find_synth([src]) == SynthSource(src["name"], 44100, 2)


def test_no_synth():
    assert find_synth([{"name": "alsa_input.pci-0000_00_1f.3.analog-stereo",
                        "sample_specification": "s16le 2ch 48000Hz"}]) is None


def test_peak_dbfs():
    assert peak_dbfs(b"") == -math.inf
    assert peak_dbfs(bytes(8)) == -math.inf
    assert peak_dbfs(array.array("h", [0, 32767]).tobytes()) == 0
    assert math.isclose(peak_dbfs(array.array("h", [16384, -100]).tobytes()), -6.02, abs_tol=0.01)


def test_take_filename():
    assert take_filename(datetime(2026, 12, 19, 19, 30, 5)) == "fm1-2026-12-19_19-30-05.wav"


def test_take_writes_whole_frames_across_odd_chunks(tmp_path):
    started = datetime(2026, 12, 19, 19, 30, 5)
    take = Take(tmp_path, 48000, 2, started)
    audio = array.array("h", range(400)).tobytes()  # 100 stereo frames
    for i in range(0, len(audio), 7):  # chunks that split frames
        take.write(audio[i:i + 7])
    path = take.close()
    with wave.open(str(path)) as wav:
        assert (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) == (48000, 2, 2)
        assert wav.readframes(wav.getnframes()) == audio


def test_take_never_overwrites(tmp_path):
    started = datetime(2026, 12, 19, 19, 30, 5)
    first = Take(tmp_path, 48000, 2, started).close()
    second = Take(tmp_path, 48000, 2, started).close()
    assert first != second and second.name == "fm1-2026-12-19_19-30-05-2.wav"


def test_list_takes_newest_first_with_lengths(tmp_path):
    import os
    from fm1desk.takes import list_takes
    old = Take(tmp_path, 48000, 2, datetime(2026, 12, 19, 10, 0, 0))
    old.write(bytes(4 * 48000))  # one second
    old_path = old.close()
    os.utime(old_path, (1, 1))
    new_path = Take(tmp_path, 48000, 2, datetime(2026, 12, 19, 11, 0, 0)).close()
    (tmp_path / "broken.wav").write_bytes(b"not audio")
    takes = list_takes(tmp_path)
    assert [t.path for t in takes] == [new_path, old_path]
    assert takes[1].seconds == 1.0
    assert list_takes(tmp_path, skip=new_path)[0].path == old_path
    assert list_takes(tmp_path / "missing") == []


def test_rename_take(tmp_path):
    import pytest
    from fm1desk.takes import RenameError, rename_take
    first = Take(tmp_path, 48000, 2, datetime(2026, 12, 19, 10, 0, 0)).close()
    other = Take(tmp_path, 48000, 2, datetime(2026, 12, 19, 11, 0, 0)).close()
    renamed = rename_take(first, "  bass line.wav ")
    assert renamed == tmp_path / "bass line.wav" and renamed.exists() and not first.exists()
    assert rename_take(renamed, "bass line") == renamed
    for bad in ("", "a/b", ".."):
        with pytest.raises(RenameError):
            rename_take(renamed, bad)
    with pytest.raises(RenameError):
        rename_take(renamed, other.stem)
    assert renamed.exists() and other.exists()
