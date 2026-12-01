import os
from pathlib import Path
import tempfile
import time
import tkinter as tk
import unittest
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

from lecture_asides import obsidian
from lecture_asides.demo import load_demo
from lecture_asides.gui import App


class ObsidianLinks(unittest.TestCase):
    def test_local_and_portable_links_encode_reserved_characters(self):
        with tempfile.TemporaryDirectory() as root:
            vault = Path(root) / "Māori #1 + 2"
            page = vault / "Full notes" / "A&B.md"
            page.parent.mkdir(parents=True)
            page.touch()
            for portable, expected in [
                (False, {"path": [str(page)]}),
                (True, {"vault": [vault.name], "file": ["Full notes/A&B.md"]}),
            ]:
                uri = obsidian.page_uri(vault, page, portable=portable)
                self.assertTrue(uri.startswith("obsidian://open?"))
                self.assertIn("%2F", uri)
                self.assertIn("%20", uri)
                self.assertIn("%2B", uri)
                self.assertIn("%23", uri)
                self.assertNotIn("+", uri)
                self.assertEqual(parse_qs(urlsplit(uri).query), expected)
            with self.assertRaises(FileNotFoundError):
                obsidian.page_uri(vault, vault / "missing.md")

    def test_launch_uses_desktop_handler_and_handles_missing_tools(self):
        uri = "obsidian://open?path=%2Ftmp%2Fnotes.md"
        with patch("lecture_asides.obsidian.subprocess.Popen") as popen:
            for tools, expected in [
                ({"gio": "/bin/gio"}, ["/bin/gio", "open", uri]),
                ({"xdg-open": "/bin/xdg-open"}, ["/bin/xdg-open", uri]),
            ]:
                with patch("lecture_asides.obsidian.shutil.which", side_effect=tools.get):
                    obsidian.launch(uri)
                    self.assertEqual(popen.call_args.args[0], expected)
            with patch("lecture_asides.obsidian.shutil.which", return_value=None):
                with self.assertRaisesRegex(RuntimeError, "xdg-utils"):
                    obsidian.launch(uri)


@unittest.skipUnless(os.environ.get("LECTURE_ASIDES_GUI_TESTS") == "1", "desktop interaction tests are opt-in")
class ObsidianWindow(unittest.TestCase):
    def test_actions_follow_the_selected_page_and_offer_help_on_launch_failure(self):
        with tempfile.TemporaryDirectory() as root:
            window = tk.Tk()
            vault = Path(root) / "Lectures"
            app = App(window, vault)
            try:
                lecture = load_demo(app.desktop.library)
                app.refresh(lecture.id)
                with patch("lecture_asides.gui.obsidian.launch", return_value=Mock(wait=lambda: 0)) as launch:
                    for folder in ("Keynotes", "Notes", "Transcripts"):
                        app.open_tab(folder)
                        app.obsidian_button.invoke()
                        page = vault / folder / f"{lecture.id}.md"
                        self.assertEqual(launch.call_args.args, (obsidian.page_uri(vault, page),))
                        app.copy_obsidian_link()
                        self.assertEqual(window.clipboard_get(), obsidian.page_uri(vault, page, portable=True))
                with patch("lecture_asides.gui.obsidian.launch", return_value=Mock(wait=lambda: 1)), \
                     patch("lecture_asides.gui.messagebox.showerror") as error:
                    app.obsidian_button.invoke()
                    deadline = time.monotonic() + 2
                    while not error.called and time.monotonic() < deadline:
                        window.update()
                        time.sleep(0.01)
                    self.assertIn("link handler", error.call_args.args[1])
                blank = app.desktop.library.create("Unprocessed lecture", "")
                app.refresh(blank.id)
                self.assertEqual(app.obsidian_button.cget("state"), "disabled")
            finally:
                app.close()
