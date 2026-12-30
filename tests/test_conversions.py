"""Converts files made on the spot, and looks at what came out."""

import csv
import json
import os
import re
import shutil
import struct
import subprocess
import tarfile
import tempfile
import unittest
import zipfile
from unittest import mock
from xml.etree import ElementTree

from file_converter import batch, cellformat, customshape, data, fonts, formats, info, media, office, paths, probe, routes, slides, xlsx
from file_converter.options import BEST, SMALL, Options
from file_converter.tools import Control

SAMPLES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "samples")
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
    if os.path.exists(os.path.join(SAMPLES, name)):
        return os.path.join(SAMPLES, name)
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
    elif name in OTHERS:
        make_other(name, path)
    elif name.split(".")[1] in MADE_FROM:
        make_document(name, path)
    else:
        run("magick", "-size", "120x90", "gradient:blue-orange", path)
    return path


FONTS = ["letters.ttf", "letters.otf", "letters.woff", "letters.woff2"]
MODELS = ["cube.stl", "cube.obj", "cube.glb", "cube.ply", "cube.dae", "cube.3mf", "cube.fbx"]
ARCHIVES = ["pack.zip", "pack.7z", "pack.tar", "pack.tar.gz", "pack.tar.xz", "pack.tar.zst", "pack.tar.bz2", "pack.tgz"]
DATA = ["shop.json", "shop.yaml", "shop.toml", "shop.xml"]
DRAWINGS = ["plan.dxf", "plan.emf", "plan.eps", "plan.ai", "shapes.odg", "connections.vsd", "two-pages.pub", "bars.cdr"]
OTHERS = set(FONTS + MODELS + ARCHIVES + DATA + DRAWINGS) | {"page.xps"}
SHOP = {"shop": {"open": True, "fruit": [{"name": "Mela", "price": 1.5, "tags": ["red", "sweet"]},
                                         {"name": "Però", "price": 2, "from": {"country": "Italy"}}]}}


def make_other(name, path):
    ext = formats.extension(name)
    if name in FONTS:
        if ext == "ttf":
            make_font(path)
        else:
            fonts.convert(make("letters.ttf"), path, ext)
    elif name in MODELS:
        if ext == "obj":  # a pyramid with a red material
            with open(os.path.join(HERE.name, "red.mtl"), "w") as f:
                f.write("newmtl red\nKd 1 0 0\n")
            with open(path, "w") as f:
                f.write("mtllib red.mtl\nv 0 0 0\nv 10 0 0\nv 0 10 0\nv 0 0 10\nusemtl red\nf 1 3 2\nf 1 2 4\nf 1 4 3\nf 2 3 4\n")
        else:
            run("assimp", "export", make("cube.obj"), path)
    elif name in ARCHIVES:
        folder = os.path.join(HERE.name, "pack")
        os.makedirs(os.path.join(folder, "sub"), exist_ok=True)
        for inside in ("a.txt", "sub/@b.txt", ".hidden"):
            with open(os.path.join(folder, inside), "w") as f:
                f.write(inside)
        if not os.path.lexists(os.path.join(folder, "link")):
            os.symlink("a.txt", os.path.join(folder, "link"))
        names = ["a.txt", "sub", ".hidden", "link"]
        subprocess.run(["7zz", "a", "-bso0", "-snl", path, *names] if ext == "7z" else ["bsdtar", "-a", "-cf", path, *names],
                       check=True, cwd=folder)
    elif name in DATA:
        with open(path, "w") as f:
            f.write(data.write(SHOP, ext))
    elif ext == "dxf":
        with open(path, "w") as f:
            f.write("0\nSECTION\n2\nENTITIES\n0\nLINE\n8\n0\n10\n0\n20\n0\n11\n100\n21\n50\n0\nENDSEC\n0\nEOF\n")
    elif ext == "emf":  # a blue box
        records = struct.pack("<II4I", 39, 24, 1, 0, 0xFF0000, 0) + struct.pack("<III", 37, 12, 1) + struct.pack("<II4i", 43, 24, 50, 25, 350, 175)
        end = struct.pack("<5I", 14, 20, 0, 16, 20)
        head = struct.pack("<II8i4s7I4i", 1, 88, 0, 0, 399, 199, 0, 0, 10583, 5292, b" EMF", 0x10000, 88 + len(records) + len(end), 5, 2, 0, 0, 0,
                           1920, 1080, 508, 286)
        with open(path, "wb") as f:
            f.write(head + records + end)
    elif ext == "eps":
        with open(path, "w") as f:
            f.write("%!PS-Adobe-3.0 EPSF-3.0\n%%BoundingBox: 0 0 100 50\nnewpath 10 10 moveto 90 40 lineto 5 setlinewidth stroke\nshowpage\n%%EOF\n")
    elif ext == "ai":
        shutil.copyfile(make("notes.pdf"), path)
    else:
        run("gs", "-q", "-dBATCH", "-dNOPAUSE", "-sDEVICE=xpswrite", "-o", path, make("notes.pdf"))


def make_font(path):
    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.ttGlyphPen import TTGlyphPen

    def shape(size):
        pen = TTGlyphPen(None)
        pen.moveTo((50, 0))
        pen.qCurveTo((50, size), (size, size))
        pen.lineTo((size, 0))
        pen.closePath()
        return pen.glyph()

    builder = FontBuilder(1000, isTTF=True)
    builder.setupGlyphOrder([".notdef", "A", "agrave"])
    builder.setupCharacterMap({0x41: "A", 0xE0: "agrave"})
    builder.setupGlyf({".notdef": shape(100), "A": shape(700), "agrave": shape(500)})
    builder.setupHorizontalMetrics({".notdef": (200, 50), "A": (800, 50), "agrave": (600, 50)})
    builder.setupHorizontalHeader(ascent=800, descent=-200)
    builder.setupNameTable({"familyName": "Letters", "styleName": "Regular"})
    builder.setupOS2(sTypoAscender=800, usWinAscent=800, usWinDescent=200)
    builder.setupPost()
    builder.save(path)


NOTES = """---
author: Someone
---
# Shopping list

Some **bold** text with à è ì ò ù €.

- apples
- pears

| Fruit | Price |
|-------|-------|
| Apple | 1.50  |

![A picture](picture.png)
"""
MADE_FROM = {"md", "txt", "html", "docx", "odt", "rtf", "doc", "pdf", "csv", "tsv", "ods", "xlsx", "xls", "odp", "pptx", "ppt",
             "epub", "mobi", "azw3", "fb2"}


def through_office(source, ext):
    path = os.path.join(HERE.name, os.path.basename(source).split(".")[0] + "." + ext)
    with tempfile.TemporaryDirectory() as home:
        return office.convert(source, ext, path, home, Control())


def make_document(name, path):
    stem, ext = name.split(".")
    if ext in ("md", "txt"):
        run("magick", "-size", "300x200", "gradient:blue-orange", os.path.join(HERE.name, "picture.png"))
        with open(path, "w") as f:
            f.write(NOTES if ext == "md" else "Una riga di testo: perché no?\n<b>not bold</b>\n")
    elif ext in ("csv", "tsv"):
        rows = [["Name", "Price", "When"], ["Mela", "1,50", "2026-01-31"], ["Pera, \"verde\"", "2,25", "2026-02-28"]]
        with open(path, "w", newline="") as f:
            csv.writer(f, delimiter=";" if ext == "csv" else "\t").writerows(rows)
    elif ext == "ods":  # two sheets, with a formula
        cells = "".join(f'<table:table-cell office:value-type="float" office:value="{n}"/>' for n in range(40))
        with open(path + ".fods", "w") as f:
            f.write('<?xml version="1.0" encoding="UTF-8"?><office:document '
                    'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" '
                    'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" xmlns:of="urn:oasis:names:tc:opendocument:xmlns:of:1.2" '
                    'office:version="1.3" office:mimetype="application/vnd.oasis.opendocument.spreadsheet"><office:body><office:spreadsheet>'
                    f'<table:table table:name="Wide"><table:table-row>{cells}</table:table-row></table:table>'
                    '<table:table table:name="Sums"><table:table-row><table:table-cell office:value-type="float" office:value="2"/>'
                    '<table:table-cell table:formula="of:=[.A1]*21" office:value-type="float" office:value="42"/></table:table-row></table:table>'
                    '</office:spreadsheet></office:body></office:document>')
        through_office(path + ".fods", "ods")
    elif ext == "odp":
        with open(path + ".md", "w") as f:
            f.write("# First\n\nHello\n\n# Second\n\nWorld\n")
        run("pandoc", "-t", "pptx", "-o", path + ".pptx", path + ".md")
        through_office(path + ".pptx", "odp")
    elif ext == "xlsx":
        through_office(make(f"{stem}.ods"), ext)
    elif ext == "pptx":
        through_office(make(f"{stem}.odp"), ext)
    elif ext == "ppt":
        with tempfile.TemporaryDirectory() as home:
            slides.save_ppt(make(f"{stem}.pptx"), path, home, Control())
    elif ext in ("docx", "html", "epub", "odt"):
        run("pandoc", "-s", "--embed-resources" if ext == "html" else "--standalone", "--resource-path", HERE.name, "-o", path, make("notes.md"))
    elif ext in ("rtf", "pdf"):
        through_office(make(f"{stem}.docx"), ext)
    else:
        with tempfile.TemporaryDirectory() as home, mock.patch.dict(os.environ, HOME=home, QT_QPA_PLATFORM="offscreen"):
            run("ebook-convert", make("notes.epub"), path)


VIDEOS = ["film.mkv", "phone.mov", "old.avi", "silent.mp4", "surround.mkv"]
SOUNDS = ["song.flac", "song.mp3", "song.m4a", "song.ogg", "song.opus", "song.wav", "song.wma", "song.aiff"]
IMAGES = ["photo.jpg", "logo.png", "moving.gif", "moving.webp", "scan.tiff", "print.jpg", "drawing.svg", "icon.ico",
          "a.heic", "a.avif", "a.jxl", "a.bmp", "a.tga"]


TEXTS = ["notes.docx", "notes.doc", "notes.odt", "notes.rtf", "notes.md", "notes.html", "notes.txt"]
SHEETS = ["sums.ods", "sums.xlsx", "sums.xls", "prices.csv", "prices.tsv"]
SLIDES = ["talk.odp", "talk.pptx", "talk.ppt"]
EBOOKS = ["notes.epub", "notes.mobi", "notes.azw3", "notes.fb2"]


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
                        (shutil.rmtree if os.path.isdir(result.path) else os.remove)(result.path)

    def test_videos(self):
        self.every(VIDEOS)

    def test_audio(self):
        self.every(SOUNDS)

    def test_images(self):
        self.every(IMAGES)

    def test_texts(self):
        self.every(TEXTS)

    def test_sheets(self):
        self.every(SHEETS)

    def test_slides(self):
        self.every(SLIDES)

    def test_pdfs(self):
        self.every(["notes.pdf"])

    def test_ebooks(self):
        self.every(EBOOKS)

    def test_fonts(self):
        self.every(FONTS)

    def test_models(self):
        self.every(MODELS)

    def test_archives(self):
        self.every(ARCHIVES)

    def test_data(self):
        self.every(DATA)

    def test_drawings(self):
        self.every(DRAWINGS)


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


class Documents(Case):
    def text(self, path):
        """The words in any document."""
        if path.endswith(".pdf"):
            return run("pdftotext", "-layout", path, "-")
        if path.endswith((".md", ".txt", ".csv", ".tsv")):
            with open(path) as f:
                return f.read()
        return run("pandoc", "-t", "plain", path).replace("\xa0", " ")

    def test_words_survive(self):
        for name in TEXTS[:-1] + ["notes.pdf", "notes.epub"]:
            for target in ("pdf", "docx", "odt", "md", "txt", "html", "epub"):
                if target in formats.targets_of(name.split(".")[1]):
                    with self.subTest(f"{name} to {target}"):
                        result, = self.convert(name, target)
                        self.assertEqual(result.status, "done", result.message)
                        path = result.path
                        if os.path.isdir(path):
                            self.assertEqual(sorted(os.listdir(path)), ["media", "notes.md"])
                            path = os.path.join(path, "notes.md")
                        text = self.text(path)
                        for word in ("Shopping list", "à è ì ò ù €", "pears", "1.50"):
                            self.assertIn(word, text)

    def test_pictures_beside_markdown(self):
        shutil.copyfile(make("notes.md"), os.path.join(self.dir, "a.md"))
        make("picture.png")
        shutil.copyfile(os.path.join(HERE.name, "picture.png"), os.path.join(self.dir, "picture.png"))
        for target in ("pdf", "docx"):
            result, = self.convert(os.path.join(self.dir, "a.md"), target)
            if target == "pdf":
                self.assertIn("300", run("pdfimages", "-list", result.path))
            else:
                self.assertTrue([n for n in zipfile.ZipFile(result.path).namelist() if n.startswith("word/media/")])

    def test_plain_text(self):
        made = self.one("notes.txt", "pdf")
        self.assertIn("<b>not bold</b>", self.text(made.path))
        path = os.path.join(self.dir, "old.txt")
        with open(path, "wb") as f:
            f.write("perché no".encode("cp1252"))
        self.assertIn("perché no", self.text(self.one(path, "pdf").path))

    def test_sheets_to_pdf(self):
        made = self.one("sums.xlsx", "pdf")
        self.assertEqual(made.count, 2)
        sizes = re.findall(r"size:\s+([\d.]+) x ([\d.]+)", run("pdfinfo", "-l", "2", made.path))
        self.assertEqual([float(w) > float(h) for w, h in sizes], [True, False])  # only the wide one lies on its side
        self.assertGreater(self.one("sums.xlsx", "pdf", Options(fit_columns=False)).count, 2)

    def test_csv(self):
        result, = self.convert("sums.xlsx", "csv")
        self.assertEqual(sorted(os.listdir(result.path)), ["Sums.csv", "Wide.csv"])
        self.assertEqual(os.path.basename(result.path), "sums (CSV)")
        self.assertEqual(self.text(os.path.join(result.path, "Sums.csv")).strip(), "2,42")
        made = self.one("prices.csv", "xlsx")  # with ; and quotes
        self.assertIn(b'name="prices"', zipfile.ZipFile(made.path).read("xl/workbook.xml"))
        back = self.one(made.path, "csv")
        with open(back.path) as f:
            rows = list(csv.reader(f))
        self.assertEqual([len(r) for r in rows], [3, 3, 3])
        self.assertEqual(rows[2][0], 'Pera, "verde"')

    def test_pages_to_pictures(self):
        result, = self.convert("talk.pptx", "jpg")
        self.assertEqual(sorted(os.listdir(result.path)), ["Page 1.jpg", "Page 2.jpg"])
        self.assertTrue(self.one("notes.pdf", "png").path.endswith("notes.png"))
        results = self.convert(["talk.pptx", "notes.pdf"], "jpg", output=batch.ARCHIVE)
        self.assertEqual([r.status for r in results], ["done", "done"])
        self.assertEqual(sorted(zipfile.ZipFile(self.batch.archive_path).namelist()),
                         ["notes.jpg", "talk (JPG)/Page 1.jpg", "talk (JPG)/Page 2.jpg"])

    def test_metadata_can_be_removed(self):
        self.assertIn("Someone", str(tags(self.one("notes.docx", "pdf").path, "all")))
        for target in ("pdf", "odt", "epub"):
            with self.subTest(target):
                self.assertNotIn("Someone", str(tags(self.one("notes.docx", target, Options(strip_metadata=True)).path, "all")))

    def test_problems_are_named(self):
        run("qpdf", "--encrypt", "--user-password=a", "--owner-password=b", "--bits=256", "--", make("notes.pdf"), os.path.join(self.dir, "locked.pdf")) \
            if shutil.which("qpdf") else None
        if shutil.which("qpdf"):
            self.assertIn("password", probe.probe(os.path.join(self.dir, "locked.pdf")).error)
        for ext in ("docx", "xlsx", "odt", "doc", "pdf", "epub", "mobi", "rtf"):
            path = os.path.join(self.dir, f"bad.{ext}")
            with open(path, "w") as f:
                f.write("this is something else entirely, with enough text to look like a file" * 3)
            self.assertIn("Damaged", probe.probe(path).error, ext)

    def test_scans(self):
        scan = self.one("photo.jpg", "pdf")
        self.assertFalse(scan.has_text)
        self.assertTrue(any("scans" in w for w in info.explain("docx", [scan], Options()).warnings))
        result, = self.convert(scan.path, "txt")
        self.assertIn("no text", result.message)

    def test_together_into_pdf(self):
        self.assertIn("pdf", formats.common_targets([("docx", "text"), ("jpg", "image"), ("xlsx", "sheet"), ("pdf", "pdf")]))
        results = self.convert(["notes.docx", "photo.jpg", "notes.pdf"], "pdf")
        self.assertEqual([r.status for r in results], ["done", "done", "skipped"])


class Sheets(Case):
    def test_formats_of_cells(self):
        for value, code, shown in (
            (1234.5, "General", "1234.5"), (0.1 + 0.2, "General", "0.3"), (1e20, "General", "1E+20"), (True, "General", "TRUE"),
            (1234.567, "#,##0.00", "1,234.57"), (-5, "#,##0;[Red](#,##0)", "(5)"), (0, '0;-0;"zero"', "zero"), (0.125, "0.0%", "12.5%"),
            (1234567, '0.0,,"M"', "1.2M"), (7, "000", "007"), (1234567890, "000-000-0000", "123-456-7890"), (1.5, "# ?/?", "1 1/2"),
            (12345, "0.00E+00", "1.23E+04"), (50, "[<100]0;0.0", "50"), (12, "[$€-410] #,##0.00", "€ 12.00"), (-0.001, "0.00", "0.00"),
            (46053, "dd/mm/yyyy", "31/01/2026"), (46053.5, "d-mmm-yy h:mm AM/PM", "31-Jan-26 12:00 PM"), (1.25, "[h]:mm", "30:00"),
            (46053, "mmmm d, yyyy", "January 31, 2026"), (1, "yyyy-mm-dd", "1900-01-01"), ("abc", '"x: "@', "x: abc"), ("abc", "0.00", "abc"),
        ):
            with self.subTest(f"{value} as {code}"):
                self.assertEqual(cellformat.show(value, code), shown)

    def test_only_sure_things_become_numbers(self):
        path = os.path.join(self.dir, "odd.csv")
        with open(path, "w") as f:
            f.write("a;b\n007;1,50\n12345678901234567890;=1+1\n3.10;2026-01-31\n-4;+39 02\n")
        sheet, = xlsx.Book(self.one(path, "xlsx").path).sheets
        self.assertEqual([[c.value for c in row.values()] for row in sheet.rows.values()],
                         [["a", "b"], ["007", "1,50"], ["12345678901234567890", "=1+1"], [3.1, 46053], [-4, "+39 02"]])
        with open(self.one(os.path.join(self.dir, "odd.xlsx"), "csv").path) as f:
            self.assertEqual(f.read(), 'a,b\n007,"1,50"\n12345678901234567890,=1+1\n3.10,2026-01-31\n-4,+39 02\n')

    def test_formulas_without_results(self):
        book, new = make("sums.xlsx"), os.path.join(self.dir, "script.xlsx")
        with zipfile.ZipFile(book) as old, zipfile.ZipFile(new, "w") as made:  # as programs write them
            for name in old.namelist():
                made.writestr(name, re.sub(rb"(</f>)<v>[^<]*</v>", rb"\1", old.read(name)))
        self.assertTrue(office.uncalculated(new))
        result, = self.convert(new, "csv")
        with open(os.path.join(result.path, "Sums.csv")) as f:
            self.assertEqual(f.read(), "2,42\n")

    def test_web_pages(self):
        with open(self.one("sums.xls", "html").path) as f:
            page = f.read()
        self.assertIn(">42</td>", page)
        self.assertIn('<h2 id="sheet2">Sums</h2>', page)
        path = os.path.join(self.dir, "export.xls")  # and the other way around: many programs save these as Excel
        with open(path, "w") as f:
            f.write("<html><body><table><tr><th colspan=2>Però</th><td>3</td></tr><tr><td>x<br>y<td>4.5</table></body></html>")
        sheet, = xlsx.Book(self.one(path, "xlsx").path).sheets
        self.assertEqual([[c.value for c in row.values()] for row in sheet.rows.values()], [["Però", 3], ["x\ny", 4.5]])

    def test_same_table_with_other_signs(self):
        with open(self.one("prices.csv", "tsv").path) as f:
            self.assertEqual(f.read(), 'Name\tPrice\tWhen\nMela\t1,50\t2026-01-31\n"Pera, ""verde"""\t2,25\t2026-02-28\n')


class Slides(Case):
    def test_old_format(self):
        made = self.one("talk.pptx", "ppt")
        with open(made.path, "rb") as f:
            data = f.read()
        self.assertTrue(data.startswith(probe.OLE))
        self.assertIn("Hello".encode("utf-16-le") if b"Hello" not in data else b"Hello", data)
        words = run("pdftotext", self.one(made.path, "pdf").path, "-").split()
        self.assertEqual(sorted(words), ["First", "Hello", "Second", "World"])


class Drawings(Case):
    def test_visio_publisher_and_corel(self):
        self.assertIn("Dynamic to Static", run("pdftotext", self.one("connections.vsd", "pdf").path, "-"))
        self.assertEqual(self.one("two-pages.pub", "pdf").count, 2)
        colors = run("magick", self.one("bars.cdr", "png").path, "-format", "%k", "info:")
        self.assertGreater(int(colors), 4)

    def test_ready_made_shapes(self):
        made = self.one("shapes.odg", "pdf")
        self.assertGreaterEqual(run("pdftotext", made.path, "-").count("Shape"), 8)  # one is narrow

    def test_metafiles(self):
        made = self.one("plan.emf", "pdf")
        width, height = map(float, re.search(r"size:\s+([\d.]+) x ([\d.]+)", run("pdfinfo", made.path)).groups())
        self.assertAlmostEqual(width / height, 2, 1)
        made = self.one("plan.emf", "png")
        places = f"%[hex:p{{{made.width // 2},{made.height // 2}}}] %[hex:p{{2,2}}]"
        self.assertEqual(run("magick", made.path, "-depth", "8", "-format", places, "info:"), "0000FE FFFFFF")  # a hair off, from the PDF

    def test_into_opendocument(self):
        for name in ("plan.dxf", "plan.emf", "connections.vsd"):
            with self.subTest(name):
                made = self.one(name, "odg")
                self.assertIn(b"draw:path", zipfile.ZipFile(made.path).read("content.xml"))
                self.assertEqual(self.one(made.path, "pdf").count, 1)

    def test_outlines(self):
        self.assertEqual(paths.text(paths.parse("M1 1h2v2l-2 0z")), "M1 1 L3 1 L3 3 L1 3 Z")
        self.assertEqual(paths.text(paths.parse("L5 5L6 6")), "M5 5 L6 6")
        self.assertEqual([round(v) for v in paths.bounds(paths.parse("M0 5A5 5 0 0110 5A5 5 0 010 5Z"))], [0, 0, 10, 10])
        item = ElementTree.fromstring('<a xmlns:d="d" d:modifiers="25000" d:enhanced-path="M 0 0 L ?f1 $0"><d:equation d:name="f1" '
                                      'd:formula="if(1-2,5,max(logwidth/4,3)*2)"/></a>')
        self.assertEqual(customshape.Geometry(item, 10, 10).value("?f1"), 500)


class Others(Case):
    def test_fonts_keep_their_shapes(self):
        from fontTools.pens.boundsPen import BoundsPen
        from fontTools.ttLib import TTFont

        for name, target in (("letters.ttf", "otf"), ("letters.otf", "ttf"), ("letters.woff2", "otf"), ("letters.ttf", "woff2")):
            with self.subTest(name + " to " + target):
                made = self.one(name, target)
                font = TTFont(made.path)
                self.assertEqual(font.getBestCmap(), {0x41: "A", 0xE0: "agrave"})
                self.assertEqual(font["hmtx"]["A"][0], 800)
                pen = BoundsPen(font.getGlyphSet())
                font.getGlyphSet()["A"].draw(pen)
                self.assertEqual([round(n) for n in pen.bounds], [50, 0, 700, 700])
                self.assertIn("Letters", made.details)

    def test_archives_keep_what_is_inside(self):
        for name, target in (("pack.zip", "7z"), ("pack.7z", "tar.zst"), ("pack.tar.gz", "zip"), ("pack.tgz", "tar.xz")):
            with self.subTest(name + " to " + target):
                made = self.one(name, target)
                self.assertTrue(made.name.endswith(f".{target}") and made.name.startswith("pack"), made.name)
                folder = os.path.join(self.dir, "out-" + target)
                os.mkdir(folder)
                run("bsdtar", "-xf", made.path, "-C", folder)
                self.assertEqual(sorted(os.listdir(folder)), [".hidden", "a.txt", "link", "sub"])
                self.assertEqual(os.readlink(os.path.join(folder, "link")), "a.txt")
                self.assertEqual(os.listdir(os.path.join(folder, "sub")), ["@b.txt"])

    def test_locked_archives(self):
        for ext, command in (("zip", ["7zz", "a", "-bso0", "-psecret"]), ("7z", ["7zz", "a", "-bso0", "-psecret"]),
                             ("hidden.7z", ["7zz", "a", "-bso0", "-psecret", "-mhe=on"])):
            path = os.path.join(self.dir, f"locked.{ext}")
            run(*command, path, make("notes.md"))
            result, = self.convert(path, "tar.gz")
            self.assertIn("password", result.message, ext)

    def test_data_survives(self):
        for name in ("shop.json", "shop.yaml", "shop.toml"):
            for target in ("json", "yaml", "toml"):
                if target not in name:
                    made = self.one(name, target)
                    with open(made.path) as f:
                        self.assertEqual(data.read(f.read(), target), SHOP, f"{name} to {target}")
        made = self.one("shop.json", "xml")
        with open(made.path) as f:
            back = data.read(f.read(), "xml")
        self.assertEqual(back["shop"]["fruit"][1], {"name": "Però", "price": "2", "from": {"country": "Italy"}})

    def test_data_and_tables(self):
        with open(self.one("shop.toml", "csv").path) as f:
            rows = list(csv.DictReader(f))
        self.assertEqual([r["name"] for r in rows if r.get("name")], [] if "open" in rows[0] else ["Mela", "Però"])
        path = os.path.join(self.dir, "list.json")
        with open(path, "w") as f:
            json.dump([{"a": 1, "b": {"c": "x,y"}}, {"a": None, "d": [1, 2]}], f)
        with open(self.one(path, "csv").path) as f:
            self.assertEqual(f.read(), 'a,b.c,d\n1,"x,y",\n,,"[1, 2]"\n')
        with open(self.one("prices.csv", "json").path) as f:
            self.assertEqual(json.load(f)[1], {"Name": 'Pera, "verde"', "Price": "2,25", "When": "2026-02-28"})

    def test_broken_data_says_where(self):
        path = os.path.join(self.dir, "bad.json")
        with open(path, "w") as f:
            f.write('{"a": 1,}')
        self.assertRegex(probe.probe(path).error, "Not valid JSON.*line 1")

    def test_models(self):
        self.assertTrue(self.one("cube.obj", "stl").path.endswith("cube.stl"))
        shutil.copyfile(make("cube.obj"), os.path.join(self.dir, "cube.obj"))
        shutil.copyfile(os.path.join(HERE.name, "red.mtl"), os.path.join(self.dir, "red.mtl"))
        made = self.one(os.path.join(self.dir, "cube.obj"), "glb")
        with open(made.path, "rb") as f:
            self.assertIn(b'"name":"red"', f.read())  # found the file with the colors beside it

    def test_drawings(self):
        made = self.one("plan.eps", "pdf")
        self.assertIn("100 x 50", run("pdfinfo", made.path))
        self.assertEqual(self.one("page.xps", "pdf").count, 1)
        self.assertNotIn("rtf", formats.targets_of("xps"))

    def test_photoshop(self):
        made = self.one("logo.png", "psd")
        self.assertEqual((made.width, made.transparent), (300, True))
        self.assertTrue(self.one(made.path, "png").transparent)


class Combining(Case):
    def test_one_document(self):
        names = ["photo.jpg", "logo.png", "scan.tiff"]
        for target in ("pdf", "docx", "odt"):
            for page in ("a4", "picture"):
                with self.subTest(target + page):
                    results = self.convert(names, "jpg", Options(combine=target, page=page))
                    self.assertEqual([r.status for r in results], ["done"] * 3, results[0].message)
                    path, = {r.path for r in results}
                    self.assertTrue(os.path.basename(path).startswith("photo"))
                    pdf = path if target == "pdf" else self.one(path, "pdf").path
                    found = run("pdfinfo", "-l", "9", pdf)
                    self.assertIn("Pages:           5", found)
                    sizes = re.findall(r"size:\s+([\d.]+) x ([\d.]+)", found)
                    if page == "a4":
                        self.assertEqual({tuple(sorted(round(float(n) / 10) for n in s)) for s in sizes}, {(60, 84)})
                        self.assertGreater(float(sizes[1][0]), float(sizes[1][1]))  # the wide logo lies on its side
                    else:
                        self.assertGreater(len(set(sizes)), 2)
                    os.remove(path)

    def test_all_or_nothing(self):
        bad = os.path.join(self.dir, "bad.png")
        with open(bad, "w") as f:
            f.write("nothing")
        with mock.patch.object(batch.Gio.File, "new_for_path") as trash:
            results = self.convert(["logo.png", bad], "jpg", Options(combine="pdf"), output=batch.REPLACE)
            trash.assert_not_called()
        self.assertEqual([r.status for r in results], ["failed", "failed"])
        self.assertIn("bad.png", results[0].message)


class Reading(Case):
    """OCR"""

    def picture(self, name, text, *options):
        path = os.path.join(self.dir, name)
        with open(os.environ["FILE_CONVERTER_FONTS"]) as f:
            folder = re.search(r"<dir>(.*liberation.*)</dir>", f.read())[1]
        font = next(os.path.join(top, n) for top, _, names in os.walk(folder) for n in names if n == "LiberationSans-Regular.ttf")
        run("magick", "-background", "white", "-fill", "black", "-font", font, "-pointsize", "48", *options, f"label:{text}",
            "-bordercolor", "white", "-border", "60", path)
        return path

    def test_pictures(self):
        path = self.picture("page.png", "Perché la città è bella\\nHello world 1234")
        result, = self.convert(path, "txt", Options(language="ita+eng"), ocr=True)
        self.assertEqual(result.status, "done", result.message)
        with open(result.path) as f:
            text = f.read()
        self.assertIn("Perché la città è bella", text)
        self.assertIn("Hello world 1234", text)
        self.assertTrue(result.path.endswith("page.txt"))

    def test_scanned_pdf(self):
        scan = self.one(self.picture("scan.jpg", "Hello world 1234"), "pdf")
        self.assertFalse(scan.has_text)
        result, = self.convert(scan.path, "pdf", Options(language="eng"), ocr=True)
        self.assertEqual(result.status, "done", result.message)
        self.assertTrue(result.path.endswith("scan (searchable).pdf"))
        self.assertIn("Hello world 1234", run("pdftotext", result.path, "-"))

    def test_text_that_is_there_is_kept(self):
        result, = self.convert("notes.pdf", "txt", ocr=True)
        with open(result.path) as f:
            self.assertIn("Shopping list", f.read())

    def test_nothing_to_read(self):
        result, = self.convert("a.bmp", "txt", ocr=True)
        self.assertEqual((result.status, result.message), ("failed", "No text was found."))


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


class Tables(Case):
    def test_common_targets(self):
        common = formats.common_targets([("mov", "video"), ("flac", "audio")])
        self.assertIn("mp3", common)
        self.assertNotIn("mp4", common)
        self.assertEqual(common["mp3"], formats.QUICK)
        self.assertEqual(formats.common_targets([("mov", "video"), ("jpg", "image")]), {})
        self.assertNotIn("docx", formats.common_targets([("docx", "text")]))
        self.assertIn("mp4", formats.common_targets([("gif", "image")]))
        self.assertNotIn("mp4", formats.common_targets([("gif", "image"), ("jpg", "image")]))

    def test_without_onlyoffice(self):
        with mock.patch.object(routes, "installed", lambda tool: tool != routes.OFFICE):
            self.assertEqual(sorted(formats.targets_of("docx")), ["epub", "html", "md", "txt"])
            self.assertIn("pdf", formats.targets_of("vsd"))
            self.assertEqual(formats.targets_of("ppt"), {})
            self.assertEqual(self.one("plan.emf", "pdf").count, 1)

    def test_targets_are_explained(self):
        for table in formats.TARGETS.values():
            for ids in table.values():
                for target in ids:
                    self.assertTrue(formats.FORMATS[target].about and formats.FORMATS[target].good_for, target)


if __name__ == "__main__":
    unittest.main()
