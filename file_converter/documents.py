"""Documents, drawings, ebooks, fonts, 3D models, archives and data: everything but
media and pictures. Follows routes.py, one program after the other."""

import html
import json
import os
import re
import shutil
import sys
import zipfile
from xml.etree import ElementTree

from . import data, formats, routes
from .options import BALANCED, BEST, SMALL, Options
from .probe import LOCKED, Source, probe
from .tools import Control, ConversionError, linked

# Conversions with several files as their result put them in this folder.
MANY = "many"

PDF_IMAGES = {  # how pictures go into PDFs
    SMALL: {"Quality": 60, "ReduceImageResolution": True, "MaxImageResolution": 150},
    BALANCED: {"Quality": 88, "ReduceImageResolution": True, "MaxImageResolution": 300},
    BEST: {"UseLosslessCompression": True, "ReduceImageResolution": False},
}
PAGE_IMAGES = {SMALL: (100, 75), BALANCED: (200, 88), BEST: (300, 95)}  # dots per inch, JPG quality
OFFICE_FILTERS = {
    "docx": "MS Word 2007 XML", "doc": "MS Word 97", "odt": "writer8", "rtf": "Rich Text Format",
    "xlsx": "Calc MS Excel 2007 XML", "xls": "MS Excel 97", "ods": "calc8", "html": "HTML (StarCalc)",
    "odg": "draw8", "pptx": "Impress MS PowerPoint 2007 XML", "ppt": "MS PowerPoint 97", "odp": "impress8",
    # separator, quote, UTF-8, first line, ..., values as shown, ..., every sheet
    "csv": "Text - txt - csv (StarCalc):44,34,76,1,,0,false,true,false,false,false,-1",
    "tsv": "Text - txt - csv (StarCalc):9,34,76,1,,0,false,true,false,false,false,-1",
}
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
    return any(step == (routes.OFFICE, "pdf") for step in steps) and target in ("pdf", "jpg", "png") or target in ("jpg", "png") or (
        target == "pdf" and any(tool == routes.WEASYPRINT for tool, _ in steps) and source.format != "txt")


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

    # ── LibreOffice ───────────────────────────────────────────────────────
    def office(self):
        path, reading = self.path, []
        if self.format in ("csv", "tsv"):
            path, separator = _clean_csv(self.path, self.folder, self.title)
            reading = [f"--infilter=Text - txt - csv (StarCalc):{ord(separator)},34,76,1"]
        if self.target == "pdf" and self.format in routes.SHEETS and self.options.fit_columns:
            path = self._office_run(path, "ods", "calc8", reading)
            _fit_columns(path)
            reading = []
        if self.target == "pdf":
            kind = ("calc" if self.format in routes.SHEETS else "impress" if self.format in routes.SLIDES
                    else "draw" if self.format in routes.DRAWINGS else "writer")
            settings = {k: {"type": "boolean" if isinstance(v, bool) else "long", "value": str(v).lower()}
                        for k, v in PDF_IMAGES[self.options.quality].items()}
            return self._office_run(path, "pdf", f"{kind}_pdf_Export:{json.dumps(settings)}", reading)
        made = self._office_run(path, self.target, OFFICE_FILTERS[self.target], reading)
        if self.target in ("csv", "tsv") and made is None:
            return None
        return made

    def _office_run(self, path, ext, filter_, reading):
        made = office(path, ext, self.folder, self.control, filter_, reading)
        folder, files = os.path.dirname(made), sorted(os.listdir(os.path.dirname(made)))
        if ext in ("csv", "tsv"):  # one file for each sheet: in-Sheet1.csv
            os.mkdir(self.many)
            stem = os.path.splitext(os.path.basename(path))[0] + "-"
            for name in files:
                shutil.move(os.path.join(folder, name), os.path.join(self.many, name.removeprefix(stem)))
            return None
        return made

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
        command = ["weasyprint", "--quiet", "--base-url", self.home + "/"]
        if self.source.format != "html":  # a page of its own brings its own style
            style = self.made("style.css")
            with open(style, "w") as file:
                file.write(STYLE)
            command += ["--stylesheet", style]
        if self.options.quality != BEST:
            dpi, quality = {SMALL: (110, 65), BALANCED: (220, 88)}[self.options.quality]
            command += ["--optimize-images", "--jpeg-quality", str(quality), "--dpi", str(dpi)]
        self.control.run([*command, self.path, self.made()])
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


def office(path: str, ext: str, folder: str, control: Control, filter_: str = "", reading: list[str] = ()) -> str:
    """Converts with LibreOffice, in a folder for this alone. Returns the (first) file it made."""
    out = os.path.join(folder, f"office-{ext}")
    control.run([
        "soffice", f"-env:UserInstallation=file://{folder}/profile", "--headless", "--norestore", "--nolockcheck",
        *reading, "--convert-to", f"{ext}:{filter_ or OFFICE_FILTERS[ext]}", "--outdir", out, path,
    ], env={"HOME": folder, "SAL_USE_VCLPLUGIN": "svp"})
    files = sorted(os.listdir(out)) if os.path.isdir(out) else []
    if not files:
        raise ConversionError("LibreOffice can't open this file. It may be damaged or protected by a password.")
    return os.path.join(out, files[0])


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


def _clean_csv(path: str, folder: str, title: str) -> tuple[str, str]:
    """A copy in UTF-8, and its separator: Italian ones, for example, use ;"""
    text = read_text(path)
    # LibreOffice names the sheet after the file.
    copy = os.path.join(folder, (re.sub(r"[^\w .-]", "_", title).strip(" .")[:31] or "Sheet") + ".csv")
    with open(copy, "w", encoding="utf-8", newline="") as file:
        file.write(text)
    return copy, "\t" if path.lower().endswith((".tsv", ".tab")) else data.separator(text)


def _fit_columns(path: str):
    """Makes the sheets of an ODS print no wider than a page, turned sideways when
    they are wide. Sheets with a scale of their own keep it."""
    changed = path + ".new"
    with zipfile.ZipFile(path) as old, zipfile.ZipFile(changed, "w") as new:
        wide = _wide_layouts(old)

        def fit(match):
            layout = match[0]
            scale = re.search(rb'style:scale-to="([^"]*)"', layout)
            if b"scale-to-" in layout or (scale and scale[1] != b"100%"):
                return layout
            layout = re.sub(rb' style:scale-to="[^"]*"', b"", layout)
            layout = layout.replace(b"<style:page-layout-properties",
                                    b'<style:page-layout-properties style:scale-to-X="1" style:scale-to-Y="0"', 1)
            name = re.search(rb'style:name="([^"]*)"', layout)
            if name and name[1].decode() in wide and b'print-orientation="landscape"' not in layout:
                layout = re.sub(rb' style:print-orientation="[^"]*"', b"", layout)
                layout = layout.replace(b"fo:page-width=", b"fo:page-\0=").replace(b"fo:page-height=", b"fo:page-width=") \
                    .replace(b"fo:page-\0=", b"fo:page-height=") \
                    .replace(b"<style:page-layout-properties", b'<style:page-layout-properties style:print-orientation="landscape"', 1)
            return layout

        for item in old.infolist():
            data = old.read(item)
            if item.filename == "styles.xml":
                data = re.sub(rb"<style:page-layout\b.*?</style:page-layout>", fit, data, flags=re.S)
            new.writestr(item, data)
    os.replace(changed, path)


def _wide_layouts(package: zipfile.ZipFile) -> set[str]:
    """The page layouts of sheets that are wider than an upright A4 page."""
    if package.getinfo("content.xml").file_size > 60_000_000:
        return set()  # would take too long to look through
    content = ElementTree.fromstring(package.read("content.xml"))
    styles = ElementTree.fromstring(package.read("styles.xml"))
    ns = {p: f"urn:oasis:names:tc:opendocument:xmlns:{p}:1.0" for p in ("table", "style", "office")}

    def name(prefix, tag):
        return f"{{{ns[prefix]}}}{tag}"

    masters = {m.get(name("style", "name")): m.get(name("style", "page-layout-name"))
               for m in styles.iter(name("style", "master-page"))}
    pages, widths = {}, {}
    for style in content.iter(name("style", "style")):
        pages[style.get(name("style", "name"))] = style.get(name("style", "master-page-name"))
        column = style.find("style:table-column-properties", ns)
        if column is not None:
            widths[style.get(name("style", "name"))] = _centimeters(column.get(name("style", "column-width"), ""))
    wide = set()
    for sheet in content.iter(name("table", "table")):
        used = 0
        for row in sheet.iter(name("table", "table-row")):
            position = 0
            for cell in row:
                position += int(cell.get(name("table", "number-columns-repeated"), "1"))
                if len(cell):  # has something in it
                    used = max(used, position)
        total, position = 0.0, 0
        for column in sheet.iter(name("table", "table-column")):
            count = min(int(column.get(name("table", "number-columns-repeated"), "1")), used - position)
            if count <= 0:
                break
            total += count * widths.get(column.get(name("table", "style-name")), 2.26)
            position += count
        if total > 19:
            wide.add(masters.get(pages.get(sheet.get(name("table", "style-name")))))
    return wide - {None}


def _centimeters(length: str) -> float:
    match = re.fullmatch(r"([\d.]+)(cm|mm|in|pt)", length)
    return float(match[1]) * {"cm": 1, "mm": 0.1, "in": 2.54, "pt": 2.54 / 72}[match[2]] if match else 2.26


def check(source: Source, target: str, out: str, control: Control):
    """Reads a finished file back, before anything is replaced."""
    if target in ("txt", "md", "csv", "tsv") and not read_text(out).strip():
        raise ConversionError("There is no text in this file." if target in ("txt", "md") else "This sheet is empty.")
    if target in ("jpg", "png", "svg") or target in routes.MODELS:
        return  # looked at as they were made
    made = probe(out, control)
    if made.error or formats.FORMATS[target].family == formats.PACKED and source.count > made.count:
        raise ConversionError("The new file can't be read back.")
