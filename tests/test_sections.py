import array
import os
import wave

import mido
import pytest

from fm1desk.smf import midi_file_bytes, saved_bpm
from fm1desk.takes import Section, Take, drag_section_wav, extract_section, list_takes, midi_path
from fm1desk.waveform import beat_ticks, time_ticks


def test_section_copies_exact_stereo_frames_without_replacing_a_take(tmp_path):
    take = Take(tmp_path, 44100, 2)
    frames = array.array("h", range(-16000, 16000)).tobytes() * 6
    take.write(frames)
    source = take.close()
    original = source.read_bytes()
    selection = Section(11 / 44100, 80011 / 44100)
    first = extract_section(source, selection, 120)
    second = extract_section(source, selection, 120)
    assert source.read_bytes() == original
    assert first != second and first.read_bytes() == second.read_bytes()
    assert not midi_path(first).exists()
    with wave.open(str(first)) as wav:
        assert (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) == (44100, 2, 2)
        assert wav.getnframes() == 80000
        assert wav.readframes(80000) == frames[11 * 4:80011 * 4]


def test_drag_wav_uses_only_marked_frames_and_does_not_need_midi(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    take = Take(tmp_path, 44100, 2)
    frames = array.array("h", range(-16000, 16000)).tobytes() * 6
    take.write(frames)
    source = take.close()
    midi_path(source).write_bytes(b"unreadable MIDI")
    marked = Section(11 / 44100, 80011 / 44100)
    audio = drag_section_wav(source, marked)
    assert audio.parent == tmp_path / "cache" / "fm1-desk" / "sections"
    assert [t.path for t in list_takes(tmp_path)] == [source]
    with wave.open(str(audio)) as wav:
        assert wav.getframerate() == 44100 and wav.getnchannels() == 2
        assert wav.readframes(96000) == frames[11 * 4:80011 * 4]
    other = drag_section_wav(source, Section(0, 0.1))
    assert audio != other and audio.exists()
    os.utime(audio, (1, 1))
    with pytest.raises(ValueError):
        drag_section_wav(source, Section(0, 10))
    assert list(other.parent.iterdir()) == [other]  # expired and partial copies removed


def test_midi_section_restores_held_notes_and_releases_at_out(tmp_path):
    take = Take(tmp_path, 48000, 1)
    take.write(bytes(48000 * 2 * 4))
    source = take.close()
    data = midi_file_bytes([
        (0.25, b"\x91\x3c\x50"),  # held at In
        (0.5, b"\xb1\x07\x30"),
        (1.5, b"\x81\x3c\x00"),
        (2.0, b"\x90\x3e\x40"),  # held at Out
        (3.0, b"\x90\x3f\x70"),  # starts at Out, excluded
        (3.5, b"\x80\x3e\x00"),
    ], bpm=96)
    midi_path(source).write_bytes(data)
    assert saved_bpm(midi_path(source)) == 96
    target = extract_section(source, Section(1, 3), 100)
    assert midi_path(source).read_bytes() == data
    assert saved_bpm(midi_path(target)) == 100
    midi = mido.MidiFile(midi_path(target))
    assert midi.length == pytest.approx(2)
    events = [(m.time, bytes(m.bytes())) for m in midi if not m.is_meta]
    assert events == [
        (0, b"\xb1\x07\x30"), (0, b"\x91\x3c\x50"), (0.5, b"\x81\x3c\x00"),
        (0.5, b"\x90\x3e\x40"), (1, b"\x80\x3e\x00"),
    ]


def test_failed_section_leaves_no_partial_files(tmp_path):
    take = Take(tmp_path, 48000, 1)
    take.write(bytes(96000))
    source = take.close()
    assert saved_bpm(midi_path(source)) == 120
    for start, end in [(-1, 1), (0.5, 0.5), (1, 0.1), (0.1, 2), (0, 0.000001)]:
        with pytest.raises(ValueError):
            extract_section(source, Section(start, end), 120)
    source.write_bytes(source.read_bytes()[:-1000])
    with pytest.raises(ValueError, match="ended"):
        extract_section(source, Section(0, 1), 120)
    assert list(tmp_path.iterdir()) == [source]
    assert len(list_takes(tmp_path)) == 1


def test_ruler_keeps_bar_numbers_when_zoomed_or_scrolled():
    ticks = list(beat_ticks(1.25, 2, 800, 120))
    assert ticks == [(1.5, False, "1.4"), (2, True, "2.1"), (2.5, False, "2.2"), (3, False, "2.3")]
    assert list(beat_ticks(2.3, 0.5, 800, 96)) == [(2.5, True, "2.1")]
    assert len(list(beat_ticks(0, 3600, 800, 240))) < 100
    assert list(time_ticks(0, 16, 886))[1] == (2, "0:02")
    assert list(time_ticks(4.01, 0.25, 886))[0] == (4.05, "0:04.050")


def test_midi_ending_at_in_does_not_create_a_phantom_note(tmp_path):
    take = Take(tmp_path, 48000, 1)
    take.write(bytes(96000 * 3))
    source = take.close()
    midi_path(source).write_bytes(midi_file_bytes([
        (0.25, b"\x90\x3c\x60"), (1, b"\x90\x3c\x00"), (2, b"\x90\x3d\x60"),
    ]))
    section = extract_section(source, Section(1, 2), 120)
    assert not midi_path(section).exists()


def test_bad_midi_falls_back_to_default_ruler_and_leaves_no_partial_take(tmp_path):
    take = Take(tmp_path, 48000, 1)
    take.write(bytes(96000))
    source = take.close()
    midi_path(source).write_bytes(b"not midi")
    assert saved_bpm(midi_path(source)) == 120
    with pytest.raises((OSError, EOFError, ValueError)):
        extract_section(source, Section(0, 0.1), 120)
    assert set(tmp_path.iterdir()) == {source, midi_path(source)}
