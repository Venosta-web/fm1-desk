import array
import wave

import pytest

from fm1desk.loop import LoopFrames
from fm1desk.takes import Section, Take


@pytest.mark.parametrize("rate,channels", [(44100, 1), (48000, 2)])
def test_loop_joins_passes_on_exact_frame_boundaries(tmp_path, rate, channels):
    take = Take(tmp_path, rate, channels)
    audio = array.array("h", range(500 * channels)).tobytes()
    take.write(audio)
    path = take.close()
    with wave.open(str(path)) as wav:
        frames = LoopFrames(wav, Section(19 / rate, 126 / rate), 0)
        data = b"".join(frames.read(count) for count in (23, 84, 1, 2048, 41))
        cycle = audio[19 * 2 * channels:126 * 2 * channels]
        assert data == (cycle * 21)[:len(data)]
        assert frames.position(2197) == 19 / rate
        assert frames.position(2197 - 107) == 19 / rate
        assert frames.position(2197 - 109) == 21 / rate


def test_resume_seek_and_move_markers_including_the_last_frame(tmp_path):
    take = Take(tmp_path, 1000, 1)
    take.write(array.array("h", range(1000)).tobytes())
    path = take.close()
    with wave.open(str(path)) as wav:
        frames = LoopFrames(wav, Section(.2, .5), .498)
        assert array.array("h", frames.read(4)).tolist() == [498, 499, 200, 201]
        frames.seek(.45)
        assert frames.position(0) == .45
        frames.seek(.5)
        assert frames.position(0) == .2
        frames.set_section(Section(.999, 1))
        assert frames.read(4096) == array.array("h", [999] * 4096).tobytes()
        assert frames.position(0) == .999


def test_invalid_and_truncated_sections_fail_instead_of_spinning(tmp_path):
    take = Take(tmp_path, 48000, 2)
    take.write(bytes(48000 * 4))
    path = take.close()
    path.write_bytes(path.read_bytes()[:-100])
    with wave.open(str(path)) as wav:
        with pytest.raises(ValueError):
            LoopFrames(wav, Section(0, .000001), 0)
        frames = LoopFrames(wav, Section(.5, 1), 0)
        with pytest.raises(ValueError, match="ended"):
            frames.read(30000)
