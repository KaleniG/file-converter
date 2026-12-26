"""The window: files, what to convert them to, and what happens to them."""

import os
import threading
from concurrent.futures import ThreadPoolExecutor

from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from . import batch, combine, documents, files, formats, info, media, probe, routes, settings, tools
from .formats import AUDIO, DOCUMENTS, DATA, DRAWING, EBOOK, FONT, FORMATS, IMAGE, MODEL, MORE, PACKED, PDF, SHEET, SLIDES, TEXT, VIDEO
from .notify import notify
from .options import BALANCED, BEST, CODEC_CHOICES, SMALL, Options
from .quick import outcome
from .widgets import change_line, escape, failure_list, family_label, files_label, info_box, wrapped

SHOWN_FILES = 4
QUALITIES = [(SMALL, "Smaller File"), (BALANCED, "Balanced"), (BEST, "Best Quality")]
OUTPUTS = [(batch.NEW, "New File"), (batch.REPLACE, "Replace"), (batch.ARCHIVE, "Archive")]
RESOLUTIONS = [None, 2160, 1440, 1080, 720, 480, 360]
RATES = [None, 60, 30, 25, 24, 15]
BITRATES = [None, 320, 256, 192, 160, 128, 96, 64]
IMAGE_SIZES = [None, 3840, 2560, 1920, 1280, 800, 400]
BACKGROUNDS = ["white", "black"]


def load_css():
    provider = Gtk.CssProvider()
    provider.load_from_path(os.path.join(os.path.dirname(__file__), "style.css"))
    Gtk.StyleContext.add_provider_for_display(
        Gdk.Display.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)


class Window(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="File Converter", default_width=640, default_height=780,
                         width_request=360, height_request=420)
        self.sources: list[probe.Source] = []
        self.group: str | None = None  # the family to convert, None for all files
        self.target: str | None = None
        self.buttons: dict[str, Gtk.ToggleButton] = {}
        self.show_all_files = False
        self.folder: str | None = None
        self.batch: batch.Batch | None = None
        self.reading = 0
        self.was_combining = False
        self.updating = False
        self.settings = settings.load()
        self.pool = ThreadPoolExecutor(4)

        self._build()
        action = Gio.SimpleAction.new("add", None)
        action.connect("activate", lambda *_: self._choose_files())
        self.add_action(action)
        drop = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        drop.connect("drop", self._dropped)
        drop.connect("enter", lambda *_: self.add_css_class("dropping") or Gdk.DragAction.COPY)
        drop.connect("leave", lambda *_: self.remove_css_class("dropping"))
        self.add_controller(drop)
        self.connect("close-request", self._closing)
        # Trying the graphics card takes a moment.
        threading.Thread(target=lambda: tools.has_nvenc() and GLib.idle_add(self._refresh), daemon=True).start()

    # ── Layout ────────────────────────────────────────────────────────────
    def _build(self):
        header = Adw.HeaderBar()
        self.add_button = Gtk.Button(icon_name="list-add-symbolic", tooltip_text="Add Files", action_name="win.add")
        header.pack_start(self.add_button)
        menu = Gio.Menu()
        menu.append("New Window", "app.new-window")
        menu.append("About File Converter", "app.about")
        header.pack_end(Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu, primary=True,
                                       tooltip_text="Main Menu"))

        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.stack.add_named(self._build_empty(), "empty")
        self.stack.add_named(self._build_setup(), "setup")
        self.stack.add_named(self._build_progress(), "progress")
        self.stack.add_named(self._build_done(), "done")

        self.convert_button = Gtk.Button(label="Convert", css_classes=["suggested-action", "pill"],
                                         valign=Gtk.Align.CENTER)
        self.convert_button.connect("clicked", lambda *_: self._ask_and_start())
        self.toolbar = Adw.ToolbarView(content=self.stack)
        self.toolbar.add_top_bar(header)
        # What comes out is always in view, beside the button that makes it.
        bar = Gtk.Box(spacing=18, margin_top=12, margin_bottom=12, margin_start=12, margin_end=12)
        self.result_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True, valign=Gtk.Align.CENTER)
        bar.append(self.result_box)
        bar.append(self.convert_button)
        self.toolbar.add_bottom_bar(Adw.Clamp(child=bar, maximum_size=620, tightening_threshold=480))
        self.toolbar.set_bottom_bar_style(Adw.ToolbarStyle.RAISED_BORDER)
        self.toolbar.set_reveal_bottom_bars(False)
        self.set_content(self.toolbar)

    def _build_empty(self):
        page = Adw.StatusPage(icon_name="io.github.kalenig.FileConverter-symbolic", title="Convert Files",
                              description="Drop videos, audio, images, documents or other files here", css_classes=["drop-hint"])
        page.set_child(Gtk.Button(label="Choose Files…", action_name="win.add", halign=Gtk.Align.CENTER,
                                  css_classes=["pill", "suggested-action"]))
        return page

    def _build_setup(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=24,
                      margin_top=18, margin_bottom=24, margin_start=12, margin_end=12)

        self.family_toggles = Adw.ToggleGroup(halign=Gtk.Align.CENTER, visible=False)
        self.family_toggles.connect("notify::active-name", self._family_chosen)
        box.append(self.family_toggles)

        self.files_group = Adw.PreferencesGroup()
        self.files_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["boxed-list"])
        self.files_group.add(self.files_list)
        box.append(self.files_group)

        self.targets_group = Adw.PreferencesGroup(title="Convert To")
        inside = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.targets_box = Adw.WrapBox(child_spacing=8, line_spacing=8)
        inside.append(self.targets_box)
        self.more_button = Gtk.ToggleButton(halign=Gtk.Align.START, css_classes=["flat"])
        self.more_button.set_child(Adw.ButtonContent(icon_name="pan-end-symbolic", label="More Formats"))
        self.more_targets_box = Adw.WrapBox(child_spacing=8, line_spacing=8)
        self.more_revealer = Gtk.Revealer(child=self.more_targets_box)
        self.more_button.connect("toggled", self._more_toggled)
        inside.append(self.more_button)
        inside.append(self.more_revealer)
        self.notes_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, css_classes=["card", "notes"])
        inside.append(self.notes_box)
        self.targets_group.add(inside)
        box.append(self.targets_group)

        self.nothing = Adw.PreferencesGroup(visible=False)
        self.nothing.add(wrapped("These files have no format in common to convert to. Choose one kind of file above, "
                                 "or remove some.", "dim-label"))
        box.append(self.nothing)

        self.settings_group = Adw.PreferencesGroup()
        self.quality_row, self.quality = self._toggle_row("Quality", QUALITIES)
        self.output_row, self.output = self._toggle_row("Output", OUTPUTS)
        self.archive_row = self._combo_row("Archive Format", list(batch.ARCHIVES.values()))
        self.folder_row = Adw.ActionRow(title="Save In")
        self.folder_reset = Gtk.Button(icon_name="edit-undo-symbolic", valign=Gtk.Align.CENTER, css_classes=["flat"],
                                       tooltip_text="Beside the Originals")
        self.folder_reset.connect("clicked", lambda *_: self._set_folder(None))
        choose = Gtk.Button(label="Choose…", valign=Gtk.Align.CENTER)
        choose.connect("clicked", lambda *_: self._choose_folder())
        self.folder_row.add_suffix(self.folder_reset)
        self.folder_row.add_suffix(choose)
        for row in (self.quality_row, self.output_row, self.archive_row, self.folder_row):
            self.settings_group.add(row)

        self.more_row = Adw.ExpanderRow(title="More Options")
        self.codec_row = self._combo_row("Video Compression", [])
        self.resolution_row = self._combo_row("Resolution", ["Same as the original"] + [f"{r}p" for r in RESOLUTIONS[1:]])
        self.fps_row = self._combo_row("Frames per Second", ["Same as the original"] + [str(r) for r in RATES[1:]])
        self.bitrate_row = self._combo_row("Sound Bitrate", ["Automatic"] + [f"{b} kbit/s" for b in BITRATES[1:]])
        self.size_row = self._combo_row("Longest Side", ["Same as the original"] + [f"{s} pixels" for s in IMAGE_SIZES[1:]])
        self.combine_row = self._switch_row("Combine Into One Document", "A page for each image. Drag the files above into order")
        self.document_row = self._combo_row("Kind of Document", [
            label for ext, label in combine.DOCUMENTS if ext == "pdf" or routes.installed(routes.OFFICE)])
        self.page_row = self._combo_row("Page Size", ["A4", "Same as the picture"])
        self.background_row = self._combo_row("Behind See-Through Areas", ["White", "Black"])
        self.fit_row = self._switch_row("Fit Columns on the Page", "Shrinks wide sheets, so no columns end up on other pages")
        self.fit_row.set_active(True)
        self.gpu_row = self._switch_row("Use the Graphics Card", "Much faster, but the file is larger")
        self.recompress_row = self._switch_row("Also Compress Files Already in This Format", "Otherwise they are skipped")
        self.strip_row = self._switch_row("Remove Metadata", "Such as location, camera, author, dates and cover art")
        for row in (self.combine_row, self.document_row, self.page_row, self.codec_row, self.resolution_row, self.fps_row, self.bitrate_row, self.size_row,
                    self.background_row, self.fit_row, self.gpu_row, self.recompress_row, self.strip_row):
            self.more_row.add_row(row)
        self.settings_group.add(self.more_row)
        box.append(self.settings_group)

        return Gtk.ScrolledWindow(child=Adw.Clamp(child=box, maximum_size=620, tightening_threshold=480),
                                  hscrollbar_policy=Gtk.PolicyType.NEVER, css_classes=["drop-hint"])

    def _build_progress(self):
        page = Adw.StatusPage(title="Converting")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=24)
        self.progress_bar = Gtk.ProgressBar(show_text=True)
        box.append(Adw.Clamp(child=self.progress_bar, maximum_size=400))
        stop = Gtk.Button(label="Stop", halign=Gtk.Align.CENTER, css_classes=["pill"])
        stop.connect("clicked", lambda *_: self.batch and self.batch.stop())
        box.append(stop)
        page.set_child(box)
        self.progress_page = page
        return page

    def _build_done(self):
        self.done_page = Adw.StatusPage()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=24)
        self.done_list = Adw.Clamp(maximum_size=480)
        box.append(self.done_list)
        buttons = Gtk.Box(spacing=12, halign=Gtk.Align.CENTER)
        self.show_button = Gtk.Button(label="Show in Files", css_classes=["pill", "suggested-action"])
        self.show_button.connect("clicked", lambda *_: self._show_results())
        again = Gtk.Button(label="Convert More", css_classes=["pill"])
        again.connect("clicked", lambda *_: self._start_over())
        buttons.append(self.show_button)
        buttons.append(again)
        box.append(buttons)
        self.done_page.set_child(box)
        return self.done_page

    def _toggle_row(self, title, choices):
        group = Adw.ToggleGroup(valign=Gtk.Align.CENTER)
        for name, label in choices:
            group.add(Adw.Toggle(name=name, label=label))
        group.connect("notify::active-name", lambda *_: self._changed())
        row = Adw.ActionRow(title=title)
        row.add_suffix(group)
        return row, group

    def _combo_row(self, title, choices):
        row = Adw.ComboRow(title=title, model=Gtk.StringList.new(choices))
        row.connect("notify::selected", lambda *_: self._changed())
        return row

    def _switch_row(self, title, subtitle):
        row = Adw.SwitchRow(title=title, subtitle=subtitle)
        row.connect("notify::active", lambda *_: self._changed())
        return row

    # ── Files ─────────────────────────────────────────────────────────────
    def _choose_files(self):
        if self.batch:
            return
        dialog = Gtk.FileDialog(title="Choose Files")
        listing = Gio.ListStore.new(Gtk.FileFilter)
        for name, families in (("All supported files", None), ("Videos", {VIDEO}), ("Audio", {AUDIO}), ("Images", {IMAGE}),
                               ("Documents", {TEXT, SHEET, SLIDES, PDF}), ("Ebooks", {EBOOK}),
                               ("Drawings", {DRAWING}), ("Fonts", {FONT}), ("3D models", {MODEL}), ("Archives", {PACKED}),
                               ("Data files", {DATA})):
            file_filter = Gtk.FileFilter(name=name)
            for ext, fmt in formats.BY_EXT.items():
                if families is None or FORMATS[fmt].family in families:
                    file_filter.add_suffix(ext)
            listing.append(file_filter)
        dialog.set_filters(listing)

        def chosen(dialog, result):
            try:
                self.add_paths([f.get_path() for f in dialog.open_multiple_finish(result) if f.get_path()])
            except GLib.Error:  # closed
                pass
        dialog.open_multiple(self, None, chosen)

    def _dropped(self, _target, value, _x, _y):
        self.remove_css_class("dropping")
        if self.batch:
            return False
        self.add_paths([f.get_path() for f in value.get_files() if f.get_path()])
        return True

    def add_paths(self, paths: list[str]):
        self.reading += 1
        if self.stack.get_visible_child_name() == "done":
            self._start_over()

        def read():
            known = {s.path for s in self.sources}
            found = [p for p in files.collect(paths) if p not in known]
            sources = list(self.pool.map(probe.probe, found))
            GLib.idle_add(self._added, sources)
        threading.Thread(target=read, daemon=True).start()

    def _added(self, sources):
        self.reading -= 1
        known = {s.path for s in self.sources}
        self.sources += [s for s in sources if s.path not in known]
        self._refresh()
        if not self.sources:
            self._toast_nothing()

    def _toast_nothing(self):
        dialog = Adw.AlertDialog(heading="Nothing to convert", body="There are no files here that can be converted.")
        dialog.add_response("ok", "OK")
        dialog.present(self)

    def _remove(self, source):
        self.sources.remove(source)
        self._refresh()

    def chosen_sources(self) -> list[probe.Source]:
        return [s for s in self.sources if self.group in (None, s.family) or not s.family]

    # ── Keeping everything in step ────────────────────────────────────────
    def _refresh(self):
        """After the files changed."""
        if self.batch:
            return
        if not self.sources:
            self.stack.set_visible_child_name("empty")
            self.toolbar.set_reveal_bottom_bars(False)
            return
        self.stack.set_visible_child_name("setup")
        self.toolbar.set_reveal_bottom_bars(True)
        self._fill_families()
        self._fill_files()
        self._fill_targets()

    def _common(self, sources):
        return formats.common_targets([(s.format, s.family) for s in sources if s.format and not s.error])

    def _fill_families(self):
        counts: dict[str, int] = {}
        for source in self.sources:
            if source.family:
                counts[source.family] = counts.get(source.family, 0) + 1
        self.updating = True
        self.family_toggles.remove_all()
        self.family_toggles.set_visible(len(counts) > 1)
        if len(counts) > 1:
            if self._common(self.sources):
                self.family_toggles.add(Adw.Toggle(name="all", label="All Files"))
            for family, n in counts.items():
                self.family_toggles.add(Adw.Toggle(name=family, label=family_label(family, n)))
            names = (["all"] if self._common(self.sources) else []) + list(counts)
            wanted = self.group or "all"
            if wanted not in names:
                wanted = "all" if "all" in names else max(counts, key=counts.get)
            self.family_toggles.set_active_name(wanted)
            self.group = None if wanted == "all" else wanted
        else:
            self.group = None
        self.updating = False

    def _family_chosen(self, toggles, _pspec):
        if self.updating or not toggles.get_active_name():
            return
        self.group = None if toggles.get_active_name() == "all" else toggles.get_active_name()
        self._fill_files()
        self._fill_targets()

    def _fill_files(self):
        self.files_list.remove_all()
        sources = self.chosen_sources()
        families = {s.family for s in sources if s.family}
        self.files_group.set_title(family_label(families.pop(), len(sources)) if len(families) == 1
                                   else files_label(len(sources)))
        self.files_group.set_description(probe.file_size(sum(s.size for s in sources)) if len(sources) > 1 else None)
        ordering = self._combining() and self.target is not None
        shown = sources if self.show_all_files or ordering or len(sources) <= SHOWN_FILES + 1 else sources[:SHOWN_FILES]
        for source in shown:
            row = Adw.ActionRow(title=escape(GLib.filename_display_name(source.name)), subtitle=escape(source.describe()),
                                title_lines=1, subtitle_lines=2, tooltip_text=GLib.filename_display_name(source.path))
            kind, _ = Gio.content_type_guess(source.name, None)
            icon = Gtk.Image(gicon=Gio.content_type_get_icon(kind), pixel_size=32)
            if source.error:
                icon = Gtk.Image(icon_name="dialog-warning-symbolic", pixel_size=24, css_classes=["warning"])
            row.add_prefix(icon)
            if ordering:
                self._make_draggable(row, source)
            remove = Gtk.Button(icon_name="window-close-symbolic", valign=Gtk.Align.CENTER, css_classes=["flat", "circular"],
                                tooltip_text="Remove From the List")
            remove.connect("clicked", lambda _b, s=source: self._remove(s))
            row.add_suffix(remove)
            self.files_list.append(row)
        if len(shown) < len(sources):
            row = Adw.ButtonRow(title=f"Show All {len(sources)}")
            row.connect("activated", self._show_all)
            self.files_list.append(row)

    def _make_draggable(self, row, source):
        """Lets a file be dragged to another place in the list."""
        row.add_prefix(Gtk.Image(icon_name="list-drag-handle-symbolic", css_classes=["dim-label"]))
        row.set_cursor(Gdk.Cursor.new_from_name("grab"))
        drag = Gtk.DragSource(actions=Gdk.DragAction.MOVE)
        drag.connect("prepare", lambda *_: Gdk.ContentProvider.new_for_value(str(self.sources.index(source))))
        drag.connect("drag-begin", lambda d, _drag: d.set_icon(Gtk.WidgetPaintable.new(row), 24, 24))
        row.add_controller(drag)
        drop = Gtk.DropTarget.new(str, Gdk.DragAction.MOVE)
        drop.connect("drop", lambda _t, value, _x, y: self._reorder(int(value), source, y > row.get_height() / 2))
        row.add_controller(drop)

    def _reorder(self, moved: int, beside: probe.Source, after: bool) -> bool:
        source = self.sources[moved]
        if source is not beside:
            self.sources.remove(source)
            self.sources.insert(self.sources.index(beside) + after, source)
            self._fill_files()
            self._changed()
        return True

    def _show_all(self, _row):
        self.show_all_files = True
        self._fill_files()

    def _fill_targets(self):
        for box in (self.targets_box, self.more_targets_box):
            while child := box.get_first_child():
                box.remove(child)
        self.buttons = {}
        sources = self.chosen_sources()
        targets = self._common(sources)
        usable = bool(targets)
        self.targets_group.set_visible(usable)
        self.settings_group.set_visible(usable)
        self.result_box.set_visible(usable)
        self.convert_button.set_sensitive(usable)
        self.nothing.set_visible(not usable and any(not s.error for s in sources))
        if not usable:
            self.target = None
            return
        if self.target not in targets:
            # The first that changes something.
            self.target = next((t for t in targets if any(s.format != t for s in sources)), next(iter(targets)))
        first = None
        for target, tier in targets.items():
            button = Gtk.ToggleButton(label=FORMATS[target].name, group=first, active=target == self.target)
            first = first or button
            button.connect("toggled", self._target_toggled, target)
            about = Gtk.MenuButton(icon_name="help-about-symbolic", tooltip_text=f"About {FORMATS[target].name}")
            about.set_create_popup_func(self._fill_info, target)
            both = Gtk.Box(css_classes=["linked", "target"])
            both.append(button)
            both.append(about)
            self.buttons[target] = button
            (self.more_targets_box if tier == MORE else self.targets_box).append(both)
        more = any(tier == MORE for tier in targets.values())
        self.more_button.set_visible(more)
        self.more_revealer.set_visible(more)
        if targets[self.target] == MORE:
            self.more_button.set_active(True)
        self._load_settings()

    def _more_toggled(self, button):
        self.more_revealer.set_reveal_child(button.get_active())
        button.get_child().set_icon_name("pan-down-symbolic" if button.get_active() else "pan-end-symbolic")

    def _fill_info(self, button, target):
        explanation = info.explain(target, self.chosen_sources(), self._options(target))
        button.set_popover(Gtk.Popover(child=info_box(target, explanation)))

    def _target_toggled(self, button, target):
        if button.get_active():
            self.target = target
            self._load_settings()

    # ── Settings ──────────────────────────────────────────────────────────
    def _load_settings(self):
        """The last choices for this family, and only the options that apply."""
        remembered = self.settings.get(FORMATS[self.target].family, {})
        self.updating = True
        self.quality.set_active_name(remembered.get("quality") if remembered.get("quality") in dict(QUALITIES) else BALANCED)
        if self.output.get_active_name() != batch.REPLACE:
            self.output.set_active_name(batch.ARCHIVE if remembered.get("output") == batch.ARCHIVE else batch.NEW)
        choices = CODEC_CHOICES.get(self.target, [])
        self.codec_row.set_title("Sound Compression" if FORMATS[self.target].family == AUDIO else "Video Compression")
        self.codec_row.set_model(Gtk.StringList.new([label for _, label in choices]))
        self.updating = False
        self._changed()

    def _options(self, target: str) -> Options:
        choices = CODEC_CHOICES.get(target, [])
        selected = self.codec_row.get_selected()
        video, still = self._kind(target)
        return Options(
            quality=self.quality.get_active_name() or BALANCED,
            codec=choices[selected][0] if target == self.target and selected < len(choices) else None,
            resolution=RESOLUTIONS[self.resolution_row.get_selected()] if video else None,
            fps=RATES[self.fps_row.get_selected()] if video else None,
            audio_bitrate=BITRATES[self.bitrate_row.get_selected()] if not still else None,
            image_size=IMAGE_SIZES[self.size_row.get_selected()] if still else None,
            background=BACKGROUNDS[self.background_row.get_selected()],
            strip_metadata=self.strip_row.get_active(),
            combine=combine.DOCUMENTS[self.document_row.get_selected()][0] if self._combining() else None,
            page=[combine.A4, combine.PICTURE][self.page_row.get_selected()],
            fit_columns=self.fit_row.get_active(),
            gpu=self.gpu_row.get_active() and tools.has_nvenc(),
            recompress=self.recompress_row.get_active() and self.recompress_row.get_visible() or all(s.format == target for s in self.chosen_sources() if not s.error),
        )

    def _can_combine(self) -> bool:
        sources = [s for s in self.chosen_sources() if not s.error]
        return len(sources) > 1 and all(s.family == IMAGE for s in sources)

    def _combining(self) -> bool:
        return self.combine_row.get_active() and self._can_combine()

    def _kind(self, target) -> tuple[bool, bool]:
        """Whether the result is made of moving pictures, and whether of still ones."""
        sources = self.chosen_sources()
        still = any(s.family == IMAGE for s in sources) and target not in ("mp4", "webm")
        return FORMATS[target].family == VIDEO or (target == "gif" and not still), still

    def _changed(self):
        """After any choice."""
        if self.updating or self.target is None:
            return
        target, fmt = self.target, FORMATS[self.target]
        sources = [s for s in self.chosen_sources() if not s.error]
        options = self._options(target)
        video, still = self._kind(target)
        combining = options.combine is not None
        if combining and self.output.get_active_name() == batch.ARCHIVE:
            self.updating = True
            self.output.set_active_name(batch.NEW)
            self.updating = False
        self.output.get_toggle_by_name(batch.ARCHIVE).set_enabled(not combining)
        output = self.output.get_active_name()
        if combining != self.was_combining:
            self.was_combining = combining
            self._fill_files()  # with or without handles to drag
        self.targets_group.set_title("Convert To" if not combining else "One Document")
        self.targets_group.set_description("All images together, in the order above. Set what it is under More Options"
                                           if combining else None)
        self.targets_box.set_visible(not combining)
        self.more_button.set_visible(not combining and self.more_targets_box.get_first_child() is not None)
        self.more_revealer.set_visible(self.more_button.get_visible())

        papers = [s for s in sources if s.family in DOCUMENTS and s.format != target]
        lossless = not combining and ((fmt.lossless and not video and not papers) or options.codec == "alac")
        self.quality.set_sensitive(not lossless)
        self.quality_row.set_visible(not papers or any(documents.has_quality(s, target) for s in papers) or still)
        copied = not still and not papers and self._all_copied(sources, target, options)
        self.quality_row.set_subtitle(f"{fmt.name} always keeps everything" if lossless
                                      else "Copied without losing quality" if copied
                                      else "Of the pictures inside" if papers and target == "pdf" else "")
        self.output_row.set_subtitle({
            batch.NEW: "The originals stay",
            batch.REPLACE: "The originals move to the Trash",
            batch.ARCHIVE: "One archive with the converted files",
        }.get(output, ""))
        self.archive_row.set_visible(output == batch.ARCHIVE)
        self.folder_row.set_visible(output != batch.REPLACE)
        self.folder_row.set_subtitle(escape(GLib.filename_display_name(self.folder)) if self.folder
                                     else "Beside the original" + ("s" if len(sources) > 1 else ""))
        self.folder_reset.set_visible(self.folder is not None)

        sounds = [s for s in sources if s.sounds]
        self.codec_row.set_visible(target in CODEC_CHOICES)
        self.resolution_row.set_visible(video)
        self.fps_row.set_visible(video)
        self.bitrate_row.set_visible(bool(sounds) and not lossless and target != "gif")
        self.combine_row.set_visible(self._can_combine())
        self.document_row.set_visible(combining)
        self.page_row.set_visible(combining)
        self.strip_row.set_visible(info.can_strip(sources))
        self.size_row.set_visible(still and (target != "ico" or combining))
        self.background_row.set_visible(still and any(s.transparent for s in sources) and (combining or target in ("jpg", "bmp", "pdf")))
        self.fit_row.set_visible(target == "pdf" and any(s.family == SHEET for s in sources))
        self.gpu_row.set_visible(video and tools.has_nvenc() and (options.codec_for(target) in media.NVENC_CQ))
        same = sum(1 for s in sources if s.format == target)
        self.recompress_row.set_visible(0 < same < len(sources) and not combining and not any(s.family in DOCUMENTS for s in sources))

        self._fill_result(sources, options, same)
        if not self.batch:
            self.settings[fmt.family] = {"quality": self.quality.get_active_name(),
                                         "output": batch.ARCHIVE if output == batch.ARCHIVE else batch.NEW}

    def _all_copied(self, sources, target, options) -> bool:
        try:
            return bool(sources) and all(media.plan(s, target, options).copied for s in sources)
        except tools.ConversionError:
            return False

    def _fill_result(self, sources, options, same):
        for box in (self.result_box, self.notes_box):
            while child := box.get_first_child():
                box.remove(child)
        if options.combine:
            self._fill_combined(options)
            return
        to_do = [s for s in sources if s.format != self.target or options.recompress]
        explanation = info.explain(self.target, to_do, options)
        n = len(to_do)
        result = explanation.result or FORMATS[self.target].name
        self.result_box.append(wrapped(result if n == 1 else f"{files_label(n)} · {result}", "heading"))
        if to_do:
            name = formats.stem(to_do[0].name)
            made = f"{name}.{FORMATS[self.target].exts[0]}"
            if to_do[0].family in DOCUMENTS and to_do[0].count > 1 and self.target in ("jpg", "png", "svg", "csv", "tsv"):
                made = f"{name} ({FORMATS[self.target].name})"  # a folder
            more = f" and {n - 1} more" if n > 1 else ""
            self.result_box.append(wrapped(f"{GLib.filename_display_name(to_do[0].name)} → {GLib.filename_display_name(made)}{more}",
                                           "dim-label", "caption"))
        for text in explanation.warnings:
            self.notes_box.append(change_line(info.WARNING, text))
        if same and not options.recompress:
            self.notes_box.append(change_line(info.SAME, f"{files_label(same)} already {FORMATS[self.target].name}, skipped"))
        broken = sum(1 for s in self.chosen_sources() if s.error)
        if broken:
            self.notes_box.append(change_line(info.WARNING, f"{files_label(broken)} can't be read"))
        self.notes_box.set_visible(self.notes_box.get_first_child() is not None)

    def _fill_combined(self, options):
        sources = self.chosen_sources()
        explanation = info.explain_combined(sources, options)
        made = f"{formats.stem(sources[0].name)}.{options.combine}"
        self.result_box.append(wrapped(explanation.result, "heading"))
        self.result_box.append(wrapped(f"{files_label(len(sources))} → {GLib.filename_display_name(made)}", "dim-label", "caption"))
        for text in explanation.warnings:
            self.notes_box.append(change_line(info.WARNING, text))
        self.notes_box.set_visible(self.notes_box.get_first_child() is not None)

    def _choose_folder(self):
        def chosen(dialog, result):
            try:
                self._set_folder(dialog.select_folder_finish(result).get_path())
            except GLib.Error:  # closed
                pass
        Gtk.FileDialog(title="Save In").select_folder(self, None, chosen)

    def _set_folder(self, folder):
        self.folder = folder
        self._changed()

    # ── Converting ────────────────────────────────────────────────────────
    def _ask_and_start(self):
        sources = self.chosen_sources()
        combining = self._combining()
        lost = "" if combining else info.lost_parts(self.target, [s for s in sources if not s.error])
        if self.output.get_active_name() != batch.REPLACE or not lost:
            self._start()
            return
        dialog = Adw.AlertDialog(heading=f"Replace {files_label(len(sources))} with {FORMATS[self.target].name}?",
                                 body=f"{lost} The originals move to the Trash.")
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("replace", "Replace")
        dialog.set_response_appearance("replace", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_close_response("cancel")
        dialog.connect("response", lambda _d, answer: answer == "replace" and self._start())
        dialog.present(self)

    def _start(self):
        settings.save(self.settings)
        output = self.output.get_active_name()
        self.batch = batch.Batch(
            self.chosen_sources(), self.target, self._options(self.target), output=output,
            archive=list(batch.ARCHIVES)[self.archive_row.get_selected()],
            folder=self.folder if output != batch.REPLACE else None,
        )
        self.toolbar.set_reveal_bottom_bars(False)
        self.add_button.set_visible(False)
        self.shown_target = self.batch.options.combine or self.target
        self.progress_page.set_title(f"Converting to {FORMATS[self.shown_target].name}")
        self._progress(0, 0)
        self.stack.set_visible_child_name("progress")
        work = self.batch

        def run():
            try:
                results = work.run(lambda fraction, done: GLib.idle_add(self._progress, fraction, done))
            except Exception as error:  # the archive couldn't be made
                results = [batch.Result(s, "failed", message=getattr(error, "strerror", None) or str(error) or "Stopped")
                           for s in work.sources]
            GLib.idle_add(self._finished, results)
        threading.Thread(target=run, daemon=True).start()

    def _progress(self, fraction, done):
        total = len(self.batch.sources) if self.batch else 0
        self.progress_bar.set_fraction(fraction)
        combining = self.batch and self.batch.options.combine
        self.progress_bar.set_text(f"{done} of {files_label(total)}" if total > 1 and not combining else f"{fraction:.0%}")

    def _finished(self, results):
        self.batch = None
        self.add_button.set_visible(True)
        self.results = results
        failed = [r for r in results if r.status == "failed"]
        done = [r for r in results if r.status == "done"]
        title, text = outcome(results, self.shown_target)
        if failed:
            title = f"Couldn't convert {files_label(len(failed))}"
            text = f"{files_label(len(done))} converted." if done else ""
        elif done:
            before, after = sum(r.source.size for r in done), sum(probe.size_on_disk(p) for p in {r.path for r in done})
            text += f"\n{probe.file_size(before)} → {probe.file_size(after)}"
        notes = {r.message for r in done if r.message}
        self.done_page.set_title(title)
        self.done_page.set_description(escape("\n".join([text, *sorted(notes)]).strip()))
        self.done_page.set_icon_name("dialog-warning-symbolic" if failed else "object-select-symbolic")
        self.done_list.set_child(failure_list(failed) if failed else None)
        self.show_button.set_visible(bool(done))
        self.stack.set_visible_child_name("done")
        if not self.is_active():
            notify(title, text)

    def _show_results(self):
        paths = list(dict.fromkeys(r.path for r in self.results if r.status == "done"))
        uris = [Gio.File.new_for_path(p).get_uri() for p in paths[:100]]
        Gio.bus_get_sync(Gio.BusType.SESSION).call(
            "org.freedesktop.FileManager1", "/org/freedesktop/FileManager1", "org.freedesktop.FileManager1", "ShowItems",
            GLib.Variant("(ass)", (uris, "")), None, Gio.DBusCallFlags.NONE, -1, None, None)

    def _start_over(self):
        self.sources, self.group, self.target, self.show_all_files = [], None, None, False
        self.output.set_active_name(batch.NEW)
        self.combine_row.set_active(False)
        self._refresh()

    def _closing(self, _window):
        if not self.batch:
            settings.save(self.settings)
            self.pool.shutdown(wait=False, cancel_futures=True)
            return False
        dialog = Adw.AlertDialog(heading="Stop converting?", body="Files that are finished stay.")
        dialog.add_response("cancel", "Keep Converting")
        dialog.add_response("stop", "Stop")
        dialog.set_response_appearance("stop", Adw.ResponseAppearance.DESTRUCTIVE)

        def answered(_dialog, answer):
            if answer == "stop":
                if self.batch:
                    self.batch.stop()
                self.batch = None
                self.close()
        dialog.connect("response", answered)
        dialog.present(self)
        return True
