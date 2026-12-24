MODIFIERS = ("ctrl", "shift", "alt", "super")

ALIASES = {
    "control": "ctrl", "win": "super", "windows": "super", "meta": "super", "cmd": "super",
    "return": "enter", "escape": "esc", "del": "delete", "ins": "insert",
    "pgup": "pageup", "pgdn": "pagedown", "prtsc": "printscreen", "print": "printscreen",
}

KEYS = {
    "ctrl": ("ctrl", 29, 0x11, 0xFFE3),
    "shift": ("shift", 42, 0x10, 0xFFE1),
    "alt": ("alt", 56, 0x12, 0xFFE9),
    "super": ("logo", 125, 0x5B, 0xFFEB),
    "enter": ("Return", 28, 0x0D, 0xFF0D),
    "tab": ("Tab", 15, 0x09, 0xFF09),
    "esc": ("Escape", 1, 0x1B, 0xFF1B),
    "space": ("space", 57, 0x20, 0x20),
    "backspace": ("BackSpace", 14, 0x08, 0xFF08),
    "delete": ("Delete", 111, 0x2E, 0xFFFF),
    "insert": ("Insert", 110, 0x2D, 0xFF63),
    "home": ("Home", 102, 0x24, 0xFF50),
    "end": ("End", 107, 0x23, 0xFF57),
    "pageup": ("Prior", 104, 0x21, 0xFF55),
    "pagedown": ("Next", 109, 0x22, 0xFF56),
    "up": ("Up", 103, 0x26, 0xFF52),
    "down": ("Down", 108, 0x28, 0xFF54),
    "left": ("Left", 105, 0x25, 0xFF51),
    "right": ("Right", 106, 0x27, 0xFF53),
    "printscreen": ("Print", 99, 0x2C, 0xFF61),
}

_ROWS = (("1234567890", 2), ("qwertyuiop", 16), ("asdfghjkl", 30), ("zxcvbnm", 44))
for row, first in _ROWS:
    for offset, char in enumerate(row):
        KEYS[char] = (char, first + offset, ord(char.upper()), ord(char))

for char, name, code, vk in (
        ("-", "minus", 12, 0xBD), ("=", "equal", 13, 0xBB), ("[", "bracketleft", 26, 0xDB),
        ("]", "bracketright", 27, 0xDD), (";", "semicolon", 39, 0xBA), ("'", "apostrophe", 40, 0xDE),
        ("`", "grave", 41, 0xC0), ("\\", "backslash", 43, 0xDC), (",", "comma", 51, 0xBC),
        (".", "period", 52, 0xBE), ("/", "slash", 53, 0xBF)):
    KEYS[char] = (name, code, vk, ord(char))
    ALIASES[name] = char

ALIASES["plus"] = "="

for number, code in enumerate((59, 60, 61, 62, 63, 64, 65, 66, 67, 68, 87, 88), start=1):
    KEYS[f"f{number}"] = (f"F{number}", code, 0x6F + number, 0xFFBD + number)


def parse(combo):
    names = [part.strip().lower() for part in str(combo).split("+") if part.strip()]
    names = [ALIASES.get(name, name) for name in names]
    unknown = [name for name in names if name not in KEYS]
    if not names or unknown:
        raise ValueError(f"unknown key: {', '.join(unknown) or combo!r}")
    return sorted(dict.fromkeys(names), key=lambda name: name not in MODIFIERS)
