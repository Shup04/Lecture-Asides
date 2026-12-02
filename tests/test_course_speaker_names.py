from pathlib import Path
import shutil
import tempfile
import unittest

from lecture_asides import courses, markdown
from lecture_asides.library import Library, put_json
from lecture_asides.speaker_names import save_names


class CourseSpeakerNamesTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.library = Library(Path(temporary.name) / "Desktop")

    def keynote(self, title, day, summary, quote):
        lecture = self.library.create(title, "Art")
        lecture.metadata["created"] = f"2026-11-{day}T09:00:00"
        put_json(lecture.state / "lecture.json", lecture.metadata)
        segments = [dict(id="s0001", start=3.2, end=8.6, text=quote, speaker="Speaker 1")]
        analysis = {"keynotes": [{"kind": "deadline", "text": summary, "evidence": ["s0001"]}], "notes": [], "roles": []}
        put_json(lecture.state / "transcript.json", segments)
        put_json(lecture.state / "analysis.json", analysis)
        lecture.export("Keynotes", markdown.note_pages(lecture, segments, analysis)["Keynotes"])
        return lecture, segments, analysis

    def test_existing_sources_and_completed_tasks_follow_edits_without_duplication(self):
        self.keynote("First", "10", "Bring slides.", "Present them on Friday.")
        lecture, segments, analysis = self.keynote("Second", "12", "Bring Brian the slides.", "Ask Brian on Monday.")
        old, new = courses.announcements(self.library, "Art")
        page = courses.confirm_change(self.library, "Art", old.key, new.key, "A", new.summary)
        courses.confirm_change(self.library, "Art", old.key, new.key, "B", "My note about Brian")
        page.write_text(page.read_text().replace("- [ ] Bring", "- [x] Bring") + "\nPrivate note about Brian.\n")
        before, after = {"names": {}, "corrections": {}}, {"names": {"Speaker 1": "Taylor"}, "corrections": {"Brian": "Ryan"}}
        self.assertEqual(save_names(lecture, after["names"], corrections=after["corrections"]), [])
        updated = page.read_text()
        self.assertIn("- [x] Bring Ryan the slides.", updated)
        self.assertIn("- [ ] My note about Brian", updated)
        self.assertIn("Private note about Brian.", updated)
        self.assertIn("### Bring Ryan the slides.", updated)
        self.assertIn("Ask Ryan on Monday. — Taylor", updated)
        self.assertNotIn("Ask Brian", updated)
        self.assertEqual(updated.count("<!-- lecture-asides:history:"), 3)  # two sources plus end marker
        courses.update_reviewed_sources(lecture, segments, analysis, before, after)
        old2, new2 = courses.announcements(self.library, "Art")
        self.assertEqual((old.key, new.key), (old2.key, new2.key))
        self.assertEqual(new2.quotes[0].speaker, "Taylor")
        courses.confirm_change(self.library, "Art", old.key, new.key, "A", new2.summary)
        self.assertEqual(page.read_text(), updated)

        laptop = Library(self.library.vault.parent / "Laptop")
        shutil.copytree(self.library.vault / "Keynotes", laptop.vault / "Keynotes")
        shutil.copytree(self.library.vault / "Notes", laptop.vault / "Notes")
        self.assertEqual(courses.announcements(laptop, "Art"), [old2, new2])
        self.assertEqual([e.key for e in courses.announcements(laptop, "Art")], [old.key, new.key])
        laptop_page = courses.confirm_change(laptop, "Art", old.key, new.key, "A", new2.summary)
        self.assertEqual(laptop_page.read_text(), updated)

    def test_manually_revised_source_is_preserved_and_can_undo_spelling(self):
        lecture, _, _ = self.keynote("Seminar", "08", "Email Brian.", "Brian will collect it.")
        page = courses.refresh_course(self.library, "Art")
        page.write_text(page.read_text().replace("> Brian will collect it.", "> My wording about Brian."))
        save_names(lecture, {"Speaker 1": "Nia"}, corrections={"Brian": "Ryan"})
        self.assertIn("> My wording about Brian.", page.read_text())
        self.assertEqual(len(courses.announcements(self.library, "Art")), 1)
        save_names(lecture, {}, corrections={})
        entry, = courses.announcements(self.library, "Art")
        self.assertEqual((entry.summary, entry.quotes[0].speaker), ("Email Brian.", "Speaker 1"))
        self.assertIn("My wording about Brian.", page.read_text())

    def test_custom_course_page_stays_intact_while_lecture_names_save(self):
        lecture, _, _ = self.keynote("Seminar", "08", "Email Brian.", "Brian will collect it.")
        page = courses.course_page(self.library, "Art")
        page.write_text("My own Art outline.\n")
        save_names(lecture, {"Speaker 1": "Taylor"}, corrections={"Brian": "Ryan"})
        self.assertEqual(page.read_text(), "My own Art outline.\n")
        entry, = courses.announcements(self.library, "Art")
        self.assertEqual((entry.summary, entry.quotes[0].speaker), ("Email Ryan.", "Taylor"))
        page.unlink()
        page.symlink_to(page.parent / "missing")
        with self.assertRaisesRegex(ValueError, "regular course page"):
            save_names(lecture, {}, corrections={})
