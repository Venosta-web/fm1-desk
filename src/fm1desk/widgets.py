"""DAW-style pieces of the window: the waveform lane, the stereo meter and the time display."""

from __future__ import annotations

import math
from pathlib import Path

from PyQt6.QtCore import QMimeData, QRectF, Qt, QUrl, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPen
from PyQt6.QtWidgets import QApplication, QLabel, QListWidget, QSizePolicy, QWidget

from .smf import DEFAULT_BPM
from .takes import Section
from .waveform import beat_ticks, time_ticks, to_db

BG = QColor("#16181d")
PANEL = QColor("#1f2229")
GRID = QColor("#2c3039")
TEXT = QColor("#c9ced8")
DIM = QColor("#6b7280")
WAVE = QColor("#5fb3a8")
WAVE_REC = QColor("#e0605a")
PLAYHEAD = QColor("#f4c95d")

STYLE = """
QWidget { background: #16181d; color: #c9ced8; font-size: 10pt; }
QFrame#bar { background: #1f2229; border-radius: 6px; }
QPushButton {
    background: #262a33; border: 1px solid #333844; border-radius: 5px;
    padding: 6px 12px; color: #c9ced8;
}
QPushButton:hover { background: #2e333d; }
QPushButton:disabled { color: #4b5160; border-color: #262a33; }
QPushButton:checked { background: #1f4a45; border-color: #5fb3a8; color: #e6fffb; }
QPushButton#transport { font-size: 15pt; min-width: 44px; padding: 4px 10px; }
QPushButton#rec { font-size: 15pt; min-width: 44px; padding: 4px 10px; color: #e0605a; }
QPushButton#rec:checked { background: #5a1f1d; border-color: #e0605a; color: #ffd9d6; }
QPushButton#keep {
    min-width: 92px; padding: 4px 10px; color: #f4c95d;
    border-top-right-radius: 0; border-bottom-right-radius: 0;
}
QPushButton#keepmenu {
    padding: 4px 6px; border-left: none; border-top-left-radius: 0; border-bottom-left-radius: 0;
}
QLabel#dim { color: #6b7280; }
QListWidget {
    background: #1f2229; border: none; border-radius: 6px; padding: 4px; outline: 0;
}
QListWidget::item { padding: 6px 8px; border-radius: 4px; color: #c9ced8; }
QListWidget::item:hover { background: #262a33; }
QListWidget::item:selected { background: #1f4a45; color: #e6fffb; }
QLabel#status { color: #8a93a3; }
QFrame#bar QWidget { background: transparent; }
QFrame#strip { background: #191b21; border-radius: 5px; }
QFrame#bar QPushButton { background: #262a33; }
QFrame#bar QPushButton:checked { background: #1f4a45; }
QPushButton#small { padding: 4px 8px; }
QPushButton#extract { padding: 4px 10px; }
QPushButton#extract:enabled { color: #e6fffb; background: #1f4a45; border-color: #5fb3a8; }
QPushButton#extract:hover { background: #28645c; }
QDoubleSpinBox { background: #1f2229; border: 1px solid #333844; border-radius: 4px; padding: 3px 5px; }
QScrollBar#timeline:horizontal { background: #1f2229; border-radius: 4px; }
QScrollBar#timeline::handle:horizontal { background: #485865; border-radius: 4px; min-width: 24px; }
QScrollBar#timeline::handle:horizontal:hover { background: #5fb3a8; }
QScrollBar#timeline::add-line:horizontal, QScrollBar#timeline::sub-line:horizontal { width: 0; }
QScrollBar#timeline::add-page:horizontal, QScrollBar#timeline::sub-page:horizontal { background: none; }
QPushButton#mute:checked { background: #5a4a1d; border-color: #f4c95d; color: #fff4d6; }
QComboBox {
    background: #262a33; border: 1px solid #333844; border-radius: 5px; padding: 4px 8px; color: #c9ced8;
}
QComboBox:disabled { color: #4b5160; }
QComboBox QAbstractItemView { background: #1f2229; selection-background-color: #1f4a45; }
QTabWidget::pane { border: none; background: #191b21; border-radius: 5px; }
QTabBar::tab {
    background: transparent; color: #6b7280; padding: 5px 12px; letter-spacing: 1px; font-weight: 600;
}
QTabBar::tab:selected { color: #e6fffb; border-bottom: 2px solid #5fb3a8; }
QTabBar::tab:disabled { color: #3a3f4a; }
"""


class TakeList(QListWidget):
    """Offer saved WAV files to other apps, keeping the originals in the Takes folder."""

    def __init__(self) -> None:
        super().__init__()
        self.setDragDropMode(self.DragDropMode.DragOnly)
        self.setSelectionMode(self.SelectionMode.ExtendedSelection)

    def selected_path(self) -> Path | None:
        """Actions on one Take are available only with a single selection."""
        items = self.selectedItems()
        if len(items) != 1:
            return None
        path = items[0].data(Qt.ItemDataRole.UserRole)
        return Path(path) if path else None

    def mimeTypes(self) -> list[str]:
        return ["text/uri-list"]

    def mimeData(self, items) -> QMimeData | None:
        urls = []
        for item in items:
            path = item.data(Qt.ItemDataRole.UserRole)
            if path and Path(path).is_file():
                urls.append(QUrl.fromLocalFile(path))
        if not urls:
            return None
        data = QMimeData()
        data.setUrls(urls)
        return data

    def startDrag(self, supported_actions) -> None:
        super().startDrag(Qt.DropAction.CopyAction)


class TimeDisplay(QLabel):
    """The transport's clock: m:ss.t, red while recording."""

    def __init__(self) -> None:
        super().__init__("0:00.0")
        font = QFont("monospace")
        font.setStyleHint(QFont.StyleHint.Monospace)
        font.setPointSize(22)
        font.setBold(True)
        self.setFont(font)
        self.setMinimumWidth(150)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.show_time(0.0, recording=False)

    def show_time(self, seconds: float, recording: bool) -> None:
        tenths = int(seconds * 10)
        m, rest = divmod(tenths, 600)
        self.setText(f"{m}:{rest // 10:02d}.{rest % 10}")
        color = "#e0605a" if recording else "#f4c95d"
        self.setStyleSheet(f"color: {color}; background: #101216; border-radius: 6px; padding: 4px 10px;")


class StereoMeter(QWidget):
    """Two horizontal bars, L and R, from -60 dB to 0 dB, with falling bars and peak holds."""

    FLOOR = -60.0

    def __init__(self) -> None:
        super().__init__()
        self.setMinimumHeight(30)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._shown = [self.FLOOR, self.FLOOR]
        self._hold = [self.FLOOR, self.FLOOR]
        self._hold_age = [0, 0]

    def push(self, levels: list[float]) -> None:
        """Called every meter tick with the loudest level (0..1) per channel since the last tick."""
        for i in range(2):
            level = levels[min(i, len(levels) - 1)] if levels else 0.0
            db = max(to_db(level), self.FLOOR)
            self._shown[i] = db if db > self._shown[i] else max(self._shown[i] - 1.2, db)
            if db >= self._hold[i]:
                self._hold[i], self._hold_age[i] = db, 0
            else:
                self._hold_age[i] += 1
                if self._hold_age[i] > 40:
                    self._hold[i] = max(self._hold[i] - 1.5, self.FLOOR)
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        w, h = self.width(), self.height()
        label_w = 14
        lane_h = (h - 2) / 2
        grad = QLinearGradient(label_w, 0, w, 0)
        grad.setColorAt(0.0, QColor("#3f9d7a"))
        grad.setColorAt(0.75, QColor("#a7c957"))
        grad.setColorAt(0.9, QColor("#f4c95d"))
        grad.setColorAt(1.0, QColor("#e0605a"))
        for i, name in enumerate("LR"):
            y = i * (lane_h + 2)
            p.setPen(DIM)
            p.drawText(QRectF(0, y, label_w, lane_h), Qt.AlignmentFlag.AlignCenter, name)
            lane = QRectF(label_w, y, w - label_w, lane_h)
            p.fillRect(lane, PANEL)
            frac = (self._shown[i] - self.FLOOR) / -self.FLOOR
            p.fillRect(QRectF(lane.x(), y, lane.width() * frac, lane_h), grad)
            hold = (self._hold[i] - self.FLOOR) / -self.FLOOR
            if hold > 0:
                x = lane.x() + lane.width() * hold
                p.fillRect(QRectF(x - 1, y, 2, lane_h), TEXT)
        p.setPen(QPen(BG, 1))
        for db in (-48, -36, -24, -12, -6):  # scale ticks
            x = label_w + (w - label_w) * (db - self.FLOOR) / -self.FLOOR
            p.drawLine(int(x), 0, int(x), h)


class WaveformView(QWidget):
    """The Take lane. Markers stay in seconds as the view, tempo and playhead change."""

    seek_requested = pyqtSignal(float)  # fraction of the full Take
    section_changed = pyqtSignal()
    section_edited = pyqtSignal()  # a completed user edit, never a Take change
    drag_requested = pyqtSignal()
    view_changed = pyqtSignal()
    cursor_changed = pyqtSignal(float)
    RULER = 26
    FOOTER = 22

    def __init__(self) -> None:
        super().__init__()
        self.setMinimumHeight(140)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMouseTracking(True)
        self._empty = "No Take yet: press ● to record"
        self.bpm = DEFAULT_BPM
        self.snap = False
        self.section: Section | None = None
        self.show_take([], "")

    def show_take(self, columns: list[float], title: str, seconds: float = 0.0,
                  section: Section | None = None) -> None:
        self._columns, self._title = columns, title
        self._recording = False
        self._position = 0.0
        self._hover_x = None
        self.duration = seconds
        self._anchor = None
        self._peaks = []
        self.section = section
        self.section_changed.emit()
        self.set_view(0, seconds)
        self.setToolTip(
            "Click to seek or drag to mark a section. Drag the highlighted audio into another app.\n"
            "Drag on the ruler to mark a new section. Scroll to zoom." if seconds else ""
        )

    def set_columns(self, columns: list[float]) -> None:
        """Finish drawing without disturbing playback or edits made while loading."""
        self._columns = columns
        self._peaks = []
        self.update()

    def show_recording(self, columns: list[float]) -> None:
        self.show_take(columns, "Recording…")
        self._recording = True
        self.update()

    def set_position(self, fraction: float) -> None:
        self._position = min(max(fraction, 0.0), 1.0)
        if self._hover_x is None:
            self.cursor_changed.emit(self.cursor_time())
        self.update()

    def set_empty_text(self, text: str) -> None:
        self._empty = text
        self.update()

    def set_view(self, start: float, span: float) -> None:
        self.span = min(self.duration, max(0.25, span))
        self.start = min(max(0.0, start), self.duration - self.span)
        self._peaks = []
        self.view_changed.emit()
        self.update()

    def zoom(self, factor: float, focus: float = 0.5) -> None:
        span = min(self.duration, max(0.25, self.span / factor))
        self.set_view(self.start + focus * (self.span - span), span)

    def wheelEvent(self, event) -> None:
        if self.span and event.angleDelta().y():
            self.zoom(2 if event.angleDelta().y() > 0 else 0.5, event.position().x() / self.width())
            event.accept()
        else:
            event.ignore()

    def clear_section(self) -> None:
        self._anchor = None
        if self.section is None:
            return
        self.section = None
        self.section_changed.emit()
        self.section_edited.emit()
        self.update()

    def _snap_time(self, seconds: float) -> float:
        if self.snap and 0 < seconds < self.duration:
            beat = 60 / self.bpm
            seconds = round(seconds / beat) * beat
        return min(self.duration, max(0.0, seconds))

    def set_marker(self, incoming: bool) -> None:
        """Place one end at the playhead. The other end defaults to the Take boundary."""
        if not self.duration:
            return
        t = self._snap_time(self._position * self.duration)
        start = self.section.start if self.section else 0.0
        end = self.section.end if self.section else self.duration
        if incoming:
            start = t
            if end <= t:
                end = self.duration
        else:
            end = t
            if start >= t:
                start = 0.0
        if end > start:
            self._select(start, end)

    def _select(self, start: float, end: float) -> None:
        self.section = Section(start, end)
        self.section_changed.emit()
        if self._anchor is None:
            self.section_edited.emit()
        self.update()

    def _x(self, seconds: float) -> int:
        return round((seconds - self.start) * (self.width() - 1) / self.span)

    def _seconds(self, x: float) -> float:
        return self.start + self.span * min(1.0, max(0.0, x / max(1, self.width() - 1)))

    def cursor_time(self) -> float:
        if self._hover_x is None:
            return self._position * self.duration
        return self._snap_time(self._seconds(self._hover_x))

    def leaveEvent(self, event) -> None:
        self._hover_x = None
        self.cursor_changed.emit(self.cursor_time())
        super().leaveEvent(event)

    def _handle(self, x: float, y: float) -> float | None:
        if not self.section:
            return None
        a, b = self.section.start, self.section.end
        left, right = self._x(a), self._x(b)
        if min(abs(x - left), abs(x - right)) <= 6:
            return a if abs(x - left) < abs(x - right) else b
        if self.RULER <= y <= self.RULER + 19 and left < x < right and right - left > 76:
            if x < left + 31:
                return a
            if x > right - 37:
                return b
        return None

    def _inside_section(self, x: float, y: float) -> bool:
        return (self.section is not None and self.RULER <= y < self.height() - self.FOOTER
                and self.section.start < self._seconds(x) < self.section.end)

    def mousePressEvent(self, event) -> None:
        if not self.span or event.button() != Qt.MouseButton.LeftButton:
            return
        x, y = event.position().x(), event.position().y()
        handle = self._handle(x, y)
        self._press = event.pos()
        self._drag_audio = handle is None and self._inside_section(x, y)
        self._offset = 0
        self._dragged = handle is not None
        if handle is not None:
            self._anchor = self.section.end if handle == self.section.start else self.section.start
            self._offset = x - self._x(handle)
        else:
            self._anchor = self._snap_time(self._seconds(x))

    def mouseMoveEvent(self, event) -> None:
        x = event.position().x()
        self._hover_x = x
        self.cursor_changed.emit(self.cursor_time())
        if self._anchor is None:
            y = event.position().y()
            if self._handle(x, y) is not None:
                self.setCursor(Qt.CursorShape.SizeHorCursor)
            elif self._inside_section(x, y):
                self.setCursor(Qt.CursorShape.OpenHandCursor)
            else:
                self.setCursor(Qt.CursorShape.CrossCursor if self.span else Qt.CursorShape.ArrowCursor)
            return
        if self._drag_audio:
            if (event.buttons() & Qt.MouseButton.LeftButton
                    and (event.pos() - self._press).manhattanLength() >= QApplication.startDragDistance()):
                self._anchor = None  # The native drag can consume the release.
                self.drag_requested.emit()
            return
        if self._dragged or abs(x - self._press.x()) >= 3:
            self._dragged = True
            t = self._snap_time(self._seconds(x - self._offset))
            if t != self._anchor:
                self._select(*sorted((t, self._anchor)))

    def mouseReleaseEvent(self, event) -> None:
        if self._anchor is None or event.button() != Qt.MouseButton.LeftButton:
            return
        self.mouseMoveEvent(event)
        if not self._dragged:
            self.seek_requested.emit(self._anchor / self.duration)
        else:
            self.section_edited.emit()
        self._anchor = None

    def _draw_grid(self, p: QPainter, w: int, h: int) -> None:
        p.fillRect(0, 0, w, self.RULER, QColor("#292e38"))
        p.fillRect(0, h - self.FOOTER, w, self.FOOTER, QColor("#191c22"))
        for t, downbeat, label in beat_ticks(self.start, self.span, w, self.bpm):
            x = self._x(t)
            p.setPen(QColor("#373e49") if downbeat else GRID)
            p.drawLine(x, self.RULER, x, h - self.FOOTER)
            p.setPen(TEXT if downbeat else DIM)
            p.drawLine(x, self.RULER - (11 if downbeat else 5), x, self.RULER - 1)
            if label and x + p.fontMetrics().horizontalAdvance(label) + 6 < w:
                p.setPen(TEXT if downbeat else QColor("#9da7b7"))
                p.drawText(x + 5, 17, label)
        # Keep a time scale even when zoomed further in than one beat.
        p.setPen(QColor("#98a2b3"))
        for t, label in time_ticks(self.start, self.span, w):
            x = self._x(t)
            if x + p.fontMetrics().horizontalAdvance(label) + 6 < w:
                p.drawLine(x, h - self.FOOTER, x, h - self.FOOTER + 5)
                p.drawText(x + 5, h - 6, label)

    def _draw_markers(self, p: QPainter, left: int, right: int, bottom: int) -> None:
        ink = QColor("#88dfcc")
        for x, label, width, offset in ((left, "IN", 30, 0), (right, "OUT", 36, -36)):
            if not 0 <= x < self.width():
                continue
            p.fillRect(x - 1, self.RULER, 3, bottom - self.RULER, ink)
            if right - left > 76:
                p.fillRect(x + offset, self.RULER, width, 19, ink)
                p.setPen(BG)
                p.drawText(x + offset, self.RULER, width, 19, Qt.AlignmentFlag.AlignCenter, label)
            else:
                p.fillRect(x - 4, self.RULER, 9, 15, ink)

    def _visible_peaks(self, width: int) -> list[float]:
        if len(self._peaks) != width:
            scale = len(self._columns) / self.duration
            first, step = self.start * scale, self.span * scale / width
            self._peaks = []
            for x in range(width):
                a = int(first + x * step)
                b = max(a + 1, int(first + (x + 1) * step))
                self._peaks.append(max(self._columns[a:b], default=0.0))
        return self._peaks

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), PANEL)
        if not self._columns or (not self._recording and not self.span):
            p.setPen(DIM)
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self._empty)
            return
        if self._recording:
            peaks = self._columns[-w:]
            top, bottom = 0, h
        else:
            self._draw_grid(p, w, h)
            peaks = self._visible_peaks(w)
            top, bottom = self.RULER, h - self.FOOTER
        left, right = 0, w
        if self.section:
            left, right = self._x(self.section.start), self._x(self.section.end)
            p.fillRect(left, top, right - left, bottom - top, QColor(67, 169, 148, 48))
            p.fillRect(left, top - 3, right - left, 3, WAVE)
        mid = (top + bottom) / 2
        p.setPen(GRID)
        p.drawLine(0, int(mid), w, int(mid))
        head = self._x(self._position * self.duration) if self.span else 0
        played = WAVE.lighter(135)
        muted = QColor("#456065")
        for x, peak in enumerate(peaks):
            half = max(peak * ((bottom - top) / 2 - 6), 0.5)
            color = played if x < head else WAVE
            if not left <= x <= right:
                color = muted
            p.setPen(WAVE_REC if self._recording else color)
            p.drawLine(x, int(mid - half), x, int(mid + half))
        if self._recording:
            p.setPen(TEXT)
            p.drawText(8, 18, self._title)
        else:
            if self.section:
                self._draw_markers(p, left, right, bottom)
            p.fillRect(head, top, 2, bottom - top, PLAYHEAD)


def db_text(level: float) -> str:
    db = to_db(level)
    return "–∞ dB" if db == -math.inf or db < -60 else f"{db:.0f} dB"
