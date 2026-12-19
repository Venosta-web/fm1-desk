"""The app's one connection to the Synth's MIDI port, through the ALSA sequencer.

It listens all the time (the Synth MIDI for Takes and the Rewind, with MIDI clock) and carries the
editor protocol's requests (the Panel, PC only, the firmware). The sequencer shares the port with
other programs (docs/adr/0001). The Synth takes one request at a time: every request goes through
one worker thread, which waits for its reply before sending the next. While watching, the worker
pings the Synth whenever it has been idle for a second, or the Synth stops its pushes.
"""

from __future__ import annotations

import queue
import threading
import time
from collections import deque
from typing import Callable, Protocol

from . import protocol as p
from .synth import SYNTH_NAMES

REPLY_TIMEOUT = 0.6
PING_EVERY = 1.0
CLOCK = 0xF8


def keeps(message: bytes) -> bool:
    """Whether a message from the Synth is Synth MIDI a Take keeps, or MIDI clock (for the tempo).

    SysEx is the editor protocol's, not playing; other system messages are timing filler.
    """
    return bool(message) and (0x80 <= message[0] <= 0xEF or message[0] == CLOCK)


class LinkError(Exception):
    pass


class Port(Protocol):
    def send(self, message: bytes) -> None: ...
    def close(self) -> None: ...


PortOpener = Callable[[Callable[[bytes], None]], Port]


class _AlsaPort:
    """The Synth's port as an ALSA sequencer client (python-rtmidi)."""

    def __init__(self, receive: Callable[[bytes], None]) -> None:
        try:
            import rtmidi
        except ImportError as e:  # pragma: no cover - a broken install
            raise LinkError("python-rtmidi is missing") from e
        try:
            self._in = rtmidi.MidiIn(rtmidi.API_LINUX_ALSA, "FM1 Desk")
            self._out = rtmidi.MidiOut(rtmidi.API_LINUX_ALSA, "FM1 Desk")
        except rtmidi.SystemError as e:
            raise LinkError(f"no ALSA sequencer: {e}") from e
        index_in = _find(self._in.get_ports())
        index_out = _find(self._out.get_ports())
        if index_in is None or index_out is None:
            self.close()
            raise LinkError("the Synth's MIDI port was not found")
        self._in.ignore_types(sysex=False, timing=False, active_sense=True)
        self._in.set_callback(lambda event, _data: receive(bytes(event[0])))
        self._in.open_port(index_in, "FM1 Desk in")
        self._out.open_port(index_out, "FM1 Desk out")

    def send(self, message: bytes) -> None:
        self._out.send_message(list(message))

    def close(self) -> None:
        for port in (getattr(self, "_in", None), getattr(self, "_out", None)):
            if port is not None:
                port.close_port()
                port.delete()


def _find(names: list[str]) -> int | None:
    for i, name in enumerate(names):
        if any(word in name.lower() for word in SYNTH_NAMES):
            return i
    return None


class SynthLink:
    """Runs jobs that talk to the Synth, one at a time, on a worker thread.

    A job is a function of the link; inside it, `call` sends a request and returns the reply's
    arguments. Jobs with the same key replace each other while they wait, so dragging a knob sends
    only the latest value. Pushes from the Synth go to `on_push` (cmd, args) as they arrive.
    """

    def __init__(
        self,
        open_port: PortOpener = _AlsaPort,
        on_push: Callable[[int, bytes], None] | None = None,
        on_error: Callable[[Exception], None] | None = None,
        timeout: float = REPLY_TIMEOUT,
        ping_every: float = PING_EVERY,
    ) -> None:
        self._open_port = open_port
        self.on_push = on_push
        self.on_error = on_error
        self.timeout = timeout
        self.ping_every = ping_every
        self.watching = False
        self._port: Port | None = None
        self._replies: queue.Queue[tuple[int, bytes]] = queue.Queue()
        self._midi: queue.SimpleQueue[tuple[float, bytes]] = queue.SimpleQueue()
        self._sysex = b""  # a SysEx message that arrived in pieces
        self._jobs: deque[list] = deque()  # [key, job]
        self._wake = threading.Condition()
        self._running = False
        self._thread: threading.Thread | None = None
        self._last_request = 0.0

    # Lifetime ------------------------------------------------------------------------

    def start(self) -> None:
        """Open the Synth's port (LinkError if it is not there) and start the worker."""
        self._port = self._open_port(self._received)
        self._running = True
        self._thread = threading.Thread(target=self._work, name="synth-link", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        with self._wake:
            self._running = False
            self._jobs.clear()
            self._wake.notify_all()
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(timeout=2)
        if self._port is not None:
            try:
                if self.watching:
                    self._port.send(p.frame(p.WATCH, 0))
            except Exception:  # the Synth may be gone already
                pass
            self._port.close()
            self._port = None
        self.watching = False

    # Jobs ----------------------------------------------------------------------------

    def submit(self, job: Callable[["SynthLink"], None], key: object = None) -> None:
        with self._wake:
            if key is not None:
                for entry in self._jobs:
                    if entry[0] == key:
                        entry[1] = job
                        return
            self._jobs.append([key, job])
            self._wake.notify()

    def call(self, cmd: int, *args: int, expect: bytes = b"", retries: int = 1) -> bytes:
        """Send one request and return its reply's arguments. Worker thread only.

        `expect` is how the reply's arguments must start, for commands that echo what was asked.
        A request another program's request crowded out gets no reply: it is sent once more.
        """
        if self._port is None:
            raise LinkError("not connected to the Synth")
        for _ in range(retries + 1):
            while not self._replies.empty():  # replies nobody waited for, maybe another program's
                self._replies.get_nowait()
            self._port.send(p.frame(cmd, *args))
            self._last_request = time.monotonic()
            deadline = self._last_request + self.timeout
            while (left := deadline - time.monotonic()) > 0:
                try:
                    got, reply = self._replies.get(timeout=left)
                except queue.Empty:
                    break
                if got == cmd and reply.startswith(expect):
                    return reply
        raise LinkError(f"the Synth did not answer (request {cmd})")

    # Inside --------------------------------------------------------------------------

    def drain(self) -> list[tuple[float, bytes]]:
        """Synth MIDI and clock received since the last call: (time.time(), message)."""
        out = []
        while True:
            try:
                out.append(self._midi.get_nowait())
            except queue.Empty:
                return out

    def _received(self, data: bytes) -> None:
        # The port's own thread: stamp Synth MIDI now, collect SysEx until its end.
        if data[:1] == b"\xF0" or (self._sysex and data and data[0] < 0x80):
            self._sysex = data if data[:1] == b"\xF0" else self._sysex + data
            if self._sysex[-1:] != b"\xF7":
                return
            message, self._sysex = self._sysex, b""
            self._protocol(message)
        elif keeps(data):
            self._midi.put((time.time(), data))

    def _protocol(self, message: bytes) -> None:
        parts = p.split(message)
        if parts is None:
            return
        cmd, args = parts
        if cmd in p.PUSHES:
            if self.on_push is not None:
                self.on_push(cmd, args)
        else:
            self._replies.put((cmd, args))

    def _work(self) -> None:
        while True:
            with self._wake:
                while self._running and not self._jobs:
                    wait = self.ping_every - (time.monotonic() - self._last_request)
                    if self.watching and wait <= 0:
                        break
                    self._wake.wait(timeout=max(wait, 0.05) if self.watching else None)
                if not self._running:
                    return
                entry = self._jobs.popleft() if self._jobs else None
            try:
                if entry is None:
                    self.call(p.PING)
                else:
                    entry[1](self)
            except Exception as e:  # report and keep serving: the next job may work
                if self.on_error is not None:
                    self.on_error(e)
