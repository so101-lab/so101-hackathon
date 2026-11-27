"""Keyboard layouts as data: where every key sits, in key units (1 u = the pitch of a letter key).

x runs to the right and y down the rows. The number row is y = 0, so a function row is y = -1.
The real key map (four taught keys and a fit) and the sim keyboard are both built from these.

Only unshifted characters are typed: a single stylus nub cannot hold Shift while pressing another key.
A key that types a character is named by that character; Enter is "\\n", Backspace "\\b", Space " ".
"""

from dataclasses import dataclass

ENTER = "\n"
BACKSPACE = "\b"

type Row = list[tuple[str | None, float]]  # (key name, width in u), left to right; None is a gap


def _letters(characters: str) -> Row:
    return [(character, 1.0) for character in characters]


def _named(*names: str, width: float = 1.0) -> Row:
    return [(name, width) for name in names]


# The block every ANSI keyboard shares, whatever its size.
_NUMBERS: Row = [*_letters("`1234567890-="), (BACKSPACE, 2.0)]
_QWERTY: Row = [("tab", 1.5), *_letters("qwertyuiop[]"), ("\\", 1.5)]
_HOME: Row = [("caps", 1.75), *_letters("asdfghjkl;'"), (ENTER, 2.25)]
_BOTTOM_LETTERS: Row = [("lshift", 2.25), *_letters("zxcvbnm,./")]
_SPACE_ROW: Row = [*_named("lctrl", "lmeta", "lalt", width=1.25), (" ", 6.25)]
_F_KEYS = [f"f{n}" for n in range(1, 13)]
_GAP = (None, 0.25)
_NAV_GAP = [_GAP]

ROWS: dict[str, dict[int, Row]] = {
    # 61 keys: the shared block alone.
    "ansi-60": {
        0: _NUMBERS,
        1: _QWERTY,
        2: _HOME,
        3: [*_BOTTOM_LETTERS, ("rshift", 2.75)],
        4: [*_SPACE_ROW, *_named("ralt", "rmeta", "menu", "rctrl", width=1.25)],
    },
    # 84 keys, 16 u wide: Logitech MX Mechanical Mini, Keychron K2 and similar. One extra column on the right.
    "ansi-75": {
        -1: _named("esc", *_F_KEYS, "f13", "f14", "delete"),
        0: [*_NUMBERS, ("home", 1.0)],
        1: [*_QWERTY, ("end", 1.0)],
        2: [*_HOME, ("pgup", 1.0)],
        3: [*_BOTTOM_LETTERS, ("rshift", 1.75), ("up", 1.0), ("pgdn", 1.0)],
        4: [*_SPACE_ROW, *_named("ralt", "fn", "rctrl", "left", "down", "right")],
    },
    # 87 keys, 18.25 u wide: tenkeyless.
    "ansi-tkl": {
        -1: [("esc", 1.0), (None, 1.0), *_named(*_F_KEYS[:4]), (None, 0.5), *_named(*_F_KEYS[4:8]), (None, 0.5),
             *_named(*_F_KEYS[8:]), *_NAV_GAP, *_named("print", "scroll", "pause")],
        0: [*_NUMBERS, *_NAV_GAP, *_named("insert", "home", "pgup")],
        1: [*_QWERTY, *_NAV_GAP, *_named("delete", "end", "pgdn")],
        2: _HOME,
        3: [*_BOTTOM_LETTERS, ("rshift", 2.75), (None, 1.25), ("up", 1.0)],
        4: [*_SPACE_ROW, *_named("ralt", "rmeta", "menu", "rctrl", width=1.25), *_NAV_GAP,
            *_named("left", "down", "right")],
    },
}  # fmt: skip
# 104 keys, 22.5 u wide: tenkeyless plus a number pad. The pad's tall + and Enter are drawn as single keys.
ROWS["ansi-full"] = {
    -1: ROWS["ansi-tkl"][-1],
    0: [*ROWS["ansi-tkl"][0], _GAP, *_named("numlock", "kp/", "kp*", "kp-")],
    1: [*ROWS["ansi-tkl"][1], _GAP, *_named("kp7", "kp8", "kp9", "kp+")],
    2: [*_HOME, (None, 3.5), *_named("kp4", "kp5", "kp6")],
    3: [*ROWS["ansi-tkl"][3], (None, 1.25), *_named("kp1", "kp2", "kp3", "kpenter")],
    4: [*ROWS["ansi-tkl"][4], _GAP, ("kp0", 2.0), ("kp.", 1.0)],
}


@dataclass(frozen=True)
class Key:
    name: str
    x: float  # centre, in u
    y: float
    width: float  # in u


def layout(name: str) -> dict[str, Key]:
    """Every key of a layout, by name."""
    if name not in ROWS:
        raise ValueError(f"No layout {name!r}; choose from {', '.join(sorted(ROWS))}")
    keys: dict[str, Key] = {}
    for y, row in ROWS[name].items():
        x = 0.0
        for key_name, width in row:
            if key_name is not None:
                keys[key_name] = Key(key_name, x + width / 2, float(y), width)
            x += width
    return keys


def key_centres(name: str) -> dict[str, tuple[float, float]]:
    return {key.name: (key.x, key.y) for key in layout(name).values()}


def typeable_text(text: str, max_chars: int, allowed: str) -> str:
    """The text as the arm can type it: lowercase, only the `allowed` characters, single spaces, capped length."""
    kept = "".join(char for char in text.lower() if char in allowed)
    return " ".join(kept.split())[:max_chars].strip()
