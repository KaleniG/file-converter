"""Converts a list of files and puts the results where they belong. Nothing is
overwritten, and originals only move to the Trash once the new file was checked."""

import os
import shutil
import tarfile
import tempfile
import threading
import zipfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from gi.repository import Gio, GLib

from . import images, media
from .formats import FORMATS, IMAGE, VIDEO
from .options import Options
from .probe import Source
from .tools import Control, ConversionError, Stopped

NEW, REPLACE, ARCHIVE = "new", "replace", "archive"
ARCHIVES = {"zip": "ZIP", "7z": "7z", "tar.gz": "tar.gz"}


@dataclass
class Result:
    source: Source
    status: str  # done, skipped, failed, stopped
    path: str = ""  # the new file
    message: str = ""


@dataclass
class Batch:
    sources: list[Source]
    target: str
    options: Options = field(default_factory=Options)
    output: str = NEW
    archive: str = "zip"
    folder: str | None = None  # None: beside each original
    results: list[Result] = field(default_factory=list)
    archive_path: str = ""

    def __post_init__(self):
        self.control = Control()
        self._lock = threading.Lock()
        self._fractions: dict[int, float] = {}
        # When everything is in the format already, making it smaller is the point.
        if self.sources and all(s.format == self.target for s in self.sources):
            self.options.recompress = True

    def run(self, on_progress=lambda fraction, done: None) -> list[Result]:
        self._report = on_progress
        # FFmpeg uses every core by itself for video.
        heavy = any(s.family == VIDEO for s in self.sources) and FORMATS[self.target].family in (VIDEO, IMAGE)
        workers = 1 if heavy else max(1, min(4, (os.cpu_count() or 2) - 1))
        collected = None
        if self.output == ARCHIVE and self.sources:
            home = self.folder or os.path.dirname(os.path.abspath(self.sources[0].path))
            collected = tempfile.TemporaryDirectory(prefix=".file-converter-", dir=home)
        try:
            with ThreadPoolExecutor(workers) as pool:
                jobs = [pool.submit(self._one, i, s, collected and collected.name) for i, s in enumerate(self.sources)]
                self.results = [job.result() for job in jobs]
            if collected and any(r.status == "done" for r in self.results) and not self.control.stopped:
                self._pack(collected.name, home)
        finally:
            if collected:
                collected.cleanup()
        return self.results

    def stop(self):
        self.control.stop()

    def _progress(self, index: int, fraction: float):
        with self._lock:
            self._fractions[index] = fraction
            total = sum(self._fractions.values()) / len(self.sources)
            done = sum(1 for f in self._fractions.values() if f >= 1)
        self._report(total, done)

    def _one(self, index: int, source: Source, collected: str | None) -> Result:
        try:
            if self.control.stopped:
                raise Stopped
            return self._convert(source, collected, self.control.child(lambda f: self._progress(index, f)))
        except Stopped:
            return Result(source, "stopped")
        except PermissionError:
            return Result(source, "failed", message="No permission to write in this folder.")
        except (ConversionError, OSError, GLib.Error) as error:
            text = getattr(error, "strerror", None) or getattr(error, "message", None) or str(error)
            return Result(source, "failed", message=text)
        finally:
            self._progress(index, 1)

    def _convert(self, source: Source, collected: str | None, control: Control) -> Result:
        if source.error:
            raise ConversionError(source.error)
        if source.format == self.target and not self.options.recompress:
            return Result(source, "skipped", message="Already in this format.")
        original = os.path.realpath(source.path) if self.output == REPLACE else os.path.abspath(source.path)
        folder = collected or (os.path.dirname(original) if self.output == REPLACE else None) \
            or self.folder or os.path.dirname(original)
        ext = FORMATS[self.target].exts[0]
        # In a hidden folder on the same disk, so the finished file moves into place in one step.
        with tempfile.TemporaryDirectory(prefix=".file-converter-", dir=folder) as work:
            out = os.path.join(work, f"out.{ext}")
            still = source.family == IMAGE and self.target not in ("mp4", "webm")
            engine = images if still else media
            engine.convert(source, self.target, self.options, out, work, control)
            if not os.path.exists(out) or not os.path.getsize(out):
                raise ConversionError("Nothing came out of the conversion.")
            engine.check(source, self.target, out, control)
            os.chmod(out, os.stat(original).st_mode & 0o666 | 0o600)
            message = ""
            if self.output == REPLACE:
                try:
                    Gio.File.new_for_path(original).trash(None)
                except GLib.Error:
                    message = "The original was kept: there is no Trash on this disk."
            name = os.path.splitext(os.path.basename(original))[0]
            return Result(source, "done", publish(out, folder, name, ext), message)

    def _pack(self, collected: str, home: str):
        done = [r for r in self.results if r.status == "done"]
        stem = (os.path.splitext(done[0].source.name)[0] if len(done) == 1
                else os.path.basename(os.path.dirname(os.path.abspath(done[0].source.path))) or "Files")
        names = sorted(n for n in os.listdir(collected) if not n.startswith("."))
        with tempfile.TemporaryDirectory(prefix=".file-converter-", dir=home) as work:
            packed = os.path.join(work, f"out.{self.archive}")
            if self.archive == "zip":
                with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED) as archive:
                    for name in names:
                        archive.write(os.path.join(collected, name), name)
            elif self.archive == "tar.gz":
                with tarfile.open(packed, "w:gz") as archive:
                    for name in names:
                        archive.add(os.path.join(collected, name), name)
            else:
                self.control.run(["7zz", "a", "-bso0", "-bsp0", packed, *(os.path.join(collected, n) for n in names)])
            self.archive_path = publish(packed, home, f"{stem} ({FORMATS[self.target].name})", self.archive)
        for result in done:
            result.path = self.archive_path


def publish(made: str, folder: str, name: str, ext: str) -> str:
    """Moves a finished file to folder/name.ext, or "name (2).ext" when taken."""
    number = 1
    while True:
        target = os.path.join(folder, f"{name}{'' if number == 1 else f' ({number})'}.{ext}")
        try:
            # Claims the name first, so nothing can be overwritten.
            os.close(os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        except FileExistsError:
            number += 1
            continue
        try:
            os.replace(made, target)
        except OSError:  # another disk
            shutil.copyfile(made, target)
            shutil.copymode(made, target)
        return target
