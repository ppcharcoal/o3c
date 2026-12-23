"""The workshop: screen mods from a catalog, downloaded and checked, then used.

The catalog is o3c/workshop.json in the project's repository. The app reads the
newest one online and falls back to the copy it was installed with. Every file
is pinned by SHA-256, so what gets installed is what was reviewed. A mod is
only pictures and framing: it cannot run anything or touch keys.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import shutil
import tempfile
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from PIL import Image

from .config import Screen, data_dir

CATALOG = "https://raw.githubusercontent.com/ppcharcoal/o3c/main/o3c/workshop.json"
HOST = "raw.githubusercontent.com"
STATES = ("idle", "active", "left", "middle", "right")
MAX_FILE = 8 << 20
MAX_SIDE = 2048


class WorkshopError(Exception):
    """A message that can be shown to the user as it is."""


@dataclass(frozen=True)
class File:
    url: str
    sha256: str


@dataclass(frozen=True)
class Mod:
    id: str
    name: str
    author: str
    license: str
    homepage: str
    about: str
    kind: str = "screen"  # or "keypad": built into the firmware
    states: dict[str, tuple[File, ...]] = field(default_factory=dict)  # files are stacked
    fit: str = "fill"
    background: str = "#000000"
    zoom: float = 1.0

    @property
    def reacts(self) -> bool:
        return len(self.states) > 1 or self.kind == "keypad"

    @property
    def folder(self) -> Path:
        text = json.dumps([[s, [f.sha256 for f in files]] for s, files in sorted(self.states.items())])
        return data_dir() / "workshop" / f"{self.id}-{hashlib.sha256(text.encode()).hexdigest()[:12]}"


def _https(url, host: str = "") -> str:
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname or (host and parts.netloc != host):
        raise ValueError(f"address not allowed: {url}")
    return url


def parse_mod(raw: dict) -> Mod:
    """Raises ValueError, KeyError or TypeError if anything is off."""
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", raw["id"]):
        raise ValueError("bad id")
    text = {k: raw[k] for k in ("id", "name", "author", "license", "about")}
    if not all(isinstance(v, str) and v for v in text.values()):
        raise ValueError("empty field")
    homepage = _https(raw["homepage"])
    if raw.get("kind", "screen") == "keypad":
        return Mod(**text, homepage=homepage, kind="keypad")
    states = {}
    for state, files in raw["states"].items():
        if state not in STATES or not 1 <= len(files) <= 8:
            raise ValueError("bad state")
        states[state] = tuple(File(_https(f["url"], HOST), f["sha256"]) for f in files)
        if not all(re.fullmatch(r"[0-9a-f]{64}", f.sha256) for f in states[state]):
            raise ValueError("bad checksum")
    fit, background = raw.get("fit", "fill"), raw.get("background", "#000000")
    if "idle" not in states or fit not in ("fill", "fit") or not re.fullmatch(r"#[0-9a-f]{6}", background):
        raise ValueError("bad picture settings")
    return Mod(**text, homepage=homepage, states=states, fit=fit, background=background,
               zoom=min(4.0, max(0.2, float(raw.get("zoom", 1)))))


def parse_catalog(data: bytes) -> list[Mod]:
    raw = json.loads(data)
    if not isinstance(raw, dict) or raw.get("format") != 1 or not isinstance(raw.get("mods"), list):
        raise ValueError("unknown catalog format")
    mods = []
    for item in raw["mods"]:
        try:
            mods.append(parse_mod(item))
        except (ValueError, KeyError, TypeError, AttributeError):
            continue  # one bad or newer entry must not hide the others
    return mods


def fetch(url: str, limit: int = MAX_FILE) -> bytes:
    request = urllib.request.Request(_https(url, HOST), headers={"User-Agent": "o3c-studio"})
    with urllib.request.urlopen(request, timeout=15) as reply:
        _https(reply.geturl(), HOST)
        data = reply.read(limit + 1)
    if len(data) > limit:
        raise ValueError("file too large")
    return data


def bundled() -> list[Mod]:
    return parse_catalog((Path(__file__).parent / "workshop.json").read_bytes())


def catalog(get=fetch) -> tuple[list[Mod], bool]:
    """(mods, whether they are the newest from online)."""
    try:
        return parse_catalog(get(CATALOG)), True
    except (OSError, ValueError):
        return bundled(), False


def _picture(data: bytes) -> Image.Image:
    im = Image.open(io.BytesIO(data))
    if max(im.size) > MAX_SIDE:
        raise ValueError("picture too large")
    return im


def download(mod: Mod, get=fetch) -> Path:
    """Fetch, check and unpack a mod. Does nothing if it is there already."""
    folder = mod.folder
    if (folder / "idle").exists():
        return folder
    folder.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=".new-", dir=folder.parent))
    try:
        done: dict[File, bytes] = {}
        for state, files in mod.states.items():
            for f in files:
                if f not in done:
                    done[f] = get(f.url)
                    if hashlib.sha256(done[f]).hexdigest() != f.sha256:
                        raise WorkshopError(f"“{mod.name}” was changed by its author and has not been checked again.")
            first = _picture(done[files[0]])
            if len(files) == 1:
                first.load()
                (tmp / state).write_bytes(done[files[0]])
                continue
            base = first.convert("RGBA")
            for f in files[1:]:
                base.alpha_composite(_picture(done[f]).convert("RGBA").crop((0, 0, *base.size)))
            base.save(tmp / state, "PNG")
        shutil.rmtree(folder, ignore_errors=True)
        tmp.rename(folder)
    except OSError as e:  # URLError, UnidentifiedImageError and disk trouble
        raise WorkshopError(f"“{mod.name}” could not be downloaded.") from e
    except (ValueError, SyntaxError, Image.DecompressionBombError) as e:
        raise WorkshopError(f"“{mod.name}” contains a file that cannot be used.") from e
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return folder


def screen_for(mod: Mod) -> Screen:
    """The screen setting for a downloaded mod."""
    def path(state: str) -> str:
        return str(mod.folder / state) if state in mod.states else ""
    return Screen(path=path("idle"), active=path("active"), active_left=path("left"),
                  active_middle=path("middle"), active_right=path("right"), mod=mod.id,
                  fit=mod.fit, background=mod.background, zoom=mod.zoom)
