"""Every format: what it is called, what it is for, and what turns into what.

Adding a family of files starts here: its formats, the extensions it is read
from, and its targets by how easy they are to reach."""

import os
from dataclasses import dataclass

from . import routes

VIDEO, AUDIO, IMAGE = "video", "audio", "image"
TEXT, SHEET, SLIDES, PDF, EBOOK = "text", "sheet", "slides", "pdf", "ebook"
DRAWING, FONT, MODEL, PACKED, DATA = "drawing", "font", "model", "packed", "data"
FAMILIES = {
    VIDEO: ("video", "videos"), AUDIO: ("audio file", "audio files"), IMAGE: ("image", "images"),
    TEXT: ("document", "documents"), SHEET: ("spreadsheet", "spreadsheets"), SLIDES: ("presentation", "presentations"),
    PDF: ("PDF", "PDFs"), EBOOK: ("ebook", "ebooks"), DRAWING: ("drawing", "drawings"), FONT: ("font", "fonts"),
    MODEL: ("3D model", "3D models"), PACKED: ("archive", "archives"), DATA: ("data file", "data files"),
}
# Those that routes.py and documents.py take care of.
DOCUMENTS = {TEXT, SHEET, SLIDES, PDF, EBOOK, DRAWING, FONT, MODEL, PACKED, DATA}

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
    # ── Documents ──
    _f("pdf", "PDF", PDF, "PDF document", "Looks the same on every device and in print, and is hard to change.",
       "Sending, printing and archiving"),
    _f("docx", "Word", TEXT, "Word document (DOCX)", "Microsoft Word's format, the most common one for documents. "
       "ONLYOFFICE, LibreOffice and Google Docs open it too.", "Documents that others will edit", "docx docm dotx dotm"),
    _f("odt", "ODT", TEXT, "OpenDocument text", "The open standard for documents, used by LibreOffice.",
       "LibreOffice, and offices that require an open format", "odt ott fodt"),
    _f("md", "Markdown", TEXT, "Markdown text", "Plain text with simple marks for headings, lists and links.",
       "Notes, GitHub and websites", "md markdown"),
    _f("html", "HTML", TEXT, "Web page", "A page for the browser, in one file with its pictures inside.",
       "Websites", "html htm xhtml"),
    _f("txt", "Text", TEXT, "Plain text", "Only the words, without any formatting. Every program opens it.",
       "Reusing the text somewhere else"),
    _f("rtf", "RTF", TEXT, "Rich text", "An old format with simple formatting that nearly every editor opens.",
       "Moving text between very different programs"),
    _f("doc", "Word 97", TEXT, "Old Word document (DOC)", "Word's format until 2007.", "Very old versions of Word", "doc dot"),
    _f("xlsx", "Excel", SHEET, "Excel spreadsheet (XLSX)", "Microsoft Excel's format, the most common one for "
       "spreadsheets.", "Spreadsheets that others will edit", "xlsx xlsm xltx xlsb"),
    _f("csv", "CSV", SHEET, "Comma-separated values", "Only the values of the cells, as plain text. Nearly every "
       "program with tables reads it.", "Importing data somewhere else"),
    _f("ods", "ODS", SHEET, "OpenDocument spreadsheet", "The open standard for spreadsheets, used by LibreOffice.",
       "LibreOffice, and offices that require an open format", "ods ots fods"),
    _f("xls", "Excel 97", SHEET, "Old Excel spreadsheet (XLS)", "Excel's format until 2007. At most 65,536 rows.",
       "Very old versions of Excel", "xls xlt"),
    _f("tsv", "TSV", SHEET, "Tab-separated values", "Like CSV, with tabs between the values.",
       "Pasting and importing data", "tsv tab"),
    _f("pptx", "PowerPoint", SLIDES, "PowerPoint presentation (PPTX)", "Microsoft PowerPoint's format, the most "
       "common one for presentations.", "Presentations that others will edit", "pptx pptm ppsx potx"),
    _f("odp", "ODP", SLIDES, "OpenDocument presentation", "The open standard for presentations, used by LibreOffice.",
       "LibreOffice, and offices that require an open format", "odp otp fodp"),
    _f("ppt", "PowerPoint 97", SLIDES, "Old PowerPoint presentation (PPT)", "PowerPoint's format until 2007.",
       "Very old versions of PowerPoint", "ppt pps"),
    # ── Ebooks ──
    _f("epub", "EPUB", EBOOK, "EPUB ebook", "The standard for ebooks. The text adapts to the screen.",
       "Phones, tablets, Kobo and most other readers, and newer Kindles"),
    _f("mobi", "MOBI", EBOOK, "Kindle ebook (MOBI)", "Amazon's old Kindle format.", "Old Kindles", "mobi prc azw"),
    _f("azw3", "AZW3", EBOOK, "Kindle ebook (AZW3)", "Amazon's newer Kindle format, with better layout than MOBI.",
       "Kindles, copied over with a cable"),
    _f("fb2", "FB2", EBOOK, "FictionBook ebook", "A simple format that is common in Eastern Europe.", "Some ebook apps"),
    _f("pages", "Pages", TEXT, "Apple Pages document", "", "", "pages"),
    _f("xps", "XPS", TEXT, "XPS document", "", "", "xps oxps"),
    _f("numbers", "Numbers", SHEET, "Apple Numbers spreadsheet", "", "", "numbers"),
    _f("key", "Keynote", SLIDES, "Apple Keynote presentation", "", "", "key"),
    # ── Drawings ──
    _f("dxf", "DXF", DRAWING, "DXF drawing", "The open exchange format for technical drawings.", "AutoCAD, FreeCAD, "
       "laser cutters and other CAD software"),
    _f("odg", "ODG", DRAWING, "OpenDocument drawing", "The open standard for drawings, used by LibreOffice Draw.",
       "Editing in LibreOffice Draw", "odg otg fodg"),
    _f("dwg", "DWG", DRAWING, "AutoCAD drawing", "", ""),
    _f("ai", "Illustrator", DRAWING, "Adobe Illustrator drawing", "", "", "ai"),
    _f("eps", "EPS", DRAWING, "PostScript drawing", "", "", "eps epsf ps"),
    _f("cdr", "CorelDRAW", DRAWING, "CorelDRAW drawing", "", "", "cdr cmx"),
    _f("vsd", "Visio", DRAWING, "Microsoft Visio drawing", "", "", "vsd vsdx vsdm vstx"),
    _f("pub", "Publisher", DRAWING, "Microsoft Publisher document", "", "", "pub"),
    _f("emf", "Metafile", DRAWING, "Windows metafile", "", "", "emf wmf"),
    # ── Fonts ──
    _f("ttf", "TTF", FONT, "TrueType font", "The most common font format, for every computer and phone.",
       "Installing on Windows, Mac and Linux"),
    _f("woff2", "WOFF2", FONT, "Web font (WOFF2)", "The font packed as small as possible for websites. Every current "
       "browser reads it.", "Websites"),
    _f("otf", "OTF", FONT, "OpenType font", "Like TTF, with smoother curves that designers prefer.", "Design and printing"),
    _f("woff", "WOFF", FONT, "Web font (WOFF)", "The older packed format for websites, larger than WOFF2.", "Websites for "
       "very old browsers"),
    _f("ttc", "Font collection", FONT, "Font collection", "", "", "ttc otc"),
    # ── 3D models ──
    _f("stl", "STL", MODEL, "STL model", "Only the shape, as triangles. Every 3D printer program reads it.", "3D printing"),
    _f("obj", "OBJ", MODEL, "OBJ model", "An old, simple format that nearly every 3D program reads. Colors are in a second "
       "file.", "Moving models between 3D programs"),
    _f("glb", "GLB", MODEL, "glTF model in one file (GLB)", "The modern standard, with materials, textures and animations in "
       "one file.", "Websites, games and Blender"),
    _f("ply", "PLY", MODEL, "PLY model", "Shapes with a color for each point.", "3D scans"),
    _f("gltf", "glTF", MODEL, "glTF model", "Like GLB, with readable text and separate files.", "Developers of websites and games"),
    _f("dae", "DAE", MODEL, "Collada model", "An older exchange format.", "Older 3D software"),
    _f("3mf", "3MF", MODEL, "3MF model", "The successor of STL, with units and colors.", "Newer 3D printer software"),
    _f("fbx", "FBX", MODEL, "FBX model", "Autodesk's exchange format, with animations.", "Unity, Unreal and Maya"),
    _f("3ds", "3DS", MODEL, "3D Studio model", "", "", "3ds"),
    _f("x3d", "X3D", MODEL, "X3D model", "", "", "x3d"),
    # ── Archives ──
    _f("zip", "ZIP", PACKED, "ZIP archive", "Opens on every computer without extra programs.", "Sending files to anyone"),
    _f("7z", "7z", PACKED, "7-Zip archive", "Usually the smallest. Windows and Mac may need a program to open it.",
       "Saving space"),
    _f("tar.gz", "tar.gz", PACKED, "Compressed tar archive", "The usual archive on Linux. Keeps permissions and links.",
       "Linux and source code", "tar.gz tgz"),
    _f("tar.xz", "tar.xz", PACKED, "Compressed tar archive (xz)", "Smaller than tar.gz, but slow to make.", "Linux downloads",
       "tar.xz txz"),
    _f("tar.zst", "tar.zst", PACKED, "Compressed tar archive (Zstandard)", "Very fast, and smaller than tar.gz.",
       "Backups on current Linux systems", "tar.zst tzst"),
    _f("tar.bz2", "tar.bz2", PACKED, "Compressed tar archive (bzip2)", "Between tar.gz and tar.xz in size, and slow.",
       "Older Linux systems", "tar.bz2 tbz2 tbz"),
    _f("tar", "tar", PACKED, "tar archive", "", "", "tar"),
    _f("rar", "RAR", PACKED, "RAR archive", "", "", "rar"),
    # ── Data ──
    _f("json", "JSON", DATA, "JSON data", "The most common format between programs and on the web.", "Programs and web services"),
    _f("yaml", "YAML", DATA, "YAML data", "Easy to read and write by hand.", "Settings files", "yaml yml"),
    _f("toml", "TOML", DATA, "TOML data", "Simple settings with clear types.", "Settings files, as in Python and Rust"),
    _f("xml", "XML", DATA, "XML data", "An older format with tags, still common in offices and industry.", "Older systems that ask for it"),
    # ── More images ──
    _f("psd", "PSD", IMAGE, "Photoshop image", "Adobe Photoshop's format. The picture becomes a single layer.",
       "Editing in Photoshop, GIMP or Photopea", "psd psb", lossless=True),
    _f("raw", "Camera RAW", IMAGE, "Camera RAW photo", "", "", "cr2 cr3 crw nef nrw arw raf orf rw2 dng pef srw"),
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
        MORE: ["jxl", "tiff", "bmp", "ico", "gif", "psd"],
    },
    TEXT: {
        QUICK: ["pdf", "docx"],
        WINDOW: ["odt", "md", "html", "txt"],
        MORE: ["rtf", "epub", "doc"],
    },
    SHEET: {
        QUICK: ["pdf", "xlsx", "csv"],
        WINDOW: ["ods", "html"],
        MORE: ["xls", "tsv"],
    },
    SLIDES: {
        QUICK: ["pdf", "pptx"],
        WINDOW: ["odp", "jpg", "png"],
        MORE: ["ppt"],
    },
    PDF: {
        QUICK: ["docx", "jpg", "txt"],
        WINDOW: ["png", "html", "md"],
        MORE: ["epub", "odt", "svg"],
    },
    EBOOK: {
        QUICK: ["epub", "pdf"],
        WINDOW: ["mobi", "azw3", "docx"],
        MORE: ["fb2", "txt"],
    },
    DRAWING: {
        QUICK: ["pdf", "png"],
        WINDOW: ["svg", "jpg"],
        MORE: ["dxf", "odg"],
    },
    FONT: {
        QUICK: ["ttf", "woff2"],
        WINDOW: ["otf", "woff"],
        MORE: [],
    },
    MODEL: {
        QUICK: ["stl", "obj", "glb"],
        WINDOW: ["ply", "gltf"],
        MORE: ["dae", "3mf", "fbx"],
    },
    PACKED: {
        QUICK: ["zip", "7z"],
        WINDOW: ["tar.gz", "tar.xz"],
        MORE: ["tar.zst", "tar.bz2"],
    },
    DATA: {
        QUICK: ["json", "csv"],
        WINDOW: ["yaml", "toml", "xml"],
        MORE: [],
    },
}
# Targets of one format only, besides those of its family.
_TABLE_DATA = {WINDOW: ["json"], MORE: ["yaml", "toml", "xml"]}
EXTRA_TARGETS = {"gif": {WINDOW: ["mp4", "webm"]}, "csv": _TABLE_DATA, "tsv": _TABLE_DATA}

BY_EXT = {ext: f.id for f in FORMATS.values() for ext in f.exts}

# Also the extension of something else (TypeScript).
AMBIGUOUS_EXTS = {"ts", "mts"}


def split(path: str) -> tuple[str, str]:
    """Like os.path.splitext, but keeps .tar.gz and friends together."""
    stem, ext = os.path.splitext(path)
    if ext and stem.lower().endswith(".tar") and os.path.basename(stem).lower() != ".tar":
        return stem[:-4], stem[-4:] + ext
    return stem, ext


def extension(path: str) -> str:
    return split(path)[1].lstrip(".").lower()


def stem(path: str) -> str:
    """The name of a file without its folder and extension."""
    return split(os.path.basename(path))[0]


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
    if FORMATS[format_id].family in DOCUMENTS:
        # Making a document of the same kind again has no use, unlike for photos and videos.
        found.pop(format_id, None)
        found = {t: tier for t, tier in found.items() if routes.possible(format_id, t)}
        if format_id == "txt":
            found.pop("md", None)  # it is that already
    return found


def common_targets(sources: list[tuple[str, str]]) -> dict[str, int]:
    """The targets that work for every (format, family), in the order to show them."""
    if not sources:
        return {}
    tables = [targets_of(*s) for s in dict.fromkeys(sources)]
    if len(tables) > 1:
        # Files that are in the target format already are skipped, so they don't rule it out.
        for (fmt, _), table in zip(dict.fromkeys(sources), tables):
            table.setdefault(fmt, QUICK)
    common = {t: max(table[t] for table in tables) for t in tables[0] if all(t in table for table in tables)}
    if len({family for _, family in sources}) > 1:
        # Videos and photos could all become GIFs, but nobody means that.
        common.pop("gif", None)
    return common
