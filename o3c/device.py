"""The O3C as an object: read everything, change records live, save, undo."""

from __future__ import annotations

import struct
import time

from . import protocol as p
from .hid import Disconnected, Hidraw

TIMEOUT = 0.5
GROUPS = {"keys": p.CMD_KEY, "leds": p.CMD_LED, "effect": p.CMD_EFFECT,
          "analog": p.CMD_ANALOG, "layers": p.CMD_SCREEN_MAIN}


class Rejected(Exception):
    def __init__(self, cmd: int, index: int, status: int):
        super().__init__(f"the keypad refused command 0x{cmd:02x}/{index} (status 0x{status:02x})")
        self.status = status


class O3C:
    def __init__(self, port=None):
        self.port = port or Hidraw()
        self.rid = self.port.report_id
        self.name = "SayoDevice O3C"
        self.firmware = 0
        self.records: dict[str, list[bytes]] = {}
        self.saved: dict[str, list[bytes]] = {}

    def close(self) -> None:
        self.port.close()

    # -- transport --

    def request(self, cmd: int, index: int = 0, payload: bytes = b"", status: int = 0) -> p.Packet:
        for attempt in range(2):
            while self.port.read(0):  # drop stale replies and the status stream
                pass
            self.port.write(p.build(self.rid, cmd, index, payload, status))
            deadline = time.monotonic() + TIMEOUT
            parts = b""
            while (left := deadline - time.monotonic()) > 0:
                report = self.port.read(left)
                pkt = p.parse(report) if report else None
                if not pkt or (pkt.report_id, pkt.echo, pkt.cmd, pkt.index) != (self.rid, 0x12, cmd, index):
                    continue
                parts += pkt.payload
                if pkt.status != p.ST_MORE:
                    return p.Packet(pkt.report_id, pkt.echo, pkt.status, cmd, index, parts)
        raise Disconnected(f"no answer to command 0x{cmd:02x}")

    def _checked(self, cmd: int, index: int = 0, payload: bytes = b"", status: int = 0) -> p.Packet:
        pkt = self.request(cmd, index, payload, status)
        if pkt.status not in (p.ST_OK, p.ST_GBK, p.ST_UTF16):
            raise Rejected(cmd, index, pkt.status)
        return pkt

    # -- state --

    def load(self) -> None:
        info = self._checked(p.CMD_INFO).payload
        self.firmware = p.u16(info, 2)
        supported = set(info[12:])
        name = self.request(p.CMD_NAME, status=p.ST_UTF16)
        if name.status in (p.ST_OK, p.ST_UTF16):
            self.name = name.payload.decode("utf-16-le", "ignore").split("\0")[0] or self.name
        self.records = {}
        for group, cmd in GROUPS.items():
            if supported and cmd not in supported:
                self.records[group] = []
            elif group == "effect":
                self.records[group] = [self._checked(cmd).payload]
            else:
                self.records[group] = self._read_all(cmd)
        self.saved = {g: list(r) for g, r in self.records.items()}

    def _read_all(self, cmd: int) -> list[bytes]:
        out = []
        for index in range(32):
            pkt = self.request(cmd, index)
            if pkt.status != p.ST_OK or not pkt.payload:
                break
            out.append(pkt.payload)
        return out

    def write(self, group: str, index: int, record: bytes) -> None:
        """Change a record. Takes effect at once, is lost on unplug until save()."""
        old = self.records[group][index]
        if len(record) != len(old):
            raise ValueError("wrong record size")
        if group == "analog":
            record = p.keep_calibration(record, old)
        self._checked(GROUPS[group], index, record)
        self.records[group][index] = bytes(record)

    @property
    def dirty(self) -> bool:
        return self.records != self.saved

    def save(self) -> None:
        self._checked(p.CMD_SAVE, 0, p.SAVE_MAGIC)
        self.saved = {g: list(r) for g, r in self.records.items()}

    def undo(self) -> None:
        self.apply(self.saved)

    def apply(self, records: dict[str, list[bytes]]) -> None:
        for group, wanted in records.items():
            for i, rec in enumerate(wanted[:len(self.records.get(group, []))]):
                if len(rec) != len(self.records[group][i]):
                    continue
                if group == "analog":
                    rec = p.keep_calibration(rec, self.records[group][i])
                if rec != self.records[group][i]:
                    self.write(group, i, rec)

    def snapshot(self) -> dict:
        return {"device": "SayoDevice O3C", "firmware": self.firmware,
                "records": {g: [r.hex() for r in rs] for g, rs in self.records.items()}}

    @staticmethod
    def parse_snapshot(data) -> dict[str, list[bytes]]:
        try:
            if data["device"] != "SayoDevice O3C":
                raise ValueError
            return {g: [bytes.fromhex(r) for r in data["records"][g]]
                    for g in GROUPS if g in data["records"]}
        except (KeyError, TypeError, ValueError, AttributeError) as e:
            raise ValueError("This is not an O3C Studio backup.") from e

    # -- live readings --

    def pressed(self) -> set[int]:
        """Inputs held right now (the keypad reports them active-low)."""
        data = self._checked(p.CMD_PRESSED).payload
        return {i for i in range(6) if data and not data[0] >> i & 1}

    def travel(self) -> list[int]:
        """How far each key is pressed, in micrometres."""
        data = self._checked(p.CMD_TRAVEL, 1, b"\0").payload
        return list(struct.unpack("<3H", data[:6])) if len(data) >= 6 else []

    def read_assets(self, progress=None) -> bytes:
        """Copy the picture storage out of the keypad (read only)."""
        end = self.request(p.CMD_ASSETS, 0, b"\xff" * 4)
        if end.status != p.ST_PAST_END or len(end.payload) < 4:
            raise Rejected(p.CMD_ASSETS, 0, end.status)
        size, out = struct.unpack("<I", end.payload[:4])[0], b""
        while len(out) < size:
            data = self._checked(p.CMD_ASSETS, 0, struct.pack("<I", len(out))).payload
            if len(data) <= 4 or struct.unpack("<I", data[:4])[0] != len(out):
                raise ValueError("unexpected data from the keypad")
            out += data[4:]
            if progress:
                progress(len(out), size)
        return out[:size]
