"""Reads and writes XLSX files: values, looks and page settings. Forgiving, since
many programs write odd ones."""

import os
import posixpath
import re
import zipfile
from dataclasses import dataclass, field
from xml.etree import ElementTree
from xml.sax.saxutils import escape, quoteattr

from .tools import ConversionError

FORMATS = {  # the ones that have a number only
    0: "General", 1: "0", 2: "0.00", 3: "#,##0", 4: "#,##0.00", 9: "0%", 10: "0.00%", 11: "0.00E+00", 12: "# ?/?", 13: "# ??/??",
    14: "yyyy-mm-dd", 15: "d-mmm-yy", 16: "d-mmm", 17: "mmm-yy", 18: "h:mm AM/PM", 19: "h:mm:ss AM/PM", 20: "h:mm", 21: "h:mm:ss",
    22: "yyyy-mm-dd h:mm", 37: "#,##0;(#,##0)", 38: "#,##0;(#,##0)", 39: "#,##0.00;(#,##0.00)", 40: "#,##0.00;(#,##0.00)",
    45: "mm:ss", 46: "[h]:mm:ss", 47: "mm:ss.0", 48: "##0.0E+0", 49: "@",
}
Element = ElementTree.Element
NOTHING = Element("nothing")
PAGE = ("pageSetup", "pageMargins", "pageSetUpPr")
# Signs that XML doesn't allow, but some programs write.
WRONG = re.compile(rb"[\x00-\x08\x0b\x0c\x0e-\x1f]|&#(?:[0-8]|1[124-9]|2\d|3[01]|x0*(?:[0-8bcefBCEF]|1[0-9a-fA-F]));")


@dataclass(slots=True)
class Cell:
    value: object  # text, a number, True or False, or None
    style: int = 0


@dataclass
class Column:
    first: int
    last: int
    width: float | None
    hidden: bool


@dataclass
class Style:
    code: str = "General"
    font: Element = field(default_factory=lambda: NOTHING)
    fill: Element = field(default_factory=lambda: NOTHING)
    border: Element = field(default_factory=lambda: NOTHING)
    alignment: Element = field(default_factory=lambda: NOTHING)


@dataclass
class Sheet:
    title: str
    part: str = ""  # where it is in the file
    hidden: bool = False
    rows: dict[int, dict[int, Cell]] = field(default_factory=dict)
    heights: dict[int, float] = field(default_factory=dict)
    hidden_rows: set[int] = field(default_factory=set)
    columns: list[Column] = field(default_factory=list)
    usual_width: float | None = None
    merged: list[tuple[int, int, int, int]] = field(default_factory=list)  # first row, first column, last ...
    links: dict[tuple[int, int], str] = field(default_factory=dict)
    # The settings for printing, as they are written.
    page: dict[str, dict[str, str]] = field(default_factory=lambda: {name: {} for name in PAGE})


class Book:
    def __init__(self, path: str):
        self.sheets: list[Sheet] = []
        self.styles: list[Style] = []
        self.theme: list[str] = []
        self.from_1904 = False
        try:
            with zipfile.ZipFile(path) as self._package:
                self._names = {name.lower(): name for name in self._package.namelist()}
                self._read()
        except (zipfile.BadZipFile, ElementTree.ParseError, KeyError, ValueError, IndexError) as error:
            raise ConversionError("This spreadsheet can't be read.") from error

    def _part(self, name: str) -> Element | None:
        """A part without its namespaces, or None."""
        real = self._names.get(name.lower())
        if real is None:
            return None
        root = ElementTree.fromstring(WRONG.sub(b"", self._package.read(real)))
        for item in root.iter():
            if isinstance(item.tag, str):
                item.tag = item.tag.rpartition("}")[2]
        return root

    def _relations(self, part: str) -> dict[str, tuple[str, str]]:
        """{id: (kind, target)} of what a part uses."""
        folder, name = posixpath.split(part)
        root = self._part(f"{folder}/_rels/{name}.rels")
        found = {}
        for item in root if root is not None else ():
            target = item.get("Target", "")
            if item.get("TargetMode") != "External":
                target = posixpath.normpath(posixpath.join("/" + folder, target)).lstrip("/")
            found[item.get("Id")] = (item.get("Type", "").rpartition("/")[2], target)
        return found

    def _read(self):
        main = next((n for n in ("xl/workbook.xml", "xl/workbook2.xml") if n in self._names), None)
        if main is None:
            raise ValueError("no workbook")
        book, relations = self._part(main), self._relations(main)
        parts = {kind: target for kind, target in relations.values()}
        self.from_1904 = (_first(book, "workbookPr").get("date1904") or "0") in ("1", "true")
        self._strings = [_text(item) for item in _all(self._part(parts.get("sharedStrings", "xl/sharedStrings.xml")), "si")]
        self._read_styles(self._part(parts.get("styles", "xl/styles.xml")))
        self._read_theme(self._part(parts.get("theme", "xl/theme/theme1.xml")))
        for index, item in enumerate(_first(book, "sheets")):
            link = next((v for k, v in item.items() if k.endswith("}id")), None)
            kind, target = relations.get(link, ("", ""))
            if kind and kind != "worksheet":  # a chart on a page of its own
                continue
            sheet = Sheet(item.get("name") or f"Sheet{index + 1}", target, item.get("state", "visible") != "visible")
            root = self._part(target)
            if root is not None:
                self._read_sheet(sheet, root, target)
            self.sheets.append(sheet)

    def _read_styles(self, root: Element | None):
        if root is None:
            return
        codes = {**FORMATS, **{_number(f.get("numFmtId")): f.get("formatCode") or "General" for f in root.iter("numFmt") if f.get("numFmtId")}}
        fonts, fills, borders = (list(_first(root, name)) for name in ("fonts", "fills", "borders"))

        def at(items, index):
            index = _number(index)
            return items[index] if 0 <= index < len(items) else NOTHING

        for item in _first(root, "cellXfs"):
            code = codes.get(_number(item.get("numFmtId")), "General")
            self.styles.append(Style(code, at(fonts, item.get("fontId")), at(fills, item.get("fillId")), at(borders, item.get("borderId")),
                                     _first(item, "alignment")))

    def _read_theme(self, root: Element | None):
        scheme = next(root.iter("clrScheme"), None) if root is not None else None
        for name in ("lt1", "dk1", "lt2", "dk2", "accent1", "accent2", "accent3", "accent4", "accent5", "accent6", "hlink", "folHlink"):
            color = next(iter(_first(scheme, name)), NOTHING) if scheme is not None else NOTHING
            self.theme.append(color.get("lastClr") or color.get("val") or "000000")

    def _read_sheet(self, sheet: Sheet, root: Element, part: str):
        row_number = 0
        for row in _first(root, "sheetData"):
            row_number = _number(row.get("r")) or row_number + 1
            if row.get("hidden") in ("1", "true"):
                sheet.hidden_rows.add(row_number)
            if row.get("ht"):
                sheet.heights[row_number] = _number(row.get("ht"), float)
            cells, column = {}, 0
            for item in row:
                place = re.match(r"[A-Z]+", item.get("r") or "")
                column = letters(place[0]) if place else column + 1
                cells[column] = Cell(self._value(item), _number(item.get("s")))
            if cells:
                sheet.rows[row_number] = cells
        for item in _first(root, "cols"):
            width = _number(item.get("width"), float) if item.get("width") else None
            sheet.columns.append(Column(_number(item.get("min")), _number(item.get("max")), width, item.get("hidden") in ("1", "true")))
        usual = _first(root, "sheetFormatPr")
        if usual.get("defaultColWidth"):
            sheet.usual_width = _number(usual.get("defaultColWidth"), float)
        for item in _first(root, "mergeCells"):
            area = re.fullmatch(r"([A-Z]+)(\d+):([A-Z]+)(\d+)", item.get("ref", ""))
            if area:
                sheet.merged.append((int(area[2]), letters(area[1]), int(area[4]), letters(area[3])))
        links = _first(root, "hyperlinks")
        relations = self._relations(part) if len(links) else {}
        for item in links:
            place = re.match(r"([A-Z]+)(\d+)", item.get("ref", ""))
            target = relations.get(next((v for k, v in item.items() if k.endswith("}id")), None), ("", ""))[1]
            if place and target:
                sheet.links[int(place[2]), letters(place[1])] = target
        for name in PAGE:
            sheet.page[name] = dict(next(root.iter(name), NOTHING).items())

    def _value(self, item: Element):
        kind = item.get("t", "n")
        if kind == "inlineStr":
            return _text(_first(item, "is"))
        shown = _first(item, "v").text
        if shown is None:
            return None
        if kind == "s":
            index = _number(shown)
            return self._strings[index] if 0 <= index < len(self._strings) else ""
        if kind == "b":
            return shown.strip() in ("1", "true")
        if kind in ("str", "e", "d"):
            return _plain(shown)
        try:
            return int(shown) if re.fullmatch(r"-?\d+", shown.strip()) else float(shown)
        except ValueError:
            return shown


def _first(root: Element, name: str) -> Element:
    found = root.find(name)
    return NOTHING if found is None else found


def _all(root: Element | None, name: str) -> list[Element]:
    return [] if root is None else root.findall(name)


def _text(item: Element) -> str:
    """Of a string that can have several looks; without the hints how to read Japanese."""
    pieces = [_first(item, "t").text or ""] if item.find("t") is not None else [_first(run, "t").text or "" for run in item.findall("r")]
    return _plain("".join(pieces))


def _plain(text: str) -> str:
    text = re.sub(r"_x([0-9A-Fa-f]{4})_", lambda m: chr(int(m[1], 16)) if int(m[1], 16) in (9, 10) else "" if int(m[1], 16) < 32 else m[0], text)
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _number(text: str | None, kind=int):
    try:
        return kind(float(text)) if text else kind(0)
    except ValueError:
        return kind(0)


def letters(name: str) -> int:
    """The number of a column: A is 1."""
    number = 0
    for letter in name:
        number = number * 26 + ord(letter) - 64
    return number


def column_name(number: int) -> str:
    name = ""
    while number:
        number, rest = divmod(number - 1, 26)
        name = chr(65 + rest) + name
    return name


# ── Page settings ─────────────────────────────────────────────────────────
# What comes after them in a sheet.
AFTER = re.compile(rb"<(\w+:)?(headerFooter|rowBreaks|colBreaks|customProperties|cellWatches|ignoredErrors|smartTags|drawing|legacyDrawing|"
                   rb"legacyDrawingHF|picture|oleObjects|controls|webPublishItems|tableParts|extLst)\b|</(\w+:)?worksheet>")


def set_pages(path: str, out: str, settings: dict[str, dict[str, object]]):
    """A copy with other settings for printing: {part of the sheet: {name: value}}."""
    settings = {name.lower(): values for name, values in settings.items()}
    with zipfile.ZipFile(path) as old, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as new:
        for item in old.infolist():
            data = old.read(item)
            if item.filename.lower().endswith((".xml", ".rels")):
                data = WRONG.sub(b"", data)
            values = settings.get(item.filename.lower())
            if values:
                data = _set_page(data, values)
            new.writestr(item.filename, data)


def _set_page(data: bytes, values: dict[str, object]) -> bytes:
    added = "".join(f' {name}="{value}"' for name, value in values.items()).encode()
    there = re.search(rb"<(\w+:)?pageSetup\b([^>]*?)/?>", data)
    if there:
        kept = re.sub(rb"\s(" + b"|".join(name.encode() for name in values) + rb")\s*=\s*(\"[^\"]*\"|'[^']*')", b"", there[2])
        end = b"/>" if there[0].endswith(b"/>") else b">"
        return data[:there.start()] + b"<" + (there[1] or b"") + b"pageSetup" + kept + added + end + data[there.end():]
    place = AFTER.search(data, max(data.rfind(b"</sheetData>"), 0))
    if not place:
        return data
    space = place[1] or place[3] or b""
    return data[:place.start()] + b"<" + space + b"pageSetup" + added + b"/>" + data[place.start():]


# ── Writing ───────────────────────────────────────────────────────────────
HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
SPACE = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
OFFICE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PACKAGE = "http://schemas.openxmlformats.org/package/2006"
KIND = "application/vnd.openxmlformats-officedocument.spreadsheetml"
ROWS, COLUMNS = 1_048_576, 16_384


def write(out: str, title: str, rows, widths):
    """A workbook with one sheet. rows are lists of (value, format code), or None for
    empty cells. widths is called at the end for the widths of the columns, in characters."""
    codes: dict[str, int] = {"General": 0}
    body = os.path.join(os.path.dirname(out), "sheet.xml")
    with open(body, "w", encoding="utf-8") as file:
        for number, row in enumerate(rows, 1):
            if number > ROWS or len(row) > COLUMNS:
                raise ConversionError("This table is too large for a spreadsheet.")
            file.write(f'<row r="{number}">')
            for column, cell in enumerate(row, 1):
                if cell is None:
                    continue
                value, code = cell
                place = f'<c r="{column_name(column)}{number}" s="{codes.setdefault(code or "General", len(codes))}"'
                if isinstance(value, str):
                    file.write(f'{place} t="inlineStr"><is><t xml:space="preserve">{escape(value)}</t></is></c>')
                else:
                    file.write(f"{place}><v>{value!r}</v></c>")
            file.write("</row>")
    columns = "".join(f'<col min="{c}" max="{c}" width="{w}" customWidth="1"/>' for c, w in sorted(widths().items()))
    formats = "".join(f'<numFmt numFmtId="{163 + i}" formatCode={quoteattr(code)}/>' for code, i in codes.items() if i)
    looks = "".join(f'<xf numFmtId="{163 + i if i else 0}" fontId="0" fillId="0" borderId="0" xfId="0"{" applyNumberFormat=" + chr(34) + "1" + chr(34) if i else ""}/>'
                    for i in codes.values())
    parts = {
        "[Content_Types].xml": f'<Types xmlns="{PACKAGE}/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.'
                               f'relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" '
                               f'ContentType="{KIND}.sheet.main+xml"/><Override PartName="/xl/styles.xml" ContentType="{KIND}.styles+xml"/>'
                               f'<Override PartName="/xl/worksheets/sheet1.xml" ContentType="{KIND}.worksheet+xml"/></Types>',
        "_rels/.rels": f'<Relationships xmlns="{PACKAGE}/relationships"><Relationship Id="rId1" Type="{OFFICE}/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        "xl/workbook.xml": f'<workbook xmlns="{SPACE}" xmlns:r="{OFFICE}"><sheets><sheet name={quoteattr(title)} sheetId="1" r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": f'<Relationships xmlns="{PACKAGE}/relationships"><Relationship Id="rId1" Type="{OFFICE}/worksheet" Target="worksheets/sheet1.xml"/>'
                                      f'<Relationship Id="rId2" Type="{OFFICE}/styles" Target="styles.xml"/></Relationships>',
        "xl/styles.xml": f'<styleSheet xmlns="{SPACE}">' + (f'<numFmts count="{len(codes) - 1}">{formats}</numFmts>' if formats else "")
                         + '<fonts count="1"><font><sz val="11"/><name val="Calibri"/><family val="2"/></font></fonts><fills count="2"><fill><patternFill patternType="none"/>'
                           '</fill><fill><patternFill patternType="gray125"/></fill></fills><borders count="1"><border/></borders><cellStyleXfs count="1"><xf/></cellStyleXfs>'
                         + f'<cellXfs count="{len(codes)}">{looks}</cellXfs></styleSheet>',
    }
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as package:
        for name, text in parts.items():
            package.writestr(name, HEAD + text)
        with package.open("xl/worksheets/sheet1.xml", "w", force_zip64=True) as sheet, open(body, "rb") as file:
            sheet.write(f'{HEAD}<worksheet xmlns="{SPACE}">{f"<cols>{columns}</cols>" if columns else ""}<sheetData>'.encode())
            while piece := file.read(1 << 20):
                sheet.write(piece)
            sheet.write(b'</sheetData><pageSetup paperSize="9"/></worksheet>')
    os.remove(body)
