"""Shows the value of a cell the way its number format says: 0.5 as 50%, or 46053
as 31/01/2026."""

import datetime
import functools
import re
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction

MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]
DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
# One piece of a format: a quoted text, something in brackets, an escaped sign, ...
PIECE = re.compile(r'"([^"]*)"|\[([^\]]*)\]|\\(.)|_(.)|\*(.)|(General)|(AM/PM|A/P|am/pm|a/p)|(E[+-])|([yYmMdDhHsSeEgGbB])\9*'
                   r'|(\.0+(?=[^0#?]|$))|(.)', re.S)
LENGTHS = {"h", "m", "s"}


def show(value, code: str | None, from_1904: bool = False) -> str:
    """Dates are numbers, as in the files: days since 1900, or 1904."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    sections = _sections(code or "General")
    if isinstance(value, str):
        section = sections[3] if len(sections) > 3 else sections[0] if any(p[0] == "@" for p in sections[0]) else None
        return "".join(value if kind == "@" else text for kind, text in section if kind in "@t") if section else value
    if from_1904 and any(kind == "d" for kind, _ in sections[0]):
        value += 1462
    try:
        return _choose(value, sections)
    except (ValueError, ArithmeticError):
        return general(value)


def general(value) -> str:
    if isinstance(value, int):
        return str(value)
    if value == int(value) and abs(value) < 1e15:
        return str(int(value))
    shown = f"{value:.15g}"
    if "e" in shown and 1e-10 < abs(value) < 1:
        shown = f"{Decimal(shown):f}"
    return re.sub(r"e([+-])0*(\d+)", r"E\1\2", shown)


@functools.lru_cache(maxsize=1000)
def _sections(code: str) -> list[list[tuple[str, str]]]:
    """The parts between the semicolons, each as (kind, text): t text, c condition,
    d date, l length of time, a AM/PM, f fraction of a second, g General, E exponent, or the sign itself."""
    sections = [[]]
    for match in PIECE.finditer(code):
        quoted, bracket, escaped, wide, _fill, whole, noon, exponent, date, seconds, sign = match.groups()
        pieces = sections[-1]
        if quoted is not None:
            pieces.append(("t", quoted))
        elif bracket is not None:
            if bracket.startswith("$"):
                pieces.append(("t", bracket[1:].partition("-")[0]))
            elif bracket[:1] in "<>=" and bracket:
                pieces.append(("c", bracket))
            elif bracket and set(bracket.lower()) <= LENGTHS and len(set(bracket.lower())) == 1:
                pieces.append(("l", bracket.lower()))
        elif escaped is not None:
            pieces.append(("t", escaped))
        elif wide is not None:
            pieces.append(("t", " "))
        elif whole:
            pieces.append(("g", ""))
        elif noon:
            pieces.append(("a", noon))
        elif exponent:
            pieces.append(("E", exponent))
        elif date:
            pieces.append(("d", match[0].lower()))
        elif seconds:
            pieces.append(("f", seconds) if pieces and pieces[-1][0] in "dl" and pieces[-1][1][0] == "s" else (".", "."))
            if pieces[-1][0] == ".":
                pieces += [("0", "0")] * (len(seconds) - 1)
        elif sign == ";":
            sections.append([])
        elif sign is not None:
            pieces.append((sign, sign) if sign in "0#?.,%/@" else ("t", sign))
    return sections


def _choose(value, sections) -> str:
    conditions = [next((text for kind, text in s if kind == "c"), None) for s in sections]
    if any(conditions):
        for section, condition in zip(sections, conditions):
            if condition is None or _holds(value, condition):
                return _number(value, section, sign=True)
    if len(sections) > 1 and value < 0:
        return _number(-value, sections[1], sign=False) if sections[1] else ""
    if len(sections) > 2 and value == 0:
        return _number(value, sections[2], sign=False) if sections[2] else ""
    return _number(value, sections[0], sign=True)


def _holds(value, condition: str) -> bool:
    match = re.fullmatch(r"(<=|>=|<>|<|>|=)\s*(-?[\d.]+)", condition)
    if not match:
        return False
    limit = float(match[2])
    return {"<": value < limit, ">": value > limit, "=": value == limit, "<=": value <= limit, ">=": value >= limit,
            "<>": value != limit}[match[1]]


def _number(value, section, sign: bool) -> str:
    kinds = [kind for kind, _ in section]
    if "d" in kinds or "l" in kinds:
        return _date(value, section)
    if "g" in kinds:
        return "".join(general(value) if kind == "g" else text for kind, text in section if kind in "gt")
    if not set(kinds) & set("0#?"):
        return ("-" if sign and value < 0 else "") + "".join(general(abs(value)) if kind == "@" else text for kind, text in section if kind in "t@%")
    minus = sign and value < 0
    number = abs(Decimal(repr(value)))
    number *= Decimal(100) ** kinds.count("%")
    if "/" in kinds:
        shown = _fraction(number, section)
    elif "E" in kinds:
        shown = _exponent(number, section)
    else:
        shown = _digits(number, section)
    return ("-" if minus and re.search(r"[1-9]", shown) else "") + shown


def _digits(number: Decimal, section) -> str:
    places = [i for i, (kind, _) in enumerate(section) if kind in "0#?"]
    # Commas after the last digit divide by a thousand, others group.
    last, shrink = places[-1], 0
    point = next((i for i, (kind, _) in enumerate(section) if kind == "."), None)
    end = max((i for i in places if point is None or i < point), default=last)
    for start in {last, end}:
        i = start + 1
        while i < len(section) and section[i][0] == ",":
            shrink, i = shrink + 1, i + 1
    grouped = any(kind == "," and places[0] < i < end for i, (kind, _) in enumerate(section))
    number /= Decimal(1000) ** shrink
    whole_places = [i for i in places if point is None or i < point]
    part_places = [i for i in places if point is not None and i > point]
    number = number.quantize(Decimal(1).scaleb(-len(part_places)), rounding=ROUND_HALF_UP)
    whole, _, part = f"{number:f}".partition(".")
    whole = whole.lstrip("0")
    least = sum(section[i][0] == "0" for i in whole_places)
    whole = whole.rjust(least, "0") if least > len(whole) else whole
    part = part.ljust(len(part_places), "0")
    while part.endswith("0") and section[part_places[len(part) - 1]][0] in "#?":
        part = part[:-1]
    # Digits go into their places from the right; the first place takes all that is left.
    filled, rest = {}, whole
    simple = all(section[i][0] in "0#?," for i in range(whole_places[0], whole_places[-1])) if whole_places else True
    if whole_places:
        if simple or grouped:
            filled[whole_places[0]] = _group(whole) if grouped else whole
        else:
            for i in reversed(whole_places[1:]):
                filled[i], rest = (rest[-1:] or ("0" if section[i][0] == "0" else "")), rest[:-1]
            filled[whole_places[0]] = rest
    for i, digit in zip(part_places, part):
        filled[i] = digit
    shown = []
    for i, (kind, text) in enumerate(section):
        if kind in "0#?":
            shown.append(filled.get(i, " " if kind == "?" else ""))
        elif kind == ".":
            shown.append("." if part or "0" in [section[p][0] for p in part_places] or not part_places else "")
        elif kind in "t%":
            shown.append(text)
    if not whole_places:
        shown.insert(point or 0, whole)
    return "".join(shown)


def _group(whole: str) -> str:
    return re.sub(r"(?<=\d)(?=(\d{3})+$)", ",", whole)


def _exponent(number: Decimal, section) -> str:
    at = [kind for kind, _ in section].index("E")
    front, back = section[:at], section[at + 1:]
    wide = max(1, sum(kind in "0#?" for kind, _ in front[:next((i for i, p in enumerate(front) if p[0] == "."), at)]))
    power = 0
    if number:
        power = number.adjusted() - (wide - 1)
        if wide > 1:
            power = number.adjusted() // wide * wide
    shown = _digits(number.scaleb(-power), front)
    if number and shown.lstrip("0 ").startswith("10") and wide == 1:  # rounded up
        power += 1
        shown = _digits(number.scaleb(-power), front)
    digits = sum(kind in "0#?" for kind, _ in back)
    plus = "-" if power < 0 else "+" if section[at][1] == "E+" else ""
    return f"{shown}E{plus}{abs(power):0{digits}}" + "".join(text for kind, text in back if kind == "t")


def _fraction(number: Decimal, section) -> str:
    """Such as # ?/? or # ??/16."""
    kinds = [kind for kind, _ in section]
    slash = kinds.index("/")
    below = "".join(text for kind, text in section[slash + 1:] if text.isdigit() or kind in "0#?")
    fixed = int(below) if below.isdigit() and int(below) else 0
    gap = any(kind == "t" and not text.strip() for kind, text in section[:slash])  # a whole number of its own
    whole = int(number) if gap else 0
    rest = Fraction(number) - whole
    if fixed:
        top, bottom = round(rest * fixed), fixed
    else:
        near = rest.limit_denominator(10 ** max(1, len(below)) - 1)
        top, bottom = near.numerator, near.denominator
    if top == bottom and gap:
        whole, top = whole + 1, 0
    if not top and gap:
        return str(whole)
    return f"{whole} {top}/{bottom}" if whole else f"{top}/{bottom}"


def _date(days, section) -> str:
    # Excel thinks that 1900 had a 29th of February.
    length = datetime.timedelta(days=days)
    value = datetime.datetime(1899, 12, 31 if 1 <= days < 60 else 30) + length
    kinds = [kind for kind, _ in section]
    digits = max((len(text) - 1 for kind, text in section if kind == "f"), default=0)
    half = datetime.timedelta(microseconds=500_000 // 10 ** digits)  # 11:59:59.9999 is noon
    if digits == 0 or value.microsecond:
        value, length = value + half, length + half
    noon = "a" in kinds
    shown, clock = [], [text[0] if kind in "dl" else "" for kind, text in section]
    for i, (kind, text) in enumerate(section):
        if kind == "l":
            seconds = length // datetime.timedelta(seconds=1)
            shown.append(f"{seconds // {'h': 3600, 'm': 60, 's': 1}[text[0]]:0{len(text)}}")
        elif kind == "f":
            shown.append("." + f"{value.microsecond:06}"[:digits])
        elif kind == "a":
            half_day = "AM" if value.hour < 12 else "PM"
            half_day = half_day if len(text) > 3 else half_day[0]
            shown.append(half_day.lower() if text.islower() else half_day)
        elif kind == "d":
            before = next((c for c in reversed(clock[:i]) if c), "")
            after = next((c for c in clock[i + 1:] if c), "")
            shown.append(_date_piece(value, text, noon, minutes=before == "h" or after == "s"))
        else:
            shown.append(text)
    return "".join(shown)


def _date_piece(value: datetime.datetime, text: str, noon: bool, minutes: bool) -> str:
    size = len(text)
    if text[0] == "y" or text[0] == "e":
        return f"{value.year % 100:02}" if size <= 2 and text[0] == "y" else str(value.year)
    if text[0] == "m" and not (minutes and size <= 2):
        name = MONTHS[value.month - 1]
        return [str(value.month), f"{value.month:02}", name[:3], name, name[0]][min(size, 5) - 1]
    if text[0] == "d":
        name = DAYS[value.weekday()]
        return [str(value.day), f"{value.day:02}", name[:3], name][min(size, 4) - 1]
    if text[0] in "gb":
        return ""
    number = {"h": (value.hour - 1) % 12 + 1 if noon else value.hour, "m": value.minute, "s": value.second}[text[0]]
    return f"{number:0{min(size, 2)}}"
