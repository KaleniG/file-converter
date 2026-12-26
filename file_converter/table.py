"""Prints what the menu in Files needs to know, as JSON. Made when the package
is built, so Files doesn't have to load the app."""

import json

from . import formats


def table() -> dict:
    return {
        "extensions": formats.BY_EXT,
        "ambiguous": sorted(formats.AMBIGUOUS_EXTS),
        "formats": {
            f.id: {"family": f.family, "targets": formats.targets_of(f.id)}
            for f in formats.FORMATS.values() if f.id not in formats.OUTPUT_ONLY
        },
        "names": {f.id: f.name for f in formats.FORMATS.values()},
    }


if __name__ == "__main__":
    print(json.dumps(table(), indent=1))
