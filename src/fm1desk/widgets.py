"""DAW-style pieces of the window: the waveform lane, the stereo meter and the time display."""

from __future__ import annotations

import math
from pathlib import Path

from PyQt6.QtCore import QMimeData, QRectF, Qt, QUrl, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPen
from PyQt6.QtWidgets import QLabel, QListWidget, QSizePolicy, QWidget

from .waveform import to_db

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
    """The take lane: the last Take's waveform with a playhead, or the Take being recorded."""

    seek_requested = pyqtSignal(float)  # 0..1 of the Take's length

    def __init__(self) -> None:
        super().__init__()
        self.setMinimumHeight(140)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._columns: list[float] = []
        self._position = 0.0
        self._recording = False
        self._title = ""
        self._empty = "No Take yet: press ● to record"

    def show_take(self, columns: list[float], title: str) -> None:
        self._columns, self._title, self._recording, self._position = columns, title, False, 0.0
        self.update()

    def show_recording(self, columns: list[float]) -> None:
        self._columns, self._recording, self._title = columns, True, "Recording…"
        self.update()

    def set_position(self, fraction: float) -> None:
        self._position = min(max(fraction, 0.0), 1.0)
        self.update()

    def set_empty_text(self, text: str) -> None:
        self._empty = text
        self.update()

    def mousePressEvent(self, event) -> None:
        if self._columns and not self._recording:
            self.seek_requested.emit(min(max(event.position().x() / self.width(), 0.0), 1.0))

    mouseMoveEvent = mousePressEvent

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), PANEL)
        mid = h / 2
        p.setPen(QPen(GRID, 1))
        p.drawLine(0, int(mid), w, int(mid))
        if not self._columns:
            p.setPen(DIM)
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self._empty)
            return
        cols = self._columns
        if self._recording and len(cols) > w:
            cols = cols[-w:]  # follow the newest audio
        n = len(cols)
        color = WAVE_REC if self._recording else WAVE
        played = QColor(color).lighter(135)
        head_x = self._position * w
        for x in range(min(n, w) if self._recording else w):
            if self._recording:  # one column per pixel, growing to the right
                peak = cols[x]
            else:  # the whole Take fitted to the lane
                i0 = int(x * n / w)
                i1 = max(i0 + 1, int((x + 1) * n / w))
                peak = max(cols[i0:i1]) if i0 < n else 0.0
            half = max(peak * (mid - 6), 0.5)
            p.setPen(played if (not self._recording and x < head_x) else color)
            p.drawLine(x, int(mid - half), x, int(mid + half))
        if not self._recording:
            p.setPen(QPen(PLAYHEAD, 2))
            p.drawLine(int(head_x), 0, int(head_x), h)
        p.setPen(TEXT)
        p.drawText(QRectF(8, 4, w - 16, 18), Qt.AlignmentFlag.AlignLeft, self._title)


def db_text(level: float) -> str:
    db = to_db(level)
    return "–∞ dB" if db == -math.inf or db < -60 else f"{db:.0f} dB"
