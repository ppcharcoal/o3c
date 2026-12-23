"""Names for HID usages, media functions and mouse actions."""

MODIFIERS = (("Ctrl", 1), ("Shift", 2), ("Alt", 4), ("Super", 8),
             ("Right Ctrl", 16), ("Right Shift", 32), ("AltGr", 64), ("Right Super", 128))

USAGES = {4 + i: c for i, c in enumerate("ABCDEFGHIJKLMNOPQRSTUVWXYZ")}
USAGES |= {0x1E + i: c for i, c in enumerate("1234567890")}
USAGES |= {0x28 + i: n for i, n in enumerate((
    "Enter", "Esc", "Backspace", "Tab", "Space", "-", "=", "[", "]", "\\"))}
USAGES |= {0x33: ";", 0x34: "'", 0x35: "`", 0x36: ",", 0x37: ".", 0x38: "/", 0x39: "Caps Lock"}
USAGES |= {0x3A + i: f"F{i + 1}" for i in range(12)}
USAGES |= {0x46 + i: n for i, n in enumerate((
    "Print Screen", "Scroll Lock", "Pause", "Insert", "Home", "Page Up", "Delete", "End",
    "Page Down", "Right", "Left", "Down", "Up", "Num Lock", "Num /", "Num *", "Num -", "Num +",
    "Num Enter"))}
USAGES |= {0x59 + i: f"Num {(i + 1) % 10}" for i in range(10)}
USAGES |= {0x63: "Num .", 0x64: "< > (ISO)", 0x65: "Menu"}
USAGES |= {0x68 + i: f"F{i + 13}" for i in range(12)}

# "Run a command" keys send F13-F18, which no normal keyboard has. The
# background service sees them and starts the program.
COMMAND_USAGE = 0x68

# evdev key code -> HID usage, so recording a key does not depend on the layout
_ROWS = {
    2: "1234567890", 16: "QWERTYUIOP", 30: "ASDFGHJKL", 44: "ZXCVBNM",
}
_BY_NAME = {name: usage for usage, name in USAGES.items()}
EVDEV = {start + i: _BY_NAME[c] for start, row in _ROWS.items() for i, c in enumerate(row)}
EVDEV |= {code: _BY_NAME[name] for code, name in {
    1: "Esc", 12: "-", 13: "=", 14: "Backspace", 15: "Tab", 26: "[", 27: "]", 28: "Enter",
    39: ";", 40: "'", 41: "`", 43: "\\", 51: ",", 52: ".", 53: "/", 55: "Num *", 57: "Space",
    58: "Caps Lock", 69: "Num Lock", 70: "Scroll Lock", 71: "Num 7", 72: "Num 8", 73: "Num 9",
    74: "Num -", 75: "Num 4", 76: "Num 5", 77: "Num 6", 78: "Num +", 79: "Num 1", 80: "Num 2",
    81: "Num 3", 82: "Num 0", 83: "Num .", 86: "< > (ISO)", 87: "F11", 88: "F12",
    96: "Num Enter", 98: "Num /", 99: "Print Screen", 102: "Home", 103: "Up", 104: "Page Up",
    105: "Left", 106: "Right", 107: "End", 108: "Down", 109: "Page Down", 110: "Insert",
    111: "Delete", 119: "Pause", 127: "Menu"}.items()}
EVDEV |= {59 + i: _BY_NAME[f"F{i + 1}"] for i in range(10)}
EVDEV |= {183 + i: _BY_NAME[f"F{i + 13}"] for i in range(12)}
EVDEV_MODIFIERS = {29: 1, 42: 2, 56: 4, 125: 8, 97: 16, 54: 32, 100: 64, 126: 128}

MEDIA = {10: "Volume up", 11: "Volume down", 8: "Mute", 12: "Play / pause", 14: "Previous track",
         15: "Next track", 13: "Stop", 1: "Screen brighter", 2: "Screen dimmer", 22: "Calculator",
         23: "File manager", 21: "Mail", 20: "Media player", 6: "Screenshot", 24: "Web search",
         25: "Web home", 26: "Web back", 27: "Web forward", 28: "Web stop", 29: "Web refresh",
         30: "Web favourites", 16: "Bass up", 17: "Bass down", 18: "Treble up", 19: "Treble down"}

# name -> (buttons, x, y, wheel) as unsigned bytes
MOUSE = {"Left click": (1, 0, 0, 0), "Right click": (2, 0, 0, 0), "Middle click": (4, 0, 0, 0),
         "Back button": (8, 0, 0, 0), "Forward button": (16, 0, 0, 0),
         "Scroll up": (0, 0, 0, 1), "Scroll down": (0, 0, 0, 255),
         "Move left": (0, 246, 0, 0), "Move right": (0, 10, 0, 0),
         "Move up": (0, 0, 10, 0), "Move down": (0, 0, 246, 0)}


def shortcut_name(mods: int, *usages: int) -> str:
    parts = [n for n, bit in MODIFIERS if mods & bit]
    parts += [USAGES.get(u, f"key {u}") for u in usages if u]
    return " + ".join(parts) or "Nothing"
