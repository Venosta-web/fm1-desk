"""Felucca's editor protocol: building requests and reading replies, without any I/O.

A request is SysEx `F0 7D 46 4C <cmd> <args> F7` and every valid request gets one reply with the same
cmd (web/EDITOR_PROTOCOL.md in the Felucca repository). Values travel as v14: two 7-bit bytes, LSB
first, holding value + 8192.
"""

from __future__ import annotations

from dataclasses import dataclass, field

HEADER = (0xF0, 0x7D, 0x46, 0x4C)

INFO = 1
GET = 2
SET = 3
DUMP = 4
DESC = 5
PRESET = 8
NAMES = 10
UP_LIST = 16
UP_LOAD = 20
WATCH = 22
CHANGED = 23
RELOAD = 24
PING = 25
STEP_CHANGED = 26
TRACK = 27
TRACK_PARAM = 31
TRACK_CHANGED = 32
MENU_DESC = 72
MENU_SET = 73

PUSHES = (CHANGED, RELOAD, STEP_CHANGED, TRACK_CHANGED)

SCOPE_TRACK = 0
SCOPE_GLOBAL = 1

# Track parameter ids (firmware/src/core.h). Ids below P_E0 never move: new ones go in just before P_E0.
P_LEVEL, P_PAN, P_MUTE = 0, 39, 40
G_BPM = 0

# INFO's tagged blocks: tag, 01, then a payload of the tag's own length.
TAG_MENU = 0x4E
TAG_LENGTHS = {0x55: 1, 0x4D: 2, 0x42: 1, 0x46: 2, 0x53: 1, 0x50: 1, 0x4E: 1, 0x52: 1, 0x4C: 1, 0x41: 2,
               0x54: 1, 0x57: 1, 0x56: 1, 0x43: 1, 0x4B: 1, 0x45: 1}

# DESC fmt values (firmware/src/core.h)
F_INT, F_PCT, F_BIPCT, F_TIME, F_LFOHZ, F_CUTOFF, F_DB, F_SEMI, F_ENUM, F_BPM, F_NOTE, F_ONOFF, F_OCT, F_STEPS = range(14)

DRUM_ENGINE = 10


class ProtocolError(Exception):
    pass


def v14(value: int) -> tuple[int, int]:
    raw = value + 8192
    return raw & 0x7F, raw >> 7


def from_v14(lo: int, hi: int) -> int:
    return (lo | hi << 7) - 8192


def frame(cmd: int, *args: int) -> bytes:
    return bytes((*HEADER, cmd, *args, 0xF7))


def split(message: bytes) -> tuple[int, bytes] | None:
    """(cmd, args) of one Felucca SysEx message, or None for anything else."""
    if len(message) < 6 or tuple(message[:4]) != HEADER or message[-1] != 0xF7:
        return None
    return message[4], bytes(message[5:-1])


class _Reader:
    """Reads a reply's arguments front to back."""

    def __init__(self, data: bytes) -> None:
        self.data, self.pos = data, 0

    def more(self) -> bool:
        return self.pos < len(self.data)

    def byte(self) -> int:
        if self.pos >= len(self.data):
            raise ProtocolError("reply too short")
        b = self.data[self.pos]
        self.pos += 1
        return b

    def value(self) -> int:
        lo = self.byte()
        return from_v14(lo, self.byte())

    def string(self) -> str:
        end = self.data.find(b"\x00", self.pos)
        if end == -1:
            raise ProtocolError("unterminated string")
        text = self.data[self.pos:end].decode("ascii", errors="replace")
        self.pos = end + 1
        return text


# INFO ------------------------------------------------------------------------------


@dataclass(frozen=True)
class Info:
    text: str  # the firmware's own string, "FELUCCA v1.8.5"
    engines: tuple[str, ...]  # by engine number; "-" for a retired one
    p_count: int
    g_count: int
    p_e0: int
    tracks: int  # 0: firmware before tracks
    tags: dict[int, bytes] = field(default_factory=dict)
    sloop: bool = False  # SLOOP (github.com/isod89/sloop-fm1), not Felucca itself

    @property
    def has_menu(self) -> bool:
        """MENU settings arrived with Felucca 1.0.4, the oldest Felucca the Panel supports.

        SLOOP has none: its commands 72 and 73 are its SYN drum kits', not MENU_DESC and MENU_SET.
        """
        return TAG_MENU in self.tags and not self.sloop

    @property
    def drum_engine(self) -> int:
        """The engine byte of the drum track: Felucca's DRUM engine; SLOOP's, one past its engines."""
        return self.engines.index("DRUM") if "DRUM" in self.engines else len(self.engines)


def parse_info(args: bytes) -> Info:
    r = _Reader(args)
    text = r.string().strip()
    if not text:
        raise ProtocolError("the Synth sent no firmware version")
    try:
        nengines, p_count, g_count, _nstep, p_e0 = (r.byte() for _ in range(5))
        engines = tuple(r.string() for _ in range(nengines))
    except ProtocolError:  # early betas end after the version
        return Info(text, (), 0, 0, 0, 0)
    tracks = r.byte() if r.more() else 0
    after_tracks = r.byte() if r.more() else None  # Felucca: CHAIN_ROWS; SLOOP: its protocol version
    # SLOOP's INFO ends with its protocol version; Felucca's goes on with tagged blocks. Its release
    # builds call themselves "FELUCCA 2.8.5 BETA", so the text alone does not tell.
    sloop = "SLOOP" in text.upper() or (tracks > 0 and after_tracks is not None and not r.more())
    tags: dict[int, bytes] = {}
    while r.more():  # a tag this app does not know ends the reading: its length is unknown
        try:
            tag, version = r.byte(), r.byte()
            if tag not in TAG_LENGTHS or version != 1:
                break
            tags[tag] = bytes(r.byte() for _ in range(TAG_LENGTHS[tag]))
        except ProtocolError:
            break
    return Info(text, engines, p_count, g_count, p_e0, tracks, tags, sloop)


# Parameters ------------------------------------------------------------------------


@dataclass(frozen=True)
class Desc:
    """How the Synth describes one parameter: its label, range and value names."""

    scope: int
    id: int
    fmt: int
    min: int
    max: int
    default: int
    label: str
    unit: str
    names: tuple[str, ...] = ()

    @property
    def hidden(self) -> bool:
        """Inert parameters: the Synth names them "-" and gives them no range."""
        return self.label in ("", "-") or self.min == self.max

    def clamp(self, value: int) -> int:
        return min(max(value, self.min), self.max)

    def text(self, value: int) -> str:
        """The value as the Panel shows it, close to the Synth's own wording."""
        return format_value(self, value)


def parse_desc(args: bytes) -> Desc:
    r = _Reader(args)
    scope, pid, fmt = r.byte(), r.byte(), r.byte()
    lo, hi, default = r.value(), r.value(), r.value()
    label, unit = r.string(), r.string()
    names: list[str] = []
    if fmt == F_ENUM:
        while r.more() and len(names) < hi - lo + 1:
            names.append(r.string())
    return Desc(scope, pid, fmt, lo, hi, default, label, unit, tuple(names))


NOTE_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")


def format_value(desc: Desc, value: int) -> str:
    fmt = desc.fmt
    if fmt == F_ENUM and desc.names:
        i = value - desc.min
        return desc.names[i] if 0 <= i < len(desc.names) else str(value)
    if fmt == F_ONOFF:
        return "ON" if value else "OFF"
    if fmt == F_PCT:
        text = f"{round(value * 100 / 127)} %"
    elif fmt == F_BIPCT:
        text = f"{round(value * 100 / 64):+d} %" if value else "0 %"
    elif fmt == F_SEMI:
        text = f"{value:+d} st" if value else "0 st"
    elif fmt == F_OCT:
        text = f"{value:+d} oct" if value else "0 oct"
    elif fmt == F_BPM:
        text = f"{value} BPM"
    elif fmt == F_NOTE:
        text = f"{NOTE_NAMES[value % 12]}{value // 12 - 1}" if 0 <= value <= 127 else str(value)
    else:
        text = str(value)
    if desc.unit and fmt not in (F_PCT, F_BIPCT, F_SEMI, F_OCT, F_BPM):
        text = f"{text} {desc.unit}"
    return text


@dataclass(frozen=True)
class Dump:
    """The selected Track's engine, preset and every parameter, then the globals."""

    engine: int
    preset: int
    params: tuple[int, ...]
    globals: tuple[int, ...]


def parse_dump(args: bytes, p_count: int, g_count: int) -> Dump:
    r = _Reader(args)
    engine, preset = r.byte(), r.byte()
    params = tuple(r.value() for _ in range(p_count))
    globals_ = tuple(r.value() for _ in range(g_count)) if r.more() else ()
    return Dump(engine, preset, params, globals_)


def parse_value(args: bytes) -> tuple[int, int, int]:
    """GET / SET / CHANGED / TRACK_PARAM / TRACK_CHANGED: (scope or track, id, value)."""
    r = _Reader(args)
    a, pid = r.byte(), r.byte()
    return a, pid, r.value()


# Tracks ----------------------------------------------------------------------------


@dataclass(frozen=True)
class TrackSummary:
    engine: int
    preset: int
    level: int
    mute: bool


def parse_tracks(args: bytes) -> tuple[int, list[TrackSummary]]:
    """TRACK reply: the selected Track and each Track's engine, preset, level and mute."""
    r = _Reader(args)
    selected, count = r.byte(), r.byte()
    tracks = []
    for _ in range(count):
        engine, preset = r.byte(), r.byte()
        level = r.value()
        mute = bool(r.byte())
        r.byte()  # armed
        tracks.append(TrackSummary(engine, preset, level, mute))
    return selected, tracks


# Presets ---------------------------------------------------------------------------


def parse_names(args: bytes) -> tuple[int, list[str], list[str]]:
    """NAMES reply: (engine, factory preset names, the engine's two edit-page titles)."""
    r = _Reader(args)
    engine, count = r.byte(), r.byte()
    names = [r.string() for _ in range(count)]
    titles = []
    while r.more() and len(titles) < 2:
        titles.append(r.string())
    return engine, names, titles


@dataclass(frozen=True)
class UserPreset:
    slot: int  # 0..31, the Synth shows U01..U32
    engine: int
    name: str

    @property
    def label(self) -> str:
        return f"U{self.slot + 1:02d} {self.name}"


def parse_user_list(args: bytes) -> tuple[int, list[UserPreset]]:
    """UP_LIST reply: (total slots, the used slots among those listed)."""
    r = _Reader(args)
    start, count, total = r.byte(), r.byte(), r.byte()
    used = []
    for i in range(count):
        flag, engine, name = r.byte(), r.byte(), r.string()
        if flag:
            used.append(UserPreset(start + i, engine, name))
    return total, used


@dataclass(frozen=True)
class Reload:
    engine: int
    preset: int
    track: int | None


def parse_reload(args: bytes) -> Reload:
    r = _Reader(args)
    engine, preset = r.byte(), r.byte()
    return Reload(engine, preset, r.byte() if r.more() else None)
