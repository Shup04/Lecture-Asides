"""Colors and type shared by the desktop reader and its tools."""

from tkinter import PhotoImage, font, ttk

BG = "#191d1c"
SIDE = "#202523"
SURFACE = "#292f2c"
BORDER = "#3c4540"
TEXT = "#e6e9e4"
MUTED = "#a9b3ac"
ACCENT = "#b4d2bd"
SELECT = "#34433a"
INK = "#17251c"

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
    if "Playback.slider" in style.element_names():
        return
    unit = root.winfo_fpixels("1i") / 96

    def px(value):
        return round(value * unit)

    def box(image, color, x1, y1, x2, y2):
        image.put(color, to=(px(x1), px(y1), px(x2), px(y2)))

    track = PhotoImage(master=root, width=px(4), height=px(24))
    box(track, "#707d74", 0, 11, 4, 13)

    def thumb(color, focused=False):
        image = PhotoImage(master=root, width=px(20), height=px(24))
        if focused:
            box(image, ACCENT, 4, 2, 16, 22)
            box(image, SIDE, 5, 3, 15, 21)
        box(image, color, 7, 6, 13, 18)
        box(image, color, 8, 5, 12, 19)
        return image

    normal, active, focused, disabled = thumb(ACCENT), thumb(TEXT), thumb(ACCENT, True), thumb(MUTED)
    root._playback_images = (track, normal, active, focused, disabled)
    style.element_create("Playback.trough", "image", track, sticky="ew")
    style.element_create("Playback.slider", "image", normal, ("disabled", disabled),
                         ("focus", focused), ("active", active))
    style.layout("Horizontal.TScale", [
        ("Playback.trough", {"sticky": "nsew", "children": [
            ("Playback.slider", {"side": "left", "sticky": ""})]})])
    style.configure("Horizontal.TScale", background=SIDE)
    style.map("Horizontal.TScale", background=[("active", SIDE), ("disabled", SIDE)])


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

    # The combobox list and menus are classic Tk windows, even under ttk.
    for widget in ("*TCombobox*Listbox", "*Menu"):
        for option, value in (("background", SIDE), ("foreground", TEXT),
                              ("selectBackground", SELECT), ("selectForeground", TEXT),
                              ("activeBackground", SELECT), ("activeForeground", TEXT),
                              ("font", "TkDefaultFont")):
            root.option_add(f"{widget}.{option}", value)
    root.option_add("*Scrollbar.background", BORDER)
    root.option_add("*Scrollbar.activeBackground", MUTED)
    root.option_add("*Scrollbar.troughColor", BG)
    root.option_add("*highlightColor", ACCENT)
    for widget in ("Frame", "Toplevel", "Label"):
        root.option_add(f"*{widget}.background", SIDE)
    root.option_add("*Label.foreground", TEXT)
    for widget in ("Button", "Entry"):
        root.option_add(f"*{widget}.background", SURFACE)
        root.option_add(f"*{widget}.foreground", TEXT)
        root.option_add(f"*{widget}.highlightBackground", BORDER)
    root.option_add("*Button.activeBackground", SELECT)
    root.option_add("*Button.activeForeground", TEXT)
    root.option_add("*Entry.insertBackground", TEXT)

    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure(".", background=SIDE, foreground=TEXT, bordercolor=BORDER, lightcolor=SIDE,
                    darkcolor=SIDE, troughcolor=BG, selectbackground=SELECT,
                    selectforeground=TEXT, focuscolor=ACCENT, font="TkDefaultFont")
    style.map(".", background=[("disabled", SIDE), ("active", SURFACE)],
              foreground=[("disabled", MUTED)], selectbackground=[("!focus", SELECT)],
              selectforeground=[("!focus", TEXT)])

    for field in ("TEntry", "TCombobox"):
        style.configure(field, fieldbackground=BG, insertcolor=TEXT, background=SURFACE,
                        arrowcolor=MUTED, padding=(5, 3))
        style.map(field, background=[("active", SELECT), ("!active", SURFACE)],
                  fieldbackground=[("disabled", SIDE), ("readonly", SURFACE)],
                  foreground=[("disabled", MUTED), ("readonly", TEXT)],
                  bordercolor=[("focus", ACCENT)], lightcolor=[("focus", ACCENT)])
    style.configure("ComboboxPopdownFrame", bordercolor=BORDER)

    style.configure("TCheckbutton", indicatorbackground=BG, indicatorforeground=INK)
    style.map("TCheckbutton", indicatorbackground=[("disabled", SURFACE), ("selected", ACCENT),
                                                  ("pressed", MUTED)])
    style.configure("Treeview", background=BG, fieldbackground=BG,
                    rowheight=ui_default.metrics("linespace") + 10)
    style.map("Treeview", background=[("selected", SELECT)], foreground=[("selected", TEXT)],
              bordercolor=[("focus", ACCENT)])
    style.configure("Treeview.Heading", background=SURFACE, foreground=MUTED,
                    font=ui_font(10, True), relief="flat", padding=(6, 4))
    library_font = ui_font(11)
    style.configure("Library.Treeview", background=SIDE, fieldbackground=SIDE, foreground=TEXT,
                    lightcolor=SIDE, darkcolor=SIDE, bordercolor=SIDE, borderwidth=1, relief="flat",
                    font=library_font, indent=0,
                    rowheight=max(34, font.Font(root=root, font=library_font).metrics("linespace") + 10))
    style.map("Library.Treeview", background=[("selected", SELECT)], foreground=[("selected", TEXT)],
              bordercolor=[("focus", ACCENT)])
    style.layout("Library.Treeview.Item", [
        ("Treeitem.padding", {"sticky": "nsew", "children": [
            ("Treeitem.text", {"side": "left", "sticky": "w"})]})])
    style.configure("Library.Treeview.Item", padding=(6, 0))
    style.configure("TNotebook", background=BG, tabmargins=0)
    style.configure("TNotebook.Tab", background=BG, foreground=MUTED, padding=(12, 5))
    style.map("TNotebook.Tab", background=[("selected", SURFACE), ("active", SIDE), ("!selected", BG)],
              foreground=[("selected", TEXT)], lightcolor=[("selected", SURFACE), ("!selected", BG)],
              padding=[("selected", (12, 5))])
    _playback_scale(root, style)
    style.configure("TProgressbar", background=ACCENT, lightcolor=ACCENT, darkcolor=ACCENT,
                    troughcolor=SURFACE, borderwidth=0)
    style.configure("TScrollbar", background=BORDER, lightcolor=BORDER, darkcolor=BORDER,
                    troughcolor=BG, arrowcolor=MUTED, arrowsize=11)
    style.map("TScrollbar", background=[("pressed", MUTED), ("active", SELECT)])
