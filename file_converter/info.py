"""Explains a conversion: what the new format is, and what changes for these
files. Everything shown behind the info buttons comes from here."""

from dataclasses import dataclass, field

from . import images, media
from .formats import AUDIO, FORMATS, IMAGE, VIDEO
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

    @property
    def warnings(self) -> list[str]:
        return [text for kind, text in self.changes if kind == WARNING]


def tool_for(target: str, family: str) -> str:
    if target == "svg":
        return "VTracer"
    if target == "pdf":
        return "ImageMagick and img2pdf"
    if family == IMAGE and target not in ("mp4", "webm"):
        return "ImageMagick"
    return "FFmpeg"


def _files(n: int, total: int, text: str) -> str:
    """The text, with how many files it is about when that isn't all of them."""
    return text if n == total else f"In {n} of {total} files: {text[0].lower()}{text[1:]}"


def explain(target: str, sources: list[Source], options: Options) -> Explanation:
    fmt = FORMATS[target]
    family = sources[0].family if sources else fmt.family
    e = Explanation(fmt.about, fmt.good_for, tool_for(target, family))
    readable = [s for s in sources if not s.error]
    if not readable:
        return e
    if family == IMAGE and target not in ("mp4", "webm"):
        _images(e, target, readable, options)
    else:
        _media(e, target, readable, options)
    if options.strip_metadata:
        e.changes.append((LOSS, "Metadata such as location, camera, author and dates is left out"))
    return e


def _count(e: Explanation, sources, kind: str, text: str, test):
    n = sum(1 for s in sources if test(s))
    if n:
        e.changes.append((kind, _files(n, len(sources), text)))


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
        e.changes.append((WARNING, _files(silent, len(sources), "There is no sound to convert")))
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
        e.changes += [(LOSS, "The sound is lost"), (LOSS, "Only 256 colors, and fewer frames per second")]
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

    lossy_source = {"jpg", "heic", "avif", "webp", "jxl"}
    if target == "svg":
        e.changes.append((LOSS, "Fine detail and smooth color changes are lost"))
        e.changes.append((GAIN, "Stays sharp when enlarged"))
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
        e.changes.append((SAME, "Nothing is lost"))
        count(WARNING, f"The original is already compressed, so {fmt.name} makes it larger, not better",
              lambda s: s.format in lossy_source)
    else:
        e.changes.append((LOSS, "Fine detail is lost" if options.quality == SMALL else
                          "A little detail is lost, hard to see" + (
                              ", but more each time it is converted" if any(s.format in lossy_source for s in sources) else "")))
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


def lost_parts(target: str, sources: list[Source]) -> str:
    """What is gone for good, when it is more than quality: asked about before
    originals are replaced. '' if nothing."""
    fmt = FORMATS[target]
    if target == "gif" and any(s.family == VIDEO for s in sources):
        return "The sound and most of the quality will be gone."
    if fmt.family == AUDIO and any(s.family == VIDEO for s in sources):
        return "The picture will be gone, only the sound is kept."
    if fmt.family == IMAGE and target not in images.ANIMATED and any(s.animated for s in sources):
        return "The animation will be gone, only its first frame is kept."
    if fmt.family == IMAGE and target != "pdf" and any(s.pages > 1 for s in sources):
        return "All pages but the first will be gone."
    if target == "svg":
        return "The pictures are only redrawn as an approximation."
    return ""
