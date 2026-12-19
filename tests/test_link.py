import threading

import pytest

from fm1desk.link import LinkError, SynthLink
from fm1desk.settings import read_request, read_usb_level

REPLY = bytes.fromhex("F0 7D 46 4C 48 0A 0A 00 00 40 00 40 01 40 F7")


class NotesPort:
    """Plays the Synth: answers each request amid streaming notes and clock, maybe in pieces."""

    def __init__(self, reply: bytes | None, pieces: int = 1) -> None:
        self.reply, self.pieces, self.sent = reply, pieces, []

    def open(self, receive):
        self.receive = receive
        return self

    def send(self, message: bytes) -> None:
        self.sent.append(bytes(message))
        for note in (b"\x92\x3c\x64", b"\xf8", b"\x82\x3c\x00"):
            self.receive(note)
        if self.reply is not None:
            size = -(-len(self.reply) // self.pieces)
            for i in range(0, len(self.reply), size):
                self.receive(self.reply[i:i + size])

    def close(self) -> None:
        pass


def run(link: SynthLink, job):
    """Run a job on the link's worker and return what it returned or raised."""
    out, done = [], threading.Event()

    def wrapped(l):
        try:
            out.append(job(l))
        except Exception as e:
            out.append(e)
        done.set()

    link.submit(wrapped)
    assert done.wait(3)
    return out[0]


@pytest.mark.parametrize("pieces", [1, 3])
def test_takes_the_reply_amid_notes_and_keeps_the_notes(pieces):
    port = NotesPort(REPLY, pieces)
    link = SynthLink(open_port=port.open, timeout=0.3)
    link.start()
    try:
        assert run(link, read_usb_level) == 0
        assert port.sent == [read_request(10)]
        # The notes and clock go on to Takes and the Rewind; the SysEx reply does not.
        assert [m for _, m in link.drain()] == [b"\x92\x3c\x64", b"\xf8", b"\x82\x3c\x00"]
    finally:
        link.stop()


def test_gives_up_without_a_reply():
    link = SynthLink(open_port=NotesPort(None).open, timeout=0.1)
    link.start()
    try:
        assert isinstance(run(link, read_usb_level), LinkError)
    finally:
        link.stop()
