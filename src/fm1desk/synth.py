"""Finding the Synth among the computer's audio inputs."""

from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass

# Felucca firmware names its USB audio "Felucca"; its fork Hortator uses "Hortator".
SYNTH_NAMES = ("felucca", "hortator")

_SPEC = re.compile(r"(?P<fmt>\w+)\s+(?P<ch>\d+)ch\s+(?P<rate>\d+)Hz")


@dataclass(frozen=True)
class SynthSource:
    """The Synth audio input as PipeWire reports it."""

    name: str
    rate: int
    channels: int


def find_synth(sources: list[dict]) -> SynthSource | None:
    """Pick the Synth from `pactl -f json list sources short` output."""
    for source in sources:
        name = source.get("name", "")
        if name.endswith(".monitor") or not name.startswith("alsa_input."):
            continue
        if not any(word in name.lower() for word in SYNTH_NAMES):
            continue
        match = _SPEC.search(source.get("sample_specification", ""))
        if match is None:
            continue
        return SynthSource(name, int(match["rate"]), int(match["ch"]))
    return None


def list_sources() -> list[dict]:
    """Ask PipeWire (through its PulseAudio layer) for every audio input."""
    try:
        out = subprocess.run(
            ["pactl", "-f", "json", "list", "sources", "short"],
            capture_output=True, text=True, timeout=3, check=True,
        ).stdout
        return json.loads(out)
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
        return []


def detect_synth() -> SynthSource | None:
    return find_synth(list_sources())
