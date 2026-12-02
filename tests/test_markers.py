from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from io import StringIO
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from lecture_asides import capture, markers
from lecture_asides.library import Library


class DesktopMarkerInstallTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        env = {"PATH": os.environ["PATH"]}
        for name in ("CONFIG", "DATA", "STATE", "CACHE", "RUNTIME"):
            suffix = "DIR" if name == "RUNTIME" else "HOME"
            path = self.home / name.lower()
            path.mkdir(mode=0o700)
            env[f"XDG_{name}_{suffix}"] = str(path)
        self.enterContext(patch.dict(os.environ, env, clear=True))
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        self.config = self.home / "config"
        (self.config / "hypr").mkdir()
        self.hypr = self.config / "hypr/hyprland.lua"
        self.installer = runpy.run_path(str(Path(__file__).resolve().parents[1] / "integrations/install-desktop.py"))

    @unittest.skipUnless(shutil.which("noctalia"), "requires Noctalia 5")
    def test_offline_install_preserves_other_widgets_and_existing_shortcuts_on_repeat(self):
        existing = 'hl.bind("SUPER + B", hl.dsp.exec_cmd("browser"))\n'
        self.hypr.write_text(existing)
        (self.config / "noctalia").mkdir()
        (self.config / "noctalia/bar.toml").write_text('[bar.default]\ncenter = ["clock", "network"]\n')
        for _ in range(2):
            self.installer["install"](offline=True)
        self.assertEqual(self.hypr.read_text().count(self.installer["LUA_BIND"]), 1)
        self.assertTrue(self.hypr.read_text().startswith(existing))
        self.assertTrue((self.home / ".local/bin/lecture-asides-control").is_file())
        config = self.installer["effective"]()
        self.assertEqual(config["bar"]["default"]["center"], ["clock", "network", self.installer["WIDGET"]])
        self.assertEqual(config["plugins"]["enabled"].count(self.installer["PLUGIN"]), 1)

    def test_conflicting_shortcut_leaves_existing_configuration_intact(self):
        self.hypr.write_text('hl.bind("SUPER + SHIFT + B", hl.dsp.exec_cmd("browser"))\n')
        defaults = {"bar": {"order": ["default"], "default": {"start": [], "center": [], "end": []}},
                    "plugins": {"enabled": []}}
        with patch.dict(self.installer["install"].__globals__, effective=lambda: defaults):
            with self.assertRaisesRegex(ValueError, "already assigned"):
                self.installer["install"](offline=True)
        self.assertEqual(len(self.hypr.read_text().splitlines()), 1)
        self.assertFalse((self.home / ".local/bin/lecture-asides-control").exists())

    @unittest.skipUnless(shutil.which("noctalia"), "requires Noctalia 5")
    def test_offline_install_reports_higher_priority_profile_without_overwriting_it(self):
        settings = self.home / "state/noctalia/settings.toml"
        settings.parent.mkdir()
        profile = '[bar.default]\ncenter = ["clock"]\n'
        settings.write_text(profile)
        with redirect_stdout(StringIO()) as output:
            self.installer["install"](offline=True)
        self.assertIn("after logging in", output.getvalue())
        self.assertEqual(settings.read_text(), profile)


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
            # The bar and compositor run the same non-interactive command from any workspace.
            helper = Path(__file__).resolve().parents[1] / "integrations/lecture-asides-control"
            env = dict(os.environ, LECTURE_ASIDES_VAULT=str(self.library.vault))
            marked = subprocess.check_output([helper, "mark"], cwd=self.library.vault, env=env, text=True)
            self.assertIn("Marked", marked)
            self.assertIn("✓ Mark 2", subprocess.check_output([helper, "recording-indicator"], env=env, text=True))
        finally:
            audio = capture.stop_recording(self.lecture.media)
        self.assertLessEqual(mark["seconds"], capture.audio_duration(audio))
        self.assertEqual(markers.indicator(self.library), "")
        saved = markers.list_markers(self.lecture)
        self.assertEqual(saved[0], mark)
        self.assertEqual(len(saved), 2)

    @unittest.skipUnless(shutil.which("ffmpeg"), "requires FFmpeg")
    def test_mic_preflight_reports_silence_and_tone_without_saving_audio(self):
        for source, expected in [("anullsrc", "Silence"), ("sine=frequency=440", "Sound detected")]:
            with self.subTest(source=source), patch.object(capture, "_microphone_input",
                                                           return_value=["-f", "lavfi", "-i", source]):
                self.assertIn(expected, markers.microphone_check())
        self.assertEqual(list(self.lecture.media.iterdir()), [])
