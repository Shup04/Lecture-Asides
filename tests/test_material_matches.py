import os
from dataclasses import replace
from pathlib import Path
import tempfile
import tkinter as tk
from tkinter import ttk
import unittest
from unittest.mock import patch

from lecture_asides.library import put_json
from lecture_asides.material_matches import page_matches, show_matches
from lecture_asides.materials import Material


def page(title, notes=(), problems=()):
    return {"title": title, "notes": list(notes), "visual": "", "importance": "",
            "problems": [{"identifier": ident, "description": desc} for ident, desc in problems]}


class MatchesTests(unittest.TestCase):
    def setUp(self):
        self.book = Material("book", "Exercises", "textbook", 20, Path("book.pdf"), Path("book.pdf"))
        self.slides = Material("slides", "Lecture deck", "slides", 5, Path("deck.pdf"), Path("deck.pdf"))
        self.segments = {"s0001": {"id": "s0001", "speaker": "Speaker 1", "start": 24, "end": 28,
                                    "text": "For the question from chapter 3, prepare thermistors."}}
        self.remark = {"kind": "exam", "topic": "thermistors", "evidence": ["s0001"],
                       "scope_basis": "explicit", "scope": "The chapter 3 exam question.",
                       "text": "The chapter 3 question uses thermistors.", "implication": "Study thermistors."}
        self.documents = [
            (self.book, {7: page("Chapter 3 exercises", problems=[
                ("3.2", "Find the thermistor operating temperature."),
                ("3.3", "Calculate thermistor resistance."), ("3.4", "Find the capacitance."),
                ("", "An unnumbered thermistor question.")]),
                        8: page("Chapter 4 thermistors"), 9: page("Thermistorless designs")}),
            (self.slides, {2: page("Signal conditioning", ["Thermistor curves"], [("1", "Voltage gain")]),
                          3: page("Amplifiers")}),
        ]

    def test_matches_only_analyzed_evidence_and_named_problems(self):
        matches = page_matches(self.remark, self.segments, self.documents)
        self.assertEqual([(m.material, m.page) for m in matches], [(self.book, 7), (self.slides, 2)])
        self.assertEqual([ident for ident, _ in matches[0].problems], ["3.2", "3.3"])
        self.assertEqual(matches[1].passage, "Thermistor curves")
        self.assertEqual(matches[1].problems, ())
        self.assertEqual(matches[1].chapter_evidence, "Unverified")

    def test_document_chapter_fallback_and_inferred_scope(self):
        docs = [(replace(self.book, title=name), {1: page("Practice problems", ["Use a thermistor."])})
                for name in ("Chapter_004.pdf", "Chapter 8.pdf", "Lab problems")]
        remark = dict(self.remark, scope="Chapter 4")
        matches = page_matches(remark, self.segments, docs)
        self.assertEqual([m.material.title for m in matches], ["Chapter_004.pdf", "Lab problems"])
        self.assertEqual([m.chapter_evidence for m in matches], ["4 · document title", "Unverified"])
        inferred = page_matches(dict(remark, scope_basis="inferred"), self.segments, docs)
        self.assertEqual([m.chapter_evidence for m in inferred],
                         ["4 · document title", "8 · document title", "Unverified"])
        mixed = replace(self.book, title="Chapter 8 review")
        visible = page_matches(remark, self.segments, [(mixed, {2: page("Chapter 4 thermistors")})])
        self.assertEqual(visible[0].chapter_evidence, "4 · page heading")

    def test_ungrounded_generic_opaque_or_missing_sources_produce_no_candidates(self):
        for topic in ("capacitors", "question", "chapter 3", ""):
            with self.subTest(topic=topic):
                result = page_matches(dict(self.remark, topic=topic), self.segments, self.documents)
                self.assertEqual(result, [])
        self.assertEqual(page_matches(dict(self.remark, evidence=["s9999"]), self.segments, self.documents), [])
        self.assertEqual(page_matches(self.remark, self.segments, [(self.book, {})]), [])
        self.assertEqual(page_matches(self.remark, self.segments, []), [])

    def test_exclusion_keeps_original_context_and_neutral_page_evidence(self):
        text = "You won't be tested on thermistors."
        scoped = dict(self.remark, text=text, scope_basis="unknown", scope="", implication="")
        source = {"s0001": dict(self.segments["s0001"], text=text)}
        results = page_matches(scoped, source, self.documents)
        self.assertIn(8, [r.page for r in results])
        self.assertEqual(next(r.passage for r in results if r.page == 8), "Chapter 4 thermistors")
        self.assertEqual(scoped["text"], text)

    @unittest.skipUnless(os.environ.get("LECTURE_ASIDES_GUI_TESTS") == "1", "native desktop tests are opt-in")
    def test_window_preserves_exclusion_and_opens_the_matched_page(self):
        from lecture_asides.gui import App
        vault = Path(self.enterContext(tempfile.TemporaryDirectory()))
        root = tk.Tk()
        app = App(root, vault)
        self.addCleanup(app.close)
        lecture = app.desktop.library.create("Signals", "")
        self.segments["s0001"]["text"] = "Thermistors are excluded from this exam."
        self.remark.update(text="Thermistors are excluded from this exam.", implication="Do not study this topic.")
        put_json(lecture.state / "transcript.json", list(self.segments.values()))
        put_json(lecture.state / "analysis.json", {"remarks": [self.remark]})
        app.refresh(lecture.id)
        with patch("lecture_asides.materials.list_materials", return_value=[self.book]), \
             patch("lecture_asides.materials.analyzed_pages", return_value=self.documents[0][1]), \
             patch("lecture_asides.materials_ui.show_materials") as open_material:
            window = show_matches(app)
            def descendants(widget):
                for child in widget.winfo_children():
                    yield child
                    yield from descendants(child)
            widgets = list(descendants(window))
            evidence = next(w for w in widgets if isinstance(w, tk.Text))
            self.assertIn("Thermistors are excluded", evidence.get("1.0", "end"))
            table = next(w for w in widgets if isinstance(w, ttk.Treeview))
            self.assertEqual(len(table.get_children()), 1)
            self.assertEqual(table.set("0", "exercise"), "3.2, 3.3")
            self.assertEqual(table.set("0", "chapter"), "3 · page heading")
            next(w for w in widgets if isinstance(w, tk.Button) and w.cget("text") == "View original page").invoke()
            open_material.assert_called_once_with(app, material=self.book, page=7)
