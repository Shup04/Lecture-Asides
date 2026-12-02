import contextlib
from functools import partial
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from lecture_asides.__main__ import main
from lecture_asides.library import Library, get_json, lock, put_json
from lecture_asides.providers import extract_notes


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

    def test_notes_from_unknown_speakers_are_exported_and_cached(self):
        lecture = self.lecture
        segments = [dict(segment, speaker="Unknown") for segment in self.segments]
        put_json(lecture.state / "transcript.json", segments)
        client = Mock()
        client.responses.create.return_value = Mock(status="completed", output_text=json.dumps(self.analysis))
        with patch("lecture_asides.providers.extract_notes", partial(extract_notes, client=client)):
            self.assertEqual(self.cli("notes", lecture.id), 0)
            self.assertEqual(self.cli("notes", lecture.id), 0)
        client.responses.create.assert_called_once()
        self.assertEqual(get_json(lecture.state / "transcript.json"), segments)
        self.assertEqual(get_json(lecture.state / "analysis.json")["roles"], [])
        page = f"{lecture.id}.md"
        self.assertNotIn("Possible speaker roles", (self.vault / "Transcripts" / page).read_text())
        self.assertIn("This section submits Monday.", (self.vault / "Notes" / page).read_text())
        self.assertIn("#^s0002|00:28", (self.vault / "Keynotes" / page).read_text())

    def test_transcript_trash_keeps_recording_notes_and_exact_edited_exports(self):
        lecture = self.lecture
        audio = lecture.media / "audio.mp3"
        audio.write_bytes(b"saved audio")
        with patch("lecture_asides.providers.transcribe", return_value=self.segments) as speech, \
             patch("lecture_asides.providers.extract_notes", return_value=self.analysis) as ai:
            self.assertEqual(self.cli("transcribe", lecture.id), 0)
            self.assertEqual(self.cli("notes", lecture.id), 0)
            export = self.vault / "Transcripts" / f"{lecture.id}.md"
            edited = export.read_bytes() + b"\r\nPersonal correction\r\n"
            export.write_bytes(edited)
            self.assertEqual(self.cli("notes", lecture.id), 0)
            assets = [lecture.state / name for name in ("transcript.json", "analysis.json", "Transcripts.sha256",
                                                         "Transcripts.generated.md")] + [export]
            saved = {path: path.read_bytes() for path in assets}
            preserved = [self.vault / folder / f"{lecture.id}.md" for folder in ("Notes", "Keynotes")] + [audio]
            retained = {path: path.read_bytes() for path in preserved}
            with lock(lecture.state):
                self.assertEqual(self.cli("delete-transcript", lecture.id), 1)
            self.assertEqual(self.cli("delete-transcript", lecture.id), 0)
            self.assertTrue(lecture.has_deleted_transcript)
            self.assertFalse(any(path.exists() for path in saved))
            self.assertEqual({path: path.read_bytes() for path in preserved}, retained)
            self.assertEqual(self.cli("notes", lecture.id), 1)
            self.assertEqual(self.cli("transcribe", lecture.id), 1)
            speech.assert_called_once()
            ai.assert_called_once()
            self.assertEqual(self.cli("restore-transcript", lecture.id), 0)
        self.assertFalse(lecture.has_deleted_transcript)
        self.assertEqual({path: path.read_bytes() for path in assets}, saved)

    def test_partial_deletion_can_restore_and_conflicting_markdown_is_protected(self):
        lecture = self.lecture
        cache = lecture.state / "transcript.json"
        cache.write_bytes(b"[]")
        export = self.vault / "Transcripts" / f"{lecture.id}.md"
        export.write_bytes(b"original")
        unlink = Path.unlink

        def interrupt(path, *args, **kwargs):
            if path == export:
                raise OSError("simulated interruption")
            return unlink(path, *args, **kwargs)

        with patch.object(Path, "unlink", interrupt):
            self.assertEqual(self.cli("delete-transcript", lecture.id), 1)
        self.assertTrue(lecture.has_deleted_transcript)
        self.assertFalse(cache.exists())
        self.assertEqual(export.read_bytes(), b"original")
        self.assertEqual(self.cli("restore-transcript", lecture.id), 0)
        self.assertEqual(cache.read_bytes(), b"[]")
        self.assertEqual(self.cli("delete-transcript", lecture.id), 0)
        export.write_bytes(b"an edit from another device")
        for operation in ("restore-transcript", "delete-transcript"):
            self.assertEqual(self.cli(operation, lecture.id), 1)
            self.assertEqual(export.read_bytes(), b"an edit from another device")
            self.assertFalse(cache.exists())
            self.assertTrue(lecture.has_deleted_transcript)
        export.rename(export.with_suffix(".recovered"))
        self.assertEqual(self.cli("restore-transcript", lecture.id), 0)
        self.assertEqual(export.read_bytes(), b"original")

    def test_delete_refuses_links_and_restores_markdown_only_transcripts(self):
        lecture = self.lecture
        export = self.vault / "Transcripts" / f"{lecture.id}.md"
        outside = self.vault.parent / "another.md"
        outside.write_text("separate file")
        export.symlink_to(outside)
        self.assertEqual(self.cli("delete-transcript", lecture.id), 1)
        self.assertTrue(export.is_symlink())
        self.assertFalse(lecture.has_deleted_transcript)
        export.unlink()
        export.write_text("Markdown-only transcript")
        self.assertEqual(self.cli("delete-transcript", lecture.id), 0)
        self.assertEqual(self.cli("restore-transcript", lecture.id), 0)
        self.assertEqual(export.read_text(), "Markdown-only transcript")

    def test_damaged_archive_does_not_touch_an_active_page(self):
        archive = self.lecture.state / "deleted-transcript.zip"
        archive.write_bytes(b"incomplete archive")
        export = self.vault / "Transcripts" / f"{self.lecture.id}.md"
        export.write_bytes(b"recoverable page")
        for operation in ("delete-transcript", "restore-transcript"):
            self.assertEqual(self.cli(operation, self.lecture.id), 1)
            self.assertEqual(export.read_bytes(), b"recoverable page")
            self.assertEqual(archive.read_bytes(), b"incomplete archive")

    def test_failed_import_discards_only_new_empty_entry(self):
        source = self.vault / "class.mp4"
        source.write_bytes(b"invalid data")
        with patch("lecture_asides.capture.import_media", side_effect=ValueError("no audio")):
            self.assertEqual(self.cli("import", str(source)), 1)
        self.assertEqual([item.id for item in Library(self.vault).lectures()], [self.lecture.id])
        self.assertEqual(source.read_bytes(), b"invalid data")
