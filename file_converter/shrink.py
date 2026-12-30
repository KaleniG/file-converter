"""Compresses the pictures in a PDF, and leaves everything else as it is. Run as a
program of its own:

  python -m file_converter.shrink FILE NEW-FILE DOTS-PER-INCH QUALITY
"""

import io
import sys

import pikepdf
from PIL import Image

SMALL = 20_000  # bytes. Not worth it below


def shrink(path: str, out: str, dots: int, quality: int):
    Image.MAX_IMAGE_PIXELS = None
    with pikepdf.open(path) as pdf:
        boxes = [[float(v) for v in page.mediabox] for page in pdf.pages]
        # As many pixels as the largest page needs. Where each picture is, and how large, isn't looked up.
        most = max(max(abs(b[2] - b[0]), abs(b[3] - b[1])) for b in boxes) / 72 * dots
        for item in pdf.objects:
            if isinstance(item, pikepdf.Stream) and item.get("/Subtype") == "/Image" and int(item.get("/Length", 0)) > SMALL:
                try:
                    _shrink(item, most, quality)
                except Exception:  # an unusual one, which can stay
                    continue
        pdf.save(out)


def _shrink(item, most: float, quality: int):
    if item.get("/ImageMask") or item.get("/Decode") or item.get("/Mask"):
        return
    before = len(item.read_raw_bytes())
    picture = pikepdf.PdfImage(item).as_pil_image()
    if picture.mode not in ("RGB", "L", "P"):  # not the ones for printing
        return
    if picture.mode == "P":
        picture = picture.convert("RGB")
    scale = most / max(picture.size)
    if scale < 1:
        picture = picture.resize((max(1, round(picture.width * scale)), max(1, round(picture.height * scale))), Image.Resampling.LANCZOS)
    made = io.BytesIO()
    picture.save(made, "JPEG", quality=quality, optimize=True)
    if made.tell() > 0.8 * before:
        return
    item.write(made.getvalue(), filter=pikepdf.Name.DCTDecode)
    item.Width, item.Height, item.BitsPerComponent = *picture.size, 8
    item.ColorSpace = pikepdf.Name.DeviceRGB if picture.mode == "RGB" else pikepdf.Name.DeviceGray


if __name__ == "__main__":
    shrink(sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4]))
