"""A target picked in the right-click menu: converts right away, into new files
beside the originals. Shows progress when it takes a while, and ends in a
notification or, when something went wrong, a list of what failed."""

import os
import threading
from concurrent.futures import ThreadPoolExecutor

from gi.repository import Adw, Gio, GLib, Gtk

from . import batch, formats, probe
from .widgets import failure_list, files_label

PROGRESS_AFTER_MS = 1500


class Quick(Adw.Application):
    # No application ID: every click is a conversion of its own. The windows get
    # the app's icon through the program name (see main.py).
    def __init__(self, target: str, paths: list[str]):
        super().__init__(flags=Gio.ApplicationFlags.NON_UNIQUE)
        self.target, self.paths = target, paths
        self.batch = None
        self.progress = self.bar = None
        self.fraction, self.count = 0, 0
        self.finished = False

    def do_activate(self):
        self.hold()
        GLib.timeout_add(PROGRESS_AFTER_MS, self._show_progress)
        threading.Thread(target=self._work, daemon=True).start()

    def _work(self):
        with ThreadPoolExecutor(4) as pool:
            sources = list(pool.map(probe.probe, self.paths))
        self.batch = batch.Batch(sources, self.target)
        results = self.batch.run(lambda fraction, done: GLib.idle_add(self._update, fraction, done))
        GLib.idle_add(self._done, results)

    def _show_progress(self):
        if self.finished:
            return GLib.SOURCE_REMOVE
        self.bar = Gtk.ProgressBar(show_text=True)
        self.progress = Adw.AlertDialog(
            heading=f"Converting to {formats.FORMATS[self.target].name}", extra_child=self.bar)
        self.progress.add_response("stop", "Stop")
        self.progress.set_close_response("stop")
        self.progress.connect("response", lambda *_: self.batch and self.batch.stop())
        self._update(self.fraction, self.count)
        self.progress.present(None)
        return GLib.SOURCE_REMOVE

    def _update(self, fraction, count):
        self.fraction, self.count = fraction, count
        if self.bar:
            self.bar.set_fraction(fraction)
            self.bar.set_text(f"{count} of {files_label(len(self.paths))}" if len(self.paths) > 1 else f"{fraction:.0%}")

    def _done(self, results):
        self.finished = True
        if self.progress:
            self.progress.force_close()
        failed = [r for r in results if r.status == "failed"]
        if not failed:
            from .notify import notify

            notify(*outcome(results, self.target))
            self.release()
            return
        done = sum(1 for r in results if r.status == "done")
        dialog = Adw.AlertDialog(
            heading=f"Couldn't convert {files_label(len(failed))}",
            body=f"{files_label(done)} converted." if done else "",
            extra_child=failure_list(failed),
        )
        dialog.add_response("close", "Close")
        dialog.connect("response", lambda *_: self.release())
        dialog.present(None)


def outcome(results: list[batch.Result], target: str) -> tuple[str, str]:
    """A title and a text for the end of a conversion without failures."""
    name = formats.FORMATS[target].name
    done = [r for r in results if r.status == "done"]
    if any(r.status == "stopped" for r in results):
        return "Stopped", f"{len(done)} of {files_label(len(results))} converted."
    if not done:
        return "Nothing to convert", f"This is {name} already."
    skipped = sum(1 for r in results if r.status == "skipped")
    paths = {r.path for r in done}
    text = os.path.basename(paths.pop()) if len(paths) == 1 else files_label(len(done))
    if skipped:
        text += f". {skipped} skipped, already {name}"
    return f"Converted to {name}", text
