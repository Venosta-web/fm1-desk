"""The Synth's MENU settings, through Felucca's editor protocol over the link.

Felucca 1.0.4+ answers MENU_DESC (72) to read a setting and MENU_SET (73) to change it. Settings are
named by id; USB LEVEL is id 10 (0 MASTER, 1 FIXED).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from .protocol import MENU_DESC, MENU_SET, frame, from_v14, v14

if TYPE_CHECKING:
    from .link import SynthLink

USB_LEVEL = 10
USB_MASTER, USB_FIXED = 0, 1


class SettingsError(Exception):
    pass


def read_request(setting: int) -> bytes:
    return frame(MENU_DESC, setting)


def set_request(setting: int, value: int) -> bytes:
    return frame(MENU_SET, setting, *v14(value))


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


def read_usb_level(link: SynthLink) -> int:
    # MENU_DESC takes an index; up to now USB LEVEL's index is its id.
    return parse_desc_value(link.call(MENU_DESC, USB_LEVEL, expect=bytes((USB_LEVEL,))))


def write_usb_level(link: SynthLink, value: int) -> int:
    return parse_set_value(link.call(MENU_SET, USB_LEVEL, *v14(value)))
