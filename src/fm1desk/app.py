"""The FM1 Desk window: Passthrough, Takes and a level meter for the Synth."""

from __future__ import annotations

import math
import signal
import sys

from PyQt6.QtCore import QProcess, QSettings, Qt, QTimer, QUrl
from PyQt6.QtGui import QCloseEvent, QDesktopServices
from PyQt6.QtWidgets import (
    QApplication, QHBoxLayout, QLabel, QMainWindow, QProgressBar, QPushButton,
    QVBoxLayout, QWidget,
)

from .synth import SynthSource, detect_synth
from .takes import Take, peak_dbfs, takes_folder

PASSTHROUGH_LATENCY_MS = 10
POLL_MS = 1500
METER_FLOOR_DB = -60.0
METER_DECAY_DB = 1.2  # per meter tick
METER_TICK_MS = 30


class Window(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("FM1 Desk")
        self.settings = QSettings("fm1-desk", "fm1-desk")
        self.synth: SynthSource | None = None
        self.take: Take | None = None
        self.capture: QProcess | None = None
        self.loopback: QProcess | None = None
        self._peak = -math.inf
        self._shown = METER_FLOOR_DB

        self.status = QLabel()
        self.passthrough_btn = QPushButton("Passthrough")
        self.passthrough_btn.setCheckable(True)
        self.passthrough_btn.setChecked(self.settings.value("passthrough", True, bool))
        self.passthrough_btn.toggled.connect(self._passthrough_toggled)

        self.record_btn = QPushButton("● Record")
        self.record_btn.clicked.connect(self._record_clicked)
        self.clock = QLabel("")

        self.meter = QProgressBar()
        self.meter.setRange(int(METER_FLOOR_DB * 10), 0)
        self.meter.setTextVisible(False)
        self.meter_label = QLabel("–∞ dB")
        self.meter_label.setMinimumWidth(60)
        self.meter_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        self.last_take = QLabel("No Take yet")
        self.last_take.setWordWrap(True)
        open_btn = QPushButton("Open Takes folder")
        open_btn.clicked.connect(self._open_folder)

        controls = QHBoxLayout()
        controls.addWidget(self.passthrough_btn)
        controls.addWidget(self.record_btn)
        controls.addWidget(self.clock)
        meter_row = QHBoxLayout()
        meter_row.addWidget(self.meter, 1)
        meter_row.addWidget(self.meter_label)
        layout = QVBoxLayout()
        layout.addWidget(self.status)
        layout.addLayout(controls)
        layout.addLayout(meter_row)
        layout.addWidget(self.last_take)
        layout.addWidget(open_btn)
        root = QWidget()
        root.setLayout(layout)
        self.setCentralWidget(root)
        self.resize(420, 200)

        self._poll = QTimer(self, interval=POLL_MS, timeout=self._check_synth)
        self._poll.start()
        self._meter_timer = QTimer(self, interval=METER_TICK_MS, timeout=self._update_meter)
        self._meter_timer.start()
        self._check_synth()

    # Synth presence ---------------------------------------------------------

    def _check_synth(self) -> None:
        found = detect_synth()
        if found == self.synth:
            return
        if self.synth is not None:
            self._synth_lost()
        self.synth = found
        if found is not None:
            self._start_capture()
            if self.passthrough_btn.isChecked():
                self._start_passthrough()
        self._refresh()

    def _synth_lost(self) -> None:
        if self.take is not None:
            self._finish_take(cut_short=True)
        self._stop(self.capture)
        self._stop(self.loopback)
        self.capture = self.loopback = None
        self.synth = None
        self._peak = -math.inf

    # Synth audio for the meter and Takes ------------------------------------

    def _start_capture(self) -> None:
        assert self.synth is not None
        proc = QProcess(self)
        proc.readyReadStandardOutput.connect(self._audio_arrived)
        proc.finished.connect(self._capture_ended)
        proc.start("pw-record", [
            "--target", self.synth.name, "--rate", str(self.synth.rate),
            "--channels", str(self.synth.channels), "--format", "s16",
            "--raw", "-",
        ])
        self.capture = proc

    def _audio_arrived(self) -> None:
        if self.capture is None:
            return
        chunk = bytes(self.capture.readAllStandardOutput())
        self._peak = max(self._peak, peak_dbfs(chunk))
        if self.take is not None:
            self.take.write(chunk)

    def _capture_ended(self) -> None:
        if self.sender() is self.capture:  # not a stop we asked for
            self._synth_lost()
            self._refresh()

    # Passthrough -------------------------------------------------------------

    def _passthrough_toggled(self, on: bool) -> None:
        self.settings.setValue("passthrough", on)
        if on and self.synth is not None and self.loopback is None:
            self._start_passthrough()
        elif not on:
            self._stop(self.loopback)
            self.loopback = None

    def _start_passthrough(self) -> None:
        assert self.synth is not None
        proc = QProcess(self)
        proc.start("pw-loopback", [
            "-n", "fm1-desk-passthrough", "-C", self.synth.name,
            "-l", str(PASSTHROUGH_LATENCY_MS),
        ])
        self.loopback = proc

    # Takes -------------------------------------------------------------------

    def _record_clicked(self) -> None:
        if self.take is None:
            assert self.synth is not None
            self.take = Take(takes_folder(), self.synth.rate, self.synth.channels)
        else:
            self._finish_take(cut_short=False)
        self._refresh()

    def _finish_take(self, cut_short: bool) -> None:
        assert self.take is not None
        seconds = self.take.seconds
        path = self.take.close()
        self.take = None
        note = " — cut short: the Synth was unplugged" if cut_short else ""
        self.last_take.setText(f"Last Take: {path.name} ({_clock(seconds)}){note}")

    def _open_folder(self) -> None:
        folder = takes_folder()
        folder.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    # Display -----------------------------------------------------------------

    def _refresh(self) -> None:
        if self.synth is None:
            self.status.setText("Synth not connected")
        else:
            self.status.setText(f"Synth connected · {self.synth.rate / 1000:g} kHz")
        recording = self.take is not None
        self.record_btn.setEnabled(self.synth is not None)
        self.record_btn.setText("■ Stop" if recording else "● Record")
        if not recording:
            self.clock.setText("")

    def _update_meter(self) -> None:
        target = max(self._peak, METER_FLOOR_DB)
        self._peak = -math.inf
        self._shown = target if target > self._shown else max(self._shown - METER_DECAY_DB, target)
        self.meter.setValue(int(self._shown * 10))
        self.meter_label.setText("–∞ dB" if self._shown <= METER_FLOOR_DB else f"{self._shown:.0f} dB")
        if self.take is not None:
            self.clock.setText(f"● {_clock(self.take.seconds)}")

    # Shutdown ----------------------------------------------------------------

    def closeEvent(self, event: QCloseEvent) -> None:
        if self.take is not None:
            self._finish_take(cut_short=False)
        proc_capture, self.capture = self.capture, None
        self._stop(proc_capture)
        self._stop(self.loopback)
        self.loopback = None
        event.accept()

    @staticmethod
    def _stop(proc: QProcess | None) -> None:
        if proc is None or proc.state() == QProcess.ProcessState.NotRunning:
            return
        proc.blockSignals(True)
        proc.terminate()
        if not proc.waitForFinished(1000):
            proc.kill()
            proc.waitForFinished(1000)


def _clock(seconds: float) -> str:
    m, s = divmod(int(seconds), 60)
    return f"{m}:{s:02d}"


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("FM1 Desk")
    app.setDesktopFileName("fm1-desk")
    window = Window()
    signal.signal(signal.SIGINT, lambda *_: window.close())
    window.show()
    return app.exec()
