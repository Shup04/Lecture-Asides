"""Follow the operating system's appearance when Tk owns the main window."""

import sys
from tkinter import TclError

from .system_theme import palette as desktop_colors
from .theme import apply_desktop_palette


def windows_colors(native, *, use_light, accent, high_contrast):
    """Keep contrast themes and older Windows system colors intact."""
    if high_contrast:
        return {**native, "soft": native["accent"], "muted": native["ink"]}
    if use_light is False:
        # Legacy Tk system brushes can stay light even when modern Windows apps
        # are dark. Use the Windows app background and the user's DWM accent.
        named = {"paper": "#202020", "ink": "#f3f3f3", "accent": accent or native["accent"]}
    else:
        named = {**native, "accent": accent or native["accent"]}
    return desktop_colors(named, prefer_dark=use_light is False)["colors"]


def _windows_light_mode(registry):
    try:
        path = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
        with registry.OpenKey(registry.HKEY_CURRENT_USER, path) as key:
            value, kind = registry.QueryValueEx(key, "AppsUseLightTheme")
            if kind == registry.REG_DWORD and value in (0, 1):
                return bool(value)
    except OSError:
        pass
    return None


def _read_windows_preferences():
    import ctypes
    from ctypes import wintypes
    import winreg

    class HighContrast(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.UINT), ("dwFlags", wintypes.DWORD), ("scheme", wintypes.LPWSTR)]

    contrast = HighContrast()
    contrast.cbSize = ctypes.sizeof(contrast)
    high_contrast = bool(ctypes.windll.user32.SystemParametersInfoW(
        0x0042, contrast.cbSize, ctypes.byref(contrast), 0) and contrast.dwFlags & 1)
    color, opaque = wintypes.DWORD(), wintypes.BOOL()
    accent = None
    try:
        if ctypes.windll.dwmapi.DwmGetColorizationColor(ctypes.byref(color), ctypes.byref(opaque)) == 0:
            # DWM supplies 0xAARRGGBB, regardless of the native byte order.
            accent = f"#{color.value & 0xFFFFFF:06x}"
    except (OSError, AttributeError):
        pass
    return dict(use_light=_windows_light_mode(winreg), accent=accent, high_contrast=high_contrast)


def _windows_snapshot(root):
    brushes = {"paper": "SystemWindow", "ink": "SystemWindowText", "rail": "SystemButtonFace",
               "line": "SystemButtonShadow", "surface": "SystemButtonFace", "muted": "SystemGrayText",
               "accent": "SystemHighlight", "accentInk": "SystemHighlightText", "soft": "SystemButtonFace"}
    native = {role: "#" + "".join(f"{c // 257:02x}" for c in root.winfo_rgb(name))
              for role, name in brushes.items()}
    return windows_colors(native, **_read_windows_preferences())


def watch(root):
    """Install an appearance observer, returning a cleanup function for gui.main."""
    def close():
        try:
            root.after_cancel(timer)
        except TclError:
            pass
        if observer is not None:
            observer.close()
            window.destroy()

    observer = None
    if root.tk.call("tk", "windowingsystem") == "win32":
        def update():
            nonlocal timer
            apply_desktop_palette(root, _windows_snapshot(root))
            timer = root.after(1800, update)
    elif sys.platform.startswith("linux"):
        try:
            from .web_window import import_gi
            import_gi().require_version("Gtk", "4.0")
            from gi.repository import GLib, Gtk
            if not Gtk.init_check():
                return lambda: None
        except (ImportError, ValueError, OSError):
            return lambda: None
        from .system_theme import DesktopTheme
        window = Gtk.Window()
        observer = DesktopTheme(window, lambda: apply_desktop_palette(root, observer.snapshot()["colors"]))
        apply_desktop_palette(root, observer.snapshot()["colors"])
        context = GLib.MainContext.default()

        def update():
            nonlocal timer
            # Tk owns this loop. A short, bounded pump delivers GTK settings,
            # CSS file monitoring and portal events without mapping a GTK window.
            for _ in range(8):
                if not context.iteration(False):
                    break
            timer = root.after(250, update)
    else:
        return lambda: None
    timer = None
    update()
    return close
