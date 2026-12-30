"""Presentations in PowerPoint's old format, which ONLYOFFICE only reads. The
writing is done by ppt/SavePpt.java, with pictures of the slides from here."""

import os
import re
import zipfile
from xml.parsers import expat

from . import office
from .tools import Control

WIDTH = 1600  # pixels


def save_ppt(path: str, out: str, folder: str, control: Control):
    """From a PPTX."""
    pictures = os.path.join(folder, "slides")
    os.mkdir(pictures)
    empty = os.path.join(folder, "ground.pptx")
    _without_shapes(path, empty)
    for source, name in ((path, "slide"), (empty, "ground")):
        pdf = office.convert(source, "pdf", os.path.join(folder, f"{name}.pdf"), folder, control)
        control.run(["pdftoppm", "-png", "-scale-to-x", str(WIDTH), "-scale-to-y", "-1", pdf, os.path.join(pictures, name)])
    for file in os.listdir(pictures):  # slide-01.png
        plain = re.sub(r"-0+(\d)", r"-\1", file)
        if plain != file:
            os.rename(os.path.join(pictures, file), os.path.join(pictures, plain))
    control.run(["save-ppt", path, out, pictures])


def _without_shapes(path: str, out: str):
    """The same slides with nothing on them but what comes from their masters."""
    with zipfile.ZipFile(path) as old, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as new:
        for item in old.infolist():
            data = old.read(item)
            if re.fullmatch(r"ppt/slides/[^/]+\.xml", item.filename):
                first, last = _shapes(data)
                data = data[:first] + data[last:]
            new.writestr(item.filename, data)


def _shapes(data: bytes) -> tuple[int, int]:
    """Where the shapes begin and end. Cut out like this, the rest stays as it is:
    ONLYOFFICE doesn't understand it with other prefixes."""
    parser = expat.ParserCreate()
    path, children, place = [], 0, [0, 0]

    def start(name, _):
        nonlocal children
        if path and path[-1].endswith("spTree") and len(path) == 3:
            children += 1
            if children == 3:  # the first two are about all of them
                place[0] = parser.CurrentByteIndex
        path.append(name)

    def end(name):
        path.pop()
        if len(path) == 2 and name.endswith("spTree"):
            place[1] = parser.CurrentByteIndex

    parser.StartElementHandler, parser.EndElementHandler = start, end
    parser.Parse(data, True)
    return (place[0], place[1]) if place[0] else (0, 0)
