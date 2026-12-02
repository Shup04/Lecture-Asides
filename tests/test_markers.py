from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from lecture_asides import capture, markers
from lecture_asides.library import Library


class MarkersTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.library = Library(Path(temp.name) / "Local vault")
        self.lecture = self.library.create("Recording", "")

    def test_same_time_taps_are_serialized_and_replay_with_lead_in(self):
        with patch.object(capture, "recording_position", return_value=38.5):
            with ThreadPoolExecutor(4) as pool:
                taps = list(pool.map(lambda _: markers.add_marker(self.library, self.lecture.id), range(4)))
        self.assertEqual(sorted(mark["number"] for mark in taps), [1, 2, 3, 4])
        self.assertEqual(taps[0]["play_from"], 23.5)
        self.assertEqual(len(markers.list_markers(self.library.open(self.lecture.id))), 4)

    def test_absent_or_finished_recording_does_not_add_a_mark(self):
        self.assertEqual(markers.indicator(self.library), "")
        with self.assertRaisesRegex(ValueError, "Start a lecture"):
            markers.add_marker(self.library)
        self.assertEqual(markers.list_markers(self.lecture), [])

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires FFmpeg")
    def test_detached_encoder_marker_and_indicator_without_a_microphone(self):
        script = """import sys
from pathlib import Path
from lecture_asides import capture
capture._microphone_input = lambda _: ["-re", "-f", "lavfi", "-i", "sine=duration=12"]
capture.start_recording(Path(sys.argv[1]))
"""
        subprocess.run([sys.executable, "-c", script, str(self.lecture.media)], check=True)
        try:
            deadline = time.monotonic() + 3
            while markers.indicator(self.library) == "● 00:00" and time.monotonic() < deadline:
                time.sleep(0.1)
            mark = markers.add_marker(self.library)
            self.assertGreater(mark["seconds"], 0)
            self.assertEqual(mark["play_from"], 0)
            self.assertIn("✓ Mark 1", markers.indicator(self.library))
        finally:
            audio = capture.stop_recording(self.lecture.media)
        self.assertLessEqual(mark["seconds"], capture.audio_duration(audio))
        self.assertEqual(markers.indicator(self.library), "")
        self.assertEqual(markers.list_markers(self.lecture), [mark])

    @unittest.skipUnless(shutil.which("ffmpeg"), "requires FFmpeg")
    def test_mic_preflight_reports_silence_and_tone_without_saving_audio(self):
        for source, expected in [("anullsrc", "Silence"), ("sine=frequency=440", "Sound detected")]:
            with self.subTest(source=source), patch.object(capture, "_microphone_input",
                                                           return_value=["-f", "lavfi", "-i", source]):
                self.assertIn(expected, markers.microphone_check())
        self.assertEqual(list(self.lecture.media.iterdir()), [])
