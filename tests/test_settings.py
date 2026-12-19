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


def test_exchange_returns_while_notes_keep_streaming(tmp_path, monkeypatch):
    """A playing sequencer never lets amidi's -t run out: the reply must be taken as it arrives."""
    import os
    import stat
    import time

    from fm1desk.settings import exchange

    fake = tmp_path / "amidi"
    fake.write_text(
        "#!/bin/sh\n"
        "printf '92 3C 64\\n82 3C 00\\nF0 7D 46 4C 48 0A 0A 00 00 40 00 40 01 40 F7'\n"
        # amidi ends the reply's line only at the next message; here that comes after a pause
        "sleep 0.7\n"
        "while true; do printf '\\n92 3C 64'; sleep 0.05; done\n"
    )
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    started = time.monotonic()
    reply = exchange("hw:9,0,0", read_request(10), MENU_DESC, wait=1.0)
    assert time.monotonic() - started < 0.5
    assert parse_desc_value(reply) == 0
