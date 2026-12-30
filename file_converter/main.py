"""file-converter [--files-from-stdin] [--quick FORMAT | --ocr] [FILE…]"""

import argparse
import os
import sys

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gio, GLib  # noqa: E402

from . import APP_ID, __version__, files, formats  # noqa: E402


class Application(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)

    def do_startup(self):
        Adw.Application.do_startup(self)
        from .window import load_css

        load_css()
        for name, callback, accels in (
            ("about", self._about, []),
            ("new-window", lambda *_: self._window([]), ["<Control>n"]),
            ("quit", lambda *_: self._quit(), ["<Control>q"]),
        ):
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", callback)
            self.add_action(action)
            self.set_accels_for_action(f"app.{name}", accels)
        self.set_accels_for_action("win.add", ["<Control>o"])
        self.set_accels_for_action("window.close", ["<Control>w"])

    def do_command_line(self, command_line):
        # main() made the paths absolute and left only them, after --ocr.
        paths = command_line.get_arguments()[1:]
        if paths[:1] == ["--ocr"]:
            from .ocrwindow import OcrWindow

            OcrWindow(self, paths[1:]).present()
        else:
            self._window(paths)
        return 0

    def do_activate(self):
        self._window([])

    def _window(self, paths):
        from .window import Window

        window = Window(self)
        if paths:
            window.add_paths(paths)
        window.present()

    def _quit(self):
        for window in self.get_windows():
            window.close()  # asks first while converting

    def _about(self, *_):
        Adw.AboutDialog(
            application_name="File Converter", application_icon=APP_ID, version=__version__,
            developer_name="KaleniG", website="https://github.com/KaleniG/file-converter",
            issue_url="https://github.com/KaleniG/file-converter/issues",
            comments="The converting is done by FFmpeg, ImageMagick, librsvg, img2pdf, VTracer, ONLYOFFICE, Pandoc, "
                     "WeasyPrint, Poppler, pdf2docx, Calibre, OCRmyPDF, Tesseract, Ghostscript, LibreDWG, ezdxf, libvisio, "
                     "libcdr, libmspub, libgxps, Apache POI, fontTools, Assimp, libarchive and 7-Zip.",
        ).present(self.get_active_window())


def main():
    parser = argparse.ArgumentParser(prog="file-converter", description="Converts files.")
    parser.add_argument("files", nargs="*", metavar="FILE")
    parser.add_argument("--files-from-stdin", action="store_true",
                        help="also read files from the standard input, separated by NUL characters")
    parser.add_argument("--quick", metavar="FORMAT", choices=[t for f in formats.TARGETS.values() for ids in f.values() for t in ids],
                        help="convert to this format right away, without a window")
    parser.add_argument("--ocr", action="store_true", help="read the text in pictures and scanned PDFs")
    options = parser.parse_args()
    paths = [os.path.abspath(p) for p in options.files]
    if options.files_from_stdin:
        paths += [os.path.abspath(os.fsdecode(p)) for p in sys.stdin.buffer.read().split(b"\0") if p]

    GLib.set_application_name("File Converter")
    GLib.set_prgname(APP_ID)
    if options.quick:
        from .quick import Quick

        Quick(options.quick, files.collect(paths)).run([sys.argv[0]])
        return
    app = Application()
    sys.exit(app.run([sys.argv[0], *(["--ocr"] if options.ocr else []), *paths]))
