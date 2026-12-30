"""The ready-made shapes of OpenDocument drawings (arrows, stars, speech bubbles):
outlines that are written as a small program."""

import math
import re

from . import paths

TOKENS = re.compile(r"\s*(?:(\d+\.?\d*(?:[eE][-+]?\d+)?|\.\d+)|(\?\w+|\$\d+|[A-Za-z_]\w*)|(.))")
FUNCTIONS = {
    "abs": abs, "sqrt": lambda v: math.sqrt(max(v, 0)), "sin": math.sin, "cos": math.cos, "tan": math.tan, "atan": math.atan,
    "atan2": math.atan2, "min": min, "max": max, "if": lambda test, yes, no: yes if test > 0 else no,
}
SHADES = {"H": -0.4, "I": -0.2, "J": 0.4, "K": 0.2}


class Geometry:
    """One draw:enhanced-geometry, for a shape of this size (in any unit)."""

    def __init__(self, item, width: float, height: float):
        def get(name, usual=""):
            return next((v for k, v in item.items() if k.rpartition("}")[2] == name), usual)

        view = [float(v) for v in get("viewBox", "0 0 21600 21600").split()]
        self.view = view if len(view) == 4 and (view[2] or view[3]) else [0, 0, width * 100, height * 100]
        self.size = width, height
        self.modifiers = [_plain_number(v) for v in get("modifiers").split()]
        self.formulas = {}
        for part in item:
            if isinstance(part.tag, str) and part.tag.endswith("}equation"):
                values = {k.rpartition("}")[2]: v for k, v in part.items()}
                self.formulas[values.get("name", "")] = values.get("formula", "0")
        self._known: dict[str, float] = {}
        # LibreOffice writes a second one, with arcs that OpenDocument doesn't know.
        self.code = item.get("{http://openoffice.org/2010/draw}enhanced-path") or get("enhanced-path")
        self.areas = get("text-areas").split()
        self.mirrored = get("mirror-horizontal") == "true", get("mirror-vertical") == "true"
        sizes = [float(v) for v in get("sub-view-size").split()]
        self.sub_views = list(zip(sizes[::2], sizes[1::2]))

    # ── Formulas ──────────────────────────────────────────────────────────
    def value(self, word: str) -> float:
        if word.startswith("?"):
            name = word[1:]
            if name not in self._known:
                self._known[name] = 0.0  # when it needs itself
                self._known[name] = self.calculate(self.formulas.get(name, "0"))
            return self._known[name]
        if word.startswith("$"):
            index = int(word[1:])
            return self.modifiers[index] if index < len(self.modifiers) else 0.0
        x, y, width, height = self.view
        named = {
            "left": x, "top": y, "right": x + width, "bottom": y + height, "width": width, "height": height, "pi": math.pi,
            "logwidth": self.size[0] * 100, "logheight": self.size[1] * 100, "hasstroke": 1, "hasfill": 1,
            "xstretch": x + width / 2, "ystretch": y + height / 2,
        }
        return named[word] if word in named else _plain_number(word)

    def calculate(self, formula: str) -> float:
        tokens = [(number, word, sign) for number, word, sign in TOKENS.findall(formula) if number or word or sign.strip()]
        at = 0

        def peek():
            return tokens[at][2] if at < len(tokens) else ""

        def take():
            nonlocal at
            at += 1
            return tokens[at - 1] if at <= len(tokens) else ("0", "", "")

        def total():
            result = product()
            while peek() in ("+", "-"):
                result = result + product() if take()[2] == "+" else result - product()
            return result

        def product():
            result = single()
            while peek() in ("*", "/"):
                if take()[2] == "*":
                    result *= single()
                else:
                    below = single()
                    result = result / below if below else 0.0
            return result

        def single():
            number, word, sign = take()
            if number:
                return float(number)
            if sign == "-":
                return -single()
            if sign == "+":
                return single()
            if sign == "(":
                result = total()
                take()
                return result
            if word in FUNCTIONS and peek() == "(":
                take()
                values = [total()]
                while peek() == ",":
                    take()
                    values.append(total())
                take()
                return float(FUNCTIONS[word](*values))
            return self.value(word)

        try:
            return total()
        except (ValueError, TypeError, OverflowError, RecursionError):
            return 0.0

    # ── Outline ───────────────────────────────────────────────────────────
    def outlines(self) -> list[tuple[paths.Path, bool, bool, float]]:
        """(path, filled, stroked, shade), in the units of the size. A shade is darker
        below 0, lighter above."""
        pieces, path, filled, stroked, shade = [], [], True, True, 0.0
        x = y = 0.0

        def finish():
            nonlocal path, filled, stroked, shade
            if path:
                pieces.append((path, filled, stroked, shade, len(pieces)))
            path, filled, stroked, shade = [], True, True, 0.0

        def go(command, *values):
            nonlocal x, y
            path.append((command, values))
            if values:
                x, y = values[-2:]

        def angles(cx, cy, rx, ry, first, last, start):
            first, last = math.radians(first), math.radians(last)
            if start or not path:
                go("M", cx + rx * math.cos(first), cy + ry * math.sin(first))
            else:
                go("L", cx + rx * math.cos(first), cy + ry * math.sin(first))
            for command, values in paths.arc(cx, cy, rx, ry, first, last):
                go(command, *values)

        for letter, values in self._commands():
            count = {"M": 2, "L": 2, "C": 6, "Q": 4, "T": 6, "U": 6, "A": 8, "B": 8, "W": 8, "V": 8, "X": 2, "Y": 2, "G": 4}.get(letter, 0)
            if letter == "Z":
                go("Z")
            elif letter == "N":
                finish()
            elif letter == "F":
                filled = False
            elif letter == "S":
                stroked = False
            elif letter in SHADES:
                shade = SHADES[letter]
            sideways = letter == "X"
            for i in range(0, len(values) - count + 1, count or 1):
                if not count:
                    break
                v = values[i:i + count]
                if letter in "MLC":
                    go("L" if letter == "M" and i else letter, *v)
                elif letter == "Q":
                    go("C", x + 2 / 3 * (v[0] - x), y + 2 / 3 * (v[1] - y), v[2] + 2 / 3 * (v[0] - v[2]), v[3] + 2 / 3 * (v[1] - v[3]), v[2], v[3])
                elif letter in "TU":
                    cx, cy, rx, ry, first, last = v
                    angles(cx, cy, rx, ry, first, last if last > first or last - first < -360 else last + 360, letter == "U")
                elif letter in "ABWV":
                    left, top, right, bottom, sx, sy, ex, ey = v
                    cx, cy, rx, ry = (left + right) / 2, (top + bottom) / 2, abs(right - left) / 2 or 1e-6, abs(bottom - top) / 2 or 1e-6
                    first = math.degrees(math.atan2((sy - cy) / ry, (sx - cx) / rx))
                    last = math.degrees(math.atan2((ey - cy) / ry, (ex - cx) / rx))
                    if letter in "WV":  # clockwise
                        last += 360 if last <= first else 0
                    else:
                        last -= 360 if last >= first else 0
                    angles(cx, cy, rx, ry, first, last, letter in "BV")
                elif letter == "G":
                    rx, ry, first, sweep = v
                    start = math.radians(first)
                    cx, cy = x - rx * math.cos(start), y - ry * math.sin(start)
                    for command, points in paths.arc(cx, cy, rx, ry, start, start + math.radians(sweep)):
                        go(command, *points)
                elif letter in "XY":
                    ex, ey = v
                    k = 0.5522847498
                    if sideways:
                        go("C", x + (ex - x) * k, y, ex, ey - (ey - y) * k, ex, ey)
                    else:
                        go("C", x, y + (ey - y) * k, ex - (ex - x) * k, ey, ex, ey)
                    sideways = not sideways
        finish()
        return [(paths.transform(path, self._matrix(number)), filled, stroked, shade) for path, filled, stroked, shade, number in pieces]

    def _commands(self):
        found, values = None, []
        for word in re.findall(r"\?\w+|\$\d+|-?\d+\.?\d*(?:[eE][-+]?\d+)?|-?\.\d+|[A-Za-z]+", self.code):
            if re.fullmatch(r"[A-Z]+", word):
                if found:
                    yield found, values
                for letter in word[:-1]:
                    yield letter, []
                found, values = word[-1], []
            else:
                values.append(self.value(word))
        if found:
            yield found, values

    def _matrix(self, number: int | None = None) -> paths.Matrix:
        """number: of the outline, which can have a view of its own."""
        view = self.view
        if self.sub_views and number is not None:
            view = [0, 0, *self.sub_views[min(number, len(self.sub_views) - 1)]]
        matrix = paths.into(view, 0, 0, *self.size)
        for flat, size, flip in ((self.mirrored[0], self.size[0], (-1, 0, 0, 1, self.size[0], 0)),
                                 (self.mirrored[1], self.size[1], (1, 0, 0, -1, 0, self.size[1]))):
            if flat:
                matrix = paths.then(matrix, flip)
        return matrix

    def text_area(self) -> tuple[float, float, float, float]:
        """Where text goes: x, y, width, height."""
        if len(self.areas) < 4:
            return 0, 0, *self.size
        left, top, right, bottom = (self.value(word) for word in self.areas[:4])
        (x1, y1), (x2, y2) = (paths.move(p, self._matrix()) for p in ((left, top), (right, bottom)))
        if abs(x2 - x1) < 1e-6 or abs(y2 - y1) < 1e-6:
            return 0, 0, *self.size
        return min(x1, x2), min(y1, y2), abs(x2 - x1), abs(y2 - y1)


def _plain_number(word: str) -> float:
    try:
        return float(word)
    except ValueError:
        return 0.0
