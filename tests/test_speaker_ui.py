import os
from pathlib import Path
import shutil
import tempfile
from types import SimpleNamespace
import tkinter as tk
from tkinter import ttk
import unittest
from unittest.mock import Mock, patch


class WindowControls:
    def widgets(self, parent, kind):
        for child in parent.winfo_children():
            if isinstance(child, kind):
                yield child
            yield from self.widgets(child, kind)

    def button(self, parent, name):
        return next(w for w in self.widgets(parent, tk.Button) if w.cget("text") == name)


@unittest.skipUnless(os.environ.get("LECTURE_ASIDES_GUI_TESTS") == "1", "desktop interaction tests are opt-in")
class SpeakerEditorTests(WindowControls, unittest.TestCase):
    def setUp(self):
        from lecture_asides.gui import App
        from lecture_asides.speaker_ui import show_speakers

        self.root = tk.Tk()
        self.addCleanup(self.root.destroy)
        self.lecture = SimpleNamespace(id="sample", metadata={"title": "Seminar"})
        self.app = SimpleNamespace(root=self.root, selected="sample",
                                   desktop=SimpleNamespace(library=Mock()), finished=Mock(),
                                   player=SimpleNamespace(duration=40, pause=Mock()), play_at=Mock())
        self.app.dialog = lambda title: App.dialog(self.app, title)
        self.app.desktop.library.open.return_value = self.lecture
        self.review = {
            "speakers": ["Speaker 1", "Speaker 2"], "names": {"Speaker 1": "Brian"}, "corrections": {},
            "suggestions": [{"speaker": "Speaker 2", "name": "Matia", "evidence": ["s0001"]}],
            "segments": [{"id": "s0001", "start": 3, "end": 8, "speaker": "Unknown",
                          "text": "Is it due? Good question, Matia.", "turns": [
                              {"start": 3, "end": 6, "speaker": "Speaker 2", "text": "Is it due?"},
                              {"start": 6, "end": 8, "speaker": "Speaker 1", "text": "Good question, Matia."}]}],
        }
        self.enterContext(patch("lecture_asides.speaker_ui.speaker_names.speaker_review", return_value=self.review))
        self.save = self.enterContext(patch("lecture_asides.speaker_ui.speaker_names.save_names", return_value=[]))
        self.show = lambda: show_speakers(self.app)

    def test_review_suggestion_and_edit_each_voice_before_saving(self):
        window = self.show()
        self.root.update()
        voice, _ = self.widgets(window, ttk.Combobox)
        entries = [child for child in self.widgets(window, ttk.Entry) if not isinstance(child, ttk.Combobox)]
        display, wrong, corrected = entries
        evidence, = self.widgets(window, tk.Text)
        self.assertEqual(display.get(), "")
        self.assertIn("Is it due?", evidence.get("1.0", "end"))
        self.assertIn("Good question, Matia.", evidence.get("1.0", "end"))
        self.button(window, "Play from here").invoke()
        self.app.play_at.assert_called_once_with(3)
        self.button(window, "Use suggestion").invoke()
        self.assertEqual(display.get(), "Matia")
        voice.current(0)
        voice.event_generate("<<ComboboxSelected>>")
        self.root.update()
        self.assertEqual(display.get(), "Brian")
        self.button(window, "Clear name").invoke()
        display.insert(0, "Ryan")
        voice.current(1)
        voice.event_generate("<<ComboboxSelected>>")
        self.root.update()
        self.assertEqual(display.get(), "Matia")
        wrong.insert(0, "Brian")
        corrected.insert(0, "Ryan")
        self.save.assert_not_called()
        self.button(window, "Save changes").invoke()
        self.save.assert_called_once_with(
            self.lecture, {"Speaker 1": "Ryan", "Speaker 2": "Matia"}, corrections={"Brian": "Ryan"},
            previous_names={"Speaker 1": "Brian"}, previous_corrections={},
        )
        self.app.finished.assert_called_once_with("Speaker names saved", "sample")

    def test_clear_a_name_and_leave_suggestion_unconfirmed(self):
        window = self.show()
        self.root.update()
        voice, _ = self.widgets(window, ttk.Combobox)
        voice.current(0)
        voice.event_generate("<<ComboboxSelected>>")
        self.root.update()
        self.button(window, "Clear name").invoke()
        self.button(window, "Save changes").invoke()
        self.assertEqual(self.save.call_args.args[1], {})

    def test_speech_only_spelling_edit_preserves_drafts_and_handles_incomplete_row(self):
        self.review.update(speakers=[], names={}, corrections={"Bryan": "Ryan"}, suggestions=[])
        window = self.show()
        self.root.update()
        tabs, = self.widgets(window, ttk.Notebook)
        self.assertEqual(tabs.tab(tabs.select(), "text"), "Name spellings")
        self.button(window, "Remove").invoke()
        self.button(window, "Add spelling").invoke()
        wrong, corrected = self.widgets(window, ttk.Entry)
        wrong.insert(0, "Brian")
        with patch("lecture_asides.speaker_ui.messagebox.showerror") as error:
            self.button(window, "Save changes").invoke()
            error.assert_called_once()
        self.save.assert_not_called()
        corrected.insert(0, "Ryan")
        self.save.return_value = [Path("/vault/notes.generated.md")]
        with patch("lecture_asides.speaker_ui.messagebox.showinfo") as info:
            self.button(window, "Save changes").invoke()
            self.assertIn("notes.generated.md", info.call_args.args[1])
        self.save.assert_called_once_with(self.lecture, {}, corrections={"Brian": "Ryan"},
                                          previous_names={}, previous_corrections={"Bryan": "Ryan"})


@unittest.skipUnless(os.environ.get("LECTURE_ASIDES_GUI_TESTS") == "1", "desktop interaction tests are opt-in")
class SpeakerEditorIntegrationTests(WindowControls, unittest.TestCase):
    def test_saves_reviewed_names_from_lecture_window_and_reopens_them(self):
        from lecture_asides.gui import App
        from lecture_asides.library import get_json, put_json
        from lecture_asides.speaker_names import export_pages

        vault = Path(self.enterContext(tempfile.TemporaryDirectory())) / "Seminar"
        root = tk.Tk()
        app = App(root, vault)
        self.addCleanup(app.close)
        lecture = app.desktop.library.create("Friday seminar", "")
        source = Path(__file__).resolve().parents[1] / "lecture_asides/data/physics-lab.mp3"
        shutil.copyfile(source, lecture.media / "audio.mp3")
        turns = [
            {"start": 0, "end": 8, "speaker": "Speaker 2", "text": "Brian uploaded the handout."},
            {"start": 9, "end": 13, "speaker": "Speaker 1", "text": "Is the handout due?"},
            {"start": 14, "end": 18, "speaker": "Speaker 2", "text": "Good question, Matia. It is due later."},
        ]
        segments = [{"id": "s0001", "speaker": "Unknown", "start": 0, "end": 18, "turns": turns,
                     "text": " ".join(turn["text"] for turn in turns)}]
        analysis = {"roles": [], "keynotes": [], "notes": [
            {"heading": "Handout", "points": [{"text": "Brian uploaded it.", "evidence": ["s0001"]}]}]}
        put_json(lecture.state / "transcript.json", segments)
        put_json(lecture.state / "analysis.json", analysis)
        export_pages(lecture, segments, analysis)
        app.refresh(lecture.id)

        def open_editor():
            self.button(app.main, "Speaker names…").invoke()
            root.update()
            return next(self.widgets(root, tk.Toplevel))

        window = open_editor()
        evidence, = self.widgets(window, tk.Text)
        self.assertIn("Is the handout due?", evidence.get("1.0", "end"))
        self.assertNotIn("uploaded the handout", evidence.get("1.0", "end"))
        with patch.object(app, "play_at") as play:
            self.button(window, "Play from here").invoke()
            play.assert_called_once_with(9)
        self.button(window, "Use suggestion").invoke()
        tabs, = self.widgets(window, ttk.Notebook)
        tabs.select(1)
        display, old, new = (w for w in self.widgets(window, ttk.Entry) if not isinstance(w, ttk.Combobox))
        self.assertEqual(display.get(), "Matia")
        old.insert(0, "Brian")
        new.insert(0, "Ryan")
        self.button(window, "Save changes").invoke()
        root.update()
        self.assertFalse(window.winfo_exists())
        app.open_tab("Transcripts")
        rendered = app.reader.text.get("1.0", "end")
        self.assertIn("Ryan uploaded the handout.", rendered)
        self.assertIn("Matia", rendered)
        self.assertNotIn("Speaker 1", rendered)
        app.open_tab("Notes")
        self.assertIn("Ryan uploaded it.", app.reader.text.get("1.0", "end"))
        self.assertEqual(get_json(lecture.state / "transcript.json"), segments)

        reopened = open_editor()
        voice, _ = self.widgets(reopened, ttk.Combobox)
        voice.current(next(i for i, text in enumerate(voice.cget("values")) if "Speaker 1" in text))
        voice.event_generate("<<ComboboxSelected>>")
        root.update()
        saved = [w.get() for w in self.widgets(reopened, ttk.Entry) if not isinstance(w, ttk.Combobox)]
        self.assertEqual(saved, ["Matia", "Brian", "Ryan"])
        self.button(reopened, "Cancel").invoke()
