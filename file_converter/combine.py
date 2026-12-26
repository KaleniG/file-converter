"""Puts several pictures into one document, a page for each."""

import base64
import os
from xml.sax.saxutils import escape

from . import images
from .options import Options
from .probe import Source, probe
from .tools import Control, ConversionError

A4, PICTURE = "a4", "picture"
DOCUMENTS = [("pdf", "PDF"), ("docx", "Word"), ("odt", "ODT")]
MARGIN = 1.5  # centimeters
MAX_PAGE = 55.0  # Word doesn't allow larger pages
DPI = 150


def convert(sources: list[Source], target: str, options: Options, out: str, work: str, control: Control):
    pages = []
    for number, source in enumerate(sources):
        folder = os.path.join(work, f"picture-{number:04}")
        os.mkdir(folder)
        pages += images.pages(source, options, folder, control)
        control.on_progress(0.8 * (number + 1) / len(sources))
    if target == "pdf":
        command = ["img2pdf", "--rotation=ifvalid", "-o", out]
        if options.page == A4:
            command += ["--pagesize", "A4", "--border", f"{MARGIN}cm:{MARGIN}cm", "--fit", "into", "--auto-orient"]
        if options.strip_metadata:
            command.append("--nodate")
        control.run(command + pages)
        return
    flat = os.path.join(work, "pictures.fodt")
    with open(flat, "w") as file:
        file.write(_document(pages, options, control))
    from .documents import office

    os.replace(office(flat, target, os.path.join(work, "office"), control), out)


def check(sources: list[Source], target: str, out: str, control: Control):
    made = probe(out, control)
    if made.error or target == "pdf" and made.count != sum(max(1, s.pages) for s in sources):
        raise ConversionError("The new document can't be read back.")


def _document(pages: list[str], options: Options, control: Control) -> str:
    """A flat OpenDocument text with a picture on every page."""
    layouts, masters, styles, body = [], [], [], []
    for number, page in enumerate(pages):
        width, height = map(int, control.run(["magick", "identify", "-ping", "-format", "%w %h", page]).split()[:2])
        if options.page == A4:
            paper = (29.7, 21.0) if width > height else (21.0, 29.7)
            # A little less high than the page, or the line around it flows over.
            room, margin = (paper[0] - 2 * MARGIN, paper[1] - 2 * MARGIN - 0.6), MARGIN
            scale = min(room[0] / width, room[1] / height)
        else:
            scale = min(2.54 / DPI, MAX_PAGE / max(width, height))
            paper, margin = (width * scale, height * scale + 0.6), 0
        size = width * scale, height * scale
        layouts.append(
            f'<style:page-layout style:name="L{number}"><style:page-layout-properties fo:page-width="{paper[0]:.3f}cm" '
            f'fo:page-height="{paper[1]:.3f}cm" fo:margin="{margin}cm" '
            f'style:print-orientation="{"landscape" if paper[0] > paper[1] else "portrait"}"/></style:page-layout>')
        masters.append(f'<style:master-page style:name="M{number}" style:page-layout-name="L{number}"/>')
        styles.append(
            f'<style:style style:name="P{number}" style:family="paragraph" style:master-page-name="M{number}">'
            '<style:paragraph-properties fo:text-align="center" fo:margin="0cm"/><style:text-properties fo:font-size="2pt"/></style:style>')
        with open(page, "rb") as file:
            data = base64.b64encode(file.read()).decode()
        body.append(
            f'<text:p text:style-name="P{number}"><draw:frame draw:name="Picture {number + 1}" text:anchor-type="as-char" '
            f'svg:width="{size[0]:.3f}cm" svg:height="{size[1]:.3f}cm"><draw:image><office:binary-data>{data}'
            f'</office:binary-data></draw:image><svg:title>{escape(os.path.basename(page))}</svg:title></draw:frame></text:p>')
    spaces = " ".join(f'xmlns:{p}="urn:oasis:names:tc:opendocument:xmlns:{n}:1.0"' for p, n in (
        ("office", "office"), ("style", "style"), ("text", "text"), ("draw", "drawing"),
        ("fo", "xsl-fo-compatible"), ("svg", "svg-compatible")))
    return (f'<?xml version="1.0" encoding="UTF-8"?><office:document {spaces} office:version="1.3" '
            'office:mimetype="application/vnd.oasis.opendocument.text"><office:automatic-styles>'
            f'{"".join(layouts)}{"".join(styles)}</office:automatic-styles><office:master-styles>{"".join(masters)}'
            f'</office:master-styles><office:body><office:text>{"".join(body)}</office:text></office:body></office:document>')
