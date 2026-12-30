"""Windows metafiles, and drawings that become OpenDocument ones."""

import base64
import html
import re
import struct
import zipfile
from xml.etree import ElementTree
from xml.sax.saxutils import escape

from . import paths
from .tools import ConversionError

# ── Metafiles ─────────────────────────────────────────────────────────────
TWIPS = 1440  # in an inch


def metafile_size(path: str) -> tuple[str, float, float] | None:
    """(emf or wmf, width and height in millimeters), or None when it doesn't say."""
    with open(path, "rb") as file:
        data = file.read(4096)
    if data[:4] == b"\1\0\0\0" and data[40:44] == b" EMF":
        left, top, right, bottom = struct.unpack("<4i", data[24:40])
        width, height = abs(right - left) / 100, abs(bottom - top) / 100
        if not width or not height:  # then by its pixels
            left, top, right, bottom = struct.unpack("<4i", data[8:24])
            width, height = (abs(right - left) + 1) * 25.4 / 96, (abs(bottom - top) + 1) * 25.4 / 96
        return "emf", width, height
    if data[:4] == b"\xd7\xcd\xc6\x9a":
        left, top, right, bottom, inch = struct.unpack("<4hH", data[6:16])
        return ("wmf", abs(right - left) / (inch or TWIPS) * 25.4, abs(bottom - top) / (inch or TWIPS) * 25.4) if right != left and bottom != top else None
    return None


def guessed_size(path: str) -> tuple[str, float, float]:
    """Of an old metafile that doesn't say how large it is: 15 cm wide, and as high
    as its window is compared to that."""
    with open(path, "rb") as file:
        data = file.read()
    at, width, height = 18, 4, 3
    while at + 10 <= len(data):
        size, kind = struct.unpack("<IH", data[at:at + 6])
        if kind == 0x020C:  # SetWindowExt
            height, width = struct.unpack("<2h", data[at + 6:at + 10])
            break
        if size < 3:
            break
        at += 2 * size
    return "wmf", 150, 150 * min(max(abs(height or 3) / abs(width or 4), 0.05), 20)


SPACES = ('xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
          'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"')
RELATION = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PACKAGE = "http://schemas.openxmlformats.org/package/2006"
KIND = "application/vnd.openxmlformats-officedocument"
TREE = '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>'
COLORS = "".join(f"<a:{name}><a:srgbClr val=\"{color}\"/></a:{name}>" for name, color in (
    ("dk1", "000000"), ("lt1", "FFFFFF"), ("dk2", "444444"), ("lt2", "EEEEEE"), ("accent1", "4472C4"), ("accent2", "ED7D31"), ("accent3", "A5A5A5"),
    ("accent4", "FFC000"), ("accent5", "5B9BD5"), ("accent6", "70AD47"), ("hlink", "0563C1"), ("folHlink", "954F72")))
FACE = '<a:latin typeface="Arial"/><a:ea typeface=""/><a:cs typeface=""/>'
PLAIN = '<a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
THEME = (f'<a:theme xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" name="Plain"><a:themeElements><a:clrScheme name="Plain">{COLORS}</a:clrScheme>'
         f'<a:fontScheme name="Plain"><a:majorFont>{FACE}</a:majorFont><a:minorFont>{FACE}</a:minorFont></a:fontScheme><a:fmtScheme name="Plain">'
         f'<a:fillStyleLst>{PLAIN * 3}</a:fillStyleLst><a:lnStyleLst>{f"<a:ln>{PLAIN}</a:ln>" * 3}</a:lnStyleLst><a:effectStyleLst>'
         f'{"<a:effectStyle><a:effectLst/></a:effectStyle>" * 3}</a:effectStyleLst><a:bgFillStyleLst>{PLAIN * 3}</a:bgFillStyleLst></a:fmtScheme></a:themeElements></a:theme>')


def on_a_slide(path: str, kind: str, width: float, height: float, out: str):
    """A presentation with nothing but this picture: ONLYOFFICE draws metafiles in documents."""
    shrink = min(1.0, 1400 / max(width, height))
    wide, high = (max(int(v * shrink * 36000), 36000) for v in (width, height))

    def relations(*items):
        return f'<Relationships xmlns="{PACKAGE}/relationships">' + "".join(
            f'<Relationship Id="rId{i}" Type="{RELATION}/{what}" Target="{target}"/>' for i, (what, target) in enumerate(items, 1)) + "</Relationships>"

    kinds = "".join(f'<Override PartName="/ppt/{part}.xml" ContentType="{KIND}.{what}+xml"/>' for part, what in (
        ("presentation", "presentationml.presentation.main"), ("slides/slide1", "presentationml.slide"), ("theme/theme1", "theme"),
        ("slideLayouts/slideLayout1", "presentationml.slideLayout"), ("slideMasters/slideMaster1", "presentationml.slideMaster")))
    names = " ".join(f'{a}="{b}"' for a, b in (("bg1", "lt1"), ("tx1", "dk1"), ("bg2", "lt2"), ("tx2", "dk2"), *((f"accent{i}", f"accent{i}") for i in range(1, 7)),
                                               ("hlink", "hlink"), ("folHlink", "folHlink")))
    parts = {
        "[Content_Types].xml": f'<Types xmlns="{PACKAGE}/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                               f'<Default Extension="xml" ContentType="application/xml"/><Default Extension="{kind}" ContentType="image/x-{kind}"/>{kinds}</Types>',
        "_rels/.rels": relations(("officeDocument", "ppt/presentation.xml")),
        "ppt/presentation.xml": f'<p:presentation {SPACES}><p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst><p:sldIdLst>'
                                f'<p:sldId id="256" r:id="rId2"/></p:sldIdLst><p:sldSz cx="{wide}" cy="{high}"/><p:notesSz cx="6858000" cy="9144000"/></p:presentation>',
        "ppt/_rels/presentation.xml.rels": relations(("slideMaster", "slideMasters/slideMaster1.xml"), ("slide", "slides/slide1.xml"), ("theme", "theme/theme1.xml")),
        "ppt/theme/theme1.xml": THEME,
        "ppt/slideMasters/slideMaster1.xml": f'<p:sldMaster {SPACES}><p:cSld><p:spTree>{TREE}</p:spTree></p:cSld><p:clrMap {names}/><p:sldLayoutIdLst>'
                                             f'<p:sldLayoutId id="2147483649" r:id="rId1"/></p:sldLayoutIdLst></p:sldMaster>',
        "ppt/slideMasters/_rels/slideMaster1.xml.rels": relations(("slideLayout", "../slideLayouts/slideLayout1.xml"), ("theme", "../theme/theme1.xml")),
        "ppt/slideLayouts/slideLayout1.xml": f'<p:sldLayout {SPACES} type="blank"><p:cSld><p:spTree>{TREE}</p:spTree></p:cSld></p:sldLayout>',
        "ppt/slideLayouts/_rels/slideLayout1.xml.rels": relations(("slideMaster", "../slideMasters/slideMaster1.xml")),
        "ppt/slides/slide1.xml": f'<p:sld {SPACES}><p:cSld><p:spTree>{TREE}<p:pic><p:nvPicPr><p:cNvPr id="2" name="Picture"/><p:cNvPicPr/><p:nvPr/></p:nvPicPr>'
                                 f'<p:blipFill><a:blip r:embed="rId2"/><a:stretch><a:fillRect/></a:stretch></p:blipFill><p:spPr><a:xfrm><a:off x="0" y="0"/>'
                                 f'<a:ext cx="{wide}" cy="{high}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr></p:pic></p:spTree></p:cSld></p:sld>',
        "ppt/slides/_rels/slide1.xml.rels": relations(("slideLayout", "../slideLayouts/slideLayout1.xml"), ("image", f"../media/image1.{kind}")),
    }
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as package:
        for name, text in parts.items():
            package.writestr(name, '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n' + text)
        package.write(path, f"ppt/media/image1.{kind}")


# ── To OpenDocument ───────────────────────────────────────────────────────
POINT = 2540 / 72  # in hundredths of a millimeter
NAMES = " ".join(f'xmlns:{p}="urn:oasis:names:tc:opendocument:xmlns:{n}:1.0"' for p, n in (
    ("office", "office"), ("style", "style"), ("text", "text"), ("draw", "drawing"), ("fo", "xsl-fo-compatible"), ("svg", "svg-compatible"),
    ("manifest", "manifest"))) + ' xmlns:xlink="http://www.w3.org/1999/xlink"'
PAGE_LOOK = '<style:style style:name="dp" style:family="drawing-page"/>'
GRAPHICS = "application/vnd.oasis.opendocument.graphics"


class _Page:
    """Shapes out of an SVG as Poppler writes it."""

    def __init__(self, svg: str, styles: dict[str, str], pictures: list[tuple[str, bytes]]):
        root = ElementTree.parse(svg).getroot()
        self.styles, self.pictures = styles, pictures
        self.parts = {item.get("id"): item for item in root.iter() if item.get("id")}
        view = [float(v) for v in root.get("viewBox", "0 0 595 842").split()]
        self.width, self.height = view[2] * POINT, view[3] * POINT
        self.shapes: list[str] = []
        self._group(root, (POINT, 0, 0, POINT, -view[0] * POINT, -view[1] * POINT), {})

    def _group(self, parent, matrix, looks):
        for item in parent:
            kind = item.tag.rpartition("}")[2] if isinstance(item.tag, str) else ""
            if kind in ("defs", "clipPath", "mask", "pattern", "linearGradient", "radialGradient", "filter", ""):
                continue
            here = paths.then(_matrix(item.get("transform")), matrix)
            look = {**looks, **{k: v for k, v in item.attrib.items() if k.startswith(("fill", "stroke", "opacity"))}, **_css(item.get("style"))}
            if kind == "g":
                glyphs = [part for part in item if part.tag.endswith("}use") and self._used(part) is not None]
                if glyphs and len(glyphs) == len(item) and all(not self._used(part).tag.endswith("}image") for part in glyphs):
                    self._letters(glyphs, here, look)
                else:
                    self._group(item, here, look)
            elif kind == "path":
                self._shape(paths.transform(paths.parse(item.get("d", "")), here), look, here)
            elif kind == "rect":
                x, y, width, height = (float(item.get(name, 0)) for name in ("x", "y", "width", "height"))
                self._shape(paths.transform(paths.rectangle(x, y, width, height), here), look, here)
            elif kind == "image":
                self._picture(item, here)
            elif kind == "use":
                target = self._used(item)
                if target is not None:
                    moved = paths.then((1, 0, 0, 1, float(item.get("x", 0)), float(item.get("y", 0))), here)
                    if target.tag.endswith("}image"):
                        self._picture(target, moved)
                    else:
                        self._group([target], moved, look)

    def _used(self, item):
        name = next((v for k, v in item.items() if k.endswith("href")), "")
        return self.parts.get(name.removeprefix("#"))

    def _letters(self, glyphs, matrix, look):
        outline = []
        for part in glyphs:
            moved = paths.then((1, 0, 0, 1, float(part.get("x", 0)), float(part.get("y", 0))), matrix)
            for shape in self._used(part).iter():
                if shape.get("d"):
                    outline += paths.transform(paths.parse(shape.get("d")), moved)
        self._shape(outline, look, matrix)

    def _shape(self, path, look, matrix):
        x, y, width, height = paths.bounds(path)
        if not path or not width and not height:
            return
        if look.get("fill", "#000000") != "none":  # LibreOffice only fills closed shapes
            closed = paths.close(path)
            if closed != path and look.get("stroke", "none") != "none":
                self._shape(closed, {**look, "stroke": "none"}, matrix)
                look = {**look, "fill": "none"}
            else:
                path = closed
        inside = paths.transform(path, (1, 0, 0, 1, -x, -y))
        self.shapes.append(f'<draw:path draw:style-name="{self._style(look, matrix)}" svg:x="{x / 1000:.3f}cm" svg:y="{y / 1000:.3f}cm" '
                           f'svg:width="{max(width, 1) / 1000:.3f}cm" svg:height="{max(height, 1) / 1000:.3f}cm" '
                           f'svg:viewBox="0 0 {max(round(width), 1)} {max(round(height), 1)}" svg:d="{paths.text(inside, 0)}"/>')

    def _style(self, look, matrix) -> str:
        whole = _share(look.get("opacity"))
        looks = []
        fill = _hex(look.get("fill", "#000000"), self.parts)
        if fill:
            looks.append(f'draw:fill="solid" draw:fill-color="{fill}" draw:opacity="{round(100 * whole * _share(look.get("fill-opacity")))}%"')
            looks.append(f'svg:fill-rule="{"evenodd" if look.get("fill-rule") == "evenodd" else "nonzero"}"')
        else:
            looks.append('draw:fill="none"')
        stroke = _hex(look.get("stroke", "none"), self.parts)
        if stroke:
            scale = abs(matrix[0] * matrix[3] - matrix[1] * matrix[2]) ** 0.5
            looks.append(f'draw:stroke="solid" svg:stroke-color="{stroke}" svg:stroke-width="{float(look.get("stroke-width", 1)) * scale / 1000:.4f}cm" '
                         f'svg:stroke-opacity="{round(100 * whole * _share(look.get("stroke-opacity")))}%" '
                         f'draw:stroke-linejoin="{look.get("stroke-linejoin", "miter")}" svg:stroke-linecap="{look.get("stroke-linecap", "butt")}"')
        else:
            looks.append('draw:stroke="none"')
        return self.styles.setdefault(" ".join(looks), f"gr{len(self.styles) + 1}")

    def _picture(self, item, matrix):
        data = next((v for k, v in item.items() if k.endswith("href")), "")
        match = re.match(r"data:image/(png|jpeg);base64,(.*)", data, re.S)
        if not match:
            return
        name = f"Pictures/{len(self.pictures) + 1}.{'jpg' if match[1] == 'jpeg' else 'png'}"
        self.pictures.append((name, base64.b64decode(match[2])))
        a, b, c, d, e, f = matrix
        width, height = float(item.get("width", 1)), float(item.get("height", 1))
        looks = self.styles.setdefault('draw:fill="none" draw:stroke="none"', f"gr{len(self.styles) + 1}")
        moves = f'draw:transform="matrix({a:.5f} {b:.5f} {c:.5f} {d:.5f} {e / 1000:.4f}cm {f / 1000:.4f}cm)"'
        place = f'svg:width="{width / 1000:.5f}cm" svg:height="{height / 1000:.5f}cm" {moves}'
        if not b and not c and a > 0 and d > 0:
            place = f'svg:x="{e / 1000:.3f}cm" svg:y="{f / 1000:.3f}cm" svg:width="{width * a / 1000:.3f}cm" svg:height="{height * d / 1000:.3f}cm"'
        self.shapes.append(f'<draw:frame draw:style-name="{looks}" {place}><draw:image xlink:href="{name}" xlink:type="simple"/></draw:frame>')


def to_odg(pages: list[str], title: str, out: str):
    """SVG files, one for each page, as an OpenDocument drawing. Letters become shapes."""
    styles: dict[str, str] = {}
    pictures: list[tuple[str, bytes]] = []
    try:
        made = [_Page(svg, styles, pictures) for svg in pages]
    except (ElementTree.ParseError, ValueError) as error:
        raise ConversionError("This drawing is too unusual to become an OpenDocument one.") from error
    layouts = "".join(f'<style:page-layout style:name="L{i}"><style:page-layout-properties fo:margin-top="0cm" fo:margin-bottom="0cm" fo:margin-left="0cm" fo:margin-right="0cm" fo:page-width="{p.width / 1000:.3f}cm" '
                      f'fo:page-height="{p.height / 1000:.3f}cm" style:print-orientation="{"landscape" if p.width > p.height else "portrait"}"/></style:page-layout>'
                      for i, p in enumerate(made, 1))
    masters = "".join(f'<style:master-page style:name="M{i}" style:page-layout-name="L{i}" draw:style-name="dp"/>' for i in range(1, len(made) + 1))
    looks = "".join(f'<style:style style:name="{name}" style:family="graphic"><style:graphic-properties {look}/></style:style>' for look, name in styles.items())
    body = "".join(f'<draw:page draw:name="Page {i}" draw:style-name="dp" draw:master-page-name="M{i}">{"".join(p.shapes)}</draw:page>' for i, p in enumerate(made, 1))
    head = '<?xml version="1.0" encoding="UTF-8"?>\n'
    parts = {
        "content.xml": f'<office:document-content {NAMES} office:version="1.3"><office:automatic-styles>{PAGE_LOOK}{looks}</office:automatic-styles>'
                       f'<office:body><office:drawing>{body}</office:drawing></office:body></office:document-content>',
        "styles.xml": f'<office:document-styles {NAMES} office:version="1.3"><office:styles/><office:automatic-styles>{PAGE_LOOK}{layouts}</office:automatic-styles>'
                      f'<office:master-styles>{masters}</office:master-styles></office:document-styles>',
        "meta.xml": f'<office:document-meta {NAMES} xmlns:dc="http://purl.org/dc/elements/1.1/" office:version="1.3"><office:meta><dc:title>{escape(title)}</dc:title>'
                    "</office:meta></office:document-meta>",
    }
    files = "".join(f'<manifest:file-entry manifest:full-path="{html.escape(name)}" manifest:media-type="{kind}"/>' for name, kind in (
        ("/", GRAPHICS), *((name, "text/xml") for name in parts), *((name, "image/png" if name.endswith("png") else "image/jpeg") for name, _ in pictures)))
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as package:
        package.writestr("mimetype", GRAPHICS, zipfile.ZIP_STORED)
        for name, text in parts.items():
            package.writestr(name, head + text)
        for name, data in pictures:
            package.writestr(name, data)
        package.writestr("META-INF/manifest.xml", f'{head}<manifest:manifest {NAMES} manifest:version="1.3">{files}</manifest:manifest>')


def _matrix(text: str | None) -> paths.Matrix:
    matrix = paths.SAME
    for name, inside in reversed(re.findall(r"(\w+)\(([^)]*)\)", text or "")):
        values = [float(v) for v in re.split(r"[\s,]+", inside.strip())]
        if name == "matrix":
            matrix = paths.then(matrix, tuple(values))
        elif name == "translate":
            matrix = paths.then(matrix, (1, 0, 0, 1, values[0], values[1] if len(values) > 1 else 0))
        elif name == "scale":
            matrix = paths.then(matrix, (values[0], 0, 0, values[-1], 0, 0))
    return matrix


def _css(text: str | None) -> dict[str, str]:
    return {name.strip(): value.strip() for name, _, value in (part.partition(":") for part in (text or "").split(";")) if value}


def _share(text: str | None) -> float:
    return float(text) if text else 1.0


def _hex(text: str, parts) -> str | None:
    """A color as #rrggbb. Of a gradient the first one, since only plain areas are written."""
    text = text.strip()
    if text.startswith("url("):
        item = parts.get(re.sub(r"[^\w-]", "", text[4:-1]))
        stop = next((s for s in item.iter() if s.tag.endswith("}stop")), None) if item is not None else None
        return _hex(_css(stop.get("style")).get("stop-color") or stop.get("stop-color", "#808080"), parts) if stop is not None else None
    if re.fullmatch(r"#[0-9a-fA-F]{6}", text):
        return text
    if re.fullmatch(r"#[0-9a-fA-F]{3}", text):
        return "#" + "".join(2 * c for c in text[1:])
    match = re.fullmatch(r"rgb\(\s*([\d.]+)(%?)\s*,\s*([\d.]+)%?\s*,\s*([\d.]+)%?\s*\)", text)
    if match:
        factor = 2.55 if match[2] else 1
        return "#" + "".join(f"{min(255, round(float(match[i]) * factor)):02x}" for i in (1, 3, 4))
    return {"black": "#000000", "white": "#ffffff"}.get(text)
