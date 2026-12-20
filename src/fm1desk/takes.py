"""Takes: recordings of the Synth audio saved as WAV files, with the Synth MIDI beside them as .mid."""

from __future__ import annotations

import array
import math
import os
import subprocess
import tempfile
import time
import wave
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .smf import has_notes, midi_section, write_midi_file

SAMPLE_WIDTH = 2  # 16-bit, the Synth's own format


def takes_folder() -> Path:
    """`<XDG music folder>/FM1`, which is ~/Music/FM1 on most systems."""
    try:
        music = subprocess.run(
            ["xdg-user-dir", "MUSIC"], capture_output=True, text=True, timeout=2
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        music = ""
    base = Path(music) if music and Path(music) != Path.home() else Path.home() / "Music"
    return base / "FM1"


def take_filename(started: datetime) -> str:
    return started.strftime("fm1-%Y-%m-%d_%H-%M-%S.wav")


def peak_dbfs(chunk: bytes) -> float:
    """Loudest sample of a 16-bit chunk in dB below full scale (-inf for silence)."""
    usable = len(chunk) - len(chunk) % SAMPLE_WIDTH
    if usable == 0:
        return -math.inf
    samples = array.array("h", chunk[:usable])
    peak = max(max(samples), -min(samples))
    if peak == 0:
        return -math.inf
    return 20 * math.log10(min(peak, 32767) / 32767)


def midi_path(take: Path) -> Path:
    """Where a Take's Synth MIDI lives: beside its WAV, with the same name."""
    return take.with_suffix(".mid")


class Take:
    """One recording, written to disk as it arrives; its Synth MIDI is written on close.

    `start` is the moment (time.time()) the Take's first frame stands for: the MIDI is placed
    against it.
    """

    def __init__(self, folder: Path, rate: int, channels: int, start: datetime | float | None = None):
        folder.mkdir(parents=True, exist_ok=True)
        if isinstance(start, datetime):
            start = start.timestamp()
        self.start_time = time.time() if start is None else start
        self.path = _unique(folder / take_filename(datetime.fromtimestamp(self.start_time)))
        self._wav = wave.open(str(self.path), "wb")
        self._wav.setnchannels(channels)
        self._wav.setsampwidth(SAMPLE_WIDTH)
        self._wav.setframerate(rate)
        self._frame = channels * SAMPLE_WIDTH
        self._pending = b""
        self.frames = 0
        self.rate = rate
        self._midi: list[tuple[float, bytes]] = []

    def write(self, chunk: bytes) -> None:
        data = self._pending + chunk
        whole = len(data) - len(data) % self._frame
        self._pending = data[whole:]
        if whole:
            self._wav.writeframesraw(data[:whole])
            self.frames += whole // self._frame

    def add_midi(self, when: float, message: bytes) -> None:
        """Synth MIDI (or clock) received at `when` (time.time())."""
        self._midi.append((when - self.start_time, message))

    @property
    def seconds(self) -> float:
        return self.frames / self.rate

    def close(self) -> Path:
        self._wav.close()  # patches the WAV header with the final length
        end = self.seconds
        midi = [(t, m) for t, m in self._midi if 0 <= t <= end]
        if has_notes(midi):
            write_midi_file(midi_path(self.path), midi)
        return self.path


def _unique(path: Path) -> Path:
    def taken(p: Path) -> bool:
        return p.exists() or midi_path(p).exists()

    if not taken(path):
        return path
    n = 2
    while taken(candidate := path.with_stem(f"{path.stem}-{n}")):
        n += 1
    return candidate


@dataclass(frozen=True)
class Section:
    """The two markers on a saved Take, in seconds. The Out frame is excluded."""

    start: float
    end: float

    def __post_init__(self) -> None:
        if not 0 <= self.start < self.end or not math.isfinite(self.end):
            raise ValueError("Set In before Out.")

    @property
    def duration(self) -> float:
        return self.end - self.start

    def frames(self, rate: int, total: int) -> tuple[int, int]:
        """The same half-open frame range for playback, extraction and dragging."""
        first, stop = round(self.start * rate), round(self.end * rate)
        if not first < stop <= total:
            raise ValueError("Choose a section within the Take.")
        return first, stop


def _copy_section(path: Path, section: Section, audio: Path) -> Section:
    """Stream the marked frames into a WAV and return their exact times for MIDI."""
    with wave.open(str(path), "rb") as source:
        rate = source.getframerate()
        first, stop = section.frames(rate, source.getnframes())
        source.setpos(first)
        with wave.open(str(audio), "wb") as out:
            out.setparams(source.getparams())
            out.setnframes(stop - first)
            left = stop - first
            while left:
                count = min(left, 65536)
                chunk = source.readframes(count)
                if len(chunk) != count * source.getsampwidth() * source.getnchannels():
                    raise ValueError("The Take ended before the Out marker.")
                out.writeframesraw(chunk)
                left -= count
    return Section(first / rate, stop / rate)


def drag_section_wav(path: Path, section: Section) -> Path:
    """Make an audio-only drop file. Consumers may open the URL well after the drop."""
    cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    folder = cache / "fm1-desk" / "sections"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    cutoff = time.time() - 7 * 86400
    for old in folder.glob("*-section-????????.wav"):
        try:
            if old.stat().st_mtime < cutoff:
                old.unlink()
        except OSError:
            pass  # A busy cache entry need not prevent another drag.
    with tempfile.NamedTemporaryFile(dir=folder, prefix=f"{path.stem}-section-",
                                     suffix=".wav", delete=False) as temp:
        audio = Path(temp.name)
    try:
        _copy_section(path, section, audio)
    except Exception:
        audio.unlink(missing_ok=True)
        raise
    return audio


def extract_section(path: Path, section: Section, bpm: float) -> Path:
    """Make a new Take without loading the whole recording or exposing a partial WAV."""
    with tempfile.TemporaryDirectory(dir=path.parent, prefix=".fm1-") as work:
        audio = Path(work) / "section.wav"
        bounds = _copy_section(path, section, audio)
        midi = midi_path(path)
        if midi.exists():
            data = midi_section(midi, bounds.start, bounds.end, bpm)
            if data:
                midi_path(audio).write_bytes(data)

        target = _unique(path.with_stem(f"{path.stem}-section"))
        # Publish the completed pair in the same folder. A competing writer cannot be overwritten.
        has_midi = midi_path(audio).exists()
        if has_midi:
            midi_path(target).hardlink_to(midi_path(audio))
        try:
            target.hardlink_to(audio)
        except OSError:
            if has_midi:
                midi_path(target).unlink(missing_ok=True)
            raise
        return target


@dataclass(frozen=True)
class TakeFile:
    """A saved Take as the Takes list shows it."""

    path: Path
    seconds: float
    modified: float
    has_midi: bool = False


def list_takes(folder: Path, skip: Path | None = None) -> list[TakeFile]:
    """Every WAV in the Takes folder, newest first; `skip` leaves out the Take being recorded."""
    if not folder.is_dir():
        return []
    found = []
    for path in folder.glob("*.wav"):
        if skip is not None and path == skip:
            continue
        try:
            with wave.open(str(path)) as wav:
                seconds = wav.getnframes() / wav.getframerate()
            found.append(TakeFile(path, seconds, path.stat().st_mtime, midi_path(path).exists()))
        except (OSError, EOFError, wave.Error):
            continue  # not a readable WAV
    return sorted(found, key=lambda t: t.modified, reverse=True)


class RenameError(Exception):
    pass


def rename_take(path: Path, new_name: str) -> Path:
    """Rename a Take (and its Synth MIDI) in its folder; `new_name` may leave out `.wav`. Never overwrites."""
    name = new_name.strip()
    if name.lower().endswith(".wav"):
        name = name[:-4].rstrip()
    if not name or name in (".", "..") or "/" in name or "\0" in name:
        raise RenameError("Use a name without slashes.")
    target = path.with_name(f"{name}.wav")
    if target == path:
        return path
    if target.exists() or midi_path(target).exists():
        raise RenameError(f"A Take named {target.name} already exists.")
    path.rename(target)
    if midi_path(path).exists():
        midi_path(path).rename(midi_path(target))
    return target
