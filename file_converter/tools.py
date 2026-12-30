"""Runs the programs that do the work."""

import os
import re
import signal
import subprocess
import tempfile
import threading


class ConversionError(Exception):
    """Something went wrong, with a reason to show."""

    code = 0  # what the program returned, if it was one


class Unreadable(ConversionError):
    """A file can't be opened, for a reason worth telling."""


class Stopped(Exception):
    pass


class Control:
    """Stops running programs, and passes on how far they are."""

    def __init__(self, on_progress=None):
        self.on_progress = on_progress or (lambda fraction: None)
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._running: set[subprocess.Popen] = set()

    def child(self, on_progress) -> "Control":
        """The same stop button, for one of several files."""
        child = Control(on_progress)
        child._stop, child._lock, child._running = self._stop, self._lock, self._running
        return child

    @property
    def stopped(self) -> bool:
        return self._stop.is_set()

    def stop(self):
        self._stop.set()
        with self._lock:
            for process in self._running:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass

    def run(self, command: list[str], on_line=None, cwd=None, env=None) -> str:
        """Runs a program to its end and returns its output. on_line gets each
        line of the output as it comes."""
        if self.stopped:
            raise Stopped
        with tempfile.TemporaryFile() as errors:
            process = subprocess.Popen(
                command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=errors,
                start_new_session=True, cwd=cwd, env={**environment(), **(env or {})},
            )
            with self._lock:
                self._running.add(process)
            if self.stopped:  # stopped in between
                self.stop()
            try:
                lines = []
                for raw in process.stdout:
                    line = raw.decode(errors="replace")
                    if on_line:
                        on_line(line.strip())
                    else:
                        lines.append(line)
                code = process.wait()
            finally:
                with self._lock:
                    self._running.discard(process)
                process.stdout.close()
            if self.stopped:
                raise Stopped
            if code != 0:
                errors.seek(0)
                failed = ConversionError(reason(errors.read().decode(errors="replace"), command[0]))
                failed.code = code
                raise failed
            return "".join(lines)


def reason(errors: str, program: str) -> str:
    """What a program complained about, in one line."""
    # FFmpeg puts "[encoder @ 0x55d0]" before its messages.
    lines = [re.sub(r"^(\[[^]]* @ 0x[0-9a-f]+\] ?)+", "", line).strip() for line in errors.splitlines()]
    lines = [line for line in lines if line]
    for line in reversed(lines):
        if "No space left" in line:
            return "The disk is full."
    if not lines:
        return f"{os.path.basename(program)} failed without saying why."
    # These start with the cause, others end with it.
    return lines[0 if program in ("ffmpeg", "bsdtar") else -1][:300]


def environment() -> dict[str, str]:
    env = dict(os.environ, LC_ALL="C.UTF-8")
    drivers = "/run/opengl-driver/lib"  # where NixOS keeps NVIDIA's encoder
    if os.path.isdir(drivers):
        env["LD_LIBRARY_PATH"] = ":".join(filter(None, [env.get("LD_LIBRARY_PATH"), drivers]))
    fonts = os.environ.get("FILE_CONVERTER_FONTS")  # with stand-ins for Microsoft's (package.nix)
    if fonts:
        env["FONTCONFIG_FILE"] = fonts
    return env


def installed_fonts(control: Control) -> list[str]:
    """The files of all fonts. Without the ones that only have letters of last
    resort: programs that look for a letter by themselves would take those."""
    files = sorted(set(control.run(["fc-list", "-f", "%{file}\n"]).splitlines()))
    return [file for file in files if "unifont" not in os.path.basename(file).lower()]


def linked(path: str, folder: str) -> str:
    """A link to path with a plain name: ImageMagick and FFmpeg give characters
    like % : [ in names a meaning."""
    ext = os.path.splitext(path)[1].lower()
    link = os.path.join(folder, "in" + (ext if ext[1:].isalnum() else ""))
    if not os.path.lexists(link):
        os.symlink(os.path.abspath(path), link)
    return link


_nvenc: bool | None = None


def has_nvenc() -> bool:
    """Whether an NVIDIA card can encode video here, by trying it."""
    global _nvenc
    if _nvenc is None:
        try:
            subprocess.run(
                ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=size=256x256:duration=0.1",
                 "-c:v", "h264_nvenc", "-f", "null", "-"],
                check=True, timeout=20, env=environment(), stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            _nvenc = True
        except (OSError, subprocess.SubprocessError):
            _nvenc = False
    return _nvenc
