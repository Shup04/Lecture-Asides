import os
from pathlib import Path
import shutil
import tempfile
import tkinter as tk
from tkinter import ttk
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from lecture_asides import courses, markdown
from lecture_asides.library import Library, put_json


class CourseReviewTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.library = Library(self.root / "Personal notes")
        self.monday = self.lecture("Morning class", "Physics", "01", "The lab report is due Friday.",
                                   "For all sections, submit the lab report by Friday.")
        self.wednesday = self.lecture("Group briefing", "PHYSICS", "03", "The laboratory report is now due Monday.",
                                      "Only section B gets until Monday for the laboratory report.")
        self.unrelated = self.lecture("Studio", "Art", "02", "The lab report is due Friday.", "Another course.")

    def lecture(self, title, course, day, text, quote):
        lecture = self.library.create(title, course)
        lecture.metadata["created"] = f"2026-12-{day}T09:00:00+00:00"
        put_json(lecture.state / "lecture.json", lecture.metadata)
        segments = [{"id": "s0001", "speaker": "Speaker 2", "start": 26.8, "end": 30, "text": quote}]
        analysis = {"keynotes": [{"kind": "deadline", "text": text, "evidence": ["s0001"]}], "notes": [], "roles": []}
        put_json(lecture.state / "transcript.json", segments)
        put_json(lecture.state / "analysis.json", analysis)
        lecture.export("Keynotes", markdown.note_pages(lecture, segments, analysis)["Keynotes"])
        return lecture

    def test_review_compares_lectures_without_declaring_an_update(self):
        self.assertEqual([name.casefold() for name in courses.course_names(self.library)], ["art", "physics"])
        page = courses.refresh_course(self.library, "Physics")
        self.assertTrue(page.is_relative_to(self.library.vault / "Notes" / "Courses"))
        expected = page.read_text()
        comparisons = expected.split("## Possible changes to review")[1].split("## Cited announcements")[0]
        self.assertIn(f"Transcripts/{self.monday.id}#^s0001|00:26", comparisons)
        self.assertIn(f"Transcripts/{self.wednesday.id}#^s0001|00:26", comparisons)
        self.assertIn("Only section B", comparisons)
        self.assertIn("For all sections", comparisons)
        self.assertNotIn("Studio", expected)
        self.assertNotIn("- [ ]", expected)
        self.assertEqual(courses.refresh_course(self.library, " PHYSICS ").read_text(), expected)

    def test_confirm_is_scoped_and_preserves_checkbox_and_personal_edits(self):
        previous, effective = courses.announcements(self.library, "Physics")
        with self.assertRaisesRegex(ValueError, "section"):
            courses.confirm_change(self.library, "Physics", previous.key, effective.key, "", "Submit report")
        with self.assertRaisesRegex(ValueError, "different lectures"):
            courses.confirm_change(self.library, "Physics", previous.key, previous.key, "B", "Submit report")
        page = courses.confirm_change(self.library, "Physics", previous.key, effective.key, "Section B", "Submit Monday")
        content = page.read_text().replace("- [ ] Submit Monday", "- [x] Submit Monday") + "\nMy revision checklist\n"
        page.write_text(content)
        courses.confirm_change(self.library, "PHYSICS", previous.key, effective.key, "section b", "Submit Monday")
        self.assertEqual(page.read_text(), content)
        self.assertIn("**(Section B)**", content)
        self.assertEqual(content.count("- [x]"), 1)
        self.assertIn("My revision checklist", courses.refresh_course(self.library, "Physics").read_text())

    def test_every_other_lecture_is_selectable_even_if_paraphrased(self):
        extra = self.lecture("Exam consultation", "Physics", "04", "Assignment deadline", "Unrelated")
        other = self.lecture("Tutorial", "Physics", "06", "Special extension granted.", "Bring it the following week.")
        entries = courses.announcements(self.library, "Physics")
        current = next(item for item in entries if item.lecture == other.id)
        self.assertEqual({item.lecture for _, item in courses.comparisons(current, entries)},
                         {self.monday.id, self.wednesday.id, extra.id})

    def test_synced_keynote_supplies_confirmable_quotes_without_private_state(self):
        attached = self.lecture("Edited deadline", "R&D [Lab]", "08", "A & B need #2.", "My [actual] words: café & tea.")
        old = courses.announcements(self.library, "R&D [Lab]")
        other = Library(self.root / "Laptop")
        other.initialize()
        shutil.copy(self.library.vault / "Keynotes" / f"{attached.id}.md", other.vault / "Keynotes")
        self.assertEqual(courses.course_names(other), ["R&D [Lab]"])
        self.assertEqual(courses.announcements(other, "R&D [Lab]"), old)
        page = courses.refresh_course(other, "R&D [Lab]")
        self.assertIn("café &amp; tea.", page.read_text())
        source = other.vault / "Keynotes" / f"{attached.id}.md"
        source.write_text(source.read_text().replace("Speaker 2, 00:26", "Speaker 2, 00:29"))
        self.assertEqual(courses.announcements(other, "R&D [Lab]"), [])

    def test_collision_symlink_and_hostile_course_name(self):
        page = courses.course_page(self.library, "../../Back outside")
        self.assertTrue(page.is_relative_to(self.library.vault / "Notes" / "Courses"))
        page.write_text("Unrelated handwritten page")
        with self.assertRaisesRegex(ValueError, "custom content"):
            courses.refresh_course(self.library, "../../Back outside")
        self.assertEqual(page.read_text(), "Unrelated handwritten page")
        outside = self.root / "outside"
        outside.write_text("personal")
        page.unlink()
        page.symlink_to(outside)
        with self.assertRaisesRegex(ValueError, "regular"):
            courses.refresh_course(self.library, "../../Back outside")
        self.assertEqual(outside.read_text(), "personal")

    @unittest.skipUnless(os.environ.get("LECTURE_ASIDES_GUI_TESTS") == "1", "desktop interaction tests are opt-in")
    def test_course_window_requires_confirmation_and_opens_correct_page(self):
        from lecture_asides.course_ui import show_changes
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        app = SimpleNamespace(root=root, desktop=SimpleNamespace(library=self.library),
                              row=SimpleNamespace(course="Physics"), open_obsidian_page=Mock())
        window = show_changes(app)
        root.update()

        def widgets(parent):
            for child in parent.winfo_children():
                yield child
                yield from widgets(child)

        controls = list(widgets(window))
        buttons = {w.cget("text"): w for w in controls if isinstance(w, tk.Button)}
        buttons["Open in Obsidian"].invoke()
        page, = app.open_obsidian_page.call_args.args
        self.assertNotIn("- [ ]", page.read_text())
        compare, = [w for w in controls if isinstance(w, tk.Text)]
        self.assertIn("Only section B", compare.get("1.0", "end"))
        self.assertIn("For all sections", compare.get("1.0", "end"))
        confirm = buttons["Confirm for my section and add task"]
        with patch("lecture_asides.course_ui.messagebox.showerror") as complaint:
            confirm.invoke()
            complaint.assert_called_once()
        scope, action = [w for w in controls if isinstance(w, tk.Entry) and not isinstance(w, ttk.Combobox)]
        scope.insert(0, "Section B")
        action.delete(0, "end")
        action.insert(0, "Submit Monday")
        confirm.invoke()
        self.assertIn("- [ ] Submit Monday **(Section B)**", page.read_text())
