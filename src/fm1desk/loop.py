"""Continuous playback of a marked section, with the wrap inside the PCM stream."""

from __future__ import annotations

import wave
from pathlib import Path

from PyQt6.QtCore import QObject, Qt, QTimer, pyqtSignal
from PyQt6.QtMultimedia import QAudio, QAudioFormat, QAudioSink

from .takes import SAMPLE_WIDTH, Section


class LoopFrames:
    """Read exactly as many frames as the output needs, even across several wraps."""

    def __init__(self, source: wave.Wave_read, section: Section, position: float):
        self.source = source
        self.rate = source.getframerate()
        self.frame_size = source.getnchannels() * source.getsampwidth()
        self.set_section(section)
        self.seek(position)

    def set_section(self, section: Section) -> None:
        self.first, self.stop = section.frames(self.rate, self.source.getnframes())
        if not self.first <= self.source.tell() < self.stop:
            self.source.setpos(self.first)

    def seek(self, seconds: float) -> None:
        frame = round(seconds * self.rate)
        self.source.setpos(frame if self.first <= frame < self.stop else self.first)

    def position(self, queued: int) -> float:
        """Map the output's queued frames back to a position on the original Take."""
        offset = (self.source.tell() - self.first - queued) % (self.stop - self.first)
        return (self.first + offset) / self.rate

    def read(self, count: int) -> bytes:
        result = bytearray()
        while count > 0:
            if self.source.tell() == self.stop:
                self.source.setpos(self.first)
            n = min(count, self.stop - self.source.tell())
            block = self.source.readframes(n)
            if len(block) != n * self.frame_size:
                raise ValueError("The Take ended before the Out marker.")
            # For tiny loops, repeat a whole pass in memory instead of seeking per frame.
            passes = count // n if n == self.stop - self.first else 1
            result.extend(block * passes)
            count -= n * passes
        return bytes(result)


class SectionLoop(QObject):
    """Feed the audio output ahead of time. UI ticks never determine the loop length."""

    failed = pyqtSignal(str)

    def __init__(self, parent: QObject):
        super().__init__(parent)
        self._timer = QTimer(self, interval=10, timeout=self._fill)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._sink: QAudioSink | None = None
        self._source: wave.Wave_read | None = None

    def start(self, path: Path, section: Section, position: float, volume: float) -> None:
        self._source = wave.open(str(path), "rb")
        if self._source.getsampwidth() != SAMPLE_WIDTH:
            raise ValueError("Loop playback needs a 16-bit WAV.")
        self._frames = LoopFrames(self._source, section, position)
        fmt = QAudioFormat()
        fmt.setSampleRate(self._frames.rate)
        fmt.setChannelCount(self._source.getnchannels())
        fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
        self._sink = QAudioSink(fmt, self)
        self._sink.setVolume(volume)
        self._sink.setBufferSize(self._frames.rate // 10 * self._frames.frame_size)
        self._start_output()

    def _start_output(self) -> None:
        self._written = 0
        self._pending = b""
        self._output = self._sink.start()
        if self._output is None:
            raise OSError("Could not open the audio output.")
        self._timer.start()
        self._fill()

    def _fill(self) -> None:
        if self._sink.state() == QAudio.State.StoppedState:
            self.failed.emit("The audio output stopped.")
            return
        try:
            if not self._pending:
                count = self._sink.bytesFree() // self._frames.frame_size
                if count <= 0:
                    return
                self._pending = self._frames.read(count)
            n = self._output.write(self._pending)
            if n < 0:
                raise OSError("Could not write to the audio output.")
            self._written += n
            self._pending = self._pending[n:]
        except (OSError, EOFError, ValueError, wave.Error) as error:
            self.failed.emit(str(error))

    def set_section(self, section: Section) -> None:
        # Apply edits to the next buffer without reopening the audio output.
        self._frames.set_section(section)

    def position(self) -> float:
        played = round(self._sink.processedUSecs() * self._frames.rate / 1_000_000)
        queued = (self._written + len(self._pending)) // self._frames.frame_size - played
        return self._frames.position(max(0, queued))

    def seek(self, seconds: float) -> None:
        self._sink.reset()
        self._frames.seek(seconds)
        self._start_output()

    def close(self) -> None:
        self._timer.stop()
        if self._sink is not None:
            self._sink.reset()
        if self._source is not None:
            self._source.close()
        self.deleteLater()
