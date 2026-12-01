import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from lecture_asides import capture


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
class CaptureTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.lecture = self.directory / "lecture"
        self.lecture.mkdir()

    def test_video_import_and_no_overwrite(self):
        source = self.directory / "example video.mkv"
        subprocess.run(["ffmpeg", "-loglevel", "error",
                        "-f", "lavfi", "-i", "color=size=32x32:duration=1",
                        "-f", "lavfi", "-i", "sine=duration=1",
                        "-c:v", "ffv1", "-c:a", "pcm_s16le", str(source)], check=True)
        audio = capture.import_media(self.lecture, source)
        self.assertEqual(capture.recording_status(self.lecture), "ready")
        result = subprocess.check_output(["ffprobe", "-v", "error", "-show_entries",
                                          "stream=codec_name,channels,sample_rate", "-of", "json", audio])
        self.assertEqual(json.loads(result)["streams"], [
            {"codec_name": "mp3", "sample_rate": "16000", "channels": 1}])
        with self.assertRaises(ValueError):
            capture.import_media(self.lecture, source)
        self.assertTrue(source.exists())

    def test_failed_import_is_retryable(self):
        source = self.directory / "data.txt"
        source.write_text("No audio stream")
        with self.assertRaises(ValueError):
            capture.import_media(self.lecture, source)
        self.assertEqual(capture.recording_status(self.lecture), "empty")
        self.assertEqual(list(self.lecture.iterdir()), [])

    def test_interrupted_file_is_recovered(self):
        partial = self.lecture / ".recording.mp3"
        subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i",
                        "sine=duration=0.5", "-ar", "16000", str(partial)], check=True)
        self.assertEqual(capture.recording_status(self.lecture), "interrupted")
        audio = capture.stop_recording(self.lecture)
        self.assertTrue(audio.is_file())
        self.assertFalse(partial.exists())
        self.assertEqual(capture.recording_status(self.lecture), "ready")

    @unittest.skipUnless(sys.platform == "linux", "Linux pidfd required")
    def test_detached_recording_and_stop_across_processes(self):
        # Start in a short-lived process, as in the CLI. lavfi gives deterministic microphone-free audio.
        # A duration cap ensures that even a failed test cannot leave the synthetic source running.
        snippet = """
import sys
from pathlib import Path
from lecture_asides import capture
capture._microphone_input = lambda device: ["-re", "-f", "lavfi", "-i", "sine=duration=15"]
capture.start_recording(Path(sys.argv[1]))
"""
        subprocess.run([sys.executable, "-B", "-c", snippet, str(self.lecture)], check=True)
        try:
            self.assertEqual(capture.recording_status(self.lecture), "recording")
            with self.assertRaises(ValueError):
                capture.start_recording(self.lecture)
        finally:
            audio = capture.stop_recording(self.lecture)
        self.assertEqual(audio, self.lecture / "audio.mp3")
        self.assertEqual(capture.stop_recording(self.lecture), audio)
        self.assertEqual(capture.recording_status(self.lecture), "ready")

    @unittest.skipUnless(sys.platform == "linux", "Linux pidfd required")
    def test_stale_marker_never_signals_a_reused_pid(self):
        state = self.lecture / ".recorder.json"
        state.write_text(json.dumps({"pid": os.getpid(), "identity": ["old boot", "123"]}))
        self.assertEqual(capture.recording_status(self.lecture), "interrupted")
        with patch.object(capture.signal, "pidfd_send_signal") as send:
            with self.assertRaises(ValueError):
                capture.stop_recording(self.lecture)
            send.assert_not_called()
        self.assertEqual(capture.recording_status(self.lecture), "empty")

    @unittest.skipUnless(sys.platform == "linux", "Linux pidfd required")
    def test_failed_device_does_not_claim_a_recording(self):
        with patch.object(capture, "_microphone_input", return_value=["-f", "lavfi", "-i", "missing_filter"]):
            with self.assertRaises(RuntimeError):
                capture.start_recording(self.lecture)
        self.assertEqual(capture.recording_status(self.lecture), "empty")
