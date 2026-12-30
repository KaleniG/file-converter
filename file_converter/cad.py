"""Technical drawings (DXF), with ezdxf. Run as a program of its own:

  python -m file_converter.cad FILE.dxf NEW-FILE.svg [FOLDER WITH FONTS...]
"""

import logging
import sys

from ezdxf import DXFError, bbox, recover
from ezdxf.addons.drawing import Frontend, RenderContext, config, layout, svg
from ezdxf.fonts import fonts

PAPER = 297, 210  # A4
MARGIN = 7


def draw(path: str, out: str, folders: list[str]):
    try:
        document, _ = recover.readfile(path)
    except (OSError, DXFError, ValueError) as error:
        raise SystemExit("This drawing can't be read.") from error
    fonts.font_manager.clear()
    fonts.font_manager.build(folders, support_dirs=False)
    space = document.modelspace()
    if not len(space):  # everything is on the sheets for printing
        space = next((sheet for name in document.layout_names_in_taborder() if len(sheet := document.layout(name))), space)
    if not len(space):
        raise SystemExit("There is nothing in this drawing.")
    backend = svg.SVGBackend()
    looks = config.Configuration(background_policy=config.BackgroundPolicy.WHITE, color_policy=config.ColorPolicy.COLOR,
                                 lineweight_policy=config.LineweightPolicy.ABSOLUTE, min_lineweight=0.05)
    Frontend(RenderContext(document), backend, config=looks).draw_layout(space)
    box = bbox.extents(space, fast=True)
    wide = not box.has_data or box.size.x >= box.size.y
    page = layout.Page(*(PAPER if wide else PAPER[::-1]), layout.Units.mm, layout.Margins.all(MARGIN))
    try:
        drawing = backend.get_string(page, settings=layout.Settings(fit_page=True))
    except ValueError as error:  # no size
        raise SystemExit("There are only solid bodies in this drawing, which can't be shown on paper.") from error
    with open(out, "w", encoding="utf-8") as file:
        file.write(drawing)


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    draw(sys.argv[1], sys.argv[2], sys.argv[3:])
