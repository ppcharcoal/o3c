import json

import pytest

pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtCore import QEvent, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from o3c import protocol as p  # noqa: E402
from o3c import service  # noqa: E402
from o3c.hid import Disconnected  # noqa: E402
from o3c.ui.app import Window  # noqa: E402


@pytest.fixture(scope="session")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def win(app, monkeypatch):
    w = Window(demo=True)
    monkeypatch.setattr(service, "sync", lambda cfg: None)
    w.show()
    yield w
    w.close()


def press(widget, code, kind=QEvent.Type.KeyPress):
    QApplication.sendEvent(widget, QKeyEvent(kind, 0, Qt.KeyboardModifier.NoModifier, code + 8, 0, 0))


def test_record_shortcut_then_save(win):
    page = win.pages[1]
    win.go(1)
    page.recorder.click()
    press(page.recorder, 125)  # Super
    press(page.recorder, 28)  # Enter
    assert p.get_binding(win.dev.records["keys"][0]) == p.Binding(0, (8, 0x28, 0, 0))
    assert page.pad.labels[0] == "Super + Enter" and win.bar.isVisible()
    win.save()
    assert not win.bar.isVisible()


def test_record_lone_modifier(win):
    page = win.pages[1]
    page.recorder.click()
    press(page.recorder, 42)
    press(page.recorder, 42, QEvent.Type.KeyRelease)
    assert p.get_binding(win.dev.records["keys"][0]).values == (2, 0, 0, 0)


def test_command_key(win):
    page = win.pages[1]
    page._select(1)
    page.command.setText("kitty")
    page.command_button.click()
    assert win.cfg.commands == {"1": "kitty"} and page.pad.labels[1] == "kitty"
    assert p.get_binding(win.dev.records["keys"][1]).values == (0, 0x69, 0, 0)
    page._kind("media")
    assert win.cfg.commands == {} and page.pad.labels[1] == "Play / pause"


def test_every_kind_and_swap(win):
    page = win.pages[1]
    for kind in page.KINDS:
        page.kind.buttons[kind].click()
    page._swap()
    assert page.pad.labels[4:] == ["Volume down", "Volume up"]
    win.undo()
    assert page.pad.labels[4:] == ["Volume up", "Volume down"]


def test_pressing_a_key_selects_it(win):
    win.go(1)
    win.dev.port.held = {2}
    win.pages[1].tick()
    assert win.pages[1].i == 2


def test_lights(win):
    page = win.pages[2]
    page._effect_later(brightness=80)
    page._effect_later(color=(1, 2, 3))
    QTest.qWait(120)
    e = p.get_effect(win.dev.records["effect"][0])
    assert (e.brightness, e.color) == (80, (1, 2, 3))
    page.mode.buttons[False].click()
    assert not p.get_effect(win.dev.records["effect"][0]).enabled
    page._select(1)
    page._led(color=(9, 8, 7))
    page._copy()
    assert {p.get_led(r).color for r in win.dev.records["leds"]} == {(9, 8, 7)}


def test_feel(win):
    page = win.pages[3]
    page._write(page.PRESETS["Rhythm games"])
    assert all(p.get_feel(r).trigger == 500 for r in win.dev.records["analog"])
    page._which(1)
    page.trigger.slider.setValue(2000 // 50)
    QTest.qWait(150)
    assert [p.get_feel(r).trigger for r in win.dev.records["analog"]] == [500, 2000, 500]
    page.tick()


def test_layers(win):
    panel = win.pages[0].layers
    panel.list.setCurrentRow(1)
    panel.text.setText("hello")
    panel._edited()
    panel.list.setCurrentRow(2)  # leaving the layer must not lose the edit
    assert p.get_layer(win.dev.records["layers"][1]).text == "hello"
    assert p.get_layer(win.dev.records["layers"][2]).type == p.LAYER_WIDGET


def test_screen_page(win):
    panel = win.pages[0].media
    for source in ("clock", "rainbow", "stars"):
        panel.source.buttons[source].click()
        QTest.qWait(150)
        assert panel.view.image is not None
    panel.show_button.click()
    assert win.cfg.screen_on and panel.stop_button.isEnabled()
    panel.stop_button.click()
    assert not win.cfg.screen_on
    panel.choose("/nonexistent.gif")
    QTest.qWait(150)
    assert "no longer exists" in panel.view.message


def test_unplug_and_replug(win):
    win.go(1)

    def gone(*_):
        raise Disconnected("gone")
    win.dev.port.write = gone
    win.pages[1].tick()
    assert win.dev is None and win.stack.currentIndex() == len(win.pages)
    win.connect_device()
    assert win.dev and win.stack.currentIndex() == 1


def test_backup_asks_before_taking_commands(win, tmp_path, monkeypatch):
    path = tmp_path / "b.json"
    path.write_text(json.dumps(win.dev.snapshot() | {"commands": {"0": "evil"}}))
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.StandardButton.No)
    win.pages[4]._load(path)
    assert win.cfg.commands == {}
    path.write_text("junk")
    win.pages[4]._load(path)
    assert "not an O3C Studio backup" in win.message.text()
