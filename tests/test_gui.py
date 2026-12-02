"""Exercise the native window with a disposable vault and synthetic media only."""

import os
from pathlib import Path
import shutil
import tempfile
import textwrap
import time
import tkinter as tk
import unittest
from unittest.mock import patch

from lecture_asides.desktop import TranscriptionCancelled
from lecture_asides.gui import App, show_setup


@unittest.skipUnless(os.environ.get("LECTURE_ASIDES_GUI_TESTS") == "1", "desktop interaction tests are opt-in")
class WindowTest(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"Tk display unavailable: {exc}")
        sandbox = tempfile.TemporaryDirectory()
        self.addCleanup(sandbox.cleanup)
        self.app = App(self.root, Path(sandbox.name) / "Test Vault")
        self.addCleanup(self.app.close)
        self.root.update_idletasks()

    def wait_for_jobs(self):
        deadline = time.monotonic() + 8
        while self.app.jobs and time.monotonic() < deadline:
            self.root.update()
            time.sleep(0.02)
        self.assertFalse(self.app.jobs)
        self.root.update()

    def test_receives_live_stage_and_segment_progress_before_completion(self):
        lecture = self.app.desktop.library.create("Progress test", "")
        audio = Path(__file__).resolve().parents[1] / "lecture_asides/data/physics-lab.mp3"
        shutil.copyfile(audio, lecture.media / "audio.mp3")
        self.app.refresh(lecture.id)
        panel = self.app.progress_panel
        test_dir = self.app.desktop.library.vault.parent
        tool = test_dir / "whisperx"
        tool.write_text(textwrap.dedent("""\
            #!/usr/bin/env python3
            import json, os, sys, time
            from pathlib import Path
            def await_ui(name):
                deadline = time.monotonic() + 6
                while not (Path(os.environ['UI_GATES']) / name).exists() and time.monotonic() < deadline:
                    time.sleep(0.02)
            print("Performing transcription...", flush=True)
            print("Progress: 42.50%...", flush=True)
            await_ui("speech")
            print("Performing diarization...", flush=True)
            await_ui("speakers")
            out = Path(sys.argv[sys.argv.index("--output_dir") + 1]) / "audio.json"
            out.write_text(json.dumps({"segments": [{"start": 0, "end": 2, "speaker": "A", "text": "Welcome"}]}))
        """))
        tool.chmod(0o755)
        with patch.dict(os.environ, PATH=f"{test_dir}:{os.environ['PATH']}", UI_GATES=str(test_dir)):
            self.app.start_transcription(lecture.id, True)
            try:
                for expected, gate in [("42.5%", "speech"), ("Distinguishing speakers", "speakers")]:
                    deadline = time.monotonic() + 4
                    while expected not in panel.phase.cget("text") and time.monotonic() < deadline:
                        self.root.update()
                        time.sleep(0.02)
                    self.assertIn(expected, panel.phase.cget("text"))
                    self.assertTrue(panel.winfo_ismapped())
                    if gate == "speech":
                        self.assertEqual(float(panel.bar["value"]), 42.5)
                    else:
                        self.assertEqual(str(panel.bar["mode"]), "indeterminate")
                    self.assertIn("elapsed", panel.detail.cget("text"))
                    (test_dir / gate).touch()
            finally:
                for gate in ("speech", "speakers"):
                    (test_dir / gate).touch()
                self.wait_for_jobs()
        self.assertFalse(panel.winfo_ismapped())
        self.assertIn("Transcript ready", self.app.status.cget("text"))
        self.assertIn("Welcome", self.app.reader.text.get("1.0", "end"))

    def stalled_transcription(self, identifier, diarize, *, progress, cancel_event):
        if cancel_event.wait(4):
            raise TranscriptionCancelled()
        raise RuntimeError("test worker timed out")

    def test_cancel_keeps_audio_and_allows_retry(self):
        lecture = self.app.desktop.library.create("Cancel test", "")
        audio = lecture.media / "audio.mp3"
        fixture = Path(__file__).resolve().parents[1] / "lecture_asides/data/physics-lab.mp3"
        shutil.copyfile(fixture, audio)
        self.app.refresh(lecture.id)
        with patch.object(self.app.desktop, "transcribe", self.stalled_transcription):
            self.app.start_transcription(lecture.id, True)
            self.app.progress_panel.cancel_button.invoke()
            self.wait_for_jobs()
        self.assertIn("cancelled", self.app.status.cget("text"))
        self.assertEqual(audio.read_bytes(), fixture.read_bytes())
        with patch.object(self.app.desktop, "transcribe", return_value="") as retry:
            self.app.start_transcription(lecture.id, False)
            self.wait_for_jobs()
            self.assertTrue(retry.called)

    def test_close_can_keep_working_or_stop_the_job_and_exit(self):
        lecture = self.app.desktop.library.create("Close test", "")
        self.app.refresh(lecture.id)
        with patch.object(self.app.desktop, "transcribe", self.stalled_transcription):
            self.app.start_transcription(lecture.id, False)
            with patch("lecture_asides.gui.messagebox.askyesno", side_effect=[False, True]):
                self.app.close()
                self.assertFalse(self.app.transcription_cancel.is_set())
                self.app.close()
            self.assertEqual(self.root.state(), "withdrawn")
            deadline = time.monotonic() + 3
            while not self.app.closed and time.monotonic() < deadline:
                self.root.update()
                time.sleep(0.02)
        self.assertTrue(self.app.closed)
        self.assertFalse(self.app.jobs)

    def test_sample_navigation_and_audio(self):
        self.app.sample()
        self.wait_for_jobs()
        self.assertEqual(self.app.tab, "Keynotes")
        self.assertEqual(len(self.app.rows), 1)
        reader = self.app.reader
        links = [(action, argument) for _, _, action, argument in reader.links]
        self.assertTrue(links)
        action, segment = links[0]
        action(segment)
        self.assertEqual(self.app.tab, "Transcripts")
        self.assertTrue(self.app.reader.text.tag_ranges("target"))
        self.assertIn("Speaker 2", self.app.reader.text.get("1.0", "end"))
        self.app.tabs["Notes"].invoke()
        self.assertIn("Section deadlines", self.app.reader.text.get("1.0", "end"))
        if shutil.which("ffplay") and self.app.player.duration:
            with patch.dict(os.environ, SDL_AUDIODRIVER="dummy"):
                self.app.play_at(11)
                self.assertTrue(self.app.player.playing)
                self.app.toggle_play()
                self.assertFalse(self.app.player.playing)
                self.assertGreaterEqual(self.app.player.position, 11)
                self.app.play_at(self.app.player.duration)
                self.app.toggle_play()
                self.assertTrue(self.app.player.playing)

    def test_setup_and_record_form(self):
        window = show_setup(self.app)
        self.assertTrue(window.winfo_exists())
        self.assertIs(show_setup(self.app), window)
        window.destroy()
        self.app.record_btn.invoke()
        dialogs = [w for w in self.root.winfo_children() if isinstance(w, tk.Toplevel)]
        self.assertEqual(len(dialogs), 1)
        self.assertEqual(dialogs[0].title(), "Record lecture")
        dialogs[0].destroy()
        self.assertFalse(self.app.rows)

    def test_delete_keeps_notes_and_restore_reconnects_citation(self):
        self.app.sample()
        self.wait_for_jobs()
        self.app.open_tab("Transcripts")
        transcript = self.app.reader.text.get("1.0", "end")
        with patch("lecture_asides.gui.messagebox.askyesno", side_effect=[False, True]):
            self.app.transcript_action.invoke()
            self.assertFalse(self.app.jobs)
            self.assertEqual(self.app.transcript_action.cget("text"), "Delete transcript…")
            self.app.transcript_action.invoke()
        self.wait_for_jobs()
        self.assertEqual(self.app.transcript_action.cget("text"), "Restore transcript")
        self.assertEqual(self.app.obsidian_button.cget("state"), "disabled")
        self.app.open_tab("Keynotes")
        self.assertEqual(self.app.obsidian_button.cget("state"), "normal")
        self.assertIn("Monday", self.app.reader.text.get("1.0", "end"))
        _, _, cite, segment = self.app.reader.links[0]
        cite(segment)
        self.assertEqual(self.app.tab, "Transcripts")
        self.app.transcript_action.invoke()
        self.wait_for_jobs()
        self.assertEqual(self.app.reader.text.get("1.0", "end"), transcript)
        self.app.jump_to(segment)
        self.assertTrue(self.app.reader.text.tag_ranges("target"))

    def test_import_and_setup_for_real_audio(self):
        source = Path(__file__).resolve().parents[1] / "lecture_asides/data/physics-lab.mp3"
        if not shutil.which("ffmpeg"):
            self.skipTest("FFmpeg unavailable")
        with patch("lecture_asides.gui.choose_path", return_value=source):
            self.app.import_btn.invoke()
            self.wait_for_jobs()
        form, = [w for w in self.root.winfo_children() if isinstance(w, tk.Toplevel)]
        panel, = form.winfo_children()
        submit, = [w for w in panel.winfo_children() if isinstance(w, tk.Button)]
        submit.invoke()
        self.wait_for_jobs()
        self.assertTrue(self.app.selected)
        self.assertFalse(self.app.row.has_transcript)
        self.assertEqual(self.app.row.status, "ready")
        self.assertTrue((self.app.desktop.library.open(self.app.selected).media / "audio.mp3").is_file())
        with patch("lecture_asides.gui.shutil.which", return_value=None), patch("lecture_asides.gui.show_setup") as setup:
            self.app.transcribe()
        setup.assert_called_once_with(self.app)

    def test_set_and_replace_key_in_running_app(self):
        sample_key = "test-only-replacement"
        self.app.notes_api_key = ""
        self.app.generate()
        window = self.root.nametowidget("lecture_setup")

        def key_controls():
            body, = [child for panel in window.winfo_children() for child in panel.winfo_children()
                     if isinstance(child, tk.Text)]
            row, = [child for child in body.winfo_children() if isinstance(child, tk.Frame)]
            entry, submit = row.winfo_children()
            return entry, submit

        entry, submit = key_controls()
        self.assertTrue(entry.cget("show"))
        submit.invoke()
        self.assertFalse(self.app.notes_api_key)
        entry.insert(0, "test-only-initial")
        submit.invoke()
        self.assertEqual(self.app.notes_api_key, "test-only-initial")
        entry, submit = key_controls()
        self.assertEqual(entry.get(), "")
        entry.insert(0, sample_key)
        submit.invoke()
        window.destroy()
        self.app.sample()
        self.wait_for_jobs()
        with patch("lecture_asides.gui.messagebox.askokcancel", return_value=True), \
             patch.object(self.app.desktop, "notes", return_value="") as notes:
            self.app.generate()
            self.wait_for_jobs()
        notes.assert_called_once_with(self.app.selected, api_key=sample_key)
