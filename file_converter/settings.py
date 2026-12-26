"""Remembers the last quality and output for each family of files."""

import json
import os

from gi.repository import GLib


def _path() -> str:
    return os.path.join(GLib.get_user_config_dir(), "file-converter", "settings.json")


def load() -> dict:
    try:
        with open(_path()) as file:
            data = json.load(file)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save(settings: dict):
    path = _path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + ".new", "w") as file:
            json.dump(settings, file, indent=2)
        os.replace(path + ".new", path)
    except OSError:
        pass  # only a convenience
