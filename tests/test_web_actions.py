"""Exercise the web workspace against a disposable local desktop controller."""

from dataclasses import asdict
import json
import gc
import os
from pathlib import Path
import tempfile
import tkinter as tk
import unittest
from unittest.mock import patch

from lecture_asides.demo import load_demo
from lecture_asides.desktop import Desktop
from lecture_asides.gui import App
from lecture_asides.theme import apply_desktop_palette, palette
from lecture_asides.web_actions import Workspace


@unittest.skipUnless(os.environ.get("LECTURE_ASIDES_GUI_TESTS") == "1", "desktop interaction tests are opt-in")
class WebWorkspaceTest(unittest.TestCase):
    def setUp(self):
        # Finalize retired Tk windows on the UI thread before starting a worker.
        gc.collect()
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"Tk display unavailable: {exc}")
        self.root.withdraw()
        sandbox = tempfile.TemporaryDirectory()
        self.addCleanup(sandbox.cleanup)
        self.vault = Path(sandbox.name) / "Study"
        self.sample = load_demo(Desktop(self.vault).library)
        self.app = App(self.root, self.vault)
        self.addCleanup(self.app.destroy)
        self.workspace = Workspace(self.app)

    def test_default_remarks_and_explicit_tab_survive_refresh(self):
        state = self.workspace.snapshot()
        self.assertEqual((state["selected"], state["tab"]), (self.sample.id, "Remarks"))
        self.assertIn("Monday at noon", state["page"])
        self.assertTrue(state["materials"])
        self.assertTrue(any(style == "remark-kind" for _, style in state["pageRows"]))
        with patch("lecture_asides.web_actions.list_materials", side_effect=AssertionError("Repeated disk read")):
            self.assertIs(state["pageRows"], self.workspace.snapshot()["pageRows"])
        self.workspace.dispatch("tab", {"tab": "Keynotes"})
        self.app.refresh()
        self.assertEqual(self.workspace.snapshot()["tab"], "Keynotes")
        self.workspace.dispatch("citation", {"segment": "s0003"})
        first = self.workspace.snapshot()["focusedSegment"]
        self.assertEqual(first["id"], "s0003")
        self.workspace.dispatch("citation", {"segment": "s0003"})
        self.assertGreater(self.workspace.snapshot()["focusedSegment"]["nonce"], first["nonce"])
        self.workspace.dispatch("tab", {"tab": "Remarks"})
        self.assertIsNone(self.workspace.snapshot()["focusedSegment"])

    def test_open_new_sample_and_older_lecture(self):
        self.workspace.dispatch("newFolder", {"name": "Physics"})
        self.workspace.dispatch("newLecture", {"title": "Lab 2"})
        self.assertEqual(self.app.folder_members[self.app.selected], "Physics")
        self.assertTrue(self.workspace.snapshot()["canAttachAudio"])
        self.workspace.dispatch("filterFolder", {"folder": None})
        self.workspace.dispatch("select", {"id": self.sample.id})
        self.assertEqual(self.workspace.snapshot()["tab"], "Remarks")

        with patch.object(self.app, "task", side_effect=lambda slot, message, work, done: done(work())):
            self.workspace.dispatch("select", {"id": next(r.id for r in self.app.rows if r.id != self.sample.id)})
            self.workspace.dispatch("sample", {})
        self.assertEqual(self.workspace.snapshot()["tab"], "Remarks")
        self.workspace.dispatch("moveLecture", {"folder": "Physics"})
        self.assertEqual(self.app.folder_members[self.sample.id], "Physics")
        self.app.desktop.page_path(self.sample.id, "Remarks").unlink()
        self.workspace.dispatch("select", {"id": next(r.id for r in self.app.rows if r.id != self.sample.id)})
        self.workspace.dispatch("select", {"id": self.sample.id})
        self.assertEqual(self.workspace.snapshot()["tab"], "Keynotes")

    def test_recording_forms_reuse_native_worker_and_only_expose_key_presence(self):
        self.workspace.dispatch("setupKey", {"key": "example-test-key"})
        snapshot = self.workspace.snapshot()
        self.assertTrue(snapshot["hasApiKey"])
        self.assertNotIn("example-test-key", json.dumps(snapshot))
        with patch.object(self.app, "capture_lecture") as capture:
            self.workspace.dispatch("record", {"title": "Pendulum", "course": "Physics", "device": "fixture"})
            capture.assert_called_once_with("Pendulum", "Physics", "", identifier=None, device="fixture")
        self.workspace.dispatch("newLecture", {"title": "Lab 3"})
        with patch.object(self.app, "capture_lecture") as capture:
            self.workspace.dispatch("record", {"title": ""})
            capture.assert_called_once_with("", "", "", identifier=self.app.selected, device="default")
        with patch.object(self.app, "task", side_effect=lambda slot, message, work, done: done(work())), \
             patch("lecture_asides.web_actions.microphone_check", return_value="Sound detected") as mic:
            self.workspace.dispatch("checkMicrophone", {"device": "fixture"})
        mic.assert_called_once_with("fixture")
        self.assertEqual(self.workspace.snapshot()["micStatus"], "Sound detected")
        for action, payload in (("newFolder", {"name": "bad/path"}), ("select", {"id": "../bad"}),
                                ("filterFolder", {"folder": "/tmp"}), ("shell", {})):
            with self.subTest(action=action), self.assertRaises(ValueError):
                self.workspace.dispatch(action, payload)


    def test_theme_switch_updates_open_dialogs_and_preserves_typed_input(self):
        original = asdict(palette)
        self.addCleanup(apply_desktop_palette, self.root, original)
        win, panel = self.app.dialog("New lecture")
        entry = self.app.field(panel, "Title", "My unsaved title")
        new = {**original, "paper": "#ffffff", "rail": "#fafafa", "ink": "#151515",
               "accent": "#004da3", "accentInk": "#ffffff"}
        apply_desktop_palette(self.root, new)
        self.assertEqual(entry.cget("background"), "#ffffff")
        self.assertEqual(entry.cget("foreground"), "#151515")
        apply_desktop_palette(self.root, original)
        self.assertEqual(entry.cget("background"), original["paper"])
        self.assertEqual(entry.get(), "My unsaved title")
        win.destroy()
