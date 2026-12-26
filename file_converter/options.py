"""What the user can choose for a conversion."""

from dataclasses import dataclass

SMALL, BALANCED, BEST = "small", "balanced", "best"

VIDEO_CODECS = {"h264": "H.264", "h265": "H.265", "av1": "AV1", "vp9": "VP9", "prores": "ProRes", "keep": "Keep"}
AUDIO_CODECS = {"aac": "AAC", "alac": "ALAC"}

# The first codec is the default.
CODEC_CHOICES = {
    "mp4": [("h264", "H.264 (plays everywhere)"), ("h265", "H.265 (smaller, newer devices)"),
            ("av1", "AV1 (smallest, slow)")],
    "mov": [("h264", "H.264 (plays everywhere)"), ("h265", "H.265 (smaller)"), ("prores", "ProRes (for editing, very large)")],
    "mkv": [("keep", "Same as the original"), ("h264", "H.264 (plays everywhere)"), ("h265", "H.265 (smaller)"),
            ("av1", "AV1 (smallest, slow)")],
    "webm": [("vp9", "VP9 (plays in every browser)"), ("av1", "AV1 (smaller, newer browsers)")],
    "m4a": [("aac", "AAC (small)"), ("alac", "ALAC (nothing lost, large)")],
}


@dataclass
class Options:
    quality: str = BALANCED
    codec: str | None = None  # None: the default of the target
    resolution: int | None = None  # the shorter side of videos, never enlarged
    fps: int | None = None
    audio_bitrate: int | None = None  # kbit/s
    image_size: int | None = None  # the longer side of images, never enlarged
    background: str = "white"  # behind see-through areas, where a format has none
    strip_metadata: bool = False
    gpu: bool = False
    combine: str | None = None  # all images into one: pdf, docx or odt
    page: str = "a4"  # or "picture", the size of each picture
    language: str = "ita+eng"  # of the text to read in pictures
    fit_columns: bool = True  # shrink wide sheets to the width of the paper
    recompress: bool = False  # also files that are in the target format already

    def codec_for(self, target: str) -> str | None:
        choices = [c for c, _ in CODEC_CHOICES.get(target, [])]
        if self.codec in choices:
            return self.codec
        return choices[0] if choices else None
