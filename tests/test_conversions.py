"""Converts files made on the spot, and looks at what came out."""

import json
import os
import shutil
import subprocess
import tarfile
import tempfile
import unittest
import zipfile
from unittest import mock

from file_converter import batch, formats, info, media, probe
from file_converter.options import BEST, SMALL, Options

HERE = tempfile.TemporaryDirectory()
unittest.addModuleCleanup(HERE.cleanup)


def run(*command):
    return subprocess.run(command, check=True, stdin=subprocess.DEVNULL, capture_output=True, text=True).stdout.strip()


def ffmpeg(*args):
    run("ffmpeg", "-v", "error", "-y", *args)


def tags(path, *names):
    found = json.loads(run("exiftool", "-j", "-n", *(f"-{n}" for n in names), path))[0]
    return {k: v for k, v in found.items() if k != "SourceFile"}


def make(name):
    """A sample file; made once, then copied."""
    path = os.path.join(HERE.name, name)
    if os.path.exists(path):
        return path
    video = ["-f", "lavfi", "-i", "testsrc=size=322x180:rate=25:duration=2"]
    sound = ["-f", "lavfi", "-i", "sine=frequency=440:duration=2"]
    if name == "film.mkv":  # odd things in it: two sounds, subtitles, chapters
        srt, chapters = path + ".srt", path + ".txt"
        with open(srt, "w") as f:
            f.write("1\n00:00:00,100 --> 00:00:01,500\nHello\n")
        with open(chapters, "w") as f:
            f.write(";FFMETADATA1\ntitle=A film\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=1000\ntitle=One\n")
        ffmpeg(*video, *sound, "-i", srt, "-i", chapters, "-map", "0:v", "-map", "1:a", "-map", "1:a", "-map", "2:s",
               "-map_metadata", "3", "-map_chapters", "3", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a:0", "aac",
               "-c:a:1", "ac3", "-c:s", "srt", path)
    elif name == "phone.mov":  # upright, H.265, with a place
        ffmpeg(*video, *sound, "-c:v", "libx265", "-x265-params", "log-level=error", "-pix_fmt", "yuv420p", "-tag:v", "hvc1", "-c:a", "aac",
               "-metadata", "location=+45.0000+009.0000/", path + ".mov")
        ffmpeg("-display_rotation", "90", "-i", path + ".mov", "-c", "copy", "-map_metadata", "0", path)
    elif name == "hdr.mkv":
        ffmpeg(*video, "-c:v", "libx265", "-pix_fmt", "yuv420p10le", "-x265-params",
               "log-level=error:colorprim=bt2020:transfer=smpte2084:colormatrix=bt2020nc", path)
    elif name == "silent.mp4":
        ffmpeg(*video, "-c:v", "libx264", "-pix_fmt", "yuv420p", path)
    elif name == "old.avi":
        ffmpeg(*video, *sound, "-c:v", "mpeg4", "-c:a", "libmp3lame", path)
    elif name == "surround.mkv":
        ffmpeg(*video, "-f", "lavfi", "-i", "anullsrc=channel_layout=5.1(side):sample_rate=48000:duration=2",
               "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "ac3", "-shortest", path)
    elif name in ("song.flac", "song.mp3", "song.m4a"):
        run("magick", "-size", "300x300", "xc:red", path + ".jpg")
        codec = {"flac": ["-c:a", "flac", "-sample_fmt", "s32"], "mp3": ["-c:a", "libmp3lame"], "m4a": ["-c:a", "aac"]}
        ffmpeg("-f", "lavfi", "-i", "sine=frequency=440:duration=2:sample_rate=96000", "-i", path + ".jpg",
               "-map", "0:a", "-map", "1:v", "-c:v", "copy", "-disposition:v", "attached_pic",
               *codec[name[5:]], "-metadata", "title=Song", "-metadata", "artist=Me", path)
    elif name in ("song.ogg", "song.opus", "song.wav", "song.wma", "song.aiff"):
        ffmpeg(*sound, "-metadata", "title=Song", "-metadata", "artist=Me", *(["-write_id3v2", "1"] if name.endswith("aiff") else []), path)
    elif name == "photo.jpg":  # lying on its side, from a phone
        run("magick", "-size", "400x300", "gradient:blue-orange", "-quality", "90", path)
        run("exiftool", "-q", "-n", "-overwrite_original", "-Orientation=6", "-Make=Phone", "-GPSLatitude=45",
            "-GPSLatitudeRef=N", "-Comment=hello", path)
    elif name == "logo.png":
        run("magick", "-size", "300x200", "xc:none", "-fill", "red", "-draw", "circle 150,100 150,20", path)
    elif name == "solid.png":  # has an alpha channel, but nothing to see through
        run("magick", "-size", "60x40", "xc:red", "-alpha", "set", "png32:" + path)
    elif name in ("moving.gif", "moving.webp"):
        run("magick", "-delay", "10", "-size", "80x60", "xc:red", "xc:green", "xc:blue", path)
    elif name == "scan.tiff":
        run("magick", "-size", "200x300", "xc:white", "xc:gray", "xc:black", path)
    elif name == "print.jpg":
        run("magick", "-size", "200x100", "xc:red", "-colorspace", "CMYK", path)
    elif name == "drawing.svg":
        with open(path, "w") as f:
            f.write('<svg xmlns="http://www.w3.org/2000/svg" width="16" height="8"><circle cx="8" cy="4" r="4"/></svg>')
    elif name == "icon.ico":
        run("magick", "-size", "256x256", "xc:red", "-define", "icon:auto-resize=16,48,256", path)
    else:
        run("magick", "-size", "120x90", "gradient:blue-orange", path)
    return path


VIDEOS = ["film.mkv", "phone.mov", "old.avi", "silent.mp4", "surround.mkv"]
SOUNDS = ["song.flac", "song.mp3", "song.m4a", "song.ogg", "song.opus", "song.wav", "song.wma", "song.aiff"]
IMAGES = ["photo.jpg", "logo.png", "moving.gif", "moving.webp", "scan.tiff", "print.jpg", "drawing.svg", "icon.ico",
          "a.heic", "a.avif", "a.jxl", "a.bmp", "a.tga"]


class Case(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name

    def sample(self, name, to=None):
        path = os.path.join(self.dir, to or name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        shutil.copyfile(make(name), path)
        return path

    def convert(self, names, target, options=None, **kwargs):
        """The results, as (Result, Source of the new file)."""
        names = [names] if isinstance(names, str) else names
        paths = [n if os.path.isabs(n) else self.sample(n) for n in names]
        self.batch = batch.Batch([probe.probe(p) for p in paths], target, options or Options(), **kwargs)
        results = self.batch.run()
        self.assertFalse([n for n in os.listdir(self.dir) if n.startswith(".")], "left something behind")
        return results

    def one(self, name, target, options=None, **kwargs):
        result, = self.convert(name, target, options, **kwargs)
        self.assertEqual(result.status, "done", result.message)
        made = probe.probe(result.path)
        self.assertEqual(made.error, "")
        return made


class Everything(Case):
    def every(self, names):
        for name in names:
            source = probe.probe(make(name))
            self.assertEqual(source.error, "", name)
            for target in formats.targets_of(source.format, source.family):
                if target == source.format:
                    continue
                for quality in (SMALL, BEST) if target in ("mp4", "jpg", "mp3") else ("balanced",):
                    with self.subTest(f"{name} to {target}, {quality}"):
                        options = Options(quality=quality)
                        explained = info.explain(target, [source], options)
                        result, = self.convert(name, target, options)
                        if name == "silent.mp4" and formats.FORMATS[target].family == "audio":
                            self.assertIn("no sound", result.message)
                            self.assertEqual(explained.warnings, ["There is no sound to convert"])
                            continue
                        self.assertTrue(explained.result)
                        self.assertEqual(result.status, "done", result.message)
                        os.remove(result.path)

    def test_videos(self):
        self.every(VIDEOS)

    def test_audio(self):
        self.every(SOUNDS)

    def test_images(self):
        self.every(IMAGES)


class Video(Case):
    def test_only_a_new_container(self):
        source = probe.probe(self.sample("film.mkv"))
        self.assertTrue(media.plan(source, "mp4", Options()).copied)
        made = self.one("film.mkv", "mp4")
        self.assertEqual((made.video, [s.codec for s in made.sounds]), ("h264", ["aac", "ac3"]))
        self.assertEqual((made.text_subtitles, made.chapters, made.tags["title"]), (1, 1, "A film"))
        frames = [run("ffmpeg", "-v", "error", "-i", p, "-map", "0:v:0", "-c", "copy", "-f", "framemd5", "-bsf:v", "h264_mp4toannexb", "-").count("\n")
                  for p in (source.path, made.path)]
        self.assertEqual(*frames)

    def test_h265_becomes_h264_and_stays_upright(self):
        source = probe.probe(self.sample("phone.mov"))
        self.assertEqual((source.width, source.height), (180, 322))
        made = self.one("phone.mov", "mp4")
        self.assertEqual((made.video, made.width, made.height), ("h264", 180, 322))
        self.assertIn("+45", made.tags.get("location", ""))
        made = self.one("phone.mov", "mp4", Options(codec="h265"))
        self.assertEqual((made.video, made.width, made.height), ("hevc", 180, 322))

    def test_metadata_can_be_removed(self):
        for name, target in (("phone.mov", "mp4"), ("film.mkv", "webm"), ("film.mkv", "mp4")):
            with self.subTest(name + target):
                made = self.one(name, target, Options(strip_metadata=True))
                self.assertFalse(made.tags.keys() & {"location", "title", "com.apple.quicktime.location.iso6709"}, made.tags)
                self.assertEqual(made.chapters, 0)

    def test_resolution_and_frame_rate(self):
        made = self.one("film.mkv", "mp4", Options(resolution=90, fps=10))
        self.assertEqual((made.height, round(made.fps)), (90, 10))
        self.assertEqual(self.one("film.mkv", "mp4", Options(resolution=1080)).height, 180)

    def test_hdr(self):
        source = probe.probe(self.sample("hdr.mkv"))
        self.assertTrue(source.hdr)
        self.assertFalse(self.one("hdr.mkv", "mp4").hdr)
        made = self.one("hdr.mkv", "mp4", Options(codec="h265", recompress=True))
        self.assertTrue(made.hdr)
        self.assertEqual(made.bits, 10)

    def test_codecs(self):
        for target, codec, expected in (("mp4", "av1", "av1"), ("webm", "av1", "av1"), ("mov", "prores", "prores"),
                                        ("mkv", "h265", "hevc")):
            with self.subTest(target + codec):
                self.assertEqual(self.one("film.mkv" if target != "mkv" else "old.avi", target, Options(codec=codec)).video, expected)

    def test_smaller_really_is(self):
        big = self.one("film.mkv", "mp4", Options(quality=BEST, recompress=True)).size
        self.assertLess(self.one("film.mkv", "mp4", Options(quality=SMALL)).size, big)

    def test_animated_gif(self):
        made = self.one("moving.gif", "mp4")
        self.assertEqual((made.video, made.width), ("h264", 80))
        self.assertEqual(self.one("film.mkv", "gif").animated, True)


class Audio(Case):
    def test_tags_and_cover(self):
        for name in SOUNDS:
            for target in ("mp3", "flac", "m4a", "opus", "ogg", "wma", "aiff"):
                if name.endswith("." + target):
                    continue
                with self.subTest(f"{name} to {target}"):
                    source = probe.probe(self.sample(name))
                    made = self.one(name, target)
                    self.assertEqual((made.tags.get("title"), made.tags.get("artist")), ("Song", "Me"))
                    self.assertEqual(bool(made.cover), bool(source.cover) and target in media.KEEPS_COVER)

    def test_unusual_sound(self):
        for rate, channels in ((8000, 1), (22050, 2), (192000, 2)):
            path = os.path.join(self.dir, f"{rate}.wav")
            ffmpeg("-f", "lavfi", "-i", f"sine=duration=1:sample_rate={rate}", "-ac", str(channels), path)
            for target in formats.targets_of("wav"):
                if target != "wav":
                    with self.subTest(f"{rate} to {target}"):
                        self.one(path, target)

    def test_bit_depth(self):
        self.assertEqual(self.one("song.flac", "wav").sounds[0].bits, 24)
        self.assertEqual(self.one("song.mp3", "flac").sounds[0].bits, 16)

    def test_sound_of_a_video_is_copied(self):
        source = probe.probe(self.sample("film.mkv"))
        self.assertTrue(media.plan(source, "m4a", Options()).copied)
        self.assertEqual(self.one("film.mkv", "m4a").family, "audio")
        self.assertEqual(self.one("song.wav", "m4a", Options(codec="alac")).sounds[0].codec, "alac")

    def test_metadata_can_be_removed(self):
        for target in ("mp3", "flac", "ogg", "m4a"):
            made = self.one("song.wav", target, Options(strip_metadata=True))
            self.assertFalse(made.tags.keys() & {"title", "artist"}, target)
        self.assertFalse(self.one("song.flac", "mp3", Options(strip_metadata=True)).cover)


class Images(Case):
    def test_upright_and_metadata(self):
        for target in ("png", "webp", "avif", "heic", "tiff", "jxl"):
            with self.subTest(target):
                made = self.one("photo.jpg", target)
                self.assertEqual((made.width, made.height, made.turned), (300, 400, False))
                # Turned for real: blue was at the top, so is at the right now.
                right, left = (run("magick", made.path, "-auto-orient", "-format", f"%[fx:p{{{x},200}}.b>p{{{x},200}}.r]", "info:")
                               for x in (290, 10))
                self.assertEqual((right, left), ("1", "0"))
                self.assertEqual(tags(made.path, "Make").get("Make"), "Phone")
                made = self.one("photo.jpg", target, Options(strip_metadata=True))
                self.assertEqual(tags(made.path, "Make", "GPSLatitude", "Comment"), {})

    def test_transparency(self):
        for target, corner in (("jpg", "white"), ("png", "none")):
            made = self.one("logo.png", target)
            color = run("magick", made.path, "-format", "%[fx:p{0,0}.r],%[fx:p{0,0}.a]", "info:")
            self.assertEqual(color.split(",")[1] if corner == "none" else color[0], "0" if corner == "none" else "1")
        self.assertEqual(run("magick", self.one("logo.png", "jpg", Options(background="black")).path,
                             "-format", "%[fx:p{0,0}.r]", "info:"), "0")
        self.assertTrue(probe.probe(self.sample("logo.png")).transparent)
        self.assertFalse(probe.probe(self.sample("solid.png")).transparent)

    def test_animation(self):
        self.assertEqual(self.one("moving.gif", "webp").frames, 3)
        self.assertEqual(self.one("moving.webp", "gif").frames, 3)
        self.assertEqual(self.one("moving.gif", "png").frames, 1)

    def test_pdf(self):
        result, = self.convert("scan.tiff", "pdf")
        self.assertEqual(run("exiftool", "-s3", "-PageCount", result.path), "3")
        result, = self.convert("photo.jpg", "pdf", Options(strip_metadata=True))
        self.assertEqual(result.status, "done", result.message)
        with open(result.path, "rb") as f:
            self.assertNotIn(b"Phone", f.read())

    def test_sizes(self):
        self.assertEqual(self.one("photo.jpg", "png", Options(image_size=200)).height, 200)
        self.assertEqual(self.one("photo.jpg", "png", Options(image_size=2000)).height, 400)
        self.assertEqual(self.one("drawing.svg", "png").width, 1024)
        self.assertEqual(self.one("logo.png", "ico").frames, 6)
        self.assertEqual(self.one("icon.ico", "png").width, 256)

    def test_awkward_names(self):
        for name in ("50%d.jpg", "a[1].jpg", "x:y.jpg", "-rm.jpg", "è \n'\".JPG", "@list.jpg"):
            with self.subTest(name):
                shutil.copyfile(make("photo.jpg"), os.path.join(self.dir, name))
                made = self.one(os.path.join(self.dir, name), "png")
                self.assertEqual(made.name, os.path.splitext(name)[0] + ".png")


class Output(Case):
    def test_never_overwrites(self):
        self.one("logo.png", "webp")
        self.assertEqual(self.one("logo.png", "webp").name, "logo (2).webp")

    def test_same_format_is_skipped(self):
        results = self.convert(["logo.png", "photo.jpg"], "png")
        self.assertEqual([r.status for r in results], ["skipped", "done"])
        self.assertEqual([r.status for r in self.convert(["photo.jpg"], "jpg", Options(quality=SMALL))], ["done"])

    def test_one_bad_file(self):
        bad = os.path.join(self.dir, "bad.png")
        with open(bad, "w") as f:
            f.write("nothing")
        with mock.patch.object(batch.Gio.File, "new_for_path") as trash:
            results = self.convert([bad, "logo.png"], "jpg", output=batch.REPLACE)
            self.assertEqual([r.status for r in results], ["failed", "done"])
            trash.assert_called_once()
        self.assertTrue(os.path.exists(bad))

    def test_replacing(self):
        def trash(path):
            os.rename(path, os.path.join(self.dir, "trashed"))
        path = self.sample("photo.jpg")
        with mock.patch.object(batch.Gio.File, "new_for_path") as new:
            new.side_effect = lambda p: mock.Mock(trash=lambda _: trash(p))
            made = self.one(path, "jpg", Options(quality=SMALL), output=batch.REPLACE)
        self.assertEqual(made.path, path)
        with open(os.path.join(self.dir, "trashed"), "rb") as old, open(make("photo.jpg"), "rb") as original:
            self.assertEqual(old.read(), original.read())

    def test_archives(self):
        for kind in batch.ARCHIVES:
            with self.subTest(kind):
                results = self.convert(["logo.png", "photo.jpg", self.sample("logo.png", "more/logo.png")], "webp",
                                       output=batch.ARCHIVE, archive=kind)
                path = self.batch.archive_path
                self.assertTrue(path.endswith(f"(WebP).{kind}"), path)
                self.assertEqual({r.path for r in results}, {path})
                if kind == "zip":
                    names = zipfile.ZipFile(path).namelist()
                elif kind == "tar.gz":
                    names = tarfile.open(path).getnames()
                else:
                    names = [line[7:] for line in run("7zz", "l", "-slt", "-ba", path).splitlines() if line.startswith("Path = ")]
                self.assertEqual(sorted(names), ["logo (2).webp", "logo.webp", "photo.webp"])
                self.assertFalse([n for n in os.listdir(self.dir) if n.endswith(".webp")])

    def test_stopping(self):
        source = probe.probe(self.sample("film.mkv"))
        job = batch.Batch([source] * 3, "webm", Options(quality=BEST))
        results = job.run(lambda fraction, done: job.stop())
        self.assertIn("stopped", {r.status for r in results})
        self.assertFalse([n for n in os.listdir(self.dir) if n.startswith(".")])


class Tables(unittest.TestCase):
    def test_common_targets(self):
        common = formats.common_targets([("mov", "video"), ("flac", "audio")])
        self.assertIn("mp3", common)
        self.assertNotIn("mp4", common)
        self.assertEqual(common["mp3"], formats.QUICK)
        self.assertEqual(formats.common_targets([("mov", "video"), ("jpg", "image")]), {})
        self.assertIn("mp4", formats.common_targets([("gif", "image")]))
        self.assertNotIn("mp4", formats.common_targets([("gif", "image"), ("jpg", "image")]))

    def test_targets_are_explained(self):
        for table in formats.TARGETS.values():
            for ids in table.values():
                for target in ids:
                    self.assertTrue(formats.FORMATS[target].about and formats.FORMATS[target].good_for, target)


if __name__ == "__main__":
    unittest.main()
