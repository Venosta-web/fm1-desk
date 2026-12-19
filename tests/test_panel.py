import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QMouseEvent
from PyQt6.QtWidgets import QApplication

from fm1desk import protocol as p
from fm1desk.panel import Choice, Knob, Toggle, control_for

CUT = p.Desc(0, 5, p.F_PCT, 0, 127, 64, "CUT", "")


@pytest.fixture(scope="module", autouse=True)
def app():
    yield QApplication.instance() or QApplication([])


def mouse(kind, y: float) -> QMouseEvent:
    return QMouseEvent(kind, QPointF(30, y), QPointF(30, y), Qt.MouseButton.LeftButton,
                       Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)


def test_dragging_up_raises_the_value_and_sends_it():
    knob = Knob(CUT, 64)
    sent = []
    knob.moved.connect(sent.append)
    knob.mousePressEvent(mouse(QMouseEvent.Type.MouseButtonPress, 100))
    knob.mouseMoveEvent(mouse(QMouseEvent.Type.MouseMove, 70))
    assert knob.value() > 64 and sent[-1] == knob.value()


def test_a_held_knob_ignores_the_synth_until_let_go():
    knob = Knob(CUT, 64)
    knob.mousePressEvent(mouse(QMouseEvent.Type.MouseButtonPress, 100))
    knob.mouseMoveEvent(mouse(QMouseEvent.Type.MouseMove, 90))
    mine = knob.value()
    knob.show_value(10)  # the Synth's motion moves the same parameter
    assert knob.value() == mine
    knob.mouseReleaseEvent(mouse(QMouseEvent.Type.MouseButtonRelease, 90))
    assert knob.value() == 10


def test_values_stay_in_the_synths_range():
    knob = Knob(CUT, 120)
    knob.mousePressEvent(mouse(QMouseEvent.Type.MouseButtonPress, 100))
    knob.mouseMoveEvent(mouse(QMouseEvent.Type.MouseMove, -500))
    assert knob.value() == 127


def test_controls_follow_the_kind_of_value():
    wave = p.Desc(0, 106, p.F_ENUM, 0, 2, 0, "WAVE", "", ("SAW", "SQR", "TRI"))
    sync = p.Desc(0, 102, p.F_ENUM, 0, 1, 0, "ESYNC", "", ("OFF", "ON"))
    assert isinstance(control_for(CUT, 0), Knob)
    choice = control_for(wave, 2)
    assert isinstance(choice, Choice) and choice.box.currentText() == "TRI"
    assert isinstance(control_for(sync, 1), Toggle)
