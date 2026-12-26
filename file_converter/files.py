"""Finds the files to convert among files and folders."""

import os

from . import formats


def looks_like_video(path: str) -> bool:
    """MPEG streams have the byte 0x47 every 188 or 192 bytes. TypeScript doesn't."""
    try:
        with open(path, "rb") as file:
            head = file.read(400)
    except OSError:
        return False
    return any(len(head) > start + step and head[start] == 0x47 and head[start + step] == 0x47
               for start, step in ((0, 188), (4, 192)))


def convertible(path: str) -> bool:
    if formats.format_of(path) is None:
        return False
    return formats.extension(path) not in formats.AMBIGUOUS_EXTS or looks_like_video(path)


def collect(paths: list[str]) -> list[str]:
    """The given files, and what can be converted in the given folders. Hidden
    files and links in folders are skipped."""
    found: dict[str, None] = {}
    for path in paths:
        if not os.path.isdir(path):
            found[os.path.abspath(path)] = None
            continue
        for folder, dirs, names in os.walk(path):
            dirs[:] = sorted(d for d in dirs if not d.startswith("."))
            for name in sorted(names):
                file = os.path.join(folder, name)
                if not name.startswith(".") and not os.path.islink(file) and convertible(file):
                    found[os.path.abspath(file)] = None
    return list(found)
