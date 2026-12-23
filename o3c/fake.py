"""A pretend O3C that answers like the real one. Used by --demo and the tests."""

from __future__ import annotations

import math
import struct
import time
from collections import deque

from . import protocol as p

# Records read from a real keypad (firmware 0x090c), from the MIT-licensed
# capture in github.com/storagebits/sayo-rea.
_KEYS = (
    "01000000e803b80b08070807640000000000000000520000000000000050",
    "01000000b80bb80b080708076400000000000000002c0000000000000052",
    "010000008813b80b0807080764000000000000000052000000000000004f",
    "01000000b603b603f401f401fa00000003000000160000003f00000004",
    "01010000f401b6038403080784030000030000000a000000030000000a",
    "010200007805b6038403080784030000030000000b000000030000000b",
)
_LEDS = (
    "01000000e803b80b080708076400000004006464ffffff0006000000e71313",
    "01000000b80bb80b080708076400000004006464ffffff",
    "010000008813b80b080708076400000004006464ffffff",
)
_LAYERS = (
    "ff",
    "04000000010100000c00020019fe0000000000005361796f446576696365204f3343207631",
    "02000000010100001300140019fe",
    "02010000010100004500140019fe",
    "02020000010100007700140019fe",
    "030000000001060000003c0019fe",
    "030100000001060038003c0019fe",
    "030200000001060070003c0019fe",
)
_EFFECT = "7300ff01050021190000000000000000000000000000000000000000000000000000000000000000ffff000096729672"
_INFO = "04000c090000005500000f0c010203050d0e10111215161718191a1c1d1e1f2021222325262728"


def _rec(text: str, size: int = 56) -> bytes:
    return bytes.fromhex(text).ljust(size, b"\0")


def _analog() -> bytes:
    return struct.pack("<HHHHBBBBHHHHHH", 10000, 0, 10000, 30000, 80, 1, 0, 0,
                       1200, 500, 500, 3950, 300, 400)


class FakePort:
    def __init__(self, report_id: int = p.REPORT_FAST, animate: bool = False):
        self.report_id = report_id
        self.animate = animate
        self.tables = {
            p.CMD_KEY: [_rec(k) for k in _KEYS],
            p.CMD_LED: [_rec(k) for k in _LEDS],
            p.CMD_EFFECT: [_rec(_EFFECT, 48)],
            p.CMD_ANALOG: [_analog() for _ in range(3)],
            p.CMD_SCREEN_MAIN: [_rec(k) for k in _LAYERS] + [bytes(56)] * 8,
            p.CMD_SCREEN_SLEEP: [_rec("ff")] + [bytes(56)] * 15,
        }
        self.flash = {k: list(v) for k, v in self.tables.items()}
        self.framebuffer = bytearray(p.LCD_W * p.LCD_H * 2)
        self.assets = bytes(range(256)) * 32
        self.held: set[int] = set()
        self.replies: deque[bytes] = deque()
        self.seen: list[p.Packet] = []
        self.closed = False

    def write(self, report: bytes) -> None:
        assert len(report) == p.REPORT_SIZE[self.report_id]
        pkt = p.parse(report)
        assert pkt and pkt.report_id == self.report_id, "malformed report"
        self.seen.append(pkt)
        status, payload = self._answer(pkt)
        # The status stream is always mixed in with the replies.
        self.replies.append(bytes((p.REPORT_SLOW, 0, 0, 0, 8, 0, 0xFF, 0, 4, 0, 0, 0)).ljust(64, b"\0"))
        room = p.REPORT_SIZE[self.report_id] - p.HEADER
        while len(payload) > room:
            self._reply(pkt, p.ST_MORE, payload[:room])
            payload = payload[room:]
        self._reply(pkt, status, payload)

    def _reply(self, pkt: p.Packet, status: int, payload: bytes) -> None:
        self.replies.append(p.build(self.report_id, pkt.cmd, pkt.index, b"", 0, pkt.echo)
                            if not payload and not status else self._raw(pkt, status, payload))

    def _raw(self, pkt: p.Packet, status: int, payload: bytes) -> bytes:
        out = bytearray(p.REPORT_SIZE[self.report_id])
        struct.pack_into("<BBHHBB", out, 0, self.report_id, pkt.echo, 0,
                         status << 10 | len(payload) + 4, pkt.cmd, pkt.index)
        out[p.HEADER:p.HEADER + len(payload)] = payload
        struct.pack_into("<H", out, 2, p.checksum(out))
        return bytes(out)

    def _answer(self, pkt: p.Packet) -> tuple[int, bytes]:
        cmd, i, data = pkt.cmd, pkt.index, pkt.payload
        if cmd == p.CMD_INFO:
            return 0, bytes.fromhex(_INFO)
        if cmd == p.CMD_NAME:
            return p.ST_UTF16, "SayoDevice O3C".encode("utf-16-le").ljust(48, b"\0")
        if cmd in self.tables:
            if i >= len(self.tables[cmd]):
                return p.ST_NO_INDEX, b""
            if data:
                assert len(data) == len(self.tables[cmd][i])
                self.tables[cmd][i] = data
            return 0, self.tables[cmd][i]
        if cmd == p.CMD_SAVE:
            assert data == p.SAVE_MAGIC
            self.flash = {k: list(v) for k, v in self.tables.items()}
            return 0, b""
        if cmd == p.CMD_PRESSED:
            return 0, bytes((0x3F & ~sum(1 << k for k in self.held), 0, 0, 0))
        if cmd == p.CMD_TRAVEL:
            t = time.monotonic() if self.animate else 0
            return 0, struct.pack("<3H", *(int(max(0, math.sin(t * 2 + k)) * 3800) for k in range(3)))
        if cmd == p.CMD_FRAMEBUFFER:
            at = struct.unpack("<I", data[:4])[0]
            self.framebuffer[at:at + len(data) - 4] = data[4:]
            return 0, data[:4]
        if cmd == p.CMD_ASSETS:
            at = struct.unpack("<I", data)[0]
            if at >= len(self.assets):
                return p.ST_PAST_END, struct.pack("<I", len(self.assets))
            return 0, data + self.assets[at:at + 1012]
        return 0x3F, b""

    def read(self, timeout: float) -> bytes | None:
        return self.replies.popleft() if self.replies else None

    def read_any(self, timeout: float) -> list[tuple[bool, bytes]]:
        report = self.read(timeout)
        if report is None:
            time.sleep(max(0, timeout))
            return []
        return [(False, report)]

    def close(self) -> None:
        self.closed = True
