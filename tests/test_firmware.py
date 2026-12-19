from fm1desk.firmware import firmware_of


def test_current_release():
    fw = firmware_of("FELUCCA v1.8.5")
    assert (fw.name, fw.version, fw.label) == ("Felucca", "1.8.5", "Felucca 1.8.5")


def test_old_beta_keeps_its_own_text():
    fw = firmware_of("FELUCCA SLOOP 2.8.5")
    assert fw.version == "2.8.5"


def test_no_version():
    assert firmware_of("HORTATOR").label == "HORTATOR"


def test_sloop_is_named_sloop():
    assert firmware_of("FELUCCA SLOOP 2.8.5").label == "SLOOP 2.8.5"
    assert firmware_of("FELUCCA 2.8.5 BETA", sloop=True).label == "SLOOP 2.8.5"
