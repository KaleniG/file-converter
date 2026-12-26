"""Reads the text in pictures and scanned PDFs, with OCRmyPDF and Tesseract."""

import os
import shutil

from .options import Options
from .probe import Source
from .tools import Control, ConversionError, linked

LANGUAGES = [("eng", "English"), ("ita", "Italian"), ("ita+eng", "Italian and English")]
# Pictures of a page. The others are drawings, animations or icons.
IMAGES = {"jpg", "png", "webp", "avif", "heic", "jxl", "tiff", "bmp", "gif", "other-image", "raw", "psd"}
READABLE = IMAGES | {"pdf"}


def installed() -> bool:
    return shutil.which("ocrmypdf") is not None


def convert(source: Source, target: str, options: Options, out: str, work: str, control: Control):
    """target: txt, or pdf for the same pages with text to select and search."""
    page = linked(source.path, work)
    command = ["ocrmypdf", "--quiet", "--language", options.language, "--output-type", "pdf", "--rotate-pages",
               "--mode", "skip", "--optimize", "0"]
    if source.format != "pdf":
        # Tesseract reads letters of about 30 pixels best, so small pictures are enlarged.
        longer = max(source.width, source.height) or 1
        size = ["-resize", "200%"] if longer < 1800 else []
        pages = os.path.join(work, "pages.pdf")
        frames = "" if source.format == "tiff" else "[0]"
        names = os.path.join(work, "scan-%04d.png")
        control.run(["magick", page + frames, "-auto-orient", "-background", "white", "-alpha", "remove", "-alpha", "off",
                     *size, "-strip", "-units", "PixelsPerInch", "-density", "300", names])
        made = [os.path.join(work, n) for n in sorted(os.listdir(work)) if n.startswith("scan-")]
        control.run(["img2pdf", "-o", pages, *made])
        page = pages
    control.on_progress(0.1)
    read = os.path.join(work, "read.pdf")
    try:
        control.run([*command, page, read], env={"OMP_THREAD_LIMIT": "2"})
    except ConversionError as error:
        if "DigitalSignature" in str(error) or "signature" in str(error).lower():
            raise ConversionError("This PDF is digitally signed, and adding text would break the signature.") from error
        raise
    control.on_progress(0.9)
    text = control.run(["pdftotext", "-layout", "-nopgbrk", "-enc", "UTF-8", read, "-"])
    if not text.strip():
        raise ConversionError("No text was found.")
    if target == "txt":
        with open(out, "w") as file:
            file.write("\n".join(line.rstrip() for line in text.splitlines()).strip() + "\n")
    else:
        os.replace(read, out)


def check(source: Source, target: str, out: str, control: Control):
    if target == "pdf" and "Pages:" not in control.run(["pdfinfo", out]):
        raise ConversionError("The new file can't be read back.")
