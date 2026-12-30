"""Word, Excel, PowerPoint and OpenDocument files, with the converter of ONLYOFFICE
(x2t). What it leaves out is in sheets.py and slides.py."""

import hashlib
import locale
import os
import re
import shutil
import tempfile
import threading
import time
import zipfile
from xml.sax.saxutils import escape

from .tools import Control, ConversionError, installed_fonts

# Its numbers for the formats.
FORMATS = {
    "docx": 65, "odt": 67, "rtf": 68, "pptx": 129, "odp": 131, "xlsx": 257, "xls": 258, "ods": 259, "pdf": 513,
    "sheet": 8194,  # its own format for spreadsheets
}
LOCKED = {90, 91}  # what it returns for files with a password
LIMITS = ["timeout", "20", "prlimit", "--data=2000000000"]


def convert(path: str, target: str, out: str, folder: str, control: Control, *settings: tuple[str, object], quickly=False) -> str:
    """Makes out in this format. folder is for temporary files. quickly: give up on
    what takes unreasonably long, or too much memory."""
    program = shutil.which("x2t")
    if program is None:
        raise ConversionError("ONLYOFFICE is missing.")
    home = os.path.join(os.path.dirname(os.path.realpath(program)), "..")
    work = tempfile.mkdtemp(prefix="x2t-", dir=folder)
    settings = {
        "m_sKey": "file-converter", "m_sFileFrom": os.path.abspath(path), "m_sFileTo": os.path.abspath(out),
        "m_nFormatTo": FORMATS[target], "m_sTempDir": work, "m_sThemeDir": os.path.join(home, "editors/sdkjs/slide/themes"),
        "m_bDontSaveAdditional": "true", **dict(settings),
    }
    if target == "pdf" or "m_bFromChanges" in settings:
        settings["m_sFontDir"] = fonts(home, control)
        settings["m_sAllFontsPath"] = os.path.join(settings["m_sFontDir"], "AllFonts.js")
        settings["m_nLcid"] = language()
    orders = os.path.join(work, "orders.xml")
    with open(orders, "w", encoding="utf-8") as file:
        file.write('<?xml version="1.0" encoding="utf-8"?><TaskQueueDataConvert '
                   'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xmlns:xsd="http://www.w3.org/2001/XMLSchema">')
        file.writelines(f"<{name}>{escape(str(value))}</{name}>" for name, value in settings.items())
        file.write("</TaskQueueDataConvert>")
    try:
        control.run([*(LIMITS if quickly else []), program, orders], env={"HOME": work})
    except ConversionError as error:
        if error.code in LOCKED:
            raise ConversionError("Protected by a password.") from error
        if "disk is full" in str(error):
            raise
        raise ConversionError("ONLYOFFICE can't open this file. It may be damaged.") from error
    if not os.path.exists(out) or not os.path.getsize(out):
        raise ConversionError("ONLYOFFICE made nothing out of this file.")
    return out


def language() -> int:
    """How to write dates and numbers in sheets that leave it to the country of the
    reader, as a number of Windows. American without one."""
    name = next((v for k in ("LC_ALL", "LC_TIME", "LANG") if (v := os.environ.get(k))), "").partition(".")[0]
    return next((number for number, known in locale.windows_locale.items() if known == name), 0x409)


_fonts_lock = threading.Lock()


def fonts(home: str, control: Control) -> str:
    """The folder with its list of the installed fonts. Made once, and again when
    the fonts change."""
    program = shutil.which("allfontsgen")
    files = installed_fonts(control)
    key = hashlib.sha256("\n".join([os.path.realpath(home), os.path.realpath(program or ""), *files]).encode()).hexdigest()[:16]
    with _fonts_lock:
        for top in (os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "file-converter"),
                    os.path.join(tempfile.gettempdir(), f"file-converter-{os.getuid()}")):  # without a home folder, as in tests
            folder = os.path.join(top, f"fonts-{key}")
            if os.path.exists(os.path.join(folder, "font_selection.bin")):
                return folder
            try:
                os.makedirs(top, exist_ok=True)
                made = tempfile.mkdtemp(prefix="new-", dir=top)
                break
            except OSError:
                continue
        else:
            raise ConversionError("There is no place for temporary files.")
        try:
            control.run([program, f"--input={home}/fonts", f"--allfonts={made}/AllFonts.js",
                         f"--selection={made}/font_selection.bin", "--use-system=true"],
                        env={"CUSTOM_FONTS_PATHS": ":".join(dict.fromkeys(map(os.path.dirname, files)))})
            os.rename(made, folder)
        except BaseException as error:
            shutil.rmtree(made, ignore_errors=True)
            if not isinstance(error, OSError) or not os.path.exists(folder):  # else somebody was faster
                raise
        for name in os.listdir(top):  # of fonts that were there before
            old = os.path.join(top, name)
            if name.startswith(("fonts-", "new-")) and old != folder and os.path.getmtime(old) < time.time() - 86400:
                shutil.rmtree(old, ignore_errors=True)
    return folder


def calculated(path: str, folder: str, control: Control) -> str:
    """The same XLSX with the results of its formulas, as if it was opened and saved."""
    state = os.path.join(folder, "state")
    os.makedirs(os.path.join(state, "changes"))
    with open(os.path.join(state, "changes", "changes0.json"), "w") as file:
        file.write("[]")
    made = convert(path, "sheet", os.path.join(state, "Editor.bin"), folder, control)
    return convert(made, "xlsx", os.path.join(folder, "calculated.xlsx"), folder, control,
                   ("m_bFromChanges", "true"), ("m_nFormatFrom", FORMATS["sheet"]))


def uncalculated(path: str) -> bool:
    """Whether an XLSX has formulas without results, as programs that aren't
    spreadsheets write them."""
    with zipfile.ZipFile(path) as package:
        return any(re.search(rb"<f(?:\s[^>]*)?(?:/>|>[^<]*</f>)\s*(?:<v\s*/>|<v></v>)?\s*</c>", package.read(name))
                   for name in package.namelist() if name.startswith("xl/worksheets/") and name.endswith(".xml"))
