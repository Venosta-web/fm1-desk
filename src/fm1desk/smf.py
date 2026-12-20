"""Standard MIDI Files for a Take's Synth MIDI."""

from __future__ import annotations

import statistics
import struct
from pathlib import Path

import mido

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


def midi_file_bytes(events: list[tuple[float, bytes]], *, bpm: float | None = None,
                    duration: float = 0.0) -> bytes:
    """A type-0 file from (seconds from the Take's start, message); clock sets the tempo only."""
    clock = sorted(t for t, m in events if m[:1] == bytes([CLOCK]))
    notes = sorted(((t, m) for t, m in events if m[:1] != bytes([CLOCK]) and t >= 0), key=lambda e: e[0])
    bpm = bpm or tempo_from_clock(clock) or DEFAULT_BPM
    micros_per_beat = round(60_000_000 / bpm)
    ticks_per_second = TICKS_PER_BEAT * 1_000_000 / micros_per_beat

    track = bytearray()
    track += b"\x00\xFF\x51\x03" + micros_per_beat.to_bytes(3, "big")
    last = 0
    for seconds, message in notes:
        tick = round(seconds * ticks_per_second)
        track += _varlen(max(0, tick - last)) + message
        last = max(last, tick)
    track += _varlen(max(0, round(duration * ticks_per_second) - last)) + b"\xFF\x2F\x00"
    header = b"MThd" + struct.pack(">IHHH", 6, 0, 1, TICKS_PER_BEAT)
    return header + b"MTrk" + struct.pack(">I", len(track)) + bytes(track)


def write_midi_file(path: Path, events: list[tuple[float, bytes]]) -> None:
    path.write_bytes(midi_file_bytes(events))


def has_notes(events: list[tuple[float, bytes]]) -> bool:
    return any(m[:1] != bytes([CLOCK]) for _, m in events)


def saved_bpm(path: Path) -> float:
    """The tempo written at the head of a Take's MIDI, independent of the live Synth."""
    try:
        # midi_file_bytes always writes the tempo first. Avoid parsing an hour
        # of notes just to draw the ruler on the waveform worker.
        with path.open("rb") as f:
            header = f.read(29)
        if (len(header) == 29 and header[:4] == b"MThd" and header[14:18] == b"MTrk"
                and header[22:26] == b"\x00\xff\x51\x03"):
            tempo = int.from_bytes(header[26:29], "big")
            if tempo:
                return round(mido.tempo2bpm(tempo), 2)
        # A MIDI file edited elsewhere may have track metadata before the tempo.
        for msg in mido.MidiFile(path).tracks[0]:
            if msg.type == "set_tempo" and msg.tempo:
                return round(mido.tempo2bpm(msg.tempo), 2)
    except (OSError, EOFError, ValueError, IndexError, KeyError, struct.error):
        pass
    return DEFAULT_BPM


def midi_section(path: Path, start: float, end: float, bpm: float) -> bytes | None:
    """Slice in seconds, restoring held notes and controller values at the new downbeat."""
    held = {}  # (channel, note) -> note-on
    controls = {}  # most recent value of each controller before In
    pedal = set()
    events = []
    elapsed = 0.0
    duration = end - start
    try:
        midi = mido.MidiFile(path)
    except (OSError, EOFError, ValueError, IndexError, KeyError, struct.error) as error:
        raise ValueError(f"Could not read the MIDI in {path.name}.") from error
    for msg in midi:
        elapsed += msg.time
        # Avoid moving a boundary event by a tick through floating-point accumulation.
        when = round(elapsed - start, 9)
        if when >= round(duration, 9):
            break
        if msg.is_meta or not hasattr(msg, "channel"):
            continue
        channel = msg.channel
        release = msg.type == "note_off" or (msg.type == "note_on" and msg.velocity == 0)
        if when >= 0 and not (when == 0 and release and not events):
            if not events:
                events.extend((0.0, data) for data in (*controls.values(), *held.values()))
            events.append((when, bytes(msg.bytes())))

        if release:
            held.pop((channel, msg.note), None)
        elif msg.type == "note_on":
            held[channel, msg.note] = bytes(msg.bytes())
        elif msg.type == "control_change" and msg.control in (120, 123):
            held = {k: v for k, v in held.items() if k[0] != channel}
        else:
            if msg.type == "control_change" and msg.control == 64:
                if msg.value >= 64:
                    pedal.add(channel)
                else:
                    pedal.discard(channel)
            if when < 0:
                controls[channel, msg.type, getattr(msg, "control", None)] = bytes(msg.bytes())

    if not events:
        if not held:
            return None
        # The whole section can fall inside a sustained note.
        events.extend((0.0, data) for data in (*controls.values(), *held.values()))
    for channel, note in sorted(held):
        events.append((duration, bytes([0x80 | channel, note, 0])))
    for channel in sorted(pedal):
        events.append((duration, bytes([0xB0 | channel, 64, 0])))
    return midi_file_bytes(events, bpm=bpm, duration=duration)
