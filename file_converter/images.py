"""Images, with ImageMagick, librsvg, img2pdf and VTracer."""

import os

from .options import BALANCED, BEST, SMALL, Options
from .probe import Source, probe
from .tools import Control, ConversionError, linked

QUALITY = {
    "jpg": {SMALL: 70, BALANCED: 87, BEST: 95},
    "webp": {SMALL: 65, BALANCED: 82, BEST: 93},
    "avif": {SMALL: 45, BALANCED: 62, BEST: 80},
    "heic": {SMALL: 40, BALANCED: 58, BEST: 78},
    "jxl": {SMALL: 70, BALANCED: 88, BEST: 96},
}
# Formats without see-through areas.
OPAQUE = {"jpg", "bmp", "pdf"}
ANIMATED = {"webp", "gif"}
# Drawings have no size in pixels: small ones are drawn at least this large.
SVG_SIZE = 1024
TRACE_SIZE = 1600


def result_size(source: Source, target: str, options: Options) -> tuple[int, int]:
    width, height = source.width, source.height
    if not width or not height:
        return width, height
    longer = max(width, height)
    if source.format == "svg" and longer < SVG_SIZE:
        width, height, longer = width * SVG_SIZE / longer, height * SVG_SIZE / longer, SVG_SIZE
    if options.image_size and longer > options.image_size:
        width, height = width * options.image_size / longer, height * options.image_size / longer
    return max(1, round(width)), max(1, round(height))


def convert(source: Source, target: str, options: Options, out: str, work: str, control: Control):
    link = linked(source.path, work)
    if source.format == "svg":
        width, height = result_size(source, target, options)
        drawn = os.path.join(work, "drawn.png")
        control.run(["rsvg-convert", "--unlimited", "-w", str(width), "-h", str(height), "-o", drawn, link])
        link = drawn
    if target == "pdf":
        _to_pdf(source, link, options, out, work, control)
    elif target == "svg":
        _trace(source, link, options, out, work, control)
    else:
        control.run(["magick", *_read(source, link, target), *_edit(source, target, options),
                     *_write(source, target, options), f"{_prefix(target)}{out}"])
        if target == "tiff" and source.format != "svg" and not options.strip_metadata:
            # ImageMagick leaves it out of TIFFs. The picture is upright already.
            control.run(["exiftool", "-q", "-m", "-overwrite_original", "-TagsFromFile", link, "-exif:all", "-gps:all",
                         "-xmp:all", "-iptc:all", "--Orientation", "--IFD1:all", out])


def _read(source: Source, link: str, target: str) -> list[str]:
    if source.format == "svg":
        return [link]
    if source.format == "raw":
        return ["-define", "dng:use-camera-wb=true", f"{link}[0]"]
    if source.animated and target in ANIMATED:
        return [link, "-coalesce"]
    return [f"{link}[{source.frame}]"]


def _edit(source: Source, target: str, options: Options) -> list[str]:
    args = ["-auto-orient"]
    if source.cmyk:
        args += ["-colorspace", "sRGB", "+profile", "icc"]
    if options.strip_metadata:
        # Everything but the color profile, without which colors can change.
        args += ["+profile", "!icc,*", "+set", "comment"]
    if source.transparent and target in OPAQUE:
        args += ["-background", options.background, "-alpha", "remove", "-alpha", "off"]
    if options.image_size and source.format != "svg":
        args += ["-resize", f"{options.image_size}x{options.image_size}>"]
    return args


def _write(source: Source, target: str, options: Options) -> list[str]:
    if target in QUALITY:
        args = ["-quality", str(QUALITY[target][options.quality])]
        if target == "jpg":
            args += ["-sampling-factor", "4:4:4" if options.quality == BEST else "4:2:0", "-interlace", "JPEG"]
        elif target == "webp":
            args += ["-define", "webp:method=5"]
        elif target == "avif":
            args += ["-define", "heic:speed=6"]
        return args
    if target == "png":
        # The dates ImageMagick adds are those of the file, not of the picture.
        return ["-quality", "95", "-define", "png:exclude-chunks=date,time"]
    if target == "tiff":
        return ["-compress", "zip"]
    if target == "psd":  # with any other type, Photoshop files with few colors come out broken
        return ["-type", "TrueColorAlpha" if source.transparent else "TrueColor", "-compress", "RLE"]
    if target == "gif":
        return ["-layers", "optimize"] if source.animated else []
    if target == "ico":
        return ["-background", "none", "-resize", "256x256>", "-gravity", "center", "-extent",
                "%[fx:max(w,h)]x%[fx:max(w,h)]", "-define", "icon:auto-resize=256,128,64,48,32,16"]
    return []


def _prefix(target: str) -> str:
    return {"bmp": "bmp3:", "jpg": "jpeg:", "heic": "heic:", "avif": "avif:"}.get(target, f"{target}:")


def pages(source: Source, options: Options, work: str, control: Control) -> list[str]:
    """The image as JPG or PNG files that go into a document, one for each page."""
    link = linked(source.path, work)
    if source.format == "svg":
        width, height = result_size(source, "pdf", options)
        drawn = os.path.join(work, "drawn.png")
        control.run(["rsvg-convert", "--unlimited", "-w", str(width), "-h", str(height), "-o", drawn, link])
        link = drawn
    return _pages(source, link, options, work, control)


def _pages(source: Source, link: str, options: Options, work: str, control: Control) -> list[str]:
    untouched = (source.format == "jpg" and not source.turned and not source.cmyk and options.image_size is None
                 and options.quality != SMALL)
    if untouched:  # the JPG goes in as it is, without being compressed again
        if not options.strip_metadata:
            return [link]
        page = os.path.join(work, "page.jpg")
        control.run(["exiftool", "-q", "-all=", "--icc_profile:all", "-o", page, link])
        return [page]
    photo = source.format in ("jpg", "heic", "avif", "webp", "raw") or options.quality == SMALL
    count = max(1, source.pages)
    for index in range(count):
        read = [f"{link}[{index}]"] if count > 1 else _read(source, link, "pdf")
        name = os.path.join(work, f"page-{index:04}.{'jpg' if photo else 'png'}")
        quality = {SMALL: "75", BALANCED: "92", BEST: "97"}[options.quality] if photo else "95"
        control.run(["magick", *read, *_edit(source, "pdf", options), "-quality", quality, name])
    return [os.path.join(work, n) for n in sorted(os.listdir(work)) if n.startswith("page-")]


def _to_pdf(source: Source, link: str, options: Options, out: str, work: str, control: Control):
    command = ["img2pdf", "--rotation=ifvalid", "-o", out]
    if options.strip_metadata:
        command.append("--nodate")
    control.run(command + _pages(source, link, options, work, control))


def _trace(source: Source, link: str, options: Options, out: str, work: str, control: Control):
    flat = os.path.join(work, "flat.png")
    size = min(options.image_size or TRACE_SIZE, TRACE_SIZE)
    control.run(["magick", *_read(source, link, "svg"), "-auto-orient", "-resize", f"{size}x{size}>", "-strip",
                 "-depth", "8", f"png32:{flat}"])
    detail = {SMALL: ["--filter_speckle", "8", "--color_precision", "5"],
              BALANCED: ["--filter_speckle", "4", "--color_precision", "6"],
              BEST: ["--filter_speckle", "2", "--color_precision", "8"]}[options.quality]
    control.run(["vtracer", "--input", flat, "--output", out, *detail])


def check(source: Source, target: str, out: str, control: Control):
    """Reads a finished file back, before anything is replaced."""
    if target == "pdf":
        if control.run(["exiftool", "-s3", "-PageCount", out]).strip() != str(source.pages):
            raise ConversionError("The new file can't be read back.")
        return
    result = probe(out, control)
    if result.error or not result.width:
        raise ConversionError("The new file can't be read back.")
