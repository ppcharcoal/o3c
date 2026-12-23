"""Download every mod in the catalog. Run by CI: python tests/check_workshop_online.py"""

import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
os.environ["XDG_DATA_HOME"] = tempfile.mkdtemp()
from o3c import media, workshop  # noqa: E402

raw = json.loads((Path(workshop.__file__).parent / "workshop.json").read_text())
for item in raw["mods"]:
    mod = workshop.parse_mod(item)
    if mod.kind == "screen":
        workshop.download(mod)
        player = media.Player(workshop.screen_for(mod))
        for held in ({}, {0}, {1}, {2}):
            player.hold(set(held))
            player.next()
        player.close()
    print("ok", mod.id)
