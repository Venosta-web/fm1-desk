"""Which firmware the Synth runs, read over USB MIDI.

Felucca answers the editor protocol's INFO request (`F0 7D 46 4C 01 F7`) with its version
string first, for example "FELUCCA v1.8.5" (early betas: "FELUCCA SLOOP 2.8.5").
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from . import settings

INFO = 1

_VERSION = re.compile(r"v?(\d+(?:\.\d+)+)")


@dataclass(frozen=True)
class Firmware:
    """The firmware's own string, its name and its version number when it has one."""

    text: str
    name: str
    version: str | None

    @property
    def label(self) -> str:
        return f"{self.name} {self.version}" if self.version else self.text


def parse_info(args: bytes) -> Firmware:
    """INFO reply arguments: the version string, ended by a 0 byte, then capabilities."""
    end = args.find(b"\x00")
    if end <= 0:
        raise settings.SettingsError("the Synth sent no firmware version")
    text = args[:end].decode("ascii", errors="replace").strip()
    name = text.split()[0].capitalize() if text else "Unknown"
    match = _VERSION.search(text)
    return Firmware(text, name, match[1] if match else None)


def read_firmware(port: str) -> Firmware:
    return parse_info(settings.exchange(port, settings.frame(INFO), INFO))
