"""How documents get from one format to another: the programs to run, in order.
Some conversions go through a format in between."""

import functools
import shutil

OFFICE, OLD_SLIDES, PANDOC, WEASYPRINT, PDF2DOCX, POPPLER, CALIBRE, TEXT = (
    "office", "old_slides", "pandoc", "weasyprint", "pdf2docx", "poppler", "calibre", "text")
GHOSTSCRIPT, XPS, DWG, DXF, FOREIGN, DRAWING, METAFILE, SHAPES, FONTS, ASSIMP, ARCHIVER, DATA = (
    "ghostscript", "xps", "dwg", "dxf", "foreign", "drawing", "metafile", "shapes", "fonts", "assimp", "archiver", "data")

# What each is called, and the command it needs ("" for none).
TOOLS = {
    OFFICE: ("ONLYOFFICE", "x2t"),
    OLD_SLIDES: ("Apache POI", "save-ppt"),
    PANDOC: ("Pandoc", "pandoc"),
    WEASYPRINT: ("WeasyPrint", "weasyprint"),
    PDF2DOCX: ("pdf2docx", "pdf2docx"),
    POPPLER: ("Poppler", "pdftotext"),
    CALIBRE: ("Calibre", "ebook-convert"),
    TEXT: ("", ""),
    GHOSTSCRIPT: ("Ghostscript", "gs"),
    XPS: ("libgxps", "xpstopdf"),
    DWG: ("LibreDWG", "dwg2dxf"),
    DXF: ("ezdxf", ""),
    FOREIGN: ("libvisio, libmspub and libcdr", "vsd2odg"),
    DRAWING: ("WeasyPrint", "weasyprint"),
    METAFILE: ("ONLYOFFICE, libwmf and libemf2svg", "wmf2svg"),
    SHAPES: ("Poppler", "pdftocairo"),
    FONTS: ("fontTools", ""),
    ASSIMP: ("Assimp", "assimp"),
    ARCHIVER: ("libarchive", "bsdtar"),
    DATA: ("", ""),
}

TEXTS = {"docx", "doc", "odt", "rtf", "md", "html", "txt", "pages"}
SHEETS = {"xlsx", "xls", "ods", "csv", "tsv", "numbers"}
SLIDES = {"pptx", "ppt", "odp", "key"}
EBOOKS = {"epub", "mobi", "azw3", "fb2"}
DRAWINGS = {"ai", "eps", "vsd", "pub", "cdr", "dwg", "dxf", "odg", "emf"}
FONT_FILES = {"ttf", "otf", "woff", "woff2", "ttc"}
MODELS = {"stl", "obj", "glb", "gltf", "ply", "dae", "3mf", "fbx", "3ds", "x3d"}
ARCHIVES = {"zip", "7z", "tar.gz", "tar.xz", "tar.zst", "tar.bz2", "tar", "rar"}
DATA_FILES = {"json", "yaml", "toml", "xml"}

Step = tuple[str, str]  # (program, the format it makes)


def route(source: str, target: str) -> list[Step]:
    """Raises KeyError when there is no way."""
    if source in DATA_FILES or source in ("csv", "tsv") and target in DATA_FILES:
        return [(DATA, target)]
    if source in DRAWINGS:
        return _from_drawing(source, target)
    if source == "xps":
        return [(XPS, "pdf")] + ([] if target == "pdf" else route("pdf", target))
    for files, tool in ((FONT_FILES, FONTS), (MODELS, ASSIMP), (ARCHIVES, ARCHIVER)):
        if source in files:
            return [(tool, target)]
    if source in TEXTS:
        return _from_text(source, target)
    if source in SLIDES and target in ("jpg", "png"):
        return [(OFFICE, "pdf"), (POPPLER, target)]
    if source in SLIDES and target == "ppt":
        return ([] if source == "pptx" else [(OFFICE, "pptx")]) + [(OLD_SLIDES, "ppt")]
    if source in SHEETS or source in SLIDES:
        return [(OFFICE, target)]
    if source in EBOOKS:
        return [(CALIBRE, target)]
    if source == "pdf":
        return {
            "docx": [(PDF2DOCX, "docx")],
            "odt": [(PDF2DOCX, "docx"), (OFFICE, "odt")],
            "md": [(PDF2DOCX, "docx"), (PANDOC, "md")],
            "epub": [(CALIBRE, "epub")],
        }.get(target) or _from_pages(target)
    raise KeyError(source)


def _from_pages(target: str) -> list[Step]:
    if target not in ("txt", "html", "jpg", "png", "svg"):
        raise KeyError(target)
    return [(POPPLER, target)]


def _from_drawing(source: str, target: str) -> list[Step]:
    if source == "dwg":
        if target == "dxf":
            return [(DWG, "dxf")]
        return [(DWG, "dxf")] + _from_drawing("dxf", target)
    if source in ("vsd", "pub", "cdr"):
        return [(FOREIGN, "odg")] + ([] if target == "odg" else _from_drawing("odg", target))
    pdf = ({"ai": GHOSTSCRIPT, "eps": GHOSTSCRIPT, "dxf": DXF, "emf": METAFILE, "odg": DRAWING}[source], "pdf")
    if target == "odg" and source in ("dxf", "emf"):
        return [pdf, (SHAPES, "odg")]
    if target not in ("pdf", "png", "jpg", "svg"):
        raise KeyError(target)
    return [pdf] if target == "pdf" else [pdf, (POPPLER, target)]


def _from_text(source: str, target: str) -> list[Step]:
    steps: list[Step] = []
    if source in ("docx", "doc", "odt", "rtf", "pages"):
        if target in ("pdf", "docx", "odt", "rtf", "doc"):
            return [(OFFICE, target)]
        if source in ("doc", "rtf", "pages"):  # Pandoc can't read DOC, and reads RTF badly
            steps = [(OFFICE, "docx")]
        return steps + [(PANDOC, target)]
    if source == "txt":
        steps = [(TEXT, "html")]
        if target == "html":
            return steps
    if target == "pdf":
        return steps + ([(PANDOC, "html")] if source == "md" else []) + [(WEASYPRINT, "pdf")]
    if target == "doc":
        return steps + [(PANDOC, "docx"), (OFFICE, "doc")]
    return steps + [(PANDOC, target)]


@functools.lru_cache(maxsize=None)
def installed(tool: str) -> bool:
    command = TOOLS[tool][1]
    return not command or shutil.which(command) is not None


def possible(source: str, target: str) -> bool:
    """Whether there is a way, with every program on it installed."""
    try:
        return all(installed(tool) for tool, _ in route(source, target))
    except KeyError:
        return False


def names(source: str, target: str) -> list[str]:
    return [n for n in dict.fromkeys(TOOLS[tool][0] for tool, _ in route(source, target)) if n]
