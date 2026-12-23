"""Find and talk to the keypad through /dev/hidraw. Standard library only."""

from __future__ import annotations

import os
import select
import time
from pathlib import Path

from . import protocol as p

SYS = Path("/sys/class/hidraw")
_VENDOR_PAGES = {p.REPORT_FAST: b"\x06\x12\xff", p.REPORT_SLOW: b"\x06\x11\xff"}


class NotFound(Exception):
    """No keypad is plugged in."""


class NoPermission(Exception):
    """The keypad is there, but this user may not open it."""


class Disconnected(Exception):
    pass


def nodes(sys_dir: Path = SYS) -> list[tuple[str, bytes]]:
    """(device path, report descriptor) of every hidraw node of an O3C."""
    found = []
    for entry in sorted(sys_dir.glob("hidraw*")):
        try:
            uevent = (entry / "device/uevent").read_text()
            descriptor = (entry / "device/report_descriptor").read_bytes()
        except OSError:
            continue
        for line in uevent.splitlines():
            if line.startswith("HID_ID="):
                _bus, vid, pid = (int(x, 16) for x in line[7:].split(":"))
                if (vid, pid) == (p.VID, p.PID):
                    found.append((f"/dev/{entry.name}", descriptor))
    return found


def report_id_of(descriptor: bytes) -> int | None:
    """Which config channel a descriptor offers; the fast one wins."""
    for rid, page in _VENDOR_PAGES.items():
        at = descriptor.find(page)
        if at >= 0 and bytes((0x85, rid)) in descriptor[at:at + 12]:
            return rid
    return None


def _open(path: str) -> int:
    try:
        return os.open(path, os.O_RDWR | os.O_NONBLOCK | os.O_CLOEXEC)
    except PermissionError as e:
        raise NoPermission(path) from e
    except OSError as e:
        raise NotFound(str(e)) from e


class Hidraw:
    """The config channel. With `keys=True` also the boot-keyboard interface."""

    def __init__(self, keys: bool = False, sys_dir: Path = SYS):
        found = nodes(sys_dir)
        config = [(path, rid) for path, d in found if (rid := report_id_of(d))]
        if not config:
            raise NotFound("SayoDevice O3C not found")
        path, self.report_id = config[0]
        self.fd = _open(path)
        self.key_fds = []
        if keys:
            for other, _ in found:
                if other != path:
                    try:
                        self.key_fds.append(_open(other))
                    except (NoPermission, NotFound):
                        pass

    def write(self, report: bytes) -> None:
        for _ in range(50):
            try:
                os.write(self.fd, report)
                return
            except BlockingIOError:
                time.sleep(0.002)
            except OSError as e:
                raise Disconnected(str(e)) from e
        raise Disconnected("the keypad stopped accepting data")

    def read(self, timeout: float) -> bytes | None:
        """One report from the config interface, or None on timeout."""
        got = self._wait([self.fd], timeout)
        return got[0][1] if got else None

    def read_any(self, timeout: float) -> list[tuple[bool, bytes]]:
        """(is boot keyboard, report) from every open interface."""
        return self._wait([self.fd, *self.key_fds], timeout)

    def _wait(self, fds: list[int], timeout: float) -> list[tuple[bool, bytes]]:
        out = []
        for fd in select.select(fds, [], [], max(0, timeout))[0]:
            try:
                data = os.read(fd, 1024)
            except BlockingIOError:
                continue
            except OSError as e:
                raise Disconnected(str(e)) from e
            if not data:
                raise Disconnected("end of file")
            out.append((fd != self.fd, data))
        return out

    def close(self) -> None:
        for fd in (self.fd, *self.key_fds):
            try:
                os.close(fd)
            except OSError:
                pass


def pressed_usages(boot: bool, report: bytes) -> set[int] | None:
    """Keyboard usages held down in a report, or None if it is not a keyboard report."""
    if boot:
        return {u for u in report[2:8] if u > 3} if len(report) == 8 else None
    if len(report) >= 29 and report[0] == 1:  # one bit per usage
        return {i for i in range(4, 0xE0) if report[1 + i // 8] >> (i % 8) & 1}
    return None
