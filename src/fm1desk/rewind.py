"""The Rewind: the last minutes of Synth audio and Synth MIDI, kept on disk all the time.

The Rewind is a folder of short segments. Audio segments are raw 16-bit frames named
`a-<start µs>-<rate>-<channels>.raw`; within one run (the Synth plugged in, the app open) each
segment starts where the last one ended, counted in frames, so a run has no seams. MIDI segments
are text files `m-<start µs>.txt` of `<µs> <hex>` lines. Segments older than the window are
deleted. Keep puts the window back together as a Take, with silence where the Rewind has gaps.
"""

from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

from .takes import SAMPLE_WIDTH, Take

SEGMENT_SECONDS = 30
DEFAULT_MINUTES = 15
WINDOW_CHOICES = (5, 15, 30, 60)
GAP_SECONDS = 0.05  # a jump between segments shorter than this is clock jitter, not a gap
READ_BYTES = 1 << 20

_AUDIO = re.compile(r"^a-(\d+)-(\d+)-(\d+)\.raw$")
_MIDI = re.compile(r"^m-(\d+)\.txt$")


def rewind_folder() -> Path:
    cache = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(cache) / "fm1-desk" / "rewind"


@dataclass
class AudioSegment:
    path: Path
    start: float
    rate: int
    channels: int
    size: int = 0

    @property
    def frame(self) -> int:
        return self.channels * SAMPLE_WIDTH

    @property
    def end(self) -> float:
        return self.start + self.size // self.frame / self.rate


@dataclass
class MidiSegment:
    path: Path
    start: float


@dataclass(frozen=True)
class KeepPlan:
    """What Keep will put together, fixed on the UI thread so writing can go on meanwhile."""

    start: float  # the Take's first moment: the window's start, or the oldest audio after it
    end: float
    audio: tuple[tuple[Path, float, int], ...]  # (path, start, bytes to read)
    midi: tuple[Path, ...]
    rate: int
    channels: int


@dataclass
class Rewind:
    folder: Path
    window: float = DEFAULT_MINUTES * 60
    audio: list[AudioSegment] = field(default_factory=list)
    midi: list[MidiSegment] = field(default_factory=list)

    def __post_init__(self) -> None:
        self._file = None  # the audio segment being written
        self._run: tuple[int, int] | None = None  # (rate, channels) of the current run
        self._anchor = 0.0  # when the run's first frame was captured
        self._run_frames = 0
        self._pending = b""
        self._midi_file = None
        self._scan()

    # What is on disk -----------------------------------------------------------------

    def _scan(self) -> None:
        self.audio, self.midi = [], []
        if not self.folder.is_dir():
            return
        for path in self.folder.iterdir():
            if m := _AUDIO.match(path.name):
                try:
                    size = path.stat().st_size
                except OSError:
                    continue
                self.audio.append(AudioSegment(path, int(m[1]) / 1e6, int(m[2]), int(m[3]), size))
            elif m := _MIDI.match(path.name):
                self.midi.append(MidiSegment(path, int(m[1]) / 1e6))
        self.audio.sort(key=lambda s: s.start)
        self.midi.sort(key=lambda s: s.start)

    def held(self, now: float | None = None) -> float:
        """How much clock time Keep would save now: 0 when the Rewind holds no audio."""
        now = time.time() if now is None else now
        window_start = now - self.window
        starts = [s.start for s in self.audio if s.end > window_start and s.size]
        return now - max(window_start, min(starts)) if starts else 0.0

    # Writing --------------------------------------------------------------------------

    def write_audio(self, chunk: bytes, rate: int, channels: int, now: float | None = None) -> None:
        """Synth audio as it arrives. Raises OSError when the disk refuses it."""
        now = time.time() if now is None else now
        frame = channels * SAMPLE_WIDTH
        if self._run != (rate, channels):
            self.end_run()
            self._run = (rate, channels)
            self._anchor = now - len(chunk) // frame / rate
            self._run_frames = 0
        data = self._pending + chunk
        whole = len(data) - len(data) % frame
        self._pending = data[whole:]
        data = data[:whole]
        per_segment = SEGMENT_SECONDS * rate * frame
        while data:
            if self._file is None:
                self._open_segment(rate, channels)
            current = self.audio[-1]
            room = per_segment - current.size
            part, data = data[:room], data[room:]
            self._file.write(part)
            current.size += len(part)
            self._run_frames += len(part) // frame
            if current.size >= per_segment:
                self._file.close()
                self._file = None
                self.prune(now)

    def _open_segment(self, rate: int, channels: int) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        start = self._anchor + self._run_frames / rate
        path = self.folder / f"a-{round(start * 1e6)}-{rate}-{channels}.raw"
        self._file = open(path, "ab", buffering=0)  # each chunk reaches the disk cache at once
        self.audio.append(AudioSegment(path, start, rate, channels, path.stat().st_size))

    def end_run(self) -> None:
        """The audio stopped (unplugged, app closing): the next audio starts a new run."""
        if self._file is not None:
            try:
                self._file.close()
            except OSError:
                pass
        self._file = None
        self._run = None
        self._pending = b""

    def write_midi(self, when: float, message: bytes) -> None:
        if self._midi_file is None or when >= self.midi[-1].start + SEGMENT_SECONDS:
            if self._midi_file is not None:
                self._midi_file.close()
            self.folder.mkdir(parents=True, exist_ok=True)
            path = self.folder / f"m-{round(when * 1e6)}.txt"
            self._midi_file = open(path, "a", buffering=1)
            self.midi.append(MidiSegment(path, when))
        self._midi_file.write(f"{round(when * 1e6)} {message.hex()}\n")

    def close(self) -> None:
        self.end_run()
        if self._midi_file is not None:
            try:
                self._midi_file.close()
            except OSError:
                pass
            self._midi_file = None

    # Forgetting -----------------------------------------------------------------------

    def set_window(self, seconds: float) -> None:
        self.window = seconds
        self.prune()

    def prune(self, now: float | None = None) -> None:
        """Delete segments that ended before the window."""
        now = time.time() if now is None else now
        oldest = now - self.window
        keep_audio = []
        for seg in self.audio:
            if seg.end < oldest and not self._writing(seg.path):
                seg.path.unlink(missing_ok=True)
            else:
                keep_audio.append(seg)
        self.audio = keep_audio
        keep_midi = []
        for i, seg in enumerate(self.midi):
            last = i == len(self.midi) - 1
            if seg.start + SEGMENT_SECONDS < oldest and not (last and self._midi_file is not None):
                seg.path.unlink(missing_ok=True)
            else:
                keep_midi.append(seg)
        self.midi = keep_midi

    def _writing(self, path: Path) -> bool:
        return self._file is not None and self.audio and self.audio[-1].path == path

    def clear(self) -> None:
        """Forget everything (the Rewind was turned off)."""
        self.close()
        for seg in [*self.audio, *self.midi]:
            seg.path.unlink(missing_ok=True)
        self.audio, self.midi = [], []

    # Keep -------------------------------------------------------------------------------

    def plan_keep(self, now: float | None = None) -> KeepPlan | None:
        now = time.time() if now is None else now
        window_start = now - self.window
        live = [s for s in self.audio if s.end > window_start and s.size]
        if not live:
            return None
        newest = live[-1]
        # A Take has one format: segments recorded at another rate are left out (they become silence).
        same = [s for s in live if (s.rate, s.channels) == (newest.rate, newest.channels)]
        start = max(window_start, same[0].start)
        audio = tuple((s.path, s.start, s.size - s.size % s.frame) for s in same)
        midi = tuple(s.path for s in self.midi if s.start + SEGMENT_SECONDS > start)
        return KeepPlan(start, now, audio, midi, newest.rate, newest.channels)


def keep(plan: KeepPlan, folder: Path) -> Path:
    """Write the planned window as a new Take; safe to run off the UI thread."""
    frame = plan.channels * SAMPLE_WIDTH
    take = Take(folder, plan.rate, plan.channels, plan.start)
    try:
        for path, start, length in plan.audio:
            expected = round((start - plan.start) * plan.rate)  # where this segment belongs, in frames
            skip = 0
            if expected < 0:
                skip = -expected  # starts before the window: keep only its end
            elif expected - take.frames > GAP_SECONDS * plan.rate:
                _silence(take, expected - take.frames, frame)
            offset = skip * frame
            if offset >= length:
                continue
            try:
                with open(path, "rb") as f:
                    f.seek(offset)
                    left = length - offset
                    while left > 0:
                        data = f.read(min(READ_BYTES, left))
                        if not data:
                            break
                        take.write(data)
                        left -= len(data)
            except FileNotFoundError:
                continue  # pruned meanwhile
        for when, message in _read_midi(plan.midi):
            if plan.start <= when <= plan.end:
                take.add_midi(when, message)
    finally:
        path = take.close()
    return path


def _silence(take: Take, frames: int, frame: int) -> None:
    block = bytes(min(frames, READ_BYTES // frame) * frame)
    while frames > 0:
        n = min(frames, len(block) // frame)
        take.write(block[: n * frame])
        frames -= n


def _read_midi(paths: tuple[Path, ...]) -> list[tuple[float, bytes]]:
    events = []
    for path in paths:
        try:
            text = path.read_text()
        except OSError:
            continue
        for line in text.splitlines():
            parts = line.split()
            if len(parts) != 2:
                continue  # half-written line
            try:
                events.append((int(parts[0]) / 1e6, bytes.fromhex(parts[1])))
            except ValueError:
                continue
    return sorted(events, key=lambda e: e[0])
