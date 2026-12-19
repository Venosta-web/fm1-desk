"""What the Panel knows about the Synth, and the changes it asks the Synth for.

The Panel redraws the Synth's values rather than its screen (docs/adr/0002): it reads them over the
link, follows the Synth's pushes while watching, and writes a change the way a knob on the Synth
would. Nothing here saves to the Synth's storage. No Qt: `notify(event, payload)` is called from
the link's threads, and the window turns it into a signal.

Events: "firmware" (Info), "problem" (text, or None once the Panel works), "all" (after a full
read), "value" (param id), "mixer" (track), "bpm", "usb_level" ((value or None, error text)),
"error" (text).
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field, replace
from typing import Callable

from . import protocol as p
from . import settings
from .link import LinkError, SynthLink

# The Panel's sections of the selected Track's sound, row by row, by parameter id (firmware/src/core.h).
# Ids below P_E0 never move within one firmware, so a new parameter of a later version lands in "OTHER"
# until it gets a place here. Felucca and SLOOP share ids 0..48 and part ways from 49.
Rows = tuple[tuple[int, ...], ...]


@dataclass(frozen=True)
class Layout:
    sections: tuple[tuple[str, Rows], ...]
    filter_type: int | None  # ANALOG's filter TYPE, shown with the engine
    drum_lanes: tuple[int, ...]  # shown with the drum engine
    known_before_e0: int  # P_E0 of the newest firmware laid out here; ids from here up are new


FELUCCA = Layout(
    sections=(
        ("ENV", ((1, 2, 3, 4, 102), (5, 6, 7))),  # ATK DEC SUS REL, ENV SYNC; the envelope's depths
        ("LFO", ((9, 10, 11, 12, 91, 92, 93), (13, 14, 15, 16))),  # the LFO; its depths
        ("VOICE", ((37, 38, 41, 42, 43, 44, 95),)),
        ("FX", ((33, 34, 35, 36), (96, 97, 98, 99, 100), (45, 46, 47, 48))),  # sends, INSERT, SLICER
        ("MOD", ((49, 50, 51, 52, 53, 54), (55, 56, 57, 58, 59, 60), (103, 104, 105))),  # matrix, aftertouch
    ),
    filter_type=101,
    drum_lanes=tuple(range(83, 91)),
    known_before_e0=106,  # Felucca 1.8
)

SLOOP = Layout(
    sections=(
        ("ENV", ((1, 2, 3, 4, 59), (5, 6, 7))),  # ATK DEC SUS REL, ESYNC; the envelope's depths
        ("LFO", ((9, 10, 11, 12, 60, 61, 62), (13, 14, 15, 16))),  # the LFO, SYNC TRIG POL; its depths
        ("VOICE", ((37, 38, 41, 42, 43, 44), (49, 50, 51, 52))),  # voicing; CHORD FILT STRUM VLEAD
        ("FX", ((33, 34, 35, 36), (53, 54, 55, 56, 57), (45, 46, 47, 48))),  # sends, INSERT, SLICER
    ),
    filter_type=58,
    drum_lanes=(),  # the drum track's sounds are its P_E0..P_E7
    known_before_e0=63,  # SLOOP 2.8
)


def layout_of(info: p.Info) -> Layout:
    return SLOOP if info.sloop else FELUCCA


ROW = 8  # controls in a row where no rows are given
ANALOG = 0
USER_SLOTS = 32

# Engines as the Synth lists them (ENGINE_ORDER), by name; others follow in number order.
ENGINE_ORDER = ("ANALOG", "FM6", "PHASE", "LOFI", "SAMPLE", "VOICE", "TRIO", "WHEEL", "GRAIN", "PHYS",
                "NOISE", "SLICE", "DRUM")


@dataclass
class TrackMix:
    engine: int = 0
    preset: int = 0
    level: int = 0
    pan: int = 0
    mute: bool = False


@dataclass
class View:
    """A copy of what the Panel shows, safe to read on the UI thread."""

    ready: bool = False
    engines: tuple[str, ...] = ()
    selected: int = 0
    tracks: list[TrackMix] = field(default_factory=list)
    engine: int = 0
    preset: int = 0
    values: dict[int, int] = field(default_factory=dict)
    descs: dict[int, p.Desc] = field(default_factory=dict)
    factory: list[str] = field(default_factory=list)
    user: list[p.UserPreset] = field(default_factory=list)
    bpm: int = 120
    bpm_desc: p.Desc | None = None
    p_e0: int = 0
    layout: Layout = FELUCCA
    drum_engine: int = p.DRUM_ENGINE

    def engine_name(self, engine: int) -> str:
        if engine < len(self.engines):
            return self.engines[engine]
        return "DRUM" if engine == self.drum_engine else ""

    def sections(self) -> list[tuple[str, list[list[int]]]]:
        """The selected Track's sound, section by section and row by row, without what the Synth hides."""
        layout = self.layout
        engine_rows: list[tuple[int, ...]] = [tuple(self.p_e0 + i for i in range(8))]
        if self.engine == ANALOG and layout.filter_type is not None:
            engine_rows.append((layout.filter_type,))
        if self.engine == self.drum_engine and layout.drum_lanes:
            engine_rows.append(layout.drum_lanes)
        name = self.engine_name(self.engine) or "ENGINE"
        other = tuple(range(layout.known_before_e0, self.p_e0))
        out = [(name, tuple(engine_rows)), *layout.sections,
               ("OTHER", tuple(other[i:i + ROW] for i in range(0, len(other), ROW)))]
        shown = []
        for title, rows in out:
            kept = [[i for i in row if i in self.descs and not self.descs[i].hidden] for row in rows]
            kept = [row for row in kept if row]
            if kept:
                shown.append((title, kept))
        return shown

    def engine_choices(self) -> list[int]:
        """Engine numbers in the Synth's own order, retired ones left out."""
        live = [i for i, n in enumerate(self.engines) if n not in ("", "-")]
        rank = {n: k for k, n in enumerate(ENGINE_ORDER)}
        return sorted(live, key=lambda i: (rank.get(self.engines[i], len(rank)), i))

    def sounds(self) -> list[tuple[str, tuple]]:
        """The current engine's sounds: factory presets, then the user presets made with it.

        Each is (label, what to load): ("preset", engine, n) or ("user", slot).
        """
        out = [(name, ("preset", self.engine, n)) for n, name in enumerate(self.factory)]
        out += [(u.label, ("user", u.slot)) for u in self.user if u.engine == self.engine]
        return out


class Remote:
    def __init__(self, link: SynthLink, notify: Callable[[str, object], None]) -> None:
        self.link = link
        self.notify = notify
        self.info: p.Info | None = None
        self._lock = threading.Lock()
        self._view = View()
        self._desc_cache: dict[tuple, p.Desc] = {}
        self._names_cache: dict[int, list[str]] = {}
        link.on_push = self._push
        link.on_error = lambda e: self.notify("error", str(e))

    # Lifetime ------------------------------------------------------------------------

    def start(self) -> None:
        """Connect: raises LinkError when the Synth's MIDI port is not there."""
        self.link.start()
        self.link.submit(self._connect)

    def stop(self) -> None:
        self.link.stop()

    def view(self) -> View:
        with self._lock:
            v = self._view
            return replace(v, tracks=[replace(t) for t in v.tracks], values=dict(v.values),
                           descs=dict(v.descs), factory=list(v.factory), user=list(v.user))

    # Changes asked for on the Panel ------------------------------------------------------

    def set_param(self, pid: int, value: int) -> None:
        """Change a parameter of the selected Track, as turning its knob on the Synth would."""
        with self._lock:
            desc = self._view.descs.get(pid)
            value = desc.clamp(value) if desc else value
            self._view.values[pid] = value
            self._mirror_mix(self._view.selected, pid, value)

        def job(link: SynthLink) -> None:
            _, got_id, got = p.parse_value(link.call(p.SET, p.SCOPE_TRACK, pid, *p.v14(value),
                                                     expect=bytes((p.SCOPE_TRACK, pid))))
            self._settle(pid, got)

        self.link.submit(job, key=("param", pid))

    def set_mix(self, track: int, pid: int, value: int) -> None:
        """Level, pan or mute of any Track, without changing the selection."""
        with self._lock:
            selected = self._view.selected
        if track == selected:
            self.set_param(pid, value)
            return
        with self._lock:
            self._mirror_mix(track, pid, value)

        def job(link: SynthLink) -> None:
            _, _, got = p.parse_value(link.call(p.TRACK_PARAM, track, pid, *p.v14(value),
                                                expect=bytes((track, pid))))
            with self._lock:
                self._mirror_mix(track, pid, got)
            self.notify("mixer", track)

        self.link.submit(job, key=("mix", track, pid))

    def set_bpm(self, value: int) -> None:
        with self._lock:
            self._view.bpm = value

        def job(link: SynthLink) -> None:
            _, _, got = p.parse_value(link.call(p.SET, p.SCOPE_GLOBAL, p.G_BPM, *p.v14(value),
                                                expect=bytes((p.SCOPE_GLOBAL, p.G_BPM))))
            with self._lock:
                self._view.bpm = got
            self.notify("bpm", got)

        self.link.submit(job, key="bpm")

    def select_track(self, track: int) -> None:
        def job(link: SynthLink) -> None:
            link.call(p.TRACK, track)
            self._read_all(link)

        self.link.submit(job, key="select")

    def load_sound(self, what: tuple) -> None:
        """Load a factory preset ("preset", engine, n) or a user preset ("user", slot) on the selected Track."""
        def job(link: SynthLink) -> None:
            if what[0] == "preset":
                link.call(p.PRESET, what[1], what[2], expect=bytes((what[1],)))
            else:
                link.call(p.UP_LOAD, what[1], expect=bytes((what[1],)))
            self._read_all(link)

        self.link.submit(job, key="sound")

    def set_engine(self, engine: int) -> None:
        """Switch the selected Track's engine, which loads its first preset, as on the Synth."""
        self.load_sound(("preset", engine, 0))

    # USB LEVEL (PC only) ----------------------------------------------------------------

    def usb_level(self, write: int | None) -> None:
        def job(link: SynthLink) -> None:
            try:
                value = (settings.read_usb_level(link) if write is None
                         else settings.write_usb_level(link, write))
                self.notify("usb_level", (value, ""))
            except (LinkError, settings.SettingsError, p.ProtocolError) as e:
                self.notify("usb_level", (None, str(e)))

        self.link.submit(job, key="usb_level")

    # Reading the Synth ------------------------------------------------------------------

    def _connect(self, link: SynthLink) -> None:
        try:
            info = p.parse_info(link.call(p.INFO))
        except (LinkError, p.ProtocolError) as e:
            self.notify("problem", f"The Synth did not answer: {e}")
            return
        self.info = info
        self.notify("firmware", info)
        too_old = "The Panel needs Felucca 1.0.4 or newer, or SLOOP: update the Synth's firmware."
        if not info.tracks or not (info.has_menu or info.sloop):
            self.notify("problem", too_old)
            return
        watch = link.call(p.WATCH, 3)
        if not watch or watch[0] != 3:
            self.notify("problem", too_old)
            return
        link.watching = True
        self._read_all(link)
        self.notify("problem", None)

    def _read_all(self, link: SynthLink) -> None:
        """Everything the Panel shows, after connecting, a Track change or a sound load."""
        info = self.info
        assert info is not None
        selected, summaries = p.parse_tracks(link.call(p.TRACK))
        tracks = []
        for t, s in enumerate(summaries):
            _, _, pan = p.parse_value(link.call(p.TRACK_PARAM, t, p.P_PAN, expect=bytes((t, p.P_PAN))))
            tracks.append(TrackMix(s.engine, s.preset, s.level, pan, s.mute))
        dump = p.parse_dump(link.call(p.DUMP), info.p_count, info.g_count)
        descs = {}
        layout = layout_of(info)
        for pid in self._shown_ids(info, layout):
            descs[pid] = self._desc(link, p.SCOPE_TRACK, pid, dump.engine if pid >= info.p_e0 else None)
        for pid in (p.P_LEVEL, p.P_PAN):
            descs[pid] = self._desc(link, p.SCOPE_TRACK, pid, None)
        bpm_desc = self._desc(link, p.SCOPE_GLOBAL, p.G_BPM, None)
        # SLOOP's drum track has no engine, so no factory names: NAMES of it gets no reply.
        factory = self._names(link, dump.engine) if dump.engine < len(info.engines) else []
        user: list[p.UserPreset] = []
        for start in range(0, USER_SLOTS, 16):
            total, used = p.parse_user_list(link.call(p.UP_LIST, start, 16, expect=bytes((start,))))
            user += used
            if start + 16 >= total:
                break
        with self._lock:
            self._view = View(
                ready=True, engines=info.engines, selected=selected, tracks=tracks,
                engine=dump.engine, preset=dump.preset, values=dict(enumerate(dump.params)),
                descs=descs, factory=factory, user=user,
                bpm=dump.globals[p.G_BPM] if dump.globals else 120, bpm_desc=bpm_desc, p_e0=info.p_e0,
                layout=layout, drum_engine=info.drum_engine,
            )
        self.notify("all", None)

    @staticmethod
    def _shown_ids(info: p.Info, layout: Layout) -> list[int]:
        ids = [info.p_e0 + i for i in range(8)] + list(layout.drum_lanes)
        if layout.filter_type is not None:
            ids.append(layout.filter_type)
        for _, rows in layout.sections:
            for row in rows:
                ids += row
        ids += range(layout.known_before_e0, info.p_e0)
        return [i for i in dict.fromkeys(ids) if i < info.p_count]

    def _desc(self, link: SynthLink, scope: int, pid: int, engine: int | None) -> p.Desc:
        """DESC, asked once per session: the engine parameters' once per engine."""
        key = (scope, pid, engine)
        if key not in self._desc_cache:
            self._desc_cache[key] = p.parse_desc(link.call(p.DESC, scope, pid, expect=bytes((scope, pid))))
        return self._desc_cache[key]

    def _names(self, link: SynthLink, engine: int) -> list[str]:
        if engine not in self._names_cache:
            _, names, _ = p.parse_names(link.call(p.NAMES, engine, expect=bytes((engine,))))
            self._names_cache[engine] = names
        return self._names_cache[engine]

    # Following the Synth ----------------------------------------------------------------

    def _push(self, cmd: int, args: bytes) -> None:
        try:
            if cmd == p.CHANGED:
                scope, pid, value = p.parse_value(args)
                if scope == p.SCOPE_GLOBAL:
                    if pid == p.G_BPM:
                        with self._lock:
                            self._view.bpm = value
                        self.notify("bpm", value)
                    return
                with self._lock:
                    self._view.values[pid] = value
                    selected = self._view.selected
                    mixed = self._mirror_mix(selected, pid, value)
                self.notify("value", pid)
                if mixed:
                    self.notify("mixer", selected)
            elif cmd == p.TRACK_CHANGED:
                track, pid, value = p.parse_value(args)
                with self._lock:
                    self._mirror_mix(track, pid, value)
                self.notify("mixer", track)
            elif cmd == p.RELOAD:
                # A load or a Track chosen on the Synth: read everything again, once.
                self.link.submit(self._read_all, key="reload")
        except p.ProtocolError:
            pass

    def _settle(self, pid: int, value: int) -> None:
        """The value the Synth took for our own write (it clamps)."""
        with self._lock:
            changed = self._view.values.get(pid) != value
            self._view.values[pid] = value
            self._mirror_mix(self._view.selected, pid, value)
        if changed:
            self.notify("value", pid)

    def _mirror_mix(self, track: int, pid: int, value: int) -> bool:
        """Keep the mixer in step with level, pan and mute. Call with the lock held."""
        tracks = self._view.tracks
        if track >= len(tracks):
            return False
        if pid == p.P_LEVEL:
            tracks[track].level = value
        elif pid == p.P_PAN:
            tracks[track].pan = value
        elif pid == p.P_MUTE:
            tracks[track].mute = bool(value)
        else:
            return False
        if track == self._view.selected:
            self._view.values[pid] = value
        return True
