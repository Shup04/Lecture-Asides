from copy import deepcopy
from types import SimpleNamespace
import unittest

from lecture_asides import markdown


class NamedMarkdownTests(unittest.TestCase):
    def setUp(self):
        self.lecture = SimpleNamespace(id="lab", metadata={
            "title": "Lab", "course": "Physics", "created": "2026-12-02",
        })
        self.block = {
            "id": "s0001", "start": 5, "speaker": "Unknown", "text": "Is it due Friday? Good question, Brian.",
            "turns": [
                {"start": 5, "speaker": "Speaker 1", "text": "Is it due Friday?"},
                {"start": 8, "speaker": "Speaker 2", "text": "Good question, Brian."},
            ],
        }
        self.analysis = {
            "notes": [{"heading": "Brian's question", "points": [
                {"text": "Speaker 1 asks the same question as Brianna.", "evidence": ["s0001"]},
            ]}],
            "keynotes": [{"kind": "deadline", "text": "Speaker 2 answers Brian.", "evidence": ["s0001"]}],
            "roles": [{"speaker": "Speaker 2", "role": "instructor", "evidence": ["s0001"]}],
        }

    def test_names_and_corrections_propagate_without_modifying_data_or_citations(self):
        original = deepcopy((self.block, self.analysis))
        options = dict(names={"Speaker 1": "Ryan", "Speaker 2": "Dr. [Lee]"}, corrections={"Brian": "Ryan"})
        transcript = markdown.transcript_markdown(self.lecture, [self.block], self.analysis, **options)
        self.assertIn(r"**Dr. \[Lee\]** may be the instructor.", transcript)
        self.assertIn("**Ryan** — Is it due Friday?", transcript)
        self.assertIn(r"[00:08](#audio-time=00:08) **Dr. \[Lee\]** — Good question, Ryan. ^s0001", transcript)
        self.assertIn(markdown.SPELLING_NOTE, transcript)
        pages = markdown.note_pages(self.lecture, [self.block], self.analysis, **options)
        self.assertIn("## Ryan's question", pages["Notes"])
        self.assertIn("Ryan asks the same question as Brianna.", pages["Notes"])
        self.assertIn(r"Dr. \[Lee\] answers Ryan. [[Transcripts/lab#^s0001|00:05]]", pages["Keynotes"])
        self.assertIn(r"Good question, Ryan. — Ryan / Dr. \[Lee\], 00:05", pages["Keynotes"])
        self.assertTrue(all(markdown.SPELLING_NOTE in page for page in pages.values()))
        self.assertEqual((self.block, self.analysis), original)

    def test_confirming_a_speaker_alone_keeps_spoken_words_and_optional_mentions(self):
        options = dict(names={"Speaker 1": "Ryan"}, corrections={"Unrelated": "Other"})
        self.block["turns"][0]["text"] = "Brian said Speaker 1."
        transcript = markdown.transcript_markdown(self.lecture, [self.block], **options)
        self.assertIn("**Ryan** — Brian said Speaker 1.", transcript)
        self.assertNotIn(markdown.SPELLING_NOTE, transcript)
        pages = markdown.note_pages(self.lecture, [self.block], self.analysis, **options)
        self.assertIn("Good question, Brian. — Ryan / Speaker 2, 00:05", pages["Keynotes"])
        self.assertTrue(all(markdown.SPELLING_NOTE not in page for page in pages.values()))

    def test_whole_name_replacements_use_original_text(self):
        source = "BRIAN’S, O’Brian, Brian-James, Brianne, Brian Jones, Ryan, 'Brian'."
        self.assertEqual(markdown.correct_names(source, {"Brian": "Ryan", "Ryan": "Ray", "Brian Jones": "Bob"}),
                         "Ryan’S, O’Brian, Brian-James, Brianne, Bob, Ray, 'Ryan'.")
        self.assertEqual(markdown.corrected_prose("Speaker 1 / Speaker 10", {"Speaker 1": "Brian"}, {"Brian": "Ryan"}),
                         "Brian / Speaker 10")

    def test_changed_keynotes_keep_their_existing_course_citation_id(self):
        # Existing course ledger ID, issued before either spelling or speaker review.
        marker = "<!-- lecture-asides:source:d4c13adbb70833055710 -->"
        for options in ({"names": {"Speaker 2": "Dr. Lee"}}, {"corrections": {"Brian": "Ryan"}}):
            with self.subTest(options=options):
                page = markdown.note_pages(self.lecture, [self.block], self.analysis, **options)["Keynotes"]
                self.assertIn(", 00:05\n" + marker + "\n", page)
        page = markdown.note_pages(self.lecture, [self.block], self.analysis, names={"Speaker 1": "Ryan"})["Keynotes"]
        self.assertNotIn("<!-- lecture-asides:source:", page)
