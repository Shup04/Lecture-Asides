import json
from pathlib import Path
import shutil
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from lecture_asides import courses, markdown, providers
from lecture_asides.library import Library, put_json


class RemarksTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.library = Library(self.root / "desktop")
        self.lecture = self.library.create("Signals", "Communication systems")
        self.segments = [
            {"id": "s0001", "start": 0, "end": 8, "speaker": "Speaker 1",
             "text": "This chapter covers temperature measurement and signal conditioning."},
            {"id": "s0002", "start": 8, "end": 12, "speaker": "Speaker 1",
             "text": "One exam question will use thermistors. You won't need the calibration equation."},
        ]
        self.analysis = {
            "roles": [], "notes": [],
            "keynotes": [{"text": "Temperature measurement is introduced.", "evidence": ["s0001"]}],
            "remarks": [{"kind": "exam", "text": "One exam question uses thermistors.",
                         "scope_basis": "inferred", "scope": "This chapter's temperature-measurement problem.",
                         "implication": "Practise thermistor problems for this chapter.",
                         "topic": "thermistors", "evidence": ["s0002", "s0001"]}],
        }

    def test_summary_and_remarks_have_independent_citations(self):
        pages = markdown.note_pages(self.lecture, self.segments, self.analysis)
        self.assertIn("Temperature measurement is introduced.", pages["Keynotes"])
        self.assertNotIn("One exam question", pages["Keynotes"])
        remarks = pages["Remarks"]
        self.assertIn("Likely scope from context", remarks)
        self.assertIn("**Study implication**", remarks)
        self.assertIn("You won't need the calibration equation.", remarks)
        self.assertIn(f"[[Transcripts/{self.lecture.id}#^s0002|00:08]]", remarks)
        self.assertIn("[00:08](#audio-time=00:08)", remarks)
        self.analysis["remarks"] = []
        self.assertIn("No supported", markdown.note_pages(self.lecture, self.segments, self.analysis)["Remarks"])

    def test_structured_request_and_grounded_topic_filter(self):
        client = Mock()
        client.responses.create.return_value = SimpleNamespace(status="completed", output_text=json.dumps(self.analysis))
        self.assertEqual(providers.extract_notes(self.segments, client=client), self.analysis)
        request = client.responses.create.call_args.kwargs
        self.assertIn("remarks", request["text"]["format"]["schema"]["required"])
        self.assertNotIn("kind", request["text"]["format"]["schema"]["properties"]["keynotes"]["items"]["properties"])
        remark = self.analysis["remarks"][0]
        remark.update(topic="Exercise 9.5", scope_basis="unknown", scope="The entire exam")
        validated = providers._validate_notes(self.analysis, self.segments)
        self.assertEqual(validated["remarks"][0]["topic"], "")
        self.assertEqual(validated["remarks"][0]["scope"], "")
        remark["evidence"] = ["s9999"]
        with self.assertRaisesRegex(ValueError, "source segments"):
            providers._validate_notes(self.analysis, self.segments)

    def test_course_reviews_match_across_remarks_only_and_complete_vaults(self):
        put_json(self.lecture.state / "transcript.json", self.segments)
        put_json(self.lecture.state / "analysis.json", self.analysis)
        pages = markdown.note_pages(self.lecture, self.segments, self.analysis)
        for name, page in pages.items():
            self.lecture.export(name, page)
        laptop = Library(self.root / "laptop")
        laptop.initialize()
        shutil.copytree(self.library.vault / "Remarks", laptop.vault / "Remarks", dirs_exist_ok=True)
        old_analysis = {"roles": [], "notes": [], "keynotes": [
            {"kind": "exam", "text": "Stale interpretation.", "evidence": ["s0001"]}]}
        old_keynotes = markdown.note_pages(self.lecture, self.segments, old_analysis)["Keynotes"]
        (laptop.vault / "Keynotes" / f"{self.lecture.id}.md").write_text(old_keynotes)
        local, = courses.announcements(self.library, "Communication systems")
        synced, = courses.announcements(laptop, "Communication systems")
        self.assertEqual(local, synced)
        self.assertEqual(local.source_folder, "Remarks")
        self.assertIn("Likely scope", local.summary)
        self.assertIn("won't need", local.quotes[0].text)
        self.assertEqual(local.key, synced.key)
        self.assertEqual(courses.course_names(laptop), ["Communication systems"])
        self.assertIn(f"[[Remarks/{self.lecture.id}|Remarks]]", courses.refresh_course(laptop, local.course).read_text())
