"""Looks inside files: what they are, and what could get lost."""

import json
import os
import re
import struct
import tempfile
import zipfile
from dataclasses import dataclass, field

from . import formats
from .formats import AUDIO, DATA, DOCUMENTS, DRAWING, FONT, IMAGE, MODEL, PACKED, PDF, VIDEO
from .tools import Control, ConversionError, Unreadable, linked

LOSSLESS_AUDIO = {"flac", "alac", "ape", "wavpack", "tta", "mlp", "truehd"}
CODEC_NAMES = {
    "h264": "H.264", "hevc": "H.265", "av1": "AV1", "vp9": "VP9", "vp8": "VP8", "mpeg4": "MPEG-4",
    "mpeg2video": "MPEG-2", "mpeg1video": "MPEG-1", "prores": "ProRes", "wmv2": "WMV", "wmv3": "WMV", "vc1": "VC-1",
    "theora": "Theora", "mjpeg": "Motion JPEG", "msmpeg4v3": "DivX 3",
    "aac": "AAC", "mp3": "MP3", "opus": "Opus", "vorbis": "Vorbis", "flac": "FLAC", "alac": "ALAC", "ac3": "AC3",
    "eac3": "E-AC3", "dts": "DTS", "wmav2": "WMA", "truehd": "TrueHD",
}


def codec_name(codec: str) -> str:
    if codec.startswith("pcm_"):
        return "uncompressed"
    return CODEC_NAMES.get(codec, codec.upper())


@dataclass
class Sound:
    codec: str
    channels: int = 2
    rate: int = 0
    bits: int = 0

    @property
    def lossless(self) -> bool:
        return self.codec in LOSSLESS_AUDIO or self.codec.startswith("pcm_")


@dataclass
class Source:
    path: str
    format: str
    family: str
    size: int = 0
    error: str = ""
    # video and audio
    duration: float = 0
    video: str = ""  # codec
    fps: float = 0
    bits: int = 8
    pixels: str = ""
    hdr: bool = False
    interlaced: bool = False
    sounds: list[Sound] = field(default_factory=list)
    text_subtitles: int = 0
    picture_subtitles: int = 0
    cover: str = ""  # codec of the album art
    chapters: int = 0
    tags: dict = field(default_factory=dict)
    tags_in_stream: bool = False
    # video and images
    width: int = 0
    height: int = 0
    # images
    frames: int = 1
    frame: int = 0  # the largest one, in icons
    transparent: bool = False
    turned: bool = False  # by its Orientation tag
    cmyk: bool = False
    # documents
    count: int = 0  # pages, sheets or slides, 0 when unknown
    has_text: bool = True
    macros: bool = False
    details: str = ""  # shown in the list
    variable: bool = False  # a variable font
    outlines: str = ""  # of a font: quadratic or cubic

    @property
    def name(self) -> str:
        return os.path.basename(self.path)

    @property
    def animated(self) -> bool:
        return self.frames > 1 and self.format in ("gif", "webp", "png", "avif", "jxl")

    @property
    def pages(self) -> int:
        return self.count if self.format == "pdf" else self.frames if self.format == "tiff" else 1

    def describe(self) -> str:
        if self.error:
            return self.error
        parts = [formats.extension(self.path).upper() if self.format.startswith("other") or self.format == "raw"
                 else formats.FORMATS[self.format].name]
        if self.details:
            parts.append(self.details)
        if self.family == VIDEO and self.video:
            parts.append(codec_name(self.video) + (" HDR" if self.hdr else ""))
        if self.width:
            parts.append(f"{self.width}×{self.height}")
        if self.family == AUDIO and self.sounds:
            sound = self.sounds[0]
            if codec_name(sound.codec) != parts[0]:
                parts.append(codec_name(sound.codec))
            if sound.lossless and sound.bits:
                parts.append(f"{sound.bits}-bit")
        if self.animated:
            parts.append(f"{self.frames} frames")
        elif self.pages > 1:
            parts.append(f"{self.pages} pages")
        elif self.count:
            word = {"sheet": "sheet", "slides": "slide", "packed": "item"}.get(self.family, "page")
            parts.append(f"{self.count} {word}{'' if self.count == 1 else 's'}")
        if self.duration:
            parts.append(length(self.duration))
        parts.append(file_size(self.size))
        return " · ".join(parts)


def length(seconds: float) -> str:
    seconds = round(seconds)
    if seconds >= 3600:
        return f"{seconds // 3600}:{seconds // 60 % 60:02}:{seconds % 60:02}"
    return f"{seconds // 60}:{seconds % 60:02}"


def file_size(size: float) -> str:
    for unit in ("bytes", "kB", "MB", "GB"):
        if size < 1000 or unit == "GB":
            return f"{size:.0f} {unit}" if unit in ("bytes", "kB") or size >= 100 else f"{size:.1f} {unit}"
        size /= 1000
    return ""


def size_on_disk(path: str) -> int:
    """Of a file, or of everything in a folder."""
    if not os.path.isdir(path):
        return os.path.getsize(path) if os.path.exists(path) else 0
    return sum(os.path.getsize(os.path.join(top, n)) for top, _, names in os.walk(path) for n in names)


def probe(path: str, control: Control | None = None) -> Source:
    """What is in a file. Never fails: problems end up in .error."""
    known = formats.format_of(path)
    if known is None:
        return Source(path, "", "", error="This kind of file can't be converted.")
    source = Source(path, known.id, known.family)
    try:
        source.size = os.path.getsize(path)
        if source.size == 0:
            raise ConversionError("The file is empty.")
        if known.family == IMAGE:
            _probe_image(source, control or Control())
        elif known.family in DOCUMENTS:
            _probe_document(source, control or Control())
        else:
            _probe_media(source, control or Control())
    except Unreadable as error:
        source.error = str(error)
    except (ConversionError, zipfile.BadZipFile, struct.error, IndexError):
        source.error = "The file is empty." if source.size == 0 else "Damaged, or not the kind of file its name says."
    except OSError as error:
        source.error = error.strerror or str(error)
    return source


def _number(text, kind=float):
    try:
        return kind(text)
    except (TypeError, ValueError):
        return kind(0)


def media_info(path: str, control: Control) -> dict:
    return json.loads(control.run(
        ["ffprobe", "-v", "error", "-of", "json", "-show_format", "-show_streams", "-show_chapters", "file:" + path]
    ) or "{}")


def _probe_media(source: Source, control: Control):
    info = media_info(source.path, control)
    source.duration = _number(info.get("format", {}).get("duration"))
    source.tags = {k.lower(): v for k, v in info.get("format", {}).get("tags", {}).items()}
    source.chapters = len(info.get("chapters", []))
    for stream in info.get("streams", []):
        kind, codec = stream.get("codec_type"), stream.get("codec_name", "unknown")
        if kind == "video" and stream.get("disposition", {}).get("attached_pic"):
            source.cover = source.cover or codec
        elif kind == "video" and not source.video:
            source.video = codec
            source.width, source.height = stream.get("width", 0), stream.get("height", 0)
            for side in stream.get("side_data_list", []):
                if abs(_number(side.get("rotation"))) in (90, 270):
                    source.width, source.height = source.height, source.width
            top, _, bottom = stream.get("avg_frame_rate", "0/1").partition("/")
            source.fps = _number(top) / (_number(bottom) or 1)
            source.pixels = stream.get("pix_fmt", "")
            source.bits = 12 if "12" in source.pixels else 10 if "p10" in source.pixels or "p010" in source.pixels else 8
            source.hdr = stream.get("color_transfer") in ("smpte2084", "arib-std-b67")
            source.interlaced = stream.get("field_order") in ("tt", "bb", "tb", "bt")
        elif kind == "audio":
            bits = _number(stream.get("bits_per_raw_sample"), int) or _number(stream.get("bits_per_sample"), int)
            source.sounds.append(Sound(codec, stream.get("channels", 2), _number(stream.get("sample_rate"), int), bits))
            if len(source.sounds) == 1 and not source.tags.keys() - {"encoder"} and stream.get("tags"):
                source.tags = {k.lower(): v for k, v in stream["tags"].items()}
                source.tags_in_stream = True
        elif kind == "subtitle":
            if codec in ("hdmv_pgs_subtitle", "dvd_subtitle", "dvb_subtitle", "xsub"):
                source.picture_subtitles += 1
            else:
                source.text_subtitles += 1
    if source.video:
        source.family = VIDEO
    elif source.sounds:
        source.family = AUDIO  # an MP4 with only sound
    else:
        raise ConversionError("no streams")


OLE = b"\xd0\xcf\x11\xe0"  # the container of old Office files, and of new ones with a password
LOCKED = "Protected by a password."
# A part every healthy file of the kind has, and what to count.
PARTS = {
    "docx": ("word/document.xml", ""),
    "xlsx": ("xl/workbook.", r"xl/worksheets/[^/]+\.(xml|bin)"),
    "pptx": ("ppt/presentation.xml", r"ppt/slides/slide\d+\.xml"),
    "odt": ("content.xml", ""), "ods": ("content.xml", ""), "odp": ("content.xml", ""), "odg": ("content.xml", ""),
    "pages": ("", ""), "numbers": ("", ""), "key": ("", ""), "xps": ("[Content_Types].xml", ""),
    "epub": ("META-INF/container.xml", ""),
}


# How these files start.
SIGNATURES = {
    "ai": (b"%PDF", b"%!"), "eps": (b"%!", b"\xc5\xd0\xd3\xc6"), "dwg": (b"AC1", b"AC2.", b"MC0"),
    "vsd": (OLE, b"PK"), "pub": (OLE,), "cdr": (b"RIFF", b"PK", b"WL"),
}


def _probe_document(source: Source, control: Control):
    if source.family == PACKED:
        _probe_archive(source, control)
        return
    if source.family == DATA:
        from . import data, documents

        value = data.read(documents.read_text(source.path), source.format)
        rows = data.table_of(value)
        source.count = 0
        source.details = f"{len(rows)} entries" if rows and len(rows) > 1 else ""
        return
    if source.family == FONT:
        from .documents import FONT_TOOL, python_path

        found = json.loads(control.run([*FONT_TOOL, "info", source.path], env=python_path()))
        source.details = " · ".join(filter(None, [found["name"], f"{found['glyphs']} characters", found["variable"] and "variable"]))
        source.variable, source.outlines = found["variable"], found["outlines"]
        return
    if source.family == MODEL:
        return  # Assimp says what is wrong when it converts
    with open(source.path, "rb") as file:
        head = file.read(80)
        if source.family == PDF:
            _probe_pdf(source, control)
        elif source.format in PARTS and not (head.startswith(b"<") and formats.extension(source.path)[0] == "f"):
            if head.startswith(OLE):
                raise Unreadable(LOCKED)
            _probe_package(source)
        elif source.format in SIGNATURES:
            if not head.startswith(SIGNATURES[source.format]):
                raise ConversionError("something else")
        elif source.family == DRAWING:
            return
        elif source.format in ("doc", "xls", "ppt"):
            # Many programs export web pages or RTF under these names.
            if not head.lstrip().startswith((OLE, b"{\\rtf", b"<", b"PK", b"\t", b"\xef\xbb\xbf")):
                raise ConversionError("not an office file")
        elif source.format == "rtf":
            if not head.lstrip().startswith(b"{\\rtf"):
                raise ConversionError("not RTF")
        elif source.format in ("mobi", "azw3"):
            if head[60:68] not in (b"BOOKMOBI", b"TEXtREAd"):
                raise ConversionError("not a Kindle book")
            file.seek(struct.unpack(">I", head[78:80] + file.read(2))[0] + 12)
            if struct.unpack(">H", file.read(2))[0]:
                raise Unreadable("Copy-protected by the shop it is from.")
        elif not head.startswith((b"\xff\xfe", b"\xfe\xff")) and b"\0" in head:
            raise ConversionError("not text")


def _probe_archive(source: Source, control: Control):
    if zipfile.is_zipfile(source.path):
        with zipfile.ZipFile(source.path) as package:
            if any(item.flag_bits & 1 for item in package.infolist()):
                raise Unreadable(LOCKED)
    try:
        listing = control.run(["bsdtar", "-tf", source.path])
    except ConversionError as error:
        if any(word in str(error).lower() for word in ("passphrase", "encrypt", "password")):
            raise Unreadable(LOCKED) from error
        raise
    source.count = sum(1 for line in listing.splitlines() if line.strip("./"))


def _probe_pdf(source: Source, control: Control):
    try:
        info = control.run(["pdfinfo", source.path])
    except ConversionError as error:
        if "password" in str(error).lower():
            raise Unreadable(LOCKED)
        raise
    pages = re.search(r"^Pages:\s*(\d+)", info, re.M)
    source.count = int(pages[1]) if pages else 0
    if not source.count:
        raise ConversionError("no pages")
    source.has_text = bool(control.run(["pdftotext", "-l", "10", source.path, "-"]).strip())


def _probe_package(source: Source):
    part, counted = PARTS[source.format]
    if os.path.isdir(source.path):
        raise ConversionError("a folder")
    with zipfile.ZipFile(source.path) as package:
        names = package.namelist()
        if part and not any(n.startswith(part) for n in names):
            raise ConversionError("something else")
        if counted:
            source.count = sum(1 for n in names if re.fullmatch(counted, n))
        source.macros = any(n.endswith("vbaProject.bin") for n in names)
        if "META-INF/rights.xml" in names:
            raise Unreadable("Copy-protected by the shop it is from.")
        if source.format in ("odt", "ods", "odp"):
            if "META-INF/manifest.xml" in names and b"encryption-data" in package.read("META-INF/manifest.xml"):
                raise Unreadable(LOCKED)
            tag = {"ods": b"<table:table ", "odp": b"<draw:page "}.get(source.format)
            if tag:
                source.count = package.read("content.xml").count(tag)


def _probe_image(source: Source, control: Control):
    with tempfile.TemporaryDirectory(prefix="file-converter-") as folder:
        link = linked(source.path, folder)
        lines = control.run(
            ["magick", "identify", "-ping", "-format", "%w %h %A %[orientation] %[colorspace]\n", link]
        ).splitlines()
        frames = [line.split() for line in lines if len(line.split()) >= 5]
        if not frames:
            raise ConversionError("no image")
        sizes = [(int(f[0]), int(f[1])) for f in frames]
        source.frames = len(frames)
        source.frame = max(range(len(sizes)), key=lambda i: sizes[i][0] * sizes[i][1]) if source.format == "ico" else 0
        source.width, source.height = sizes[source.frame]
        source.turned = frames[0][3] not in ("Undefined", "TopLeft")
        if frames[0][3] in ("LeftTop", "RightTop", "RightBottom", "LeftBottom"):
            source.width, source.height = source.height, source.width
        source.cmyk = "CMYK" in frames[0][4]
        if source.format in ("psd", "raw"):  # the first is the whole picture, the others its layers
            source.frames = 1
        if source.format == "svg":
            source.transparent = True
        elif frames[0][2] not in ("Undefined", "False", "Off"):
            # An alpha channel that is opaque everywhere doesn't count.
            opaque = control.run(["magick", f"{link}[{source.frame}]", "-format", "%[opaque]", "info:"])
            source.transparent = opaque.strip().lower() != "true"
