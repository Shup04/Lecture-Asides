from copy import deepcopy
from importlib.resources import files
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from lecture_asides import markdown, materials
from lecture_asides.__main__ import main
from lecture_asides.capture import recording_status
from lecture_asides.demo import load_demo
from lecture_asides.library import Library, get_json, put_json
from lecture_asides.material_matches import page_matches
from lecture_asides.providers import _validate_notes


class DemoTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.library = Library(Path(self.temp.name) / "Vault")

    def test_offline_sample_has_audio_and_grounded_exports(self):
        with patch("subprocess.run", side_effect=AssertionError("Unexpected external command")):
            lecture = load_demo(self.library)
        self.assertTrue(lecture.metadata["demo"])
        self.assertEqual(recording_status(lecture.media), "ready")
        self.assertGreater((lecture.media / "audio.mp3").stat().st_size, 1000)
        segments = get_json(lecture.state / "transcript.json")
        analysis = get_json(lecture.state / "analysis.json")
        _validate_notes(analysis, segments)
        self.assertEqual(len({seg["speaker"] for seg in segments}), 2)
        pages = markdown.note_pages(lecture, segments, analysis)
        pages["Transcripts"] = markdown.transcript_markdown(lecture, segments, analysis)
        for folder, expected in pages.items():
            path = self.library.vault / folder / f"{lecture.id}.md"
            self.assertEqual(path.read_text(), expected)
        self.assertIn("Monday at noon", pages["Keynotes"])

    def test_prepared_slides_and_both_exercises_work_without_remote_or_render_tools(self):
        with patch("subprocess.run", side_effect=AssertionError("Unexpected external command")), \
             patch("lecture_asides.materials._review_image", side_effect=AssertionError("Unexpected API request")):
            lecture = load_demo(self.library)
            item, = materials.list_materials(lecture)
            self.assertEqual((item.title, item.pages), ("Pendulum lab.pdf", 2))
            reviews = materials.analyzed_pages(lecture, item)
            self.assertIn("vertical equilibrium line", reviews[1]["visual"])
            page = materials.analyze_pages(lecture, item, 1, 2, allow_remote=False)
            self.assertIn("![[Materials/", page.read_text())
            indexed = {s["id"]: s for s in get_json(lecture.state / "transcript.json")}
            remarks = get_json(lecture.state / "analysis.json")["remarks"]
            for kind, expected in (("grading", "Q1"), ("exam", "Q2")):
                remark = next(r for r in remarks if r["kind"] == kind)
                match, = page_matches(remark, indexed, [(item, reviews)])
                self.assertEqual((match.page, [p[0] for p in match.problems]), (2, [expected]))
            page.write_text("My diagram commentary.\n")
            load_demo(self.library)
            self.assertEqual(materials.list_materials(lecture), [item])
            self.assertEqual(page.read_text(), "My diagram commentary.\n")
            self.assertIn("Q2", (item.pdf.parent / "notes.generated.md").read_text())
        if shutil.which("pdftoppm"):
            self.assertTrue(materials.preview_page(lecture, item, 1).read_bytes().startswith(b"\x89PNG"))

    def test_only_the_unmodified_original_sample_cache_upgrades(self):
        fixture = json.loads(files("lecture_asides").joinpath("data/physics-lab.json").read_text())
        legacy = {k: deepcopy(fixture["analysis"][k]) for k in ("notes", "roles")}
        legacy["keynotes"] = [{k: entry[k] for k in ("kind", "text", "evidence")} for entry in fixture["analysis"]["remarks"]]
        for alteration in ("none", "analysis", "transcript"):
            with self.subTest(alteration=alteration):
                library = Library(self.library.vault / alteration)
                lecture = library.create("Existing sample", "")
                lecture.metadata.update(sample="physics-lab", demo=True)
                put_json(lecture.state / "lecture.json", lecture.metadata)
                analysis, segments = deepcopy(legacy), deepcopy(fixture["segments"])
                if alteration == "analysis":
                    analysis["keynotes"][0]["text"] = "My revised deadline explanation."
                if alteration == "transcript":
                    segments[0]["text"] += " My transcript correction."
                put_json(lecture.state / "analysis.json", analysis)
                put_json(lecture.state / "transcript.json", segments)
                keynotes = library.vault / "Keynotes" / f"{lecture.id}.md"
                keynotes.write_text("My handwritten summary.\n")
                load_demo(library)
                expected = fixture["analysis"] if alteration == "none" else analysis
                self.assertEqual(get_json(lecture.state / "analysis.json"), expected)
                self.assertEqual(get_json(lecture.state / "transcript.json"), segments)
                self.assertEqual(keynotes.read_text(), "My handwritten summary.\n")
                remarks = library.vault / "Remarks" / f"{lecture.id}.md"
                self.assertEqual(remarks.is_file(), alteration == "none")

    def test_repeat_keeps_handwritten_edits_and_repairs_missing_assets(self):
        lecture = load_demo(self.library)
        note = self.library.vault / "Notes" / f"{lecture.id}.md"
        note.write_text("My own notes\n")
        (lecture.media / "audio.mp3").unlink()
        (lecture.state / "analysis.json").unlink()
        self.assertEqual(load_demo(self.library).id, lecture.id)
        self.assertEqual(len(self.library.lectures()), 1)
        self.assertEqual(note.read_text(), "My own notes\n")
        self.assertTrue((lecture.media / "audio.mp3").is_file())
        self.assertTrue((lecture.state / "Notes.generated.md").is_file())

    def test_reopening_sample_respects_deleted_transcript(self):
        lecture = load_demo(self.library)
        transcript = self.library.vault / "Transcripts" / f"{lecture.id}.md"
        note = self.library.vault / "Notes" / f"{lecture.id}.md"
        transcript.write_text("My corrected transcript\n")
        note.write_text("My own notes\n")
        self.assertEqual(main(["--vault", str(self.library.vault), "delete-transcript", lecture.id]), 0)
        (lecture.media / "audio.mp3").unlink()

        reopened = load_demo(self.library)
        self.assertEqual(reopened.id, lecture.id)
        self.assertTrue(reopened.has_deleted_transcript)
        self.assertFalse(transcript.exists())
        self.assertFalse((lecture.state / "transcript.json").exists())
        self.assertFalse((lecture.state / "analysis.json").exists())
        self.assertTrue((lecture.media / "audio.mp3").is_file())
        self.assertEqual(note.read_text(), "My own notes\n")

        self.assertEqual(main(["--vault", str(self.library.vault), "restore-transcript", lecture.id]), 0)
        self.assertEqual(transcript.read_text(), "My corrected transcript\n")
