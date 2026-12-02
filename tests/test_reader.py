import json
import os
import tkinter as tk
import unittest
from importlib.resources import files
from types import SimpleNamespace

from lecture_asides.markdown import SPELLING_NOTE, note_pages
from lecture_asides.reader import Reader, body, page_rows


def sample_remarks():
    data = json.loads(files("lecture_asides").joinpath("data", "physics-lab.json").read_text())
    lecture = SimpleNamespace(id="sample", metadata=dict(title="Lab", course="Physics", created="2026-12-02"))
    return note_pages(lecture, data["segments"], data["analysis"])["Remarks"]


class RemarkLayoutTest(unittest.TestCase):
    def test_preserves_inferred_and_unspecified_scope_and_handwritten_lines(self):
        page = sample_remarks().replace("Stated scope —", "Likely scope from context —", 1)
        page = page.replace("Stated scope — The first trial in the pendulum lab report.",
                            "Scope unspecified in the transcript")
        page += "\n- **exam** — I added this by hand.\n"
        rows = list(page_rows(page))
        self.assertIn(("Deadline", "remark-kind"), rows)
        self.assertIn(("Likely scope from context — The afternoon and morning lab sections have separate deadlines.",
                       "remark-scope"), rows)
        self.assertIn(("Scope unspecified in the transcript", "remark-scope"), rows)
        self.assertIn(("- **exam** — I added this by hand.", None), rows)

    def legacy_page(self):
        lecture = SimpleNamespace(id="lab", metadata=dict(title="Discussion", course="", created="2026-12-02"))
        segments = [
            {"id": "s0001", "start": 64, "speaker": "Speaker 2", "text": "Do both trials count?"},
            {"id": "s0002", "start": 65, "speaker": "Speaker 1", "text": "Only the second — the first is practice."},
        ]
        analysis = {"notes": [], "keynotes": [
            {"kind": "clarification", "text": "Report only the second trial.", "evidence": ["s0001", "s0002"]},
        ]}
        return note_pages(lecture, segments, analysis)["Keynotes"]

    def test_legacy_keynotes_pair_each_quote_with_its_own_playback_and_passage(self):
        page = self.legacy_page()
        repeat = "[[Transcripts/lab#^s0001|01:04]]"
        page = page.replace(repeat, repeat + " " + repeat) + "\n" + SPELLING_NOTE
        rows = list(page_rows(page))
        self.assertEqual(rows, [
            ("Clarification", "remark-kind"), ("Report only the second trial.", "remark-statement"),
            ("Do both trials count?", "remark-quote"),
            ("Speaker 2  ·  Replay [01:04](#audio-time=01:04)  ·  [[Transcripts/lab#^s0001|Transcript]]", "remark-source"),
            ("Only the second — the first is practice.", "remark-quote"),
            ("Speaker 1  ·  Replay [01:05](#audio-time=01:05)  ·  [[Transcripts/lab#^s0002|Transcript]]", "remark-source"),
            (SPELLING_NOTE, None),
        ])

    def test_mismatched_or_handwritten_evidence_remains_visible(self):
        page = self.legacy_page()
        for edited in (page.replace("Speaker 2, 01:04", "Speaker 2, 01:05"),
                       page.replace("  > Do both trials count? — Speaker 2, 01:04", ""),
                       page.replace("  > Do both trials count?", "  My own addition.\n  > Do both trials count?")):
            self.assertEqual(list(page_rows(edited)), [(line, None) for line in body(edited).splitlines()])
        fenced = page + "\n```markdown\n" + body(page) + "```\n"
        rows = list(page_rows(fenced))
        self.assertEqual(sum(style == "remark-kind" for _, style in rows), 1)
        self.assertIn((body(page).splitlines()[0], None), rows)

    def test_modern_summary_and_handwritten_page_keep_normal_markdown(self):
        sample = json.loads(files("lecture_asides").joinpath("data", "physics-lab.json").read_text())
        lecture = SimpleNamespace(id="sample", metadata=dict(title="Lab", course="", created="2026-12-02"))
        summary = note_pages(lecture, sample["segments"], sample["analysis"])["Keynotes"]
        for page in [summary, body(self.legacy_page())]:
            self.assertEqual(list(page_rows(page)), [(line, None) for line in body(page).splitlines()])

    @unittest.skipUnless(os.environ.get("LECTURE_ASIDES_GUI_TESTS") == "1", "desktop interaction tests are opt-in")
    def test_classic_disclosure_skips_collapsed_links_and_opens_with_mouse_or_keyboard(self):
        root = tk.Tk()
        self.addCleanup(root.destroy)
        played = []
        reader = Reader(root, play_at=played.append, jump_to=lambda _: None)
        reader.pack(fill="both", expand=True)
        page = self.legacy_page()
        reader.show(page + body(page))
        root.geometry("570x330")
        root.update()
        widget = reader.text

        def visible():
            return str(widget.tk.call(widget._w, "get", "-displaychars", "1.0", "end"))

        self.assertEqual(visible().count("Show 2 source passages"), 2)
        self.assertNotIn("Do both trials count?", visible())
        widget.focus_force()
        widget.event_generate("<Tab>")
        widget.event_generate("<Tab>")
        self.assertEqual(reader.keyboard_link, 5)
        widget.event_generate("<Shift-Tab>")
        widget.event_generate("<Return>")
        self.assertEqual(visible().count("Do both trials count?"), 1)
        widget.event_generate("<Tab>")
        widget.event_generate("<Return>")
        self.assertEqual(played, [64])
        start = reader.links[0][0]
        x, y, width, height = widget.bbox(start)
        widget.event_generate("<Motion>", x=x + width // 2, y=y + height // 2)
        widget.event_generate("<Button-1>", x=x + width // 2, y=y + height // 2)
        self.assertEqual(visible().count("Show 2 source passages"), 2)
        self.assertNotIn("Do both trials count?", visible())

    @unittest.skipUnless(os.environ.get("LECTURE_ASIDES_GUI_TESTS") == "1", "desktop interaction tests are opt-in")
    def test_sample_quotation_links_and_short_page_scrollbar(self):
        root = tk.Tk()
        self.addCleanup(root.destroy)
        root.geometry("650x320")
        played, opened = [], []
        reader = Reader(root, play_at=played.append, jump_to=opened.append)
        reader.pack(fill="both", expand=True)
        reader.show(sample_remarks())
        root.update()
        self.assertTrue(reader.scrollbar.winfo_ismapped())
        text = reader.text.get("1.0", "end")
        self.assertIn("Speaker 2  ·  Replay 00:11  ·  Transcript", text)
        for _, _, action, argument in reader.links:
            action(argument)
        self.assertEqual(played, [11, 15, 0, 23])
        self.assertEqual(opened, ["s0002", "s0003", "s0001", "s0004"])
        reader.show("A short note.")
        root.update()
        self.assertFalse(reader.scrollbar.winfo_ismapped())
