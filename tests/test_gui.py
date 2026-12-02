"""Exercise the native window with a disposable vault and synthetic media only."""

import gc
import os
from pathlib import Path
import shutil
import sys
import tempfile
import textwrap
import time
import tkinter as tk
import unittest
from unittest.mock import patch

from lecture_asides import jobs
from lecture_asides.gui import App, show_setup
from lecture_asides.library import get_json, put_json


@unittest.skipUnless(os.environ.get("LECTURE_ASIDES_GUI_TESTS") == "1", "desktop interaction tests are opt-in")
class WindowTest(unittest.TestCase):
    def setUp(self):
        # Finalize retired Tk windows on the UI thread before starting a worker.
        gc.collect()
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

    def queue_fixture(self):
        library = self.app.desktop.library
        lecture = library.create("Queued lecture", "")
        media = Path(__file__).resolve().parents[1] / "lecture_asides/data/physics-lab.mp3"
        shutil.copyfile(media, lecture.media / "audio.mp3")
        directory = library.vault.parent
        # The worker discovers the interpreter next to the installed whisperx command.
        executable = directory / "whisperx"
        executable.touch()
        executable.chmod(0o755)
        engine = directory / "python"
        engine.write_text(f"#!{sys.executable}\n" + textwrap.dedent("""
            import json, sys, time
            from pathlib import Path
            phase = sys.argv[2]
            root = Path(sys.argv[0]).parent
            work = Path(sys.argv[5])
            if phase == "speech":
                (work / "progress.json").write_text(json.dumps(["transcribing", 42.5]))
            deadline = time.monotonic() + 12
            while not (root / phase).exists() and time.monotonic() < deadline:
                time.sleep(.03)
            block = {"start": 0, "end": 2, "text": "Welcome", "speaker": "A"}
            (work / "output.json").write_text(json.dumps({"language": "en", "segments": [block]}))
        """))
        engine.chmod(0o755)
        self.app.refresh(lecture.id)
        path = patch.dict(os.environ, PATH=f"{directory}:{os.environ['PATH']}")
        path.start()
        self.addCleanup(path.stop)
        def release():
            for stage in ("speech", "align", "speakers"):
                (directory / stage).touch()
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline and any(
                job["status"] in jobs.ACTIVE for job in jobs.list_jobs(library)
            ):
                time.sleep(.05)
        self.addCleanup(release)
        return lecture, directory

    def wait_for_queue(self, condition, timeout=7):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.root.update()
            self.app.poll_queue(force=True)
            if condition():
                return
            time.sleep(.04)
        self.fail(f"Queue condition timed out: {self.app.background}")

    def test_progress_and_readable_speech_before_labels_finish(self):
        lecture, gates = self.queue_fixture()
        (gates / "align").touch()
        self.app.start_transcription(lecture.id, True)
        panel = self.app.progress_panel
        self.wait_for_queue(lambda: "42.5%" in panel.phase.cget("text"))
        self.assertEqual(float(panel.bar["value"]), 42.5)
        self.assertIn("elapsed", panel.detail.cget("text"))
        (gates / "speech").touch()
        self.wait_for_queue(lambda: "Distinguishing speakers" in panel.phase.cget("text"))
        self.assertIn("Welcome", self.app.reader.text.get("1.0", "end"))
        self.assertEqual(str(panel.bar["mode"]), "indeterminate")
        (gates / "speakers").touch()
        self.wait_for_queue(lambda: self.app.background[lecture.id]["status"] == "completed")
        self.assertFalse(panel.winfo_ismapped())
        self.assertIn("Transcript ready", self.app.status.cget("text"))

    def test_cancel_and_retry_from_queue_window(self):
        lecture, gates = self.queue_fixture()
        self.app.start_transcription(lecture.id, False)
        self.app.show_queue()
        self.app.queue_view.cancel_btn.invoke()
        self.wait_for_queue(lambda: self.app.background[lecture.id]["status"] == "cancelled")
        self.assertTrue((lecture.media / "audio.mp3").is_file())
        self.assertEqual(self.app.queue_view.retry_btn.cget("state"), "normal")
        (gates / "speech").touch()
        self.app.queue_view.retry_btn.invoke()
        self.wait_for_queue(lambda: self.app.background[lecture.id]["status"] == "completed")
        self.assertEqual(self.app.queue_view.retry_btn.cget("text"), "Add speaker labels")
        for stage in ("align", "speakers"):
            (gates / stage).touch()
        self.app.queue_view.retry_btn.invoke()
        self.wait_for_queue(lambda: self.app.background[lecture.id]["status"] == "completed"
                            and self.app.background[lecture.id]["diarize"])

    def test_close_and_reopen_reattaches_to_same_worker(self):
        lecture, gates = self.queue_fixture()
        self.app.start_transcription(lecture.id, False)
        self.wait_for_queue(lambda: self.app.progress_panel.identifier == lecture.id)
        started = self.app.background[lecture.id]["queued_at"]
        self.app.close()
        self.assertTrue(self.app.closed)
        self.root = tk.Tk()
        self.app = App(self.root, lecture.library.vault)
        self.addCleanup(self.app.close)
        self.assertEqual(self.app.background[lecture.id]["queued_at"], started)
        self.assertEqual(self.app.progress_panel.identifier, lecture.id)
        (gates / "speech").touch()
        self.wait_for_queue(lambda: self.app.background[lecture.id]["status"] == "completed")
        self.assertIn("Welcome", self.app.reader.text.get("1.0", "end"))

    def test_notes_available_when_a_different_lecture_finishes(self):
        lecture, gates = self.queue_fixture()
        other = self.app.desktop.library.create("Currently reading", "")
        self.app.start_transcription(lecture.id, False)
        self.app.refresh(other.id)
        (gates / "speech").touch()
        self.wait_for_queue(lambda: self.app.background[lecture.id]["status"] == "completed")
        self.assertEqual(self.app.selected, other.id)
        self.app.library_list.selection_set(lecture.id)
        self.root.update()
        self.assertEqual(self.app.selected, lecture.id)
        self.app.open_tab("Notes")
        actions = [w.cget("text") for w in self.app.content.winfo_children() if isinstance(w, tk.Button)]
        self.assertIn("Generate notes…", actions)

    def test_switch_vault_closes_previous_course_review(self):
        self.app.show_course_changes()
        review = self.root.nametowidget("course_review")
        root = self.app.desktop.library.vault.parent
        target = root / "Other vault"
        with patch("lecture_asides.gui.choose_path", return_value=target), \
             patch("lecture_asides.gui.preference_file", return_value=root / "preferences" / "vault"):
            self.app.choose_vault()
            self.wait_for_jobs()
        self.assertEqual(self.app.desktop.library.vault, target)
        self.assertFalse(review.winfo_exists())

    def test_sample_navigation_and_audio(self):
        self.app.sample_btn.invoke()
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
        self.app.tabs["Keynotes"].focus_force()
        self.app.tabs["Keynotes"].event_generate("<Right>")
        self.assertEqual(self.root.focus_get(), self.app.tabs["Notes"])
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
        frame, = dialogs[0].winfo_children()
        check, = [w for w in frame.winfo_children() if isinstance(w, tk.Button) and w.cget("text") == "Check microphone"]
        with patch("lecture_asides.markers.microphone_check", return_value="Sound detected · peak -12 dBFS") as mic:
            check.invoke()
            self.wait_for_jobs()
            mic.assert_called_once_with()
        self.assertTrue(any(isinstance(w, tk.Label) and "peak -12" in w.cget("text") for w in frame.winfo_children()))
        dialogs[0].destroy()
        self.assertFalse(self.app.rows)

    def test_marker_replays_lead_in_and_focuses_the_marked_passage(self):
        from tkinter import ttk
        from lecture_asides.marker_review import segment_at
        self.app.sample()
        self.wait_for_jobs()
        lecture = self.app.desktop.library.open(self.app.selected)
        put_json(lecture.state / "markers.json", [3.0, 22.0])
        expected = segment_at(get_json(lecture.state / "transcript.json"), 22)["id"]
        self.app.show_markers()
        dialog, = [w for w in self.root.winfo_children() if isinstance(w, tk.Toplevel)]
        frame, = dialog.winfo_children()
        table, = [w for w in frame.winfo_children() if isinstance(w, ttk.Treeview)]
        table.selection_set("1")
        replay, = [w for w in frame.winfo_children() if isinstance(w, tk.Button)]
        with patch.object(self.app, "play_at") as play, patch.object(self.app, "jump_to", wraps=self.app.jump_to) as jump:
            replay.invoke()
            play.assert_called_once_with(7.0)
            jump.assert_called_once_with(expected)
        self.assertTrue(self.app.reader.text.tag_ranges("target"))

    def test_assign_course_to_existing_lecture(self):
        lecture = self.app.desktop.library.create("Existing lecture", "")
        self.app.refresh(lecture.id)
        with patch("lecture_asides.gui.simpledialog.askstring", return_value="Physics"):
            self.app.assign_course()
        self.assertEqual(self.app.row.course, "Physics")
        self.assertEqual(self.app.desktop.library.open(lecture.id).metadata["course"], "Physics")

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
