"""Export a saved Take's audio while the desk keeps capturing the Synth."""

from pathlib import Path

from PyQt6.QtCore import QProcess, QTemporaryFile, pyqtSignal

from .takes import Section


class Mp3Export(QProcess):
    """One FFmpeg run. Only publish the file once encoding has succeeded."""

    completed = pyqtSignal(str)  # empty on success, otherwise a problem to show

    def __init__(self, source: Path, target: Path, *, overwrite: bool, section: Section | None = None) -> None:
        super().__init__()
        self.source = source
        self.target = target
        self._overwrite = overwrite
        self._section = section
        self._temp = QTemporaryFile(str(target.parent / ".fm1-XXXXXX.mp3"), self)
        self.errorOccurred.connect(self._error)
        self.finished.connect(self._finished)

    def encode(self) -> None:
        if not self._temp.open():
            self.completed.emit(self._temp.errorString())
            return
        filename = self._temp.fileName()
        self._temp.close()
        trim = []
        if self._section is not None:
            trim = ["-ss", f"{self._section.start:.9f}", "-t", f"{self._section.duration:.9f}"]
        # -y applies only to our empty temporary file, never to the user's destination.
        self.start("ffmpeg", [
            "-nostdin", "-v", "error", "-xerror", "-abort_on", "empty_output",
            *trim, "-i", str(self.source), "-map", "0:a:0", "-c:a", "libmp3lame",
            "-q:a", "2", "-y", filename,
        ])

    def _error(self, error: QProcess.ProcessError) -> None:
        # A failed start is the one failure for which Qt won't emit finished.
        if error == QProcess.ProcessError.FailedToStart:
            self.completed.emit("Could not start FFmpeg. Install ffmpeg with libmp3lame support.")

    def _finished(self, code: int, status: QProcess.ExitStatus) -> None:
        if code != 0 or status != QProcess.ExitStatus.NormalExit:
            detail = bytes(self.readAllStandardError()).decode(errors="replace").strip()
            if "Unknown encoder" in detail:
                detail = "Install FFmpeg with libmp3lame support to export MP3s."
            elif "Output file is empty" in detail:
                detail = "This Take contains no audio."
            elif not self.source.is_file():
                detail = f"Could not find {self.source.name}."
            self.completed.emit(detail or "FFmpeg stopped unexpectedly.")
            return
        if self._overwrite:
            try:
                Path(self._temp.fileName()).replace(self.target)
            except OSError as e:
                self.completed.emit(str(e))
                return
        elif not self._temp.rename(str(self.target)):
            # Another file may have appeared while FFmpeg was working.
            self.completed.emit(self._temp.errorString())
            return
        self._temp.setAutoRemove(False)
        self.completed.emit("")
