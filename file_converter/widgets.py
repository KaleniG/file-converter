"""Small parts the windows share."""

from gi.repository import Adw, GLib, Gtk, Pango

from . import info
from .formats import FAMILIES, FORMATS

ICONS = {
    info.SAME: "object-select-symbolic",
    info.GAIN: "list-add-symbolic",
    info.LOSS: "list-remove-symbolic",
    info.WARNING: "dialog-warning-symbolic",
}


def files_label(n: int) -> str:
    return "1 file" if n == 1 else f"{n} files"


def family_label(family: str, n: int) -> str:
    one, many = FAMILIES[family]
    return f"{n} {one if n == 1 else many}"


def escape(text: str) -> str:
    return GLib.markup_escape_text(text)


def wrapped(text: str, *classes, **props) -> Gtk.Label:
    return Gtk.Label(label=text, wrap=True, xalign=0, css_classes=list(classes),
                     wrap_mode=Pango.WrapMode.WORD_CHAR, **props)


def failure_list(failed) -> Gtk.Widget:
    rows = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["boxed-list"])
    for result in failed[:200]:
        rows.append(Adw.ActionRow(title=escape(GLib.filename_display_name(result.source.name)),
                                  subtitle=escape(result.message), subtitle_selectable=True,
                                  tooltip_text=GLib.filename_display_name(result.source.path)))
    return Gtk.ScrolledWindow(child=rows, hscrollbar_policy=Gtk.PolicyType.NEVER,
                              propagate_natural_height=True, max_content_height=320)


def info_box(target: str, explanation: info.Explanation) -> Gtk.Widget:
    """Everything behind an info button."""
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, width_request=320,
                  margin_top=6, margin_bottom=6, margin_start=6, margin_end=6)
    box.append(wrapped(FORMATS[target].title, "heading"))
    box.append(wrapped(explanation.about, max_width_chars=44))
    if explanation.good_for:
        line = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        line.append(wrapped("Good for", "caption-heading", "dim-label"))
        line.append(wrapped(explanation.good_for, max_width_chars=44))
        box.append(line)
    if explanation.changes:
        changes = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        changes.append(wrapped("What changes", "caption-heading", "dim-label"))
        for kind, text in explanation.changes:
            changes.append(change_line(kind, text))
        box.append(changes)
    if explanation.tool:
        box.append(wrapped(f"Made with {explanation.tool}", "caption", "dim-label"))
    return box


def change_line(kind: str, text: str) -> Gtk.Widget:
    line = Gtk.Box(spacing=8)
    icon = Gtk.Image(icon_name=ICONS[kind], valign=Gtk.Align.START, margin_top=2,
                     accessible_role=Gtk.AccessibleRole.PRESENTATION)
    if kind == info.WARNING:
        icon.add_css_class("warning")
    elif kind != info.LOSS:
        icon.add_css_class("success")
    line.append(icon)
    line.append(wrapped(text[0].upper() + text[1:], max_width_chars=40, hexpand=True))
    return line
