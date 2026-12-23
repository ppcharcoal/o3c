"""The pages of the window."""

from __future__ import annotations

import json
import threading
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QCheckBox, QFileDialog, QGridLayout, QLineEdit, QListWidget, QMessageBox,
                               QProgressBar, QSpinBox, QStackedWidget, QVBoxLayout, QWidget)

from .. import keys, media, workshop
from .. import protocol as p
from ..config import Screen
from .widgets import (Card, Choice, ColorButton, Combo, KeyRecorder, Later, PadView, ScreenView, Slider,
                      button, describe, label, row)

_FILES = "Pictures and videos ({})".format(
    " ".join("*" + e for e in sorted(media.IMAGE_TYPES | media.VIDEO_TYPES)))


def _hex(c) -> str:
    return "#%02x%02x%02x" % tuple(c)


def _rgb(s: str) -> tuple:
    return tuple(bytes.fromhex(s.lstrip("#")))


class Page(QWidget):
    needs_device = True

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(0, 0, 0, 0)
        self.box.setSpacing(12)

    @property
    def dev(self):
        return self.win.dev

    def reload(self):
        """Show what the keypad holds now."""

    def tick(self):
        """Called about 15 times a second while the page is visible."""


class ScreenPage(Page):
    needs_device = False

    def __init__(self, win):
        super().__init__(win)
        self.which = Choice({0: "Picture or animation", 1: "Keypad's own screen"}, 2)
        self.stack = QStackedWidget()
        self.media, self.layers = MediaPanel(win), LayersPanel(win)
        self.stack.addWidget(self.media)
        self.stack.addWidget(self.layers)
        self.which.picked.connect(self._switch)
        self.which.set(0)
        self.box.addLayout(row(self.which))
        self.box.addWidget(self.stack)

    def _switch(self, i):
        self.stack.setCurrentIndex(i)
        self.media.play(self.isVisible())

    def reload(self):
        self.layers.reload()

    def tick(self):
        if self.stack.currentIndex() == 0:
            self.media.tick()

    def showEvent(self, e):
        self.media.refresh()  # the workshop may have changed it
        self.media.play(True)
        super().showEvent(e)

    def hideEvent(self, e):
        self.media.play(False)
        super().hideEvent(e)


class MediaPanel(QWidget):
    """Pick something, frame it, show it."""

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.player = None
        self.held: set[int] = set()
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._frame)
        self.reopen = Later(60, self._open)

        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(12)

        main = Card()
        self.view = main.add(ScreenView())
        self.view.dropped.connect(self.choose)
        self.view.moved.connect(self._drag)
        self.open_button = button("Choose a picture, GIF or video…", self._browse)
        main.add(row(self.open_button))
        self.source = main.add(Choice({"file": "My file", "clock": "Clock", "rainbow": "Rainbow",
                                       "stars": "Stars"}))
        self.source.picked.connect(self._pick_source)
        self.preview = Choice({"idle": "Idle", "left": "Left key", "middle": "Middle key", "right": "Right key"})
        self.preview.picked.connect(self._preview_state)
        self.preview_note = label("Preview what happens when a key is held:", "dim")
        main.add(self.preview_note)
        main.add(self.preview)
        self.show_button = button("Show on keypad", self._show, "main")
        self.stop_button = button("Stop showing", self._stop)
        main.add(row(self.show_button, self.stop_button))
        self.state = main.add(label("", "dim"))
        box.addWidget(main)

        react = Card("While you press keys", "The picture above is the idle screen. Choose what appears while "
                                             "a key is held, for example a cat with its paw down.")
        grid = QGridLayout()
        grid.setColumnStretch(1, 1)
        self.active = {}
        for n, (field, name) in enumerate((("active", "Any key"), ("active_left", "Left key"),
                                           ("active_middle", "Middle key"), ("active_right", "Right key"))):
            pick = button("Choose…", lambda f=field: self._browse(f))
            clear = button("Remove", lambda f=field: self.set(**{f: ""}, mod=""))
            clear.setAccessibleName(f"Remove picture for {name}")
            pick.setAccessibleName(f"Choose picture for {name}")
            shown = label("", "dim", wrap=False)
            shown.setMinimumWidth(40)
            for col, w in enumerate((label(name, wrap=False), shown, pick, clear)):
                grid.addWidget(w, n, col)
            self.active[field] = (shown, clear)
        react.add(grid)
        box.addWidget(react)

        frame = Card("Framing", "Drag the preview to move the picture.")
        self.fit = frame.add(Choice({"fill": "Fill", "fit": "Whole picture", "stretch": "Stretch"}, 3))
        self.zoom = frame.add(Slider("Zoom", 20, 400, lambda v: f"{v}%", 5))
        self.rotate = frame.add(Choice({0: "0°", 90: "90°", 180: "180°", 270: "270°"}))
        self.back = ColorButton()
        frame.add(row(label("Background", wrap=False), self.back,
                      button("Reset framing", self._reset_frame)))
        box.addWidget(frame)

        look = Card("Look")
        self.bright = look.add(Slider("Brightness", 10, 200, lambda v: f"{v}%", 5))
        self.speed = look.add(Slider("Speed", 10, 400, lambda v: f"{v}%", 10))
        self.caption = QLineEdit()
        self.caption.setPlaceholderText("Caption (optional)")
        look.add(self.caption)
        self.cap_place = look.add(Choice({"top": "Top", "middle": "Middle", "bottom": "Bottom"}, 3))
        self.cap_size = look.add(Slider("Caption size", 8, 48, lambda v: f"{v} px"))
        self.cap_color = ColorButton()
        look.add(row(label("Caption colour", wrap=False), self.cap_color))
        box.addWidget(look)
        box.addStretch(1)

        self.fit.picked.connect(lambda v: self.set(fit=v))
        self.zoom.changed.connect(lambda v: self.set(zoom=v / 100))
        self.rotate.picked.connect(lambda v: self.set(rotate=v))
        self.back.picked.connect(lambda c: self.set(background=_hex(c)))
        self.bright.changed.connect(lambda v: self.set(brightness=v))
        self.speed.changed.connect(lambda v: self.set(speed=v))
        self.caption.textEdited.connect(lambda t: self.set(caption=t))
        self.cap_place.picked.connect(lambda v: self.set(caption_place=v))
        self.cap_size.changed.connect(lambda v: self.set(caption_size=v))
        self.cap_color.picked.connect(lambda c: self.set(caption_color=_hex(c)))
        self.refresh()

    @property
    def screen(self) -> Screen:
        return self.win.cfg.screen

    def set(self, **changes):
        old = self.screen
        self.win.cfg.screen = new = replace(old, **changes)
        # Only these need the file opened again; the rest applies to the next frame.
        if any(k in changes for k in ("source", "path", "background", *self.active)) or not self.player:
            self.reopen.start()
        else:
            self.player.cfg = new
            if self.player.still:
                self._frame()
        self.refresh()
        if self.win.cfg.screen_on:
            self.win.sync_later.start()

    def refresh(self):
        s, on = self.screen, self.win.cfg.screen_on
        self.source.set(s.source)
        for field, (shown, clear) in self.active.items():
            path = getattr(s, field)
            shown.setText("From the workshop" if path and s.mod else Path(path).name if path else "Not set")
            clear.setVisible(bool(path))
        self.preview.setVisible(s.reacts)
        self.preview_note.setVisible(s.reacts)
        self.fit.set(s.fit)
        self.zoom.set(round(s.zoom * 100))
        self.rotate.set(s.rotate)
        self.back.set(_rgb(s.background))
        self.bright.set(s.brightness)
        self.speed.set(s.speed)
        if self.caption.text() != s.caption:
            self.caption.setText(s.caption)
        self.cap_place.set(s.caption_place)
        self.cap_size.set(s.caption_size)
        self.cap_color.set(_rgb(s.caption_color))
        self.show_button.setEnabled(s.ready and not on)
        self.stop_button.setEnabled(on)
        self.state.setText(
            "Showing on the keypad. It keeps playing after you close this window, and starts again "
            "when you log in. Changes appear at once." if on else
            "Not on the keypad yet. This is only a preview.")

    def choose(self, path: str):
        changes = dict(source="file", path=str(Path(path).absolute()), zoom=1.0, dx=0.0, dy=0.0, rotate=0)
        if self.screen.mod:  # the mod's paws do not belong to another picture
            changes |= {**dict.fromkeys(self.active, ""), "mod": "", "fit": "fill"}
        self.set(**changes)

    def _browse(self, field: str = "path"):
        now = "" if self.screen.mod else getattr(self.screen, field) or self.screen.path
        start = str(Path(now).parent) if now else str(Path.home())
        path, _ = QFileDialog.getOpenFileName(self, "Choose a picture, GIF or video", start, _FILES)
        if path and field == "path":
            self.choose(path)
        elif path:
            self.set(**{field: path}, mod="")

    def _pick_source(self, source):
        if source == "file" and not self.screen.path:
            self._browse()
            self.refresh()
        else:
            self.set(source=source)

    def _drag(self, dx, dy):
        self.set(dx=max(-2, min(2, self.screen.dx + dx)), dy=max(-2, min(2, self.screen.dy + dy)))

    def _reset_frame(self):
        self.set(fit="fill", zoom=1.0, dx=0.0, dy=0.0, rotate=0)

    def _show(self):
        self.win.cfg.screen_on = True
        if not self.win.sync():
            self.win.cfg.screen_on = False
        self.refresh()

    def _stop(self):
        self.win.cfg.screen_on = False
        self.win.sync()
        self.refresh()

    # -- preview --

    def _preview_state(self, state):
        self._hold({"idle": set(), "left": {0}, "middle": {1}, "right": {2}}[state])

    def _hold(self, held: set[int]):
        if self.player and self.player.hold(held):
            self._frame()
        self.preview.set("idle" if not held else {0: "left", 2: "right"}.get(min(held), "middle"))

    def tick(self):
        """Let the preview follow the real keys."""
        if self.player and self.player.reacts:
            held = self.win.do(lambda d: d.pressed(), quiet=True)
            if held is not None and held != self.held:
                self.held = held
                self._hold(held)

    def play(self, on: bool):
        if on and not self.player:
            self._open()
        elif not on:
            self._close()

    def _close(self):
        self.timer.stop()
        self.reopen.stop()
        if self.player:
            self.player.close()
        self.player = None

    def _open(self):
        self._close()
        if not self.screen.ready:
            self.view.show_message("Drop a picture, GIF or video here")
            return
        try:
            self.player = media.Player(self.screen)
        except media.MediaError as e:
            self.view.show_message(str(e))
            return
        self.preview.set("idle")
        self._frame()

    def _frame(self):
        if not self.player:
            return
        try:
            img, seconds = self.player.next()
        except media.MediaError as e:
            self._close()
            self.view.show_message(str(e))
            return
        self.view.show_image(img)
        if not self.player.still:
            self.timer.start(max(10, round(seconds * 1000)))


class LayersPanel(QWidget):
    """Edit the 16 layers the keypad draws by itself."""

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.group = "layers"
        self.index = 0
        self.apply_later = Later(80, self._apply)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        card = Card("Keypad's own screen",
                    "This is stored in the keypad and works on any computer, without this app. "
                    "Later layers are drawn on top of earlier ones. "
                    "Stop any animation to see it.")
        self.which = card.add(Choice({"layers": "While in use", "sleep": "When idle (asleep)"}, 2))
        self.which.picked.connect(self._pick_group)
        self.bongo = button("Use the built-in bongo cat", self.bongo_cat)
        card.add(row(self.bongo))
        self.list = QListWidget()
        self.list.setMinimumHeight(190)
        self.list.currentRowChanged.connect(self._select)
        card.add(self.list)
        self.kind = Combo(p.LAYER_TYPES)
        self.text = QLineEdit()
        self.text.setMaxLength(p.TEXT_MAX)
        self.text.setPlaceholderText("Text (plain English letters, up to 35)")
        self.item = Combo(p.WIDGETS)
        self.picture = Combo({0: "Picture 1", 1: "Picture 2"})
        self.key = Combo({0: "Left key", 1: "Middle key", 2: "Right key"})
        self.x, self.y, self.w, self.h = (QSpinBox() for _ in range(4))
        for spin, name, low, high in ((self.x, "Left", -160, 160), (self.y, "Top", -80, 80),
                                      (self.w, "Width", 1, 160), (self.h, "Height", 1, 80)):
            spin.setRange(low, high)
            spin.setPrefix(name + "  ")
            spin.valueChanged.connect(self._edited)
        self.color = ColorButton()
        card.add(self.kind)
        for w in (self.text, self.item, self.picture, self.key):
            card.add(w)
        card.add(row(self.x, self.y))
        self.size_box = QWidget()
        size = row(self.w, self.h)
        size.setContentsMargins(0, 0, 0, 0)
        self.size_box.setLayout(size)
        card.add(self.size_box)
        card.add(row(label("Colour", wrap=False), self.color))
        box.addWidget(card)
        box.addStretch(1)
        self.missing = label("Connect the keypad to edit its own screen.", "dim")
        box.insertWidget(0, self.missing)
        self.card = card
        for c in (self.kind, self.item, self.picture, self.key):
            c.picked.connect(self._edited)
        self.text.textEdited.connect(self._edited)
        self.color.picked.connect(self._edited)
        self.loading = False
        self.reload()

    @property
    def records(self):
        return self.win.dev.records.get(self.group, []) if self.win.dev else []

    def _title(self, i: int, layer: p.Layer) -> str:
        name = p.LAYER_TYPES.get(layer.type, "Custom picture" if layer.type == p.LAYER_IMAGE else "Other")
        if layer.type == p.LAYER_TEXT:
            name += f": {layer.text}"
        elif layer.type == p.LAYER_WIDGET:
            name = p.WIDGETS.get(layer.item, name)
        if layer.type in (p.LAYER_WIDGET, p.LAYER_COUNTER) and layer.key < 3:
            name += f" · key {layer.key + 1}"
        return f"{i + 1}.  {name}"

    def _pick_group(self, group: str):
        if self.apply_later.isActive():
            self.apply_later.stop()
            self._apply()
        self.group, self.index = group, 0
        self.reload()

    def bongo_cat(self) -> bool:
        """Put the firmware's own bongo cat on the chosen screen."""
        self.apply_later.stop()
        group = self.group
        done = self.win.do(lambda d: d.apply({group: p.bongo_cat_layers(d.records[group])}))
        self.reload()
        return bool(done)

    def reload(self):
        self.apply_later.stop()
        self.which.set(self.group)
        connected = bool(self.win.dev)
        self.card.setVisible(connected)
        self.missing.setVisible(not connected)
        self.bongo.setEnabled(bool(self.records))
        self.list.clear()
        if not self.records:
            return
        self.loading = True
        self.list.clear()
        self.list.addItems([self._title(i, p.get_layer(r)) for i, r in enumerate(self.records)])
        self.loading = False
        self.list.setCurrentRow(min(self.index, len(self.records) - 1))

    def _select(self, i: int):
        if self.loading or not 0 <= i < len(self.records):
            return
        if self.apply_later.isActive():  # finish the edit of the layer being left
            self.apply_later.stop()
            self._apply()
        self.index = i
        layer = p.get_layer(self.records[i])
        self.loading = True
        self.kind.set(layer.type)
        self.text.setText(layer.text)
        self.item.set(layer.item if layer.type == p.LAYER_WIDGET else 1)
        self.picture.set(layer.item if layer.type == p.LAYER_ICON else 0)
        self.key.set(layer.key if layer.type in (p.LAYER_WIDGET, p.LAYER_COUNTER) else 0)
        for spin, v in ((self.x, layer.x), (self.y, layer.y), (self.w, layer.w), (self.h, layer.h)):
            spin.setValue(v)
        self.color.set(layer.color)
        self.loading = False
        self._visibility()

    def _visibility(self):
        k = self.kind.value()
        self.text.setVisible(k == p.LAYER_TEXT)
        self.item.setVisible(k == p.LAYER_WIDGET)
        self.picture.setVisible(k == p.LAYER_ICON)
        self.key.setVisible(k in (p.LAYER_WIDGET, p.LAYER_COUNTER))
        self.size_box.setVisible(k == p.LAYER_BOX)
        placed = k in p.LAYER_TYPES and k not in (p.LAYER_NONE, p.LAYER_CLEAR)
        self.x.setVisible(placed)
        self.y.setVisible(placed)
        self.color.setVisible(k in p.LAYER_TYPES and k not in (p.LAYER_NONE, p.LAYER_ICON))

    def _edited(self, *_):
        if not self.loading:
            self._visibility()
            self.apply_later.start()

    def _apply(self):
        k, old = self.kind.value(), self.records[self.index] if self.records else None
        if old is None or k not in p.LAYER_TYPES:
            return
        item = self.picture.value() if k == p.LAYER_ICON else self.item.value()
        layer = p.Layer(k, self.x.value(), self.y.value(), self.color.color, self.text.text(), item,
                        self.key.value(), self.w.value(), self.h.value())
        group, index, rec = self.group, self.index, p.set_layer(old, layer)
        self.win.do(lambda d: d.write(group, index, rec))
        if self.records:
            self.list.item(index).setText(self._title(index, p.get_layer(self.records[index])))


class ModCard(Card):
    """One mod: a moving preview, who made it, and the button."""

    def __init__(self, page, mod):
        super().__init__()
        self.page, self.mod = page, mod
        self.player = None
        self.here = False  # downloaded
        self.step = 0
        self.view = ScreenView()
        self.view.setAcceptDrops(False)
        self.view.setMinimumSize(170, 90)
        self.add(self.view)
        self.add(label(mod.name, "head"))
        self.add(label(mod.about, "dim"))
        self.add(label(f"By {mod.author} · {mod.license}", "dim"))
        self.install = button("Install", lambda: page.install(self), "main")
        self.install.setAccessibleName(f"Install {mod.name}")
        about = button("About", lambda: QDesktopServices.openUrl(QUrl(mod.homepage)))
        self.add(row(self.install, about))
        self.box.addStretch(1)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._frame)
        self.keys = QTimer(self)
        self.keys.setInterval(450)
        self.keys.timeout.connect(self._press)
        self.view.show_message("Drawn by the keypad itself" if mod.kind == "keypad" else "Loading preview…")

    def showEvent(self, e):
        super().showEvent(e)
        self.play()

    def hideEvent(self, e):
        self.stop()
        super().hideEvent(e)

    def play(self):
        if self.here and self.isVisible() and not self.player:
            try:
                self.player = media.Player(workshop.screen_for(self.mod))
            except media.MediaError as e:
                self.view.show_message(str(e))
                return
            self._frame()
            if self.player.reacts:
                self.keys.start()

    def stop(self):
        self.timer.stop()
        self.keys.stop()
        if self.player:
            self.player.close()
        self.player = None

    def _press(self):
        self.step = (self.step + 1) % 8
        if self.player.hold({1: {0}, 3: {2}, 5: {1}}.get(self.step, set())):
            self._frame()

    def _frame(self):
        try:
            img, seconds = self.player.next()
        except media.MediaError as e:
            self.stop()
            self.view.show_message(str(e))
            return
        self.view.show_image(img)
        if not self.player.still:
            self.timer.start(max(30, round(seconds * 1000)))


class WorkshopPage(Page):
    needs_device = False
    SHARE = "https://github.com/ppcharcoal/o3c/blob/main/docs/WORKSHOP.md"
    listed = Signal(int, list, bool)  # sent from the loading thread
    fetched = Signal(int, str, str)

    def __init__(self, win):
        super().__init__(win)
        top = Card("Workshop", "Free screens made by other people. Install puts one on your keypad right away.")
        self.note = top.add(label("", "dim"))
        self.again = button("Check for new mods", self.refresh)
        self.back_button = button("Go back to my earlier screen", self.back)
        top.add(row(self.again, self.back_button))
        top.add(row(
                    button("Share your own", lambda: QDesktopServices.openUrl(QUrl(self.SHARE)))))
        self.box.addWidget(top)
        self.grid = QGridLayout()
        self.grid.setSpacing(12)
        self.box.addLayout(self.grid)
        self.box.addStretch(1)
        self.cards: dict[str, ModCard] = {}
        self.run = 0  # answers from an older run are ignored
        self.loaded = False
        self.before = None
        self.listed.connect(self._listed)
        self.fetched.connect(self._fetched)

    def showEvent(self, e):
        super().showEvent(e)
        if self.loaded:
            self._mark()
        else:
            self.refresh()

    def refresh(self):
        self.run += 1
        self.loaded = True
        self.again.setEnabled(False)
        self.note.setText("Looking for mods…")
        threading.Thread(target=self._load, args=(self.run,), daemon=True).start()

    def _load(self, run: int):
        try:
            mods, online = workshop.catalog()
            self.listed.emit(run, mods, online)
            for mod in mods:
                if run != self.run:
                    return
                error = ""
                if mod.kind == "screen":
                    try:
                        workshop.download(mod)
                    except workshop.WorkshopError as e:
                        error = str(e)
                self.fetched.emit(run, mod.id, error)
        except RuntimeError:
            pass  # the window was closed meanwhile

    def _listed(self, run: int, mods: list, online: bool):
        if run != self.run:
            return
        for c in self.cards.values():
            c.stop()
            self.grid.removeWidget(c)
            c.deleteLater()
        self.cards = {}
        for n, mod in enumerate(mods):
            card = self.cards[mod.id] = ModCard(self, mod)
            card.install.setEnabled(mod.kind == "keypad")
            self.grid.addWidget(card, n // 2, n % 2)
        self.grid.setColumnStretch(0, 1)
        self.grid.setColumnStretch(1, 1)
        self.note.setText(f"{len(mods)} mods." if online else
                          "You seem to be offline, so this is the list that came with the app.")
        self.again.setEnabled(True)
        self._mark()

    def _fetched(self, run: int, mod_id: str, error: str):
        card = self.cards.get(mod_id)
        if run != self.run or not card or card.mod.kind == "keypad":
            return
        card.install.setEnabled(not error)
        if error:
            card.view.show_message(error)
        else:
            card.here = True
            card.play()
        self._mark()

    def _mark(self):
        cfg = self.win.cfg
        self.back_button.setEnabled(bool(self.before or cfg.screen.mod))
        for c in self.cards.values():
            on = c.mod.kind == "screen" and cfg.screen_on and cfg.screen.mod == c.mod.id
            c.install.setText("Installed" if on else "Install")

    def install(self, card: ModCard):
        cfg = self.win.cfg
        if card.mod.kind == "keypad":
            if not self.dev:
                self.win.toast("Plug in your O3C first.")
                return
            was_on, cfg.screen_on = cfg.screen_on, False  # a playing picture would cover it
            if was_on:
                self.win.sync()
            panel = self.win.pages[0].layers
            panel._pick_group("layers")
            if panel.bongo_cat():
                self.win.toast("The bongo cat is on your keypad. Press Save to keypad to keep it, or Undo.")
        else:
            before = (cfg.screen, cfg.screen_on)
            cfg.screen, cfg.screen_on = workshop.screen_for(card.mod), True
            if self.win.sync():
                if not before[0].mod:
                    self.before = before
                self.win.toast(f"{card.mod.name} is on your keypad. You can adjust it on the Screen page.")
            else:
                cfg.screen, cfg.screen_on = before
        self._mark()

    def back(self):
        cfg = self.win.cfg
        cfg.screen, cfg.screen_on = self.before or (Screen(), False)
        self.before = None
        self.win.sync()
        self._mark()
        self.win.toast("Your earlier screen is back.")


class KeysPage(Page):
    KINDS = {"key": "Key or shortcut", "command": "Run a command", "media": "Media",
             "mouse": "Mouse", "none": "Nothing"}

    def __init__(self, win):
        super().__init__(win)
        self.i = 0
        self.held: set[int] = set()
        self.pad = PadView()
        self.pad.selected.connect(self._select)
        pad = Card("", "Click a part, or press it on the keypad, to choose what it does.")
        pad.add(self.pad)
        self.box.addWidget(pad)

        card = Card()
        self.title = card.add(label("", "head"))
        self.kind = card.add(Choice(self.KINDS, 3))
        self.kind.picked.connect(self._kind)
        self.stack = card.add(QStackedWidget())

        key = QWidget()
        box = QVBoxLayout(key)
        box.setContentsMargins(0, 0, 0, 0)
        self.recorder = KeyRecorder()
        self.recorder.recorded.connect(self._recorded)
        box.addWidget(self.recorder)
        box.addWidget(label("If Hyprland reacts to the shortcut instead, set it here:", "dim"))
        mods = QGridLayout()
        self.mods = {}
        for n, (name, bit) in enumerate(keys.MODIFIERS):
            check = QCheckBox(name)
            check.clicked.connect(self._picked_key)
            mods.addWidget(check, n // 4, n % 4)
            self.mods[bit] = check
        box.addLayout(mods)
        self.usage = Combo({0: "No other key", **keys.USAGES})
        self.usage.picked.connect(self._picked_key)
        box.addWidget(self.usage)
        box.addStretch(1)

        command = QWidget()
        box = QVBoxLayout(command)
        box.setContentsMargins(0, 0, 0, 0)
        self.command = QLineEdit()
        self.command.setPlaceholderText("kitty")
        self.command.returnPressed.connect(self._set_command)
        self.command_button = button("Set command", self._set_command, "main")
        box.addWidget(self.command)
        box.addLayout(row(self.command_button))
        box.addWidget(label("Any shell command works, for example firefox, or grim ~/shot.png. "
                            "Nothing has to be added to your Hyprland config.", "dim"))
        box.addStretch(1)

        self.media = Combo(keys.MEDIA)
        self.media.picked.connect(lambda v: self._write(p.Binding(p.MODE_MEDIA, (v, 0, 0, 0))))
        self.mouse = Combo({v: k for k, v in keys.MOUSE.items()})
        self.mouse.picked.connect(lambda v: self._write(p.Binding(p.MODE_MOUSE, tuple(v))))
        for w in (key, command, self._top(self.media), self._top(self.mouse),
                  label("This part does nothing.", "dim"),
                  label("This uses an advanced mode set in the vendor's app. It is left alone until "
                        "you choose something else.", "dim")):
            self.stack.addWidget(w)
        self.box.addWidget(card)
        self.swap = button("Swap knob directions", self._swap)
        self.box.addLayout(row(self.swap))
        self.box.addStretch(1)

    @staticmethod
    def _top(w):
        holder = QWidget()
        box = QVBoxLayout(holder)
        box.setContentsMargins(0, 0, 0, 0)
        box.addWidget(w)
        box.addStretch(1)
        return holder

    @property
    def records(self):
        return self.dev.records["keys"]

    def _command(self, i: int, b: p.Binding) -> str:
        if (b.mode, b.values) == (0, (0, keys.COMMAND_USAGE + i, 0, 0)):
            return self.win.cfg.commands.get(str(i), "")
        return ""

    def _kind_of(self, i: int, b: p.Binding) -> str:
        if self._command(i, b):
            return "command"
        if b.mode == p.MODE_KEYBOARD:
            return "key" if any(b.values[:2]) else "none"
        return {p.MODE_MEDIA: "media", p.MODE_MOUSE: "mouse"}.get(b.mode, "other")

    def reload(self):
        if not self.dev:
            return
        self.pad.labels = [describe(b := p.get_binding(r), self._command(i, b))
                           for i, r in enumerate(self.records)]
        self.pad.labels += [""] * (6 - len(self.pad.labels))
        self.pad.update()
        self.swap.setEnabled(len(self.records) >= 6)
        self._select(self.i)

    def _select(self, i: int):
        if i >= len(self.records):
            return
        self.i = i
        self.pad.select(i)
        b = p.get_binding(self.records[i])
        kind = self._kind_of(i, b)
        self.title.setText(f"{p.INPUTS[i]}: {describe(b, self._command(i, b))}")
        self._show_kind(kind)
        shown = b.values if b.mode == p.MODE_KEYBOARD and kind == "key" else (0, 0)
        for bit, check in self.mods.items():
            check.setChecked(bool(shown[0] & bit))
        self.usage.set(shown[1])
        self.command.setText(self._command(i, b))
        if kind == "media":
            self.media.set(b.values[0])
        if kind == "mouse":
            self.mouse.set(b.values)

    def _show_kind(self, kind: str):
        self.kind.set(kind)
        self.stack.setCurrentIndex([*self.KINDS, "other"].index(kind))

    def _kind(self, kind: str):
        self._show_kind(kind)
        if kind == "none":
            self._write(p.Binding(0, (0, 0, 0, 0)))
        elif kind == "media":
            self.media.set(12)
            self._write(p.Binding(p.MODE_MEDIA, (12, 0, 0, 0)))
        elif kind == "mouse":
            self.mouse.setCurrentIndex(0)
            self._write(p.Binding(p.MODE_MOUSE, keys.MOUSE["Left click"]))
        elif kind == "command":
            self.command.setFocus()

    def _write(self, b: p.Binding, command: str = ""):
        i, rec = self.i, p.set_binding(self.records[self.i], b)
        if not self.win.do(lambda d: d.write("keys", i, rec)):
            return
        had = self.win.cfg.commands.pop(str(i), "")
        if command:
            self.win.cfg.commands[str(i)] = command
        if had != command:
            self.win.sync()
        self.reload()

    def _recorded(self, mods: int, usage: int):
        self._write(p.Binding(0, (mods, usage, 0, 0)))

    def _picked_key(self, *_):
        mods = sum(bit for bit, check in self.mods.items() if check.isChecked())
        self._write(p.Binding(0, (mods, self.usage.value(), 0, 0)))
        self._show_kind("key")

    def _set_command(self):
        text = self.command.text().strip()
        if text:
            self._write(p.Binding(0, (0, keys.COMMAND_USAGE + self.i, 0, 0)), text)

    def _swap(self):
        left, right = (p.get_binding(self.records[i]) for i in (4, 5))
        commands = [self._command(4, left), self._command(5, right)]
        keep = self.i
        for i, b, command in ((4, right, commands[1]), (5, left, commands[0])):
            self.i = i
            if command:
                b = p.Binding(0, (0, keys.COMMAND_USAGE + i, 0, 0))
            self._write(b, command)
        self._select(keep)

    def tick(self):
        if self.recorder.active or self.command.hasFocus():
            return
        held = self.win.do(lambda d: d.pressed(), quiet=True)
        if held is None:
            return
        new, self.held = held - self.held, held
        if self.pad.held != held:
            self.pad.held = held
            self.pad.update()
        if new:
            self._select(min(new))


class LightsPage(Page):
    def __init__(self, win):
        super().__init__(win)
        self.i = 0
        self.missing = label("This firmware has no lighting settings the app can use.", "dim")
        self.box.addWidget(self.missing)
        self.mode = Choice({True: "One effect for the whole keypad", False: "Each key on its own"}, 2)
        self.mode.picked.connect(lambda v: self._effect(enabled=v))
        self.box.addWidget(self.mode)

        self.whole = Card("Whole keypad")
        self.color = ColorButton()
        self.color.picked.connect(lambda c: self._effect_later(color=c))
        self.whole.add(row(label("Colour", wrap=False), self.color))
        self.bright = self.whole.add(Slider("Brightness", 0, 100, lambda v: f"{v}%"))
        self.speed = self.whole.add(Slider("Speed", 0, 100, lambda v: f"{v}%"))
        self.bright.changed.connect(lambda v: self._effect_later(brightness=v))
        self.speed.changed.connect(lambda v: self._effect_later(speed=v))
        self.effect = self.whole.add(Choice({i: f"Effect {i + 1}" for i in range(6)}, 3))
        self.effect.picked.connect(lambda v: self._effect(mode=v, style=0))
        self.style_name = label("", wrap=False)
        self.whole.add(row(button("‹ Previous style", lambda: self._step(-1)), self.style_name,
                           button("Next style ›", lambda: self._step(1))))
        self.box.addWidget(self.whole)

        self.each = Card("Each key", "Click a key to change its light.")
        self.pad = PadView(knob=False)
        self.pad.selected.connect(self._select)
        self.each.add(self.pad)
        self.led_color = ColorButton()
        self.led_color.picked.connect(lambda c: self._led_later(color=c))
        self.each.add(row(label("Colour", wrap=False), self.led_color,
                          button("Off", lambda: self._led(color=(0, 0, 0), mode=0, source=0, event=0)),
                          button("Copy to all keys", self._copy)))
        self.led_mode = Combo(p.LED_MODES)
        self.led_event = Combo(p.LED_EVENTS)
        self.led_source = Combo(dict(enumerate(p.LED_SOURCES)))
        self.led_speed = Combo({i: s for i, s in enumerate(p.LED_SPEEDS)})
        grid = QGridLayout()
        for n, (w, field, name) in enumerate((
                (self.led_mode, "mode", "Effect"), (self.led_event, "event", "When"),
                (self.led_source, "source", "Colours"), (self.led_speed, "speed", "Speed"))):
            w.picked.connect(lambda v, f=field: self._led(**{f: v}))
            grid.addWidget(label(name, wrap=False), n, 0)
            grid.addWidget(w, n, 1)
        self.each.add(grid)
        self.box.addWidget(self.each)
        self.box.addStretch(1)
        self.pending: dict = {}
        self.pending_led: dict = {}
        self.effect_timer = Later(40, lambda: self._effect())
        self.led_timer = Later(40, lambda: self._led())

    def reload(self):
        self.effect_timer.stop()
        self.led_timer.stop()
        self.pending, self.pending_led = {}, {}
        if not self.dev:
            return
        effects, leds = self.dev.records["effect"], self.dev.records["leds"]
        self.missing.setVisible(not effects and not leds)
        self.mode.setVisible(bool(effects and leds))
        whole = bool(effects) and (p.get_effect(effects[0]).enabled or not leds)
        self.whole.setVisible(whole)
        self.each.setVisible(bool(leds) and not whole)
        self.mode.set(whole)
        if effects:
            e = p.get_effect(effects[0])
            self.color.set(e.color)
            self.bright.set(e.brightness)
            self.speed.set(e.speed)
            self.effect.set(e.mode)
            total = p.EFFECT_STYLES[e.mode] if e.mode < 6 else e.style + 1
            self.style_name.setText(f"Style {e.style + 1} of {total}")
        if leds:
            self.pad.colors = [p.get_led(r).color for r in leds[:3]]
            self.pad.labels = [p.LED_MODES.get(p.get_led(r).mode, "Other") for r in leds[:3]] + [""] * 3
            self._select(min(self.i, len(leds) - 1))

    def _effect_later(self, **changes):
        self.pending |= changes
        self.effect_timer.start()

    def _effect(self, **changes):
        changes = self.pending | changes
        rec = self.dev.records["effect"][0]
        rec = p.set_effect(rec, replace(p.get_effect(rec), **changes))
        self.win.do(lambda d: d.write("effect", 0, rec))
        self.reload()

    def _step(self, by: int):
        e = p.get_effect(self.dev.records["effect"][0])
        if e.mode < 6:
            self._effect(style=(e.style + by) % p.EFFECT_STYLES[e.mode])

    def _select(self, i: int):
        if self.led_timer.isActive():
            self.led_timer.stop()
            self._led()
        self.i = i
        self.pad.select(i)
        led = p.get_led(self.dev.records["leds"][i])
        self.led_color.set(led.color)
        self.led_mode.set(led.mode)
        self.led_event.set(led.event)
        self.led_source.set(led.source)
        self.led_speed.set(led.speed)

    def _led_later(self, **changes):
        self.pending_led |= changes
        self.led_timer.start()

    def _led(self, **changes):
        changes, self.pending_led = self.pending_led | changes, {}
        self.led_timer.stop()
        i, rec = self.i, self.dev.records["leds"][self.i]
        rec = p.set_led(rec, replace(p.get_led(rec), **changes))
        self.win.do(lambda d: d.write("leds", i, rec))
        self.reload()

    def _copy(self):
        led = p.get_led(self.dev.records["leds"][self.i])

        def copy(d):
            for i, rec in enumerate(d.records["leds"]):
                d.write("leds", i, p.set_led(rec, led))
        self.win.do(copy)
        self.reload()


class FeelPage(Page):
    PRESETS = {
        "Typing": p.Feel(1500, 1000, False, 300, 400),
        "Balanced": p.Feel(1000, 500, True, 300, 400),
        "Rhythm games": p.Feel(500, 200, True, 150, 200),
    }

    def __init__(self, win):
        super().__init__(win)
        self.missing = label("This firmware does not offer these settings. Update it at sayodevice.com.", "dim")
        self.box.addWidget(self.missing)
        self.card = Card("Key feel", "How far a key has to move before it counts.")
        self.which = self.card.add(Choice({None: "All keys", 0: "Left", 1: "Middle", 2: "Right"}))
        self.which.picked.connect(self._which)
        self.i = None
        self.card.add(row(*(button(n, lambda f=f: self._write(f)) for n, f in self.PRESETS.items())))

        def mm(v):
            return f"{v / 1000:.2f} mm"
        self.trigger = self.card.add(Slider("Counts as pressed at", 200, 3900, mm, 50))
        self.release = self.card.add(Slider("Counts as released at", 100, 3800, mm, 50))
        self.rapid = self.card.add(QCheckBox("Rapid trigger: release as soon as the key moves up"))
        self.press = self.card.add(Slider("Press again after moving down", 50, 2000, mm, 50))
        self.lift = self.card.add(Slider("Release after moving up", 50, 2000, mm, 50))
        self.later = Later(60, self._from_sliders)
        for s in (self.trigger, self.release, self.press, self.lift):
            s.changed.connect(lambda _: self.later.start())
        self.rapid.clicked.connect(lambda _: self._from_sliders())
        self.box.addWidget(self.card)

        self.live = Card("Try it", "Press the keys to see how far they travel.")
        self.bars = []
        for name in p.INPUTS[:3]:
            bar = QProgressBar()
            bar.setRange(0, 4000)
            bar.setFormat(name)
            bar.setFixedHeight(26)
            bar.setStyleSheet("QProgressBar { background: #14161a; border: 0; border-radius: 7px; text-align: "
                              "center; } QProgressBar::chunk { background: #7a5a2c; border-radius: 7px; }")
            self.bars.append(self.live.add(bar))
        self.box.addWidget(self.live)
        self.box.addStretch(1)

    @property
    def records(self):
        return self.dev.records["analog"] if self.dev else []

    def _which(self, i):
        if self.later.isActive():
            self.later.stop()
            self._from_sliders()
        self.i = i
        self.reload()

    def reload(self):
        self.later.stop()
        ok = bool(self.records)
        self.missing.setVisible(not ok)
        self.card.setVisible(ok)
        self.live.setVisible(ok)
        if not ok:
            return
        self.which.set(self.i)
        f = p.get_feel(self.records[self.i or 0])
        self.trigger.set(f.trigger)
        self.release.set(f.release)
        self.rapid.setChecked(f.rapid)
        self.press.set(f.rapid_press)
        self.lift.set(f.rapid_release)
        self.press.setEnabled(f.rapid)
        self.lift.setEnabled(f.rapid)

    def _from_sliders(self):
        self.later.stop()
        self._write(p.Feel(self.trigger.value(), self.release.value(), self.rapid.isChecked(),
                           self.press.value(), self.lift.value()))

    def _write(self, feel: p.Feel):
        targets = range(len(self.records)) if self.i is None else [self.i]

        def write(d):
            for i in targets:
                d.write("analog", i, p.set_feel(d.records["analog"][i], feel))
        self.win.do(write)
        self.reload()

    def tick(self):
        if self.records:
            for bar, v in zip(self.bars, self.win.do(lambda d: d.travel(), quiet=True) or []):
                bar.setValue(min(v, 4000))


class PadPage(Page):
    def __init__(self, win):
        super().__init__(win)
        about = Card("Keypad")
        self.info = about.add(label("", "dim"))
        self.box.addWidget(about)
        backup = Card("Backups", "A copy of your keypad's settings was made the first time it was connected "
                                 "to this app, so you can always go back.")
        backup.add(row(button("Save a backup…", self._export), button("Load a backup…", self._import)))
        self.first = button("Go back to how it was at first", self._original)
        backup.add(row(self.first))
        self.box.addWidget(backup)
        self.box.addStretch(1)

    def reload(self):
        if self.dev:
            mode = "8 kHz mode" if self.dev.rid == p.REPORT_FAST else "standard USB mode"
            slow = "" if self.dev.rid == p.REPORT_FAST else \
                " Animations are slow in this mode. Choose a polling rate of 8000 Hz on the keypad for smooth ones."
            self.info.setText(f"{self.dev.name} · firmware 0x{self.dev.firmware:04x} · {mode}.{slow}")
        self.first.setEnabled(self.win.original_file().exists())

    def _export(self):
        name = f"o3c-{datetime.now():%Y-%m-%d}.json"
        path, _ = QFileDialog.getSaveFileName(self, "Save a backup", str(Path.home() / name), "Backup (*.json)")
        if path:
            try:
                data = self.dev.snapshot() | {"commands": self.win.cfg.commands}
                Path(path).write_text(json.dumps(data, indent=1))
                self.win.toast("Backup saved.")
            except OSError as e:
                self.win.toast(f"Could not save: {e.strerror}")

    def _import(self):
        path, _ = QFileDialog.getOpenFileName(self, "Load a backup", str(Path.home()), "Backup (*.json)")
        if path:
            self._load(Path(path))

    def _original(self):
        if QMessageBox.question(self, "Go back", "Replace the current keypad settings with the first backup?") \
                == QMessageBox.StandardButton.Yes:
            self._load(self.win.original_file())

    def _load(self, path: Path):
        try:
            data = json.loads(path.read_text())
            records = self.dev.parse_snapshot(data)
        except (OSError, ValueError) as e:
            self.win.toast("This is not an O3C Studio backup." if isinstance(e, ValueError)
                           else f"Could not open: {e.strerror}")
            return
        if self.win.do(lambda d: d.apply(records) or True):
            commands = data.get("commands")
            if isinstance(commands, dict) and commands:
                # A backup can come from someone else, and commands run programs.
                listing = "\n".join(str(c) for c in commands.values())
                if QMessageBox.question(self, "Commands in this backup",
                                        f"Its keys run these commands. Allow them?\n\n{listing}") \
                        == QMessageBox.StandardButton.Yes:
                    self.win.cfg.commands = {str(k): str(v) for k, v in commands.items()}
                    self.win.sync()
            self.win.toast("Settings loaded. Try them, then save to the keypad.")
        self.win.reload_pages()
