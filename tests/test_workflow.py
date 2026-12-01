import contextlib
from io import StringIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from lecture_asides.__main__ import main
from lecture_asides.library import Library


class LectureWorkflowTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.vault = Path(temp.name) / "School"
        self.lecture = Library(self.vault).create("Lab 3", "Physics")
        self.segments = [
            {"id": "s0001", "start": 25.0, "end": 28.0, "speaker": "Speaker 1", "text": "Is it Friday?"},
            {"id": "s0002", "start": 28.0, "end": 32.0, "speaker": "Speaker 2", "text": "For my section, it is Monday."},
        ]
        evidence = ["s0001", "s0002"]
        self.analysis = {
            "notes": [{"heading": "Lab submission", "points": [{"text": "This section submits Monday.", "evidence": evidence}]}],
            "keynotes": [{"kind": "deadline", "text": "Monday for this section.", "evidence": evidence}],
            "roles": [{"speaker": "Speaker 2", "role": "instructor", "evidence": ["s0002"]}],
        }

    def cli(self, *args):
        with contextlib.redirect_stdout(StringIO()), contextlib.redirect_stderr(StringIO()):
            return main(["--vault", str(self.vault), *args])

    def test_written_evidence_cached_requests_and_preserved_edits(self):
        with patch("lecture_asides.capture.recording_status", return_value="ready"), \
             patch("lecture_asides.providers.transcribe", return_value=self.segments) as speech, \
             patch("lecture_asides.providers.extract_notes", side_effect=[RuntimeError("offline"), self.analysis]) as ai:
            self.assertEqual(self.cli("transcribe", self.lecture.id), 0)
            path = self.vault / "Transcripts" / f"{self.lecture.id}.md"
            self.assertIn("**Speaker 2**", path.read_text())
            self.assertEqual(self.cli("notes", self.lecture.id), 1)
            self.assertFalse((self.lecture.state / "analysis.json").exists())
            self.assertEqual(self.cli("notes", self.lecture.id), 0)
            self.assertIn("Possible speaker roles", path.read_text())
            keynotes = self.vault / "Keynotes" / f"{self.lecture.id}.md"
            self.assertIn("For my section, it is Monday.", keynotes.read_text())
            self.assertIn("#^s0002|00:28", keynotes.read_text())
            self.assertIn("^s0002", path.read_text())
            edited = keynotes.read_text() + "\nMy own follow-up.\n"
            keynotes.write_text(edited)
            self.assertEqual(self.cli("notes", self.lecture.id), 0)
            self.assertEqual(keynotes.read_text(), edited)
            self.assertTrue((self.lecture.state / "Keynotes.generated.md").is_file())
            self.assertEqual(ai.call_count, 2)
            speech.assert_called_once()

    def test_record_cannot_start_two_microphones(self):
        with patch("lecture_asides.capture.recording_status", return_value="recording"), \
             patch("lecture_asides.capture.start_recording") as start:
            self.assertEqual(self.cli("record", "start", "--title", "Second capture"), 1)
            start.assert_not_called()
        self.assertEqual(len(Library(self.vault).lectures()), 1)

    def test_failed_import_discards_only_new_empty_entry(self):
        source = self.vault / "class.mp4"
        source.write_bytes(b"invalid data")
        with patch("lecture_asides.capture.import_media", side_effect=ValueError("no audio")):
            self.assertEqual(self.cli("import", str(source)), 1)
        self.assertEqual([item.id for item in Library(self.vault).lectures()], [self.lecture.id])
        self.assertEqual(source.read_bytes(), b"invalid data")
