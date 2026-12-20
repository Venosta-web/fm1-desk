"""The Take timeline's beat ruler, navigation and section controls."""

import json
import wave
from pathlib import Path

from PyQt6.QtCore import QSettings, QSignalBlocker, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QApplication, QDoubleSpinBox, QHBoxLayout, QLabel, QPushButton, QScrollBar, QVBoxLayout, QWidget,
)

from .smf import DEFAULT_BPM
from .takes import Section
from .waveform import time_text
from .widgets import WaveformView


def section_key(path: Path) -> str | None:
    """A rename keeps the WAV's identity. Reusing its name starts a fresh Take."""
    try:
        info = path.stat()
    except OSError:
        return None
    return f"sections/{info.st_ino}-{info.st_mtime_ns}-{info.st_size}"


def _saved_timeline(value: str) -> dict:
    """Older entries only contain In, Out and Loop."""
    if not value:
        return {}
    try:
        data = json.loads(value)
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _saved_section(path: Path, data: dict) -> tuple[float, Section, bool] | None:
    """Validate the markers against the WAV header before starting playback."""
    if "in" not in data:
        return None
    try:
        start, end, loop = data["in"], data["out"], data["loop"]
        if type(start) not in (float, int) or type(end) not in (float, int) or not isinstance(loop, bool):
            return None
        section = Section(start, end)
        with wave.open(str(path), "rb") as wav:
            rate, total = wav.getframerate(), wav.getnframes()
        section.frames(rate, total)
        return total / rate, section, loop
    except (OSError, EOFError, wave.Error, KeyError, TypeError, ValueError, OverflowError):
        return None  # A damaged setting must not prevent opening a Take.


def _button(text: str, tip: str, slot=None) -> QPushButton:
    button = QPushButton(text)
    button.setObjectName("small")
    button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    button.setToolTip(tip)
    if slot is not None:
        button.clicked.connect(slot)
    return button


class SectionHandle(QLabel):
    """A stable drag target even when the marked audio is only a few pixels wide."""

    drag_requested = pyqtSignal()

    def __init__(self) -> None:
        super().__init__("⠿  Drag WAV")
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setToolTip("Drag the marked section into another app as a WAV")
        self.setStyleSheet("""
            QLabel { color: #88dfcc; padding: 3px 8px; border: 1px dashed #477c75; border-radius: 4px; }
            QLabel:hover { background: #1f4a45; border-color: #88dfcc; }
        """)
        self._press = None

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._press = event.pos()

    def mouseMoveEvent(self, event) -> None:
        if (self._press is not None and event.buttons() & Qt.MouseButton.LeftButton
                and (event.pos() - self._press).manhattanLength() >= QApplication.startDragDistance()):
            self._press = None
            self.drag_requested.emit()

    def mouseReleaseEvent(self, event) -> None:
        self._press = None


class TakeTimeline(QWidget):
    extract_requested = pyqtSignal()
    mp3_requested = pyqtSignal()
    drag_requested = pyqtSignal()

    def __init__(self, settings: QSettings) -> None:
        super().__init__()
        self._settings = settings
        self._section_key: str | None = None
        self._custom_bpm: float | None = None
        self.wave = WaveformView()
        self._extracting = self._exporting = False

        self.header = QWidget()
        top = QHBoxLayout(self.header)
        top.setContentsMargins(0, 0, 0, 0)
        title = QLabel("BARS & BEATS")
        title.setStyleSheet("color: #98a2b3; letter-spacing: 1px; font-weight: 600;")
        top.addWidget(title)
        top.addSpacing(6)
        self.tempo = QDoubleSpinBox()
        self.tempo.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
        self.tempo.setRange(20, 400)
        self.tempo.setValue(DEFAULT_BPM)
        self.tempo.setSuffix(" BPM")
        self.tempo.setToolTip("Ruler tempo for this Take. Leaves playback speed and the Synth unchanged.")
        self.tempo.setKeyboardTracking(False)
        self.tempo.valueChanged.connect(self._tempo_changed)
        top.addWidget(self.tempo)
        top.addWidget(QLabel("4/4"))
        top.addSpacing(6)
        self.snap = _button("Snap", "Snap markers and seeks to the nearest beat", self._grid_edited)
        self.snap.setCheckable(True)
        top.addWidget(self.snap)
        self.loop = _button("Loop", "Repeat the marked section during playback (L)")
        self.loop.setCheckable(True)
        top.addWidget(self.loop)
        top.addStretch()
        self.position = QLabel()
        self.position.setStyleSheet("color: #a4afbe;")
        self.position.setToolTip("Bar and beat at the pointer or playhead")
        top.addWidget(self.position)
        top.addSpacing(8)
        self.minus = _button("−", "Zoom out", lambda: self.wave.zoom(0.5))
        self.plus = _button("+", "Zoom in, or scroll over the waveform", lambda: self.wave.zoom(2))
        self.fit = _button("Fit", "Show the whole Take", lambda: self.wave.set_view(0, self.wave.duration))
        for button in (self.minus, self.plus, self.fit):
            top.addWidget(button)

        self.scroll = QScrollBar(Qt.Orientation.Horizontal)
        self.scroll.setObjectName("timeline")
        self.scroll.setFixedHeight(9)
        self.scroll.valueChanged.connect(lambda ms: self.wave.set_view(ms / 1000, self.wave.span))
        self.footer = QWidget()
        bar = QHBoxLayout(self.footer)
        bar.setContentsMargins(0, 0, 0, 0)
        self.mark_in = _button("Set In", "Set In at the playhead (I)", lambda: self.wave.set_marker(True))
        self.mark_out = _button("Set Out", "Set Out at the playhead (O)", lambda: self.wave.set_marker(False))
        self.length = QLabel()
        self.length.setStyleSheet("color: #a4afbe;")
        self.clear = _button("Clear", "Remove both markers (Esc)", self.wave.clear_section)
        self.drag_handle = SectionHandle()
        self.drag_handle.drag_requested.connect(self.drag_requested)
        self.wave.drag_requested.connect(self.drag_requested)
        self.extract = _button("Extract Take", "Save the marked audio and MIDI as a new Take",
                               lambda: self.extract_requested.emit())
        self.extract.setObjectName("extract")
        self.mp3 = _button("MP3…", "Export only the marked audio as MP3", lambda: self.mp3_requested.emit())
        bar.addWidget(self.mark_in)
        bar.addWidget(self.mark_out)
        bar.addSpacing(4)
        bar.addWidget(self.length, 1)
        bar.addWidget(self.clear)
        bar.addWidget(self.drag_handle)
        bar.addWidget(self.extract)
        bar.addWidget(self.mp3)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        layout.addWidget(self.header)
        layout.addWidget(self.wave, 1)
        layout.addWidget(self.scroll)
        layout.addWidget(self.footer)
        self.wave.section_changed.connect(self._show_section)
        self.wave.section_edited.connect(self._save_timeline)
        self.loop.clicked.connect(self._save_timeline)
        self.wave.view_changed.connect(self._show_view)
        self.wave.cursor_changed.connect(self._show_position)
        self._show_view()
        self._show_section()

    def unload_take(self) -> None:
        # A typed BPM may still be waiting for Enter or a focus change.
        self.tempo.interpretText()
        self._section_key = None

    def load_take(self, path: Path) -> None:
        self.unload_take()
        # A double-click can start playback before the waveform worker finishes.
        self._section_key = section_key(path)
        value = self._settings.value(self._section_key, "") if self._section_key else ""
        data = _saved_timeline(value)
        bpm = data.get("bpm")
        valid = type(bpm) in (float, int) and self.tempo.minimum() <= bpm <= self.tempo.maximum()
        self._custom_bpm = bpm if valid else None
        self.snap.setChecked(data.get("snap") is True)
        self._set_tempo(self._custom_bpm or DEFAULT_BPM)
        seconds, section, loop = _saved_section(path, data) or (0.0, None, False)
        self.wave.show_take([], path.name, seconds, section)
        self.loop.setChecked(loop)

    def _save_timeline(self) -> None:
        if self._section_key is None:
            return
        data = {}
        if self._custom_bpm is not None:
            data["bpm"] = self._custom_bpm
        if self.snap.isChecked():
            data["snap"] = True
        section = self.wave.section
        if section is not None:
            data.update({"in": section.start, "out": section.end, "loop": self.loop.isChecked()})
        if data:
            self._settings.setValue(self._section_key, json.dumps(data))
        else:
            self._settings.remove(self._section_key)

    def set_midi_tempo(self, bpm: float) -> None:
        # A saved override or an edit during waveform loading takes precedence.
        if self._custom_bpm is None and not self.tempo.lineEdit().isModified():
            self._set_tempo(bpm)

    def _set_tempo(self, bpm: float) -> None:
        with QSignalBlocker(self.tempo):
            self.tempo.setValue(bpm)
        self._show_grid()

    def _tempo_changed(self, bpm: float) -> None:
        self._custom_bpm = bpm
        self._grid_edited()

    def _grid_edited(self) -> None:
        self._show_grid()
        self._save_timeline()

    def _show_grid(self) -> None:
        self.wave.bpm = self.tempo.value()
        self.wave.snap = self.snap.isChecked()
        self._show_position(self.wave.cursor_time())
        self.wave.update()

    def _show_position(self, seconds: float) -> None:
        bar, beat = divmod(int(seconds * self.wave.bpm / 60 + 1e-9), 4)
        self.position.setText(f"Bar {bar + 1}   Beat {beat + 1}     {time_text(seconds)}")

    def _show_view(self) -> None:
        wave = self.wave
        self._show_position(wave.cursor_time())
        self.header.setVisible(wave.duration > 0)
        self.footer.setVisible(wave.duration > 0)
        zoomed = wave.span < wave.duration
        self.minus.setEnabled(zoomed)
        self.fit.setEnabled(zoomed)
        self.plus.setEnabled(wave.span > 0.25)
        self.scroll.setVisible(zoomed)
        self.scroll.blockSignals(True)
        self.scroll.setRange(0, round((wave.duration - wave.span) * 1000))
        self.scroll.setPageStep(round(wave.span * 1000))
        self.scroll.setSingleStep(max(1, round(wave.span * 50)))
        self.scroll.setValue(round(wave.start * 1000))
        self.scroll.blockSignals(False)

    def set_busy(self, extracting: bool, exporting: bool) -> None:
        self._extracting, self._exporting = extracting, exporting
        self._show_section()

    def _show_section(self) -> None:
        section = self.wave.section
        self.mark_in.setText(f"In   {time_text(section.start)}" if section else "Set In")
        self.mark_out.setText(f"Out   {time_text(section.end)}" if section else "Set Out")
        self.length.setText(f"Length  {time_text(section.duration)}" if section else "Drag to mark a section")
        self.clear.setEnabled(section is not None)
        self.loop.setEnabled(section is not None)
        if section is None:
            self.loop.setChecked(False)
        self.drag_handle.setVisible(section is not None)
        self.extract.setText("Extracting…" if self._extracting else "Extract Take")
        self.extract.setEnabled(section is not None and not self._extracting)
        self.mp3.setEnabled(section is not None and not self._exporting)
