"""A Synth that speaks enough of Felucca's editor protocol for the link and the Panel's state."""

from __future__ import annotations

import threading

from fm1desk import protocol as p

# INFO captured from a FM-1 running Felucca v1.8.5 (P_COUNT 114, P_E0 106, four Tracks).
INFO_1_8_5 = b"FELUCCA v1.8.5\x00" + bytes([14, 114, 27, 64, 106]) + b"".join(
    n.encode() + b"\x00" for n in ("ANALOG", "-", "PHASE", "LOFI", "SAMPLE", "VOICE", "TRIO", "WHEEL",
                                   "GRAIN", "PHYS", "DRUM", "NOISE", "FM6", "SLICE")
) + bytes([4, 16, 0x55, 1, 9, 0x4D, 1, 64, 1, 0x53, 1, 3, 0x4E, 1, 33])

P_COUNT, G_COUNT, P_E0 = 114, 27, 106
NAMES = {0: ["SAW LEAD", "SOFT PAD", "SQR BASS"], 10: ["DRUM KIT", "808"], 12: ["E.PIANO"]}


def _s(text: str) -> bytes:
    return text.encode() + b"\x00"


class FakeSynth:
    def __init__(self, info: bytes = INFO_1_8_5, watch_reply: int = 3) -> None:
        self.info = info
        self.watch_reply = watch_reply
        self.selected = 0
        self.engines = [0, 2, 8, 10]
        self.presets = [0, 0, 0, 0]
        self.params = [[64] * P_COUNT for _ in range(4)]
        for t in range(4):
            self.params[t][p.P_LEVEL] = 100
            self.params[t][p.P_PAN] = 0
            self.params[t][p.P_MUTE] = 0
        self.globals = [0] * G_COUNT
        self.globals[p.G_BPM] = 120
        self.user = {3: (0, "MY LEAD")}
        self.usb_level = 0
        self.requests: list[tuple[int, bytes]] = []
        self.receive = None
        self.silent: set[int] = set()  # commands to leave unanswered

    # Port ------------------------------------------------------------------------------

    def open(self, receive):
        self.receive = receive
        return self

    def send(self, message: bytes) -> None:
        parts = p.split(message)
        assert parts is not None, message
        cmd, args = parts
        self.requests.append((cmd, args))
        if cmd in self.silent:
            return
        reply = self.answer(cmd, args)
        if reply is not None:
            threading.Timer(0.002, self.receive, (p.frame(cmd, *reply),)).start()

    def close(self) -> None:
        pass

    def push(self, cmd: int, *args: int) -> None:
        self.receive(p.frame(cmd, *args))

    # Protocol --------------------------------------------------------------------------

    def answer(self, cmd: int, a: bytes) -> bytes | None:
        t = self.selected
        if cmd == p.INFO:
            return self.info
        if cmd == p.WATCH:
            return bytes([self.watch_reply])
        if cmd == p.PING:
            return b"\x00"
        if cmd == p.TRACK:
            if a:
                self.selected = a[0]
            out = bytes([self.selected, 4])
            for k in range(4):
                out += bytes([self.engines[k], self.presets[k], *p.v14(self.params[k][p.P_LEVEL]),
                              self.params[k][p.P_MUTE], 0])
            return out
        if cmd == p.TRACK_PARAM:
            track, pid = a[0], a[1]
            if len(a) > 2:
                self.params[track][pid] = max(-64, min(127, p.from_v14(a[2], a[3])))
            return bytes([track, pid, *p.v14(self.params[track][pid])])
        if cmd == p.DUMP:
            return bytes([self.engines[t], self.presets[t]]) + b"".join(
                bytes(p.v14(v)) for v in self.params[t]) + b"".join(bytes(p.v14(v)) for v in self.globals)
        if cmd == p.DESC:
            scope, pid = a[0], a[1]
            if scope == p.SCOPE_GLOBAL:
                return bytes([1, pid, p.F_BPM, *p.v14(40), *p.v14(240), *p.v14(120)]) + _s("BPM") + _s("")
            if pid == p.P_PAN:
                return bytes([0, pid, p.F_BIPCT, *p.v14(-64), *p.v14(63), *p.v14(0)]) + _s("PAN") + _s("")
            if pid == P_E0:
                names = ["SAW", "SQR", "TRI"]
                return (bytes([0, pid, p.F_ENUM, *p.v14(0), *p.v14(2), *p.v14(0)]) + _s(f"WAVE{self.engines[t]}")
                        + _s("") + b"".join(_s(n) for n in names))
            if pid in (8, 61):  # inert ones
                return bytes([0, pid, p.F_INT, *p.v14(0), *p.v14(0), *p.v14(0)]) + _s("-") + _s("")
            return bytes([0, pid, p.F_PCT, *p.v14(0), *p.v14(127), *p.v14(64)]) + _s(f"P{pid}") + _s("")
        if cmd == p.NAMES:
            names = NAMES.get(a[0], [])
            return bytes([a[0], len(names)]) + b"".join(_s(n) for n in names) + _s("OSC") + _s("FLT")
        if cmd == p.UP_LIST:
            start, count = a[0], a[1]
            out = bytes([start, count, 32])
            for slot in range(start, start + count):
                engine, name = self.user.get(slot, (0, ""))
                out += bytes([1 if slot in self.user else 0, engine]) + _s(name)
            return out
        if cmd == p.SET:
            scope, pid, value = a[0], a[1], p.from_v14(a[2], a[3])
            if scope == p.SCOPE_GLOBAL:
                self.globals[pid] = max(40, min(240, value))
                return bytes([scope, pid, *p.v14(self.globals[pid])])
            self.params[t][pid] = max(0, min(127, value))
            return bytes([scope, pid, *p.v14(self.params[t][pid])])
        if cmd == p.PRESET:
            self.engines[t], self.presets[t] = a[0], a[1]
            return bytes(a)
        if cmd == p.UP_LOAD:
            self.engines[t] = self.user[a[0]][0]
            return bytes([a[0], 0])
        if cmd == p.MENU_DESC:
            return bytes([a[0], a[0], 0, *p.v14(self.usb_level), *p.v14(0), *p.v14(1)]) + _s("USB LEVEL")
        if cmd == p.MENU_SET:
            self.usb_level = p.from_v14(a[1], a[2])
            return bytes([0, a[0], *p.v14(self.usb_level)])
        return None
