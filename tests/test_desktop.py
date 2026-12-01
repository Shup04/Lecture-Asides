from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import wave

from lecture_asides.desktop import Desktop
from lecture_asides.library import lock, put_json


class DesktopTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.app = Desktop(self.root / "School Notes")

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires FFmpeg")
    def test_import_and_read_the_actual_export_from_a_separate_process(self):
        self.assertEqual(self.app.list_lectures(), [])
        self.assertFalse(self.app.library.vault.exists())
        media = self.root / "class demo.wav"
        with wave.open(str(media), "wb") as audio:
            audio.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            audio.writeframes(bytes(16000))
        identifier = self.app.import_file(media, title="-3 dB level", course="Audio lab")
        entry, = self.app.list_lectures()
        self.assertEqual((entry.id, entry.title, entry.course, entry.status),
                         (identifier, "-3 dB level", "Audio lab", "ready"))
        self.assertFalse(entry.has_transcript)
        lecture = self.app.library.open(identifier)
        with lock(lecture.media):
            self.assertEqual(self.app.list_lectures()[0].status, "busy")

        self.assertIsNone(self.app.read_page(identifier, "Transcripts"))
        put_json(lecture.state / "transcript.json", [
            {"id": "s0001", "speaker": "Speaker 1", "text": "We submit Monday.", "start": 0, "end": 1},
        ])
        put_json(lecture.state / "analysis.json", {"notes": [], "keynotes": [], "roles": []})
        self.app.notes(identifier)
        self.assertTrue(self.app.list_lectures()[0].has_notes)
        self.assertIn("We submit Monday.", self.app.read_page(identifier, "Transcripts"))
        file = self.app.library.vault / "Notes" / f"{identifier}.md"
        file.write_text("Handwritten note\n")
        self.assertEqual(self.app.read_page(identifier, "Notes"), "Handwritten note\n")

    def test_errors_surface_recovery_information_without_dependency_logs(self):
        with self.assertRaisesRegex(RuntimeError, "Media file does not exist"):
            self.app.import_file(self.root / "missing.mp4")
        result = subprocess.CompletedProcess([], 1, "", "private lecture content\nLecture Asides: Try again later.\n")
        with patch("lecture_asides.desktop.subprocess.run", return_value=result):
            with self.assertRaisesRegex(RuntimeError, "^Try again later.$"):
                self.app.notes("known")

    def test_option_choices_are_forwarded_per_operation(self):
        with patch.object(self.app, "_command", return_value="ok") as call:
            self.app.transcribe("lecture", diarize=False)
            call.assert_called_once_with("transcribe", "lecture", "--no-diarize", progress=None)
            self.app.sync(include_transcripts=False)
            call.assert_called_with("sync", "run")
            self.app.sync(include_transcripts=True)
            call.assert_called_with("sync", "run", "--include-transcripts")
