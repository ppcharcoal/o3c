import shutil
import subprocess
from dataclasses import replace

import numpy as np
import pytest
from PIL import Image

from o3c import config, media, service
from o3c.config import Config, Screen
from o3c.fake import FakePort


@pytest.fixture
def gif(tmp_path):
    path = tmp_path / "a.gif"
    frames = [Image.new("RGB", (80, 80), c) for c in ("#ff0000", "#0000ff")]
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=[50, 200], loop=0)
    return str(path)


def pixel(data: bytes, x: int, y: int) -> int:
    return int(np.frombuffer(data, "<u2").reshape(80, 160)[y, x])


def test_rgb565():
    img = Image.new("RGB", (160, 80), "#ff0000")
    img.putpixel((1, 0), (0, 255, 0))
    data = media.to_rgb565(img)
    assert (len(data), pixel(data, 0, 0), pixel(data, 1, 0)) == (25600, 0xF800, 0x07E0)


def test_gif_timing_and_loop(gif):
    player = media.Player(Screen(path=gif))
    got = [player.next() for _ in range(3)]
    assert [round(s, 3) for _, s in got] == [0.05, 0.2, 0.05]
    assert got[0][0].getpixel((80, 40))[0] > 250 and got[1][0].getpixel((80, 40))[2] > 250
    fast = media.Player(Screen(path=gif, speed=200))
    assert fast.next()[1] == pytest.approx(0.025)


def test_fit_and_position(gif):
    def at(x, **kw):
        return media.Player(Screen(path=gif, background="#00ff00", **kw)).next()[0].getpixel((x, 40))
    assert at(5) == (255, 0, 0)
    assert at(5, fit="fit") == (0, 255, 0) and at(80, fit="fit") == (255, 0, 0)
    assert at(155, fit="fit", dx=0.25) == (255, 0, 0)
    assert at(80, dx=2.0) == (0, 255, 0)  # moved right off the screen
    for kw in ({"zoom": 4.0}, {"zoom": 0.2}, {"rotate": 90}, {"fit": "stretch", "zoom": 0.3, "dy": -0.4}):
        assert media.Player(Screen(path=gif, caption="Zażółć", **kw)).next()[0].size == (160, 80)


def test_wide_picture_keeps_shape(tmp_path):
    path = tmp_path / "wide.png"
    Image.new("RGBA", (3000, 100), (255, 0, 0, 128)).save(path)
    img = media.Player(Screen(path=str(path), fit="fit")).next()[0]
    assert img.getpixel((80, 5)) == (0, 0, 0) and 120 < img.getpixel((80, 40))[0] < 136


@pytest.mark.parametrize("name", list(media.BUILT_IN))
def test_built_in(name):
    player = media.Player(Screen(source=name))
    for _ in range(120):
        img, seconds = player.next()
        assert img.size == (160, 80) and seconds > 0


def test_unreadable_files_give_a_message(tmp_path):
    bad = tmp_path / "x.png"
    bad.write_text("not a picture")
    for path in (str(bad), str(tmp_path / "gone.gif"), str(tmp_path / "gone.mp4")):
        with pytest.raises(media.MediaError):
            media.Player(Screen(path=path))


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="no ffmpeg")
def test_video_loops(tmp_path):
    path = tmp_path / "-odd name.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=red:s=640x360:d=0.4:r=25",
                    "-pix_fmt", "yuv420p", "file:" + str(path)], check=True)
    player = media.Player(Screen(path=str(path)))
    try:
        for _ in range(30):  # three times its length
            img, _s = player.next()
        assert img.getpixel((80, 40))[0] > 230
    finally:
        player.close()


def test_config_round_trip_and_bad_files():
    cfg = Config(Screen(source="clock", zoom=2.0, caption="hej"), True, {"0": "kitty"})
    config.save(cfg)
    assert config.load() == cfg
    for text in ("", "[]", '{"screen": 3, "commands": [1]}', '{"screen": {"zoom": "x", "path": 5}}'):
        config.config_file().write_text(text)
        assert config.load() == Config()


def make_service(port, ran):
    return service.Service(open_port=lambda: port, run=ran.append)


def test_service_draws_the_picture(gif):
    config.save(Config(Screen(path=gif), True))
    port = FakePort()
    make_service(port, []).step()
    assert pixel(bytes(port.framebuffer), 0, 0) == 0xF800
    assert pixel(bytes(port.framebuffer), 159, 79) == 0xF800


def test_service_slow_mode_draws_the_same(gif):
    config.save(Config(Screen(path=gif), True))
    port = FakePort(0x21)
    make_service(port, []).step()
    assert pixel(bytes(port.framebuffer), 159, 79) == 0xF800


def test_service_runs_command_once_per_press():
    config.save(Config(commands={"2": "kitty"}))
    ran = []
    s = make_service(FakePort(), ran)
    s.reload()
    down, up = bytes((0, 0, 0x6A, 0, 0, 0, 0, 0)), bytes(8)
    for report in (down, down, up, down):
        s.handle(True, report)
    s.handle(False, bytes(64))
    assert ran == ["kitty", "kitty"]


def test_service_follows_config_changes(gif):
    cfg = Config(Screen(path=gif), True)
    config.save(cfg)
    s = make_service(FakePort(), [])
    s.reload()
    first = s.player
    s.stamp = -1
    s.reload()
    assert s.player is first  # unrelated save: animation is not restarted
    config.save(replace(cfg, screen_on=False))
    s.stamp = -1
    s.reload()
    assert s.player is None


def test_sync_switches_the_unit(monkeypatch):
    calls = []
    monkeypatch.setattr(service, "_systemctl", lambda *a: calls.append(a[0]))
    service.sync(Config(Screen(source="clock"), True))
    service.sync(Config(commands={"1": "x"}))
    service.sync(Config(Screen(source="clock"), False))
    assert calls == ["enable", "enable", "disable"]


def test_service_restarts_once_after_an_update(monkeypatch):
    calls = []
    monkeypatch.setattr(service, "_systemctl", lambda *a: calls.append(a[0]))
    service.refresh_after_update()
    service.refresh_after_update()
    assert calls == ["daemon-reload", "try-restart"]
