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


def wav_columns(path: Path, columns: int | None = None) -> tuple[list[float], float]:
    """Keep enough peaks for zooming into a long Take, or request a fixed column count."""
    with wave.open(str(path)) as wav:
        if wav.getsampwidth() != 2:
            raise ValueError("only 16-bit WAV files are drawn")
        frames = wav.getnframes()
        channels = wav.getnchannels()
        seconds = frames / wav.getframerate()
        if frames == 0:
            return [], seconds
        if columns is None:
            columns = max(1600, math.ceil(seconds * 100))
        per_column = max(1, math.ceil(frames / columns))
        peaks = []
        while chunk := wav.readframes(per_column):
            peaks.append(_peak(array.array("h", chunk)))
    return peaks, seconds


def beat_ticks(start: float, span: float, width: int, bpm: float):
    """Visible 4/4 grid lines as (seconds, downbeat, optional bar.beat label)."""
    beat = 60 / bpm
    pixels = width * beat / span
    step = 1 if pixels >= 10 else 4
    while step * pixels < 10:
        step *= 2
    label_step = 1 if pixels >= 52 else 4
    while label_step * pixels < 52:
        label_step *= 2
    first = math.ceil(start / (beat * step) - 1e-9) * step
    last = math.floor((start + span) / beat + 1e-9)
    for i in range(first, last + 1, step):
        label = f"{i // 4 + 1}.{i % 4 + 1}" if i % label_step == 0 else ""
        yield i * beat, i % 4 == 0, label


def time_ticks(start: float, span: float, width: int):
    """Space time labels at whole multiples of 1, 2 or 5 in the current decade."""
    desired = max(1, 82 * span * 1000 / width)
    unit = 10 ** math.floor(math.log10(desired))
    step = next(n * unit for n in (1, 2, 5, 10) if n * unit >= desired)
    first = math.ceil(start * 1000 / step)
    for i in range(first, math.ceil((start + span) * 1000 / step)):
        t = i * step / 1000
        label = time_text(t)
        if step >= 1000:
            label = label.split(".")[0]
        yield t, label


def time_text(seconds: float) -> str:
    minutes, millis = divmod(round(seconds * 1000), 60000)
    return f"{minutes}:{millis // 1000:02d}.{millis % 1000:03d}"
