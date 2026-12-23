"""The main window: connection, navigation, saving."""

from __future__ import annotations

import json
import os
import signal
import sys

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QGuiApplication, QIcon
from PySide6.QtWidgets import (QApplication, QButtonGroup, QFrame, QHBoxLayout, QScrollArea, QStackedWidget,
                               QVBoxLayout, QWidget)

from .. import APP_ID, config, hid, service
from ..device import O3C, Rejected
from .pages import FeelPage, KeysPage, LightsPage, PadPage, ScreenPage, WorkshopPage
from .widgets import STYLE, Card, Later, button, label

WAITING = "Plug in your O3C to change this."
NO_ACCESS = ("Your O3C is plugged in, but it cannot be opened. Unplug it and plug it back in. "
             "If that does not help, log out and in again.")


class Window(QWidget):
    PAGES = (("Screen", ScreenPage), ("Workshop", WorkshopPage), ("Keys", KeysPage), ("Lights", LightsPage),
             ("Feel", FeelPage), ("Keypad", PadPage))

    def __init__(self, demo: bool = False):
        super().__init__()
        self.demo = demo
        self.dev: O3C | None = None
        self.cfg = config.Config() if demo else config.load()
        self.sync_later = Later(250, self.sync)
        self.setObjectName("root")
        self.setWindowTitle("O3C Studio")
        self.resize(720, 860)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 14, 16, 14)
        outer.setSpacing(12)
        nav = QHBoxLayout()
        nav.setSpacing(2)
        group = QButtonGroup(self)
        self.nav = []
        for i, (name, _) in enumerate(self.PAGES):
            b = button(name, lambda i=i: self.go(i), "nav")
            b.setCheckable(True)
            group.addButton(b)
            nav.addWidget(b)
            self.nav.append(b)
        nav.addStretch(1)
        self.status = label("", "dim", wrap=False)
        self.status.setMinimumWidth(1)  # gives way first in a narrow tile
        nav.addWidget(self.status)
        outer.addLayout(nav)

        self.stack = QStackedWidget()
        self.waiting = Card("No keypad")
        self.waiting_text = self.waiting.add(label(WAITING, "dim"))
        self.waiting.box.addStretch(1)
        self.pages = []
        for _, cls in self.PAGES:
            page = cls(self)
            page.setMaximumWidth(760)
            holder = QWidget()
            box = QHBoxLayout(holder)
            box.setContentsMargins(0, 0, 6, 0)
            box.addWidget(page)
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            scroll.setWidget(holder)
            self.stack.addWidget(scroll)
            self.pages.append(page)
        self.stack.addWidget(self.waiting)
        outer.addWidget(self.stack, 1)

        self.message = label("", "dim")
        self.message.hide()
        outer.addWidget(self.message)
        self.hide_message = Later(6000, self.message.hide)

        self.bar = QFrame()
        self.bar.setProperty("role", "bar")
        bar = QHBoxLayout(self.bar)
        bar.addWidget(label("Your changes are active, but the keypad forgets them when unplugged."), 1)
        bar.addWidget(button("Undo", self.undo))
        bar.addWidget(button("Save to keypad", self.save, "main"))
        outer.addWidget(self.bar)

        self.current = 0
        self.go(0)
        self.find_timer = QTimer(self)
        self.find_timer.timeout.connect(self.connect_device)
        self.find_timer.start(1500)
        self.tick_timer = QTimer(self)
        self.tick_timer.timeout.connect(self._tick)
        self.tick_timer.start(66)
        self.connect_device()

    # -- navigation --

    def go(self, i: int):
        self.current = i
        self.nav[i].setChecked(True)
        ready = self.dev or not self.pages[i].needs_device
        self.stack.setCurrentIndex(i if ready else len(self.pages))
        self._show_bar()

    def reload_pages(self):
        for page in self.pages:
            page.reload()
        self._show_bar()

    def _show_bar(self):
        self.bar.setVisible(bool(self.dev and self.dev.dirty))

    def toast(self, text: str):
        self.message.setText(text)
        self.message.show()
        self.hide_message.start()

    # -- keypad --

    @staticmethod
    def original_file():
        return config.data_dir() / "original.json"

    def connect_device(self):
        if self.dev:
            return
        dev = None
        try:
            if self.demo:
                from ..fake import FakePort
                dev = O3C(FakePort(animate=True))
            else:
                dev = O3C()
            dev.load()
        except hid.NotFound:
            self.waiting_text.setText(WAITING)
            self.status.setText("Not connected")
            return
        except hid.NoPermission:
            self.waiting_text.setText(NO_ACCESS)
            self.status.setText("No access")
            return
        except (hid.Disconnected, Rejected, ValueError, IndexError) as e:
            if dev:
                dev.close()
            self.waiting_text.setText(f"The keypad does not answer as expected ({e}). Trying again…")
            self.status.setText("No answer")
            return
        self.dev = dev
        self.status.setText("Demo keypad" if self.demo else "Connected")
        self._first_backup()
        self.reload_pages()
        self.go(self.current)

    def _first_backup(self):
        path = self.original_file()
        if self.demo:
            return
        data = self.dev.snapshot()
        try:
            if path.exists():
                # Older versions did not back up everything; add what is missing.
                old = json.loads(path.read_text())
                self.dev.parse_snapshot(old)
                if set(data["records"]) <= set(old["records"]):
                    return
                old["records"] = data["records"] | old["records"]
                data = old
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(data, indent=1))
        except ValueError:
            return  # not ours to repair; keep the file as it is
        except OSError as e:
            self.toast(f"The first backup could not be written: {e.strerror}")

    def do(self, fn, quiet: bool = False):
        """Run fn(device). Returns its result (True if it has none), or None if it failed."""
        if not self.dev:
            return None
        try:
            result = fn(self.dev)
        except hid.Disconnected:
            self.dev.close()
            self.dev = None
            self.status.setText("Not connected")
            self.waiting_text.setText(WAITING)
            self.pages[0].reload()
            self.go(self.current)
            return None
        except Rejected as e:
            if not quiet:
                self.toast(f"That did not work: {e}.")
            return None
        if not quiet:
            self._show_bar()
        return True if result is None else result

    def save(self):
        if self.do(lambda d: d.save()):
            self.toast("Saved. The keypad now keeps these settings on any computer.")

    def undo(self):
        self.do(lambda d: d.undo())
        self.reload_pages()

    def _tick(self):
        if self.dev and self.isActiveWindow() and self.stack.currentIndex() == self.current:
            self.pages[self.current].tick()

    # -- background service --

    def sync(self) -> bool:
        self.sync_later.stop()
        if self.demo:
            return True
        try:
            service.sync(self.cfg)
            return True
        except OSError as e:
            self.toast(f"The background service could not be changed: {e}")
            return False

    def closeEvent(self, e):
        if self.sync_later.isActive():
            self.sync()
        self.pages[0].media.play(False)
        self.pages[1].run += 1  # stops the loading thread
        if self.dev:
            self.dev.close()
            self.dev = None
        super().closeEvent(e)


def run(demo: bool = False) -> int:
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    if os.environ.get("WAYLAND_DISPLAY"):
        os.environ.setdefault("QT_QPA_PLATFORM", "wayland;xcb")
    app = QApplication(sys.argv[:1])
    app.setApplicationName("O3C Studio")
    QGuiApplication.setDesktopFileName(APP_ID)
    app.setWindowIcon(QIcon.fromTheme(APP_ID))
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    if not demo:
        service.refresh_after_update()
    win = Window(demo)
    win.show()
    return app.exec()
