"""Project the desktop's GTK appearance into the lecture reader's semantic colors."""

from pathlib import Path


def _rgb(value):
    return tuple(int(value[i:i + 2], 16) for i in (1, 3, 5))


def _hex(channels):
    return "#" + "".join(f"{min(255, max(0, round(channel))):02x}" for channel in channels)


def _mix(base, overlay, amount):
    return _hex(a + (b - a) * amount for a, b in zip(_rgb(base), _rgb(overlay)))


def _luminance(color):
    channels = [c / 255 for c in _rgb(color)]
    linear = [c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4 for c in channels]
    return sum(channel * weight for channel, weight in zip(linear, (.2126, .7152, .0722)))


def _contrast(one, two):
    a, b = sorted((_luminance(one), _luminance(two)))
    return (b + .05) / (a + .05)


def _readable(color, backgrounds, target):
    def score(candidate):
        return min(_contrast(candidate, bg) for bg in backgrounds)

    if score(color) >= target:
        return color
    end = max(("#000000", "#ffffff"), key=score)
    for step in range(1, 21):
        candidate = _mix(color, end, step / 20)
        if score(candidate) >= target:
            return candidate
    return end


def palette(named, *, prefer_dark=False, high_contrast=False):
    """Use the actual desktop colors and adjust contrast for shared control surfaces."""
    paper = named.get("paper") or ("#1e1e1e" if prefer_dark else "#ffffff")
    contrast = 7 if high_contrast else 4.5
    neutrals = ("#000000", "#ffffff")
    foreground = max(neutrals, key=lambda color: _contrast(paper, color))
    paper = _readable(paper, [foreground], contrast)
    dark = foreground == "#ffffff"
    ink = _readable(named.get("ink") or ("#f0f0f0" if dark else "#242424"), [paper], contrast)
    accent = named.get("accent") or ink
    rail = named.get("rail") or _mix(paper, ink, .045)
    surface = named.get("surface") or _mix(paper, ink, .075)
    soft = _mix(paper, accent, .10 if dark else .075)

    # Some themes use an inverse sidebar that needs its own foreground. The
    # workspace uses shared text roles across panes, so keep such surfaces in range.
    backgrounds = [paper]
    surfaces = []
    for candidate in (rail, surface, soft):
        available = max(min(_contrast(fg, bg) for bg in backgrounds + [candidate]) for fg in neutrals)
        if available < contrast:
            candidate = paper
        surfaces.append(candidate)
        backgrounds.append(candidate)
    rail, surface, soft = surfaces
    ink = _readable(ink, backgrounds, contrast)
    accent = _readable(accent, backgrounds, contrast)
    muted = _readable(_mix(paper, ink, .67), backgrounds, contrast)
    accent_ink = _readable(named.get("accentInk") or paper, [accent], contrast)
    line = named.get("line") or _mix(paper, ink, .24)
    line = _readable(line, [paper, rail], 3 if high_contrast else 1.5)
    return {"scheme": "dark" if dark else "light", "colors": {
        "paper": paper, "ink": ink, "rail": rail, "surface": surface, "soft": soft,
        "accent": accent, "accentInk": accent_ink, "muted": muted, "line": line,
    }}


class DesktopTheme:
    """Observe GTK settings, user stylesheets and the desktop appearance portal."""

    def __init__(self, window, on_change):
        # Keep the classic desktop usable on machines without PyGObject.
        from gi.repository import Gio, GLib, Gtk
        self.Gio, self.GLib, self.Gtk = Gio, GLib, Gtk
        self.window = window
        self.settings = window.get_settings()
        self.on_change = on_change
        self.connections = []
        self.timer = 0
        self.closed = False
        self.provider = None
        self.reload_css = False
        self.portal = None
        self.portal_values = {}
        self.legacy_dark_override = False
        self.cancellable = Gio.Cancellable.new()
        self.config_dir = Path(GLib.get_user_config_dir()) / "gtk-4.0"
        self.css = self.config_dir / "gtk.css"
        self._load_css()

        self.monitor = None
        try:
            file = Gio.File.new_for_path(str(self.config_dir))
            self.monitor = file.monitor_directory(Gio.FileMonitorFlags.WATCH_MOVES, None)
            self.monitor.connect("changed", self._file_changed)
        except GLib.Error:
            pass
        for key in ("gtk-theme-name", "gtk-application-prefer-dark-theme",
                    "gtk-interface-color-scheme", "gtk-interface-contrast", "gtk-accent-color"):
            if self.settings.find_property(key):
                self.connections.append(self.settings.connect(f"notify::{key}", self._schedule))

        self.current = self._resolve()
        # The portal also works on desktops whose GTK backend cannot surface
        # accent or dark-mode preferences. An unavailable portal must not delay startup.
        Gio.DBusProxy.new_for_bus(Gio.BusType.SESSION, Gio.DBusProxyFlags.DO_NOT_LOAD_PROPERTIES,
                                  None, "org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop",
                                  "org.freedesktop.portal.Settings", self.cancellable, self._portal_ready)

    def snapshot(self):
        return self.current

    def _setting(self, key):
        return self.settings.get_property(key) if self.settings.find_property(key) else None

    def _lookup(self, *names, background=None):
        for name in names:
            found, color = self.window.get_style_context().lookup_color(name)
            if found and color and color.alpha > .01:
                value = self._color(color)
                return _mix(background, value, color.alpha) if background and color.alpha < 1 else value
        return None

    @staticmethod
    def _color(color):
        return _hex(component * 255 for component in (color.red, color.green, color.blue))

    def _resolve(self):
        preference = getattr(self._setting("gtk-interface-color-scheme"), "value_nick", "")
        theme_name = (self._setting("gtk-theme-name") or "").lower()
        prefer_dark = (preference == "dark" or self.portal_values.get("color-scheme") == 1
                       or self._setting("gtk-application-prefer-dark-theme") or "dark" in theme_name)
        high_contrast = (getattr(self._setting("gtk-interface-contrast"), "value_nick", "") == "more"
                         or self.portal_values.get("contrast") == 1 or "highcontrast" in theme_name)
        paper = self._lookup("view_bg_color", "window_bg_color", "theme_base_color", "theme_bg_color")
        ink = self._lookup("view_fg_color", "window_fg_color", "theme_text_color", "theme_fg_color")
        accent_setting = self._setting("gtk-accent-color")
        portal_accent = self.portal_values.get("accent-color")
        accent = self._lookup("accent_bg_color")
        if not accent and isinstance(portal_accent, (list, tuple)) and len(portal_accent) == 3:
            if all(isinstance(c, (int, float)) and 0 <= c <= 1 for c in portal_accent):
                accent = _hex(c * 255 for c in portal_accent)
        if not accent:
            # GTK 4.24 reports opaque black on some desktops without an
            # explicit accent. Their theme still defines the selection color.
            gtk_accent = self._color(accent_setting) if accent_setting and accent_setting.alpha > .01 else None
            accent = self._lookup("accent_color") or gtk_accent
            if not accent or accent == "#000000":
                accent = self._lookup("theme_selected_bg_color") or accent
        named = {"paper": paper, "ink": ink, "accent": accent,
                 "accentInk": self._lookup("accent_fg_color", "theme_selected_fg_color"),
                 "surface": self._lookup("popover_bg_color", "card_bg_color", "theme_bg_color"),
                 "rail": self._lookup("sidebar_bg_color", "theme_bg_color"),
                 "line": self._lookup("borders", "sidebar_border_color", background=paper)}
        return palette(named, prefer_dark=prefer_dark, high_contrast=high_contrast)

    def _load_css(self):
        # GTK reads gtk.css at startup. Wallpaper tools rewrite @import-ed
        # colors while a lecture is open. Reload them as GTK CSS so aliases,
        # alpha expressions and symbolic colors retain their native meaning.
        context = self.window.get_style_context()
        if self.provider is not None:
            context.remove_provider(self.provider)
            self.provider = None
        if self.css.is_file():
            self.provider = self.Gtk.CssProvider()
            self.provider.load_from_path(str(self.css))
            context.add_provider(self.provider, self.Gtk.STYLE_PROVIDER_PRIORITY_USER + 1)

    def _file_changed(self, monitor, file, other_file, event):
        if any(item and item.get_basename().endswith(".css") for item in (file, other_file)):
            self.reload_css = True
            self._schedule()

    def _schedule(self, *_):
        if not self.closed and not self.timer:
            self.timer = self.GLib.timeout_add(150, self._refresh)

    def _refresh(self):
        self.timer = 0
        # Older GTK releases do not route portal scheme changes into their
        # theme variant. Select the variant for this process on those desktops.
        interface = self._setting("gtk-interface-color-scheme")
        if getattr(interface, "value_nick", "unsupported") == "unsupported":
            preference = self.portal_values.get("color-scheme")
            key = "gtk-application-prefer-dark-theme"
            if preference in (1, 2) and self._setting(key) != (preference == 1):
                self.settings.set_property(key, preference == 1)
                self.legacy_dark_override = True
            elif preference not in (1, 2) and self.legacy_dark_override:
                self.settings.reset_property(key)
                self.legacy_dark_override = False
        if self.reload_css:
            self._load_css()
            self.reload_css = False
        new = self._resolve()
        if new != self.current:
            self.current = new
            self.on_change()
        return False

    def _portal_ready(self, source, result):
        try:
            proxy = self.Gio.DBusProxy.new_for_bus_finish(result)
        except self.GLib.Error:
            return
        if self.closed:
            return
        self.portal = proxy
        self.portal_signal = proxy.connect("g-signal", self._portal_changed)
        proxy.call("ReadAll", self.GLib.Variant("(as)", (["org.freedesktop.appearance"],)),
                   self.Gio.DBusCallFlags.NONE, 2000, self.cancellable, self._portal_read)

    def _portal_read(self, proxy, result):
        try:
            values, = proxy.call_finish(result).unpack()
        except self.GLib.Error:
            return
        if not self.closed:
            self.portal_values.update(values.get("org.freedesktop.appearance", {}))
            self._schedule()

    def _portal_changed(self, proxy, sender, signal, params):
        if signal == "SettingChanged":
            namespace, name, value = params.unpack()
            if namespace == "org.freedesktop.appearance":
                self.portal_values[name] = value
                self._schedule()

    def close(self):
        self.closed = True
        self.cancellable.cancel()
        if self.timer:
            self.GLib.source_remove(self.timer)
            self.timer = 0
        for connection in self.connections:
            self.settings.disconnect(connection)
        if self.legacy_dark_override:
            self.settings.reset_property("gtk-application-prefer-dark-theme")
        if self.monitor:
            self.monitor.cancel()
        if self.portal:
            self.portal.disconnect(self.portal_signal)
        if self.provider:
            self.window.get_style_context().remove_provider(self.provider)
