"""Documents, drawings, ebooks, fonts, 3D models, archives and data: everything but
media and pictures. Follows routes.py, one program after the other."""

import html
import os
import re
import shutil
import struct
import sys
import zipfile

from . import data, drawings, formats, odg, office, routes, sheets, slides
from .options import BALANCED, BEST, SMALL, Options
from .probe import LOCKED, Source, probe
from .tools import Control, ConversionError, installed_fonts, linked

# Conversions with several files as their result put them in this folder.
MANY = "many"

PAGE_IMAGES = {SMALL: (100, 75), BALANCED: (200, 88), BEST: (300, 95)}  # dots per inch, JPG quality
PDF_IMAGES = {SMALL: (150, 60), BALANCED: (300, 88)}  # the same inside of PDFs, where the best quality is to leave them alone
PANDOC_READS = {"docx": "docx", "odt": "odt", "html": "html", "md": "gfm+yaml_metadata_block"}
PANDOC_WRITES = {"md": "gfm", "html": "html5", "txt": "plain", "epub": "epub3", "docx": "docx", "odt": "odt", "rtf": "rtf"}
STYLE = """
@page { size: A4; margin: 2cm; }
body { font-family: sans-serif; font-size: 11pt; line-height: 1.45; max-width: none; margin: 0; padding: 0; color: #111; }
pre, code { font-family: monospace; font-size: 9.5pt; white-space: pre-wrap; overflow-wrap: anywhere; }
pre { background: #f4f4f4; padding: 8pt; border-radius: 4pt; }
pre.plain { background: none; padding: 0; font-size: 10pt; }
img { max-width: 100%; }
table { border-collapse: collapse; } th, td { border: 0.5pt solid #999; padding: 3pt 6pt; text-align: left; }
blockquote { border-left: 2pt solid #bbb; margin-left: 0; padding-left: 10pt; color: #444; }
h1, h2, h3 { line-height: 1.2; break-after: avoid; }
"""


# What Assimp calls the formats: the binary kinds, which are smaller.
MODEL_FORMATS = {"stl": "stlb", "obj": "obj", "glb": "glb2", "gltf": "gltf2", "ply": "plyb", "dae": "collada",
                 "3mf": "3mf", "fbx": "fbx"}
# Those that only know shapes. Others could need a file for their materials.
PLAIN_MODELS = {"stl", "ply"}


def has_quality(source: Source, target: str) -> bool:
    """Whether the quality makes a difference."""
    steps = routes.route(source.format, target)
    pictures = {routes.OFFICE, routes.WEASYPRINT, routes.DRAWING}
    return target in ("jpg", "png") or target == "pdf" and source.format != "txt" and any(tool in pictures for tool, _ in steps)


def convert(source: Source, target: str, options: Options, out: str, work: str, control: Control):
    current, current_format = linked(source.path, work), source.format
    steps = routes.route(source.format, target)
    for number, (tool, made) in enumerate(steps):
        last = number == len(steps) - 1
        folder = os.path.join(work, f"step-{number}")
        os.mkdir(folder)
        step = Step(source, current, current_format, made, options, folder, os.path.join(work, MANY), control)
        result = getattr(step, tool)()
        if last:
            if result:
                os.replace(result, out)
        else:
            current, current_format = result, made
        control.on_progress(0.98 * (number + 1) / len(steps))
    if options.strip_metadata and target in STRIPPABLE and os.path.exists(out):
        control.run(["mat2", "--inplace", "--lightweight", out])


# What MAT2 can clean.
STRIPPABLE = {"pdf", "docx", "odt", "xlsx", "ods", "pptx", "odp", "epub", "html", "jpg", "png", "svg"}


class Step:
    """One program making one format. Each method returns the file it made, or
    None when it filled the folder for many."""

    def __init__(self, source, path, fmt, target, options, folder, many, control):
        self.source, self.path, self.format, self.target = source, path, fmt, target
        self.options, self.folder, self.many, self.control = options, folder, many, control
        self.home = os.path.dirname(os.path.abspath(source.path))
        self.title = formats.stem(source.name)

    def made(self, name=None) -> str:
        return os.path.join(self.folder, name or f"out.{self.target}")

    # ── ONLYOFFICE ────────────────────────────────────────────────────────
    def office(self):
        if self.format in routes.SHEETS:
            return self._sheets()
        if self.target == "doc":
            # Every Word opens RTF under this name, and nothing but Word writes the real format.
            if self.format == "rtf":
                shutil.copyfile(self.path, self.made())
            else:
                os.replace(self._x2t(self.path, "rtf"), self.made())
            return self.made()
        made = self._x2t(self.path, self.target)
        if self.target == "pdf":
            self._smaller(made)
        return made

    def _x2t(self, path, target, *settings) -> str:
        return office.convert(path, target, self.made(f"office.{target}"), self.folder, self.control, *settings)

    def _smaller(self, pdf):
        if self.options.quality in PDF_IMAGES and os.path.getsize(pdf) > 50_000:
            made = pdf + ".new"
            self.control.run([sys.executable, "-m", "file_converter.shrink", pdf, made, *map(str, PDF_IMAGES[self.options.quality])],
                             env=python_path())
            if os.path.getsize(made) < os.path.getsize(pdf):
                os.replace(made, pdf)

    def _sheets(self):
        book, converted = self.path, True
        if self.format in ("csv", "tsv"):
            text = read_text(self.path)
            separator = "\t" if self.format == "tsv" else data.separator(text)
            if self.target in ("csv", "tsv"):
                with open(self.made(), "w", encoding="utf-8", newline="") as file:
                    file.write(sheets.separate(text, separator, "\t" if self.target == "tsv" else ","))
                return self.made()
            book = self.made("table.xlsx")
            sheets.from_table(sheets.read_table(text, separator), self.title, book)
        elif self.format == "xls" and self._is_page():
            book = self.made("table.xlsx")
            sheets.from_table(sheets.PageTables(read_text(self.path)).rows, self.title, book)
        elif self.target in ("xls", "ods"):
            return self._x2t(self.path, self.target)
        elif self.format != "xlsx" or not zipfile.is_zipfile(self.path) or formats.extension(self.source.path) == "xlsb":
            book = self._x2t(self.path, "xlsx")
        else:
            converted = False
        if self.target == "xlsx":
            return book if book != self.path else self._x2t(self.path, "xlsx")
        if self.target in ("xls", "ods"):
            return self._x2t(book, self.target)
        if self.target == "pdf":
            ready = self.made("pages.xlsx")
            sheets.set_up_pages(book, ready, self.options.fit_columns, converted)
            made = self._x2t(ready, "pdf", ("m_sJsonParams", sheets.PRINTING))
            if probe(made, self.control).count >= sheets.MAX_PAGES:
                raise ConversionError(f"This would be more than {sheets.MAX_PAGES} pages long." + (
                    "" if self.options.fit_columns else " Shrinking wide sheets to the width of the page could help."))
            self._smaller(made)
            return made
        if office.uncalculated(book):
            book = office.calculated(book, self.folder, self.control)
        if self.target == "html":
            sheets.to_page(book, self.title, self.made())
            return self.made()
        os.mkdir(self.many)  # CSV: a file for each sheet
        sheets.to_tables(book, self.many, self.target)
        return None

    def _is_page(self) -> bool:
        with open(self.path, "rb") as file:
            head = file.read(4000).removeprefix(b"\xef\xbb\xbf").replace(b"\0", b"").lower()
        return head.lstrip(b"\xff\xfe \t\r\n").startswith(b"<") and re.search(rb"<(html|table|!doctype html)", head) is not None

    def old_slides(self):
        slides.save_ppt(self.path, self.made(), self.folder, self.control)
        return self.made()

    # ── Pandoc ────────────────────────────────────────────────────────────
    def pandoc(self):
        command = ["pandoc", "--from", PANDOC_READS[self.format], "--to", PANDOC_WRITES[self.target], "--standalone",
                   "--wrap", "none", "--resource-path", self.home]
        if self.target == "html":
            command += ["--embed-resources", "--metadata", f"pagetitle={self.title}"]
        elif self.target == "epub":
            command += ["--metadata", f"title={self.title}", "--toc"]
        if self.target != "md":
            self.control.run([*command, "--output", self.made(), self.path])
            return self.made()
        # Markdown can't hold pictures: they go beside it, in a folder with both.
        os.mkdir(self.many)
        name = f"{self.title}.md"
        self.control.run([*command, "--extract-media", "media", "--output", name, self.path], cwd=self.many)
        if os.path.isdir(os.path.join(self.many, "media")):
            return None
        shutil.move(os.path.join(self.many, name), self.made())
        os.rmdir(self.many)
        return self.made()

    # ── WeasyPrint ────────────────────────────────────────────────────────
    def weasyprint(self):
        extra = []
        if self.source.format != "html":  # a page of its own brings its own style
            style = self.made("style.css")
            with open(style, "w") as file:
                file.write(STYLE)
            extra = ["--stylesheet", style]
        return self._print_page(self.path, self.home, *extra)

    def _print_page(self, page, home, *extra):
        command = ["weasyprint", "--quiet", "--base-url", home + "/", *extra]
        if self.options.quality != BEST:
            dpi, quality = {SMALL: (110, 65), BALANCED: (220, 88)}[self.options.quality]
            command += ["--optimize-images", "--jpeg-quality", str(quality), "--dpi", str(dpi)]
        self.control.run([*command, page, self.made()])
        return self.made()

    # ── PDFs ──────────────────────────────────────────────────────────────
    def pdf2docx(self):
        self.control.run(["pdf2docx", "convert", self.path, self.made()])
        return self.made()

    def poppler(self):
        if self.target == "txt":
            self.control.run(["pdftotext", "-layout", "-nopgbrk", "-enc", "UTF-8", self.path, self.made()])
            return self.made()
        if self.target == "html":
            self.control.run(["pdftohtml", "-s", "-noframes", "-dataurls", "-q", self.path, self.made()])
            return self.made()
        os.mkdir(self.many)
        if self.target == "svg":
            pages = max(1, probe(self.path, self.control).pages)
            digits = len(str(pages))
            for page in range(1, pages + 1):
                self.control.run(["pdftocairo", "-svg", "-f", str(page), "-l", str(page), self.path,
                                  os.path.join(self.many, f"Page {page:0{digits}}.svg")])
                self.control.on_progress(0.95 * page / pages)
            return None
        dpi, quality = PAGE_IMAGES[self.options.quality]
        kind = ["-png"] if self.target == "png" else ["-jpeg", "-jpegopt", f"quality={quality},optimize=y"]
        self.control.run(["pdftoppm", *kind, "-r", str(dpi), "-sep", " ", self.path, os.path.join(self.many, "Page")])
        return None

    # ── Calibre ───────────────────────────────────────────────────────────
    def calibre(self):
        def on_line(line):
            percent = re.match(r"(\d+)% ", line)
            if percent:
                self.control.on_progress(int(percent[1]) / 100 * 0.98)

        options = []
        if self.target == "pdf":
            options += ["--paper-size", "a4", "--pdf-page-numbers"]
        elif self.target == "txt":
            options += ["--txt-output-encoding", "utf-8"]
        elif self.target == "mobi":
            options += ["--mobi-file-type", "both"]
        if self.format == "pdf":
            options += ["--enable-heuristics"]
        if self.options.strip_metadata:
            options += ["--authors", "", "--publisher", "", "--comments", "", "--tags", "", "--isbn", ""]
        self.control.run(["ebook-convert", self.path, self.made(), *options], on_line, env={
            "QT_QPA_PLATFORM": "offscreen", "HOME": self.folder, "CALIBRE_CONFIG_DIRECTORY": self.made("calibre"),
            "XDG_CACHE_HOME": self.made("cache"), "XDG_CONFIG_HOME": self.made("config"),
        })
        return self.made()

    # ── Drawings ──────────────────────────────────────────────────────────
    def ghostscript(self):
        with open(self.path, "rb") as file:
            if file.read(5) == b"%PDF-":  # newer Illustrator files are PDFs already
                shutil.copyfile(self.path, self.made())
                return self.made()
        self.control.run(["gs", "-q", "-dSAFER", "-dBATCH", "-dNOPAUSE", "-dEPSCrop", "-sDEVICE=pdfwrite",
                          "-o", self.made(), self.path])
        return self.made()

    def xps(self):
        self.control.run(["xpstopdf", self.path, self.made()])
        return self.made()

    def dwg(self):
        try:
            self.control.run(["dwg2dxf", "-y", "-o", self.made(), self.path])
        except ConversionError:
            # It also fails over single odd objects, with the rest of the drawing written.
            if not os.path.exists(self.made()) or os.path.getsize(self.made()) < 1000:
                raise ConversionError("LibreDWG can't read this drawing.") from None
        return self.made()

    def dxf(self):
        folders = list(dict.fromkeys(map(os.path.dirname, installed_fonts(self.control))))
        self.control.run([sys.executable, "-m", "file_converter.cad", self.path, self.made("drawing.svg"), *folders],
                         env={**python_path(), "XDG_CACHE_HOME": self.made("cache")})
        self.control.run(["rsvg-convert", "--unlimited", "--format", "pdf", "--output", self.made(), self.made("drawing.svg")])
        return self.made()

    def foreign(self):
        """Visio, Publisher and CorelDRAW."""
        programs = {"vsd": ["vsd2odg"], "pub": ["pub2odg"], "cdr": ["cdr2odg", "cmx2odg"]}[self.format]
        if formats.extension(self.source.path) == "cmx":
            programs.reverse()
        for program in programs:
            try:
                self.control.run([program, self.path, self.made()])
                if zipfile.is_zipfile(self.made()) and zipfile.ZipFile(self.made()).namelist():
                    return self.made()
            except ConversionError:
                pass
        raise ConversionError(f"This {formats.FORMATS[self.format].name} file can't be read.")

    def drawing(self):
        page = self.made("page.html")
        text = odg.Drawing(self.path, self.folder, self._picture).page()
        with open(page, "w", encoding="utf-8") as file:
            file.write(text)
        return self._print_page(page, self.folder)

    def _picture(self, path) -> str | None:
        """A picture inside of a drawing, as one that web pages can show."""
        made, pdf = path + ".png", path + ".pdf"
        clear = ["-bordercolor", "white", "-border", "1", "-alpha", "set", "-fill", "none", "-floodfill", "+0+0", "white", "-shave", "1x1"]
        try:
            if path.endswith((".emf", ".wmf")):
                self._metafile(path, pdf)
                self.control.run(["pdftoppm", "-png", "-r", "300", "-singlefile", pdf, path])
                self.control.run(["magick", made, *clear, made])  # what is around it
            elif path.endswith(".ole"):  # a document inside, such as a chart
                if not routes.installed(routes.OFFICE):
                    return None
                office.convert(path, "pdf", pdf, self.folder, self.control, quickly=True)
                self.control.run(["pdftoppm", "-png", "-r", "200", "-singlefile", pdf, path])
                self.control.run(["magick", made, "-trim", "+repage", *clear, made])
            else:
                self.control.run(["magick", f"{path}[0]", made])
        except (ConversionError, struct.error):
            return None
        return made if os.path.exists(made) else None

    def metafile(self):
        return self._metafile(self.path, self.made())

    def _metafile(self, path, out) -> str:
        with open(path, "rb") as file:
            modern = file.read(4) == b"\1\0\0\0"
        size = drawings.metafile_size(path) or drawings.guessed_size(path)
        ways = [lambda: self._simple_metafile(path, modern, out)]
        if routes.installed(routes.OFFICE):  # which knows more
            ways.insert(0, lambda: self._on_a_slide(path, size, out))
        made = False
        for way in ways:
            try:
                way()
                made = True
                if not self._blank(out):
                    return out
            except (ConversionError, struct.error):
                pass
        if not made:
            raise ConversionError("This metafile can't be read.")
        return out

    def _on_a_slide(self, path, size, out):
        slide = out + ".pptx"
        drawings.on_a_slide(path, *size, slide)
        # It can get lost in odd curves, and then takes all the memory there is.
        office.convert(slide, "pdf", out, self.folder, self.control, quickly=True)

    def _simple_metafile(self, path, modern, out):
        svg = out + ".svg"
        self.control.run(["emf2svg-conv", "-p", "-i", path, "-o", svg] if modern else ["wmf2svg", "-o", svg, path])
        self.control.run(["rsvg-convert", "--unlimited", "--format", "pdf", "--output", out, svg])

    def _blank(self, pdf) -> bool:
        colors = self.control.run(["pdftoppm", "-r", "30", "-singlefile", pdf, pdf + "-small"]) or self.control.run(
            ["magick", pdf + "-small.ppm", "-format", "%k", "info:"])
        return colors.strip() == "1"

    def shapes(self):
        """An OpenDocument drawing out of a PDF."""
        pages = max(1, probe(self.path, self.control).pages)
        files = [self.made(f"page-{page}.svg") for page in range(1, pages + 1)]
        for page, file in enumerate(files, 1):
            self.control.run(["pdftocairo", "-svg", "-f", str(page), "-l", str(page), self.path, file])
        drawings.to_odg(files, self.title, self.made())
        return self.made()

    # ── Fonts ─────────────────────────────────────────────────────────────
    def fonts(self):
        self.control.run([*FONT_TOOL, "convert", self.path, self.made(), self.target], env=python_path())
        return self.made()

    # ── 3D models ─────────────────────────────────────────────────────────
    def assimp(self):
        os.mkdir(self.many)
        kind = MODEL_FORMATS[self.target]
        if self.target == "obj" and self.source.format in PLAIN_MODELS:
            kind = "objnomtl"
        # From where it is, since materials and textures can be in files beside it.
        command = ["assimp", "export", os.path.abspath(self.source.path), os.path.join(self.many, f"{self.title}.{self.target}"),
                   f"-f{kind}"]
        if self.target in ("glb", "fbx"):
            command.append("-embtex")
        lines = []
        try:
            self.control.run(command, lines.append)
        except ConversionError as error:
            reasons = [line.partition("ERROR:")[2].strip() for line in lines if "ERROR:" in line]
            raise ConversionError(reasons[-1] if reasons else str(error)) from error
        return None

    # ── Archives ──────────────────────────────────────────────────────────
    def archiver(self):
        inside = self.made("inside")
        os.mkdir(inside)
        try:
            self.control.run(["bsdtar", "-xf", self.path, "-C", inside])
        except ConversionError as error:
            if any(word in str(error).lower() for word in ("passphrase", "encrypt", "password")):
                raise ConversionError(LOCKED) from error
            raise
        names = [f"./{name}" for name in sorted(os.listdir(inside))]
        if not names:
            raise ConversionError("This archive is empty.")
        if self.target == "7z":
            self.control.run(["7zz", "a", "-bso0", "-bsp0", "-snl", self.made(), *names], cwd=inside)
        else:
            self.control.run(["bsdtar", "-a", "-cf", self.made(), "-s", r"|^\./||", *names], cwd=inside)
        return self.made()

    # ── Data ──────────────────────────────────────────────────────────────
    def data(self):
        value = data.read(read_text(self.path), self.format)
        with open(self.made(), "w", newline="") as file:
            file.write(data.write(value, self.target))
        return self.made()

    # ── Plain text ────────────────────────────────────────────────────────
    def text(self):
        with open(self.made(), "w") as file:
            file.write(f'<!DOCTYPE html><html><head><meta charset="utf-8"><title>{html.escape(self.title)}</title></head>'
                       f'<body><pre class="plain">{html.escape(read_text(self.path))}</pre></body></html>')
        return self.made()


FONT_TOOL = [sys.executable, "-m", "file_converter.fonts"]


def python_path() -> dict[str, str]:
    """For Python programs of the app's own: where it found its libraries."""
    return {"PYTHONPATH": ":".join(p for p in sys.path if p)}


def read_text(path: str) -> str:
    """The text of a file, whichever of the usual encodings it is in."""
    with open(path, "rb") as file:
        data = file.read()
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def check(source: Source, target: str, out: str, control: Control):
    """Reads a finished file back, before anything is replaced."""
    if target in ("txt", "md", "csv", "tsv") and not read_text(out).strip():
        raise ConversionError("There is no text in this file." if target in ("txt", "md") else "This sheet is empty.")
    if target in ("jpg", "png", "svg") or target in routes.MODELS:
        return  # looked at as they were made
    made = probe(out, control)
    if made.error or formats.FORMATS[target].family == formats.PACKED and source.count > made.count:
        raise ConversionError("The new file can't be read back.")
