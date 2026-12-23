"""Background service: plays the screen animation and runs key commands."""

from __future__ import annotations

import subprocess
import sys
import time

from . import __version__, config, hid
from . import protocol as p
from .keys import COMMAND_USAGE
from .media import MediaError, Player, to_rgb565

UNIT = "o3c-screen.service"
POLL = 1 / 60  # how often to look for key presses when the picture reacts to them
MIN_ACTIVE = 0.1  # a short tap still shows the active picture this long
STILL_REFRESH = 1.0  # the keypad redraws its own screen, so stills are sent again


def log(*what) -> None:
    print(*what, file=sys.stderr, flush=True)


def run_command(command: str) -> None:
    """Start a command in the desktop session.

    systemd-run gives it the session's current environment (WAYLAND_DISPLAY,
    HYPRLAND_INSTANCE_SIGNATURE), which this service may have started before.
    """
    try:
        subprocess.Popen(["systemd-run", "--user", "--collect", "--quiet", "--", "sh", "-c", command],
                         stdin=subprocess.DEVNULL, start_new_session=True)
    except OSError as e:
        log("could not run command:", e)


class Service:
    def __init__(self, open_port=lambda: hid.Hidraw(keys=True), run=run_command):
        self.open_port, self.run = open_port, run
        self.port = None
        self.player: Player | None = None
        self.cfg = config.Config()
        self.stamp: float | None = -1.0
        self.held: dict[bool, set[int]] = {False: set(), True: set()}
        self.inputs: set[int] = set()
        self.pressed_at = 0.0
        self.next_poll = 0.0
        self.due = 0.0
        self.next_check = 0.0
        self.last_error = ""

    def reload(self) -> None:
        try:
            stamp = config.config_file().stat().st_mtime_ns
        except OSError:
            stamp = None
        if stamp == self.stamp:
            return
        self.stamp = stamp
        old, self.cfg = self.cfg, config.load()
        if self.player and self.cfg.screen_on and old.screen == self.cfg.screen:
            return
        self.stop_player()
        if self.cfg.screen_on and self.cfg.screen.ready:
            try:
                self.player = Player(self.cfg.screen)
            except MediaError as e:
                log(e)
        self.due = 0

    def stop_player(self) -> None:
        if self.player:
            self.player.close()
        self.player = None

    def show(self, now: float) -> None:
        try:
            img, seconds = self.player.next()
        except MediaError as e:
            log(e)
            self.stop_player()
            return
        for report in p.stream_reports(to_rgb565(img), self.port.report_id):
            self.port.write(report)
        self.due = max(self.due + seconds, now) if not self.player.still else now + STILL_REFRESH

    def handle(self, boot: bool, report: bytes) -> None:
        pkt = None if boot else p.parse(report)
        if pkt and (pkt.cmd, pkt.echo, pkt.status) == (p.CMD_PRESSED, 0x04, p.ST_OK):
            now, held = time.monotonic(), p.held_inputs(pkt.payload)
            if held - self.inputs:
                self.pressed_at = now
            self.inputs = held
            if self.player and (held or now - self.pressed_at >= MIN_ACTIVE) and self.player.hold(held):
                self.due = 0
            return
        usages = hid.pressed_usages(boot, report)
        if usages is None:
            return
        for usage in usages - self.held[boot]:
            command = self.cfg.commands.get(str(usage - COMMAND_USAGE))
            if command:
                self.run(command)
        self.held[boot] = usages

    def step(self) -> None:
        now = time.monotonic()
        if now >= self.next_check:
            self.reload()
            self.next_check = now + 0.5
        if self.port is None:
            self.port = self.open_port()
            self.last_error = ""
            self.held = {False: set(), True: set()}
            self.inputs = set()
            log("keypad connected")
        if self.player and now >= self.due:
            self.show(now)
        reacts = self.player is not None and self.player.reacts
        if reacts and now >= self.next_poll:
            self.port.write(p.build(self.port.report_id, p.CMD_PRESSED, echo=0x04))
            self.next_poll = now + POLL
        # Always drain waiting reports, then sleep until something is due.
        wake = min(self.next_check, self.due if self.player else self.next_check,
                   self.next_poll if reacts else self.next_check)
        timeout = max(0.0, wake - time.monotonic())
        for _ in range(200):
            reports = self.port.read_any(timeout)
            if not reports:
                break
            timeout = 0
            for boot, report in reports:
                self.handle(boot, report)

    def disconnect(self, why: Exception) -> None:
        if self.port:
            self.port.close()
            self.port = None
        message = f"{type(why).__name__}: {why}"
        if message != self.last_error:
            log(message)
            self.last_error = message

    def forever(self) -> None:
        while True:
            try:
                self.step()
            except (hid.NotFound, hid.NoPermission, hid.Disconnected) as e:
                self.disconnect(e)
                time.sleep(2)


def _systemctl(*args: str) -> None:
    done = subprocess.run(["systemctl", "--user", *args], capture_output=True, text=True, timeout=20)
    if done.returncode:
        raise OSError(done.stderr.strip() or "systemctl failed")


def sync(cfg: config.Config) -> None:
    """Save the settings and switch the service on or off to match.

    A running service notices the new file by itself.
    """
    config.save(cfg)
    try:
        if cfg.needs_service:
            _systemctl("enable", "--now", UNIT)
        else:
            _systemctl("disable", "--now", UNIT)
    except subprocess.SubprocessError as e:
        raise OSError(str(e)) from e


def refresh_after_update() -> None:
    """A service started before an app update still runs the old code."""
    mark = config.data_dir() / "version"
    try:
        if mark.exists() and mark.read_text() == __version__:
            return
        _systemctl("daemon-reload")
        _systemctl("try-restart", UNIT)
        mark.parent.mkdir(parents=True, exist_ok=True)
        mark.write_text(__version__)
    except (OSError, subprocess.SubprocessError) as e:
        log("could not restart the service:", e)
