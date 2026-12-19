import array
import wave

from fm1desk.waveform import PeakTrail, channel_peaks, wav_columns


def stereo(left, right):
    return array.array("h", [s for pair in zip(left, right) for s in pair]).tobytes()


def test_channel_peaks_per_channel():
    assert channel_peaks(stereo([0, 16384, -100], [-32767, 5, 0]), 2) == [16384 / 32767, 1.0]
    assert channel_peaks(b"", 2) == [0.0, 0.0]


def test_peak_trail_columns_across_chunks():
    trail = PeakTrail(channels=2, frames_per_column=4)
    audio = stereo([0, 0, 0, 32767, 0, 0, 0, 0, 1000], [0] * 9)  # 9 frames: 2 whole columns
    for i in range(0, len(audio), 5):
        trail.add(audio[i:i + 5])
    assert trail.columns == [1.0, 0.0]


def test_wav_columns(tmp_path):
    path = tmp_path / "t.wav"
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(48000)
        w.writeframes(stereo([0] * 24000 + [16384] * 24000, [0] * 48000))
    columns, seconds = wav_columns(path, columns=10)
    assert seconds == 1.0
    assert len(columns) == 10
    assert columns[0] == 0.0 and columns[-1] == 16384 / 32767
