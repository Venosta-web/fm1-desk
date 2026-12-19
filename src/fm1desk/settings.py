"""The Synth's MENU settings over USB MIDI, through Felucca's editor protocol.

Felucca 1.0.4+ answers SysEx `F0 7D 46 4C <cmd> <args> F7` (web/EDITOR_PROTOCOL.md in the
Felucca repository). FM1 Desk uses two commands: MENU_DESC (72) to read a setting and
MENU_SET (73) to change it. Settings are named by id; USB LEVEL is id 10 (0 MASTER, 1 FIXED).
"""

from __future__ import annotations

from typing import Protocol

HEADER = (0xF0, 0x7D, 0x46, 0x4C)
MENU_DESC = 72
MENU_SET = 73
USB_LEVEL = 10
USB_MASTER, USB_FIXED = 0, 1


class SettingsError(Exception):
    pass


def v14(value: int) -> tuple[int, int]:
    raw = value + 8192
    return raw & 0x7F, raw >> 7


def from_v14(lo: int, hi: int) -> int:
    return (lo | hi << 7) - 8192


def frame(cmd: int, *args: int) -> bytes:
    return bytes((*HEADER, cmd, *args, 0xF7))


def read_request(setting: int) -> bytes:
    return frame(MENU_DESC, setting)


def set_request(setting: int, value: int) -> bytes:
    return frame(MENU_SET, setting, *v14(value))


def find_reply(received: bytes, cmd: int) -> bytes | None:
    """The arguments of the first reply to `cmd` among everything the port sent."""
    start = 0
    head = bytes((*HEADER, cmd))
    while (i := received.find(head, start)) != -1:
        end = received.find(b"\xF7", i)
        if end == -1:
            return None
        return received[i + len(head):end]
    return None


def parse_desc_value(args: bytes) -> int:
    """MENU_DESC reply: index, id, kind, value v14, ..."""
    if len(args) < 5 or args[1] == 127:
        raise SettingsError("the Synth does not have this setting (Felucca 1.0.4 or newer needed)")
    return from_v14(args[3], args[4])


def parse_set_value(args: bytes) -> int:
    """MENU_SET reply: rc, id, value v14. rc 0 saved, 3 RAM only, 4 saved after STOP, 1 unknown."""
    if len(args) < 4:
        raise SettingsError("unexpected reply from the Synth")
    if args[0] == 1:
        raise SettingsError("the Synth does not know this setting (update Felucca)")
    return from_v14(args[2], args[3])


# Talking to the Synth ------------------------------------------------------------


class Link(Protocol):
    """The Synth's MIDI port: midi.SynthLink, or a stand-in in tests."""

    def exchange(self, request: bytes, cmd: int, wait: float = 1.0) -> bytes: ...


def read_usb_level(link: Link) -> int:
    return parse_desc_value(link.exchange(read_request(USB_LEVEL), MENU_DESC))


def write_usb_level(link: Link, value: int) -> int:
    return parse_set_value(link.exchange(set_request(USB_LEVEL, value), MENU_SET))
