"""The Synth's MENU settings over USB MIDI, through Felucca's editor protocol.

Felucca 1.0.4+ answers SysEx `F0 7D 46 4C <cmd> <args> F7` (web/EDITOR_PROTOCOL.md in the
Felucca repository). FM1 Desk uses two commands: MENU_DESC (72) to read a setting and
MENU_SET (73) to change it. Settings are named by id; USB LEVEL is id 10 (0 MASTER, 1 FIXED).
"""

from __future__ import annotations

import os
import re
import select
import signal
import subprocess
import time

from .synth import SYNTH_NAMES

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


# Talking to the port -----------------------------------------------------------

_PORT = re.compile(r"^\s*IO\s+(hw:\S+)\s+(.*)$")


def find_port() -> str | None:
    try:
        out = subprocess.run(["amidi", "-l"], capture_output=True, text=True, timeout=3).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    for line in out.splitlines():
        m = _PORT.match(line)
        if m and any(word in m[2].lower() for word in SYNTH_NAMES):
            return m[1]
    return None


def exchange(port: str, request: bytes, cmd: int, wait: float = 1.0) -> bytes:
    """Send one SysEx request and return the reply's arguments."""
    # amidi's -t ends only after the port has been quiet that long, which never happens while the
    # Synth's sequencer plays and sends notes. So read until the reply arrives, then stop amidi.
    # stdbuf -o0: amidi buffers a pipe, and it ends a SysEx line only after a pause, so read its
    # output unbuffered as raw chunks rather than lines.
    hexed = " ".join(f"{b:02X}" for b in request)
    try:
        proc = subprocess.Popen(
            ["stdbuf", "-o0", "amidi", "-p", port, "-S", hexed, "-d", "-t", str(wait)],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True,
        )
    except OSError as e:
        raise SettingsError(f"could not reach the Synth's MIDI port: {e}") from e
    deadline = time.monotonic() + wait + 2
    text = ""
    reply = None
    try:
        fd = proc.stdout.fileno()
        while reply is None and time.monotonic() < deadline:
            ready, _, _ = select.select([fd], [], [], max(0.0, deadline - time.monotonic()))
            if not ready:
                break
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            text += chunk.decode("ascii", errors="replace")
            # Bytes are printed as two hex digits; a half-printed one fails the match until it completes.
            received = bytes(int(tok, 16) for tok in text.split() if re.fullmatch(r"[0-9A-Fa-f]{2}", tok))
            reply = find_reply(received, cmd)
    finally:
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGTERM)  # the whole group: nothing may keep the pipes open
        _, err_bytes = proc.communicate(timeout=2)
    err = err_bytes.decode(errors="replace")
    if reply is None and "busy" in err.lower():
        raise SettingsError("the Synth's MIDI port is in use by another program (close the web editor)")
    if reply is None:
        raise SettingsError("the Synth did not answer (Felucca 1.0.4 or newer needed)")
    return reply


def read_usb_level(port: str) -> int:
    return parse_desc_value(exchange(port, read_request(USB_LEVEL), MENU_DESC))


def write_usb_level(port: str, value: int) -> int:
    return parse_set_value(exchange(port, set_request(USB_LEVEL, value), MENU_SET))
