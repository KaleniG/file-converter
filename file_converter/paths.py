"""Outlines of shapes: lists of (command, numbers), with M, L, C and Z only and
everything measured from the corner."""

import math
import re

Path = list[tuple[str, tuple[float, ...]]]
TOKENS = re.compile(r"([MmZzLlHhVvCcSsQqTtAa])|(-?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)")
COUNTS = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7, "Z": 0}


def parse(text: str) -> Path:
    """From the d of SVG and OpenDocument."""
    path: Path = []
    command, numbers = "", []
    x = y = start_x = start_y = 0.0
    before = ("", 0.0, 0.0)  # the last control point, for S and T

    def run():
        nonlocal x, y, start_x, start_y, before, command
        kind, relative = command.upper(), command.islower()
        values = tuple(numbers)
        ox, oy = (x, y) if relative else (0.0, 0.0)
        if kind == "M":
            x, y = start_x, start_y = values[0] + ox, values[1] + oy
            path.append(("M", (x, y)))
            command = "l" if relative else "L"  # what follows without a letter
        elif kind in "LHV":
            x = values[0] + ox if kind != "V" else x
            y = values[-1] + oy if kind != "H" else y
            path.append(("L" if path else "M", (x, y)))  # some forget where to begin
        elif kind == "Z":
            path.append(("Z", ()))
            x, y = start_x, start_y
        elif kind == "A":
            end = values[5] + ox, values[6] + oy
            path.extend(_svg_arc((x, y), values[0], values[1], values[2], values[3] != 0, values[4] != 0, end))
            x, y = end
        else:
            points = [v + (ox, oy)[i % 2] for i, v in enumerate(values)]
            if kind in "ST":
                mirrored = [2 * x - before[1], 2 * y - before[2]] if before[0] == {"S": "C", "T": "Q"}[kind] else [x, y]
                points = mirrored + points
            if kind in "QT":
                qx, qy, ex, ey = points
                before = ("Q", qx, qy)
                points = [x + 2 / 3 * (qx - x), y + 2 / 3 * (qy - y), ex + 2 / 3 * (qx - ex), ey + 2 / 3 * (qy - ey), ex, ey]
            else:
                before = ("C", points[2], points[3])
            path.append(("C", tuple(points)))
            x, y = points[-2:]
            return
        before = ("", 0.0, 0.0)

    for letter, number in TOKENS.findall(_apart(text)):
        if letter:
            command, numbers = letter, []
            if letter in "Zz":
                run()
        elif command and command not in "Zz":
            numbers.append(float(number))
            if len(numbers) == COUNTS[command.upper()]:
                run()
                numbers = []
    return path


def _apart(text: str) -> str:
    """The two switches of an arc can be written without a space: a1 1 0 01 5 5."""
    if not re.search(r"[aA]", text) or not re.search(r"[\s,][01][01]", text):
        return text
    number = r"\s*,?\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)"
    arc = re.compile(number * 3 + r"\s*,?\s*([01])\s*,?\s*([01])" + number * 2)

    def one(match):
        return match[1] + arc.sub(lambda m: " " + " ".join(m.groups()), match[2])

    return re.sub(r"([aA])([^a-zA-Z]*(?:[eE][-+]?\d+[^a-zA-Z]*)*)", one, text)


def _svg_arc(start, rx, ry, turned, large, clockwise, end) -> Path:
    rx, ry = abs(rx), abs(ry)
    if start == end:
        return []
    if not rx or not ry:
        return [("L", end)]
    angle = math.radians(turned)
    cos, sin = math.cos(angle), math.sin(angle)
    dx, dy = (start[0] - end[0]) / 2, (start[1] - end[1]) / 2
    px, py = cos * dx + sin * dy, -sin * dx + cos * dy
    grow = (px / rx) ** 2 + (py / ry) ** 2
    if grow > 1:
        rx, ry = rx * math.sqrt(grow), ry * math.sqrt(grow)
    top = (rx * ry) ** 2 - (rx * py) ** 2 - (ry * px) ** 2
    factor = math.sqrt(max(0.0, top / ((rx * py) ** 2 + (ry * px) ** 2))) * (1 if large != clockwise else -1)
    mx, my = factor * rx * py / ry, -factor * ry * px / rx
    cx, cy = cos * mx - sin * my + (start[0] + end[0]) / 2, sin * mx + cos * my + (start[1] + end[1]) / 2
    first = math.atan2((py - my) / ry, (px - mx) / rx)
    last = math.atan2((-py - my) / ry, (-px - mx) / rx)
    sweep = (last - first) % math.tau
    if not clockwise:
        sweep -= math.tau
    curve = arc(0, 0, rx, ry, first, first + sweep)
    return transform(curve, (cos, sin, -sin, cos, cx, cy))


def arc(cx, cy, rx, ry, first, last) -> Path:
    """Curves along an ellipse, without the start. Angles in radians, growing clockwise as seen."""
    pieces = max(1, math.ceil(abs(last - first) / (math.pi / 2) - 1e-9))
    step = (last - first) / pieces
    reach = 4 / 3 * math.tan(step / 4)
    path: Path = []
    for i in range(pieces):
        a, b = first + i * step, first + (i + 1) * step
        path.append(("C", (
            cx + rx * (math.cos(a) - reach * math.sin(a)), cy + ry * (math.sin(a) + reach * math.cos(a)),
            cx + rx * (math.cos(b) + reach * math.sin(b)), cy + ry * (math.sin(b) - reach * math.cos(b)),
            cx + rx * math.cos(b), cy + ry * math.sin(b))))
    return path


def ellipse(x, y, width, height) -> Path:
    cx, cy, rx, ry = x + width / 2, y + height / 2, width / 2, height / 2
    return [("M", (cx + rx, cy)), *arc(cx, cy, rx, ry, 0, math.tau), ("Z", ())]


def rectangle(x, y, width, height, radius=0.0) -> Path:
    r = min(radius, width / 2, height / 2)
    if r <= 0:
        return [("M", (x, y)), ("L", (x + width, y)), ("L", (x + width, y + height)), ("L", (x, y + height)), ("Z", ())]
    quarter = math.pi / 2
    return [("M", (x + r, y)), ("L", (x + width - r, y)), *arc(x + width - r, y + r, r, r, -quarter, 0),
            ("L", (x + width, y + height - r)), *arc(x + width - r, y + height - r, r, r, 0, quarter),
            ("L", (x + r, y + height)), *arc(x + r, y + height - r, r, r, quarter, 2 * quarter),
            ("L", (x, y + r)), *arc(x + r, y + r, r, r, 2 * quarter, 3 * quarter), ("Z", ())]


Matrix = tuple[float, float, float, float, float, float]
SAME: Matrix = (1, 0, 0, 1, 0, 0)


def then(first: Matrix, second: Matrix) -> Matrix:
    """One after the other."""
    a, b, c, d, e, f = first
    g, h, i, j, k, m = second
    return (a * g + b * i, a * h + b * j, c * g + d * i, c * h + d * j, e * g + f * i + k, e * h + f * j + m)


def move(point, matrix: Matrix) -> tuple[float, float]:
    a, b, c, d, e, f = matrix
    return a * point[0] + c * point[1] + e, b * point[0] + d * point[1] + f


def transform(path: Path, matrix: Matrix) -> Path:
    if matrix == SAME:
        return path
    return [(command, tuple(v for i in range(0, len(values), 2) for v in move(values[i:i + 2], matrix))) for command, values in path]


def into(view, x, y, width, height) -> Matrix:
    """From the numbers of a drawing's own view to its place."""
    vx, vy, vw, vh = view
    sx, sy = (width / vw if vw else 1.0), (height / vh if vh else 1.0)
    return (sx, 0, 0, sy, x - vx * sx, y - vy * sy)


def bounds(path: Path) -> tuple[float, float, float, float]:
    """(x, y, width, height), a little generous for curves."""
    xs = [v for _, values in path for v in values[::2]]
    ys = [v for _, values in path for v in values[1::2]]
    return (min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)) if xs else (0, 0, 0, 0)


def text(path: Path, digits: int = 3) -> str:
    def shown(value):
        number = f"{value:.{digits}f}"
        return number.rstrip("0").rstrip(".") if digits else number

    return " ".join(command + " ".join(map(shown, values)) for command, values in path)


def close(path: Path) -> Path:
    """With every part of it closed."""
    closed: Path = []
    for command, values in path:
        if command == "M" and closed and closed[-1][0] != "Z":
            closed.append(("Z", ()))
        closed.append((command, values))
    return closed + ([("Z", ())] if closed and closed[-1][0] != "Z" else [])


def ends(path: Path):
    """Both ends of an open line, each with the point it comes from, or None."""
    if len(path) < 2 or any(command == "Z" for command, _ in path) or sum(command == "M" for command, _ in path) > 1:
        return None
    points = [p for command, values in path for p in zip(values[::2], values[1::2])]
    first, last = points[0], points[-1]
    after = next((p for p in points[1:] if math.dist(p, first) > 1e-6), None)
    before = next((p for p in reversed(points[:-1]) if math.dist(p, last) > 1e-6), None)
    return None if after is None or before is None else ((first, after), (last, before))
