from fm1desk import protocol as p

from fake_synth import sloop_info

# Replies captured from a FM-1 running Felucca v1.8.5, over the ALSA sequencer.
INFO = (b'FELUCCA v1.8.5\x00\x0er\x1b@jANALOG\x00-\x00PHASE\x00LOFI\x00SAMPLE\x00VOICE\x00TRIO\x00WHEEL\x00GRAIN'
        b'\x00PHYS\x00DRUM\x00NOISE\x00FM6\x00SLICE\x00\x04\x10U\x01\tM\x01@\x01B\x01\x03F\x01\x08\x00S\x01\x03'
        b'P\x01\x03N\x01!R\x01\x04L\x01\x01A\x01\x00\x01T\x01\x10W\x01\x04V\x01 C\x01\x10K\x01\x0bE\x01\x05')
TRACK = bytes([0, 4, 0, 11, 96, 64, 0, 0, 6, 2, 76, 64, 0, 0, 8, 3, 82, 64, 0, 0, 10, 0, 86, 64, 0, 0])
DESC_LEVEL = b'\x00\x00\x06\x00@\x7f@h@LVL\x00\x00'
DESC_PAN = b"\x00'\x02@??@\x00@PAN\x00\x00"
DESC_WAVE = b'\x00j\x08\x00@\x06@\x00@WAVE\x00\x00SAW\x00SQR\x00TRI\x00SIN\x00PWM\x00SYNC\x00SUB\x00'
DESC_BPM = b'\x01\x00\t(@pAx@BPM\x00\x00'
NAMES = b'\x00\x0cSAW LEAD\x00SOFT PAD\x00SQR BASS\x00PWM STR\x00ACID\x00SINE KEY\x00RAVE\x00SUB BASS\x00PLUCK\x00BRASS\x00WIND\x00STRINGS\x00OSC\x00FLT\x00'


def test_frames():
    assert p.frame(p.WATCH, 3).hex(" ").upper() == "F0 7D 46 4C 16 03 F7"
    assert p.split(p.frame(p.SET, 0, 1, *p.v14(-5))) == (p.SET, bytes([0, 1, *p.v14(-5)]))
    assert p.split(bytes([0x90, 60, 100])) is None


def test_info_of_felucca_1_8_5():
    info = p.parse_info(INFO)
    assert info.text == "FELUCCA v1.8.5"
    assert (info.p_count, info.g_count, info.p_e0, info.tracks) == (114, 27, 106, 4)
    assert info.engines[0] == "ANALOG" and info.engines[1] == "-" and len(info.engines) == 14
    assert info.has_menu and info.tags[0x4E] == b"!"  # 33 MENU settings


def test_felucca_is_not_sloop_and_its_drum_track_is_the_drum_engine():
    info = p.parse_info(INFO)
    assert not info.sloop and info.drum_engine == 10


# INFO captured from a FM-1 running SLOOP 2.8.5, over the ALSA sequencer.
SLOOP_INFO = (b'FELUCCA SLOOP 2.8.5\x00\x0cG2@?ANALOG\x00DIGITAL\x00PHASE\x00LOFI\x00SAMPLE\x00VOICE\x00TRIO\x00'
              b'WHEEL\x00GRAIN\x00FM6\x00PHYS\x00NOISE\x00\x04\x0c')


def test_the_fake_sloop_info_is_the_real_one():
    assert sloop_info() == SLOOP_INFO


def test_info_of_sloop_has_no_menu_and_a_drum_track_past_its_engines():
    info = p.parse_info(SLOOP_INFO)
    assert info.sloop and not info.has_menu
    assert (info.p_count, info.p_e0, info.tracks, len(info.engines)) == (71, 63, 4, 12)
    assert info.drum_engine == 12


def test_sloop_release_builds_are_told_by_their_info_not_their_text():
    info = p.parse_info(sloop_info("FELUCCA 2.8.5 BETA"))
    assert info.sloop and not info.has_menu


def test_info_of_an_old_beta_has_no_tracks():
    info = p.parse_info(b"FELUCCA SLOOP 2.8.5\x00\x0cG2")
    assert info.tracks == 0 and not info.has_menu


def test_tracks():
    selected, tracks = p.parse_tracks(TRACK)
    assert selected == 0
    assert [(t.engine, t.preset, t.level, t.mute) for t in tracks] == [
        (0, 11, 96, False), (6, 2, 76, False), (8, 3, 82, False), (10, 0, 86, False)]


def test_descs_and_their_text():
    level = p.parse_desc(DESC_LEVEL)
    assert (level.label, level.min, level.max, level.default, level.fmt) == ("LVL", 0, 127, 104, p.F_DB)
    pan = p.parse_desc(DESC_PAN)
    assert (pan.min, pan.max) == (-64, 63)
    assert pan.text(-32) == "-50 %" and pan.text(0) == "0 %"
    wave = p.parse_desc(DESC_WAVE)
    assert wave.names == ("SAW", "SQR", "TRI", "SIN", "PWM", "SYNC", "SUB")
    assert wave.text(3) == "SIN"
    bpm = p.parse_desc(DESC_BPM)
    assert (bpm.min, bpm.max, bpm.text(128)) == (40, 240, "128 BPM")


def test_hidden_parameters():
    inert = p.Desc(0, 8, p.F_INT, 0, 0, 0, "-", "")
    assert inert.hidden
    assert not p.parse_desc(DESC_LEVEL).hidden


def test_names():
    engine, names, titles = p.parse_names(NAMES)
    assert engine == 0 and names[:2] == ["SAW LEAD", "SOFT PAD"] and len(names) == 12
    assert titles == ["OSC", "FLT"]


def test_user_list_keeps_used_slots():
    args = bytes([0, 2, 32, 0, 0]) + b"\x00" + bytes([1, 12]) + b"KEYS\x00"
    total, used = p.parse_user_list(args)
    assert total == 32
    assert used == [p.UserPreset(1, 12, "KEYS")] and used[0].label == "U02 KEYS"
