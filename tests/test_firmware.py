import pytest

from fm1desk.firmware import INFO, parse_info
from fm1desk.settings import SettingsError, find_reply

# INFO replies captured from the same FM-1 before and after its update.
OLD_BETA = bytes.fromhex(
    "F0 7D 46 4C 01 46 45 4C 55 43 43 41 20 53 4C 4F 4F 50 20 32 2E 38 2E 35 00 0C 47 32 F7"
)
CURRENT = b"\xF0\x7D\x46\x4C\x01FELUCCA v1.8.5\x00\x0E\x47\x32\xF7"


def test_current_release():
    fw = parse_info(find_reply(CURRENT, INFO))
    assert (fw.name, fw.version, fw.label) == ("Felucca", "1.8.5", "Felucca 1.8.5")


def test_old_beta_keeps_its_own_text():
    fw = parse_info(find_reply(OLD_BETA, INFO))
    assert fw.text == "FELUCCA SLOOP 2.8.5"
    assert fw.version == "2.8.5"


def test_empty_reply():
    with pytest.raises(SettingsError):
        parse_info(b"\x00\x0C")
