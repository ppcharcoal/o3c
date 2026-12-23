"""Settings shared by the window and the background service."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path


def _dir(var: str, default: str) -> Path:
    return Path(os.environ.get(var) or Path.home() / default) / "o3c"


def config_file() -> Path:
    return _dir("XDG_CONFIG_HOME", ".config") / "config.json"


def data_dir() -> Path:
    return _dir("XDG_DATA_HOME", ".local/share")


@dataclass
class Screen:
    """What to show on the keypad screen."""
    source: str = "file"  # file, clock, rainbow, stars
    path: str = ""
    # Shown while a key is held. An empty one falls back, see media.Player.
    active: str = ""
    active_left: str = ""
    active_middle: str = ""
    active_right: str = ""
    mod: str = ""  # workshop mod these pictures came from
    fit: str = "fill"  # fill, fit, stretch
    zoom: float = 1.0
    dx: float = 0.0  # offset as a share of the screen size
    dy: float = 0.0
    rotate: int = 0
    brightness: int = 100
    speed: int = 100
    background: str = "#000000"
    caption: str = ""
    caption_color: str = "#ffffff"
    caption_size: int = 16
    caption_place: str = "bottom"  # top, middle, bottom

    @property
    def ready(self) -> bool:
        return self.source != "file" or bool(self.path)

    @property
    def reacts(self) -> bool:
        return any((self.active, self.active_left, self.active_middle, self.active_right))


@dataclass
class Config:
    screen: Screen = field(default_factory=Screen)
    screen_on: bool = False
    commands: dict[str, str] = field(default_factory=dict)  # input number -> shell command

    @property
    def needs_service(self) -> bool:
        return (self.screen_on and self.screen.ready) or any(self.commands.values())


def load() -> Config:
    try:
        raw = json.loads(config_file().read_text())
    except (OSError, ValueError):
        return Config()
    if not isinstance(raw, dict):
        return Config()
    screen = Screen()
    given = raw.get("screen")
    for f in fields(Screen):
        value = given.get(f.name) if isinstance(given, dict) else None
        default = getattr(screen, f.name)
        if isinstance(value, (int, float)) and isinstance(default, (int, float)) or \
                isinstance(value, str) and isinstance(default, str):
            setattr(screen, f.name, type(default)(value))
    commands = raw.get("commands")
    commands = {str(k): v for k, v in commands.items() if isinstance(v, str)} \
        if isinstance(commands, dict) else {}
    return Config(screen, raw.get("screen_on") is True, commands)


def save(cfg: Config) -> None:
    path = config_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(asdict(cfg), indent=2) + "\n")
    tmp.replace(path)
