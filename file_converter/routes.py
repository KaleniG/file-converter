"""How documents get from one format to another: the programs to run, in order.
Some conversions go through a format in between."""

import functools
import shutil

OFFICE, PANDOC, WEASYPRINT, PDF2DOCX, POPPLER, CALIBRE, TEXT = (
    "office", "pandoc", "weasyprint", "pdf2docx", "poppler", "calibre", "text")

# What each is called, and the command it needs ("" for none).
TOOLS = {
    OFFICE: ("LibreOffice", "soffice"),
    PANDOC: ("Pandoc", "pandoc"),
    WEASYPRINT: ("WeasyPrint", "weasyprint"),
    PDF2DOCX: ("pdf2docx", "pdf2docx"),
    POPPLER: ("Poppler", "pdftotext"),
    CALIBRE: ("Calibre", "ebook-convert"),
    TEXT: ("", ""),
}

TEXTS = {"docx", "doc", "odt", "rtf", "md", "html", "txt"}
SHEETS = {"xlsx", "xls", "ods", "csv", "tsv"}
SLIDES = {"pptx", "ppt", "odp"}
EBOOKS = {"epub", "mobi", "azw3", "fb2"}
READABLE = TEXTS | SHEETS | SLIDES | EBOOKS | {"pdf"}

Step = tuple[str, str]  # (program, the format it makes)


def route(source: str, target: str) -> list[Step]:
    if source in TEXTS:
        return _from_text(source, target)
    if source in SLIDES and target in ("jpg", "png"):
        return [(OFFICE, "pdf"), (POPPLER, target)]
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
        }.get(target, [(POPPLER, target)])
    raise KeyError(source)


def _from_text(source: str, target: str) -> list[Step]:
    steps: list[Step] = []
    if source in ("docx", "doc", "odt", "rtf"):
        if target in ("pdf", "docx", "odt", "rtf", "doc"):
            return [(OFFICE, target)]
        if source in ("doc", "rtf"):  # Pandoc can't read DOC, and reads RTF badly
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
    """Whether every program on the way is installed."""
    return all(installed(tool) for tool, _ in route(source, target))


def names(source: str, target: str) -> list[str]:
    return [n for n in dict.fromkeys(TOOLS[tool][0] for tool, _ in route(source, target)) if n]
