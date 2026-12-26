"""Data files: JSON, YAML, TOML, XML and CSV. Everything is read into plain
lists, dictionaries and values, and written from them."""

import csv
import datetime
import io
import json
import tomllib
from xml.etree import ElementTree

import tomli_w
import yaml

from .tools import ConversionError, Unreadable

NAMES = {"json": "JSON", "yaml": "YAML", "toml": "TOML", "xml": "XML", "csv": "CSV", "tsv": "TSV"}


def read(text: str, fmt: str):
    try:
        if fmt == "json":
            return json.loads(text)
        if fmt == "yaml":
            documents = list(yaml.load_all(text, Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader)))
            return documents[0] if len(documents) == 1 else documents
        if fmt == "toml":
            return tomllib.loads(text)
        if fmt == "xml":
            root = ElementTree.fromstring(text)
            return {root.tag: _from_xml(root)}
        return _from_csv(text, "\t" if fmt == "tsv" else None)
    except (ValueError, yaml.YAMLError, ElementTree.ParseError, RecursionError) as error:
        where = " ".join(str(error).split())
        raise Unreadable(f"Not valid {NAMES[fmt]}: {where[:160]}") from error


def write(value, fmt: str, name: str = "data") -> str:
    value = _plain(value, keep_dates=fmt in ("toml", "yaml"))
    if fmt == "json":
        return json.dumps(value, indent=2, ensure_ascii=False) + "\n"
    if fmt == "yaml":
        return yaml.safe_dump(value, allow_unicode=True, sort_keys=False, width=1000)
    if fmt == "toml":
        value = _without_nulls(value)
        # TOML files are always a table with names.
        return tomli_w.dumps(value if isinstance(value, dict) else {"items": value})
    if fmt == "xml":
        if isinstance(value, dict) and len(value) == 1 and not isinstance(next(iter(value.values())), list):
            (tag, inside), = value.items()
        else:
            tag, inside = "data", value if isinstance(value, dict) else {"item": value}
        root = _to_xml(tag, inside)
        ElementTree.indent(root)
        return '<?xml version="1.0" encoding="UTF-8"?>\n' + ElementTree.tostring(root, encoding="unicode") + "\n"
    return _to_csv(value, "\t" if fmt == "tsv" else ",")


def _plain(value, keep_dates: bool):
    """Only what every format knows; names are always text."""
    if isinstance(value, dict):
        return {k if isinstance(k, str) else _text(k): _plain(v, keep_dates) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_plain(v, keep_dates) for v in value]
    if isinstance(value, (datetime.date, datetime.time)):  # also datetime.datetime
        return value if keep_dates and not isinstance(value, datetime.time) else value.isoformat()
    if isinstance(value, bytes):
        import base64
        return base64.b64encode(value).decode()
    return value


def _without_nulls(value):
    if isinstance(value, dict):
        return {k: _without_nulls(v) for k, v in value.items() if v is not None}
    if isinstance(value, list):
        return [_without_nulls(v) for v in value if v is not None]
    return value


def _text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


# ── XML: <a id="1">text<b/></a> is {"a": {"@id": "1", "#text": "text", "b": ""}} ──
def _from_xml(element):
    text = (element.text or "").strip()
    if not len(element) and not element.attrib:
        return text
    found: dict = {f"@{k}": v for k, v in element.attrib.items()}
    if text:
        found["#text"] = text
    for child in element:
        inside = _from_xml(child)
        if child.tag not in found:
            found[child.tag] = inside
        elif isinstance(found[child.tag], list):
            found[child.tag].append(inside)
        else:
            found[child.tag] = [found[child.tag], inside]
    return found


def _tag(name: str) -> str:
    """A name XML allows."""
    clean = "".join(c if c.isalnum() or c in "_-.{}:/" and (c not in ":/" or "{" in name) else "_" for c in name) or "_"
    return clean if clean[0].isalpha() or clean[0] in "_{" else f"_{clean}"


def _to_xml(name: str, value):
    element = ElementTree.Element(_tag(name))
    if isinstance(value, dict):
        for key, inside in value.items():
            if key.startswith("@") and not isinstance(inside, (dict, list)):
                element.set(_tag(key[1:]), _text(inside))
            elif key == "#text" and not isinstance(inside, (dict, list)):
                element.text = _text(inside)
            elif isinstance(inside, list):
                for item in inside:
                    element.append(_to_xml(key, item))
            else:
                element.append(_to_xml(key, inside))
    elif isinstance(value, list):
        for item in value:
            element.append(_to_xml("item", item))
    else:
        element.text = _text(value)
    return element


# ── Tables ──
def separator(text: str) -> str:
    """Of a CSV: Italian ones, for example, use ;"""
    try:
        return csv.Sniffer().sniff(text[:20000], delimiters=",;\t|").delimiter
    except csv.Error:
        first = text.partition("\n")[0]
        return ";" if first.count(";") > first.count(",") else ","


def _from_csv(text: str, delimiter: str | None) -> list[dict]:
    rows = [r for r in csv.reader(io.StringIO(text), delimiter=delimiter or separator(text)) if any(r)]
    if not rows:
        return []
    names = []
    for index, name in enumerate(rows[0]):
        name = name.strip() or f"column {index + 1}"
        names.append(name if name not in names else f"{name} ({index + 1})")
    # Values stay text: 007 and 1,50 would change as numbers.
    return [{**{n: "" for n in names}, **{names[i] if i < len(names) else f"column {i + 1}": v for i, v in enumerate(row)}}
            for row in rows[1:]]


def table_of(value) -> list[dict] | None:
    """The rows in some data, or None when it isn't a table: a list, or a list
    that is the only thing in the file."""
    for _ in range(3):
        if isinstance(value, dict) and len(value) == 1 and isinstance(next(iter(value.values())), (list, dict)):
            value = next(iter(value.values()))
        else:
            break
    if isinstance(value, dict):
        value = [value]
    if not isinstance(value, list) or not value:
        return None
    return [_flat(v) if isinstance(v, dict) else {f"column {i + 1}": _cell(c) for i, c in enumerate(v)} if isinstance(v, list)
            else {"value": _cell(v)} for v in value]


def _cell(value) -> str:
    return json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list)) else _text(value)


def _flat(value: dict, before: str = "") -> dict:
    """{"a": {"b": 1}} becomes {"a.b": 1}."""
    found = {}
    for key, inside in value.items():
        if isinstance(inside, dict) and inside:
            found.update(_flat(inside, f"{before}{key}."))
        else:
            found[before + key] = _cell(inside)
    return found


def _to_csv(value, delimiter: str) -> str:
    rows = table_of(value)
    if rows is None:
        raise ConversionError("There is no list in this file to make a table of.")
    names = list(dict.fromkeys(name for row in rows for name in row))
    out = io.StringIO()
    writer = csv.DictWriter(out, names, delimiter=delimiter, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue()
