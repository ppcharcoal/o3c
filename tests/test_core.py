import json
import struct
from dataclasses import replace
from pathlib import Path

import pytest

from o3c import hid, keys
from o3c import protocol as p
from o3c.device import O3C
from o3c.fake import FakePort

FRAMES = json.loads((Path(__file__).parent / "captured_frames.json").read_text())["frames"]


@pytest.fixture(params=[p.REPORT_FAST, p.REPORT_SLOW])
def dev(request):
    d = O3C(FakePort(request.param))
    d.load()
    return d


def test_real_frames_parse_and_rebuild_identically():
    for _, text in FRAMES:
        raw = bytes.fromhex(text).ljust(1024, b"\0")
        pkt = p.parse(raw)
        assert pkt, text
        if pkt.cmd in p.ALLOWED:
            assert p.build(pkt.report_id, pkt.cmd, pkt.index, pkt.payload, pkt.status, pkt.echo) == raw


def test_save_matches_documented_bytes():
    assert p.build(0x22, p.CMD_SAVE, 0, p.SAVE_MAGIC)[:10] == bytes.fromhex("2212cb8406000d009672")


def test_damaged_and_foreign_reports_are_ignored():
    raw = bytearray(p.build(0x22, p.CMD_INFO))
    raw[20] ^= 1
    assert p.parse(raw) is None
    assert p.parse(b"\x01" + bytes(28)) is None
    assert p.parse(b"") is None


@pytest.mark.parametrize("cmd", [0x05, 0x06, 0x0E, 0x14, 0x03, 0xFF])
def test_dangerous_commands_are_refused(cmd):
    with pytest.raises(p.ProtocolError):
        p.build(0x22, cmd)


def test_asset_storage_cannot_be_written():
    with pytest.raises(p.ProtocolError):
        p.build(0x22, p.CMD_ASSETS, 0, bytes(5))


def test_load(dev):
    assert dev.name == "SayoDevice O3C" and dev.firmware == 0x090C
    assert {g: len(r) for g, r in dev.records.items()} == \
        {"keys": 6, "leds": 3, "effect": 1, "analog": 3, "layers": 16, "sleep": 16}
    assert p.get_binding(dev.records["keys"][3]) == p.Binding(p.MODE_MEDIA, (22, 0, 0, 0))
    assert p.get_effect(dev.records["effect"][0]) == p.Effect((0x73, 0, 0xFF), True, 5, 0, 33, 25)


def test_change_save_undo(dev):
    before = dev.records["keys"][0]
    new = p.set_binding(before, p.Binding(0, (8, 0x28, 0, 0)))
    dev.write("keys", 0, new)
    assert dev.dirty and dev.port.tables[p.CMD_KEY][0] == new
    assert dev.port.flash[p.CMD_KEY][0] == before
    dev.undo()
    assert not dev.dirty and dev.port.tables[p.CMD_KEY][0] == before
    dev.write("keys", 0, new)
    dev.save()
    assert not dev.dirty and dev.port.flash[p.CMD_KEY][0] == new


def test_binding_only_touches_its_own_bytes(dev):
    rec = dev.records["keys"][0]
    new = p.set_binding(rec, p.Binding(3, (12, 0, 0, 0)))
    assert new[:16] == rec[:16] and new[24:] == rec[24:]


def test_calibration_is_never_overwritten(dev):
    current = dev.records["analog"][0]
    foreign = bytes([0xEE] * len(current))
    dev.write("analog", 0, foreign)
    got = dev.port.tables[p.CMD_ANALOG][0]
    assert got[:8] == current[:8] and got[10:12] == current[10:12] and got[12:] == foreign[12:]


def test_feel_is_clamped_to_safe_values(dev):
    rec = dev.records["analog"][0]
    f = p.get_feel(p.set_feel(rec, p.Feel(300, 3000, True, 500, 100)))
    assert f.release < f.trigger and f.rapid_release >= f.rapid_press
    assert not p.get_feel(p.set_feel(rec, replace(f, rapid=False))).rapid


def test_records_round_trip(dev):
    led = p.Led(8, 1, 2, 5, (1, 2, 3))
    assert p.get_led(p.set_led(dev.records["leds"][0], led)) == led
    for rec in dev.records["layers"]:
        assert p.set_layer(rec, p.get_layer(rec)) == rec
    text = p.Layer(p.LAYER_TEXT, -3, 7, (255, 0, 0), "x" * 99)
    got = p.get_layer(p.set_layer(dev.records["layers"][0], text))
    assert (got.x, got.y, got.color, got.text) == (-3, 7, (255, 0, 0), "x" * 35)


def test_backup_restores(dev):
    data = json.loads(json.dumps(dev.snapshot()))
    dev.write("keys", 1, bytes(56))
    dev.apply(O3C.parse_snapshot(data))
    assert not dev.dirty
    for bad in ({}, [], {"device": "SayoDevice O3C", "records": {"keys": ["zz"]}}, "x"):
        with pytest.raises(ValueError):
            O3C.parse_snapshot(bad)


def test_live_readings(dev):
    assert dev.pressed() == set()
    dev.port.held = {1, 4}
    assert dev.pressed() == {1, 4}
    assert len(dev.travel()) == 3


def test_read_assets():
    d = O3C(FakePort())
    assert d.read_assets() == d.port.assets


def test_find_nodes(tmp_path):
    captured = bytes.fromhex("0600ff0901a1018502c00611ff0902a1018521c00612ff0902a1018522c0")
    for i, (hid_id, desc) in enumerate((("0003:00008089:00000009", b"\x05\x01"),
                                        ("0003:00008089:00000009", captured),
                                        ("0003:0000046D:00000009", captured))):
        d = tmp_path / f"hidraw{i}/device"
        d.mkdir(parents=True)
        (d / "uevent").write_text(f"DRIVER=hid-generic\nHID_ID={hid_id}\n")
        (d / "report_descriptor").write_bytes(desc)
    found = hid.nodes(tmp_path)
    assert [n for n, _ in found] == ["/dev/hidraw0", "/dev/hidraw1"]
    assert [hid.report_id_of(d) for _, d in found] == [None, 0x22]
    assert hid.report_id_of(captured[:captured.index(b"\x06\x12\xff")]) == 0x21


def test_pressed_usages():
    nkro = bytearray(30)
    nkro[0] = 1
    nkro[1 + 0x68 // 8] |= 1 << 0x68 % 8
    assert hid.pressed_usages(False, bytes(nkro)) == {0x68}
    assert hid.pressed_usages(True, bytes((0, 0, 0x68, 0x04, 0, 0, 0, 0))) == {0x68, 0x04}
    assert hid.pressed_usages(False, struct.pack("<B3s", 3, b"abc")) is None


def test_key_tables():
    assert keys.EVDEV[30] == 0x04 and keys.EVDEV[11] == 0x27 and keys.EVDEV[2] == 0x1E
    assert keys.EVDEV[28] == 0x28 and keys.EVDEV[103] == 0x52 and keys.EVDEV[183] == 0x68
    assert keys.USAGES[0x59] == "Num 1" and keys.USAGES[0x62] == "Num 0" and keys.USAGES[0x45] == "F12"
    assert keys.shortcut_name(8 | 2, 0x16) == "Shift + Super + S"
