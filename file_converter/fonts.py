"""Fonts, with fontTools. Run as a program of its own:

  python -m file_converter.fonts info FILE
  python -m file_converter.fonts convert FILE NEW-FILE {ttf,otf,woff,woff2}
"""

import json
import sys

from fontTools.fontBuilder import FontBuilder
from fontTools.pens.cu2quPen import Cu2QuPen
from fontTools.pens.qu2cuPen import Qu2CuPen
from fontTools.pens.t2CharStringPen import T2CharStringPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont, newTable

# Instructions for TrueType outlines, of no use for others.
HINTS = ("cvt ", "fpgm", "prep", "gasp", "hdmx", "LTSH", "VDMX", "cvar")


def describe(path: str) -> dict:
    font = TTFont(path, fontNumber=0, lazy=True)
    return {
        "name": font["name"].getBestFullName() or "",
        "glyphs": font["maxp"].numGlyphs,
        "variable": "fvar" in font,
        "outlines": "cubic" if "CFF " in font or "CFF2" in font else "quadratic" if "glyf" in font else "",
    }


def convert(path: str, out: str, target: str):
    font = TTFont(path, fontNumber=0)
    if target in ("woff", "woff2"):  # the same font, packed
        font.flavor = target
    else:
        font.flavor = None
        if target == "ttf" and "glyf" not in font:
            _to_quadratic(font)
        elif target == "otf" and "glyf" in font:
            _to_cubic(font)
    font.save(out)


def _refuse_variable(font: TTFont):
    if "fvar" in font:
        raise ValueError("This is a variable font. Its shapes can't be turned into the other kind.")


def _to_quadratic(font: TTFont):
    _refuse_variable(font)
    if "CFF " not in font:
        raise ValueError("This font has no outlines to convert.")
    order, glyphs = font.getGlyphOrder(), {}
    glyph_set = font.getGlyphSet()
    for name in order:
        pen = TTGlyphPen(glyph_set)
        glyph_set[name].draw(Cu2QuPen(pen, font["head"].unitsPerEm / 1000, reverse_direction=True))
        glyphs[name] = pen.glyph()
    font["loca"] = newTable("loca")
    font["glyf"] = glyf = newTable("glyf")
    glyf.glyphOrder, glyf.glyphs = order, glyphs
    for name in order:
        glyphs[name].recalcBounds(glyf)
        width, _ = font["hmtx"][name]
        font["hmtx"][name] = (width, getattr(glyphs[name], "xMin", 0))
    del font["CFF "]
    if "VORG" in font:
        del font["VORG"]
    maxp = font["maxp"]
    maxp.tableVersion = 0x00010000
    for field in ("maxZones", "maxTwilightPoints", "maxStorage", "maxFunctionDefs", "maxInstructionDefs", "maxStackElements",
                  "maxSizeOfInstructions", "maxComponentElements", "maxPoints", "maxContours", "maxCompositePoints",
                  "maxCompositeContours", "maxComponentDepth"):
        setattr(maxp, field, 1 if field == "maxZones" else 0)
    font["post"].formatType = 2.0
    font["post"].extraNames, font["post"].mapping = [], {}
    font.sfntVersion = "\000\001\000\000"


def _to_cubic(font: TTFont):
    _refuse_variable(font)
    glyph_set, strings = font.getGlyphSet(), {}
    for name in font.getGlyphOrder():
        pen = T2CharStringPen(font["hmtx"][name][0], glyph_set)
        glyph_set[name].draw(Qu2CuPen(pen, font["head"].unitsPerEm / 1000, all_cubic=True, reverse_direction=True))
        strings[name] = pen.getCharString()
    names = font["name"]
    ps_name = names.getDebugName(6) or "Font"
    for table in ("glyf", "loca", *HINTS):
        if table in font:
            del font[table]
    FontBuilder(font=font).setupCFF(
        ps_name, {"FullName": names.getDebugName(4) or ps_name, "FamilyName": names.getDebugName(1) or ps_name}, strings, {})
    font["maxp"].tableVersion = 0x00005000
    font["post"].formatType = 3.0
    font.sfntVersion = "OTTO"


if __name__ == "__main__":
    try:
        if sys.argv[1] == "info":
            print(json.dumps(describe(sys.argv[2])))
        else:
            convert(*sys.argv[2:5])
    except ValueError as error:
        sys.exit(str(error))
