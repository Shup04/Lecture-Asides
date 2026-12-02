from contextlib import redirect_stderr, redirect_stdout
import gc
from io import StringIO
import os
from pathlib import Path
import shutil
import tempfile
import time
import tkinter as tk
import unittest
from unittest.mock import patch

from lecture_asides import folders, materials
from lecture_asides.__main__ import main
from lecture_asides.library import Library, get_json, put_json
from lecture_asides.speaker_names import export_pages


class FolderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.library = Library(self.tmp / "Vault")

    def cli(self, *args):
        out = StringIO()
        with redirect_stdout(out), redirect_stderr(StringIO()):
            status = main(["--vault", str(self.library.vault), *args])
        return status, out.getvalue().strip()

    def test_nested_folders_keep_edits_and_lecture_citations_when_moved(self):
        self.assertEqual(self.cli("folder", "Semester 1"), (0, "Semester 1"))
        self.assertEqual(self.cli("folder", "Comms", "--parent", "Semester 1"), (0, "Semester 1/Comms"))
        status, key = self.cli("new", "Thermistors", "--folder", "Semester 1/Comms")
        self.assertEqual(status, 0)
        lecture = self.library.open(key)
        root = self.library.vault / "Notes" / "Library"
        path = root / "Semester 1/Comms" / f"{key}.md"
        path.write_text(path.read_text() + "\nRemember the bridge diagram.\n")
        segments = [dict(id="s0001", text="Read the plot.", speaker="Speaker 1", start=0, end=1)]
        export_pages(lecture, segments)
        self.assertIn(f"[[Transcripts/{key}|Transcript]]", path.read_text())
        folders.file_lecture(lecture, "Semester 1")
        self.assertFalse(path.exists())
        self.assertIn("Remember the bridge", (root / "Semester 1" / path.name).read_text())
        self.assertIn("^s0001", (self.library.vault / "Transcripts" / path.name).read_text())
        self.assertEqual(folders.catalog(self.library)[1][key], "Semester 1")
        folders.file_lecture(lecture, "")
        self.assertTrue((root / path.name).is_file())
        self.assertEqual(self.cli("delete-transcript", key)[0], 0)
        self.assertNotIn(f"[[Transcripts/{key}", (root / path.name).read_text())
        self.assertEqual(self.cli("restore-transcript", key)[0], 0)
        self.assertIn(f"[[Transcripts/{key}", (root / path.name).read_text())
        for invalid in ("..", "../bad", "outside/name"):
            with self.assertRaises(ValueError):
                folders.create_folder(self.library, invalid)
        (root / "outside").symlink_to(self.tmp, target_is_directory=True)
        with self.assertRaises(ValueError):
            folders.file_lecture(lecture, "outside")
        self.assertNotIn("outside", folders.catalog(self.library)[0])

    def test_duplicate_index_leaves_primary_lecture_editable(self):
        folders.create_folder(self.library, "Physics")
        lecture = folders.create_lecture(self.library, "Copy of an index", folder="Physics")
        root = self.library.vault / "Notes/Library"
        shutil.copyfile(root / "Physics" / f"{lecture.id}.md", root / f"{lecture.id}.md")
        self.assertNotIn(lecture.id, folders.catalog(self.library)[1])
        export_pages(lecture, [dict(id="s0001", text="Example", start=0, end=2, speaker="Unknown")])
        self.assertTrue((self.library.vault / "Transcripts" / f"{lecture.id}.md").is_file())
        with self.assertRaisesRegex(ValueError, "two lecture indexes"):
            folders.file_lecture(lecture, "")

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("pdfinfo"), "PDF inspection and FFmpeg required")
    def test_deck_and_audio_attach_in_either_order_preserving_same_lecture(self):
        from test_materials import draw_pdf
        pdf = self.tmp / "Chapter.pdf"
        draw_pdf(pdf)
        audio = Path(__file__).resolve().parents[1] / "lecture_asides/data/physics-lab.mp3"
        bad = self.tmp / "broken.mp4"
        bad.write_text("not a recording")
        for deck_first in (True, False):
            lecture = folders.create_lecture(self.library, "Lecture", "Comms")
            if deck_first:
                materials.attach(lecture, pdf)
            self.assertEqual(self.cli("import", str(bad), "--lecture", lecture.id)[0], 1)
            self.assertEqual(self.cli("import", str(audio), "--lecture", lecture.id), (0, lecture.id))
            if not deck_first:
                materials.attach(lecture, pdf)
            self.assertEqual(len(materials.list_materials(lecture)), 1)
            self.assertEqual(self.cli("import", str(audio), "--lecture", lecture.id)[0], 1)
            self.assertTrue((lecture.media / "audio.mp3").is_file())
            index = self.library.vault / "Notes/Library" / f"{lecture.id}.md"
            self.assertIn("Chapter.pdf", index.read_text())
        self.assertEqual(len(self.library.lectures()), 2)

    def test_record_here_reuses_lecture_and_rejects_concurrent_recording(self):
        lecture = folders.create_lecture(self.library, "Slides first")
        with patch("lecture_asides.capture.start_recording") as start:
            self.assertEqual(self.cli("record", "start", "--lecture", lecture.id), (0, lecture.id))
            start.assert_called_once_with(lecture.media, device="default")
            with patch("lecture_asides.__main__.recordings", return_value=[(lecture, "recording")]):
                self.assertEqual(self.cli("record", "start", "--lecture", lecture.id)[0], 1)
            self.assertEqual(start.call_count, 1)

    def test_legacy_upgrade_reuses_completed_analysis_and_recovers_from_failure(self):
        lecture = self.library.create("Existing", "")
        segment = dict(id="s0001", text="Earlier announcement.", speaker="Unknown", start=0, end=2)
        legacy = {"notes": [], "roles": [], "keynotes": [{"kind": "exam", "text": "Earlier announcement.", "evidence": ["s0001"]}]}
        updated = dict(legacy, keynotes=[{"text": "Summary", "evidence": ["s0001"]}], remarks=[])
        put_json(lecture.state / "transcript.json", [segment])
        put_json(lecture.state / "analysis.json", legacy)
        with patch("lecture_asides.providers.extract_notes", side_effect=[RuntimeError("offline"), updated]) as api:
            self.assertEqual(self.cli("notes", lecture.id)[0], 0)
            self.assertEqual(self.cli("notes", lecture.id, "--upgrade")[0], 1)
            self.assertEqual(get_json(lecture.state / "analysis.json"), legacy)
            for _ in range(2):
                self.assertEqual(self.cli("notes", lecture.id, "--upgrade")[0], 0)
            self.assertEqual(api.call_count, 2)
        self.assertEqual(get_json(lecture.state / "analysis-before-remarks.json"), legacy)
        self.assertTrue((self.library.vault / "Remarks" / f"{lecture.id}.md").is_file())

    @unittest.skipUnless(os.environ.get("LECTURE_ASIDES_GUI_TESTS") == "1", "requires isolated desktop")
    def test_create_folder_then_lecture_from_window_and_open_materials(self):
        from lecture_asides.gui import App
        gc.collect()
        root = tk.Tk()
        app = App(root, self.library.vault)
        self.addCleanup(app.close)
        with patch("lecture_asides.gui.simpledialog.askstring", return_value="Comms"):
            app.new_folder()
        self.assertEqual(app.folder_filter, "Comms")
        app.new_lecture()
        form, = [c for c in root.winfo_children() if isinstance(c, tk.Toplevel)]
        frame, = form.winfo_children()
        title, course = [c for c in frame.winfo_children() if c.winfo_class() == "Entry"]
        title.insert(0, "Bridge circuits")
        course.insert(0, "Electronics")
        create, = [c for c in frame.winfo_children() if isinstance(c, tk.Button)]
        create.invoke()
        self.assertEqual(app.row.title, "Bridge circuits")
        self.assertEqual(app.row.course, "Electronics")
        self.assertEqual(folders.catalog(self.library)[1][app.selected], "Comms")
        key = app.selected
        add, = [c for c in app.main.winfo_children() if isinstance(c, tk.Button) and "slides" in c.cget("text")]
        add.invoke()
        self.assertTrue(root.nametowidget("materials_" + key).winfo_exists())
        root.nametowidget("materials_" + key).destroy()
        sample = Path(__file__).resolve().parents[1] / "lecture_asides/data/physics-lab.mp3"
        with patch("lecture_asides.gui.choose_path", return_value=sample):
            app.import_btn.invoke()
            deadline = time.monotonic() + 8
            while app.jobs and time.monotonic() < deadline:
                root.update()
                time.sleep(.03)
        self.assertEqual(app.selected, key)
        self.assertEqual(app.row.status, "ready")
        self.assertEqual(len(app.rows), 1)
        self.assertIn("Remarks", app.tabs)
