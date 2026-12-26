"""Every format: what it is called, what it is for, and what turns into what.

Adding a family of files starts here: its formats, the extensions it is read
from, and its targets by how easy they are to reach."""

import os
from dataclasses import dataclass

VIDEO, AUDIO, IMAGE = "video", "audio", "image"
FAMILIES = {VIDEO: ("video", "videos"), AUDIO: ("audio file", "audio files"), IMAGE: ("image", "images")}

# Where a target is offered. A mixed selection gets the least easy place of its files.
QUICK, WINDOW, MORE = 0, 1, 2  # the right-click menu, the window, "More formats"


@dataclass(frozen=True)
class Format:
    id: str
    name: str
    family: str
    title: str
    about: str
    good_for: str
    exts: tuple[str, ...]  # the first one is used for new files
    lossless: bool = False


def _f(id, name, family, title, about, good_for, exts=None, lossless=False):
    return Format(id, name, family, title, about, good_for, tuple((exts or id).split()), lossless)


FORMATS = {f.id: f for f in (
    # ── Video ──
    _f("mp4", "MP4", VIDEO, "MP4 video", "The most common video format. It plays on practically every "
       "phone, computer, TV and website.", "Sharing, uploading, and devices you don't know", "mp4 m4v"),
    _f("mkv", "MKV", VIDEO, "Matroska video", "An open container that holds any kind of video, sound and "
       "subtitles, so most files fit without being compressed again.", "Films with several languages or subtitles"),
    _f("webm", "WebM", VIDEO, "WebM video", "Google's open format for the web. It is small for its quality, "
       "but slow to make.", "Websites"),
    _f("mov", "MOV", VIDEO, "QuickTime video", "Apple's video format, close to MP4.",
       "Final Cut, iMovie and other Apple software", "mov qt"),
    _f("avi", "AVI", VIDEO, "AVI video", "An old Windows format, with older and less efficient compression.",
       "Old DVD players and software"),
    _f("wmv", "WMV", VIDEO, "Windows Media video", "An old Microsoft format.", "Old Windows software", "wmv asf"),
    _f("ts", "TS", VIDEO, "MPEG transport stream", "The format of digital TV broadcasts. It survives being cut "
       "or damaged.", "TV recorders and streaming", "ts mts m2ts"),
    _f("ogv", "OGV", VIDEO, "Ogg video", "An old open format, since replaced by WebM.", "Old open-source software"),
    _f("flv", "FLV", VIDEO, "Flash video", "", "", "flv f4v"),
    _f("mpg", "MPEG", VIDEO, "MPEG video", "", "", "mpg mpeg vob m2v"),
    _f("3gp", "3GP", VIDEO, "3GP video", "", "", "3gp 3g2"),
    _f("mxf", "MXF", VIDEO, "MXF video", "", ""),
    # ── Audio ──
    _f("mp3", "MP3", AUDIO, "MP3 audio", "The most common audio format. It plays everywhere and is small, "
       "because it leaves out what is hard to hear.", "Any player, car or phone"),
    _f("flac", "FLAC", AUDIO, "FLAC audio", "Compressed without losing anything: about half the size of WAV, "
       "and several times larger than MP3.", "Archiving music in full quality", lossless=True),
    _f("wav", "WAV", AUDIO, "WAV audio", "Uncompressed sound. Very large, and opened by every editor.",
       "Editing sound", lossless=True),
    _f("m4a", "M4A", AUDIO, "M4A audio (AAC)", "Apple's usual audio format. It sounds a little better than MP3 "
       "at the same size.", "iPhone, iPod and iTunes", "m4a m4b aac"),
    _f("opus", "Opus", AUDIO, "Opus audio", "A modern open format, the best sound for its size.",
       "Voice messages, streaming and Android"),
    _f("ogg", "OGG", AUDIO, "Ogg Vorbis audio", "An open format, a little better than MP3 at the same size.",
       "Games and open-source players", "ogg oga"),
    _f("aiff", "AIFF", AUDIO, "AIFF audio", "Apple's uncompressed format, like WAV.", "Sound editing on a Mac",
       "aiff aif aifc", lossless=True),
    _f("wma", "WMA", AUDIO, "Windows Media audio", "An old Microsoft format.", "Old Windows players"),
    _f("ac3", "AC3", AUDIO, "Dolby Digital audio", "The surround sound of DVDs.", "Home cinema receivers"),
    _f("other-audio", "Audio", AUDIO, "Audio", "", "", "amr ape wv caf mka mp2 dts au spx"),
    # ── Images ──
    _f("jpg", "JPG", IMAGE, "JPEG image", "The most common photo format. Small, but it can't be "
       "see-through and loses a little detail.", "Photos to share or upload", "jpg jpeg jpe jfif"),
    _f("png", "PNG", IMAGE, "PNG image", "Keeps every pixel and transparency. Large for photos.",
       "Screenshots, logos and drawings", lossless=True),
    _f("webp", "WebP", IMAGE, "WebP image", "Smaller than JPG at the same quality, with transparency and "
       "animation. Some older programs can't open it.", "Websites"),
    _f("pdf", "PDF", IMAGE, "PDF document", "A document with the picture on its page, that looks the same "
       "everywhere.", "Printing and sending documents"),
    _f("avif", "AVIF", IMAGE, "AVIF image", "A modern format, about half the size of JPG. Browsers open it, "
       "many programs don't yet.", "Websites"),
    _f("heic", "HEIC", IMAGE, "HEIC image", "The iPhone's photo format, about half the size of JPG. Windows "
       "and many websites don't open it.", "Apple devices", "heic heif hif"),
    _f("svg", "SVG", IMAGE, "SVG drawing (traced)", "Shapes instead of pixels, so it stays sharp at any size. "
       "The picture is redrawn with flat areas of color.", "Logos and simple drawings, not photos", "svg svgz"),
    _f("jxl", "JXL", IMAGE, "JPEG XL image", "The planned successor of JPG: smaller and better, but few "
       "programs open it.", "Archiving photos"),
    _f("tiff", "TIFF", IMAGE, "TIFF image", "Keeps every pixel. Large, and used by professionals.",
       "Printing and scanning", "tiff tif", lossless=True),
    _f("bmp", "BMP", IMAGE, "Bitmap image", "An old, uncompressed Windows format.", "Old Windows software",
       "bmp dib", lossless=True),
    _f("ico", "ICO", IMAGE, "Windows icon", "The picture at six sizes, from 16 to 256 pixels, in one file.",
       "Website and Windows icons", "ico cur"),
    _f("gif", "GIF", IMAGE, "GIF animation", "Short animations without sound that play by themselves "
       "everywhere. Only 256 colors, and large.", "Chats and short loops"),
    _f("other-image", "Image", IMAGE, "Image", "", "", "tga qoi ppm pgm pbm pnm dds"),
)}

TARGETS = {
    VIDEO: {
        QUICK: ["mp4", "mkv", "webm", "mp3"],
        WINDOW: ["mov", "gif", "m4a"],
        MORE: ["avi", "wmv", "ts", "ogv", "flac", "wav", "opus", "ogg"],
    },
    AUDIO: {
        QUICK: ["mp3", "flac", "wav"],
        WINDOW: ["m4a", "opus", "ogg"],
        MORE: ["aiff", "wma", "ac3"],
    },
    IMAGE: {
        QUICK: ["jpg", "png", "webp", "pdf"],
        WINDOW: ["avif", "heic", "svg"],
        MORE: ["jxl", "tiff", "bmp", "ico", "gif"],
    },
}
# Targets of one format only, besides those of its family.
EXTRA_TARGETS = {"gif": {WINDOW: ["mp4", "webm"]}}

# Only made, not read.
OUTPUT_ONLY = {"pdf"}
BY_EXT = {ext: f.id for f in FORMATS.values() for ext in f.exts if f.id not in OUTPUT_ONLY}

# Also the extension of something else (TypeScript).
AMBIGUOUS_EXTS = {"ts", "mts"}


def extension(path: str) -> str:
    return os.path.splitext(path)[1].lstrip(".").lower()


def format_of(path: str) -> Format | None:
    return FORMATS.get(BY_EXT.get(extension(path), ""))


def targets_of(format_id: str, family: str | None = None) -> dict[str, int]:
    """{target: where it is offered} for files of this format."""
    found: dict[str, int] = {}
    for table in (TARGETS[family or FORMATS[format_id].family], EXTRA_TARGETS.get(format_id, {})):
        for tier, ids in table.items():
            for target in ids:
                found.setdefault(target, tier)
    if format_id == "svg":  # a drawing doesn't need tracing
        found.pop("svg", None)
    return found


def common_targets(sources: list[tuple[str, str]]) -> dict[str, int]:
    """The targets that work for every (format, family), in the order to show them."""
    if not sources:
        return {}
    tables = [targets_of(*s) for s in dict.fromkeys(sources)]
    common = {t: max(table[t] for table in tables) for t in tables[0] if all(t in table for table in tables)}
    if len({family for _, family in sources}) > 1:
        # Videos and photos could all become GIFs, but nobody means that.
        common.pop("gif", None)
    return common
