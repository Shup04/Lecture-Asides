import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import tkinter as tk
from tkinter import ttk
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from lecture_asides import courses, markdown
from lecture_asides.__main__ import main
from lecture_asides.library import Library, put_json
from lecture_asides.sync import init_sync, sync_vault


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

    def test_same_day_comparison_and_identical_reminder(self):
        older = self.lecture("Seminar", "Music", "12", "Bring the score.", "Everyone needs the score.")
        repeated = self.lecture("Tutorial", "Music", "12", "Bring the score.", "Everyone needs the score.")
        page = courses.refresh_course(self.library, "Music")
        suggested = page.read_text().split("## Possible changes to review")[1].split("## Cited announcements")[0]
        self.assertNotIn("[[Transcripts/", suggested)
        updated = self.lecture("Office hour", "Music", "12", "The audition materials are optional.",
                               "Section A can leave the score at home.")
        entries = courses.announcements(self.library, "Music")
        new = next(item for item in entries if item.lecture == updated.id)
        self.assertEqual({other.lecture for _, other in courses.comparisons(new, entries)}, {older.id, repeated.id})
        suggested = courses.refresh_course(self.library, "Music").read_text().split("## Possible changes to review")[1]
        self.assertIn("[[Transcripts/", suggested.split("## Cited announcements")[0])
        self.assertNotIn("- [ ]", page.read_text())

    def test_notes_cli_and_two_device_git_sync(self):
        from contextlib import redirect_stdout
        from io import StringIO
        with redirect_stdout(StringIO()):
            self.assertEqual(main(["--vault", str(self.library.vault), "notes", self.wednesday.id]), 0)
        page = courses.course_page(self.library, "Physics")
        self.assertIn("Only section B", page.read_text())

        def git(directory, *args):
            subprocess.run(["git", "-C", str(directory), *args], capture_output=True, check=True)

        remote = self.root / "git-server"
        git(self.root, "init", "--bare", "--initial-branch=main", str(remote))
        def configure(vault):
            init_sync(vault, str(remote))
            git(vault, "config", "user.name", "Test")
            git(vault, "config", "user.email", "test@example.invalid")
            git(vault, "config", "commit.gpgSign", "false")
            git(vault, "config", "core.hooksPath", str(vault / ".git/hooks"))
        configure(self.library.vault)
        sync_vault(self.library.vault)
        laptop = Library(self.root / "Laptop")
        git(self.root, "clone", str(remote), str(laptop.vault))
        configure(laptop.vault)
        self.assertFalse(laptop.state.exists())
        previous, effective = courses.announcements(laptop, "Physics")
        courses.confirm_change(laptop, "Physics", previous.key, effective.key, "B", "Submit on Monday")
        sync_vault(laptop.vault)
        sync_vault(self.library.vault)
        self.assertIn("- [ ] Submit on Monday", page.read_text())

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

    def test_assign_course_after_notes_preserves_edits_and_syncs_sources(self):
        lecture = self.lecture("Lab", "", "10", "Write up the experiment.", "Submit the write-up on Friday.")
        segments = [{"id": "s0001", "speaker": "Speaker 2", "start": 26.8, "end": 30, "text": "My words"}]
        transcript = markdown.transcript_markdown(lecture, segments)
        lecture.export("Transcripts", transcript)
        page = self.library.vault / "Keynotes" / f"{lecture.id}.md"
        original = (b"---\r\ntags: [semester-one]\r\n---\r\n\r\n" +
                    page.read_bytes().replace(b"\n", b"\r\n") + b"\r\nMy own checklist\r\n")
        page.write_bytes(original)
        courses.assign_course(lecture, "R&D [Lab]")
        self.assertEqual(page.read_bytes(), original.replace(b"2026-12-10\r\n",
                         "2026-12-10 · R&amp;D \\[Lab\\]\r\n".encode(), 1))
        laptop = Library(self.root / "Laptop")
        laptop.initialize()
        shutil.copy(page, laptop.vault / "Keynotes")
        self.assertEqual(courses.course_names(laptop), ["R&D [Lab]"])
        self.assertEqual(courses.announcements(laptop, "R&D [Lab]"),
                         courses.announcements(self.library, "R&D [Lab]"))
        self.assertEqual(len(courses.announcements(laptop, "R&D [Lab]")), 1)
        before = page.read_bytes()
        self.assertIn("Kept edits", lecture.export("Keynotes", "Replacement"))
        self.assertEqual(page.read_bytes(), before)
        self.assertNotIn("Kept edits", lecture.export("Transcripts", "Regenerated transcript"))
        with self.assertRaisesRegex(ValueError, "already has a course"):
            courses.assign_course(lecture, "Different course")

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
        root.geometry("100x80")
        self.addCleanup(root.destroy)
        app = SimpleNamespace(root=root, desktop=SimpleNamespace(library=self.library),
                              row=SimpleNamespace(course="Physics"), open_obsidian_page=Mock(),
                              refresh=Mock(), jump_to=Mock(), play_at=Mock(), player=SimpleNamespace(duration=60))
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
        x, y, width, height = compare.bbox(compare.tag_ranges("timestamp")[0])
        compare.event_generate("<Motion>", x=x + width // 2, y=y + height // 2)
        compare.event_generate("<Button-1>", x=x + width // 2, y=y + height // 2)
        app.refresh.assert_called_once_with(self.monday.id)
        app.jump_to.assert_called_once_with("s0001")
        app.play_at.assert_called_once_with(26)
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
