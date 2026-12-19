"""The Panel: the Synth's sound and mixer, shown and changed from the desk.

It draws its own view of the Synth's values (docs/adr/0002). Names, units and value lists are the
Synth's own (DESC), so the Panel speaks its words. A control under the user's hand ignores values
coming from the Synth; when it is let go, it shows the Synth's latest value.
"""

from __future__ import annotations

import math

from PyQt6.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPen
from PyQt6.QtWidgets import (
    QComboBox, QFrame, QHBoxLayout, QInputDialog, QLabel, QPushButton, QSizePolicy,
    QTabWidget, QVBoxLayout, QWidget,
)

from . import protocol as p
from .remote import Remote, View
from .widgets import DIM, GRID, PANEL, TEXT, WAVE

ARC_START, ARC_SPAN = 225.0, -270.0  # degrees: from lower left, clockwise to lower right


class Knob(QWidget):
    """A rotary control: drag up / down, scroll, or double-click to type a value."""

    moved = pyqtSignal(int)

    def __init__(self, desc: p.Desc, value: int, label: str | None = None) -> None:
        super().__init__()
        self.desc = desc
        self.label = label or desc.label
        self._value = desc.clamp(value)
        self._pending: int | None = None
        self._drag: tuple[float, int] | None = None
        self.setFixedSize(68, 78)
        self.setCursor(Qt.CursorShape.SizeVerCursor)
        self.setToolTip(f"{desc.label}: drag up or down, scroll, or double-click to type")

    @property
    def held(self) -> bool:
        return self._drag is not None

    def value(self) -> int:
        return self._value

    def show_value(self, value: int) -> None:
        """A value from the Synth: shown now, or when the user lets go."""
        if self.held:
            self._pending = value
        else:
            self._value = value
            self.update()

    def _set(self, value: int) -> None:
        value = self.desc.clamp(value)
        if value != self._value:
            self._value = value
            self.update()
            self.moved.emit(value)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag = (event.position().y(), self._value)
            self._pending = None

    def mouseMoveEvent(self, event) -> None:
        if self._drag is None:
            return
        y0, v0 = self._drag
        span = self.desc.max - self.desc.min
        pixels = 600 if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 150  # Shift: fine
        self._set(v0 + round((y0 - event.position().y()) * span / pixels))

    def mouseReleaseEvent(self, _event) -> None:
        self._drag = None
        if self._pending is not None:
            self._value, self._pending = self._pending, None
            self.update()

    def wheelEvent(self, event) -> None:
        steps = event.angleDelta().y() // 120 or (1 if event.angleDelta().y() > 0 else -1)
        self._set(self._value + steps)

    def mouseDoubleClickEvent(self, _event) -> None:
        self._drag = None
        value, ok = QInputDialog.getInt(self, self.label, f"{self.label} ({self.desc.min} … {self.desc.max}):",
                                        self._value, self.desc.min, self.desc.max)
        if ok:
            self._set(value)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        w = self.width()
        size = 40
        ring = QRectF((w - size) / 2, 14, size, size)
        span = max(self.desc.max - self.desc.min, 1)
        frac = (self._value - self.desc.min) / span
        painter.setPen(QPen(GRID, 4, cap=Qt.PenCapStyle.RoundCap))
        painter.drawArc(ring, int(ARC_START * 16), int(ARC_SPAN * 16))
        # Bipolar values grow from the middle, the others from the left.
        zero = (0 - self.desc.min) / span if self.desc.min < 0 < self.desc.max else 0.0
        color = WAVE if self.isEnabled() else DIM
        painter.setPen(QPen(color, 4, cap=Qt.PenCapStyle.RoundCap))
        start = ARC_START + ARC_SPAN * zero
        painter.drawArc(ring, int(start * 16), int(ARC_SPAN * (frac - zero) * 16))
        angle = math.radians(ARC_START + ARC_SPAN * frac)
        center = ring.center()
        tip = QPointF(center.x() + math.cos(angle) * 13, center.y() - math.sin(angle) * 13)
        painter.setPen(QPen(TEXT if self.isEnabled() else DIM, 2, cap=Qt.PenCapStyle.RoundCap))
        painter.drawLine(center, tip)
        painter.setPen(DIM)
        painter.drawText(QRectF(0, 0, w, 14), Qt.AlignmentFlag.AlignCenter, self.label)
        painter.setPen(TEXT if self.isEnabled() else DIM)
        painter.drawText(QRectF(0, 58, w, 18), Qt.AlignmentFlag.AlignCenter, self.desc.text(self._value))


class Choice(QWidget):
    """A parameter with named values (the Synth's enum): a drop-down."""

    moved = pyqtSignal(int)

    def __init__(self, desc: p.Desc, value: int) -> None:
        super().__init__()
        self.desc = desc
        self.box = QComboBox()
        self.box.addItems(desc.names)
        self.box.setMaxVisibleItems(16)
        self.show_value(value)
        self.box.activated.connect(lambda i: self.moved.emit(desc.min + i))
        label = QLabel(desc.label)
        label.setObjectName("dim")
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        layout.addWidget(label)
        layout.addWidget(self.box)
        self.setFixedWidth(max(96, min(140, 12 + 8 * max((len(n) for n in desc.names), default=4))))

    @property
    def held(self) -> bool:
        return self.box.view().isVisible()

    def show_value(self, value: int) -> None:
        if not self.held:
            self.box.setCurrentIndex(value - self.desc.min)


class Toggle(QWidget):
    """An on / off parameter."""

    moved = pyqtSignal(int)

    def __init__(self, desc: p.Desc, value: int) -> None:
        super().__init__()
        self.desc = desc
        self.button = QPushButton(desc.label)
        self.button.setCheckable(True)
        self.button.setChecked(bool(value))
        self.button.clicked.connect(lambda on: self.moved.emit(int(on)))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 16, 0, 0)
        layout.addWidget(self.button)

    held = False

    def show_value(self, value: int) -> None:
        self.button.setChecked(bool(value))


def control_for(desc: p.Desc, value: int) -> Knob | Choice | Toggle:
    if desc.fmt == p.F_ONOFF or (desc.fmt == p.F_ENUM and desc.min == 0 and desc.max == 1
                                 and desc.names[:2] in (("OFF", "ON"),)):
        return Toggle(desc, value)
    if desc.fmt == p.F_ENUM and desc.names:
        return Choice(desc, value)
    return Knob(desc, value)


class MixerStrip(QFrame):
    """One Track: select it, and its level, pan and mute."""

    def __init__(self, track: int) -> None:
        super().__init__()
        self.track = track
        self.setObjectName("strip")
        self.select = QPushButton(f"T{track + 1}")
        self.select.setCheckable(True)
        self.select.setToolTip(f"Select Track {track + 1} on the Synth")
        self.engine = QLabel("")
        self.engine.setObjectName("dim")
        self.engine.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.mute = QPushButton("M")
        self.mute.setObjectName("mute")
        self.mute.setCheckable(True)
        self.mute.setToolTip("Mute this Track")
        self.level: Knob | None = None
        self.pan: Knob | None = None
        self.layout_ = QVBoxLayout(self)
        self.layout_.setContentsMargins(4, 4, 4, 4)
        self.layout_.setSpacing(2)
        self.layout_.addWidget(self.select)
        self.layout_.addWidget(self.engine)
        self.knobs = QVBoxLayout()
        self.layout_.addLayout(self.knobs)
        self.layout_.addWidget(self.mute)

    def set_knobs(self, level: Knob, pan: Knob) -> None:
        for old in (self.level, self.pan):
            if old is not None:
                old.deleteLater()
        self.level, self.pan = level, pan
        self.knobs.addWidget(level, alignment=Qt.AlignmentFlag.AlignHCenter)
        self.knobs.addWidget(pan, alignment=Qt.AlignmentFlag.AlignHCenter)


class Panel(QFrame):
    """Shows a Remote's View and turns the user's moves into changes on the Synth."""

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("bar")
        self.remote: Remote | None = None
        self._controls: dict[int, Knob | Choice | Toggle] = {}
        self._sections: list[tuple[str, list[int]]] = []
        self._view = View()

        self.reason = QLabel("Plug in the Synth to see its sound here.")
        self.reason.setObjectName("dim")

        self.engine = QComboBox()
        self.engine.setToolTip("The selected Track's engine (switching loads its first preset)")
        self.engine.activated.connect(self._engine_chosen)
        self.sound = QComboBox()
        self.sound.setMinimumWidth(180)
        self.sound.setMaxVisibleItems(24)
        self.sound.setToolTip("The selected Track's preset: factory presets, then your user presets")
        self.sound.activated.connect(self._sound_chosen)
        self.prev_btn = QPushButton("◀")
        self.next_btn = QPushButton("▶")
        for btn, step, tip in ((self.prev_btn, -1, "Previous preset"), (self.next_btn, 1, "Next preset")):
            btn.setObjectName("small")
            btn.setToolTip(tip)
            btn.clicked.connect(lambda _=False, s=step: self._step_sound(s))
        self.bpm_holder = QHBoxLayout()
        self.bpm: Knob | None = None

        top = QHBoxLayout()
        title = QLabel("PANEL")
        title.setObjectName("dim")
        title.setStyleSheet("letter-spacing: 2px; font-weight: 600;")
        top.addWidget(title)
        top.addSpacing(10)
        top.addWidget(self.engine)
        top.addWidget(self.prev_btn)
        top.addWidget(self.sound)
        top.addWidget(self.next_btn)
        top.addSpacing(10)
        top.addWidget(self.reason, 1)

        self.strips = [MixerStrip(t) for t in range(4)]
        mixer = QHBoxLayout()
        mixer.setSpacing(4)
        for strip in self.strips:
            strip.select.clicked.connect(lambda _=False, t=strip.track: self._select(t))
            strip.mute.clicked.connect(lambda on, t=strip.track: self._mix(t, p.P_MUTE, int(on)))
            mixer.addWidget(strip)
        mixer.addLayout(self.bpm_holder)

        self.tabs = QTabWidget()
        self.tabs.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

        body = QHBoxLayout()
        body.addLayout(mixer)
        body.addSpacing(8)
        body.addWidget(self.tabs, 1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.addLayout(top)
        layout.addLayout(body)
        self._set_enabled(False)

    # From the window -----------------------------------------------------------------

    def set_remote(self, remote: Remote | None) -> None:
        self.remote = remote
        if remote is None:
            self.show_problem("Plug in the Synth to see its sound here.")

    def show_problem(self, text: str | None) -> None:
        """Why the Panel cannot work (greyed), or None once it does."""
        self.reason.setText(text or "")
        if text:
            self._set_enabled(False)

    def show_all(self) -> None:
        if self.remote is None:
            return
        view = self.remote.view()
        if not view.ready:
            return
        self._view = view
        self._set_enabled(True)
        self._fill_sounds(view)
        self._fill_mixer(view)
        self._fill_bpm(view)
        sections = view.sections()
        descs = {pid: view.descs[pid] for _, rows in sections for row in rows for pid in row}
        if sections != self._sections or any(
                c.desc != descs.get(pid) for pid, c in self._controls.items()):
            self._build_tabs(view, sections)
        else:
            for pid, control in self._controls.items():
                control.show_value(view.values.get(pid, 0))

    def show_value(self, pid: int) -> None:
        if self.remote is None:
            return
        view = self.remote.view()
        if pid in self._controls:
            self._controls[pid].show_value(view.values.get(pid, 0))

    def show_mixer(self, track: int) -> None:
        if self.remote is None:
            return
        view = self.remote.view()
        if track < len(view.tracks):
            self._show_strip(self.strips[track], view.tracks[track])

    def show_bpm(self) -> None:
        if self.remote is not None and self.bpm is not None:
            self.bpm.show_value(self.remote.view().bpm)

    # Building --------------------------------------------------------------------------

    def _set_enabled(self, on: bool) -> None:
        for w in (self.engine, self.sound, self.prev_btn, self.next_btn, self.tabs, *self.strips):
            w.setEnabled(on)
        if self.bpm is not None:
            self.bpm.setEnabled(on)

    def _build_tabs(self, view: View, sections: list[tuple[str, list[list[int]]]]) -> None:
        current = self.tabs.tabText(self.tabs.currentIndex()) if self.tabs.count() else ""
        # The engine's tab is named after the engine: keep it chosen across an engine change.
        was_engine = bool(self._sections) and current == self._sections[0][0]
        self.tabs.clear()
        self._controls.clear()
        self._sections = sections
        for title, rows in sections:
            page = QWidget()
            column = QVBoxLayout(page)
            column.setContentsMargins(6, 6, 6, 6)
            column.setSpacing(4)
            for row in rows:
                line = QHBoxLayout()
                line.setSpacing(6)
                for pid in row:
                    control = control_for(view.descs[pid], view.values.get(pid, 0))
                    control.moved.connect(lambda value, pid=pid: self._param(pid, value))
                    line.addWidget(control, alignment=Qt.AlignmentFlag.AlignTop)
                    self._controls[pid] = control
                line.addStretch(1)
                column.addLayout(line)
            column.addStretch(1)
            self.tabs.addTab(page, title)
        titles = [t for t, _ in sections]
        if was_engine:
            self.tabs.setCurrentIndex(0)
        elif current in titles:
            self.tabs.setCurrentIndex(titles.index(current))

    def _fill_sounds(self, view: View) -> None:
        self.engine.clear()
        for e in view.engine_choices():
            self.engine.addItem(view.engines[e], e)
        if self.engine.findData(view.engine) == -1:  # SLOOP's drum track: no engine to switch to or from
            self.engine.addItem(view.engine_name(view.engine), view.engine)
        self.engine.setCurrentIndex(self.engine.findData(view.engine))
        self.engine.setEnabled(view.engine < len(view.engines))
        self.sound.clear()
        sounds = view.sounds()
        for label, what in sounds:
            self.sound.addItem(label, what)
        if view.preset < len(view.factory):
            self.sound.setCurrentIndex(view.preset)
        else:  # a user preset or an edited sound: the Synth does not say which
            self.sound.setCurrentIndex(-1)
            self.sound.setPlaceholderText("(own sound)")
        has = bool(sounds)
        self.prev_btn.setEnabled(has)
        self.next_btn.setEnabled(has)

    def _fill_mixer(self, view: View) -> None:
        level_desc, pan_desc = view.descs.get(p.P_LEVEL), view.descs.get(p.P_PAN)
        for strip, track in zip(self.strips, view.tracks):
            strip.select.setChecked(strip.track == view.selected)
            if level_desc is not None and pan_desc is not None and (
                    strip.level is None or strip.level.desc != level_desc or strip.pan.desc != pan_desc):
                level, pan = Knob(level_desc, track.level, "LEVEL"), Knob(pan_desc, track.pan, "PAN")
                level.moved.connect(lambda v, t=strip.track: self._mix(t, p.P_LEVEL, v))
                pan.moved.connect(lambda v, t=strip.track: self._mix(t, p.P_PAN, v))
                strip.set_knobs(level, pan)
            self._show_strip(strip, track)
        for strip in self.strips[len(view.tracks):]:
            strip.setVisible(False)

    def _show_strip(self, strip: MixerStrip, track) -> None:
        strip.engine.setText(self._view.engine_name(track.engine))
        strip.mute.setChecked(track.mute)
        if strip.level is not None:
            strip.level.show_value(track.level)
            strip.pan.show_value(track.pan)

    def _fill_bpm(self, view: View) -> None:
        if view.bpm_desc is None:
            return
        if self.bpm is None or self.bpm.desc != view.bpm_desc:
            if self.bpm is not None:
                self.bpm.deleteLater()
            self.bpm = Knob(view.bpm_desc, view.bpm, "TEMPO")
            self.bpm.setToolTip("The Synth's tempo: drag, scroll, or double-click to type")
            self.bpm.moved.connect(lambda v: self.remote and self.remote.set_bpm(v))
            self.bpm_holder.addWidget(self.bpm, alignment=Qt.AlignmentFlag.AlignTop)
        self.bpm.show_value(view.bpm)

    # The user's moves ----------------------------------------------------------------

    def _param(self, pid: int, value: int) -> None:
        if self.remote is not None:
            self.remote.set_param(pid, value)

    def _mix(self, track: int, pid: int, value: int) -> None:
        if self.remote is not None:
            self.remote.set_mix(track, pid, value)

    def _select(self, track: int) -> None:
        for strip in self.strips:  # at once; the Synth's answer confirms it
            strip.select.setChecked(strip.track == track)
        if self.remote is not None:
            self.remote.select_track(track)

    def _engine_chosen(self, index: int) -> None:
        engine = self.engine.itemData(index)
        if self.remote is not None and engine is not None and engine != self._view.engine:
            self.remote.set_engine(engine)

    def _sound_chosen(self, index: int) -> None:
        what = self.sound.itemData(index)
        if self.remote is not None and what is not None:
            self.remote.load_sound(what)

    def _step_sound(self, step: int) -> None:
        count = self.sound.count()
        if not count:
            return
        index = self.sound.currentIndex()
        index = (0 if step > 0 else count - 1) if index < 0 else (index + step) % count
        self.sound.setCurrentIndex(index)
        self._sound_chosen(index)
