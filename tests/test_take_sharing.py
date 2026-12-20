import os
import shutil
import subprocess
from pathlib import Path
from unittest.mock import Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6.QtCore import QEvent, QPoint, QSettings, Qt
from PyQt6.QtTest import QSignalSpy, QTest
from PyQt6.QtWidgets import QApplication, QFileDialog, QMessageBox

from fm1desk import app
from fm1desk.smf import midi_file_bytes
from fm1desk.takes import Section, Take, midi_path, rename_take
from fm1desk.timeline import section_key


@pytest.fixture(scope="module", autouse=True)
def application():
    yield QApplication.instance() or QApplication([])


@pytest.fixture
def desk(tmp_path, monkeypatch):
    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    monkeypatch.setattr(app, "QSettings", lambda *_: settings)
    monkeypatch.setattr(app, "rewind_folder", lambda: tmp_path / "rewind")
    monkeypatch.setattr(app, "takes_folder", lambda: tmp_path)
    monkeypatch.setattr(app, "detect_synth", lambda: None)
    monkeypatch.setattr(app, "QAudioOutput", Mock())
    monkeypatch.setattr(app, "QMediaPlayer", Mock())
    window = app.Window()
    window.player.duration.return_value = 0
    window.player.position.return_value = 0
    window._meter_timer.stop()
    yield window
    if window._export is not None:
        window.export_btn.click()
    window.close()


def saved_take(folder, name):
    take = Take(folder, 48000, 2)
    take.write(bytes(48000 * 4))
    take.add_midi(take.start_time, b"\x90\x3c\x60")
    return rename_take(take.close(), name)


def wait_for_waveform(desk):
    # Wait for the UI to handle the worker's signal, even if it already fired.
    for _ in range(500):
        if desk.take_length.text():
            return
        QTest.qWait(10)
    pytest.fail("The waveform did not finish loading")


def load_take(desk, path):
    desk._load_take(path)
    wait_for_waveform(desk)


def test_remember_each_section_and_loop_without_auto_playing(desk, tmp_path):
    first = saved_take(tmp_path, "Flöte #1")
    second = saved_take(tmp_path, "Bass")
    originals = {p: p.read_bytes() for p in (first, midi_path(first), second, midi_path(second))}
    load_take(desk, first)
    lane = desk.lane
    lane.resize(1001, 200)
    QTest.mousePress(lane, Qt.MouseButton.LeftButton, pos=QPoint(100, 75))
    QTest.mouseMove(lane, QPoint(634, 75))
    QTest.mouseRelease(lane, Qt.MouseButton.LeftButton, pos=QPoint(635, 75))
    desk.timeline.loop.click()
    load_take(desk, second)
    assert lane.section is None and not desk.timeline.loop.isChecked()
    lane.set_position(12347 / 48000)
    desk.timeline.mark_in.click()
    lane.set_position(39991 / 48000)
    desk.timeline.mark_out.click()
    desk.timeline.loop.click()
    desk.timeline.loop.click()
    load_take(desk, first)
    assert lane.section == Section(.1, .635)
    assert desk.timeline.loop.isChecked() and desk.timeline.extract.isEnabled()
    assert desk._loop is None
    desk.player.play.assert_not_called()
    desk.timeline.clear.click()
    load_take(desk, second)
    assert lane.section == Section(12347 / 48000, 39991 / 48000)
    assert not desk.timeline.loop.isChecked() and desk.timeline.loop.isEnabled()
    load_take(desk, first)
    assert lane.section is None and not desk.timeline.loop.isEnabled()
    assert all(p.read_bytes() == data for p, data in originals.items())


def test_grid_survives_without_markers_and_clear_only_forgets_the_section(desk, tmp_path):
    first = saved_take(tmp_path, "Funk")
    second = saved_take(tmp_path, "Waltz")
    midi_path(second).write_bytes(midi_file_bytes([], bpm=96))
    originals = {p: p.read_bytes() for p in (first, midi_path(first), second, midi_path(second))}
    grid = desk.timeline
    load_take(desk, first)
    grid.tempo.setValue(137.25)
    grid.snap.click()
    load_take(desk, second)
    assert grid.tempo.value() == desk.lane.bpm == 96
    assert not grid.snap.isChecked() and not desk.lane.snap
    grid.tempo.setValue(84.5)
    load_take(desk, first)
    assert grid.tempo.value() == desk.lane.bpm == 137.25
    assert grid.snap.isChecked() and desk.lane.snap
    assert desk.lane.section is None
    desk.lane.set_position(.41)
    grid.mark_in.click()
    assert desk.lane.section == Section(60 / 137.25, 1)
    grid.loop.click()
    grid.clear.click()
    load_take(desk, second)
    assert grid.tempo.value() == desk.lane.bpm == 84.5 and not grid.snap.isChecked()
    load_take(desk, first)
    assert grid.tempo.value() == desk.lane.bpm == 137.25
    assert grid.snap.isChecked() and desk.lane.snap
    assert desk.lane.section is None and not grid.loop.isChecked()
    grid.snap.click()
    load_take(desk, first)
    assert not grid.snap.isChecked() and not desk.lane.snap
    assert grid.tempo.value() == 137.25
    assert all(p.read_bytes() == data for p, data in originals.items())


def test_snap_and_legacy_markers_follow_midi_until_tempo_is_edited(desk, tmp_path):
    path = saved_take(tmp_path, "Old Take")
    desk.settings.setValue(section_key(path), '{"in":0.1,"out":0.6,"loop":true}')
    midi_path(path).write_bytes(midi_file_bytes([], bpm=93))
    load_take(desk, path)
    assert desk.lane.bpm == 93 and not desk.lane.snap
    desk.timeline.snap.click()
    midi_path(path).write_bytes(midi_file_bytes([], bpm=115))
    load_take(desk, path)
    assert desk.lane.bpm == 115 and desk.lane.snap
    assert desk.lane.section == Section(.1, .6) and desk.timeline.loop.isChecked()
    desk._load_take(path)
    desk.timeline.tempo.setValue(122.5)  # edit before the worker returns the MIDI tempo
    wait_for_waveform(desk)
    assert desk.lane.bpm == 122.5
    load_take(desk, path)
    assert desk.lane.bpm == 122.5 and desk.lane.snap
    assert desk.lane.section == Section(.1, .6) and desk.timeline.loop.isChecked()


def test_switching_takes_commits_a_typed_bpm_to_the_previous_take(desk, tmp_path):
    first = saved_take(tmp_path, "Funk")
    second = saved_take(tmp_path, "Bass")
    load_take(desk, first)
    tempo = desk.timeline.tempo
    tempo.selectAll()
    QTest.keyClicks(tempo, "138")
    load_take(desk, second)
    assert desk.lane.bpm == 120
    load_take(desk, first)
    assert desk.lane.bpm == 138


def test_bad_grid_settings_do_not_discard_markers_and_vice_versa(desk, tmp_path):
    path = saved_take(tmp_path, "Sketch")
    key = section_key(path)
    desk.settings.setValue(key, '{"bpm":401,"snap":"false","in":0,"out":0.5,"loop":true}')
    load_take(desk, path)
    assert desk.lane.bpm == 120 and not desk.lane.snap
    assert desk.lane.section == Section(0, .5) and desk.timeline.loop.isChecked()
    desk.settings.setValue(key, '{"bpm":95.75,"snap":true,"in":3,"out":0.5,"loop":true}')
    load_take(desk, path)
    assert desk.lane.bpm == 95.75 and desk.lane.snap
    assert desk.lane.section is None and not desk.timeline.loop.isChecked()


def test_timeline_survives_restart_and_rename_but_not_reuse_of_a_name(desk, tmp_path, monkeypatch):
    source = saved_take(tmp_path, "Riff")
    load_take(desk, source)
    desk.lane._select(.25, .75)
    desk.timeline.loop.click()
    desk.timeline.tempo.setValue(112.75)
    desk.timeline.snap.click()
    desk.close()
    renamed = rename_take(source, "New name")
    monkeypatch.setattr(app, "QSettings", lambda *_: QSettings(
        str(tmp_path / "settings.ini"), QSettings.Format.IniFormat))
    reopened = app.Window()
    try:
        wait_for_waveform(reopened)
        assert reopened.last_take == renamed
        assert reopened.lane.section == Section(.25, .75)
        assert reopened.timeline.loop.isChecked()
        assert reopened.lane.bpm == 112.75 and reopened.lane.snap
        reopened.player.play.assert_not_called()
        replacement = saved_take(tmp_path, "Riff")
        load_take(reopened, replacement)
        assert reopened.lane.section is None and not reopened.timeline.loop.isChecked()
        assert reopened.lane.bpm == 120 and not reopened.lane.snap
    finally:
        reopened.close()


@pytest.mark.parametrize("value", [
    "broken",
    '{"in":0.2,"out":0.1,"loop":true}',
    '{"in":0.2,"out":2,"loop":true}',
    '{"in":0,"out":0.000001,"loop":true}',
    '{"in":0,"out":1,"loop":"false"}',
])
def test_invalid_saved_section_leaves_whole_take_available(desk, tmp_path, value):
    source = saved_take(tmp_path, "Pulse")
    desk.settings.setValue(section_key(source), value)
    load_take(desk, source)
    assert desk.lane.duration == 1 and desk.lane.section is None
    assert not desk.timeline.loop.isChecked() and not desk.timeline.loop.isEnabled()
    desk._play_pause()
    desk.player.play.assert_called_once()


def test_delete_forgets_only_a_successfully_trashed_take(desk, tmp_path, monkeypatch):
    source = saved_take(tmp_path, "Pulse")
    key = section_key(source)
    load_take(desk, source)
    desk.lane._select(.25, .75)
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QMessageBox, "warning", Mock())
    trash = Mock(return_value=(False, ""))
    monkeypatch.setattr(app.QFile, "moveToTrash", trash)
    desk._delete(source)
    assert desk.settings.contains(key)
    trash.return_value = (True, "trash")
    desk._delete(source)
    assert not desk.settings.contains(key)


@pytest.fixture
def loop_sink(monkeypatch):
    from fm1desk import loop

    sink = Mock()
    sink.bytesFree.return_value = 4800 * 4
    sink.start.return_value.write.side_effect = len
    sink.processedUSecs.return_value = 0
    monkeypatch.setattr(loop, "QAudioSink", lambda *_: sink)
    return sink


def test_play_uses_saved_loop_before_waveform_finishes(desk, tmp_path, loop_sink):
    source = saved_take(tmp_path, "Riff")
    load_take(desk, source)
    desk.lane._select(.25, .75)
    desk.timeline.loop.click()
    load_take(desk, saved_take(tmp_path, "Other"))
    desk._pick_take(source, play=True)
    assert desk._loop.position() == .25
    desk.player.play.assert_not_called()
    desk.lane._select(.1, .75)
    wait_for_waveform(desk)
    assert desk.lane.section == Section(.1, .75) and desk._loop is not None
    loop_sink.reset.assert_not_called()


def test_preview_waits_until_qt_can_seek_to_the_restored_in_marker(desk, tmp_path):
    source = saved_take(tmp_path, "Pulse")
    other = saved_take(tmp_path, "New")
    load_take(desk, source)
    desk.lane._select(.25, .75)
    load_take(desk, other)
    status = app.QMediaPlayer.MediaStatus
    desk.player.mediaStatus.return_value = status.LoadingMedia
    desk._pick_take(source, play=True)
    wait_for_waveform(desk)
    desk.player.play.assert_not_called()
    desk.player.setPosition.reset_mock()
    desk.player.mediaStatus.return_value = status.LoadedMedia
    desk._media_status_changed(status.LoadedMedia)
    desk.player.setPosition.assert_called_once_with(250)
    desk.player.play.assert_called_once()

    desk.player.mediaStatus.return_value = status.LoadingMedia
    desk._play_pause()
    load_take(desk, other)
    desk.player.mediaStatus.return_value = status.LoadedMedia
    desk._media_status_changed(status.LoadedMedia)
    desk.player.play.assert_called_once()  # switching Takes cancelled the pending preview


def test_drag_offers_wavs_as_local_files_even_after_a_folder_refresh(desk, tmp_path):
    view = desk.take_list
    assert view.dragEnabled() and not view.acceptDrops()
    assert view.mimeData([view.item(0)]) is None  # No Takes yet
    assert not desk.export_btn.isEnabled()
    paths = {saved_take(tmp_path, name) for name in ("Riff #1", "Flöte & bass")}
    desk._fill_take_list()
    view.setCurrentRow(0)
    assert desk.export_btn.isEnabled()
    view.item(1).setSelected(True)
    desk._fill_take_list()
    assert not desk.export_btn.isEnabled()
    data = view.model().mimeData(view.selectedIndexes())
    assert data.hasFormat("text/uri-list")
    assert {url.toLocalFile() for url in data.urls()} == {str(p) for p in paths}
    for path in paths:
        assert midi_path(path).exists()
        path.unlink()
    assert view.mimeData(view.selectedItems()) is None


def choose_file(desk, monkeypatch, target):
    desk._fill_take_list()
    desk.take_list.setCurrentRow(0)
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **kw: (str(target), ""))
    desk.export_btn.click()


@pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="needs FFmpeg")
@pytest.mark.parametrize("replace", [False, True])
def test_export_makes_a_stereo_mp3_and_keeps_both_originals(desk, tmp_path, monkeypatch, replace):
    wav = saved_take(tmp_path, "Riff #1")
    originals = {p: p.read_bytes() for p in (wav, midi_path(wav))}
    target = tmp_path / "Riff v1.2.mp3"
    if replace:
        target.write_bytes(b"old")
        monkeypatch.setattr(QMessageBox, "question", lambda *a, **kw: QMessageBox.StandardButton.Yes)
    choose_file(desk, monkeypatch, target.with_suffix(""))
    assert desk._export.waitForFinished(10000)
    assert desk._export is None
    assert str(target) in desk.note.text()
    result = subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "stream=codec_name,channels,sample_rate",
        "-of", "csv=p=0", str(target),
    ], text=True)
    assert result.strip() == "mp3,48000,2"
    assert all(p.read_bytes() == data for p, data in originals.items())


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs FFmpeg")
def test_file_created_during_export_is_never_overwritten(desk, tmp_path, monkeypatch):
    wav = saved_take(tmp_path, "Idea")
    target = wav.with_suffix(".mp3")
    choose_file(desk, monkeypatch, target)
    target.write_bytes(b"someone else's file")
    assert desk._export.waitForFinished(10000)
    assert target.read_bytes() == b"someone else's file"
    assert not desk.note.text().startswith("Exported")


def test_overwrite_checks_the_final_name_and_can_be_declined(desk, tmp_path, monkeypatch):
    wav = saved_take(tmp_path, "Idea")
    target = wav.with_suffix(".mp3")
    target.write_bytes(b"old")
    question = Mock(return_value=QMessageBox.StandardButton.No)
    monkeypatch.setattr(QMessageBox, "question", question)
    choose_file(desk, monkeypatch, target.with_suffix(""))
    assert target.name in question.call_args.args[2]
    assert desk._export is None and target.read_bytes() == b"old"


def test_missing_encoder_leaves_the_previous_export_intact(desk, tmp_path, monkeypatch):
    wav = saved_take(tmp_path, "Idea")
    target = wav.with_suffix(".mp3")
    target.write_bytes(b"old")
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **kw: QMessageBox.StandardButton.Yes)
    choose_file(desk, monkeypatch, target)
    if desk._export is not None:
        desk._export.waitForFinished(5000)
    assert desk._export is None and "Install ffmpeg" in desk.note.text()
    assert target.read_bytes() == b"old"
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert not list(tmp_path.glob(".fm1-*"))


def test_cancel_discards_unfinished_output(desk, tmp_path, monkeypatch):
    wav = saved_take(tmp_path, "Idea")
    encoder = tmp_path / "ffmpeg"
    encoder.write_text("#!/bin/sh\nexec /bin/sleep 30\n")
    encoder.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    target = wav.with_suffix(".mp3")
    choose_file(desk, monkeypatch, target)
    assert desk._export.waitForStarted(5000)
    assert not target.exists()
    desk.export_btn.click()
    assert desk._export is None and desk.export_btn.isEnabled()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert not target.exists() and not list(tmp_path.glob(".fm1-*"))


def test_drag_markers_snap_resize_zoom_and_clear(desk):
    lane = desk.lane
    lane.show_take([0.3] * 100, "test.wav", 10)
    lane.resize(1001, 200)
    seeks = []
    lane.seek_requested.connect(seeks.append)

    def drag(x1, x2):
        QTest.mousePress(lane, Qt.MouseButton.LeftButton, pos=QPoint(x1, 75))
        QTest.mouseMove(lane, QPoint(x2, 75))
        QTest.mouseRelease(lane, Qt.MouseButton.LeftButton, pos=QPoint(x2, 75))

    QTest.mouseClick(lane, Qt.MouseButton.LeftButton, pos=QPoint(400, 75))
    assert seeks == [0.4] and lane.section is None
    desk.timeline.snap.click()
    desk.timeline.tempo.setValue(60)
    drag(684, 236)
    assert lane.section == Section(2, 7)
    drag(200, 320)
    assert lane.section == Section(3, 7)
    assert seeks == [0.4] and desk.timeline.extract.isEnabled()
    desk.timeline.plus.click()
    assert lane.start == 2.5 and lane.span == 5
    drag(900, 692)
    assert lane.section == Section(3, 6)
    desk.timeline.fit.click()
    assert lane.section == Section(3, 6) and lane.span == 10
    desk.timeline.clear.click()
    assert lane.section is None and not desk.timeline.extract.isEnabled()
    lane.show_recording([0.5])
    drag(100, 800)
    assert lane.section is None and seeks == [0.4]


@pytest.mark.parametrize("use_handle", [False, True])
def test_drag_marked_audio_shares_one_wav_and_preserves_markers(desk, tmp_path, monkeypatch, use_handle):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    drag = Mock()
    drag.exec.return_value = Qt.DropAction.CopyAction
    monkeypatch.setattr(app, "QDrag", lambda _: drag)
    source = saved_take(tmp_path, "Riff #1")
    desk.last_take = source
    desk._take_drawn(source, [0.5], 1, 120)
    lane = desk.lane
    lane.resize(1001, 200)
    lane.set_position(0.25)
    lane.set_marker(True)
    lane.set_position(0.75)
    lane.set_marker(False)
    ready = QSignalSpy(desk.drag_ready)
    widget = desk.timeline.drag_handle if use_handle else lane
    start = widget.rect().center()
    finish = start + QPoint(0, QApplication.startDragDistance() + 2)
    QTest.mousePress(widget, Qt.MouseButton.LeftButton, pos=start)
    try:
        QTest.mouseMove(widget, finish)
        assert ready or ready.wait(5000)
    finally:
        QTest.mouseRelease(widget, Qt.MouseButton.LeftButton, pos=finish)
    drag.exec.assert_called_once_with(Qt.DropAction.CopyAction)
    data = drag.setMimeData.call_args.args[0]
    assert data.hasFormat("text/uri-list") and len(data.urls()) == 1
    cached = Path(data.urls()[0].toLocalFile())
    assert cached.is_file() and cached != source and not midi_path(cached).exists()
    assert lane.section == Section(0.25, 0.75) and desk.last_take == source
    assert list(tmp_path.glob("*.wav")) == [source]
    desk.player.setPosition.assert_not_called()


def test_click_inside_seeks_and_ruler_can_replace_the_marked_section(desk):
    lane = desk.lane
    lane.show_take([0.3], "demo.wav", 10)
    lane.resize(1001, 200)
    lane.set_marker(True)
    seeks = QSignalSpy(lane.seek_requested)
    drags = QSignalSpy(lane.drag_requested)
    QTest.mouseClick(lane, Qt.MouseButton.LeftButton, pos=QPoint(400, 80))
    assert seeks[0] == [0.4]
    QTest.mousePress(lane, Qt.MouseButton.LeftButton, pos=QPoint(200, 8))
    QTest.mouseMove(lane, QPoint(800, 8))
    QTest.mouseRelease(lane, Qt.MouseButton.LeftButton, pos=QPoint(800, 8))
    assert lane.section == Section(2, 8) and not drags


def test_cancelled_drag_discards_only_its_cache_file(desk, tmp_path, monkeypatch):
    drag = Mock()
    drag.exec.return_value = Qt.DropAction.IgnoreAction
    monkeypatch.setattr(app, "QDrag", lambda _: drag)
    monkeypatch.setattr(QApplication, "mouseButtons", lambda: Qt.MouseButton.LeftButton)
    desk.lane.show_take([0.3], "demo.wav", 1)
    desk.lane.set_marker(True)
    cached = tmp_path / "cancelled.wav"
    cached.touch()
    desk._drag_ready(desk.lane.section, cached, "")
    drag.exec.assert_called_once()
    assert not cached.exists() and desk.lane.section == Section(0, 1)


def test_mark_at_playhead_preview_and_extract_new_take(desk, tmp_path, monkeypatch):
    from fm1desk.takes import list_takes

    source = saved_take(tmp_path, "Riff")
    desk.last_take = source
    desk._take_drawn(source, [0.5], 1, 100)
    assert desk.lane.bpm == 100
    desk.lane.set_position(0.25)
    desk.timeline.mark_in.click()
    desk.lane.set_position(0.75)
    desk.timeline.mark_out.click()
    assert desk.lane.section == Section(0.25, 0.75)
    desk.player.position.return_value = 0
    desk._play_pause()
    desk.player.setPosition.assert_called_with(250)
    desk.player.play.assert_called_once()
    desk.player.duration.return_value = 1000
    desk.player.playbackState.return_value = app.QMediaPlayer.PlaybackState.PlayingState
    desk._position_changed(750)
    desk.player.pause.assert_called_once()

    load = Mock()
    monkeypatch.setattr(desk, "_load_take", load)
    finished = QSignalSpy(desk.extracted)
    desk.timeline.extract.click()
    assert finished.wait(5000)
    target = finished[0][1]
    load.assert_called_once_with(target)
    assert {t.path: t.seconds for t in list_takes(tmp_path)} == {source: 1.0, target: 0.5}
    assert midi_path(target).exists()
    desk.lane.show_take([], "")
    assert desk.lane.section is None and not desk.timeline.mp3.isEnabled()


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs FFmpeg")
def test_section_mp3_has_only_the_marked_audio(desk, tmp_path, monkeypatch):
    import array

    take = Take(tmp_path, 48000, 1)
    take.write(bytes(24000) + array.array("h", [8000, 0, -8000, 0] * 6000).tobytes() + bytes(24000))
    source = take.close()
    desk.last_take = source
    desk._take_drawn(source, [0.5], 1, 120)
    desk.lane.set_position(0.25)
    desk.timeline.mark_in.click()
    desk.lane.set_position(0.75)
    desk.timeline.mark_out.click()
    target = tmp_path / "section.mp3"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **kw: (str(target), ""))
    desk.timeline.mp3.click()
    assert desk._export.waitForFinished(10000)
    samples = array.array("h", subprocess.check_output([
        "ffmpeg", "-v", "error", "-i", str(target), "-f", "s16le", "-",
    ]))
    assert len(samples) == 24000
    assert max(samples[:1000]) > 5000 and max(samples[-1000:]) > 5000


def test_loop_uses_the_transport_and_resets_with_the_section(desk, tmp_path, loop_sink):
    sink = loop_sink
    source = saved_take(tmp_path, "Pulse")
    desk.last_take = source
    desk._take_drawn(source, [0.5], 1, 120)
    toggle = desk.timeline.loop
    assert not toggle.isEnabled() and not toggle.isChecked()
    desk.lane._select(.25, .75)
    toggle.click()
    assert toggle.isChecked() and desk._loop is None

    desk._play_pause()
    desk.player.play.assert_not_called()
    assert desk._loop.position() == .25
    sink.processedUSecs.return_value = 50000
    desk._tick()
    assert desk.lane._position == .30
    desk._play_pause()
    assert desk._loop is None and toggle.isChecked()
    desk.player.setPosition.assert_called_with(300)
    desk.player.position.return_value = 300
    sink.processedUSecs.return_value = 0
    desk._play_pause()
    assert desk._loop.position() == .30
    desk._seek(.65)
    assert desk._loop.position() == .65
    desk._to_start()
    assert desk._loop.position() == .25
    desk._stop_clicked()
    desk.player.setPosition.assert_called_with(250)
    assert desk._loop is None and toggle.isChecked()

    desk._play_pause()
    desk.lane.clear_section()
    assert desk._loop is None and not toggle.isChecked() and not toggle.isEnabled()
    desk.player.play.assert_not_called()
    desk.lane._select(.1, .2)
    assert not toggle.isChecked()


def test_loop_can_be_toggled_during_playback(desk, tmp_path, monkeypatch):
    stream = Mock()
    stream.position.return_value = 0.6
    monkeypatch.setattr(app, "SectionLoop", lambda _: stream)
    path = saved_take(tmp_path, "Pulse")
    desk.last_take = path
    desk._take_drawn(path, [0.5], 1, 120)
    desk.lane._select(.25, .75)
    desk.player.playbackState.return_value = app.QMediaPlayer.PlaybackState.PlayingState
    desk.player.position.return_value = 450
    desk.timeline.loop.click()
    desk.player.pause.assert_called_once()
    assert stream.start.call_args.args[:3] == (path, Section(.25, .75), .45)
    desk.lane._select(.5, 1)
    stream.set_section.assert_called_once_with(Section(.5, 1))
    desk.timeline.loop.click()
    stream.close.assert_called_once()
    assert desk._loop is None
    desk.player.setPosition.assert_called_with(600)
    desk.player.play.assert_called_once()


def test_unavailable_loop_output_leaves_preview_usable(desk, tmp_path, monkeypatch):
    from fm1desk import loop

    sink = Mock()
    sink.start.return_value = None
    monkeypatch.setattr(loop, "QAudioSink", lambda *_: sink)
    desk.last_take = saved_take(tmp_path, "Riff")
    desk._take_drawn(desk.last_take, [0.5], 1, 120)
    desk.lane._select(.25, .75)
    desk.timeline.loop.click()
    desk._play_pause()
    assert desk._loop is None and not desk.timeline.loop.isChecked()
    assert "audio output" in desk.note.text()
    desk._play_pause()
    desk.player.play.assert_called_once()
