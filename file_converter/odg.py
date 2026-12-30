"""Draws OpenDocument drawings: turns them into a web page with fixed places for
everything, which WeasyPrint then makes a PDF of."""

import base64
import html
import math
import os
import re
import zipfile
from xml.etree import ElementTree

from . import paths
from .customshape import Geometry
from .tools import ConversionError

UNITS = {"mm": 1, "cm": 10, "in": 25.4, "pt": 25.4 / 72, "pc": 25.4 / 6, "px": 25.4 / 96, "": 1}
HEAD = """<!DOCTYPE html><html><head><meta charset="utf-8"><title>%s</title><style>
body { margin: 0; } .page { position: relative; overflow: hidden; break-after: page; } .page:last-child { break-after: auto; }
.page > * , .turn > * { position: absolute; } svg, img { left: 0; top: 0; } .turn { left: 0; top: 0; transform-origin: 0 0; }
.box { box-sizing: border-box; } .text { position: absolute; left: 0; right: 0; overflow-wrap: break-word; }
.whole { display: inline-block; width: 100%%; vertical-align: top; } p, ul, ol { margin: 0; }
p { min-height: 1em; } p:empty::before { content: "\\00a0"; } .tab { display: inline-block; width: 10mm; } table { border-collapse: collapse; }
%s</style></head><body>%s</body></html>"""


def _name(tag) -> str:
    return tag.rpartition("}")[2] if isinstance(tag, str) else ""


def _get(item, name: str, usual=None):
    """An attribute, whatever namespace it is in."""
    for key, value in item.items():
        if key.rpartition("}")[2] == name:
            return value
    return usual


def length(text: str | None, usual: float = 0.0) -> float:
    """In millimeters."""
    match = re.fullmatch(r"\s*(-?[\d.]+(?:[eE][-+]?\d+)?)\s*(mm|cm|in|inch|pt|pc|px|)\s*", text or "")
    return float(match[1]) * UNITS[match[2].replace("inch", "in")] if match else usual


def share(text: str | None, usual: float) -> float:
    """Of a percentage, 1 is all."""
    try:
        return float(text.rstrip("%")) / 100 if text and text.endswith("%") else float(text) if text else usual
    except ValueError:
        return usual


def n(value: float) -> str:
    return f"{value:.3f}".rstrip("0").rstrip(".") or "0"


class Drawing:
    def __init__(self, path: str, folder: str, picture):
        """picture(file) makes a PNG or SVG of a picture that browsers don't know, or returns None."""
        self.folder, self.picture = folder, picture
        self.styles: dict[tuple[str, str], ElementTree.Element] = {}
        self.usual: dict[str, ElementTree.Element] = {}
        self.named: dict[str, ElementTree.Element] = {}  # gradients, dashes, arrows, pictures, lists
        self.masters, self.layouts, self.faces = {}, {}, {}
        self.package = None
        try:
            if zipfile.is_zipfile(path):
                self.package = zipfile.ZipFile(path)
                roots = [ElementTree.fromstring(self.package.read(name)) for name in ("styles.xml", "content.xml")
                         if name in self.package.namelist()]
            else:
                roots = [ElementTree.parse(path).getroot()]
        except (ElementTree.ParseError, zipfile.BadZipFile) as error:
            raise ConversionError("This drawing is damaged.") from error
        for root in roots:
            self._read_styles(root)
        body = next((e for e in roots[-1].iter() if _name(e.tag) in ("drawing", "presentation") and len(e)), None) if roots else None
        self.pages = [p for p in body if _name(p.tag) == "page"] if body is not None else []
        if not self.pages:
            raise ConversionError("There is nothing in this drawing.")
        self._count = 0
        self._definitions: list[str] = []

    def _read_styles(self, root):
        for item in root.iter():
            kind, name = _name(item.tag), _get(item, "name")
            if kind == "style":
                self.styles[_get(item, "family", ""), name] = item
            elif kind == "default-style":
                self.usual[_get(item, "family", "")] = item
            elif kind == "master-page":
                self.masters[name] = item
            elif kind == "page-layout":
                self.layouts[name] = item
            elif kind == "font-face":
                self.faces[name] = (_get(item, "font-family") or name).strip("'\"")
            elif kind in ("gradient", "linearGradient", "radialGradient", "stroke-dash", "marker", "fill-image", "list-style", "hatch", "opacity"):
                self.named[kind, name] = item

    # ── Styles ────────────────────────────────────────────────────────────
    def style(self, family: str, name: str | None) -> dict[str, dict[str, str]]:
        """{kind of properties: {name: value}}, with what it takes over from others."""
        chain, seen = [], set()
        while name and name not in seen and (family, name) in self.styles:
            seen.add(name)
            chain.append(self.styles[family, name])
            name = _get(chain[-1], "parent-style-name")
        if family in self.usual:
            chain.append(self.usual[family])
        found: dict[str, dict[str, str]] = {}
        for item in reversed(chain):
            for part in item:
                if _name(part.tag).endswith("-properties"):
                    values = {key.rpartition("}")[2]: value for key, value in part.items()}
                    # The same name in two spaces: a width for lines, and one for shapes.
                    found.setdefault(_name(part.tag)[:-11], {}).update(values)
        return found

    def shape_style(self, item) -> dict[str, dict[str, str]]:
        for key, value in item.items():
            if _name(key) == "style-name":
                return self.style("presentation" if "presentation" in key else "graphic", value)
        return self.style("graphic", "standard")

    # ── Pages ─────────────────────────────────────────────────────────────
    def page(self) -> str:
        rules, pages = [], []
        for number, page in enumerate(self.pages, 1):
            master = self.masters.get(_get(page, "master-page-name"))
            layout = self.layouts.get(_get(master, "page-layout-name")) if master is not None else None
            sizes = next((p for p in layout if _name(p.tag) == "page-layout-properties"), {}) if layout is not None else {}
            width, height = length(_get(sizes, "page-width"), 210) or 210, length(_get(sizes, "page-height"), 297) or 297
            shrink = min(1.0, 5000 / max(width, height))  # as large as PDFs can be
            self.width, self.height, self.number = width, height, number
            rules.append(f"@page p{number} {{ size: {n(width * shrink)}mm {n(height * shrink)}mm; margin: 0; }} "
                         f".p{number} {{ page: p{number}; width: {n(width * shrink)}mm; height: {n(height * shrink)}mm; }}")
            self.content: list[str] = []
            self.lines: list[str] = []
            look = self.style("drawing-page", _get(page, "style-name")).get("drawing-page", {})
            if master is not None:
                under = self.style("drawing-page", _get(master, "style-name")).get("drawing-page", {})
                self._background({**under, **{k: v for k, v in look.items() if k != "fill" or v != "none"}})
                if look.get("background-objects-visible") != "false":
                    # without "Click to edit" and the like
                    self._shapes([item for item in master if not any(_name(key) in ("class", "placeholder") for key in item.keys())])
            else:
                self._background(look)
            self._shapes(page)
            self._end_lines()
            inside = "".join(self.content)
            if shrink < 1:
                inside = f'<div class="turn" style="transform: scale({shrink})">{inside}</div>'
            pages.append(f'<div class="page p{number}">{inside}</div>')
        return HEAD % ("Drawing", "\n".join(rules), "".join(pages))

    def _background(self, look):
        if look.get("fill", "none") != "none":
            self._draw([(paths.rectangle(0, 0, self.width, self.height), True, False)], look, paths.SAME)

    def _end_lines(self):
        if self.lines:
            size = f'width="{n(self.width)}mm" height="{n(self.height)}mm" viewBox="0 0 {n(self.width)} {n(self.height)}"'
            definitions = f"<defs>{''.join(self._definitions)}</defs>" if self._definitions else ""
            self.content.append(f'<svg xmlns="http://www.w3.org/2000/svg" {size}>{definitions}{"".join(self.lines)}</svg>')
        self.lines, self._definitions = [], []

    def _add(self, box: str):
        self._end_lines()
        self.content.append(box)

    # ── Shapes ────────────────────────────────────────────────────────────
    def _shapes(self, parent, outer: paths.Matrix = paths.SAME):
        for item in parent:
            kind = _name(item.tag)
            if kind in ("g", "a"):
                self._shapes(item, paths.then(_moves(_get(item, "transform")), outer))
            elif kind in SHAPES:
                SHAPES[kind](self, item, paths.then(_moves(_get(item, "transform")), outer))

    def _place(self, item) -> tuple[float, float, float, float]:
        return tuple(length(_get(item, name)) for name in ("x", "y", "width", "height"))

    def _simple(self, item, path: paths.Path, place, matrix, filled=True):
        style = self.shape_style(item)
        self._draw([(path, filled, True)], style.get("graphic", {}), matrix)
        self._text(item, style, place, matrix)

    def _path(self, item, matrix):
        x, y, width, height = self._place(item)
        view = [float(v) for v in (_get(item, "viewBox") or "").split()]
        if _name(item.tag) in ("polygon", "polyline"):
            points = [tuple(map(float, p.split(","))) for p in (_get(item, "points") or "").split() if p.count(",") == 1]
            path = [("L" if i else "M", p) for i, p in enumerate(points)] + ([("Z", ())] if _name(item.tag) == "polygon" else [])
        else:
            path = paths.parse(_get(item, "d") or "")
        if len(view) == 4:
            path = paths.transform(path, paths.into(view, x, y, width, height))
        closed = any(command == "Z" for command, _ in path)
        self._simple(item, path, (x, y, width, height), matrix, filled=closed)

    def _rect(self, item, matrix):
        x, y, width, height = self._place(item)
        self._simple(item, paths.rectangle(x, y, width, height, length(_get(item, "corner-radius"))), (x, y, width, height), matrix)

    def _ellipse(self, item, matrix):
        x, y, width, height = self._place(item)
        if _get(item, "cx") and not width:
            rx = length(_get(item, "rx") or _get(item, "r"))
            ry = length(_get(item, "ry") or _get(item, "r"))
            x, y, width, height = length(_get(item, "cx")) - rx, length(_get(item, "cy")) - ry, 2 * rx, 2 * ry
        kind = _get(item, "kind", "full")
        if kind == "full":
            path = paths.ellipse(x, y, width, height)
        else:
            first, last = (-math.radians(share(_get(item, name), 0)) for name in ("start-angle", "end-angle"))
            if last >= first:
                last -= math.tau
            cx, cy, rx, ry = x + width / 2, y + height / 2, width / 2, height / 2
            path = [("M", (cx + rx * math.cos(first), cy + ry * math.sin(first))), *paths.arc(cx, cy, rx, ry, first, last)]
            if kind == "section":
                path.append(("L", (cx, cy)))
            if kind != "arc":
                path.append(("Z", ()))
        self._simple(item, path, (x, y, width, height), matrix, filled=kind != "arc")

    def _line(self, item, matrix):
        x1, y1, x2, y2 = (length(_get(item, name)) for name in ("x1", "y1", "x2", "y2"))
        path = paths.parse(_get(item, "d") or "")
        view = [float(v) for v in (_get(item, "viewBox") or "").split()]
        if path and len(view) == 4:
            box = paths.bounds(path)  # its numbers are hundredths of a millimeter
            path = paths.transform(path, (0.01, 0, 0, 0.01, 0, 0))
            first = path[0][1]
            path = paths.transform(path, (1, 0, 0, 1, x1 - first[0], y1 - first[1])) if box[2] or box[3] else []
        if not path:
            path = [("M", (x1, y1)), ("L", (x2, y2))]
        self._simple(item, path, (min(x1, x2), min(y1, y2), abs(x2 - x1), abs(y2 - y1)), matrix, filled=False)

    def _custom(self, item, matrix):
        x, y, width, height = self._place(item)
        style = self.shape_style(item)
        geometry = next((part for part in item if _name(part.tag) == "enhanced-geometry"), None)
        area = (x, y, width, height)
        if geometry is None:
            outlines = [(paths.rectangle(0, 0, width, height), True, True, 0)]
        else:
            shape = Geometry(geometry, width, height)
            outlines = shape.outlines()
            left, top, wide, high = shape.text_area()
            area = x + left, y + top, wide, high
        moved = [(paths.transform(path, (1, 0, 0, 1, x, y)), *rest) for path, *rest in outlines]
        self._draw(moved, style.get("graphic", {}), matrix)
        self._text(item, style, area, matrix)

    def _frame(self, item, matrix):
        place, style = self._place(item), self.shape_style(item)
        look = style.get("graphic", {})
        parts = {_name(part.tag): part for part in reversed(list(item))}
        if "table" in parts:
            self._table(parts["table"], place, matrix)
        elif "text-box" in parts:
            box = parts["text-box"]
            x, y, width, height = place
            height = height or length(_get(box, "min-height"))
            place = x, y, width or length(_get(box, "min-width")), height
            self._draw([(paths.rectangle(*place, length(_get(box, "corner-radius"))), True, True)], look, matrix)
            self._text(box, style, place, matrix, _get(item, "textarea-vertical-align"), item)
        elif "image" in parts or "object-ole" in parts:
            for part in item:  # several forms of the same picture
                file = self._image(part) if _name(part.tag) in ("image", "object-ole") else None
                if file:
                    self._draw([(paths.rectangle(*place), True, True)], look, matrix)
                    x, y, width, height = place
                    clear = share(look.get("image-opacity") or look.get("opacity"), 1)
                    self._add(self._turned(f'<img src="{html.escape(file)}" style="left:{n(x)}mm;top:{n(y)}mm;width:{n(width)}mm;height:{n(height)}mm'
                                           f'{";object-fit:contain" if ".ole" in file else ""}{f";opacity:{n(clear)}" if clear < 1 else ""}">', matrix))
                    break

    def _turned(self, box: str, matrix) -> str:
        if matrix == paths.SAME:
            return box
        a, b, c, d, e, f = matrix
        return (f'<div class="turn" style="transform: translate({n(e)}mm, {n(f)}mm) '
                f'matrix({a:.6f}, {b:.6f}, {c:.6f}, {d:.6f}, 0, 0)">{box}</div>')

    def _image(self, item) -> str | None:
        """The file of a picture."""
        data, name = None, (_get(item, "href") or "").removeprefix("./")
        for part in item:
            if _name(part.tag) == "binary-data":
                try:
                    data = base64.b64decode("".join((part.text or "").split()))
                except ValueError:
                    return None
        if data is None and self.package is not None and name in self.package.namelist():
            data = self.package.read(name)
        if not data:
            return None
        self._count += 1
        for start, ext in ((b"\x89PNG", "png"), (b"\xff\xd8", "jpg"), (b"GIF8", "gif"), (b"BM", "bmp"), (b"II*", "tiff"), (b"MM\0*", "tiff"),
                           (b"\xd0\xcf\x11\xe0", "ole"), (b"\xd7\xcd\xc6\x9a", "wmf"), (b"\1\0\t\0", "wmf"), (b"%PDF", "pdf")):
            if data.startswith(start):
                break
        else:
            ext = "emf" if data[40:44] == b" EMF" else "svg" if b"<svg" in data[:2000] else "bin"
        file = os.path.join(self.folder, f"picture-{self._count}.{ext}")
        with open(file, "wb") as out:
            out.write(data)
        return file if ext in ("png", "jpg", "gif", "svg") else self.picture(file) if ext != "bin" else None

    # ── Lines and areas ───────────────────────────────────────────────────
    def _draw(self, outlines, look: dict[str, str], matrix):
        """outlines are (path, filled, stroked) and maybe a shade."""
        everything = [p for path, *_ in outlines for p in path]
        if not everything:
            return
        scale = math.sqrt(abs(matrix[0] * matrix[3] - matrix[1] * matrix[2])) or 1
        line = self._stroke(look, scale)
        box = paths.bounds(paths.transform(everything, matrix))
        area = self._fill(look, box)
        rule = ' fill-rule="nonzero"' if look.get("fill-rule") == "nonzero" else ' fill-rule="evenodd"'
        if look.get("shadow") == "visible" and (area or line):
            dx, dy = length(look.get("shadow-offset-x"), 3), length(look.get("shadow-offset-y"), 3)
            color, clear = _color(look.get("shadow-color"), "#808080"), share(look.get("shadow-opacity"), 1)
            for path, filled, *_ in outlines:
                shape = paths.text(paths.transform(path, paths.then(matrix, (1, 0, 0, 1, dx, dy))))
                shown = f'fill="{color}" fill-opacity="{n(clear)}"{rule}' if filled and area else \
                    f'fill="none" stroke="{color}" stroke-opacity="{n(clear)}" stroke-width="{n(length(look.get("stroke-width")) * scale)}"'
                self.lines.append(f'<path d="{shape}" {shown}/>')
        covering = self._cover(look, box) if look.get("fill") == "bitmap" else ""
        for path, filled, stroked, *shade in outlines:
            shown = paths.transform(path, matrix)
            if filled and covering:
                self._count += 1
                self._definitions.append(f'<clipPath id="d{self._count}"><path d="{paths.text(shown)}"{rule.replace("fill-", "clip-")}/></clipPath>')
                self.lines.append(f'<g clip-path="url(#d{self._count})">{covering}</g>')
            looks = (area + rule if filled and area else 'fill="none"') + (line if stroked else "")
            if looks != 'fill="none"':
                self.lines.append(f'<path d="{paths.text(shown)}" {looks}/>')
            if filled and area and shade and shade[0]:
                self.lines.append(f'<path d="{paths.text(shown)}" fill="{"#ffffff" if shade[0] > 0 else "#000000"}" fill-opacity="{abs(shade[0])}"{rule}/>')
            if stroked and line:
                self._arrows(shown, look, scale)

    def _stroke(self, look, scale) -> str:
        if look.get("stroke", "none") == "none":
            return ""
        width = max(length(look.get("stroke-width")) * scale, 0.05)
        shown = f' stroke="{_color(look.get("stroke-color"), "#000000")}" stroke-width="{n(width)}"'
        clear = share(look.get("stroke-opacity"), 1)
        if clear < 1:
            shown += f' stroke-opacity="{n(clear)}"'
        corner = {"round": "round", "bevel": "bevel", "miter": "miter", "middle": "miter"}.get(look.get("stroke-linejoin", "round"), "round")
        shown += f' stroke-linejoin="{corner}"'
        if look.get("stroke-linecap") in ("round", "square"):
            shown += f' stroke-linecap="{look["stroke-linecap"]}"'
        dash = self.named.get(("stroke-dash", look.get("stroke-dash"))) if look.get("stroke") == "dash" else None
        if dash is not None:
            def size(name, usual):
                text = _get(dash, name)
                return share(text, 1) * width if text and text.endswith("%") else length(text, usual) * scale if text else usual
            gap, pieces = max(size("distance", width), 0.05), []
            for which in ("dots1", "dots2"):
                pieces += [max(size(f"{which}-length", width), 0.01), gap] * int(share(_get(dash, which), 0))
            if pieces:
                shown += f' stroke-dasharray="{" ".join(map(n, pieces))}"'
        return shown

    def _arrows(self, path, look, scale):
        found = paths.ends(path)
        for index, side in enumerate(("start", "end")):
            marker = self.named.get(("marker", look.get(f"marker-{side}")))
            if marker is None or not found:
                continue
            shape = paths.parse(_get(marker, "d") or "")
            x, y, wide, high = paths.bounds(shape)
            width = length(look.get(f"marker-{side}-width"), 2) * scale
            if not wide or not width:
                continue
            tip, before = found[index]
            turn = math.atan2(tip[1] - before[1], tip[0] - before[0]) + math.pi / 2  # drawn pointing up
            size, top = width / wide, y + high / 2 if look.get(f"marker-{side}-center") == "true" else y
            matrix = (size * math.cos(turn), size * math.sin(turn), -size * math.sin(turn), size * math.cos(turn), 0, 0)
            middle = paths.move((x + wide / 2, top), matrix)
            matrix = (*matrix[:4], tip[0] - middle[0], tip[1] - middle[1])
            clear = share(look.get("stroke-opacity"), 1)
            self.lines.append(f'<path d="{paths.text(paths.transform(shape, matrix))}" fill="{_color(look.get("stroke-color"), "#000000")}"'
                              f'{f" fill-opacity={chr(34)}{n(clear)}{chr(34)}" if clear < 1 else ""}/>')

    def _fill(self, look, box) -> str:
        kind = look.get("fill", "none")
        clear = share(look.get("opacity"), 1)
        clear = f' fill-opacity="{n(clear)}"' if clear < 1 else ""
        if kind == "gradient":
            for name in ("linearGradient", "radialGradient", "gradient"):
                item = self.named.get((name, look.get("fill-gradient-name")))
                if item is not None:
                    return self._gradient(item, box) + clear
            kind = "solid"
        if kind == "hatch":
            hatch = self.named.get(("hatch", look.get("fill-hatch-name")))
            return self._hatch(hatch, look) + clear if hatch is not None else ""
        return f'fill="{_color(look.get("fill-color"), "#729fcf")}"{clear}' if kind == "solid" else ""

    def _define(self, text: str) -> str:
        self._count += 1
        self._definitions.append(text.replace("@", f"d{self._count}"))
        return f'fill="url(#d{self._count})"'

    def _gradient(self, item, box) -> str:
        x, y, width, height = box
        first, last = (_color(_get(item, name), "#000000") for name in ("start-color", "end-color"))
        kind, border = _get(item, "style", "linear"), min(share(_get(item, "border"), 0), 0.99)
        turn = _get(item, "angle", "0")
        turn = math.radians(float(re.sub(r"[^\d.-]", "", turn) or 0) / (1 if turn.endswith("deg") else 10))
        stops = [(share(_get(s, "offset"), 0), _color(_get(s, "color-value") or _get(s, "stop-color") or _get(s, "color"), first),
                  share(_get(s, "stop-opacity"), 1)) for s in item if _name(s.tag) in ("gradient-stop", "stop")]
        stops = stops if len(stops) > 1 else [(0, first, 1), (1, last, 1)]
        cx, cy = x + width * share(_get(item, "cx"), 0.5), y + height * share(_get(item, "cy"), 0.5)
        if _name(item.tag) == "linearGradient":  # as in SVG
            x1, y1, x2, y2 = (share(_get(item, name), usual) for name, usual in (("x1", 0), ("y1", 0), ("x2", 1), ("y2", 0)))
            line = x + x1 * width, y + y1 * height, x + x2 * width, y + y2 * height
        elif _name(item.tag) == "radialGradient" or kind not in ("linear", "axial"):
            if _name(item.tag) != "radialGradient":  # from the border to the middle
                stops = [(1 - border - at * (1 - border), color, seen) for at, color, seen in reversed(stops)]
                radius = math.hypot(width, height) / 2 if kind in ("radial", "ellipsoid") else max(width, height) / 2 * 1.2
            else:
                radius = share(_get(item, "r"), 0.5) * max(width, height)
            return self._define(f'<radialGradient id="@" gradientUnits="userSpaceOnUse" cx="{n(cx)}" cy="{n(cy)}" r="{n(max(radius, 0.01))}">'
                                f'{_stops(stops)}</radialGradient>')
        else:
            half = (abs(width * math.sin(turn)) + abs(height * math.cos(turn))) / 2 or 0.01
            dx, dy = half * math.sin(turn), half * math.cos(turn)
            mx, my = x + width / 2, y + height / 2
            line = mx - dx, my - dy, mx + dx, my + dy
            if kind == "axial":
                half_way = [(border / 2 + at * (1 - border) / 2, color, seen) for at, color, seen in stops]
                stops = half_way + [(1 - at, color, seen) for at, color, seen in reversed(half_way)]
            else:
                stops = [(border + at * (1 - border), color, seen) for at, color, seen in stops]
        places = " ".join(f'{name}="{n(v)}"' for name, v in zip(("x1", "y1", "x2", "y2"), line))
        return self._define(f'<linearGradient id="@" gradientUnits="userSpaceOnUse" {places}>{_stops(stops)}</linearGradient>')

    def _cover(self, look, box) -> str:
        """A picture as the area of a shape, once or side by side."""
        image = self.named.get(("fill-image", look.get("fill-image-name")))
        file = self._image(image) if image is not None else None
        if not file:
            return ""
        x, y, width, height = box
        wide, high, columns, rows = width, height, 1, 1
        if look.get("repeat", "repeat") == "repeat":
            wide = length(look.get("fill-image-width"), 0) or length(_get(image, "width"), 0) or 20
            high = length(look.get("fill-image-height"), 0) or length(_get(image, "height"), 0) or 20
            columns, rows = math.ceil(width / wide), math.ceil(height / high)
            if columns * rows > 600:  # too fine to tell
                wide, high, columns, rows = width, height, 1, 1
        elif look.get("repeat") == "no-repeat":
            wide, high = length(look.get("fill-image-width"), width), length(look.get("fill-image-height"), height)
            x, y = x + (width - wide) / 2, y + (height - high) / 2
        clear = share(look.get("opacity"), 1)
        seen = f' opacity="{n(clear)}"' if clear < 1 else ""
        return "".join(f'<image href="{html.escape(file)}" x="{n(x + c * wide)}" y="{n(y + r * high)}" width="{n(wide)}" height="{n(high)}" '
                       f'preserveAspectRatio="none"{seen}/>' for r in range(rows) for c in range(columns))

    def _hatch(self, hatch, look) -> str:
        gap, color = max(length(_get(hatch, "distance"), 1), 0.2), _color(_get(hatch, "color"), "#000000")
        turn = -float(re.sub(r"[^\d.-]", "", _get(hatch, "rotation", "0")) or 0) / 10
        ground = f'<rect width="{n(gap)}" height="{n(gap)}" fill="{_color(look.get("fill-color"), "#ffffff")}"/>' \
            if look.get("fill-hatch-solid") == "true" else ""
        lines = f"M0 0H{n(gap)}" + (f"M0 0V{n(gap)}" if _get(hatch, "style") in ("double", "triple") else "")
        return self._define(f'<pattern id="@" patternUnits="userSpaceOnUse" width="{n(gap)}" height="{n(gap)}" patternTransform="rotate({n(turn)})">'
                            f'{ground}<path d="{lines}" stroke="{color}" stroke-width="0.1"/></pattern>')

    # ── Text ──────────────────────────────────────────────────────────────
    def _text(self, item, style, place, matrix, vertical=None, frame=None):
        parts = [part for part in item if _name(part.tag) in ("p", "h", "list")]
        if not any("".join(part.itertext()).strip() or _has_fields(part) for part in parts):
            return
        look, (x, y, width, height) = style.get("graphic", {}), place
        sides = {}
        for side in ("left", "right", "top", "bottom"):
            own = _get(frame, f"padding-{side}") if frame is not None else None
            sides[side] = length(own or look.get(f"padding-{side}") or look.get("padding"), 2.5 if side in ("left", "right") else 1.25)
        place = vertical or look.get("textarea-vertical-align") or "top"
        across = look.get("textarea-horizontal-align", "justify")
        body = "".join(self._block(part, style) for part in parts)
        if look.get("wrap-option") == "no-wrap" or look.get("auto-grow-width") == "true" and frame is not None or not width:
            shift = {"left": "left: 0; right: auto", "right": "right: 0; left: auto"}.get(across, "left: 50%; right: auto")
            turn = "" if "left: 50%" not in shift else "translateX(-50%) "
            shift += "; white-space: nowrap"
        else:
            shift, turn = "", ""
        if place == "middle":
            shift, turn = shift + "; top: 50%", turn + "translateY(-50%)"
        else:
            shift += "; bottom: 0" if place == "bottom" else "; top: 0"
        if turn:
            shift += f"; transform: {turn}"
        # In one piece, or what doesn't fit goes on at the top of the next page.
        whole = "whole" if "nowrap" not in shift else ""
        inner = f'<div class="text" style="{shift.strip("; ")}"><div class="{whole}">{body}</div></div>'
        box = (f'<div class="box" style="left:{n(x + sides["left"])}mm;top:{n(y + sides["top"])}mm;'
               f'width:{n(max(width - sides["left"] - sides["right"], 0.1))}mm;height:{n(max(height - sides["top"] - sides["bottom"], 0.1))}mm">{inner}</div>')
        self._add(self._turned(box, matrix))

    def _block(self, item, outer) -> str:
        kind = _name(item.tag)
        if kind == "list":
            level = self.named.get(("list-style", _get(item, "style-name")))
            numbers = level is not None and len(level) and _name(level[0].tag) == "list-level-style-number" and _get(level[0], "num-format")
            shown = "".join("<li>" + "".join(self._block(part, outer) for part in entry if _name(part.tag) in ("p", "h", "list")) + "</li>"
                            for entry in item if _name(entry.tag) in ("list-item", "list-header"))
            if level is None or len(level) and not (_get(level[0], "bullet-char") or numbers):
                return f'<ul style="list-style: none; padding: 0">{shown}</ul>'
            return f'<{"ol" if numbers else "ul"} style="padding-left: 6mm">{shown}</{"ol" if numbers else "ul"}>'
        style = self.style("paragraph", _get(item, "style-name"))
        # What the shape says about its text counts where the paragraph says nothing.
        text = {**outer.get("text", {}), **style.get("text", {})}
        paragraph = {**outer.get("paragraph", {}), **style.get("paragraph", {})}
        css = [_text_css({**text, **self._smallest(item, text)}, self.faces, {}), _paragraph_css(paragraph)]
        return f'<p style="{html.escape("".join(css))}">{self._runs(item, text)}</p>'

    def _smallest(self, item, text) -> dict[str, str]:
        """The size of the letters, when only parts of the paragraph say it: lines
        would be as high as the usual size otherwise."""
        spans = [part for part in item if _name(part.tag) == "span"]
        if not spans or (item.text or "").strip() or any((part.tail or "").strip() for part in item):
            return {}
        sizes = [length(self.style("text", _get(part, "style-name")).get("text", {}).get("font-size", text.get("font-size"))) for part in spans]
        return {"font-size": f"{min(sizes)}mm"} if min(sizes) > 0 else {}

    def _runs(self, item, outer) -> str:
        shown = [html.escape(item.text or "")]
        for part in item:
            kind = _name(part.tag)
            if kind == "span":
                own = self.style("text", _get(part, "style-name")).get("text", {})
                css = _text_css(own, self.faces, outer)
                shown.append(f'<span style="{html.escape(css)}">{self._runs(part, {**outer, **own})}</span>')
            elif kind == "a":
                target = html.escape(_get(part, "href") or "")
                shown.append(f'<a href="{target}">{self._runs(part, outer)}</a>' if re.match(r"https?:|mailto:", target) else self._runs(part, outer))
            elif kind == "s":
                shown.append(" " * min(int(_get(part, "c") or 1), 200))
            elif kind == "tab":
                shown.append('<span class="tab"></span>')
            elif kind == "line-break":
                shown.append("<br>")
            elif kind == "page-number":
                shown.append(str(self.number))
            elif kind == "page-count":
                shown.append(str(len(self.pages)))
            elif kind not in ("annotation", "note"):
                shown.append(self._runs(part, outer))
            shown.append(html.escape(part.tail or ""))
        return "".join(shown)

    def _table(self, table, place, matrix):
        x, y, width, _ = place
        columns, rows = [], []
        for item in table.iter():
            if _name(item.tag) == "table-column":
                wide = length(self.style("table-column", _get(item, "style-name")).get("table-column", {}).get("column-width"))
                columns += [(wide, _get(item, "default-cell-style-name"))] * min(int(_get(item, "number-columns-repeated") or 1), 100)
        for row in (r for r in table.iter() if _name(r.tag) == "table-row"):
            high = length(self.style("table-row", _get(row, "style-name")).get("table-row", {}).get("row-height"))
            cells = []
            for index, cell in enumerate(row):
                if _name(cell.tag) != "table-cell":
                    continue
                usual = _get(row, "default-cell-style-name") or (columns[index][1] if index < len(columns) else None)
                style = self.style("table-cell", _get(cell, "style-name") or usual)
                look = {**style.get("table-cell", {}), **style.get("graphic", {})}
                ground = f"background:{_color(look.get('fill-color'), '#ffffff')};" if look.get("fill", "none") == "solid" else ""
                edges = "".join(f"border-{side}:{line};" for side in ("top", "right", "bottom", "left")
                                if (line := style.get("paragraph", {}).get(f"border-{side}") or style.get("paragraph", {}).get("border")
                                    or look.get(f"border-{side}")) and line != "none")
                spans = "".join(f' {html_name}="{_get(cell, name)}"' for html_name, name in
                                (("colspan", "number-columns-spanned"), ("rowspan", "number-rows-spanned")) if (_get(cell, name) or "1") != "1")
                body = "".join(self._block(part, style) for part in cell if _name(part.tag) in ("p", "h", "list"))
                where = {"middle": "middle", "bottom": "bottom"}.get(look.get("textarea-vertical-align") or look.get("vertical-align"), "top")
                cells.append(f'<td{spans} style="{html.escape(ground + edges)}vertical-align:{where};padding:1.3mm 2.5mm">{body}</td>')
            rows.append(f'<tr style="height:{n(high)}mm">{"".join(cells)}</tr>')
        shown = "".join(f'<col style="width:{n(c)}mm">' for c, _ in columns)
        self._add(self._turned(f'<table style="left:{n(x)}mm;top:{n(y)}mm;width:{n(width or sum(c for c, _ in columns))}mm;table-layout:fixed">'
                               f'<colgroup>{shown}</colgroup>{"".join(rows)}</table>', matrix))


SHAPES = {
    "path": Drawing._path, "polygon": Drawing._path, "polyline": Drawing._path, "contour-path": Drawing._path, "rect": Drawing._rect,
    "caption": Drawing._rect, "ellipse": Drawing._ellipse, "circle": Drawing._ellipse, "line": Drawing._line, "connector": Drawing._line,
    "measure": Drawing._line, "custom-shape": Drawing._custom, "frame": Drawing._frame,
}


def _has_fields(item) -> bool:
    return any(_name(part.tag) in ("page-number", "page-count") for part in item.iter())


def _moves(text: str | None) -> paths.Matrix:
    """Of draw:transform: one after the other, with angles against the clock."""
    matrix = paths.SAME
    for name, inside in re.findall(r"(\w+)\s*\(([^)]*)\)", text or ""):
        values = [v for v in re.split(r"[\s,]+", inside.strip()) if v]
        if name == "rotate" and values:
            angle = -share(values[0], 0)
            step = (math.cos(angle), math.sin(angle), -math.sin(angle), math.cos(angle), 0, 0)
        elif name == "translate" and values:
            step = (1, 0, 0, 1, length(values[0]), length(values[1]) if len(values) > 1 else 0)
        elif name == "scale" and values:
            step = (share(values[0], 1), 0, 0, share(values[-1], 1), 0, 0)
        elif name == "skewX" and values:
            step = (1, 0, -math.tan(share(values[0], 0)), 1, 0, 0)
        elif name == "skewY" and values:
            step = (1, -math.tan(share(values[0], 0)), 0, 1, 0, 0)
        elif name == "matrix" and len(values) == 6:
            step = (*(share(v, 0) for v in values[:4]), length(values[4]), length(values[5]))
        else:
            continue
        matrix = paths.then(matrix, step)
    return matrix


def _color(text: str | None, usual: str) -> str:
    return text if re.fullmatch(r"#[0-9a-fA-F]{6}", text or "") else usual


def _stops(stops) -> str:
    return "".join(f'<stop offset="{n(min(max(at, 0), 1))}" stop-color="{color}"{f" stop-opacity={chr(34)}{n(seen)}{chr(34)}" if seen < 1 else ""}/>'
                   for at, color, seen in stops)


def _text_css(text: dict[str, str], faces: dict[str, str], outer: dict[str, str]) -> str:
    css = []
    family = text.get("font-family") or faces.get(text.get("font-name", ""), text.get("font-name"))
    if family:
        css.append("font-family: '" + re.sub(r"[^\w .-]", "", family.split(",")[0].strip("'\" ")) + "', sans-serif")
    size = text.get("font-size")
    if size:
        css.append(f"font-size: {share(size, 1)}em" if size.endswith("%") else f"font-size: {n(length(size, 4.2) / UNITS['pt'])}pt")
    for name in ("font-weight", "font-style", "letter-spacing", "text-transform", "font-variant"):
        if text.get(name) and re.fullmatch(r"[\w.%-]+", text[name]):
            css.append(f"{name}: {text[name]}")
    if text.get("color"):
        css.append(f"color: {_color(text['color'], '#000000')}")
    if _color(text.get("background-color"), "") and outer:
        css.append(f"background: {text['background-color']}")
    lines = [shown for name, shown in (("text-underline-style", "underline"), ("text-line-through-style", "line-through"))
             if text.get(name, "none") != "none"]
    if lines:
        css.append("text-decoration: " + " ".join(lines))
    raised = text.get("text-position", "").split()
    if raised and raised[0] not in ("0%", "0"):
        up = 0.35 if raised[0] == "super" else -0.2 if raised[0] == "sub" else share(raised[0], 0)
        css.append(f"vertical-align: {n(up)}em; font-size: {n(share(raised[1], 0.6) if len(raised) > 1 else 0.6)}em")
        css = [c for c in css if not (c.startswith("font-size") and c.endswith("pt"))] if outer.get("font-size") == size or not size else css
    return "".join(part + ";" for part in css)


def _paragraph_css(paragraph: dict[str, str]) -> str:
    css = []
    align = {"start": "left", "end": "right"}.get(paragraph.get("text-align"), paragraph.get("text-align"))
    if align in ("left", "right", "center", "justify"):
        css.append(f"text-align: {align}")
    for side in ("left", "right", "top", "bottom"):
        margin = length(paragraph.get(f"margin-{side}") or paragraph.get("margin"))
        if margin:
            css.append(f"margin-{side}: {n(margin)}mm")
    indent = length(paragraph.get("text-indent"))
    if indent:
        css.append(f"text-indent: {n(indent)}mm")
    height = paragraph.get("line-height", "")
    if height.endswith("%"):
        css.append(f"line-height: {n(share(height, 1) * 1.17)}")
    elif length(height):
        css.append(f"line-height: {n(length(height))}mm")
    return "".join(part + ";" for part in css)
