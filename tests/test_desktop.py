import fcntl
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import textwrap
import threading
import time
import unittest
from unittest.mock import patch
import wave

from lecture_asides.desktop import Desktop, TranscriptionCancelled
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
            call.assert_called_once_with("transcribe", "lecture", "--no-diarize", progress=None, cancel_event=None)
            self.app.sync(include_transcripts=False)
            call.assert_called_with("sync", "run")
            self.app.sync(include_transcripts=True)
            call.assert_called_with("sync", "run", "--include-transcripts")

    def test_session_key_only_goes_to_the_notes_child(self):
        result = subprocess.CompletedProcess([], 0, "", "")
        with patch.dict(os.environ, OPENAI_API_KEY="test-only-inherited"), \
             patch("lecture_asides.desktop.subprocess.run", return_value=result) as run:
            self.app.notes("lecture", api_key="test-only-entered")
            self.assertEqual(run.call_args.kwargs["env"]["OPENAI_API_KEY"], "test-only-entered")
            self.assertNotIn("test-only-entered", run.call_args.args[0])
            self.assertEqual(os.environ["OPENAI_API_KEY"], "test-only-inherited")
            self.app.sync()
            self.assertIsNone(run.call_args.kwargs["env"])

    def test_cancel_quiet_model_tree_and_retry_using_original_media(self):
        lecture = self.app.library.create("Cancellation test", "")
        recording = lecture.media / "audio.mp3"
        recording.write_bytes(b"keep this recording")
        tool = self.root / "whisperx"
        tool.write_text(textwrap.dedent("""\
            #!/usr/bin/env python3
            import fcntl, os, signal, subprocess, sys, time
            signal.signal(signal.SIGINT, signal.SIG_IGN)
            with open(os.environ["MODEL_LOCK"], "w") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                subprocess.Popen([sys.executable, "-c", "import time; time.sleep(8)"],
                                 pass_fds=(lock.fileno(),))
                print("Performing transcription...", flush=True)
                time.sleep(8)
        """))
        tool.chmod(0o755)
        model_lock = self.root / "model.lock"
        cancel = threading.Event()

        def stop_after_model_starts(stage, percent):
            if stage == "transcribing":
                cancel.set()

        with patch.dict(os.environ, PATH=f"{self.root}:{os.environ['PATH']}", MODEL_LOCK=str(model_lock)):
            with self.assertRaises(TranscriptionCancelled):
                self.app.transcribe(lecture.id, progress=stop_after_model_starts, cancel_event=cancel)
            self.assertEqual(recording.read_bytes(), b"keep this recording")
            self.assertFalse((lecture.state / "transcript.json").exists())
            with model_lock.open() as handle:
                deadline = time.monotonic() + 1
                while True:
                    try:
                        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except BlockingIOError:
                        if time.monotonic() >= deadline:
                            self.fail("A model worker remained alive after cancellation")
                        time.sleep(0.02)
            tool.write_text(textwrap.dedent("""\
                #!/usr/bin/env python3
                from pathlib import Path
                import json, sys
                out = Path(sys.argv[sys.argv.index("--output_dir") + 1]) / "audio.json"
                out.write_text(json.dumps({"segments": [{"start": 0, "end": 1, "text": "Success"}]}))
            """))
            self.app.transcribe(lecture.id, diarize=False, cancel_event=threading.Event())
        self.assertIn("Success", self.app.read_page(lecture.id, "Transcripts"))
