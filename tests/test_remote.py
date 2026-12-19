import threading
import time

import pytest

from fm1desk import protocol as p
from fm1desk.link import LinkError, SynthLink
from fm1desk.remote import Remote

from fake_synth import P_E0, SLOOP_P_E0, FakeSynth, sloop_info


class Events:
    def __init__(self) -> None:
        self.seen: list[tuple[str, object]] = []
        self.cond = threading.Condition()

    def __call__(self, event: str, payload: object) -> None:
        with self.cond:
            self.seen.append((event, payload))
            self.cond.notify_all()

    def wait(self, event: str, payload: object = ..., count: int = 1, timeout: float = 3.0) -> None:
        def done() -> bool:
            return sum(1 for e, x in self.seen if e == event and (payload is ... or x == payload)) >= count
        with self.cond:
            assert self.cond.wait_for(done, timeout), f"no {event} {payload}: {self.seen}"


@pytest.fixture
def synth():
    return FakeSynth()


@pytest.fixture
def remote(synth):
    events = Events()
    link = SynthLink(open_port=synth.open, timeout=0.3, ping_every=0.2)
    r = Remote(link, events)
    r.events = events
    r.start()
    events.wait("all")
    yield r
    r.stop()


def settle(remote: Remote) -> None:
    """Wait until the link has run everything submitted so far."""
    done = threading.Event()
    remote.link.submit(lambda _link: done.set())
    assert done.wait(3)


def test_connect_reads_the_selected_track_and_the_mixer(remote, synth):
    v = remote.view()
    assert v.ready and v.selected == 0 and v.engine == 0
    assert [t.engine for t in v.tracks] == [0, 2, 8, 10]
    assert v.factory == ["SAW LEAD", "SOFT PAD", "SQR BASS"]
    assert v.bpm == 120
    assert (p.WATCH, bytes([3])) in synth.requests
    remote.events.wait("problem", None)


def test_sections_hide_inert_parameters_and_follow_the_engine(remote):
    v = remote.view()
    titles = [t for t, _ in v.sections()]
    assert titles[:6] == ["ANALOG", "ENV", "LFO", "VOICE", "FX", "MOD"]
    sections = {title: [pid for row in rows for pid in row] for title, rows in v.sections()}
    assert P_E0 in sections["ANALOG"] and 101 in sections["ANALOG"]  # ANALOG shows its filter TYPE
    assert 8 not in sections["ENV"]  # P_ED_FX: the Synth names it "-"
    assert dict(v.sections())["MOD"][0] == [49, 50, 51, 52, 53, 54]  # two matrix slots a row
    assert v.descs[P_E0].names == ("SAW", "SQR", "TRI")


def test_sounds_list_factory_then_user_presets_of_the_engine(remote):
    sounds = remote.view().sounds()
    assert [label for label, _ in sounds] == ["SAW LEAD", "SOFT PAD", "SQR BASS", "U04 MY LEAD"]
    assert sounds[-1][1] == ("user", 3)


def test_follows_a_knob_turned_on_the_synth(remote, synth):
    synth.push(p.CHANGED, p.SCOPE_TRACK, 2, *p.v14(99))
    remote.events.wait("value", 2)
    assert remote.view().values[2] == 99


def test_follows_level_of_another_track_and_tempo(remote, synth):
    synth.push(p.TRACK_CHANGED, 2, p.P_LEVEL, *p.v14(33))
    synth.push(p.CHANGED, p.SCOPE_GLOBAL, p.G_BPM, *p.v14(132))
    remote.events.wait("mixer", 2)
    remote.events.wait("bpm", 132)
    v = remote.view()
    assert v.tracks[2].level == 33 and v.bpm == 132


def test_panel_change_is_sent_and_clamped_by_the_synth(remote, synth):
    remote.set_param(2, 500)  # beyond what the fake knows; the Synth clamps
    settle(remote)
    assert synth.params[0][2] == 127
    assert remote.view().values[2] == 127


def test_a_dragged_knob_sends_only_its_latest_value(remote, synth):
    block = threading.Event()
    remote.link.submit(lambda _link: block.wait(2))  # keep the worker busy while the knob moves
    for value in range(10, 60):
        remote.set_param(3, value)
    block.set()
    settle(remote)
    sets = [a for c, a in synth.requests if c == p.SET and a[1] == 3]
    assert len(sets) == 1 and p.from_v14(sets[0][2], sets[0][3]) == 59


def test_mixer_of_another_track_keeps_the_selection(remote, synth):
    remote.set_mix(3, p.P_PAN, -20)
    settle(remote)
    assert synth.params[3][p.P_PAN] == -20 and synth.selected == 0
    assert remote.view().tracks[3].pan == -20


def test_selecting_a_track_selects_it_on_the_synth(remote, synth):
    remote.select_track(3)
    remote.events.wait("all", count=2)
    v = remote.view()
    assert synth.selected == 3 and v.selected == 3 and v.engine == 10
    assert dict(v.sections()).get("DRUM") is not None  # the DRUM engine shows its lane levels


def test_track_chosen_on_the_synth_is_followed(remote, synth):
    synth.selected = 1
    synth.push(p.RELOAD, 2, 0, 1)
    remote.events.wait("all", count=2)
    assert remote.view().selected == 1 and remote.view().engine == 2


def test_loading_a_preset_and_a_user_preset(remote, synth):
    remote.load_sound(("preset", 12, 0))
    remote.events.wait("all", count=2)
    assert (synth.engines[0], remote.view().engine, remote.view().factory) == (12, 12, ["E.PIANO"])
    remote.load_sound(("user", 3))
    remote.events.wait("all", count=3)
    assert (p.UP_LOAD, bytes([3])) in synth.requests


def test_usb_level_through_the_link(remote, synth):
    remote.usb_level(1)
    remote.events.wait("usb_level", (1, ""))
    assert synth.usb_level == 1


def test_pings_while_idle(remote, synth):
    time.sleep(0.6)
    assert sum(1 for c, _ in synth.requests if c == p.PING) >= 2


@pytest.fixture
def sloop():
    synth = FakeSynth(info=sloop_info(), sloop=True)
    events = Events()
    r = Remote(SynthLink(open_port=synth.open, timeout=0.3, ping_every=0.2), events)
    r.events = events
    r.start()
    events.wait("all")
    yield r, synth
    r.stop()


def test_sloop_gets_the_panel_and_no_menu_commands(sloop):
    remote, synth = sloop
    remote.events.wait("problem", None)
    assert remote.view().ready
    assert (p.WATCH, bytes([3])) in synth.requests
    assert not [c for c, _ in synth.requests if c in (p.MENU_DESC, p.MENU_SET)]


def test_sloop_sections_follow_its_own_parameter_ids(sloop):
    remote, _ = sloop
    v = remote.view()
    sections = dict(v.sections())
    assert [t for t, _ in v.sections()] == ["ANALOG", "ENV", "LFO", "VOICE", "FX"]  # no MOD matrix
    assert [SLOOP_P_E0, 58] == [row[0] for row in sections["ANALOG"]]  # its E0, then its filter TYPE
    assert sections["VOICE"][1] == [49, 50, 51, 52]  # CHORD FILT STRUM VLEAD
    assert sections["FX"][1] == [53, 54, 55, 56, 57]  # its INSERT
    assert 59 in sections["ENV"][0]  # ESYNC


def test_sloop_drum_track_has_no_engine_names(sloop):
    remote, synth = sloop
    remote.select_track(3)
    remote.events.wait("all", count=2)
    v = remote.view()
    assert v.selected == 3 and v.engine == 12 and v.engine_name(12) == "DRUM"
    assert v.factory == [] and v.sections()[0][0] == "DRUM"
    assert (p.NAMES, bytes([12])) not in synth.requests


def test_old_firmware_gets_a_reason_not_a_panel():
    synth = FakeSynth(info=b"FELUCCA SLOOP 2.8.5\x00\x0cG2")
    events = Events()
    r = Remote(SynthLink(open_port=synth.open, timeout=0.2), events)
    r.start()
    events.wait("problem")
    r.stop()
    problem = next(x for e, x in events.seen if e == "problem")
    assert "1.0.4" in problem
    assert not r.view().ready


def test_a_silent_synth_is_reported():
    synth = FakeSynth()
    synth.silent = {p.INFO}
    events = Events()
    r = Remote(SynthLink(open_port=synth.open, timeout=0.1), events)
    r.start()
    events.wait("problem")
    r.stop()
    assert "did not answer" in next(x for e, x in events.seen if e == "problem")


def test_missing_port_raises():
    def nowhere(_receive):
        raise LinkError("the Synth's MIDI port was not found")
    with pytest.raises(LinkError):
        Remote(SynthLink(open_port=nowhere), Events()).start()
