"""Extract Text: reads pictures and scanned PDFs into text or searchable PDFs."""

import os
import threading
from concurrent.futures import ThreadPoolExecutor

from gi.repository import Adw, Gio, GLib, Gtk

from . import batch, files, info, ocr, probe, settings
from .notify import notify
from .options import Options
from .widgets import change_line, escape, failure_list, files_label


KINDS = [("txt", "Text File", "Only the words, to edit or copy"),
         ("pdf", "Searchable PDF", "Looks the same, with text to select and search")]


class OcrWindow(Adw.ApplicationWindow):
    def __init__(self, app, paths):
        super().__init__(application=app, title="Extract Text", default_width=480, default_height=560,
                         width_request=340, height_request=360)
        self.batch = None
        self.sources: list[probe.Source] = []
        self.results: list[batch.Result] = []
        self.settings = settings.load()
        remembered = self.settings.get("ocr", {})

        self.files_row = Adw.ActionRow(title="Reading…")
        self.kind_rows = {}
        group = None
        kinds = Adw.PreferencesGroup(title="Make A")
        for kind, title, subtitle in KINDS:
            check = Gtk.CheckButton(valign=Gtk.Align.CENTER, group=group, active=remembered.get("kind", "txt") == kind)
            group = group or check
            row = Adw.ActionRow(title=title, subtitle=subtitle, activatable_widget=check)
            row.add_prefix(check)
            kinds.add(row)
            self.kind_rows[kind] = check
        self.language_row = Adw.ComboRow(title="Language of the Text", model=Gtk.StringList.new([n for _, n in ocr.LANGUAGES]))
        codes = [code for code, _ in ocr.LANGUAGES]
        self.language_row.set_selected(codes.index(remembered.get("language")) if remembered.get("language") in codes else 2)
        kinds_and_language = Adw.PreferencesGroup()
        kinds_and_language.add(self.language_row)
        first = Adw.PreferencesGroup()
        first.add(self.files_row)
        note = change_line(info.WARNING, "Letters can be read wrongly, above all in blurry photos and handwriting. Check the result")

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18, margin_top=12, margin_bottom=18, margin_start=12, margin_end=12)
        for child in (first, kinds, kinds_and_language, note):
            box.append(child)
        self.start_button = Gtk.Button(label="Extract Text", css_classes=["pill", "suggested-action"], halign=Gtk.Align.CENTER,
                                       margin_top=10, margin_bottom=10, sensitive=False)
        self.start_button.connect("clicked", lambda *_: self._start())

        self.bar = Gtk.ProgressBar(show_text=True)
        stop = Gtk.Button(label="Stop", halign=Gtk.Align.CENTER, css_classes=["pill"])
        stop.connect("clicked", lambda *_: self.batch and self.batch.stop())
        working = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=24)
        working.append(self.bar)
        working.append(stop)

        self.done_page = Adw.StatusPage()
        self.done_list = Adw.Bin()
        self.open_button = Gtk.Button(label="Open", css_classes=["pill", "suggested-action"])
        self.open_button.connect("clicked", lambda *_: self._open())
        self.show_button = Gtk.Button(label="Show in Files", css_classes=["pill"])
        self.show_button.connect("clicked", lambda *_: show_in_files(self._made()))
        buttons = Gtk.Box(spacing=12, halign=Gtk.Align.CENTER)
        buttons.append(self.open_button)
        buttons.append(self.show_button)
        done = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=24)
        done.append(self.done_list)
        done.append(buttons)
        self.done_page.set_child(done)

        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.stack.add_named(Gtk.ScrolledWindow(child=Adw.Clamp(child=box, maximum_size=480), hscrollbar_policy=Gtk.PolicyType.NEVER), "setup")
        self.stack.add_named(Adw.StatusPage(title="Reading the Text", child=Adw.Clamp(child=working, maximum_size=360)), "progress")
        self.stack.add_named(self.done_page, "done")
        self.toolbar = Adw.ToolbarView(content=self.stack)
        self.toolbar.add_top_bar(Adw.HeaderBar())
        self.toolbar.add_bottom_bar(self.start_button)
        self.set_content(self.toolbar)
        self.connect("close-request", self._closing)
        threading.Thread(target=self._read, args=(paths,), daemon=True).start()

    def _read(self, paths):
        found = [p for p in files.collect(paths)]
        with ThreadPoolExecutor(4) as pool:
            sources = [s for s in pool.map(probe.probe, found) if s.format in ocr.READABLE]
        GLib.idle_add(self._have, sources)

    def _have(self, sources):
        self.sources = sources
        if not sources:
            self.files_row.set_title("No pictures or PDFs")
        elif len(sources) == 1:
            self.files_row.set_title(escape(GLib.filename_display_name(sources[0].name)))
            self.files_row.set_subtitle(escape(sources[0].describe()))
        else:
            self.files_row.set_title(files_label(len(sources)))
            self.files_row.set_subtitle(escape(", ".join(GLib.filename_display_name(s.name) for s in sources[:4])
                                               + ("…" if len(sources) > 4 else "")))
        self.start_button.set_sensitive(any(not s.error for s in sources))

    def _start(self):
        kind = next(k for k, check in self.kind_rows.items() if check.get_active())
        language = ocr.LANGUAGES[self.language_row.get_selected()][0]
        self.settings = settings.load()
        self.settings["ocr"] = {"kind": kind, "language": language}
        settings.save(self.settings)
        self.batch = batch.Batch(self.sources, kind, Options(language=language), ocr=True)
        self.toolbar.set_reveal_bottom_bars(False)
        self._progress(0, 0)
        self.stack.set_visible_child_name("progress")
        work = self.batch
        threading.Thread(target=lambda: GLib.idle_add(
            self._finished, work.run(lambda fraction, done: GLib.idle_add(self._progress, fraction, done))), daemon=True).start()

    def _progress(self, fraction, done):
        self.bar.set_fraction(fraction)
        total = len(self.sources)
        self.bar.set_text(f"{done} of {files_label(total)}" if total > 1 else f"{fraction:.0%}")

    def _made(self) -> list[str]:
        return [r.path for r in self.results if r.status == "done"]

    def _finished(self, results):
        self.batch, self.results = None, results
        failed, made = [r for r in results if r.status == "failed"], self._made()
        if failed:
            title = f"No text from {files_label(len(failed))}"
            text = f"{files_label(len(made))} done." if made else ""
        elif len(made) < len(results):
            title, text = "Stopped", f"{len(made)} of {files_label(len(results))} done."
        else:
            title = "Text extracted"
            text = os.path.basename(made[0]) if len(made) == 1 else files_label(len(made))
        self.done_page.set_title(title)
        self.done_page.set_description(escape(text))
        self.done_page.set_icon_name("dialog-warning-symbolic" if failed else "object-select-symbolic")
        self.done_list.set_child(failure_list(failed) if failed else None)
        self.open_button.set_visible(len(made) == 1)
        self.show_button.set_visible(bool(made))
        self.stack.set_visible_child_name("done")
        if not self.is_active():
            notify(title, text)

    def _open(self):
        Gtk.FileLauncher.new(Gio.File.new_for_path(self._made()[0])).launch(self, None, None)

    def _closing(self, _window):
        if self.batch:
            self.batch.stop()
        return False


def show_in_files(paths: list[str]):
    uris = [Gio.File.new_for_path(p).get_uri() for p in dict.fromkeys(paths)][:100]
    Gio.bus_get_sync(Gio.BusType.SESSION).call(
        "org.freedesktop.FileManager1", "/org/freedesktop/FileManager1", "org.freedesktop.FileManager1", "ShowItems",
        GLib.Variant("(ass)", (uris, "")), None, Gio.DBusCallFlags.NONE, -1, None, None)
