"""Turning 16-bit audio into the numbers the window draws: channel peaks and waveform columns."""

from __future__ import annotations

import array
import math
import wave
from pathlib import Path

FULL = 32767


def channel_peaks(chunk: bytes, channels: int) -> list[float]:
    """Each channel's loudest sample in a chunk, 0.0..1.0."""
    usable = len(chunk) - len(chunk) % (2 * channels)
    if usable == 0:
        return [0.0] * channels
    samples = array.array("h", chunk[:usable])
    return [_peak(samples[c::channels]) for c in range(channels)]


def _peak(samples: array.array) -> float:
    if not samples:
        return 0.0
    return min(max(max(samples), -min(samples)), FULL) / FULL


def to_db(level: float) -> float:
    return -math.inf if level <= 0 else 20 * math.log10(level)


class PeakTrail:
    """Waveform columns of audio as it arrives: one peak per `frames_per_column` frames."""

    def __init__(self, channels: int, frames_per_column: int):
        self.channels = channels
        self.frames_per_column = frames_per_column
        self.columns: list[float] = []
        self._pending = b""

    def add(self, chunk: bytes) -> None:
        step = self.frames_per_column * self.channels * 2
        data = self._pending + chunk
        whole = len(data) - len(data) % step
        for i in range(0, whole, step):
            self.columns.append(_peak(array.array("h", data[i:i + step])))
        self._pending = data[whole:]


def wav_columns(path: Path, columns: int = 1600) -> tuple[list[float], float]:
    """A WAV file's waveform as `columns` peaks (0..1), and its length in seconds."""
    with wave.open(str(path)) as wav:
        if wav.getsampwidth() != 2:
            raise ValueError("only 16-bit WAV files are drawn")
        frames = wav.getnframes()
        channels = wav.getnchannels()
        seconds = frames / wav.getframerate()
        if frames == 0:
            return [], seconds
        per_column = max(1, math.ceil(frames / columns))
        peaks = []
        while chunk := wav.readframes(per_column):
            peaks.append(_peak(array.array("h", chunk)))
    return peaks, seconds
