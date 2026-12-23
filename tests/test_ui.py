import json

import pytest
from PIL import Image

pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtCore import QEvent, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from o3c import protocol as p  # noqa: E402
from o3c import service, workshop  # noqa: E402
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
    page = win.pages[2]
    win.go(2)
    page.recorder.click()
    press(page.recorder, 125)  # Super
    press(page.recorder, 28)  # Enter
    assert p.get_binding(win.dev.records["keys"][0]) == p.Binding(0, (8, 0x28, 0, 0))
    assert page.pad.labels[0] == "Super + Enter" and win.bar.isVisible()
    win.save()
    assert not win.bar.isVisible()


def test_record_lone_modifier(win):
    page = win.pages[2]
    page.recorder.click()
    press(page.recorder, 42)
    press(page.recorder, 42, QEvent.Type.KeyRelease)
    assert p.get_binding(win.dev.records["keys"][0]).values == (2, 0, 0, 0)


def test_command_key(win):
    page = win.pages[2]
    page._select(1)
    page.command.setText("kitty")
    page.command_button.click()
    assert win.cfg.commands == {"1": "kitty"} and page.pad.labels[1] == "kitty"
    assert p.get_binding(win.dev.records["keys"][1]).values == (0, 0x69, 0, 0)
    page._kind("media")
    assert win.cfg.commands == {} and page.pad.labels[1] == "Play / pause"


def test_every_kind_and_swap(win):
    page = win.pages[2]
    for kind in page.KINDS:
        page.kind.buttons[kind].click()
    page._swap()
    assert page.pad.labels[4:] == ["Volume down", "Volume up"]
    win.undo()
    assert page.pad.labels[4:] == ["Volume up", "Volume down"]


def test_pressing_a_key_selects_it(win):
    win.go(2)
    win.dev.port.held = {2}
    win.pages[2].tick()
    assert win.pages[2].i == 2


def test_lights(win):
    page = win.pages[3]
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
    page = win.pages[4]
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
    win.go(2)

    def gone(*_):
        raise Disconnected("gone")
    win.dev.port.write = gone
    win.pages[2].tick()
    assert win.dev is None and win.stack.currentIndex() == len(win.pages)
    win.connect_device()
    assert win.dev and win.stack.currentIndex() == 2


def test_backup_asks_before_taking_commands(win, tmp_path, monkeypatch):
    path = tmp_path / "b.json"
    path.write_text(json.dumps(win.dev.snapshot() | {"commands": {"0": "evil"}}))
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.StandardButton.No)
    win.pages[5]._load(path)
    assert win.cfg.commands == {}
    path.write_text("junk")
    win.pages[5]._load(path)
    assert "not an O3C Studio backup" in win.message.text()


def test_active_pictures(win, tmp_path):
    for name, color in (("a", "#ff0000"), ("b", "#0000ff")):
        Image.new("RGB", (160, 80), color).save(tmp_path / f"{name}.png")
    win.go(0)
    panel = win.pages[0].media
    panel.choose(str(tmp_path / "a.png"))
    assert panel.preview.isHidden()
    panel.set(active=str(tmp_path / "b.png"))
    QTest.qWait(150)
    win.dev.port.held = {1}
    win.pages[0].tick()
    assert panel.view.image.pixelColor(5, 5).blue() == 255 and panel.preview.buttons["middle"].isChecked()
    win.dev.port.held = set()
    win.pages[0].tick()
    assert panel.view.image.pixelColor(5, 5).red() == 255
    panel.active["active"][1].click()
    assert not win.cfg.screen.reacts


def test_workshop_one_click(win, tmp_path, monkeypatch):
    monkeypatch.setattr(workshop, "catalog", lambda: (workshop.bundled(), False))

    def fake_download(mod):
        if mod.id == "campfire":
            raise workshop.WorkshopError("broken")
        mod.folder.mkdir(parents=True, exist_ok=True)
        for state in mod.states:
            Image.new("RGB", (160, 80), "#00ff00").save(mod.folder / state, "PNG")
    monkeypatch.setattr(workshop, "download", fake_download)
    page = win.pages[1]
    win.go(1)
    for _ in range(50):
        QTest.qWait(40)
        if page.cards and page.cards["highland"].install.isEnabled():
            break
    assert not page.cards["campfire"].install.isEnabled()
    page.cards["bongo-cat"].install.click()
    assert win.cfg.screen_on and win.cfg.screen.mod == "bongo-cat" and win.cfg.screen.active_left
    assert page.cards["bongo-cat"].install.text() == "Installed"
    win.go(0)
    QTest.qWait(100)
    assert win.pages[0].media.view.image is not None
    # an own picture afterwards must not keep the mod's paws
    win.pages[0].media.choose(str(tmp_path / "x.png"))
    assert not win.cfg.screen.reacts and not win.cfg.screen.mod
    win.go(1)
    page.cards["keypad-bongo-cat"].install.click()
    assert not win.cfg.screen_on and win.bar.isVisible()
    assert p.get_layer(win.dev.records["layers"][1]).item == 4
    page.back()
    assert not page.back_button.isEnabled()


def test_own_idle_screen(win):
    panel = win.pages[0].layers
    panel.which.buttons["sleep"].click()
    panel.bongo.click()
    assert p.get_layer(win.dev.records["sleep"][1]).item == 4
    assert p.get_layer(win.dev.records["layers"][1]).type == p.LAYER_TEXT


def test_first_backup_gains_new_groups(win):
    win.demo = False
    path = win.original_file()
    path.parent.mkdir(parents=True)
    old = win.dev.snapshot()
    del old["records"]["sleep"]
    old["records"]["keys"][0] = "00" * 56
    path.write_text(json.dumps(old))
    win._first_backup()
    now = json.loads(path.read_text())["records"]
    assert now["keys"][0] == "00" * 56 and len(now["sleep"]) == 16
    path.write_text("broken")
    win._first_backup()
    assert path.read_text() == "broken"
    win.demo = True


def test_workshop_previews_play_when_already_downloaded(win, monkeypatch):
    monkeypatch.setattr(workshop, "catalog", lambda: (workshop.bundled(), True))
    monkeypatch.setattr(workshop, "download", lambda mod: None)
    for mod in workshop.bundled():
        mod.folder.mkdir(parents=True)
        for state in mod.states:
            Image.new("RGB", (160, 80)).save(mod.folder / state, "PNG")
    page = win.pages[1]
    win.go(1)
    QTest.qWait(600)
    assert all(c.player for c in page.cards.values() if c.mod.kind == "screen")
    win.go(2)
    assert not any(c.player for c in page.cards.values())  # nothing runs in the background
    win.go(1)
    QTest.qWait(100)
    assert page.cards["highland"].player
