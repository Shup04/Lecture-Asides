import contextlib
from io import StringIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from lecture_asides import jobs
from lecture_asides.__main__ import main
from lecture_asides.library import Library, get_json, put_json
from lecture_asides.speaker_names import REVIEW_FILE, export_pages, save_names, speaker_review


class SpeakerNamesTest(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.library = Library(Path(root.name))
        self.lecture = self.library.create("Exam review", "")
        self.segments = [
            dict(id="s0001", speaker="Speaker 1", start=0, end=3, text="Which rooms can we use?"),
            dict(id="s0002", speaker="Speaker 2", start=4, end=8, text="Good question, Brian. Room six."),
        ]
        self.analysis = {"roles": [], "notes": [{"heading": "Exam", "points": [
            {"text": "Speaker 1 raised a question. Brian can use room six.", "evidence": ["s0001", "s0002"]}]}],
            "keynotes": [{"kind": "exam", "text": "Brian can use room six.", "evidence": ["s0002"]}]}
        put_json(self.lecture.state / "transcript.json", self.segments)
        put_json(self.lecture.state / "analysis.json", self.analysis)
        export_pages(self.lecture, self.segments, self.analysis)

    def page(self, folder):
        return self.library.vault / folder / f"{self.lecture.id}.md"

    def test_manual_review_corrects_existing_labels_and_cached_notes_without_inference(self):
        original = speaker_review(self.lecture)
        self.assertEqual(original["suggestions"][0]["name"], "Brian")
        self.assertEqual(original["names"], {})
        save_names(self.lecture, {"Speaker 1": "Brian"})
        self.assertEqual(save_names(self.lecture, {"Speaker 1": "Brian"}, corrections={"Brian": "Ryan"}), [])
        with patch("lecture_asides.providers.extract_notes", side_effect=AssertionError("unexpected paid call")), \
             contextlib.redirect_stdout(StringIO()):
            self.assertEqual(main(["--vault", str(self.library.vault), "notes", self.lecture.id]), 0)
        jobs._export(self.lecture, self.segments)
        for folder in ("Transcripts", "Notes", "Keynotes"):
            page = self.page(folder).read_text()
            self.assertIn("Ryan", page)
            self.assertNotIn("Brian", page)
            self.assertIn("^s0002", page)
        self.assertEqual(speaker_review(self.lecture)["suggestions"][0]["name"], "Ryan")
        self.assertEqual(get_json(self.lecture.state / "transcript.json"), self.segments)
        self.assertEqual(get_json(self.lecture.state / "analysis.json"), self.analysis)
        self.lecture.delete_transcript()
        self.assertFalse((self.lecture.state / REVIEW_FILE).exists())
        self.lecture.restore_transcript()
        self.assertEqual(speaker_review(self.lecture)["names"], {"Speaker 1": "Ryan"})
        save_names(self.lecture, {}, corrections={})
        self.assertIn("Good question, Brian", self.page("Transcripts").read_text())
        self.assertNotIn("Ryan", self.page("Notes").read_text())

    def test_edited_page_kept_and_concurrent_review_cannot_clobber_names(self):
        path = self.page("Notes")
        handwritten = path.read_text() + "\nMy own notes.\n"
        path.write_text(handwritten)
        review = speaker_review(self.lecture)
        drafts = save_names(self.lecture, {"Speaker 2": "Professor"}, previous_names=review["names"])
        self.assertEqual(drafts, [self.lecture.state / "Notes.generated.md"])
        self.assertEqual(path.read_text(), handwritten)
        with self.assertRaisesRegex(ValueError, "Another window"):
            save_names(self.lecture, {"Speaker 2": "Matia"}, previous_names=review["names"])
        self.assertEqual(speaker_review(self.lecture)["names"], {"Speaker 2": "Professor"})
        with self.assertRaises(ValueError):
            save_names(self.lecture, {"Unknown": "Everyone"})

    def test_review_belongs_to_one_lecture_and_speech_only_allows_spelling(self):
        save_names(self.lecture, {"Speaker 1": "Matia"})
        other = self.library.create("Next class", "")
        put_json(other.state / "transcript.json", [dict(self.segments[1], speaker="Unknown")])
        self.assertEqual(speaker_review(other)["speakers"], [])
        save_names(other, {}, corrections={"Brian": "Ryan"})
        page = self.library.vault / "Transcripts" / f"{other.id}.md"
        self.assertIn("Good question, Ryan", page.read_text())
        self.assertNotIn("Matia", page.read_text())
        self.assertIn("Brian", self.page("Transcripts").read_text())

    def test_retry_rebuilds_exports_after_an_interrupted_save(self):
        names = {"Speaker 1": "Brian"}
        save_names(self.lecture, names)
        options = dict(corrections={"Brian": "Ryan"}, previous_names=names, previous_corrections={})
        with patch("lecture_asides.speaker_names.export_pages", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                save_names(self.lecture, names, **options)
        save_names(self.lecture, names, **options)
        self.assertIn("**Ryan**", self.page("Transcripts").read_text())
