"""Appearance fallbacks for the desktop window when WebKit is unavailable."""

import os
import sys
import tkinter as tk
import unittest
from unittest.mock import MagicMock

from lecture_asides.classic_theme import _windows_light_mode, watch, windows_colors


class ClassicThemeTests(unittest.TestCase):
    native = {"paper": "#ffffff", "ink": "#000000", "rail": "#efefef", "surface": "#efefef",
              "line": "#555555", "muted": "#666666", "accent": "#1133bb",
              "accentInk": "#ffffff", "soft": "#efefef"}

    def test_windows_registry_and_dwm_accent(self):
        registry = MagicMock()
        registry.REG_DWORD = 4
        registry.QueryValueEx.return_value = (0, 4)
        dark = windows_colors(self.native, use_light=_windows_light_mode(registry),
                              accent="#eb9048", high_contrast=False)
        self.assertEqual(dark["paper"], "#202020")
        self.assertEqual(dark["accent"], "#eb9048")
        registry.QueryValueEx.return_value = (1, 4)
        self.assertTrue(_windows_light_mode(registry))
        registry.OpenKey.side_effect = FileNotFoundError
        light = windows_colors(self.native, use_light=_windows_light_mode(registry),
                               accent=None, high_contrast=False)
        self.assertEqual(light["paper"], self.native["paper"])
        self.assertEqual(light["accent"], self.native["accent"])

    def test_high_contrast_uses_system_highlight_instead_of_dwm(self):
        theme = windows_colors(self.native, use_light=False, accent="#eb9048", high_contrast=True)
        self.assertEqual(theme["paper"], self.native["paper"])
        self.assertEqual(theme["accent"], self.native["accent"])
        self.assertEqual(theme["accentInk"], self.native["accentInk"])
        self.assertEqual(theme["soft"], self.native["accent"])

    @unittest.skipUnless(sys.platform.startswith("linux") and os.environ.get("LECTURE_ASIDES_GUI_TESTS") == "1",
                         "requires a private Linux desktop")
    def test_classic_tk_observes_gtk_without_webkit(self):
        from dataclasses import asdict
        from lecture_asides.theme import apply_desktop_palette, configure, palette
        from lecture_asides.web_window import import_gi
        try:
            import_gi().require_version("Gtk", "4.0")
            root = tk.Tk()
        except (ImportError, ValueError, tk.TclError) as exc:
            self.skipTest(str(exc))
        root.withdraw()
        self.addCleanup(root.destroy)
        configure(root)
        initial = asdict(palette)
        self.addCleanup(apply_desktop_palette, root, initial)
        root.configure(background=palette.paper)
        had_webkit = "gi.repository.WebKit" in sys.modules
        close = watch(root)
        self.addCleanup(close)
        root.update()
        self.assertEqual(root.cget("background"), palette.paper)
        self.assertEqual("gi.repository.WebKit" in sys.modules, had_webkit)
