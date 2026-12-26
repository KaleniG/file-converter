"""Notifications that stay when the app has ended."""

import sys

from gi.repository import Gio, GLib

from . import APP_ID


def notify(title: str, body: str):
    try:
        Gio.bus_get_sync(Gio.BusType.SESSION).call_sync(
            "org.freedesktop.Notifications", "/org/freedesktop/Notifications",
            "org.freedesktop.Notifications", "Notify",
            GLib.Variant("(susssasa{sv}i)", (
                "File Converter", 0, APP_ID, title, GLib.markup_escape_text(body), [],
                {"desktop-entry": GLib.Variant("s", APP_ID)}, -1,
            )),
            None, Gio.DBusCallFlags.NONE, 3000, None,
        )
    except GLib.Error as error:
        print(f"file-converter: {title}: {body} ({error.message})", file=sys.stderr)
