"""Colors and type shared by the desktop reader and its tools."""

from dataclasses import asdict, dataclass
from tkinter import PhotoImage, TclError, Text, font, ttk


@dataclass
class Palette:
    paper: str = "#191d1c"
    rail: str = "#202523"
    surface: str = "#292f2c"
    line: str = "#3c4540"
    ink: str = "#e6e9e4"
    muted: str = "#a9b3ac"
    accent: str = "#b4d2bd"
    soft: str = "#34433a"
    accentInk: str = "#17251c"

    @property
    def on_selection(self):
        return self.accentInk if self.soft == self.accent else self.ink


palette = Palette()

_ui = "sans-serif"
_reading = "serif"
_mono = "monospace"


def ui_font(size, bold=False):
    return (_ui, size, "bold" if bold else "normal")


def reading_font(size, bold=False):
    return (_reading, size, "bold" if bold else "normal")


def mono_font(size, bold=False):
    return (_mono, size, "bold" if bold else "normal")


def _playback_scale(root, style):
    """Draw the seek track while retaining ttk's trough and slider hit targets."""
    unit = root.winfo_fpixels("1i") / 96

    def px(value):
        return round(value * unit)

    def box(image, color, x1, y1, x2, y2):
        image.put(color, to=(px(x1), px(y1), px(x2), px(y2)))

    installed = "Playback.slider" in style.element_names()
    if installed:
        track, normal, active, focused, disabled = root._playback_images
    else:
        track = PhotoImage(master=root, width=px(4), height=px(24))
        normal, active, focused, disabled = (
            PhotoImage(master=root, width=px(20), height=px(24)) for _ in range(4)
        )
    box(track, palette.muted, 0, 11, 4, 13)

    def thumb(image, color, focused=False):
        if focused:
            box(image, palette.accent, 4, 2, 16, 22)
            box(image, palette.rail, 5, 3, 15, 21)
        box(image, color, 7, 6, 13, 18)
        box(image, color, 8, 5, 12, 19)

    thumb(normal, palette.accent)
    thumb(active, palette.ink)
    thumb(focused, palette.accent, True)
    thumb(disabled, palette.muted)
    style.configure("Horizontal.TScale", background=palette.rail)
    style.map("Horizontal.TScale", background=[("active", palette.rail), ("disabled", palette.rail)])
    if installed:
        return
    root._playback_images = (track, normal, active, focused, disabled)
    style.element_create("Playback.trough", "image", track, sticky="ew")
    style.element_create("Playback.slider", "image", normal, ("disabled", disabled),
                         ("focus", focused), ("active", active))
    style.layout("Horizontal.TScale", [
        ("Playback.trough", {"sticky": "nsew", "children": [
            ("Playback.slider", {"side": "left", "sticky": ""})]})])


def configure(root):
    """Resolve installed typefaces and style the Tk interpreter for this window."""
    global _ui, _reading, _mono
    families = set(font.families(root))
    ui_default = font.nametofont("TkDefaultFont", root=root)
    fixed_default = font.nametofont("TkFixedFont", root=root)
    _ui = next((f for f in ("Source Sans 3", "Cantarell", "Noto Sans") if f in families),
               ui_default.actual("family"))
    _reading = next((f for f in ("Source Serif 4", "Noto Serif", "Georgia", "DejaVu Serif")
                     if f in families), "serif")
    _mono = next((f for f in ("IBM Plex Mono", "Iosevka Term", "DejaVu Sans Mono")
                  if f in families), fixed_default.actual("family"))
    ui_default.configure(family=_ui)
    fixed_default.configure(family=_mono)

    _configure_styles(root)


def _configure_styles(root):
    ui_default = font.nametofont("TkDefaultFont", root=root)
    # The combobox list and menus are classic Tk windows, even under ttk.
    for widget in ("*TCombobox*Listbox", "*Menu"):
        for option, value in (("background", palette.rail), ("foreground", palette.ink),
                              ("selectBackground", palette.soft), ("selectForeground", palette.on_selection),
                              ("activeBackground", palette.soft), ("activeForeground", palette.on_selection),
                              ("font", "TkDefaultFont")):
            root.option_add(f"{widget}.{option}", value)
    root.option_add("*Scrollbar.background", palette.line)
    root.option_add("*Scrollbar.activeBackground", palette.muted)
    root.option_add("*Scrollbar.troughColor", palette.paper)
    root.option_add("*highlightColor", palette.accent)
    for widget in ("Frame", "Toplevel", "Label"):
        root.option_add(f"*{widget}.background", palette.rail)
    root.option_add("*Label.foreground", palette.ink)
    for widget in ("Button", "Entry"):
        root.option_add(f"*{widget}.background", palette.surface)
        root.option_add(f"*{widget}.foreground", palette.ink)
        root.option_add(f"*{widget}.highlightBackground", palette.line)
    root.option_add("*Button.activeBackground", palette.soft)
    root.option_add("*Button.activeForeground", palette.on_selection)
    root.option_add("*Entry.insertBackground", palette.ink)

    style = ttk.Style(root)
    if style.theme_use() != "clam":
        style.theme_use("clam")
    style.configure(".", background=palette.rail, foreground=palette.ink, bordercolor=palette.line, lightcolor=palette.rail,
                    darkcolor=palette.rail, troughcolor=palette.paper, selectbackground=palette.soft,
                    selectforeground=palette.on_selection, focuscolor=palette.accent, font="TkDefaultFont")
    style.map(".", background=[("disabled", palette.rail), ("active", palette.surface)],
              foreground=[("disabled", palette.muted)], selectbackground=[("!focus", palette.soft)],
              selectforeground=[("!focus", palette.on_selection)])

    for field in ("TEntry", "TCombobox"):
        style.configure(field, fieldbackground=palette.paper, insertcolor=palette.ink, background=palette.surface,
                        arrowcolor=palette.muted, padding=(5, 3))
        style.map(field, background=[("active", palette.soft), ("!active", palette.surface)],
                  fieldbackground=[("disabled", palette.rail), ("readonly", palette.surface)],
                  foreground=[("disabled", palette.muted), ("readonly", palette.ink)],
                  bordercolor=[("focus", palette.accent)], lightcolor=[("focus", palette.accent)])
    style.configure("ComboboxPopdownFrame", bordercolor=palette.line)

    style.configure("TCheckbutton", indicatorbackground=palette.paper, indicatorforeground=palette.accentInk)
    style.map("TCheckbutton", indicatorbackground=[("disabled", palette.surface), ("selected", palette.accent),
                                                  ("pressed", palette.muted)])
    style.configure("Treeview", background=palette.paper, fieldbackground=palette.paper,
                    rowheight=ui_default.metrics("linespace") + 10)
    style.map("Treeview", background=[("selected", palette.soft)], foreground=[("selected", palette.on_selection)],
              bordercolor=[("focus", palette.accent)])
    style.configure("Treeview.Heading", background=palette.surface, foreground=palette.muted,
                    font=ui_font(10, True), relief="flat", padding=(6, 4))
    library_font = ui_font(11)
    style.configure("Library.Treeview", background=palette.rail, fieldbackground=palette.rail, foreground=palette.ink,
                    lightcolor=palette.rail, darkcolor=palette.rail, bordercolor=palette.rail, borderwidth=1, relief="flat",
                    font=library_font, indent=0,
                    rowheight=max(34, font.Font(root=root, font=library_font).metrics("linespace") + 10))
    style.map("Library.Treeview", background=[("selected", palette.soft)], foreground=[("selected", palette.on_selection)],
              bordercolor=[("focus", palette.accent)])
    style.layout("Library.Treeview.Item", [
        ("Treeitem.padding", {"sticky": "nsew", "children": [
            ("Treeitem.text", {"side": "left", "sticky": "w"})]})])
    style.configure("Library.Treeview.Item", padding=(6, 0))
    style.configure("TNotebook", background=palette.paper, tabmargins=0)
    style.configure("TNotebook.Tab", background=palette.paper, foreground=palette.muted, padding=(12, 5))
    style.map("TNotebook.Tab", background=[("selected", palette.surface), ("active", palette.rail), ("!selected", palette.paper)],
              foreground=[("selected", palette.ink)], lightcolor=[("selected", palette.surface), ("!selected", palette.paper)],
              padding=[("selected", (12, 5))])
    _playback_scale(root, style)
    style.configure("TProgressbar", background=palette.accent, lightcolor=palette.accent, darkcolor=palette.accent,
                    troughcolor=palette.surface, borderwidth=0)
    style.configure("TScrollbar", background=palette.line, lightcolor=palette.line, darkcolor=palette.line,
                    troughcolor=palette.paper, arrowcolor=palette.muted, arrowsize=11)
    style.map("TScrollbar", background=[("pressed", palette.muted), ("active", palette.soft)])


def apply_desktop_palette(root, colors):
    """Apply resolved desktop colors without closing dialogs or losing text selections."""
    old = asdict(palette)
    resolved = {role: colors[role] for role in old}
    if resolved == old:
        return
    for role, value in resolved.items():
        setattr(palette, role, value)
    _configure_styles(root)

    # New widgets read the shared palette. Widgets already on screen retain the
    # colors they were created with, including text tags in the notes reader.
    previous = {}
    for role, value in old.items():
        previous.setdefault(value.lower(), []).append(role)
    color_options = {"background", "foreground", "activebackground", "activeforeground",
                     "disabledbackground", "disabledforeground", "highlightcolor", "highlightbackground",
                     "insertbackground", "readonlybackground", "selectbackground", "selectcolor",
                     "selectforeground", "troughcolor"}
    pending = [root]
    while pending:
        widget = pending.pop()
        pending.extend(widget.winfo_children())
        roles = getattr(widget, "_lecture_palette_roles", {})
        widget._lecture_palette_roles = roles

        def replacement(option, color, tag=None):
            # A desktop can give several roles the same RGB value. Retain the
            # original role across changes so a white page never turns into white
            # button text when the user switches to a dark theme.
            candidates = previous.get(str(color).lower(), ())
            key = (tag, option)
            role = roles.get(key)
            if role not in candidates:
                if not candidates:
                    return None
                if option in {"foreground", "activeforeground", "selectforeground", "insertbackground"}:
                    role = next((r for r in ("ink", "accent", "accentInk", "muted") if r in candidates), candidates[0])
                else:
                    role = candidates[0]
            roles[key] = role
            return resolved[role]

        changes = {}
        for option in color_options.intersection(widget.keys()):
            if color := replacement(option, widget.cget(option)):
                changes[option] = color
        if changes and "selectforeground" in widget.keys() and "selectbackground" in widget.keys():
            if changes.get("selectbackground") == palette.soft:
                changes["selectforeground"] = palette.on_selection
        if changes:
            widget.configure(**changes)
        if isinstance(widget, Text):
            for tag in widget.tag_names():
                changes = {}
                for option in ("foreground", "background"):
                    if color := replacement(option, widget.tag_cget(tag, option), tag):
                        changes[option] = color
                if changes:
                    widget.tag_configure(tag, **changes)
