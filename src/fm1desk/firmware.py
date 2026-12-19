"""Which firmware the Synth runs, from its INFO reply.

Felucca answers the editor protocol's INFO request (`F0 7D 46 4C 01 F7`) with its version
string first, for example "FELUCCA v1.8.5". SLOOP, a separate firmware built on Felucca
(github.com/isod89/sloop-fm1), keeps the same USB name and protocol but answers
"FELUCCA SLOOP 2.8.5" (its release builds: "FELUCCA 2.8.5 BETA").
"""

from __future__ import annotations

import re
from dataclasses import dataclass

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


def firmware_of(text: str, sloop: bool = False) -> Firmware:
    """sloop: INFO said SLOOP even where the text says only FELUCCA (protocol.Info.sloop)."""
    if sloop or "SLOOP" in text.upper():
        name = "SLOOP"
    else:
        name = text.split()[0].capitalize() if text else "Unknown"
    match = _VERSION.search(text)
    return Firmware(text, name, match[1] if match else None)
