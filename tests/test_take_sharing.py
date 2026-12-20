import os
import shutil
import subprocess
from unittest.mock import Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6.QtCore import QEvent, QSettings
from PyQt6.QtWidgets import QApplication, QFileDialog, QMessageBox

from fm1desk import app
from fm1desk.takes import Take, midi_path, rename_take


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
