"""SayoDevice "API v2" wire format, and the records stored on an O3C.

A report is: id, echo, u16 checksum, then one packet:
  u16 (status << 10 | length), command, index, payload
`length` counts from its own first byte, so it is the payload size + 4.
All integers are little-endian. Byte offsets were taken from USB captures; see
docs/PROTOCOL.md. Records are always edited in place, so bytes this program
does not understand go back to the keypad unchanged.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

VID, PID = 0x8089, 0x0009
REPORT_FAST, REPORT_SLOW = 0x22, 0x21  # 1024-byte reports (8 kHz mode) / 64-byte
REPORT_SIZE = {REPORT_FAST: 1024, REPORT_SLOW: 64}
HEADER = 8

CMD_INFO, CMD_NAME, CMD_SYSTEM = 0x00, 0x01, 0x02
CMD_SAVE = 0x0D
CMD_KEY, CMD_LED = 0x10, 0x11
CMD_TRAVEL, CMD_ANALOG = 0x15, 0x1C
CMD_PRESSED = 0x1E
CMD_ASSETS = 0x20
CMD_SCREEN_MAIN, CMD_SCREEN_SLEEP = 0x22, 0x23
CMD_FRAMEBUFFER = 0x25
CMD_EFFECT = 0x26
CMD_STREAM = 0x3E

# Reboot, bootloader, factory reset, lock and calibration commands exist too.
# Anything outside this set is refused before it reaches the USB port.
ALLOWED = frozenset({
    CMD_INFO, CMD_NAME, CMD_SYSTEM, CMD_SAVE, CMD_KEY, CMD_LED, CMD_TRAVEL, CMD_ANALOG,
    CMD_PRESSED, CMD_ASSETS, CMD_SCREEN_MAIN, CMD_SCREEN_SLEEP, CMD_FRAMEBUFFER, CMD_EFFECT, CMD_STREAM,
})

ST_OK, ST_MORE, ST_GBK, ST_UTF16 = 0, 1, 2, 3
ST_NO_INDEX, ST_PAST_END = 0x10, 0x11
SAVE_MAGIC = bytes((0x96, 0x72))

LCD_W, LCD_H = 160, 80


class ProtocolError(Exception):
    pass


def checksum(report: bytes) -> int:
    """Sum of all 16-bit words, leaving out the checksum field itself."""
    padded = bytes(report) + b"\0" * (len(report) & 1)
    words = struct.unpack(f"<{len(padded) // 2}H", padded)
    return (sum(words) - words[1]) & 0xFFFF


def build(report_id: int, cmd: int, index: int = 0, payload: bytes = b"",
          status: int = 0, echo: int = 0x12) -> bytes:
    if cmd not in ALLOWED:
        raise ProtocolError(f"command 0x{cmd:02x} is not allowed")
    if cmd == CMD_ASSETS and len(payload) > 4:
        raise ProtocolError("writing to asset storage is not supported")
    size = REPORT_SIZE[report_id]
    if HEADER + len(payload) > size:
        raise ProtocolError("payload does not fit in one report")
    out = bytearray(size)
    struct.pack_into("<BBHHBB", out, 0, report_id, echo, 0,
                     status << 10 | len(payload) + 4, cmd, index)
    out[HEADER:HEADER + len(payload)] = payload
    struct.pack_into("<H", out, 2, checksum(out))
    return bytes(out)


@dataclass(frozen=True)
class Packet:
    report_id: int
    echo: int
    status: int
    cmd: int
    index: int
    payload: bytes


def parse(report: bytes) -> Packet | None:
    """Decode a report, or None if it is something else (key presses, noise)."""
    if len(report) < HEADER or report[0] not in REPORT_SIZE:
        return None
    rid, echo, crc, word, cmd, index = struct.unpack_from("<BBHHBB", report)
    length = word & 0x3FF
    if length < 4 or 4 + length > len(report):
        return None
    # The unsolicited status stream (echo 0) does not always carry a checksum.
    if echo and checksum(report) != crc:
        return None
    return Packet(rid, echo, word >> 10, cmd, index, bytes(report[HEADER:4 + length]))


def stream_reports(frame: bytes, report_id: int) -> list[bytes]:
    """Reports that put one RGB565 frame on the screen."""
    if len(frame) != LCD_W * LCD_H * 2:
        raise ProtocolError("a frame must be 160x80 RGB565")
    chunk = REPORT_SIZE[report_id] - HEADER - 4
    out = [build(report_id, CMD_STREAM, 0, b"\0\0\0\0\1", echo=0x04)]
    for at in range(0, len(frame), chunk):
        out.append(build(report_id, CMD_FRAMEBUFFER, 0,
                         struct.pack("<I", at) + frame[at:at + chunk], echo=0x04))
    return out


# -- records ----------------------------------------------------------------

def u16(rec: bytes, at: int) -> int:
    return rec[at] | rec[at + 1] << 8


def put16(rec: bytearray, at: int, value: int) -> None:
    struct.pack_into("<H", rec, at, value & 0xFFFF)


def rgb565(r: int, g: int, b: int) -> int:
    return (r >> 3) << 11 | (g >> 2) << 5 | b >> 3


def from565(v: int) -> tuple[int, int, int]:
    r, g, b = v >> 11 & 31, v >> 5 & 63, v & 31
    return (r << 3 | r >> 2, g << 2 | g >> 4, b << 3 | b >> 2)


# Key record: 16 bytes of geometry, then 8 bytes per Fn layer.
KEY_AT = 16
MODE_KEYBOARD, MODE_KEYBOARD3, MODE_MOUSE, MODE_MEDIA = 0, 1, 2, 3
INPUTS = ("Left key", "Middle key", "Right key", "Knob press", "Knob turn left", "Knob turn right")


@dataclass(frozen=True)
class Binding:
    mode: int
    values: tuple[int, int, int, int]


def get_binding(rec: bytes) -> Binding:
    return Binding(rec[KEY_AT], tuple(rec[KEY_AT + 4:KEY_AT + 8]))


def set_binding(rec: bytes, b: Binding) -> bytes:
    out = bytearray(rec)
    out[KEY_AT:KEY_AT + 8] = bytes((b.mode, 0, 0, 0, *b.values))
    return bytes(out)


# LED record: 16 bytes of geometry, then 8 bytes per Fn layer:
# mode | colour source << 4 | speed << 6, event, on time, off time, r, g, b, table
LED_AT = 16
LED_MODES = {0: "Steady", 2: "Breathing", 4: "Colour fade", 6: "Colour switch", 8: "Blink",
             3: "Breathe once", 5: "Fade once", 7: "Switch once", 9: "Blink once",
             14: "Fade out", 15: "Fade in", 1: "Lock indicator"}
LED_SOURCES = ("One colour", "Colour table in order", "Colour table at random", "Random colour")
LED_SPEEDS = ("8x", "4x", "2x", "1x")  # as the vendor labels them
LED_EVENTS = {0: "Always", 1: "On while pressed", 2: "Off while pressed",
              3: "Fade out while pressed", 4: "Fade in while pressed",
              5: "Run on press", 6: "Run on release"}


@dataclass(frozen=True)
class Led:
    mode: int
    source: int
    speed: int  # index into LED_SPEEDS
    event: int
    color: tuple[int, int, int]


def get_led(rec: bytes) -> Led:
    first = rec[LED_AT]
    return Led(first & 15, first >> 4 & 3, first >> 6, rec[LED_AT + 1],
               tuple(rec[LED_AT + 4:LED_AT + 7]))


def set_led(rec: bytes, led: Led) -> bytes:
    out = bytearray(rec)
    out[LED_AT] = led.mode & 15 | (led.source & 3) << 4 | (led.speed & 3) << 6
    out[LED_AT + 1] = led.event
    out[LED_AT + 4:LED_AT + 7] = bytes(led.color)
    return bytes(out)


# Whole-pad effect: r, g, b, enabled, mode, style, speed, brightness, ...
EFFECT_STYLES = (9, 10, 13, 3, 6, 4)  # styles per mode


@dataclass(frozen=True)
class Effect:
    color: tuple[int, int, int]
    enabled: bool
    mode: int
    style: int
    speed: int
    brightness: int


def get_effect(rec: bytes) -> Effect:
    return Effect(tuple(rec[:3]), bool(rec[3]), rec[4], rec[5], rec[6], rec[7])


def set_effect(rec: bytes, e: Effect) -> bytes:
    out = bytearray(rec)
    out[:8] = bytes((*e.color, int(e.enabled), e.mode, e.style, e.speed, e.brightness))
    return bytes(out)


# Analog record. Bytes 0-7 and 10-11 are live readings and calibration.
@dataclass(frozen=True)
class Feel:
    trigger: int  # all distances in micrometres
    release: int
    rapid: bool
    rapid_press: int
    rapid_release: int
    travel: int = 4000


def get_feel(rec: bytes) -> Feel:
    return Feel(u16(rec, 12), u16(rec, 14), rec[9] != 0, u16(rec, 20), u16(rec, 22), rec[8] * 50)


def set_feel(rec: bytes, f: Feel) -> bytes:
    out = bytearray(rec)
    travel = rec[8] * 50 or 4000
    trigger = max(200, min(f.trigger, travel - 100))
    release = max(100, min(f.release, trigger - 100))
    press = max(50, min(f.rapid_press, travel))
    out[9] = (rec[9] or 1) if f.rapid else 0  # keep the stability level if there is one
    put16(out, 12, trigger)
    put16(out, 14, release)
    put16(out, 20, press)
    put16(out, 22, max(press, min(f.rapid_release, travel)))
    return bytes(out)


def keep_calibration(saved: bytes, current: bytes) -> bytes:
    """`saved` settings with the live and calibration bytes of `current`."""
    out = bytearray(saved)
    out[:8] = current[:8]
    out[10:12] = current[10:12]
    return bytes(out)


def held_inputs(payload: bytes) -> set[int]:
    """Inputs held down in a CMD_PRESSED reply, which has one active-low bit each."""
    return {i for i in range(6) if payload and not payload[0] >> i & 1}


# Screen layer: type, event key, event, fn mask, info[4], x, y, colour,
# background, reserved[4], text[36]
LAYER_NONE, LAYER_BOX, LAYER_WIDGET, LAYER_COUNTER, LAYER_TEXT = 0, 1, 2, 3, 4
LAYER_ICON, LAYER_IMAGE, LAYER_CLEAR = 6, 7, 0xFF
LAYER_TYPES = {LAYER_NONE: "Empty", LAYER_CLEAR: "Background colour", LAYER_BOX: "Coloured box",
               LAYER_TEXT: "Text", LAYER_COUNTER: "Key press counter", LAYER_WIDGET: "Live widget",
               LAYER_ICON: "Built-in picture"}
WIDGETS = {1: "Key pressure (vertical)", 2: "Key pressure (horizontal)", 3: "Keypad CPU load",
           4: "Bongo cat", 5: "Pressed keys", 6: "Clock speed"}
# The captured factory record for "key pressure" stores 1 in the byte after the
# index, and 0-2 in the event-key byte to say which key it follows.
TEXT_AT, TEXT_MAX = 20, 35


@dataclass(frozen=True)
class Layer:
    type: int
    x: int = 0
    y: int = 0
    color: tuple[int, int, int] = (255, 255, 255)
    text: str = ""
    item: int = 0  # widget or picture number
    key: int = 0
    w: int = 40
    h: int = 20


def get_layer(rec: bytes) -> Layer:
    kind = rec[0]
    text = bytes(rec[TEXT_AT:]).split(b"\0")[0].decode("ascii", "replace") if kind == LAYER_TEXT else ""
    x, y = struct.unpack_from("<hh", rec, 8)
    return Layer(kind, x, y, from565(u16(rec, 12)), text,
                 rec[4] if kind in (LAYER_WIDGET, LAYER_ICON, LAYER_IMAGE) else 0, rec[1],
                 u16(rec, 4) if kind == LAYER_BOX else 40, u16(rec, 6) if kind == LAYER_BOX else 20)


def set_layer(rec: bytes, layer: Layer) -> bytes:
    if layer.type == LAYER_NONE:
        return bytes(len(rec))
    same = rec[0] == layer.type
    out = bytearray(rec if same else bytes(len(rec)))
    out[0] = layer.type
    if layer.type == LAYER_BOX:
        put16(out, 4, layer.w)
        put16(out, 6, layer.h)
    elif layer.type in (LAYER_WIDGET, LAYER_ICON):
        out[4] = layer.item
        if not same:
            out[5] = 1
    elif not same and layer.type == LAYER_TEXT:
        out[5] = 1
    elif not same and layer.type == LAYER_COUNTER:
        out[5], out[6] = 1, 6  # six digits
    if layer.type in (LAYER_WIDGET, LAYER_COUNTER):
        out[1] = layer.key
    struct.pack_into("<hh", out, 8, layer.x, layer.y)
    put16(out, 12, rgb565(*layer.color))
    if layer.type == LAYER_TEXT:
        text = layer.text.encode("ascii", "replace")[:TEXT_MAX]
        out[TEXT_AT:] = text.ljust(len(out) - TEXT_AT, b"\0")
    return bytes(out)


def bongo_cat_layers(records: list[bytes]) -> list[bytes]:
    """A whole screen with only the firmware's own bongo cat on it."""
    out = [bytes(len(r)) for r in records]
    if len(out) >= 2:
        out[0] = set_layer(out[0], Layer(LAYER_CLEAR, color=(0, 0, 0)))
        out[1] = set_layer(out[1], Layer(LAYER_WIDGET, item=4))
    return out
