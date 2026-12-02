import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from lecture_asides.system_theme import _contrast, palette


class DesktopColorsTest(unittest.TestCase):
    def test_preserves_wallpaper_palette_when_readable(self):
        colors = dict(paper="#19161f", rail="#27212f", ink="#eee8f2",
                      accent="#c8a8f0", accentInk="#251c30")
        theme = palette(colors)
        self.assertEqual(theme["scheme"], "dark")
        for key, value in colors.items():
            self.assertEqual(theme["colors"][key], value)

    def test_light_dark_and_high_contrast_fallbacks(self):
        for dark in (True, False):
            theme = palette({"accent": "#aaaaaa"}, prefer_dark=dark, high_contrast=True)
            self.assertEqual(theme["scheme"], "dark" if dark else "light")
            colors = theme["colors"]
            for bg in ("rail", "paper", "surface", "soft"):
                for fg in ("ink", "muted", "accent"):
                    self.assertGreaterEqual(_contrast(colors[fg], colors[bg]), 7)
            self.assertGreaterEqual(_contrast(colors["accentInk"], colors["accent"]), 7)
            self.assertGreaterEqual(_contrast(colors["line"], colors["paper"]), 3)

    def test_mixed_chrome_keeps_text_legible(self):
        theme = palette({"paper": "#ffffff", "rail": "#000000", "accent": "#eeeeee"})
        colors = theme["colors"]
        for key in ("ink", "accent", "muted"):
            for bg in ("paper", "rail", "surface", "soft"):
                self.assertGreaterEqual(_contrast(colors[key], colors[bg]), 4.5)

    @unittest.skipUnless(os.environ.get("LECTURE_ASIDES_GUI_TESTS") == "1", "desktop tests are opt-in")
    def test_live_imported_gtk_colors(self):
        with tempfile.TemporaryDirectory() as name:
            config = Path(name)
            target = config / "gtk-4.0"
            target.mkdir()
            (target / "gtk.css").write_text('@import url("lecture-colors.css");\n')
            (target / "lecture-colors.css").write_text(
                "@define-color view_bg_color #171820;\n@define-color accent_bg_color #c4a4e4;\n")
            # A separate process guarantees GTK reads only the temporary config,
            # even when other desktop tests have initialized GLib in this interpreter.
            command = [sys.executable, "-c", """
from pathlib import Path
import os, time
import gi
gi.require_version('Gtk', '4.0')
from gi.repository import Gtk, GLib
from lecture_asides.system_theme import DesktopTheme
window = Gtk.Window()
changed = []
theme = DesktopTheme(window, lambda: changed.append(theme.snapshot()))
assert theme.snapshot()['colors']['paper'] == '#171820', theme.snapshot()
assert theme.snapshot()['colors']['accent'] == '#c4a4e4', theme.snapshot()
path = Path(os.environ['XDG_CONFIG_HOME']) / 'gtk-4.0/lecture-colors.css'
replacement = path.with_suffix('.new')
replacement.write_text('@define-color view_bg_color #fafafa;\\n@define-color accent_bg_color #34567a;\\n')
replacement.replace(path)
deadline = time.monotonic() + 3
context = GLib.MainContext.default()
while time.monotonic() < deadline and not any(t['scheme'] == 'light' for t in changed):
    context.iteration(False)
    time.sleep(.01)
assert changed and changed[-1]['colors']['accent'] == '#34567a', (changed, theme.snapshot())
theme.close()
window.destroy()
"""]
            try:
                import gi
                gi.require_version("Gtk", "4.0")
            except (ImportError, ValueError):
                self.skipTest("GTK 4 is optional for the classic reader")
            subprocess.run(command, env={**os.environ, "XDG_CONFIG_HOME": str(config)}, check=True, timeout=9)
