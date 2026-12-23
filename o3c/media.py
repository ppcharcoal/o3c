"""Turn a picture, GIF, video or built-in animation into 160x80 frames."""

from __future__ import annotations

import colorsys
import math
import random
import shutil
import subprocess
import time
from dataclasses import replace
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFont, ImageOps, UnidentifiedImageError

from .config import Screen
from .protocol import LCD_H, LCD_W

SIZE = (LCD_W, LCD_H)
VIDEO_TYPES = {".mp4", ".mkv", ".webm", ".mov", ".avi", ".m4v", ".mpg", ".mpeg", ".ogv", ".ts"}
IMAGE_TYPES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".apng", ".tif", ".tiff", ".avif", ".ico"}
MAX_FRAMES = 900
VIDEO_FPS = 25


class MediaError(Exception):
    """A message that can be shown to the user as it is."""


def to_rgb565(img: Image.Image) -> bytes:
    a = np.asarray(img.convert("RGB"), dtype=np.uint16)
    return ((a[..., 0] >> 3) << 11 | (a[..., 1] >> 2) << 5 | a[..., 2] >> 3).astype("<u2").tobytes()


@lru_cache(maxsize=16)
def font(size: int):
    """The desktop's own sans font, so accented letters work."""
    try:
        path = subprocess.run(["fc-match", "-f", "%{file}", "sans:bold"], capture_output=True,
                              text=True, timeout=5).stdout
        return ImageFont.truetype(path, size)
    except (OSError, subprocess.SubprocessError):
        return ImageFont.load_default(size)


# -- sources: next() gives (picture, seconds to show it) ----------------------

class Pictures:
    """A still picture or an animated GIF / WebP / APNG."""

    def __init__(self, path: str, background: str):
        self.frames: list[tuple[Image.Image, float]] = []
        try:
            with Image.open(path) as im:
                for i in range(min(getattr(im, "n_frames", 1), MAX_FRAMES)):
                    im.seek(i)
                    ms = im.info.get("duration", 100) or 100  # browsers treat 0 as 100 ms
                    frame = im.convert("RGBA")
                    if i == 0:
                        frame = ImageOps.exif_transpose(im).convert("RGBA")
                    frame.thumbnail((640, 640))
                    flat = Image.new("RGB", frame.size, background)
                    flat.paste(frame, mask=frame.getchannel("A"))
                    self.frames.append((flat, max(20, ms) / 1000))
        except FileNotFoundError as e:
            raise MediaError("That file no longer exists. Choose it again.") from e
        except (UnidentifiedImageError, OSError, ValueError, SyntaxError,
                Image.DecompressionBombError) as e:
            raise MediaError("This picture could not be opened.") from e
        self.still = len(self.frames) == 1
        self.at = -1

    def next(self):
        self.at = (self.at + 1) % len(self.frames)
        return self.frames[self.at]

    def close(self):
        pass


class Video:
    still = False

    def __init__(self, path: str):
        if not Path(path).is_file():
            raise MediaError("That file no longer exists. Choose it again.")
        if not shutil.which("ffmpeg"):
            raise MediaError("Install ffmpeg to use videos.")
        # Scaled to at most 480 px; PIL does the exact framing later.
        self.size = self._probe(path)
        self.proc = subprocess.Popen(
            ["ffmpeg", "-v", "error", "-nostdin", "-stream_loop", "-1", "-i", self._url(path), "-an",
             "-vf", f"fps={VIDEO_FPS},scale={self.size[0]}:{self.size[1]}",
             "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)

    @staticmethod
    def _url(path: str) -> str:
        return "file:" + str(Path(path).absolute())  # never read as a protocol or an option

    def _probe(self, path: str) -> tuple[int, int]:
        # Decoding one frame gives the size after rotation, unlike the stream header.
        try:
            out = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", self._url(path),
                                  "-frames:v", "1", "-f", "image2pipe", "-c:v", "ppm", "-"],
                                 capture_output=True, timeout=20).stdout
            w, h = (int(x) for x in out[:32].split()[1:3])
        except (ValueError, OSError, subprocess.SubprocessError) as e:
            raise MediaError("This video could not be opened.") from e
        k = min(1, 480 / max(w, h))
        return max(2, round(w * k)), max(2, round(h * k))

    def next(self):
        need = self.size[0] * self.size[1] * 3
        data = self.proc.stdout.read(need)
        if len(data) < need:
            raise MediaError("The video stopped unexpectedly.")
        return Image.frombytes("RGB", self.size, data), 1 / VIDEO_FPS

    def close(self):
        self.proc.kill()
        self.proc.stdout.close()
        self.proc.wait()


class Clock:
    still = False

    def next(self):
        now = time.localtime()
        img = Image.new("RGB", SIZE, "#0b0d12")
        d = ImageDraw.Draw(img)
        d.text((LCD_W / 2, 34), time.strftime("%H:%M", now), font=font(46), fill="#ffffff", anchor="mm")
        d.text((LCD_W / 2, 68), time.strftime("%a %d %b", now), font=font(13), fill="#ffb454", anchor="mm")
        d.rectangle((0, LCD_H - 2, round(LCD_W * now.tm_sec / 59), LCD_H), fill="#ffb454")
        return img, 1 - time.time() % 1

    def close(self):
        pass


class Rainbow:
    still = False

    def __init__(self):
        x, y = np.meshgrid(np.arange(LCD_W), np.arange(LCD_H))
        self.x, self.y, self.t = x / 40, y / 25, 0.0
        self.palette = np.array([[int(c * 255) for c in colorsys.hsv_to_rgb(i / 256, 0.85, 1)]
                                 for i in range(256)], dtype=np.uint8)

    def next(self):
        self.t += 0.06
        v = np.sin(self.x + self.t) + np.sin(self.y - self.t * 0.8) + np.sin((self.x + self.y) * 0.7 + self.t)
        index = ((v + 3) / 6 * 255 + self.t * 20).astype(int) % 256
        return Image.fromarray(self.palette[index]), 1 / 30

    def close(self):
        pass


class Stars:
    still = False

    def __init__(self):
        self.stars = [self._new(random.random()) for _ in range(110)]

    @staticmethod
    def _new(z: float = 1.0):
        return [random.uniform(-1, 1), random.uniform(-1, 1), max(z, 0.05)]

    def next(self):
        img = Image.new("RGB", SIZE)
        d = ImageDraw.Draw(img)
        for s in self.stars:
            old = s[2]
            s[2] -= 0.012
            x, y = (LCD_W / 2 + s[0] / s[2] * 40, LCD_H / 2 + s[1] / s[2] * 40) if s[2] > 0.02 else (-1, -1)
            if not (0 <= x < LCD_W and 0 <= y < LCD_H):
                s[:] = self._new()
                continue
            light = int(255 * min(1, 1.15 - s[2]))
            d.line((LCD_W / 2 + s[0] / old * 40, LCD_H / 2 + s[1] / old * 40, x, y),
                   fill=(light, light, min(255, light + 40)), width=2 if s[2] < 0.3 else 1)
        return img, 1 / 30

    def close(self):
        pass


BUILT_IN = {"clock": Clock, "rainbow": Rainbow, "stars": Stars}


def open_source(cfg: Screen):
    if cfg.source in BUILT_IN:
        return BUILT_IN[cfg.source]()
    if Path(cfg.path).suffix.lower() in VIDEO_TYPES:
        return Video(cfg.path)
    return Pictures(cfg.path, cfg.background)


# -- framing ------------------------------------------------------------------

def compose(img: Image.Image, cfg: Screen) -> Image.Image:
    """Apply rotation, fit, zoom, position, brightness and caption."""
    if cfg.rotate % 360:
        img = img.rotate(-cfg.rotate, expand=True)
    if cfg.fit == "stretch":
        w, h = SIZE
    else:
        ratios = LCD_W / img.width, LCD_H / img.height
        k = max(ratios) if cfg.fit == "fill" else min(ratios)
        w, h = img.width * k, img.height * k
    zoom = min(max(cfg.zoom, 0.1), 10)
    w, h = w * zoom, h * zoom
    left = (LCD_W - w) / 2 + cfg.dx * LCD_W
    top = (LCD_H - h) / 2 + cfg.dy * LCD_H
    if img.size == SIZE and (w, h, left, top) == (LCD_W, LCD_H, 0, 0):
        out = img.copy()
    else:
        # Sample only what is visible, so a big zoom stays cheap.
        sx, sy = img.width / w, img.height / h
        x0, y0, x1, y1 = max(0, left), max(0, top), min(LCD_W, left + w), min(LCD_H, top + h)
        out = Image.new("RGB", SIZE, cfg.background)
        box = round(x0), round(y0), round(x1), round(y1)
        if box[2] > box[0] and box[3] > box[1]:
            region = ((x0 - left) * sx, (y0 - top) * sy,
                      min(img.width, (x1 - left) * sx), min(img.height, (y1 - top) * sy))
            part = img.resize((box[2] - box[0], box[3] - box[1]), Image.Resampling.BILINEAR,
                              box=region, reducing_gap=2)
            out.paste(part, box[:2])
    if cfg.brightness != 100:
        out = ImageEnhance.Brightness(out).enhance(cfg.brightness / 100)
    if cfg.caption:
        y = {"top": 4, "middle": LCD_H / 2, "bottom": LCD_H - 4}.get(cfg.caption_place, LCD_H - 4)
        anchor = {"top": "ma", "middle": "mm"}.get(cfg.caption_place, "md")
        ImageDraw.Draw(out).text((LCD_W / 2, y), cfg.caption, font=font(max(6, cfg.caption_size)),
                                 fill=cfg.caption_color, anchor=anchor, stroke_width=1, stroke_fill="#000000")
    return out


class Player:
    """Endless finished frames for a Screen setting.

    `hold()` tells it which inputs are down, to switch between the idle picture
    and the active ones. The middle key uses both paws if there is a picture
    for that, and otherwise takes turns between left and right.
    """

    def __init__(self, cfg: Screen):
        self.cfg = cfg
        self.state = "idle"
        self.turn = False
        self.held: set[int] = set()
        self.sources = {"idle": open_source(cfg)}
        try:
            for state in ("active", "left", "middle", "right"):
                path = getattr(cfg, "active" if state == "active" else f"active_{state}")
                if path:
                    self.sources[state] = open_source(replace(cfg, source="file", path=path))
        except MediaError:
            self.close()
            raise

    @property
    def source(self):
        return self.sources[self.state]

    @property
    def still(self) -> bool:
        return self.source.still

    @property
    def reacts(self) -> bool:
        return len(self.sources) > 1

    def _pick(self, held: set[int]) -> str:
        if not held or not self.reacts:
            return "idle"
        left, right = 0 in held, 2 in held
        both = left == right  # the middle key, the knob, or left and right together
        side = "middle" if both else "left" if left else "right"
        if side in self.sources:
            return side
        if "active" in self.sources:
            return "active"
        if both:
            self.turn = not self.turn
            for name in ("left", "right") if self.turn else ("right", "left"):
                if name in self.sources:
                    return name
        return "idle"

    def hold(self, held: set[int]) -> bool:
        """Returns whether the picture changed."""
        if held == self.held:
            return False
        self.held = set(held)
        state = self._pick(held)
        if state == self.state:
            return False
        self.state = state
        if isinstance(self.source, Pictures):
            self.source.at = -1  # an active animation starts from its first frame
        return True

    def next(self) -> tuple[Image.Image, float]:
        img, seconds = self.source.next()
        if self.source.__class__ is not Clock:
            seconds /= max(0.1, self.cfg.speed / 100)
        try:
            return compose(img, self.cfg), max(seconds, 1 / 60) if math.isfinite(seconds) else 0.1
        except ValueError as e:  # a colour typed by hand in the config file
            raise MediaError(f"Bad screen setting: {e}") from e

    def close(self) -> None:
        for source in self.sources.values():
            source.close()
