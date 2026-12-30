"""Spreadsheets: what ONLYOFFICE's converter leaves to others. Reading CSV, writing
CSV and web pages, and how sheets are printed. Works on XLSX files."""

import csv
import datetime
import html
import io
import os
import re
from html.parser import HTMLParser

from . import xlsx
from .cellformat import show
from .tools import ConversionError
from .xlsx import Book, Sheet, Style

MAX_PAGES = 1500  # ONLYOFFICE stops there
PAPERS = {1: 215.9, 3: 279.4, 5: 215.9, 6: 139.7, 7: 184.1, 8: 297, 9: 210, 11: 148, 12: 250, 13: 176, 66: 420, 70: 105}  # how wide, in millimeters
PRINTING = '{"spreadsheetLayout": {"ignorePrintArea": false}}'  # all sheets, not only the one that is open
INCH = 25.4
PIXEL = INCH / 96
CHARACTER = 7 * PIXEL  # the width of columns is counted in these


# ── From CSV ──────────────────────────────────────────────────────────────
def from_table(rows, title: str, out: str):
    """One sheet out of lists of texts, with numbers and dates as such where they
    can't be mistaken."""
    title = re.sub(r"[^\w .-]", "_", title).strip(" .")[:31] or "Sheet"
    widths: dict[int, int] = {}

    def cells_of():
        for row in rows:
            cells = []
            for column, shown in enumerate(row, 1):
                shown = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", "", shown)
                cells.append(_value(shown) if shown else None)
                if shown:
                    widths[column] = max(widths.get(column, 7), min(58, max(map(len, shown.split("\n")))))
            yield cells

    try:
        xlsx.write(out, title, cells_of(), lambda: {column: width + 2 for column, width in widths.items()})
    except csv.Error as error:
        raise ConversionError("This table can't be read.") from error


def _value(shown: str):
    """(value, number format): numbers and ISO dates. Everything else stays text, also
    007, very long numbers and 1,50."""
    if re.fullmatch(r"0|-?[1-9]\d{0,14}", shown):
        return int(shown), None
    if re.fullmatch(r"-?(0|[1-9]\d*)\.\d+", shown) and len(shown.strip("-0.").replace(".", "")) <= 15:
        return float(shown), "0." + "0" * len(shown.partition(".")[2]) if shown.endswith("0") else None
    if re.fullmatch(r"\d{4}-\d\d-\d\d([ T]\d\d:\d\d(:\d\d)?)?", shown):
        try:
            value = datetime.datetime.fromisoformat(shown)
        except ValueError:
            return shown, None
        if value > datetime.datetime(1900, 3, 1):
            days = (value - datetime.datetime(1899, 12, 30)) / datetime.timedelta(days=1)
            return int(days) if days == int(days) else days, "yyyy-mm-dd" + {10: "", 16: " hh:mm", 19: " hh:mm:ss"}[len(shown)]
    return shown, None


def read_table(text: str, separator: str):
    return csv.reader(io.StringIO(text, newline=""), delimiter=separator)


class PageTables(HTMLParser):
    """The rows of all tables in a web page. Many programs save those as "Excel"."""

    def __init__(self, page: str):
        super().__init__()
        self.rows: list[list[str]] = []
        self._cell: list[str] | None = None
        self._empty = 0  # columns that a wide cell takes besides its own
        self.feed(page)
        self.close()
        if not self.rows:
            raise ConversionError("There is no table in this file.")

    def handle_starttag(self, tag, attributes):
        if tag == "tr":
            self._end_cell()
            self.rows.append([])
        elif tag in ("td", "th"):
            self._end_cell()
            if not self.rows:
                self.rows.append([])
            span = dict(attributes).get("colspan") or "1"
            self._cell, self._empty = [], min(int(span), 1000) - 1 if span.isdigit() else 0
        elif tag == "br" and self._cell is not None:
            self._cell.append("\n")

    def handle_endtag(self, tag):
        if tag in ("td", "th", "tr", "table"):
            self._end_cell()

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(re.sub(r"\s+", " ", data))

    def _end_cell(self):
        if self._cell is not None:
            self.rows[-1] += [re.sub(r" *\n *", "\n", "".join(self._cell)).strip()] + [""] * max(self._empty, 0)
            self._cell = None


def separate(text: str, before: str, after: str) -> str:
    """The same table with another sign between the values."""
    out = io.StringIO(newline="")
    try:
        csv.writer(out, delimiter=after, lineterminator="\n").writerows(read_table(text, before))
    except csv.Error as error:
        raise ConversionError("This table can't be read.") from error
    return out.getvalue()


# ── To CSV ────────────────────────────────────────────────────────────────
def to_tables(path: str, folder: str, target: str):
    """A file for every sheet, with the values as they are shown."""
    book = Book(path)
    for sheet in book.sheets:
        name = re.sub(r"[/\x00-\x1f]", "_", sheet.title).strip(" .") or "Sheet"
        shown = {r: {c: text for c, cell in row.items() if (text := shown_as(book, cell))} for r, row in sheet.rows.items()}
        shown = {r: row for r, row in shown.items() if row}
        width = max((max(row) for row in shown.values()), default=0)
        with open(os.path.join(folder, f"{name}.{target}"), "w", newline="", encoding="utf-8") as file:
            writer = csv.writer(file, delimiter="\t" if target == "tsv" else ",", lineterminator="\n")
            for r in range(1, max(shown, default=0) + 1):
                row = shown.get(r, {})
                writer.writerow([row.get(c, "") for c in range(1, width + 1)])


def shown_as(book: Book, cell: xlsx.Cell) -> str:
    return show(cell.value, style_of(book, cell).code, book.from_1904)


def style_of(book: Book, cell: xlsx.Cell) -> Style:
    return book.styles[cell.style] if cell.style < len(book.styles) else PLAIN


PLAIN = Style()


# ── To a web page ─────────────────────────────────────────────────────────
PAGE = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>{title}</title>
<style>
body {{ font-family: Calibri, Carlito, sans-serif; font-size: 11pt; color: #000; background: #fff; }}
nav a {{ margin-right: 1em; }}
table {{ border-collapse: collapse; table-layout: fixed; width: 0; }}
td {{ padding: 1px 3px; vertical-align: bottom; overflow-wrap: break-word; }}
td.n {{ white-space: nowrap; }}
{styles}
</style></head><body>
{body}
</body></html>
"""


def to_page(path: str, title: str, out: str):
    """The sheets as tables, looking like in the spreadsheet."""
    book = Book(path)
    styles: dict[str, str] = {}
    sheets = [s for s in book.sheets if not s.hidden] or book.sheets
    body = []
    if len(sheets) > 1:
        links = "".join(f'<a href="#sheet{i}">{html.escape(s.title)}</a>' for i, s in enumerate(sheets, 1))
        body.append(f"<nav>{links}</nav>")
    for number, sheet in enumerate(sheets, 1):
        if len(sheets) > 1:
            body.append(f'<h2 id="sheet{number}">{html.escape(sheet.title)}</h2>')
        body.append(_table(book, sheet, styles))
    with open(out, "w", encoding="utf-8") as file:
        file.write(PAGE.format(title=html.escape(title), styles="\n".join(f".{n} {{ {css} }}" for css, n in styles.items()),
                               body="\n".join(body)))


def _table(book: Book, sheet: Sheet, styles: dict[str, str]) -> str:
    last_row, last_column = used(book, sheet)
    if not last_row:
        return "<p>(empty)</p>"
    covered, spans = set(), {}
    for first_row, first, last, final in sheet.merged:
        spans[first_row, first] = (last, final)
        covered.update((r, c) for r in range(first_row, min(last, last_row) + 1) for c in range(first, min(final, last_column) + 1)
                       if (r, c) != (first_row, first))
    widths = column_widths(sheet, last_column)
    shown = [c for c in range(1, last_column + 1) if widths[c - 1]]
    lines = [f'<table style="width:{round(sum(widths) / PIXEL)}px"><colgroup>'
             + "".join(f'<col style="width:{round(widths[c - 1] / PIXEL)}px">' for c in shown) + "</colgroup>"]
    known: dict[int, str] = {}
    for r in range(1, last_row + 1):
        if r in sheet.hidden_rows:
            continue
        row = sheet.rows.get(r, {})
        lines.append(f'<tr style="height:{sheet.heights[r]:g}pt">' if r in sheet.heights else "<tr>")
        for position, c in enumerate(shown):
            if (r, c) in covered:
                continue
            cell = row.get(c)
            if cell is None:
                lines.append("<td></td>")
                continue
            style, text = style_of(book, cell), shown_as(book, cell)
            if cell.style not in known:
                known[cell.style] = _css(style, book)
            css = known[cell.style]
            if style.alignment.get("horizontal", "general") == "general" and text and not isinstance(cell.value, str):
                css = f"{css} text-align: {'center' if isinstance(cell.value, bool) else 'right'};".strip()
            names, extra = [styles.setdefault(css, f"s{len(styles) + 1}")] if css else [], ""
            if (r, c) in spans:
                last, final = spans[r, c]
                across = sum(1 for x in shown if c <= x <= final)
                down = sum(1 for y in range(r, min(last, last_row) + 1) if y not in sheet.hidden_rows)
                extra = (f' colspan="{across}"' if across > 1 else "") + (f' rowspan="{down}"' if down > 1 else "")
            elif text and isinstance(cell.value, str) and style.alignment.get("wrapText") not in ("1", "true"):
                beside = row.get(shown[position + 1]) if position + 1 < len(shown) else None
                if beside is None or beside.value is None:
                    names.append("n")  # runs over the empty cell beside it
            if names:
                extra += f' class="{" ".join(names)}"'
            content = html.escape(text).replace("\n", "<br>")
            if re.match(r"(https?|mailto|ftp):", sheet.links.get((r, c), "")):
                content = f'<a href="{html.escape(sheet.links[r, c])}">{content}</a>'
            lines.append(f"<td{extra}>{content}</td>")
        lines.append("</tr>")
    return "".join(lines) + "</table>"


LINES = {"hair": "1px dotted", "dotted": "1px dotted", "dashed": "1px dashed", "dashDot": "1px dashed", "dashDotDot": "1px dashed",
         "thin": "1px solid", "medium": "2px solid", "mediumDashed": "2px dashed", "mediumDashDot": "2px dashed",
         "mediumDashDotDot": "2px dashed", "slantDashDot": "2px dashed", "thick": "3px solid", "double": "3px double"}


def _css(style: Style, book: Book) -> str:
    font, place = style.font, style.alignment

    def on(name):
        item = font.find(name)
        return item is not None and item.get("val", "1") not in ("0", "false", "none")

    def value(name):
        item = font.find(name)
        return item.get("val", "") if item is not None else ""

    css = []
    if value("name") not in ("", "Calibri", "Carlito"):
        css.append("font-family: '" + re.sub(r"[^\w .-]", "", value("name")) + "', sans-serif")
    if value("sz") not in ("", "11"):
        css.append(f"font-size: {float(value('sz')):g}pt")
    if on("b"):
        css.append("font-weight: bold")
    if on("i"):
        css.append("font-style: italic")
    lines = [shown for name, shown in (("u", "underline"), ("strike", "line-through")) if on(name)]
    if lines:
        css.append("text-decoration: " + " ".join(lines))
    color = _color(font.find("color"), book)
    if color and color != "#000000":
        css.append(f"color: {color}")
    pattern = style.fill.find("patternFill")
    if pattern is not None and pattern.get("patternType", "none") != "none":
        background = _color(pattern.find("fgColor" if pattern.get("patternType") == "solid" else "bgColor"), book)
        if background:
            css.append(f"background: {background}")
    elif style.fill.find("gradientFill") is not None:
        css.append(f"background: {_color(next(style.fill.iter('color'), None), book) or '#ffffff'}")
    for side in ("top", "right", "bottom", "left"):
        line = style.border.find(side)
        if line is not None and line.get("style") in LINES:
            css.append(f"border-{side}: {LINES[line.get('style')]} {_color(line.find('color'), book) or '#000000'}")
    across = {"left": "left", "right": "right", "center": "center", "centerContinuous": "center", "justify": "justify", "fill": "left"}
    if place.get("horizontal") in across:
        css.append(f"text-align: {across[place.get('horizontal')]}")
    if place.get("vertical") in ("top", "center"):
        css.append(f"vertical-align: {'middle' if place.get('vertical') == 'center' else 'top'}")
    if place.get("indent", "0") != "0":
        css.append(f"padding-{'right' if place.get('horizontal') == 'right' else 'left'}: {3 + 9 * float(place.get('indent')):g}px")
    return " ".join(part + ";" for part in css)


# Excel's palette from before it knew all colors; the first eight come twice.
PALETTE = """000000 FFFFFF FF0000 00FF00 0000FF FFFF00 FF00FF 00FFFF 000000 FFFFFF FF0000 00FF00 0000FF FFFF00 FF00FF 00FFFF
800000 008000 000080 808000 800080 008080 C0C0C0 808080 9999FF 993366 FFFFCC CCFFFF 660066 FF8080 0066CC CCCCFF
000080 FF00FF FFFF00 00FFFF 800080 800000 008080 0000FF 00CCFF CCFFFF CCFFCC FFFF99 99CCFF FF99CC CC99FF FFCC99
3366FF 33CCCC 99CC00 FFCC00 FF9900 FF6600 666699 969696 003366 339966 003300 333300 993300 993366 333399 333333""".split()


def _color(item, book: Book) -> str | None:
    if item is None or item.get("auto") in ("1", "true"):
        return None
    if item.get("theme"):
        plain = book.theme[int(item.get("theme"))] if int(item.get("theme")) < len(book.theme) else ""
    elif item.get("indexed"):
        plain = PALETTE[int(item.get("indexed"))] if int(item.get("indexed")) < len(PALETTE) else ""
    else:
        plain = item.get("rgb", "")[-6:]
    if not re.fullmatch(r"[0-9A-Fa-f]{6}", plain):
        return None
    parts, tint = [int(plain[i:i + 2], 16) for i in (0, 2, 4)], float(item.get("tint") or 0)
    if tint:
        parts = [p * (1 + tint) if tint < 0 else p + (255 - p) * tint for p in parts]
    return "#" + "".join(f"{min(255, max(0, round(p))):02x}" for p in parts)


# ── Pages ─────────────────────────────────────────────────────────────────
def used(book: Book, sheet: Sheet) -> tuple[int, int]:
    """The last row and column that show something."""
    visible = {}

    def shows(cell):
        if cell.value is not None:
            return True
        if cell.style not in visible:
            style = style_of(book, cell)
            pattern = style.fill.find("patternFill")
            visible[cell.style] = (pattern is not None and pattern.get("patternType", "none") != "none"
                                   or any(line.get("style", "none") != "none" for line in style.border))
        return visible[cell.style]

    last_row = last_column = 0
    for r, row in sheet.rows.items():
        columns = [c for c, cell in row.items() if shows(cell)]
        if columns:
            last_row, last_column = max(last_row, r), max(last_column, *columns)
    return last_row, last_column


def column_widths(sheet: Sheet, count: int) -> list[float]:
    """In millimeters, 0 for hidden ones."""
    usual = sheet.usual_width or 64 / 7
    widths = [usual] * count
    for size in sheet.columns:
        for column in range(max(1, size.first), min(size.last, count) + 1):
            widths[column - 1] = 0 if size.hidden else usual if size.width is None else size.width
    return [w * CHARACTER for w in widths]


def set_up_pages(path: str, out: str, fit: bool, converted: bool):
    """A copy that prints as it should. With fit, sheets without a scale of their own
    are shrunk to the width of the paper, turned sideways when they are wide.

    Everything is written down, since ONLYOFFICE has other ideas of what is usual."""
    book, settings = Book(path), {}
    for sheet in book.sheets:
        setup = sheet.page["pageSetup"]
        scale, across, down = _whole(setup.get("scale"), 100), 0, 0
        turned = {}
        if sheet.page["pageSetUpPr"].get("fitToPage") in ("1", "true"):
            # Excel leaves out a 1, and ONLYOFFICE a 0 that means as many pages as it takes.
            across, down = (_whole(setup.get(name), 0 if converted else 1) for name in ("fitToWidth", "fitToHeight"))
        elif fit and scale == 100:
            across = 1
            wide = PAPERS.get(_whole(setup.get("paperSize"), 9), PAPERS[9])
            sides = sum(float(sheet.page["pageMargins"].get(side, 0.7)) * INCH for side in ("left", "right"))
            if setup.get("orientation") != "landscape" and sum(column_widths(sheet, used(book, sheet)[1])) > wide - sides:
                turned = {"orientation": "landscape"}
        settings[sheet.part] = {"paperSize": _whole(setup.get("paperSize"), 9), "scale": scale, "fitToWidth": across, "fitToHeight": down, **turned}
    xlsx.set_pages(path, out, settings)


def _whole(text: str | None, usual: int) -> int:
    try:
        return int(float(text)) if text else usual
    except ValueError:
        return usual
