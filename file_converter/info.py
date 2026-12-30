"""Explains a conversion: what the new format is, and what changes for these
files. Everything shown behind the info buttons comes from here."""

from dataclasses import dataclass, field

from . import documents, images, media, routes
from .formats import AUDIO, DATA, DOCUMENTS, DRAWING, FONT, FORMATS, IMAGE, MODEL, PACKED, PDF, SHEET, SLIDES, TEXT, VIDEO
from .options import AUDIO_CODECS, SMALL, VIDEO_CODECS, Options
from .probe import Source, codec_name, length
from .tools import ConversionError

SAME, LOSS, GAIN, WARNING = "same", "loss", "gain", "warning"

CODEC_LABELS = {**VIDEO_CODECS, **AUDIO_CODECS, "hevc": "H.265", "xvid": "MPEG-4", "wmv2": "WMV", "theora": "Theora",
                "mp3": "MP3", "opus": "Opus", "vorbis": "Vorbis", "wma": "WMA", "ac3": "AC3", "flac": "FLAC",
                "wav": "uncompressed", "aiff": "uncompressed", "gif": "GIF"}


def label(codec: str) -> str:
    return CODEC_LABELS.get(codec) or codec_name(codec)


@dataclass
class Explanation:
    about: str
    good_for: str
    tool: str
    changes: list[tuple[str, str]] = field(default_factory=list)
    result: str = ""  # what comes out, in one line
    total: int = 0  # files that are explained

    @property
    def warnings(self) -> list[str]:
        return [text for kind, text in self.changes if kind == WARNING]


def tools_for(target: str, sources: list[Source]) -> str:
    names: dict[str, None] = {}
    for source in sources:
        if source.format == target and source.family in DOCUMENTS:
            continue
        if source.family in DOCUMENTS:
            names.update(dict.fromkeys(routes.names(source.format, target)))
        elif source.family == IMAGE and target not in ("mp4", "webm"):
            names.update(dict.fromkeys({"svg": ["VTracer"], "pdf": ["ImageMagick", "img2pdf"]}.get(target, ["ImageMagick"])))
        else:
            names["FFmpeg"] = None
    found = list(names)
    return " and ".join(filter(None, [", ".join(found[:-1]), *found[-1:]]))


def _files(n: int, total: int, text: str) -> str:
    """The text, with how many files it is about when that isn't all of them."""
    return text if n == total else f"In {n} of {total} files: {text[0].lower()}{text[1:]}"


def explain(target: str, sources: list[Source], options: Options) -> Explanation:
    fmt = FORMATS[target]
    readable = [s for s in sources if not s.error]
    e = Explanation(fmt.about, fmt.good_for, tools_for(target, readable), total=len(readable))
    # Documents and photos can both become PDFs, for example.
    groups = [(part, [s for s in readable if test(s)]) for part, test in (
        (_others, lambda s: (s.family in OTHERS or target in routes.DATA_FILES) and s.format != target),
        (_documents, lambda s: s.family in DOCUMENTS and s.family not in OTHERS and target not in routes.DATA_FILES
         and s.format != target),
        (_images, lambda s: s.family == IMAGE and target not in ("mp4", "webm")),
        (_media, lambda s: s.family in (VIDEO, AUDIO) or s.family == IMAGE and target in ("mp4", "webm")),
    )]
    groups = [(part, found) for part, found in groups if found]
    for part, found in groups:
        part(e, target, found, options)
    if len(groups) > 1:
        e.result = fmt.name
    if groups and options.strip_metadata and can_strip(sources):
        if any(s.family in DOCUMENTS for s in readable) and target not in documents.STRIPPABLE:
            e.changes.append((WARNING, f"Metadata, such as the author, may stay: it can't be removed from {fmt.name}"))
        else:
            e.changes.append((LOSS, "Metadata such as location, camera, author and dates is left out"))
    return e


def _count(e: Explanation, sources, kind: str, text: str, test):
    n = sum(1 for s in sources if test(s))
    if n:
        e.changes.append((kind, _files(n, e.total, text)))


def _one(values, form=str) -> str:
    """A value all files share, or ''."""
    found = {form(v) for v in values}
    return found.pop() if len(found) == 1 else ""


def _media(e: Explanation, target: str, sources: list[Source], options: Options):
    fmt = FORMATS[target]
    plans, silent = [], 0
    for source in sources:
        try:
            plans.append((source, media.plan(source, target, options)))
        except ConversionError:
            silent += 1
    if silent:
        e.changes.append((WARNING, _files(silent, e.total, "There is no sound to convert")))
    if not plans:
        return
    kept = [s for s, _ in plans]
    planned = {id(s): p for s, p in plans}

    def count(kind, text, test):
        _count(e, kept, kind, text, lambda s: test(s, planned[id(s)]))

    if fmt.family == AUDIO:
        count(LOSS, "The picture is lost, only the sound is kept", lambda s, p: s.family == VIDEO)
    count(SAME, "Copied as it is, without compressing it again: quick, and no quality is lost", lambda s, p: p.copied)
    count(SAME, "The picture is copied without losing quality, only the sound is compressed again",
          lambda s, p: p.video and p.video_copied and not p.copied)
    codec = _one([p.video for _, p in plans if p.video and not p.video_copied], label)
    if target != "gif":
        count(LOSS, f"The picture is compressed again{' as ' + codec if codec else ''}, which loses "
              + ("visible detail" if options.quality == SMALL else "a little detail"),
              lambda s, p: p.video and not p.video_copied and p.video != "prores")
        count(LOSS, "The file gets very large", lambda s, p: p.video == "prores" and not p.video_copied)
    if fmt.family == AUDIO:
        lossless = fmt.lossless or options.codec_for(target) == "alac"
        if lossless:
            count(SAME, "Nothing is lost", lambda s, p: s.sounds[0].lossless and not p.copied and s.sounds[0].bits <= 24)
            count(WARNING, f"The original is already compressed, so {fmt.name} makes it larger, not better",
                  lambda s, p: not s.sounds[0].lossless and not p.copied)
            if target in ("flac", "m4a"):
                count(GAIN, "Smaller than the uncompressed original", lambda s, p: s.sounds[0].codec.startswith("pcm_"))
        else:
            count(LOSS, "Compressed again, which loses a little more sound quality",
                  lambda s, p: not s.sounds[0].lossless and not p.copied)
            count(LOSS, "Some sound quality is lost, for a much smaller file",
                  lambda s, p: s.sounds[0].lossless and not p.copied)
        count(WARNING, "Only the first of several audio tracks is converted", lambda s, p: len(s.sounds) > 1)
        count(WARNING, f"The cover art can't be kept in {fmt.name}",
              lambda s, p: s.cover and not p.cover and not options.strip_metadata)
    count(WARNING, "Surround sound becomes stereo",
          lambda s, p: any(sound.channels > media.MAX_CHANNELS.get(c, 99) for sound, c in zip(s.sounds, p.audio)))
    if fmt.family == VIDEO:
        count(WARNING, "The subtitles can't be kept",
              lambda s, p: s.text_subtitles + s.picture_subtitles and not p.subtitles)
        count(LOSS, "Interlaced lines, as in TV recordings, are smoothed out",
              lambda s, p: s.interlaced and not p.video_copied)
    count(WARNING, "The colors change from HDR to normal, because this format can't show HDR everywhere", lambda s, p: p.tonemapped)
    if target == "gif":
        count(LOSS, "The sound is lost", lambda s, p: s.sounds)
        count(LOSS, "Only 256 colors, and fewer frames per second", lambda s, p: True)
        count(WARNING, "GIFs of more than 30 seconds get very large", lambda s, p: s.duration > 30)
    count(LOSS, "Chapters are lost", lambda s, p: s.chapters and target not in media.KEEPS_CHAPTERS)
    count(LOSS, "Made smaller", lambda s, p: p.video and target != "gif"
          and p.width * p.height < s.width * s.height * 0.95)

    parts = [fmt.name]
    if fmt.family != AUDIO:
        if target != "gif":
            parts.append(_one([label(p.video) for _, p in plans]))
        parts.append(_one([f"{p.width}×{p.height}" for _, p in plans]))
        if target == "gif":
            parts.append(_one([f"{p.fps:g} frames per second" for _, p in plans]))
    sound = _one([label(p.audio[0]) if p.audio else "no sound" for _, p in plans]) if target != "gif" else ""
    if fmt.family == AUDIO and fmt.lossless:
        sound = _one([f"{p.bits}-bit" if p.bits else "" for _, p in plans])
    if sound and sound != fmt.name:
        parts.append(sound if fmt.family == AUDIO or sound == "no sound" else f"{sound} sound")
    if len(kept) == 1 and kept[0].duration:
        parts.append(length(kept[0].duration))
    e.result = " · ".join(filter(None, parts))


def _images(e: Explanation, target: str, sources: list[Source], options: Options):
    fmt = FORMATS[target]

    def count(kind, text, test):
        _count(e, sources, kind, text, test)

    def always(_source):
        return True

    lossy_source = {"jpg", "heic", "avif", "webp", "jxl"}
    count(LOSS, "The camera's raw data is developed with standard settings, and can't be adjusted as freely afterwards",
          lambda s: s.format == "raw")
    count(LOSS, "The layers are merged into one", lambda s: s.format == "psd")
    if target == "svg":
        count(LOSS, "Fine detail and smooth color changes are lost", always)
        count(GAIN, "Stays sharp when enlarged", always)
    elif target == "pdf":
        def kept_as_is(s):
            return (s.format == "jpg" and not s.turned and not s.cmyk and options.image_size is None
                    and options.quality != SMALL)
        count(SAME, "The picture goes into the PDF as it is, without losing quality",
              lambda s: kept_as_is(s) or (s.format not in lossy_source and options.quality != SMALL))
        count(LOSS, "The picture is compressed again, which loses a little detail",
              lambda s: not kept_as_is(s) and (s.format in lossy_source or options.quality == SMALL))
        count(SAME, "Every page is kept", lambda s: s.pages > 1)
    elif target == "gif":
        count(LOSS, "Only 256 colors", lambda s: s.format != "gif")
    elif target == "ico":
        count(LOSS, "Made smaller, at most 256 pixels", lambda s: max(s.width, s.height) > 256)
    elif fmt.lossless:
        count(SAME, "Nothing is lost", always)
        count(WARNING, f"The original is already compressed, so {fmt.name} makes it larger, not better",
              lambda s: s.format in lossy_source)
    else:
        count(LOSS, "Fine detail is lost" if options.quality == SMALL else "A little detail is lost, hard to see" + (
            ", but more each time it is converted" if any(s.format in lossy_source for s in sources) else ""), always)
        if target in ("webp", "avif", "heic", "jxl"):
            count(GAIN, "Usually smaller", lambda s: s.format in ("jpg", "png", "bmp", "tiff"))
    count(WARNING, f"See-through areas become {options.background}",
          lambda s: s.transparent and target in images.OPAQUE)
    if target not in images.ANIMATED:
        count(WARNING, "Only the first frame of the animation is kept", lambda s: s.animated)
    if target != "pdf":
        count(WARNING, "Only the first page is kept", lambda s: s.pages > 1)
    count(LOSS, "The drawing becomes pixels, and is no longer sharp at every size", lambda s: s.format == "svg" and target != "svg")
    count(LOSS, "Print colors (CMYK) become screen colors", lambda s: s.cmyk)

    sizes = [images.result_size(s, target, options) for s in sources]
    size = "16 to 256 pixels" if target == "ico" else "" if target == "svg" else _one(f"{w}×{h}" for w, h in sizes)
    e.result = " · ".join(filter(None, [fmt.name, size]))


OTHERS = {DRAWING, FONT, MODEL, PACKED, DATA}


def can_strip(sources: list[Source]) -> bool:
    """Whether removing metadata means anything for these files."""
    return not any(s.family in (FONT, MODEL, PACKED, DATA) for s in sources)


def _others(e: Explanation, target: str, sources: list[Source], options: Options):
    fmt = FORMATS[target]
    family = sources[0].family

    def count(kind, text, test=lambda s: True):
        _count(e, sources, kind, text, test)

    if family == DRAWING:
        count(WARNING, "This format is a secret of its maker, so the result can look different. Check it",
              lambda s: s.format in ("cdr", "vsd", "pub", "dwg"))
        if target in ("pdf", "svg"):
            count(SAME, "Lines and text stay sharp at every size")
        elif target in ("png", "jpg"):
            count(LOSS, "The drawing becomes pixels, and can't be edited any more")
            count(WARNING, "Drawings with several pages become a folder with a picture of each")
        if target == "pdf":
            count(LOSS, "Hard to edit afterwards, so keep the original too")
        elif target == "odg":
            count(LOSS, "Text becomes shapes, and can't be edited as text any more", lambda s: s.format in ("dxf", "dwg", "emf"))
    elif family == FONT:
        quadratic = {"ttf"}
        if target in ("woff", "woff2"):
            count(SAME, "The same font, only packed smaller. Nothing is lost")
        else:
            count(SAME, "The same shapes, nothing is lost", lambda s: (s.outlines == "quadratic") == (target in quadratic))
            count(LOSS, "The curves are redrawn with another kind of math, a difference of less than a thousandth of a letter",
                  lambda s: not s.variable and (s.outlines == "quadratic") != (target in quadratic))
            count(LOSS, "Fine tuning for very small sizes (hinting) is lost",
                  lambda s: not s.variable and (s.outlines == "quadratic") != (target in quadratic))
            count(WARNING, "Variable fonts can't be turned into this format",
                  lambda s: s.variable and (s.outlines == "quadratic") != (target in quadratic))
        count(WARNING, "Only the first font of the collection is converted", lambda s: s.format == "ttc")
        count(WARNING, "Check that the font's license allows using it this way", lambda s: target in ("woff", "woff2"))
    elif family == MODEL:
        count(SAME, "The shape is kept")
        if target in ("stl", "ply"):
            count(LOSS, "Colors, materials, textures and animations are lost", lambda s: s.format not in ("stl", "ply"))
        elif target in ("obj", "3mf"):
            count(LOSS, "Animations and some material settings are lost", lambda s: s.format not in ("stl", "ply", "obj"))
        else:
            count(SAME, "Materials and animations are kept as far as both formats know them", lambda s: s.format not in ("stl", "ply"))
        count(WARNING, "The size can be off, because not every format says which unit it uses. Check it before printing")
    elif family == PACKED:
        count(SAME, "The files inside stay exactly the same")
        count(LOSS, "Who owns the files isn't kept, and permissions only partly", lambda s: s.format.startswith("tar") and target in ("zip", "7z"))
    else:  # data, and tables that become data
        count(SAME, "All values are kept", lambda s: target not in ("csv", "tsv"))
        count(LOSS, "Comments are lost", lambda s: s.format in ("yaml", "toml", "xml"))
        count(LOSS, "Everything becomes text, because XML has no numbers", lambda s: target == "xml" or s.format == "xml")
        count(SAME, "Every row becomes an entry with the names of the columns", lambda s: s.family == SHEET)
        count(WARNING, "Tables have no levels, so lists inside of entries are written into one cell",
              lambda s: target == "csv")
        count(LOSS, "Empty values (null) are left out, since TOML has none", lambda s: target == "toml")
    parts = [fmt.name]
    if target in ("jpg", "png"):
        parts.append(f"{documents.PAGE_IMAGES[options.quality][0]} dots per inch")
    e.result = " · ".join(parts)


def explain_combined(sources: list[Source], options: Options) -> Explanation:
    """All images in one document."""
    fmt = FORMATS[options.combine]
    e = Explanation(fmt.about, fmt.good_for, "img2pdf" if options.combine == "pdf" else "ONLYOFFICE")
    readable = [s for s in sources if not s.error]
    e.total, pages = len(readable), sum(max(1, s.pages) for s in readable)
    _count(e, readable, WARNING, "Only the first frame of the animation is kept", lambda s: s.animated)
    _count(e, readable, WARNING, f"See-through areas become {options.background}", lambda s: s.transparent)
    if any(s.error for s in sources):
        e.changes.append((WARNING, "Files that can't be read have to be removed from the list first"))
    e.result = f"{fmt.name} · {pages} page{'' if pages == 1 else 's'}{' · A4' if options.page == 'a4' else ''}"
    return e


OFFICE = {"docx", "doc", "odt", "rtf", "xlsx", "xls", "ods", "pptx", "ppt", "odp", "pages", "numbers", "key"}


def _documents(e: Explanation, target: str, sources: list[Source], options: Options):
    fmt = FORMATS[target]

    def count(kind, text, test=lambda s: True):
        _count(e, sources, kind, text, test)

    def pdf(s):
        return s.format == "pdf"

    def sheet(s):
        return s.family == SHEET

    if target == "pdf":
        count(SAME, "Looks the same everywhere, and prints as you see it", lambda s: s.format in OFFICE)
        count(LOSS, "Hard to edit afterwards, so keep the original too")
        count(LOSS, "Fonts that aren't installed here are replaced, which can move text a little", lambda s: s.format in OFFICE)
        count(LOSS, "Formulas become their results", lambda s: sheet(s) and s.format in OFFICE)
        if options.fit_columns:
            count(SAME, "Wide sheets are turned sideways and shrunk to the width of the page", sheet)
        count(LOSS, "Animations, sounds and videos are left out", lambda s: s.family == SLIDES)
        count(LOSS, "The text no longer adapts to the screen", lambda s: s.format in routes.EBOOKS)
    elif target == "txt":
        count(LOSS, "Only the words are kept: formatting, pictures and tables are lost")
    elif target == "md":
        count(SAME, "Headings, lists, links and simple tables are kept")
        count(LOSS, "Fonts, colors and page layout are lost")
        count(SAME, "Pictures go into a folder together with the text", lambda s: s.format in OFFICE or pdf(s))
    elif target == "html":
        count(LOSS, "Page layout, headers and footers are lost", lambda s: s.family == TEXT and s.format in OFFICE)
        count(SAME, "Looks close to the pages of the PDF", pdf)
        count(LOSS, "Only the tables are kept, with their results instead of formulas", sheet)
    elif target in ("csv", "tsv"):
        count(LOSS, "Only the values are kept: formulas, colors and charts are lost", lambda s: s.format in OFFICE)
        count(WARNING, "Every sheet becomes a file of its own, together in a folder", lambda s: s.count > 1)
    elif target in ("jpg", "png", "svg"):  # of a PDF or presentation
        what = {SLIDES: "slide"}.get(sources[0].family, "page")
        count(WARNING, f"Every {what} becomes a picture of its own, together in a folder", lambda s: s.count != 1)
        count(LOSS, "The text can't be selected or edited any more", lambda s: target != "svg")
        count(GAIN, "Stays sharp when enlarged", lambda s: target == "svg")
    elif target in routes.EBOOKS:
        count(GAIN, "The text adapts to the size of the screen", lambda s: s.format not in routes.EBOOKS)
        count(LOSS, "The page layout is lost", lambda s: s.format in OFFICE or pdf(s))
        count(LOSS, "Fonts and special layout can change a little", lambda s: s.format in routes.EBOOKS)
    else:  # one office format to another
        count(SAME, "Text, tables and pictures are kept", lambda s: s.format in OFFICE)
        count(LOSS, "Complicated layouts can shift a little", lambda s: s.format in OFFICE)
        count(LOSS, "The exact look isn't kept, only headings, lists, tables and pictures",
              lambda s: s.format in ("html", "md", "epub", "mobi", "azw3", "fb2"))
        count(SAME, "Only plain numbers and dates like 2026-01-31 become numbers and dates, everything else stays text",
              lambda s: s.format in ("csv", "tsv"))
        if target == "xls":
            count(WARNING, "Everything after row 65,536 is lost")
        elif target == "doc":
            count(SAME, "Holds rich text (RTF) under the old name, which every version of Word opens")
        elif target == "ppt":
            count(LOSS, "Notes and animations are left out, and charts and diagrams become pictures")
    if target in ("docx", "odt", "md", "epub", "html", "txt"):
        count(WARNING, "PDFs only store where each letter goes, so paragraphs and tables are guessed. Check the result",
              lambda s: pdf(s) and s.has_text and target not in ("html", "txt"))
        count(WARNING, "This PDF only has pictures of text, as scans do, so there is no text to convert",
              lambda s: pdf(s) and not s.has_text)
    count(LOSS, "Macros are left out", lambda s: s.macros)
    count(WARNING, "Apple keeps this format to itself, so the result can look different. Check it",
          lambda s: s.format in ("pages", "numbers", "key"))

    parts = [fmt.name]
    if len(sources) == 1:
        source = sources[0]
        if target in ("jpg", "png", "svg") and source.count > 1:
            parts.append(f"{source.count} pictures in a folder")
        elif target in ("csv", "tsv") and source.count > 1:
            parts.append(f"{source.count} files in a folder")
    if target in ("jpg", "png") and sources:
        parts.append(f"{documents.PAGE_IMAGES[options.quality][0]} dots per inch")
    e.result = " · ".join(parts)


def lost_parts(target: str, sources: list[Source]) -> str:
    """What is gone for good, when it is more than quality: asked about before
    originals are replaced. '' if nothing."""
    fmt = FORMATS[target]
    if target == "gif" and any(s.family == VIDEO for s in sources):
        return "The sound and most of the quality will be gone."
    if fmt.family == AUDIO and any(s.family == VIDEO for s in sources):
        return "The picture will be gone, only the sound is kept."
    if fmt.family in (IMAGE, PDF) and target not in images.ANIMATED and any(s.animated for s in sources):
        return "The animation will be gone, only its first frame is kept."
    if fmt.family == IMAGE and target != "pdf" and any(s.pages > 1 for s in sources):
        return "All pages but the first will be gone."
    if target == "svg" and any(s.family == IMAGE for s in sources):
        return "The pictures are only redrawn as an approximation."
    documents_ = [s for s in sources if s.family in DOCUMENTS and s.format != target]
    if documents_:
        if target in ("txt", "csv", "tsv"):
            return "Only the text will be left, without any formatting." if target == "txt" else \
                "Formulas, formatting and charts will be gone, only the values are kept."
        if documents_[0].family in (FONT, PACKED, DATA):
            return ""
        if documents_[0].family == MODEL:
            return "Colors, materials and animations will be gone." if target in ("stl", "ply") else ""
        if target in ("pdf", "jpg", "png", "svg", "html", "md"):
            return "The formatting will be gone." if target == "md" else "The documents can't be edited properly any more."
        if any(s.format == "pdf" for s in documents_):
            return "The new documents are only a guess at the PDFs."
    return ""
