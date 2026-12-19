import pytest

from fm1desk.settings import (
    MENU_DESC, MENU_SET, SettingsError, find_reply, from_v14, parse_desc_value,
    parse_set_value, read_request, set_request, v14,
)


def test_v14_round_trip():
    assert v14(1) == (0x01, 0x40)
    assert v14(0) == (0x00, 0x40)
    assert from_v14(*v14(-50)) == -50


def test_requests_match_the_protocol():
    assert read_request(10).hex(" ").upper() == "F0 7D 46 4C 48 0A F7"
    assert set_request(10, 1).hex(" ").upper() == "F0 7D 46 4C 49 0A 01 40 F7"


# Replies captured from a FM-1 running Felucca v1.8.5, among note messages it was playing.
DESC_REPLY = bytes.fromhex(
    "92 3C 64 F0 7D 46 4C 48 0A 0A 00 00 40 00 40 01 40 55 53 42 20 4C 45 56 45 4C 00"
    " 4D 41 53 54 45 52 00 46 49 58 45 44 00 02 41 55 44 49 4F 00 F7 82 3C 00"
)
SET_REPLY = bytes.fromhex("82 3C 00 F0 7D 46 4C 49 04 0A 01 40 F7")


def test_reads_usb_level_from_desc_reply():
    assert parse_desc_value(find_reply(DESC_REPLY, MENU_DESC)) == 0


def test_reads_value_from_set_reply():
    assert parse_set_value(find_reply(SET_REPLY, MENU_SET)) == 1


def test_old_firmware_errors():
    # The pre-1.0 beta answered MENU_SET with "49 7F 01".
    with pytest.raises(SettingsError):
        parse_set_value(find_reply(bytes.fromhex("F0 7D 46 4C 49 7F 01 F7"), MENU_SET))
    with pytest.raises(SettingsError):
        parse_desc_value(bytes([10, 127]))


def test_no_reply():
    assert find_reply(bytes.fromhex("92 3C 64 82 3C 00"), MENU_SET) is None


class FakeIn:
    def ignore_types(self, **_):
        pass

    def set_callback(self, callback):
        self.callback = callback


class FakeOut:
    """Plays the Synth: answers every request with a USB LEVEL reply amid streaming notes."""

    def __init__(self, midi_in, reply):
        self.midi_in, self.reply, self.sent = midi_in, reply, []

    def send_message(self, message):
        self.sent.append(bytes(message))
        for note in ([0x92, 0x3C, 0x64], [0xF8], [0x82, 0x3C, 0x00]):
            self.midi_in.callback((note, 0.0))
        if self.reply is not None:
            self.midi_in.callback((list(self.reply), 0.0))


def test_link_takes_the_reply_as_it_arrives_and_keeps_the_notes():
    import time

    from fm1desk.midi import SynthLink
    from fm1desk.settings import read_usb_level

    midi_in = FakeIn()
    out = FakeOut(midi_in, bytes.fromhex("F0 7D 46 4C 48 0A 0A 00 00 40 00 40 01 40 F7"))
    link = SynthLink(midi_in, out)
    started = time.monotonic()
    assert read_usb_level(link) == 0
    assert time.monotonic() - started < 0.5
    assert out.sent == [read_request(10)]
    # The notes and clock go on to Takes and the Rewind; the SysEx reply does not.
    assert [m for _, m in link.drain()] == [b"\x92\x3c\x64", b"\xf8", b"\x82\x3c\x00"]


def test_link_gives_up_without_a_reply():
    from fm1desk.midi import SynthLink
    from fm1desk.settings import read_usb_level

    midi_in = FakeIn()
    link = SynthLink(midi_in, FakeOut(midi_in, None))
    with pytest.raises(SettingsError):
        read_usb_level(link)
