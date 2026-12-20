"""The FM1 Desk window: a small DAW-style desk for the Synth.

Passthrough, PC only and the Panel switch in the header, a transport (to start, play, stop, record) with a
clock, the Panel (the Synth's sound and mixer), a Takes list, the Take lane showing the chosen Take's waveform
(click to seek) or the Take being recorded, and a stereo meter of the Synth audio. Beside Record, Keep saves the
Rewind (the last minutes, captured all the time) as a Take.
"""

from __future__ import annotations

import signal
import sys
import threading
import time
import wave
from pathlib import Path

from datetime import datetime

from PyQt6.QtCore import (
    QFile, QFileSystemWatcher, QItemSelectionModel, QMimeData, QProcess, QSettings, Qt, QTimer, QUrl,
    pyqtSignal,
)
from PyQt6.QtGui import QActionGroup, QCloseEvent, QDesktopServices, QDrag, QKeySequence, QShortcut
from PyQt6.QtMultimedia import QAudioOutput, QMediaPlayer
from PyQt6.QtWidgets import (
    QApplication, QFileDialog, QFrame, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
    QListWidgetItem, QMainWindow, QMenu, QMessageBox, QPushButton, QVBoxLayout, QWidget,
)

from . import settings as synth_settings
from .firmware import firmware_of
from .link import LinkError, SynthLink
from .loop import SectionLoop
from .mp3 import Mp3Export
from .panel import Panel
from .protocol import Info
from .remote import Remote
from .rewind import DEFAULT_MINUTES, WINDOW_CHOICES, Rewind, keep, rewind_folder
from .smf import saved_bpm
from .synth import SynthSource, detect_synth
from .takes import (
    RenameError, Section, Take, drag_section_wav, extract_section, list_takes, midi_path, rename_take,
    takes_folder,
)
from .timeline import TakeTimeline, section_key
from .waveform import PeakTrail, channel_peaks, wav_columns
from .widgets import STYLE, StereoMeter, TakeList, TimeDisplay, db_text

PASSTHROUGH_LATENCY_MS = 10
POLL_MS = 1500
METER_TICK_MS = 30
TRAIL_COLUMNS_PER_SECOND = 20
PRUNE_MS = 5000
SLOOP_PC_ONLY = (
    "SLOOP: set PC only on the Synth, MENU > USB AUDIO > FULL. "
    "Then the MASTER knob only sets its speaker while the computer listens."
)
PC_ONLY_TIP = (
    "Sets the Synth's USB LEVEL to FIXED: the computer gets full level and the "
    "MASTER knob only sets the Synth's speaker."
)


class Window(QMainWindow):
    # (event, payload) from the Remote's threads: see remote.py
    remote_event = pyqtSignal(str, object)
    # (path, columns, seconds, bpm) from the waveform worker thread
    take_drawn = pyqtSignal(object, object, float, float)
    extracted = pyqtSignal(object, object, str)  # source, new Take or None, error
    drag_ready = pyqtSignal(object, object, str)  # marked section, cached WAV or None, error
    # (path or None, error text) from the Keep worker thread
    kept = pyqtSignal(object, str)

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("FM1 Desk")
        self.settings = QSettings("fm1-desk", "fm1-desk")
        self.synth: SynthSource | None = None
        self.take: Take | None = None
        self.trail: PeakTrail | None = None
        self.capture: QProcess | None = None
        self.loopback: QProcess | None = None
        self.last_take: Path | None = None
        self._export: Mp3Export | None = None
        self._extracting = False
        self._preparing_drag = False
        self._levels = [0.0, 0.0]
        self.remote: Remote | None = None
        self.remote_event.connect(self._remote_event)

        # The Rewind: on unless turned off; turning it off forgets what it held.
        self.rewind_on = self.settings.value("rewind", True, bool)
        minutes = self.settings.value("rewind_minutes", DEFAULT_MINUTES, int)
        self.rewind = Rewind(rewind_folder(), minutes * 60)
        if not self.rewind_on:
            self.rewind.clear()
        self.rewind_error = ""
        self._keeping = False
        self.kept.connect(self._kept)

        # Header: what is connected, and the two routing switches.
        title = QLabel("FM1 DESK")
        title.setStyleSheet("font-weight: 700; letter-spacing: 2px; color: #e6e9ef;")
        self.status = QLabel()
        self.status.setObjectName("status")
        self.firmware = QLabel("")
        self.firmware.setObjectName("dim")
        self.passthrough_btn = QPushButton("MON  Passthrough")
        self.passthrough_btn.setCheckable(True)
        self.passthrough_btn.setChecked(self.settings.value("passthrough", True, bool))
        self.passthrough_btn.setToolTip("Hear the Synth through the computer's speakers")
        self.passthrough_btn.toggled.connect(self._passthrough_toggled)
        self.pc_only_btn = QPushButton("PC only")
        self.pc_only_btn.setCheckable(True)
        self.pc_only_btn.setEnabled(False)
        self.pc_only_btn.setToolTip(PC_ONLY_TIP)
        self.pc_only_btn.clicked.connect(self._pc_only_clicked)
        self.panel_btn = QPushButton("Panel")
        self.panel_btn.setCheckable(True)
        self.panel_btn.setChecked(self.settings.value("panel", True, bool))
        self.panel_btn.setToolTip("Show the Synth's sound and mixer, and change them from here")
        self.panel_btn.toggled.connect(self._panel_toggled)

        header = QHBoxLayout()
        header.addWidget(title)
        header.addSpacing(12)
        header.addWidget(self.status)
        header.addSpacing(8)
        header.addWidget(self.firmware)
        header.addStretch(1)
        header.addWidget(self.passthrough_btn)
        header.addWidget(self.pc_only_btn)
        header.addWidget(self.panel_btn)

        # Transport.
        self.start_btn = self._transport("⏮", "Back to the start (Home)", self._to_start)
        self.play_btn = self._transport("▶", "Play the chosen Take (Space)", self._play_pause)
        self.stop_btn = self._transport("■", "Stop", self._stop_clicked)
        self.record_btn = self._transport("●", "Record a Take (R)", self._record_clicked)
        self.record_btn.setObjectName("rec")
        self.record_btn.setCheckable(True)
        self.keep_btn = QPushButton("Keep")
        self.keep_btn.setObjectName("keep")
        self.keep_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.keep_btn.clicked.connect(self._keep_clicked)
        self.keep_menu_btn = QPushButton("▾")
        self.keep_menu_btn.setObjectName("keepmenu")
        self.keep_menu_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.keep_menu_btn.setToolTip("Rewind on or off, and how much it keeps")
        self.keep_menu_btn.clicked.connect(self._keep_menu)
        self.time = TimeDisplay()
        self.take_name = QLabel("No Take yet")
        self.take_length = QLabel("")
        self.take_length.setObjectName("dim")
        take_info = QVBoxLayout()
        take_info.setSpacing(0)
        take_info.addWidget(self.take_name)
        take_info.addWidget(self.take_length)
        open_btn = QPushButton("Takes folder")
        open_btn.setToolTip("Open the Takes folder")
        open_btn.clicked.connect(self._open_folder)

        bar = QFrame()
        bar.setObjectName("bar")
        transport = QHBoxLayout(bar)
        transport.setContentsMargins(10, 8, 10, 8)
        for btn in (self.start_btn, self.play_btn, self.stop_btn, self.record_btn):
            transport.addWidget(btn)
        transport.addSpacing(6)
        keep_pair = QHBoxLayout()
        keep_pair.setSpacing(0)
        keep_pair.addWidget(self.keep_btn)
        keep_pair.addWidget(self.keep_menu_btn)
        transport.addLayout(keep_pair)
        transport.addSpacing(10)
        transport.addWidget(self.time)
        transport.addSpacing(10)
        transport.addLayout(take_info, 1)
        transport.addWidget(open_btn)

        # Take lane and meter.
        self.timeline = TakeTimeline(self.settings)
        self.lane = self.timeline.wave
        self.lane.seek_requested.connect(self._seek)
        self.timeline.extract_requested.connect(self._extract_section)
        self.timeline.mp3_requested.connect(self._section_mp3)
        self.timeline.drag_requested.connect(self._drag_section)
        self.drag_ready.connect(self._drag_ready)
        self.extracted.connect(self._extracted)
        self.take_drawn.connect(self._take_drawn)
        self.meter = StereoMeter()
        self.meter_db = QLabel("–∞ dB")
        self.meter_db.setObjectName("dim")
        self.meter_db.setMinimumWidth(56)
        self.meter_db.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        meter_row = QHBoxLayout()
        meter_row.addWidget(self.meter, 1)
        meter_row.addWidget(self.meter_db)
        self.note = QLabel("")
        self.note.setObjectName("dim")
        self.note.setWordWrap(True)

        layout = QVBoxLayout()
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(10)
        layout.addLayout(header)
        layout.addWidget(bar)
        self.panel = Panel()
        self.panel.setVisible(self.panel_btn.isChecked())
        layout.addWidget(self.panel)
        # Takes list beside the lane: click loads a Take, double-click (or Enter) plays it.
        takes_title = QLabel("TAKES")
        takes_title.setObjectName("dim")
        takes_title.setStyleSheet("letter-spacing: 2px; font-weight: 600;")
        self.export_btn = QPushButton("Export MP3…")
        self.export_btn.setObjectName("small")
        self.export_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.export_btn.clicked.connect(self._export_clicked)
        takes_header = QHBoxLayout()
        takes_header.addWidget(takes_title)
        takes_header.addStretch()
        takes_header.addWidget(self.export_btn)
        self.take_list = TakeList()
        self.take_list.setMinimumWidth(250)
        self.take_list.setMaximumWidth(300)
        self.take_list.itemSelectionChanged.connect(self._show_export)
        self._show_export()
        self.take_list.itemClicked.connect(lambda: self._pick_take(self.take_list.selected_path(), play=False))
        self.take_list.itemActivated.connect(lambda: self._pick_take(self.take_list.selected_path(), play=True))
        self.take_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.take_list.customContextMenuRequested.connect(self._take_menu)
        for key, slot in ((Qt.Key.Key_F2, self._rename_current), (Qt.Key.Key_Delete, self._delete_current)):
            QShortcut(QKeySequence(key), self.take_list, activated=slot,
                      context=Qt.ShortcutContext.WidgetShortcut)
        browser = QVBoxLayout()
        browser.setSpacing(4)
        browser.addLayout(takes_header)
        browser.addWidget(self.take_list, 1)
        lane_row = QHBoxLayout()
        lane_row.setSpacing(10)
        lane_row.addLayout(browser)
        lane_row.addWidget(self.timeline, 1)
        self.watcher = QFileSystemWatcher(self)
        self.watcher.directoryChanged.connect(lambda *_: self._list_soon.start())
        self._list_soon = QTimer(self, singleShot=True, interval=400, timeout=self._fill_take_list)

        layout.addLayout(lane_row, 1)
        layout.addLayout(meter_row)
        layout.addWidget(self.note)
        root = QWidget()
        root.setLayout(layout)
        self.setCentralWidget(root)
        self.resize(1180, 820 if self.panel_btn.isChecked() else 460)

        # Playback of the chosen Take.
        self.audio_out = QAudioOutput(self)
        self.player = QMediaPlayer(self)
        self.player.setAudioOutput(self.audio_out)
        self.player.positionChanged.connect(self._position_changed)
        self.player.playbackStateChanged.connect(lambda *_: self._refresh())
        self._preview_pending = False
        self.player.mediaStatusChanged.connect(self._media_status_changed)
        self._loop: SectionLoop | None = None
        self.timeline.loop.toggled.connect(self._loop_toggled)
        self.lane.section_changed.connect(self._loop_bounds_changed)

        QShortcut(QKeySequence(Qt.Key.Key_Space), self, activated=self._play_pause)
        QShortcut(QKeySequence(Qt.Key.Key_R), self, activated=self._record_shortcut)
        QShortcut(QKeySequence(Qt.Key.Key_Home), self, activated=self._to_start)
        QShortcut(QKeySequence(Qt.Key.Key_K), self, activated=self._keep_clicked)
        QShortcut(QKeySequence(Qt.Key.Key_I), self, activated=lambda: self.lane.set_marker(True))
        QShortcut(QKeySequence(Qt.Key.Key_O), self, activated=lambda: self.lane.set_marker(False))
        QShortcut(QKeySequence(Qt.Key.Key_L), self, activated=self.timeline.loop.click)
        QShortcut(QKeySequence(Qt.Key.Key_Escape), self, activated=self.lane.clear_section)

        self._poll = QTimer(self, interval=POLL_MS, timeout=self._check_synth)
        self._poll.start()
        self._meter_timer = QTimer(self, interval=METER_TICK_MS, timeout=self._tick)
        self._meter_timer.start()
        self._prune_timer = QTimer(self, interval=PRUNE_MS, timeout=self._prune)
        self._prune_timer.start()
        self._fill_take_list()
        self._load_newest_take()
        self._check_synth()

    def _transport(self, text: str, tip: str, slot) -> QPushButton:
        btn = QPushButton(text)
        btn.setObjectName("transport")
        btn.setToolTip(tip)
        btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # keep Space for play / pause
        btn.clicked.connect(slot)
        return btn

    # Synth presence ---------------------------------------------------------

    def _check_synth(self) -> None:
        found = detect_synth()
        if found == self.synth:
            if found is not None and self.remote is None:
                self._start_remote()  # the MIDI port can show up after the audio
            return
        if self.synth is not None:
            self._synth_lost()
        self.synth = found
        if found is not None:
            self._rewind_retry()
            self._start_capture()
            if self.passthrough_btn.isChecked():
                self._start_passthrough()
            self._start_remote()
        self._refresh()

    def _synth_lost(self) -> None:
        if self.take is not None:
            self._finish_take(cut_short=True)
        self.rewind.end_run()
        self._stop(self.capture)
        self._stop(self.loopback)
        self.capture = self.loopback = None
        self.synth = None
        self._levels = [0.0, 0.0]
        self._stop_remote()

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
        if self.capture is None or self.synth is None:
            return
        chunk = bytes(self.capture.readAllStandardOutput())
        peaks = channel_peaks(chunk, self.synth.channels)
        self._levels = [max(a, b) for a, b in zip(self._levels, peaks + peaks[-1:])]
        if self.take is not None:
            self.take.write(chunk)
            assert self.trail is not None
            self.trail.add(chunk)
        if self.rewind_on and not self.rewind_error:
            try:
                self.rewind.write_audio(chunk, self.synth.rate, self.synth.channels)
            except OSError as e:
                self._rewind_failed(e)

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

    # The Synth's MIDI port: the Panel, PC only and the firmware ------------------------

    def _start_remote(self) -> None:
        self._stop_remote()
        remote = Remote(SynthLink(), lambda event, payload: self.remote_event.emit(event, payload))
        try:
            remote.start()
        except LinkError as e:  # tried again on every presence check, but said once
            problem = f"The Panel cannot reach the Synth: {e}."
            if self.panel.reason.text() != problem:
                self.panel.show_problem(problem)
                self.note.setText(f"PC only unavailable: {e}")
            return
        self.remote = remote
        self.panel.set_remote(remote)
        self.panel.show_problem("Reading the Synth…")

    @property
    def link(self) -> SynthLink | None:
        """The Synth's MIDI port: the Panel's link also listens for the Synth MIDI."""
        return self.remote.link if self.remote is not None else None

    def _stop_remote(self) -> None:
        if self.remote is not None:
            self.remote.stop()
            self.remote = None
        self.panel.set_remote(None)

    def _remote_event(self, event: str, payload: object) -> None:
        if self.remote is None or self.synth is None:
            return
        if event == "firmware":
            assert isinstance(payload, Info)
            self.firmware.setText(firmware_of(payload.text, payload.sloop).label)
            self.firmware.setToolTip(f"Firmware on the Synth: {payload.text}")
            if payload.has_menu:
                self.remote.usb_level(None)
            elif payload.sloop:
                # SLOOP has the same setting but no command to reach it: it is set on the Synth.
                self.pc_only_btn.setToolTip(SLOOP_PC_ONLY)
                self.note.setText(SLOOP_PC_ONLY)
            else:
                self.note.setText("PC only needs Felucca 1.0.4 or newer.")
        elif event == "problem":
            self.panel.show_problem(payload)
            if payload is None:
                self.panel.show_all()
        elif event == "all":
            self.panel.show_all()
        elif event == "value":
            self.panel.show_value(payload)
        elif event == "mixer":
            self.panel.show_mixer(payload)
        elif event == "bpm":
            self.panel.show_bpm()
        elif event == "usb_level":
            self._usb_level_known(*payload)
        elif event == "error":
            self.panel.reason.setText(f"The Synth did not take the last change: {payload}")

    def _panel_toggled(self, on: bool) -> None:
        self.settings.setValue("panel", on)
        self.panel.setVisible(on)
        if on and self.height() < 700:
            self.resize(self.width(), 820)

    def _pc_only_clicked(self, on: bool) -> None:
        if self.remote is None:
            return
        self.pc_only_btn.setEnabled(False)
        self.remote.usb_level(synth_settings.USB_FIXED if on else synth_settings.USB_MASTER)

    def _usb_level_known(self, value: int | None, error: str) -> None:
        if self.synth is None:
            return
        self.pc_only_btn.setEnabled(value is not None)
        if value is None:
            self.note.setText(f"PC only unavailable: {error}")
            return
        fixed = value == synth_settings.USB_FIXED
        self.pc_only_btn.setChecked(fixed)
        self.note.setText(
            "PC only: turn the Synth's MASTER knob down to silence its speaker; "
            "the computer keeps full level." if fixed else
            "The Synth's MASTER knob sets both its speaker and the computer's level."
        )

    # Recording ---------------------------------------------------------------

    def _record_shortcut(self) -> None:
        if self.record_btn.isEnabled():
            self.record_btn.click()

    def _record_clicked(self) -> None:
        if self.take is None:
            if self.synth is None:
                self.record_btn.setChecked(False)
                return
            self._stop_playback()
            self.take = Take(takes_folder(), self.synth.rate, self.synth.channels)
            self.trail = PeakTrail(self.synth.channels, self.synth.rate // TRAIL_COLUMNS_PER_SECOND)
            self.timeline.unload_take()
            self.lane.show_recording(self.trail.columns)
            self.take_name.setText(self.take.path.name)
            self.take_length.setText("recording…")
        else:
            self._finish_take(cut_short=False)
        self._refresh()

    def _finish_take(self, cut_short: bool) -> None:
        assert self.take is not None
        self._drain_midi()
        path = self.take.close()
        self.take = self.trail = None
        if cut_short:
            self.note.setText(f"{path.name} was cut short: the Synth was unplugged. What was recorded is saved.")
        self._fill_take_list()
        self._load_take(path)

    # Synth MIDI, the Rewind and Keep ---------------------------------------------

    def _drain_midi(self) -> None:
        if self.link is None:
            return
        for when, message in self.link.drain():
            if self.take is not None:
                self.take.add_midi(when, message)
            if self.rewind_on and not self.rewind_error:
                try:
                    self.rewind.write_midi(when, message)
                except OSError as e:
                    self._rewind_failed(e)

    def _prune(self) -> None:
        if self.rewind_on and not self.rewind_error:
            try:
                self.rewind.prune()
            except OSError as e:
                self._rewind_failed(e)

    def _rewind_failed(self, error: OSError) -> None:
        self.rewind_error = error.strerror or str(error)
        self.rewind.close()
        self.note.setText(
            f"The Rewind stopped: {self.rewind_error}. Record and Passthrough go on; Keep still saves "
            "what the Rewind held. It tries again when the Synth is plugged in or the app restarts."
        )
        self._refresh()

    def _rewind_retry(self) -> None:
        if self.rewind_error:
            self.rewind_error = ""
            self.rewind = Rewind(rewind_folder(), self.rewind.window)

    def _keep_clicked(self) -> None:
        if not self.rewind_on or self._keeping:
            return
        self._drain_midi()
        plan = self.rewind.plan_keep()
        if plan is None:
            return
        self._keeping = True
        self.note.setText(f"Keeping the last {_clock(plan.end - plan.start)}…")
        self._refresh()

        def work() -> None:
            try:
                self.kept.emit(keep(plan, takes_folder()), "")
            except OSError as e:
                self.kept.emit(None, e.strerror or str(e))

        threading.Thread(target=work, daemon=True).start()

    def _kept(self, path: Path | None, error: str) -> None:
        self._keeping = False
        if path is None:
            self.note.setText(f"Keep failed: {error}")
        else:
            self.note.setText(f"Kept as {path.name}.")
            self._fill_take_list()
            if self.take is None:
                self._load_take(path)
        self._refresh()

    def _keep_menu(self) -> None:
        menu = QMenu(self)
        on = menu.addAction("Rewind on")
        on.setCheckable(True)
        on.setChecked(self.rewind_on)
        on.setToolTip("Captures the last minutes all the time, so Keep can save them")
        on.toggled.connect(self._rewind_toggled)
        menu.addSection("Keep the last")
        group = QActionGroup(menu)
        minutes_now = round(self.rewind.window / 60)
        for minutes in WINDOW_CHOICES:
            choice = menu.addAction(f"{minutes} min")
            choice.setCheckable(True)
            choice.setChecked(minutes == minutes_now)
            choice.setEnabled(self.rewind_on)
            group.addAction(choice)
            choice.triggered.connect(lambda _=False, m=minutes: self._window_chosen(m))
        hint = menu.addAction("A shorter choice deletes the oldest part now.")
        hint.setEnabled(False)
        menu.exec(self.keep_menu_btn.mapToGlobal(self.keep_menu_btn.rect().bottomLeft()))

    def _rewind_toggled(self, on: bool) -> None:
        self.rewind_on = on
        self.settings.setValue("rewind", on)
        if not on:
            self.rewind.clear()
            self.rewind_error = ""
            self.note.setText("Rewind off: what it held is deleted.")
        else:
            self._rewind_retry()
            self.note.setText("Rewind on: Keep saves the last minutes.")
        self._refresh()

    def _window_chosen(self, minutes: int) -> None:
        self.settings.setValue("rewind_minutes", minutes)
        self.rewind.set_window(minutes * 60)
        self._refresh()

    def _show_keep(self) -> None:
        held = self.rewind.held() if self.rewind_on else 0.0
        if not self.rewind_on:
            text, tip = "Rewind off", "Turn the Rewind on from the ▾ menu"
        elif self._keeping:
            text, tip = "Keeping…", "Saving the Rewind as a Take"
        elif held > 0:
            text, tip = f"Keep {_clock(held)}", f"Save the last {_clock(held)} as a Take (K)"
        elif self.rewind_error:
            text, tip = "Rewind stopped", self.rewind_error
        else:
            text, tip = "Keep", "The Rewind holds nothing yet"
        if self.keep_btn.text() != text:
            self.keep_btn.setText(text)
            self.keep_btn.setToolTip(tip)
        self.keep_btn.setEnabled(self.rewind_on and not self._keeping and held > 0)

    # Takes: the list, drawing and playback --------------------------------------

    def _load_newest_take(self) -> None:
        folder = takes_folder()
        takes = sorted(folder.glob("*.wav"), key=lambda p: p.stat().st_mtime) if folder.is_dir() else []
        if takes:
            self._load_take(takes[-1])

    def _fill_take_list(self) -> None:
        folder = takes_folder()
        if folder.is_dir() and str(folder) not in self.watcher.directories():
            self.watcher.addPath(str(folder))
        recording = self.take.path if self.take is not None else None
        # A directory change (even an MP3 export) can arrive midway through selecting Takes.
        selected = {i.data(Qt.ItemDataRole.UserRole) for i in self.take_list.selectedItems()}
        self.take_list.clear()
        for t in list_takes(folder, skip=recording):
            when = datetime.fromtimestamp(t.modified).strftime("%d %b %H:%M")
            midi = "  ·  MIDI" if t.has_midi else ""
            item = QListWidgetItem(f"{t.path.stem}\n{_clock(t.seconds)}  ·  {when}{midi}")
            item.setData(Qt.ItemDataRole.UserRole, str(t.path))
            item.setToolTip(
                f"{t.path}\nDrag to copy the WAV into another app. Ctrl or Shift selects more Takes."
            )
            self.take_list.addItem(item)
            if str(t.path) in selected:
                self.take_list.setCurrentItem(item, QItemSelectionModel.SelectionFlag.Select)
        if not self.take_list.count():
            empty = QListWidgetItem("No Takes yet")
            empty.setFlags(Qt.ItemFlag.NoItemFlags)
            self.take_list.addItem(empty)
        if not self.take_list.selectedItems():
            self._select_in_list()

    def _select_in_list(self) -> None:
        for i in range(self.take_list.count()):
            item = self.take_list.item(i)
            if self.last_take is not None and item.data(Qt.ItemDataRole.UserRole) == str(self.last_take):
                self.take_list.setCurrentItem(item)
                return
        self.take_list.clearSelection()

    def _pick_take(self, path: Path | None, play: bool) -> None:
        if path is None or self.take is not None:
            return
        if path != self.last_take:
            self._load_take(path)
        if play:
            self._to_start()
            if self._loop is None:
                self._play()

    def _take_menu(self, pos) -> None:
        item = self.take_list.itemAt(pos)
        if item is None or not item.data(Qt.ItemDataRole.UserRole):
            return
        path = Path(item.data(Qt.ItemDataRole.UserRole))
        menu = QMenu(self)
        menu.addAction("Play", lambda: self._pick_take(path, play=True))
        export = menu.addAction("Export MP3…", lambda: self._export_mp3(path))
        export.setEnabled(self._export is None)
        menu.addAction("Rename…  (F2)", lambda: self._rename(path))
        menu.addAction("Delete…  (Del)", lambda: self._delete(path))
        menu.addSeparator()
        menu.addAction("Show in folder", self._open_folder)
        menu.exec(self.take_list.viewport().mapToGlobal(pos))

    # Share the marked section ------------------------------------------------

    def _drag_section(self) -> None:
        source, section = self.last_take, self.lane.section
        if self._preparing_drag or self.take is not None or source is None or section is None:
            return
        self._preparing_drag = True
        self.note.setText("Preparing the marked WAV… Keep holding the mouse button.")

        def work() -> None:
            try:
                audio = drag_section_wav(source, section)
            except Exception as e:
                self.drag_ready.emit(section, None, str(e))
            else:
                self.drag_ready.emit(section, audio, "")

        threading.Thread(target=work).start()

    def _drag_ready(self, section: Section, audio: Path | None, error: str) -> None:
        self._preparing_drag = False
        if audio is None:
            self.note.setText(f"Could not prepare the marked WAV. {error}")
            return
        # A long copy can outlive the gesture or a change of Take.
        if self.lane.section is section and QApplication.mouseButtons() & Qt.MouseButton.LeftButton:
            data = QMimeData()
            data.setUrls([QUrl.fromLocalFile(str(audio))])
            drag = QDrag(self.timeline)
            drag.setMimeData(data)
            drag.setPixmap(self.timeline.drag_handle.grab())
            self.note.setText("Drop the marked WAV into another app.")
            if drag.exec(Qt.DropAction.CopyAction) == Qt.DropAction.CopyAction:
                self.note.setText("Shared the marked section as a WAV.")
                return  # The receiving app may still need to read it.
        self.note.setText("Section drag cancelled.")
        try:
            audio.unlink(missing_ok=True)
        except OSError:
            pass  # The cache will try again later.

    def _extract_section(self) -> None:
        source, section = self.last_take, self.lane.section
        if self._extracting or self.take is not None or source is None or section is None:
            return
        bpm = self.lane.bpm
        self._extracting = True
        self.timeline.set_busy(True, self._export is not None)
        self.note.setText(f"Extracting a section of {source.name}…")

        def work() -> None:
            try:
                path = extract_section(source, section, bpm)
            except Exception as e:
                self.extracted.emit(source, None, str(e) or "Could not read the Take's MIDI.")
            else:
                self.extracted.emit(source, path, "")

        threading.Thread(target=work).start()

    def _extracted(self, source: Path, path: Path | None, error: str) -> None:
        self._extracting = False
        self.timeline.set_busy(False, self._export is not None)
        if path is None:
            self.note.setText(f"Could not extract the section. {error}")
            return
        self.note.setText(f"Saved the section as {path.name}.")
        self._fill_take_list()
        if self.take is None and self.last_take == source:
            self._load_take(path)

    # MP3 export --------------------------------------------------------------

    def _show_export(self) -> None:
        busy = self._export is not None
        self.timeline.set_busy(self._extracting, busy)
        self.export_btn.setEnabled(busy or self.take_list.selected_path() is not None)
        self.export_btn.setText("Cancel export" if busy else "Export MP3…")
        self.export_btn.setToolTip(
            "Stop exporting and discard the unfinished MP3" if busy else
            "Select one Take to save its audio as an MP3"
        )

    def _export_clicked(self) -> None:
        if self._export is not None:
            self._stop(self._export)
            self._export_done("MP3 export cancelled.")
        elif (path := self.take_list.selected_path()) is not None:
            self._export_mp3(path)

    def _section_mp3(self) -> None:
        if self.take is None and self.last_take is not None and self.lane.section is not None:
            self._export_mp3(self.last_take, self.lane.section)

    def _export_mp3(self, path: Path, section: Section | None = None) -> None:
        if self._export is not None:
            return
        suggested = path.with_suffix(".mp3")
        if section:
            suggested = suggested.with_stem(f"{path.stem}-section")
        name, _ = QFileDialog.getSaveFileName(
            self, "Export section as MP3" if section else "Export MP3", str(suggested), "MP3 audio (*.mp3)",
            options=QFileDialog.Option.DontConfirmOverwrite,
        )
        if not name:
            return
        # Confirm the actual output name, including any extension we added.
        target = Path(name if name.lower().endswith(".mp3") else name + ".mp3")
        overwrite = target.exists()
        if overwrite and QMessageBox.question(
            self, "Export MP3", f"{target.name} already exists. Replace it?",
            defaultButton=QMessageBox.StandardButton.No,
        ) != QMessageBox.StandardButton.Yes:
            return
        self._export = Mp3Export(path, target, overwrite=overwrite, section=section)
        self._export.completed.connect(self._export_done)
        self.note.setText(f"Exporting {path.name} to {target.name}…")
        self._show_export()
        self._export.encode()

    def _export_done(self, error: str) -> None:
        assert self._export is not None
        target = self._export.target
        self._export.deleteLater()
        self._export = None
        self._show_export()
        self.note.setText(error or f"Exported {target}.")

    # Rename and delete -------------------------------------------------------

    def _rename_current(self) -> None:
        if (path := self.take_list.selected_path()) is not None:
            self._rename(path)

    def _delete_current(self) -> None:
        if (path := self.take_list.selected_path()) is not None:
            self._delete(path)

    def _rename(self, path: Path) -> None:
        name, ok = QInputDialog.getText(self, "Rename Take", "New name:", QLineEdit.EchoMode.Normal, path.stem)
        if not ok or name.strip() in ("", path.stem):
            return
        loaded = path == self.last_take
        if loaded:
            self._stop_playback()
            self.player.setSource(QUrl())  # let go of the file
        try:
            new = rename_take(path, name)
        except (RenameError, OSError) as e:
            QMessageBox.warning(self, "Rename Take", f"Could not rename {path.name}: {e}")
            new = path
        if loaded:
            self._load_take(new)
        self._fill_take_list()

    def _delete(self, path: Path) -> None:
        answer = QMessageBox.question(
            self, "Delete Take",
            f"Move {path.name} to the trash?\n\nYou can restore it from the trash.",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        if path == self.last_take:
            self._stop_playback()
            self.player.setSource(QUrl())
            self.last_take = None
            self.timeline.unload_take()
            self.lane.set_empty_text("No Take selected")
            self.lane.show_take([], "")
            self.take_name.setText("No Take selected")
            self.take_length.setText("")
        key = section_key(path)
        for file in (path, midi_path(path)):  # the Take's audio and its Synth MIDI go together
            if file != path and not file.exists():
                continue
            result = QFile.moveToTrash(str(file))  # PyQt6 returns (ok, path in trash)
            if not (result[0] if isinstance(result, tuple) else result):
                QMessageBox.warning(self, "Delete Take", f"Could not move {file.name} to the trash.")
            elif file == path and key is not None:
                self.settings.remove(key)
        self._fill_take_list()
        self._refresh()

    def _load_take(self, path: Path) -> None:
        self.last_take = path
        self._select_in_list()
        self._stop_playback()
        self.player.setSource(QUrl.fromLocalFile(str(path)))
        self.take_name.setText(path.name)
        self.take_length.setText("")
        self.timeline.load_take(path)
        self.lane.set_empty_text("Drawing waveform…")

        def work() -> None:
            try:
                columns, seconds = wav_columns(path)
            except (OSError, ValueError, EOFError, wave.Error):
                columns, seconds = [], 0.0
            self.take_drawn.emit(path, columns, seconds, saved_bpm(midi_path(path)))

        threading.Thread(target=work, daemon=True).start()
        self._refresh()

    def _take_drawn(self, path: Path, columns: list[float], seconds: float, bpm: float) -> None:
        if path != self.last_take or self.take is not None:
            return
        self.timeline.set_midi_tempo(bpm)
        self.take_length.setText(_clock(seconds))
        self.lane.set_empty_text("Empty Take")
        if seconds and self.lane.duration == seconds:
            self.lane.set_columns(columns)
        else:
            self.lane.show_take(columns, path.name, seconds)

    def _play_pause(self) -> None:
        if self.take is not None or self.last_take is None:
            return
        if self._preview_pending:
            self._preview_pending = False
            self._refresh()
        elif self._loop is not None:
            self._pause_loop()
        elif self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.player.pause()
        else:
            self._play()

    def _play(self) -> None:
        self._preview_pending = False
        section = self.lane.section
        ms = self.player.position()
        if section and self.timeline.loop.isChecked() and self.last_take is not None:
            if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
                self.player.pause()
            self._loop = SectionLoop(self)
            self._loop.failed.connect(self._loop_failed)
            volume = 0.0 if self.audio_out.isMuted() else self.audio_out.volume()
            # Home and Stop park the media player at In, rounded to milliseconds.
            position = section.start if ms == round(section.start * 1000) else ms / 1000
            try:
                self._loop.start(self.last_take, section, position, volume)
            except (OSError, EOFError, ValueError, wave.Error) as error:
                self._loop_failed(str(error))
            self._refresh()
            return
        if section:
            # Qt ignores seeks while loading. Never preview from zero before In.
            if self.player.mediaStatus() == QMediaPlayer.MediaStatus.LoadingMedia:
                self._preview_pending = True
                self._refresh()
                return
            if not section.start <= ms / 1000 < section.end:
                self._to_start()
        self.player.play()

    def _media_status_changed(self, status: QMediaPlayer.MediaStatus) -> None:
        if not self._preview_pending:
            return
        if status == QMediaPlayer.MediaStatus.LoadedMedia:
            self._play()
        elif status in (QMediaPlayer.MediaStatus.NoMedia, QMediaPlayer.MediaStatus.InvalidMedia):
            self._preview_pending = False
            self._refresh()

    def _loop_toggled(self, on: bool) -> None:
        if on and self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self._play()
        elif not on and self._loop is not None:
            self._pause_loop()
            if self.lane.section is not None:  # finish the current pass in preview mode
                self.player.play()

    def _loop_bounds_changed(self) -> None:
        if self._loop is not None and self.lane.section is not None:
            try:
                self._loop.set_section(self.lane.section)
            except (OSError, ValueError, wave.Error) as error:
                self._loop_failed(str(error))

    def _loop_failed(self, error: str) -> None:
        self._stop_playback()
        self.timeline.loop.setChecked(False)
        self.note.setText(f"Could not loop this section. {error}")

    def _pause_loop(self) -> None:
        assert self._loop is not None
        position = self._loop.position()
        self._loop.close()
        self._loop = None
        self.player.setPosition(round(position * 1000))
        self._refresh()

    def _stop_playback(self) -> None:
        self._preview_pending = False
        if self._loop is not None:
            self._loop.close()
            self._loop = None
        self.player.stop()
        self._refresh()

    def _stop_clicked(self) -> None:
        if self.take is not None:
            self.record_btn.setChecked(False)
            self._finish_take(cut_short=False)
            self._refresh()
        else:
            self._stop_playback()
            self._to_start()

    def _to_start(self) -> None:
        if self.take is None:
            self._set_position(self.lane.section.start if self.lane.section else 0)

    def _set_position(self, seconds: float) -> None:
        if self._loop is not None:
            try:
                self._loop.seek(seconds)
            except (OSError, ValueError, wave.Error) as error:
                self._loop_failed(str(error))
        else:
            self.player.setPosition(round(seconds * 1000))

    def _seek(self, fraction: float) -> None:
        duration = self.lane.duration
        if duration > 0:
            self._set_position(duration * fraction)

    def _position_changed(self, ms: int) -> None:
        duration = self.player.duration()
        if duration > 0 and self.take is None and self._loop is None:
            self.lane.set_position(ms / duration)
            section = self.lane.section
            if (section and ms >= section.end * 1000
                    and self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState):
                self.player.pause()
                self._to_start()

    def _open_folder(self) -> None:
        folder = takes_folder()
        folder.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    # Display -----------------------------------------------------------------

    def _refresh(self) -> None:
        connected = self.synth is not None
        if connected:
            self.status.setText(f"● FM-1 connected · {self.synth.rate / 1000:g} kHz")
            self.status.setStyleSheet("color: #5fb3a8;")
        else:
            self.status.setText("○ Synth not connected")
            self.status.setStyleSheet("color: #8a93a3;")
            self.pc_only_btn.setEnabled(False)
            self.pc_only_btn.setToolTip(PC_ONLY_TIP)
            self.firmware.setText("")
            self.firmware.setToolTip("")
        recording = self.take is not None
        playing = (self._preview_pending or self._loop is not None
                   or self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState)
        self.record_btn.setEnabled(connected)
        self.record_btn.setChecked(recording)
        has_take = self.last_take is not None and not recording
        self.play_btn.setEnabled(has_take)
        self.start_btn.setEnabled(has_take)
        self.play_btn.setText("❚❚" if playing else "▶")
        self._show_keep()

    def _tick(self) -> None:
        self._drain_midi()
        self._show_keep()
        levels, self._levels = self._levels, [0.0, 0.0]
        self.meter.push(levels)
        self.meter_db.setText(db_text(max(levels)))
        if self.take is not None:
            self.time.show_time(self.take.seconds, recording=True)
            self.lane.update()
        elif self._loop is not None:
            position = self._loop.position()
            self.lane.set_position(position / self.lane.duration)
            self.time.show_time(position, recording=False)
        else:
            self.time.show_time(self.player.position() / 1000, recording=False)

    # Shutdown ----------------------------------------------------------------

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._extracting or self._preparing_drag:
            self.note.setText("Please wait for the section to finish saving before closing.")
            event.ignore()
            return
        if self._export is not None:
            answer = QMessageBox.question(
                self, "Export MP3", "An MP3 is still exporting. Cancel the export and quit?",
                defaultButton=QMessageBox.StandardButton.No,
            )
            if self._export is not None and answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            self._stop(self._export)
            self._export = None
        self.timeline.unload_take()
        if self.take is not None:  # closing stops and saves the Take
            self._drain_midi()
            self.take.close()
            self.take = None
        self._drain_midi()
        self.rewind.close()  # what the Rewind holds stays for next time
        self._stop_playback()
        self._stop_remote()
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
    app.setStyleSheet(STYLE)
    window = Window()
    signal.signal(signal.SIGINT, lambda *_: window.close())
    window.show()
    return app.exec()
