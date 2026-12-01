"""Exercise the native window with a disposable vault and synthetic media only."""

import os
from pathlib import Path
import shutil
import tempfile
import time
import tkinter as tk
import unittest
from unittest.mock import patch

from lecture_asides.gui import App, show_setup


@unittest.skipUnless(os.environ.get("LECTURE_ASIDES_GUI_TESTS") == "1", "desktop interaction tests are opt-in")
class WindowTest(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"Tk display unavailable: {exc}")
        sandbox = tempfile.TemporaryDirectory()
        self.addCleanup(sandbox.cleanup)
        self.app = App(self.root, Path(sandbox.name) / "Test Vault")
        self.addCleanup(self.app.close)
        self.root.update_idletasks()

    def wait_for_jobs(self):
        deadline = time.monotonic() + 8
        while self.app.jobs and time.monotonic() < deadline:
            self.root.update()
            time.sleep(0.02)
        self.assertFalse(self.app.jobs)
        self.root.update()

    def test_sample_navigation_and_audio(self):
        self.app.sample()
        self.wait_for_jobs()
        self.assertEqual(self.app.tab, "Keynotes")
        self.assertEqual(len(self.app.rows), 1)
        reader = self.app.reader
        links = [(action, argument) for _, _, action, argument in reader.links]
        self.assertTrue(links)
        action, segment = links[0]
        action(segment)
        self.assertEqual(self.app.tab, "Transcripts")
        self.assertTrue(self.app.reader.text.tag_ranges("target"))
        self.assertIn("Speaker 2", self.app.reader.text.get("1.0", "end"))
        self.app.tabs["Notes"].invoke()
        self.assertIn("Section deadlines", self.app.reader.text.get("1.0", "end"))
        if shutil.which("ffplay") and self.app.player.duration:
            with patch.dict(os.environ, SDL_AUDIODRIVER="dummy"):
                self.app.play_at(11)
                self.assertTrue(self.app.player.playing)
                self.app.toggle_play()
                self.assertFalse(self.app.player.playing)
                self.assertGreaterEqual(self.app.player.position, 11)
                self.app.play_at(self.app.player.duration)
                self.app.toggle_play()
                self.assertTrue(self.app.player.playing)

    def test_setup_and_record_form(self):
        window = show_setup(self.root)
        self.assertTrue(window.winfo_exists())
        self.assertIs(show_setup(self.root), window)
        window.destroy()
        self.app.record_btn.invoke()
        dialogs = [w for w in self.root.winfo_children() if isinstance(w, tk.Toplevel)]
        self.assertEqual(len(dialogs), 1)
        self.assertEqual(dialogs[0].title(), "Record lecture")
        dialogs[0].destroy()
        self.assertFalse(self.app.rows)

    def test_import_and_setup_for_real_audio(self):
        source = Path(__file__).resolve().parents[1] / "lecture_asides/data/physics-lab.mp3"
        if not shutil.which("ffmpeg"):
            self.skipTest("FFmpeg unavailable")
        with patch("lecture_asides.gui.filedialog.askopenfilename", return_value=str(source)):
            self.app.import_btn.invoke()
        form, = [w for w in self.root.winfo_children() if isinstance(w, tk.Toplevel)]
        panel, = form.winfo_children()
        submit, = [w for w in panel.winfo_children() if isinstance(w, tk.Button)]
        submit.invoke()
        self.wait_for_jobs()
        self.assertTrue(self.app.selected)
        self.assertFalse(self.app.row.has_transcript)
        self.assertEqual(self.app.row.status, "ready")
        self.assertTrue((self.app.desktop.library.open(self.app.selected).media / "audio.mp3").is_file())
        with patch("lecture_asides.gui.shutil.which", return_value=None), patch("lecture_asides.gui.show_setup") as setup:
            self.app.transcribe()
        setup.assert_called_once_with(self.root)
