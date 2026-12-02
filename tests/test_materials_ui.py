"""Exercise document-only lecture materials through the native desktop window."""

import gc
import os
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import time
import tkinter as tk
import unittest
from unittest.mock import Mock, patch

from lecture_asides import materials
from lecture_asides.gui import App


@unittest.skipUnless(os.environ.get("LECTURE_ASIDES_GUI_TESTS") == "1", "desktop interaction tests are opt-in")
@unittest.skipUnless(shutil.which("pdfinfo") and shutil.which("pdftoppm"), "page rendering needs Poppler")
class MaterialsWindowTests(unittest.TestCase):
    def setUp(self):
        from test_materials import draw_pdf
        # Dispose retired test windows on Tk's owning thread before an image worker starts.
        gc.collect()

        root_dir = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.source = root_dir / "Thermistor curves.pdf"
        draw_pdf(self.source, count=2)
        self.root = tk.Tk()
        self.app = App(self.root, root_dir / "Vault")
        self.addCleanup(self.app.close)
        self.lecture = self.app.desktop.library.create("Chapter five", "")
        self.app.refresh(self.lecture.id)
        self.root.update()
        self.app.show_materials()
        self.window = self.root.children["materials_" + self.lecture.id]

    def wait(self):
        deadline = time.monotonic() + 8
        while self.app.jobs and time.monotonic() < deadline:
            self.root.update()
            time.sleep(.02)
        self.root.update()
        self.assertFalse(self.app.jobs)

    def attach(self, *, textbook=False):
        with patch("lecture_asides.materials_ui.choose_path", return_value=self.source) as picker:
            (self.window.add_reference if textbook else self.window.add_slides).invoke()
            self.wait()
            self.assertTrue(picker.call_args.kwargs["documents"])
        self.assertEqual(len(self.window.documents), 1)
        self.assertIsNotNone(self.window.original)
        self.assertTrue(self.window.canvas.find_all())

    def test_slides_preview_and_explicit_analysis_of_selected_range(self):
        self.attach()
        self.assertEqual(self.window.last.get(), "2")
        self.window.entry(self.window.first, 2)
        self.app.notes_api_key = "dummy"
        data = dict(title="Thermistor curve", notes=["The curve bends downward."],
                    importance="Worked example.", visual="Voltage is on the vertical axis.",
                    problems=[dict(identifier="5.2", description="Determine the resistance.")])
        with patch("lecture_asides.materials_ui.messagebox.askokcancel", return_value=False) as confirm, \
             patch("lecture_asides.materials._review_image", return_value=data) as recognize, \
             patch.dict(sys.modules, {"openai": Mock()}):
            self.window.analyze_btn.invoke()
            recognize.assert_not_called()
            self.assertIn("2–2", confirm.call_args.args[1])
            confirm.return_value = True
            self.window.analyze_btn.invoke()
            self.wait()
            self.assertEqual(recognize.call_count, 1)
            self.assertEqual(recognize.call_args.args[-1], 2)
            self.assertEqual(self.window.page, 2)
            self.assertIn("Voltage", self.window.page_notes.get("1.0", "end"))
            page = materials.page_notes_path(self.lecture, self.window.material)
            handwritten = page.read_text() + "\nBring the second lab notebook.\n"
            page.write_text(handwritten)
            self.app.notes_api_key = ""
            self.window.analyze_btn.invoke()
            self.wait()
            self.assertEqual(recognize.call_count, 1)
            self.assertEqual(confirm.call_count, 2)
            self.assertEqual(page.read_text(), handwritten)
            draft = self.window.material.source.parent / "notes.generated.md"
            self.assertIn("Revised draft saved", self.window.status.cget("text"))
            self.assertIn(str(draft), self.window.status.cget("text"))
            self.assertIn("Thermistor curve", draft.read_text())
        with patch.object(self.app, "open_obsidian_page") as open_note:
            self.window.open_notes.invoke()
            open_note.assert_called_once_with(page)
        self.window.close()
        self.app.show_materials()
        reopened = self.root.children["materials_" + self.lecture.id]
        self.wait()
        self.assertEqual(reopened.material.title, self.source.name)
        from lecture_asides.materials_ui import show_materials
        self.assertIs(show_materials(self.app, material=reopened.material, page=2), reopened)
        self.wait()
        self.assertEqual(reopened.page, 2)
        self.assertIn("5.2", reopened.page_notes.get("1.0", "end"))
        self.assertFalse((self.lecture.state / "transcript.json").exists())

    def test_textbook_range_validation_missing_key_and_hidden_job(self):
        self.attach(textbook=True)
        self.assertEqual(self.window.last.get(), "1")
        self.window.entry(self.window.last, 999)
        self.window.analyze_btn.invoke()
        self.assertIn("between 1 and 2", self.window.status.cget("text"))
        self.window.entry(self.window.last, 1)
        self.app.notes_api_key = ""
        with patch("lecture_asides.materials_ui.show_setup") as setup, \
             patch("lecture_asides.materials.analyze_pages") as analyze:
            self.window.analyze_btn.invoke()
            setup.assert_called_once_with(self.app)
            analyze.assert_not_called()
        release = threading.Event()
        original = materials.preview_page

        def delayed(*args):
            if not release.wait(3):
                raise RuntimeError("Timed out waiting to test reopen")
            return original(*args)

        with patch("lecture_asides.materials.preview_page", side_effect=delayed):
            self.window.forward.invoke()
            self.window.close()
            self.assertEqual(self.window.state(), "withdrawn")
            self.app.show_materials()
            self.assertNotEqual(self.window.state(), "withdrawn")
            release.set()
            self.wait()
        self.assertEqual(self.window.page, 2)
        self.assertIsNotNone(self.window.original)

    def test_whole_60_slide_deck_and_stopping_after_the_current_page(self):
        from test_materials import draw_pdf

        draw_pdf(self.source, count=60)
        self.attach()
        self.assertEqual((self.window.first.get(), self.window.last.get()), ("1", "60"))
        self.app.notes_api_key = "test-only"
        started, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)

        def recognize(client, image, kind, page):
            started.set()
            if not release.wait(4):
                raise RuntimeError("Timed out waiting for Stop")
            return dict(title=f"Slide {page}", notes=["Studied."], importance="", visual="", problems=[])

        with patch("lecture_asides.materials_ui.messagebox.askokcancel", return_value=True) as confirm, \
             patch("lecture_asides.materials._review_image", side_effect=recognize) as analyze, \
             patch.dict(sys.modules, {"openai": Mock()}):
            self.window.analyze_btn.invoke()
            self.assertIn("60 selected, 60 uncached", confirm.call_args.args[1])
            self.assertTrue(started.wait(3))
            self.assertEqual(self.window.analyze_btn.cget("text"), "Stop after current page")
            self.window.analyze_btn.invoke()
            self.assertTrue(self.window.stop_event.is_set())
            release.set()
            self.wait()
            self.assertEqual(analyze.call_count, 1)
            self.assertIn("stopped", self.window.status.cget("text").lower())
            self.assertEqual(list(self.window.notes), [1])
            self.assertTrue(self.window.public_path.is_file())
            self.window.entry(self.window.last, 2)
            self.window.analyze_btn.invoke()
            self.wait()
            self.assertIn("2 selected, 1 uncached", confirm.call_args.args[1])
            self.assertEqual([call.args[-1] for call in analyze.call_args_list], [1, 2])
