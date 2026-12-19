"""Standard MIDI Files for a Take's Synth MIDI."""

from __future__ import annotations

import statistics
import struct
from pathlib import Path

from .link import CLOCK

TICKS_PER_BEAT = 480
DEFAULT_BPM = 120.0
CLOCKS_PER_BEAT = 24
MIN_CLOCKS = 2 * CLOCKS_PER_BEAT  # two beats of clock before trusting a tempo


def tempo_from_clock(clock_times: list[float]) -> float | None:
    """The Synth's tempo in BPM from its MIDI clock (24 per beat), or None without enough clock."""
    if len(clock_times) < MIN_CLOCKS:
        return None
    gaps = [b - a for a, b in zip(clock_times, clock_times[1:]) if b > a]
    if not gaps:
        return None
    # Clock can stop and start again; the median ignores those pauses.
    bpm = 60.0 / (statistics.median(gaps) * CLOCKS_PER_BEAT)
    return round(bpm, 2) if 20 <= bpm <= 400 else None


def _varlen(value: int) -> bytes:
    out = [value & 0x7F]
    value >>= 7
    while value:
        out.append(0x80 | (value & 0x7F))
        value >>= 7
    return bytes(reversed(out))


def midi_file_bytes(events: list[tuple[float, bytes]]) -> bytes:
    """A type-0 file from (seconds from the Take's start, message); clock sets the tempo only."""
    clock = sorted(t for t, m in events if m[:1] == bytes([CLOCK]))
    notes = sorted(((t, m) for t, m in events if m[:1] != bytes([CLOCK]) and t >= 0), key=lambda e: e[0])
    bpm = tempo_from_clock(clock) or DEFAULT_BPM
    micros_per_beat = round(60_000_000 / bpm)
    ticks_per_second = TICKS_PER_BEAT * 1_000_000 / micros_per_beat

    track = bytearray()
    track += b"\x00\xFF\x51\x03" + micros_per_beat.to_bytes(3, "big")
    last = 0
    for seconds, message in notes:
        tick = round(seconds * ticks_per_second)
        track += _varlen(max(0, tick - last)) + message
        last = max(last, tick)
    track += b"\x00\xFF\x2F\x00"
    header = b"MThd" + struct.pack(">IHHH", 6, 0, 1, TICKS_PER_BEAT)
    return header + b"MTrk" + struct.pack(">I", len(track)) + bytes(track)


def write_midi_file(path: Path, events: list[tuple[float, bytes]]) -> None:
    path.write_bytes(midi_file_bytes(events))


def has_notes(events: list[tuple[float, bytes]]) -> bool:
    return any(m[:1] != bytes([CLOCK]) for _, m in events)
