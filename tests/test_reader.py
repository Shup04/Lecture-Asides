import json
import os
import tkinter as tk
import unittest
from importlib.resources import files
from types import SimpleNamespace

from lecture_asides.markdown import note_pages
from lecture_asides.reader import Reader, _page_rows, body


def sample_remarks():
    data = json.loads(files("lecture_asides").joinpath("data", "physics-lab.json").read_text())
    lecture = SimpleNamespace(id="sample", metadata=dict(title="Lab", course="Physics", created="2026-12-02"))
    return note_pages(lecture, data["segments"], data["analysis"])["Remarks"]


class RemarkLayoutTest(unittest.TestCase):
    def test_preserves_inferred_and_unspecified_scope_and_handwritten_lines(self):
        page = body(sample_remarks()).replace("Stated scope —", "Likely scope from context —", 1)
        page = page.replace("Stated scope — The first trial in the pendulum lab report.",
                            "Scope unspecified in the transcript")
        page += "\n- **exam** — I added this by hand.\n"
        rows = list(_page_rows(page, True))
        self.assertIn(("Deadline", "remark-kind"), rows)
        self.assertIn(("Likely scope from context — The afternoon and morning lab sections have separate deadlines.",
                       "remark-scope"), rows)
        self.assertIn(("Scope unspecified in the transcript", "remark-scope"), rows)
        self.assertIn(("- **exam** — I added this by hand.", None), rows)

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
