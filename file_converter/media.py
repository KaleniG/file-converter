"""Video and audio, with FFmpeg. plan() decides everything about a conversion;
the window describes the same plan that convert() carries out."""

from dataclasses import dataclass, field

from .formats import AUDIO, FORMATS, VIDEO
from .options import BALANCED, BEST, SMALL, Options
from .probe import Sound, Source, probe
from .tools import Control, ConversionError, linked


@dataclass(frozen=True)
class Container:
    video: frozenset  # codecs that can be copied into it
    audio: frozenset  # "*": all of them
    sound: str  # what other sound is compressed as
    subtitles: str = ""  # what text subtitles are stored as


def _c(video, audio, sound, subtitles=""):
    return Container(frozenset(video.split()), frozenset(audio.split()), sound, subtitles)


CONTAINERS = {
    "mp4": _c("h264 hevc av1", "aac mp3 ac3 eac3 alac", "aac", "mov_text"),
    "mov": _c("h264 hevc prores", "aac mp3 ac3 alac pcm_s16le pcm_s24le", "aac", "mov_text"),
    "mkv": _c("*", "*", "aac", "copy"),
    "webm": _c("vp8 vp9 av1", "opus vorbis", "opus", "webvtt"),
    "avi": _c("", "mp3 ac3", "mp3"),
    "wmv": _c("wmv2 wmv3 vc1", "wmav2", "wma"),
    "ts": _c("h264 hevc mpeg2video", "aac mp3 mp2 ac3 eac3", "aac"),
    "ogv": _c("theora", "vorbis", "vorbis"),
}

# The codec FFmpeg reports for each choice.
SAME_CODEC = {"h264": {"h264"}, "h265": {"hevc"}, "av1": {"av1"}, "vp9": {"vp9", "vp8"}, "prores": {"prores"}}
FIXED_CODEC = {"avi": "xvid", "wmv": "wmv2", "ts": "h264", "ogv": "theora"}

CRF = {
    "h264": {SMALL: 28, BALANCED: 22, BEST: 17},
    "h265": {SMALL: 30, BALANCED: 25, BEST: 20},
    "av1": {SMALL: 42, BALANCED: 33, BEST: 24},
    "vp9": {SMALL: 40, BALANCED: 32, BEST: 24},
}
NVENC_CQ = {
    "h264": {SMALL: 31, BALANCED: 25, BEST: 19},
    "h265": {SMALL: 33, BALANCED: 27, BEST: 22},
}
# kbit/s for stereo
BITRATE = {
    "aac": {SMALL: 112, BALANCED: 192, BEST: 256},
    "opus": {SMALL: 80, BALANCED: 128, BEST: 192},
    "wma": {SMALL: 96, BALANCED: 160, BEST: 192},
    "ac3": {SMALL: 192, BALANCED: 256, BEST: 448},
    "mp3": {SMALL: 128, BALANCED: 192, BEST: 320},
    "vorbis": {SMALL: 112, BALANCED: 160, BEST: 256},
}
MAX_CHANNELS = {"mp3": 2, "wma": 2, "ac3": 6}
# Which codecs make an audio file of each kind by copying the sound.
AUDIO_COPY = {
    "mp3": {"mp3"}, "flac": {"flac"}, "m4a": {"aac", "alac"}, "opus": {"opus"}, "ogg": {"vorbis"}, "ac3": {"ac3"},
    "wma": {"wmav2"},
}
AUDIO_CODEC = {"mp3": "mp3", "opus": "opus", "ogg": "vorbis", "wma": "wma", "ac3": "ac3"}
KEEPS_COVER = {"mp3", "flac", "m4a", "aiff"}
KEEPS_CHAPTERS = {"mp4", "mov", "mkv", "webm", "m4a", "mp3", "opus", "ogg"}
GIF_SIZE = {SMALL: (320, 10), BALANCED: (480, 15), BEST: (720, 25)}


@dataclass
class Plan:
    video: str = ""  # the codec of the result, "" for none
    video_copied: bool = False
    audio: list[str] = field(default_factory=list)
    audio_copied: list[bool] = field(default_factory=list)
    width: int = 0
    height: int = 0
    fps: float = 0
    bits: int = 0  # of uncompressed and lossless sound
    tonemapped: bool = False
    subtitles: int = 0
    cover: bool = False
    gpu: bool = False
    args: list[str] = field(default_factory=list)

    @property
    def copied(self) -> bool:
        """Nothing is compressed again."""
        return (self.video_copied or not self.video) and all(self.audio_copied)


def plan(source: Source, target: str, options: Options) -> Plan:
    if target == "gif":
        return _plan_gif(source, options)
    if FORMATS[target].family == AUDIO:
        return _plan_audio(source, target, options)
    return _plan_video(source, target, options)


def _smaller(source: Source, limit: int | None) -> tuple[int, int]:
    """The size with its shorter side at most limit, and both sides even."""
    width, height = source.width or 2, source.height or 2
    short = min(width, height)
    if limit and short > limit:
        width, height = width * limit / short, height * limit / short
    return max(2, round(width / 2) * 2), max(2, round(height / 2) * 2)


def _plan_video(source: Source, target: str, options: Options) -> Plan:
    if not source.video and source.family == VIDEO:
        raise ConversionError("There is no video in this file.")
    container = CONTAINERS[target]
    codec = options.codec_for(target) or FIXED_CODEC[target]
    p = Plan()
    p.width, p.height = _smaller(source, options.resolution)
    resized = options.resolution is not None and min(source.width, source.height) > options.resolution
    slowed = options.fps is not None and source.fps > options.fps + 0.5
    p.fps = options.fps if slowed else source.fps
    fits = "*" in container.video or source.video in container.video
    wanted = codec == "keep" or source.video in SAME_CODEC.get(codec, {"wmv2": {"wmv2", "wmv3", "vc1"}}.get(codec, {codec}))
    # Old H.264 players can't show more than 8 bits.
    plain = codec != "h264" or source.pixels in ("yuv420p", "yuvj420p", "")
    p.video_copied = (fits and wanted and plain and not resized and not slowed
                      and options.quality != SMALL and not options.recompress and source.format != "gif")
    args = ["-map", "0:v:0"]
    if p.video_copied:
        p.video = source.video
        p.width, p.height = source.width, source.height
        args += ["-c:v", "copy"]
        if source.video == "hevc" and target in ("mp4", "mov"):
            args += ["-tag:v", "hvc1"]  # or Apple's players refuse it
    else:
        if codec == "keep":
            codec = "h265" if source.video in ("hevc", "av1", "vp9") or options.quality == SMALL else "h264"
        p.video = codec
        p.gpu = options.gpu and codec in NVENC_CQ
        args += _encode_video(source, codec, options, p, resized, slowed)
        if codec == "h265" and target in ("mp4", "mov"):
            args += ["-tag:v", "hvc1"]

    for index, sound in enumerate(source.sounds):
        args += ["-map", f"0:a:{index}"]
        copy = (("*" in container.audio or sound.codec in container.audio)
                and options.quality != SMALL and options.audio_bitrate is None and not options.recompress)
        p.audio_copied.append(copy)
        p.audio.append(sound.codec if copy else container.sound)
        if copy:
            args += [f"-c:a:{index}", "copy"]
        else:
            args += _encode_sound(sound, container.sound, options, f":{index}")

    if container.subtitles and source.text_subtitles + source.picture_subtitles:
        if container.subtitles == "copy":
            p.subtitles = source.text_subtitles + source.picture_subtitles
            # MKV can't hold MP4's own kind of subtitles.
            args += ["-map", "0:s", "-c:s", "srt" if source.format in ("mp4", "mov", "3gp") else "copy"]
        elif source.text_subtitles and not source.picture_subtitles:
            p.subtitles = source.text_subtitles
            args += ["-map", "0:s", "-c:s", container.subtitles]
    p.args = args + _metadata(source, target, options)
    if target in ("mp4", "mov"):
        p.args += ["-movflags", "+faststart"]  # starts playing before it is all downloaded
    return p


def _encode_video(source, codec, options, p, resized, slowed) -> list[str]:
    quality = options.quality
    filters = []
    if source.interlaced:
        filters.append("bwdif=deint=interlaced")
    if slowed:
        filters.append(f"fps={options.fps}")
    if resized or p.width != source.width or p.height != source.height:
        filters.append(f"scale={p.width}:{p.height}:flags=lanczos")
    deep = source.bits > 8 and codec in ("h265", "av1")
    if source.hdr and not deep:
        p.tonemapped = True
        filters.append("zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,tonemap=tonemap=hable:desat=0,"
                       "zscale=t=bt709:m=bt709:r=tv")
    pixels = "yuv420p10le" if deep else "yuv420p"
    if codec == "prores":
        pixels = "yuv422p10le"
    filters.append(f"format={pixels}")
    if p.gpu:
        if deep:
            filters[-1] = "format=p010le"
        args = ["-c:v", {"h264": "h264_nvenc", "h265": "hevc_nvenc"}[codec], "-preset", "p6", "-tune", "hq",
                "-rc", "vbr", "-cq", str(NVENC_CQ[codec][quality]), "-b:v", "0"]
    elif codec == "h264":
        args = ["-c:v", "libx264", "-preset", "medium", "-crf", str(CRF["h264"][quality])]
    elif codec == "h265":
        args = ["-c:v", "libx265", "-preset", "medium", "-crf", str(CRF["h265"][quality]), "-x265-params", "log-level=error"]
    elif codec == "av1":
        args = ["-c:v", "libsvtav1", "-preset", "7", "-crf", str(CRF["av1"][quality])]
    elif codec == "vp9":
        args = ["-c:v", "libvpx-vp9", "-crf", str(CRF["vp9"][quality]), "-b:v", "0", "-row-mt", "1",
                "-deadline", "good", "-cpu-used", "4", "-tile-columns", "2"]
    elif codec == "prores":
        args = ["-c:v", "prores_ks", "-profile:v", {SMALL: "1", BALANCED: "2", BEST: "3"}[quality], "-vendor", "apl0"]
    elif codec == "theora":
        args = ["-c:v", "libtheora", "-q:v", {SMALL: "5", BALANCED: "7", BEST: "9"}[quality]]
    else:  # xvid, wmv2
        args = ["-c:v", {"xvid": "mpeg4", "wmv2": "wmv2"}[codec], "-q:v", {SMALL: "7", BALANCED: "4", BEST: "2"}[quality]]
        if codec == "xvid":
            args += ["-vtag", "xvid"]
    return ["-vf", ",".join(filters)] + args


def bitrate(codec: str, sound: Sound, options: Options) -> int:
    if options.audio_bitrate:
        return options.audio_bitrate
    channels = min(sound.channels, MAX_CHANNELS.get(codec, 8))
    base = BITRATE[codec][options.quality]
    if codec == "ac3":
        return min(640, base if channels <= 2 else base * 3 // 2)
    return base if channels == 2 else base * 3 // 4 if channels == 1 else base * channels // 2


def _rate(sound: Sound, codec: str) -> int:
    """The sample rate to convert to, 0 to keep it. More than 48000 can't be heard,
    and Vorbis and WMA refuse it; they also refuse the low rates of voice recordings."""
    if sound.rate > 48000:
        return 44100 if sound.rate % 44100 == 0 else 48000
    return 44100 if codec in ("vorbis", "wma") and 0 < sound.rate < 32000 else 0


def _encode_sound(sound: Sound, codec: str, options: Options, which: str) -> list[str]:
    encoder = {"aac": "aac", "opus": "libopus", "mp3": "libmp3lame", "vorbis": "libvorbis", "wma": "wmav2", "ac3": "ac3"}[codec]
    args = [f"-c:a{which}", encoder]
    if codec == "vorbis" and options.audio_bitrate is None:
        args += [f"-q:a{which}", {SMALL: "3", BALANCED: "5", BEST: "8"}[options.quality]]
    else:
        args += [f"-b:a{which}", f"{bitrate(codec, sound, options)}k"]
    rate = _rate(sound, codec)
    if rate:
        args += [f"-ar:a{which}", str(rate)]
    limit = MAX_CHANNELS.get(codec)
    if limit and sound.channels > limit:
        args += [f"-ac:a{which}", str(limit)]
    elif codec == "opus" and sound.channels > 2:
        # libopus refuses the "side" layouts DVDs use
        args += [f"-filter:a{which}", "aformat=channel_layouts=7.1|5.1|quad|stereo"]
    return args


def _plan_audio(source: Source, target: str, options: Options) -> Plan:
    if not source.sounds:
        raise ConversionError("There is no sound in this file.")
    sound = source.sounds[0]
    codec = options.codec_for(target) or AUDIO_CODEC.get(target, target)
    p = Plan()
    lossless = FORMATS[target].lossless or codec == "alac"
    copy = (sound.codec in AUDIO_COPY.get(target, ()) and not options.recompress and options.audio_bitrate is None
            and (lossless or options.quality != SMALL)
            and (target != "m4a" or sound.codec == codec))
    args = ["-map", "0:a:0"]
    p.audio, p.audio_copied = [sound.codec if copy else codec], [copy]
    if copy:
        args += ["-c:a", "copy"]
        p.bits = sound.bits
    elif lossless:
        # Compressed sound has no real bit depth: more than 16 only wastes space.
        p.bits = 24 if sound.lossless and sound.bits > 16 else 16
        if target == "flac" or codec == "alac":
            args += ["-c:a", "flac" if target == "flac" else "alac"]
            args += ["-sample_fmt", ("s32" if p.bits == 24 else "s16") + ("p" if codec == "alac" else "")]
            if target == "flac":
                args += ["-compression_level", "8"]
        else:
            args += ["-c:a", f"pcm_s{p.bits}{'be' if target == 'aiff' else 'le'}"]
    else:
        if codec == "mp3" and options.audio_bitrate is None:
            # Variable: what each moment needs, so better than a fixed rate of the same size.
            args += ["-c:a", "libmp3lame", "-q:a", {SMALL: "5", BALANCED: "2", BEST: "0"}[options.quality]]
            if sound.channels > 2:
                args += ["-ac", "2"]
            if _rate(sound, codec):
                args += ["-ar", str(_rate(sound, codec))]
        else:
            args += _encode_sound(sound, codec, options, "")
    if source.cover and target in KEEPS_COVER and not options.strip_metadata:
        p.cover = True
        video = "copy" if source.cover in ("mjpeg", "png") else "mjpeg"
        args = args[:2] + ["-map", "0:v:0", "-c:v", video, "-disposition:v:0", "attached_pic"] + args[2:]
    p.args = args + _metadata(source, target, options)
    if target == "mp3":
        p.args += ["-id3v2_version", "3"]  # the version old players read
    elif target == "aiff":
        p.args += ["-write_id3v2", "1"]
    elif target == "m4a":
        p.args += ["-movflags", "+faststart"]
    return p


def _plan_gif(source: Source, options: Options) -> Plan:
    size, fps = GIF_SIZE[options.quality]
    p = Plan(video="gif")
    p.width, p.height = _smaller(source, options.resolution or size)
    p.fps = min(options.fps or fps, source.fps or fps)
    head = "bwdif=deint=interlaced," if source.interlaced else ""
    if source.hdr:
        p.tonemapped = True
        head += ("zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,tonemap=tonemap=hable:desat=0,"
                 "zscale=t=bt709:m=bt709:r=tv,")
    p.args = ["-filter_complex",
              f"[0:v:0]{head}fps={p.fps:g},scale={p.width}:{p.height}:flags=lanczos,split[a][b];"
              "[a]palettegen=stats_mode=diff[p];[b][p]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle",
              "-map_metadata", "-1"]
    return p


def _metadata(source: Source, target: str, options: Options) -> list[str]:
    if options.strip_metadata:
        return ["-map_metadata", "-1", "-map_metadata:s", "-1", "-map_chapters", "-1",
                "-fflags", "+bitexact", "-flags:v", "+bitexact", "-flags:a", "+bitexact"]
    args = ["-map_metadata", "0:s:a:0" if source.tags_in_stream else "0"]
    if target not in KEEPS_CHAPTERS:
        args += ["-map_chapters", "-1"]
    place = source.tags.get("com.apple.quicktime.location.iso6709")
    if place and target in ("mp4", "mov"):  # FFmpeg doesn't carry over Apple's own tag
        args += ["-metadata", f"location={place}"]
    return args


def convert(source: Source, target: str, options: Options, out: str, work: str, control: Control):
    p = plan(source, target, options)
    duration = source.duration

    def on_line(line):
        key, _, value = line.partition("=")
        if key == "out_time_us" and duration and value.lstrip("-").isdigit():
            control.on_progress(min(0.99, max(0, int(value) / 1e6 / duration)))

    control.run(["ffmpeg", "-nostdin", "-hide_banner", "-v", "error", "-y", "-progress", "pipe:1",
                 "-i", linked(source.path, work), *p.args, out], on_line)


def check(source: Source, target: str, out: str, control: Control):
    """Compares a finished file with its source, before anything is replaced."""
    result = probe(out, control)
    if result.error:
        raise ConversionError("The new file can't be read back.")
    if FORMATS[target].family == VIDEO and not result.video:
        raise ConversionError("The new file has no video.")
    if FORMATS[target].family == AUDIO and not result.sounds:
        raise ConversionError("The new file has no sound.")
    if source.duration and result.duration and result.duration < source.duration * 0.97 - 1.5:
        raise ConversionError("The new file is shorter than the original, which may be damaged.")


