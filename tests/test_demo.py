import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from lecture_asides import markdown
from lecture_asides.__main__ import main
from lecture_asides.capture import recording_status
from lecture_asides.demo import load_demo
from lecture_asides.library import Library, get_json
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
