"""The Synth's MIDI port, reached through the ALSA sequencer.

One sequencer connection both listens to the Synth MIDI (for Takes and the Rewind) and carries the
editor protocol's SysEx requests (PC only, firmware). The sequencer shares the port, so the app can
listen all the time and other programs can still open it (docs/adr/0001).
"""

from __future__ import annotations

import queue
import threading
import time

from .settings import SettingsError, find_reply
from .synth import SYNTH_NAMES

CLOCK = 0xF8


def keeps(message: bytes) -> bool:
    """Whether a message from the Synth is Synth MIDI a Take keeps, or MIDI clock (for the tempo).

    SysEx is the editor protocol's replies, not playing; other system messages are timing filler.
    """
    return bool(message) and (0x80 <= message[0] <= 0xEF or message[0] == CLOCK)


class SynthLink:
    """An open sequencer connection to the Synth's MIDI port."""

    def __init__(self, midi_in, midi_out) -> None:
        self._in = midi_in
        self._out = midi_out
        self._events: queue.SimpleQueue[tuple[float, bytes]] = queue.SimpleQueue()
        self._exchange = threading.Lock()
        self._reply_lock = threading.Lock()
        self._sysex = b""
        self._reply_ready = threading.Event()
        self._in.ignore_types(sysex=False, timing=False, active_sense=True)
        self._in.set_callback(self._received)

    @classmethod
    def connect(cls) -> SynthLink | None:
        """Open the Synth's port, or None when the Synth's MIDI port is not there."""
        try:
            import rtmidi
        except ImportError:
            return None
        try:
            midi_in = rtmidi.MidiIn(rtmidi.API_LINUX_ALSA, name="FM1 Desk")
            midi_out = rtmidi.MidiOut(rtmidi.API_LINUX_ALSA, name="FM1 Desk")
            in_port = _synth_port(midi_in.get_ports())
            out_port = _synth_port(midi_out.get_ports())
            if in_port is None or out_port is None:
                return None
            midi_in.open_port(in_port, "Synth in")
            midi_out.open_port(out_port, "Synth out")
        except rtmidi.RtMidiError:
            return None
        return cls(midi_in, midi_out)

    def _received(self, event, _data=None) -> None:
        # rtmidi's own thread: stamp the time now, hand the rest to the UI thread.
        message, _delta = event
        now = time.time()
        data = bytes(message)
        if data[:1] == b"\xF0":
            with self._reply_lock:
                self._sysex += data
            self._reply_ready.set()
        elif keeps(data):
            self._events.put((now, data))

    def drain(self) -> list[tuple[float, bytes]]:
        """Synth MIDI and clock received since the last call: (time.time(), message)."""
        out = []
        while True:
            try:
                out.append(self._events.get_nowait())
            except queue.Empty:
                return out

    def exchange(self, request: bytes, cmd: int, wait: float = 1.0) -> bytes:
        """Send one editor-protocol request and return the reply's arguments."""
        with self._exchange:
            with self._reply_lock:
                self._sysex = b""
            self._reply_ready.clear()
            try:
                self._out.send_message(list(request))
            except Exception as e:  # rtmidi raises its own errors once the port has gone
                raise SettingsError(f"could not reach the Synth's MIDI port: {e}") from e
            deadline = time.monotonic() + wait
            while (left := deadline - time.monotonic()) > 0:
                self._reply_ready.wait(left)
                self._reply_ready.clear()
                with self._reply_lock:
                    reply = find_reply(self._sysex, cmd)
                if reply is not None:
                    return reply
            raise SettingsError("the Synth did not answer (Felucca 1.0.4 or newer needed)")

    def close(self) -> None:
        for port in (self._in, self._out):
            try:
                port.close_port()
            except Exception:
                pass
        try:
            self._in.cancel_callback()
        except Exception:
            pass


def _synth_port(names: list[str]) -> int | None:
    for i, name in enumerate(names):
        if any(word in name.lower() for word in SYNTH_NAMES):
            return i
    return None
