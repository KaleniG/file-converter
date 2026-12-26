# "Convert To" in the right-click menu of Files (nautilus-python extension).
# Shown when every selected file can become the same thing, and for folders with
# files to convert in them. File Converter does the work.
import json
import os
import subprocess
import time

from gi.repository import GLib, GObject, Nautilus

COMMAND = "@command@"
with open("@table@") as _file:
    TABLE = json.load(_file)
FORMATS, EXTENSIONS = TABLE["formats"], TABLE["extensions"]
QUICK = 0
# How long to look for a file to convert in a folder: Files waits for the answer.
SEARCH_SECONDS = 0.1


def extension(name):
    """Keeps tar.gz and friends together."""
    stem, ext = os.path.splitext(name.lower())
    return (".tar" + ext if ext and stem.endswith(".tar") and stem != ".tar" else ext)[1:]


def format_of(name):
    return EXTENSIONS.get(extension(name))


def has_files(folder, deadline):
    """Whether a folder holds a file to convert. One too big to tell in time gets
    the benefit of the doubt."""
    folders = [folder]
    while folders:
        subfolders = []
        try:
            with os.scandir(folders.pop()) as entries:
                for entry in entries:
                    if time.monotonic() > deadline:
                        return True
                    if entry.name.startswith("."):
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        subfolders.append(entry.path)
                    elif format_of(entry.name) and entry.is_file():
                        return True
        except OSError:  # not allowed to look inside
            pass
        folders += subfolders
    return False


def common_targets(formats):
    """{target: how easy to reach} that work for all formats, like
    file_converter.formats.common_targets."""
    tables = [dict(FORMATS[f]["targets"]) for f in dict.fromkeys(formats)]
    if len(tables) > 1:
        for fmt, table in zip(dict.fromkeys(formats), tables):
            table.setdefault(fmt, QUICK)  # skipped, so it doesn't rule the format out
    common = {t: max(table[t] for table in tables) for t in tables[0] if all(t in table for table in tables)}
    if len({FORMATS[f]["family"] for f in formats}) > 1:
        common.pop("gif", None)
    return common


def activation_token():
    """Lets the window of File Converter open in front of Files."""
    try:
        import gi

        gi.require_version("Gdk", "4.0")
        from gi.repository import Gdk, GioUnix

        app = GioUnix.DesktopAppInfo.new("io.github.kalenig.FileConverter.desktop")
        return Gdk.Display.get_default().get_app_launch_context().get_startup_notify_id(app, [])
    except Exception:  # only a nicety: go on without it
        return None


class FileConverter(GObject.GObject, Nautilus.MenuProvider):
    def get_file_items(self, *args):
        paths, formats, folder = [], [], False
        deadline = time.monotonic() + SEARCH_SECONDS
        for file in args[-1]:
            path = file.get_location().get_path()
            if path is None:
                return []
            if file.is_directory():
                if not has_files(path, deadline):
                    return []
                folder = True
            else:
                fmt = format_of(file.get_name())
                if fmt is None:
                    return []
                if extension(file.get_name()) in TABLE["ambiguous"] and not (file.get_mime_type() or "").startswith("video/"):
                    return []
                formats.append(fmt)
            paths.append(path)
        if not paths:
            return []
        if folder:  # what to convert is chosen in the window
            return [self.item("Convert…", ["--files-from-stdin"], paths)]

        targets = common_targets(formats)
        if not targets:
            return []
        top = Nautilus.MenuItem(name="FileConverter::Menu", label="Convert To")
        menu = Nautilus.Menu()
        top.set_submenu(menu)
        for target, tier in targets.items():
            if tier == QUICK and any(f != target for f in formats):
                menu.append_item(self.item(TABLE["names"][target], ["--files-from-stdin", "--quick", target], paths))
        menu.append_item(self.item("More…", ["--files-from-stdin"], paths))
        if all(f in TABLE["ocr"] for f in formats):
            menu.append_item(self.item("Extract Text (OCR)…", ["--files-from-stdin", "--ocr"], paths))
        return [top]

    def item(self, label, arguments, paths):
        item = Nautilus.MenuItem(name=f"FileConverter::{label}", label=label)
        item.connect("activate", self.run, arguments, paths)
        return item

    def run(self, _item, arguments, paths):
        env = dict(os.environ)
        token = activation_token()
        if token:
            env["XDG_ACTIVATION_TOKEN"] = token
        # In a session of its own, so it goes on when Files is closed.
        process = subprocess.Popen(
            [COMMAND, *arguments], stdin=subprocess.PIPE, env=env, start_new_session=True
        )
        process.stdin.write(b"\0".join(os.fsencode(p) for p in paths))
        process.stdin.close()
        # Reaps the process when it ends.
        GLib.child_watch_add(GLib.PRIORITY_DEFAULT, process.pid, lambda *_: None)
