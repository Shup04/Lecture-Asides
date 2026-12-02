import json
import os
from pathlib import Path
import select
import signal
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from unittest.mock import patch

from lecture_asides import jobs
from lecture_asides.library import Library, get_json, put_json


class QueueTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.lib = Library(self.root / "Sample vault")
        self.events = self.root / "events"
        self.events.touch()
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        tool = bin_dir / "whisperx"
        tool.touch(mode=0o755)
        (bin_dir / "python").symlink_to(sys.executable)
        module = self.root / "whisperx"
        module.mkdir()
        (module / "__init__.py").write_text(textwrap.dedent("""\
            import os, time
            from pathlib import Path
            root = Path(os.environ["QUEUE_FIXTURE"])
            def mark(stage):
                with (root / "events").open("a") as f:
                    f.write(stage + "\\n")
            def load_audio(media):
                return media
            def load_model(*args, **kwargs):
                class Speech:
                    def transcribe(self, audio, *, progress_callback, **kw):
                        mark("speech")
                        progress_callback(50)
                        return {"language":"en", "segments":[{"start":0, "end":3, "text":"Friday? Monday."}]}
                return Speech()
            def load_align_model(*args):
                mark("align")
                return None, None
            def align(segments, model, metadata, audio, device):
                return {"word_segments":[{"word":"Friday?", "start":0, "end":1},
                                         {"word":"Monday.", "start":1, "end":3}]}
        """))
        (module / "diarize.py").write_text(textwrap.dedent("""\
            import json, os, time
            from pathlib import Path
            from . import mark, root
            class DiarizationPipeline:
                def __init__(self, **kw):
                    pass
                def __call__(self, audio):
                    mark("speakers")
                    # Capture only disposable test process identities for the interruption test.
                    guard = os.getppid()
                    parent = int(Path(f"/proc/{guard}/stat").read_text().rsplit(")", 1)[1].split()[1])
                    (root / "pids").write_text(json.dumps([parent, guard, os.getpid()]))
                    deadline = time.monotonic() + 9
                    while not (root / "release").exists() and time.monotonic() < deadline:
                        time.sleep(.03)
                    if not (root / "release").exists() or (root / "fail").exists():
                        raise RuntimeError("synthetic speaker failure")
            def assign_word_speakers(speakers, payload):
                words = payload["segments"][0]["words"]
                words[0]["speaker"], words[1]["speaker"] = "A", "B"
                return payload
        """))
        env = patch.dict(os.environ, QUEUE_FIXTURE=tmp.name, PYTHONPATH=tmp.name,
                         PATH=str(bin_dir) + os.pathsep + os.environ["PATH"])
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(self.stop_jobs)

    def stop_jobs(self):
        (self.root / "release").touch()
        for row in jobs.list_jobs(self.lib):
            if row["status"] in jobs.ACTIVE:
                jobs.cancel(self.lib, row["lecture_id"])
                self.wait(row["lecture_id"], lambda job: job["status"] not in jobs.ACTIVE)

    def lecture(self, title):
        lecture = self.lib.create(title, "Synthetic course")
        (lecture.media / "audio.mp3").write_bytes(b"fixture")
        return lecture

    def wait(self, identifier, condition, timeout=7):
        end = time.monotonic() + timeout
        row = None
        while time.monotonic() < end:
            row = next((row for row in jobs.list_jobs(self.lib) if row["lecture_id"] == identifier), None)
            if row and condition(row):
                return row
            time.sleep(.035)
        self.fail(f"Timed out waiting for {identifier}: {row}")

    def cli(self, *args):
        return subprocess.run([sys.executable, "-m", "lecture_asides", "--vault", str(self.lib.vault), *args],
                              capture_output=True, text=True, timeout=5)

    def test_empty_status_and_resume_do_not_create_vault(self):
        self.assertEqual(jobs.list_jobs(self.lib), [])
        jobs.resume(self.lib)
        self.assertFalse(self.lib.vault.exists())

    def test_speech_is_readable_until_speaker_only_retry_and_trash_roundtrip(self):
        lecture = self.lecture("Retry")
        self.assertEqual(self.cli("queue", "add", lecture.id).returncode, 0)
        self.wait(lecture.id, lambda j: j["stage"] == "diarizing" and j["speech_ready"])
        transcript = lecture.state / "transcript.json"
        plain = get_json(transcript)
        self.assertEqual(plain[0]["text"], "Friday? Monday.")
        exported = self.lib.vault / "Transcripts" / f"{lecture.id}.md"
        self.assertIn("^s0001", exported.read_text())
        self.assertNotEqual(self.cli("delete-transcript", lecture.id).returncode, 0)
        self.assertNotEqual(self.cli("transcribe", lecture.id).returncode, 0)
        # Earlier links into the speech transcript survive the speaker upgrade.
        put_json(lecture.state / "analysis.json", {"roles": [], "notes": [],
                 "keynotes": [{"kind":"deadline", "text":"Monday.", "evidence":["s0001"]}]})
        self.assertEqual(self.cli("notes", lecture.id).returncode, 0)
        (self.root / "fail").touch()
        (self.root / "release").touch()
        self.wait(lecture.id, lambda j: j["status"] == "failed")
        (self.root / "fail").unlink()
        jobs.enqueue(self.lib, lecture.id, True)
        self.wait(lecture.id, lambda j: j["status"] == "completed")
        self.assertEqual(self.events.read_text().splitlines(), ["speech", "align", "speakers", "speakers"])
        labeled, = get_json(transcript)
        self.assertEqual({k: labeled[k] for k in plain[0]}, plain[0])
        self.assertEqual([turn["speaker"] for turn in labeled["turns"]], ["Speaker 1", "Speaker 2"])
        self.assertIn("**Speaker 2**", exported.read_text())
        self.assertIn("#^s0001", (self.lib.vault / "Keynotes" / f"{lecture.id}.md").read_text())
        self.assertEqual(self.cli("delete-transcript", lecture.id).returncode, 0)
        self.assertFalse((lecture.state / jobs.SPEECH).exists())
        self.assertFalse((lecture.state / jobs.ALIGNMENT).exists())
        self.assertEqual(self.cli("restore-transcript", lecture.id).returncode, 0)
        self.assertTrue((lecture.state / jobs.ALIGNMENT).is_file())

    def test_duplicate_submissions_cancel_and_next_job_continues_after_client_exit(self):
        first = self.lecture("First")
        second = self.lecture("Second")
        self.assertEqual(self.cli("queue", "add", first.id).returncode, 0)
        self.wait(first.id, lambda j: j["stage"] == "diarizing")
        jobs.enqueue(self.lib, first.id)
        jobs.enqueue(self.lib, second.id, False)
        row = self.wait(second.id, lambda j: j["status"] == "queued")
        self.assertFalse(row["speech_ready"])
        jobs.cancel(self.lib, first.id)
        self.wait(first.id, lambda j: j["status"] == "cancelled")
        self.wait(second.id, lambda j: j["status"] == "completed")
        self.assertTrue((first.state / "transcript.json").is_file())
        self.assertEqual(self.events.read_text().splitlines().count("speech"), 2)

    def test_plain_upgrade_preserves_handwritten_page_and_legacy_transcript(self):
        lecture = self.lecture("Upgrade")
        jobs.enqueue(self.lib, lecture.id, False)
        self.wait(lecture.id, lambda j: j["status"] == "completed")
        export = self.lib.vault / "Transcripts" / f"{lecture.id}.md"
        export.write_text(export.read_text() + "My correction\n")
        (self.root / "release").touch()
        jobs.enqueue(self.lib, lecture.id, True)
        self.wait(lecture.id, lambda j: j["status"] == "completed")
        self.assertEqual(self.events.read_text().splitlines(), ["speech", "align", "speakers"])
        self.assertTrue(export.read_text().endswith("My correction\n"))
        self.assertIn("**Speaker 2**", (lecture.state / "Transcripts.generated.md").read_text())
        legacy = self.lecture("Older transcript")
        put_json(legacy.state / "transcript.json", get_json(lecture.state / "transcript.json"))
        with self.assertRaisesRegex(ValueError, "already has a saved transcript"):
            jobs.enqueue(self.lib, legacy.id)

    def test_worker_crash_stops_engine_and_resume_reuses_saved_speech(self):
        lecture = self.lecture("Recover")
        jobs.enqueue(self.lib, lecture.id)
        self.wait(lecture.id, lambda j: j["stage"] == "diarizing" and (self.root / "pids").exists())
        worker, guard, model = json.loads((self.root / "pids").read_text())
        self.assertIn(os.fsencode(self.lib.vault), Path(f"/proc/{worker}/cmdline").read_bytes().split(b"\0"))
        fd = os.pidfd_open(worker)
        try:
            waiter = select.poll()
            waiter.register(fd, select.POLLIN)
            signal.pidfd_send_signal(fd, signal.SIGKILL)
            self.assertTrue(waiter.poll(2000))
        finally:
            os.close(fd)
        (self.root / "release").touch()
        jobs.resume(self.lib)
        self.wait(lecture.id, lambda j: j["status"] == "completed")
        for pid in (guard, model):
            proc = Path(f"/proc/{pid}/stat")
            if proc.exists():
                self.assertIn(proc.read_text().rsplit(")", 1)[1].split()[0], ("X", "Z"))
        self.assertEqual(self.events.read_text().splitlines(), ["speech", "align", "speakers", "speakers"])
        self.assertEqual(list((self.lib.state / jobs.WORK).iterdir()), [])
