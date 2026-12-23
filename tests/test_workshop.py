import hashlib
import io
import json

import pytest
from PIL import Image

from o3c import config, media, service, workshop
from o3c import protocol as p
from o3c.config import Config, Screen
from o3c.device import O3C
from o3c.fake import FakePort


def png(color, size=(160, 80)) -> bytes:
    out = io.BytesIO()
    Image.new("RGBA", size, color).save(out, "PNG")
    return out.getvalue()


def entry(url: str, data: bytes) -> dict:
    return {"url": f"https://{workshop.HOST}/{url}", "sha256": hashlib.sha256(data).hexdigest()}


FILES = {"idle": png("#0000ff"), "left": png("#ff0000"), "paw": png((0, 255, 0, 255))}
RAW = {"id": "test", "name": "Test", "author": "me", "license": "MIT", "about": "x",
       "homepage": "https://example.org", "states": {
           "idle": [entry("idle", FILES["idle"])], "left": [entry("left", FILES["left"])],
           "right": [entry("idle", FILES["idle"]), entry("paw", FILES["paw"])]}}


def get(url):
    return FILES[url.rsplit("/", 1)[1]]


def test_shipped_catalog_is_valid():
    mods = workshop.bundled()
    raw = json.loads((workshop.Path(workshop.__file__).parent / "workshop.json").read_text())
    assert len(mods) == len(raw["mods"]) == len({m.id for m in mods}) >= 9


def test_install_and_react():
    mod = workshop.parse_mod(RAW)
    workshop.download(mod, get)
    workshop.download(mod, None)  # second time needs no network
    player = media.Player(workshop.screen_for(mod))

    def color(*held):
        player.hold(set(held))
        return player.next()[0].getpixel((80, 40))
    assert color() == (0, 0, 255) and color(0) == (255, 0, 0) and color(2) == (0, 255, 0)
    # no middle picture: the paws take turns
    assert [color(1), color(), color(1), color(), color(3)] == \
        [(255, 0, 0), (0, 0, 255), (0, 255, 0), (0, 0, 255), (255, 0, 0)]


def test_changed_file_is_refused(home):
    mod = workshop.parse_mod(RAW)
    with pytest.raises(workshop.WorkshopError, match="changed"):
        workshop.download(mod, lambda url: png("#123456"))
    assert not mod.folder.exists() and not list(mod.folder.parent.iterdir())


def test_broken_downloads_give_a_message():
    def offline(url):
        raise OSError("no network")
    with pytest.raises(workshop.WorkshopError, match="downloaded"):
        workshop.download(workshop.parse_mod(RAW), offline)
    junk = b"not a picture"
    mod = workshop.parse_mod(RAW | {"states": {"idle": [entry("x", junk)]}})
    with pytest.raises(workshop.WorkshopError):
        workshop.download(mod, lambda url: junk)
    mods, online = workshop.catalog(offline)
    assert mods and not online


@pytest.mark.parametrize("change", [
    {"id": "../evil"}, {"id": 5}, {"name": ""}, {"homepage": "file:///etc/passwd"}, {"states": {}},
    {"states": {"../x": RAW["states"]["idle"]}}, {"background": "red; }"},
    {"states": {"idle": [{"url": "http://raw.githubusercontent.com/x", "sha256": "0" * 64}]}},
    {"states": {"idle": [{"url": "https://evil.example/x", "sha256": "0" * 64}]}},
    {"states": {"idle": [{"url": "https://raw.githubusercontent.com@evil.example/x", "sha256": "0" * 64}]}},
])
def test_bad_entries_are_skipped(change):
    with pytest.raises((ValueError, KeyError, TypeError)):
        workshop.parse_mod(RAW | change)
    data = json.dumps({"format": 1, "mods": [RAW | change, RAW, None]}).encode()
    assert [m.id for m in workshop.parse_catalog(data)] == ["test"]


@pytest.mark.parametrize("rid", [0x22, 0x21])
def test_service_reacts_to_the_keypad(tmp_path, rid):
    for name in ("idle", "left"):
        (tmp_path / name).write_bytes(FILES[name])
    config.save(Config(Screen(path=str(tmp_path / "idle"), active=str(tmp_path / "left")), True))
    port = FakePort(rid)
    s = service.Service(open_port=lambda: port, run=None)

    def shows(value: int, tries: int = 30) -> bool:
        for _ in range(tries):
            s.step()
            if port.framebuffer[:2] == value.to_bytes(2, "little"):
                return True
        return False
    assert shows(0x001F)
    port.held = {1}
    assert shows(0xF800)
    port.held = set()
    assert shows(0x001F)


def test_service_does_not_poll_without_need(tmp_path):
    config.save(Config(Screen(source="clock"), True))
    port = FakePort()
    s = service.Service(open_port=lambda: port, run=None)
    for _ in range(3):
        s.step()
    assert not any(pkt.cmd == p.CMD_PRESSED for pkt in port.seen)


def test_built_in_bongo_cat_on_both_screens():
    dev = O3C(FakePort())
    dev.load()
    for group in ("layers", "sleep"):
        dev.apply({group: p.bongo_cat_layers(dev.records[group])})
        kinds = [p.get_layer(r).type for r in dev.records[group]]
        assert kinds == [p.LAYER_CLEAR, p.LAYER_WIDGET] + [0] * 14
        assert p.get_layer(dev.records[group][1]).item == 4
    dev.undo()
    assert not dev.dirty and p.get_layer(dev.port.tables[p.CMD_SCREEN_MAIN][1]).type == p.LAYER_TEXT
