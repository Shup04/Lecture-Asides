import base64
from pathlib import Path
import json
import shutil
import subprocess
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from lecture_asides import materials
from lecture_asides.library import Library


def draw_pdf(path, count=3):
    """Small PDF with a colored graph, horizontal axis, and a distinct label on each page."""
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>",
               b"<< /Type /Pages /Count %d /Kids [%s] >>" % (
                   count, b" ".join(f"{4 + i*2} 0 R".encode() for i in range(count))),
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    for i in range(count):
        stream = (b"0 0 1 rg 60 40 130 50 re f 0 0 0 RG 2 w 20 30 m 250 30 l S "
                  + f"BT /F1 14 Tf 40 130 Td (Figure {i+1}: temperature) Tj ET".encode())
        objects.extend([b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 320 160] "
                        b"/Resources << /Font << /F1 3 0 R >> >> /Contents %d 0 R >>" % (5 + i*2),
                        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream"])
    data = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, obj in enumerate(objects, 1):
        offsets.append(len(data))
        data.extend(f"{i} 0 obj\n".encode() + obj + b"\nendobj\n")
    start = len(data)
    data.extend(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1))
    data.extend(b"".join(b"%010d 00000 n \n" % num for num in offsets))
    data.extend(b"trailer\n<< /Root 1 0 R /Size %d >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, start))
    path.write_bytes(data)


def response(title="Thermistors"):
    result = {"title": title, "notes": ["Use the resistance curve."], "importance": "Worked example",
              "visual": "A blue curve plots resistance against temperature.",
              "problems": [{"identifier": "Q3", "description": "Calculate the thermistor resistance."}]}
    return SimpleNamespace(status="completed", output_text=json.dumps(result))


@unittest.skipUnless(shutil.which("pdftoppm") and shutil.which("pdfinfo"), "Poppler required")
class MaterialTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.lecture = Library(self.directory / "Vault").create("Comms lab", "")
        self.pdf = self.directory / "Chapter 3.pdf"
        draw_pdf(self.pdf)

    def test_slide_only_copy_render_and_reimport(self):
        item = materials.attach(self.lecture, self.pdf)
        self.assertEqual(item, materials.attach(self.lecture, self.pdf))
        self.assertEqual(materials.list_materials(self.lecture), [item])
        self.assertEqual(item.pages, 3)
        self.pdf.unlink()
        self.assertTrue(item.source.exists())
        image = materials.preview_page(self.lecture, item, 2)
        self.assertEqual(image.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")
        from struct import unpack
        self.assertEqual(unpack(">II", image.read_bytes()[16:24]), (1800, 900))
        from unittest.mock import patch
        with patch("lecture_asides.materials._run", side_effect=AssertionError):
            self.assertEqual(materials.preview_page(self.lecture, item, 2), image)
        with self.assertRaises(ValueError):
            materials.preview_page(self.lecture, item, 4)
        other = self.lecture.library.create("Different lecture", "")
        with self.assertRaises(ValueError):
            materials.preview_page(other, item, 2)

    def test_whole_deck_can_stop_after_a_page_and_omit_boilerplate(self):
        draw_pdf(self.pdf, count=60)
        item = materials.attach(self.lecture, self.pdf)
        cancelled = threading.Event()
        client = Mock()
        agenda = dict(title="Agenda", notes=[], visual="", importance="", problems=[])
        client.responses.create.side_effect = [SimpleNamespace(status="completed", output_text=json.dumps(agenda)),
                                               response()]
        with self.assertRaisesRegex(RuntimeError, "Stopped visual analysis"):
            materials.analyze_pages(self.lecture, item, 1, 60, client=client, cancel_event=cancelled,
                                    progress=lambda *_: cancelled.set())
        self.assertEqual(client.responses.create.call_count, 1)
        self.assertEqual(set(materials.analyzed_pages(self.lecture, item)), {1})
        note = materials.analyze_pages(self.lecture, item, 1, 2, client=client)
        self.assertEqual(client.responses.create.call_count, 2)
        self.assertNotIn("## Page 1", note.read_text())
        self.assertIn("## Page 2", note.read_text())
        self.assertIn("2 of 60 pages", note.read_text())

    def test_chapter_range_sends_only_requested_page_images_and_can_resume(self):
        item = materials.attach(self.lecture, self.pdf, kind="textbook")
        client = Mock()
        client.responses.create.side_effect = [response(), RuntimeError("sensitive source data"), response("Example")]
        progress = []
        with self.assertRaisesRegex(RuntimeError, "page 3"):
            materials.analyze_pages(self.lecture, item, 2, 3, client=client, progress=lambda *p: progress.append(p))
        self.assertEqual(progress, [(1, 2)])
        path = materials.page_notes_path(self.lecture, item)
        self.assertIn("1 of 3 pages", path.read_text())
        self.assertEqual(list(materials.analyzed_pages(self.lecture, item)), [2])
        result = materials.analyze_pages(self.lecture, item, 2, 3, client=client)
        self.assertEqual(result, path)
        self.assertIn("2 of 3 pages", path.read_text())
        self.assertIn("source.pdf#page=3", path.read_text())
        self.assertIn(f"![[Materials/{self.lecture.id}/{item.id}/source.pdf#page=3]]", path.read_text())
        self.assertIn("**Q3**", path.read_text())
        self.assertIn("^page-3", path.read_text())
        self.assertEqual(client.responses.create.call_count, 3)
        for call, page in zip(client.responses.create.call_args_list, [2, 3, 3]):
            payload = call.kwargs["input"][0]["content"]
            self.assertEqual(payload[0]["text"], f"Textbook, page {page}.")
            self.assertEqual(base64.b64decode(payload[1]["image_url"].split(",", 1)[1]),
                             materials.preview_page(self.lecture, item, page).read_bytes())
            self.assertFalse(call.kwargs["store"])
        self.assertEqual(materials.analyze_pages(self.lecture, item, 2, 3), path)
        edited = path.read_text() + "My handwritten note."
        path.write_text(edited)
        draft = materials.analyze_pages(self.lecture, item, 2, 3)
        self.assertEqual(path.read_text(), edited)
        self.assertIn("2 of 3 pages", draft.read_text())
        self.assertNotEqual(draft, path)

    def test_invalid_documents_unsafe_paths_and_ranges(self):
        item = materials.attach(self.lecture, self.pdf)
        for first, last in ((0, 1), (3, 2), (1, 100000), (1.0, 2)):
            with self.assertRaises(ValueError):
                materials.analyze_pages(self.lecture, item, first, last)
        bad = self.directory / "bad.pptx"
        bad.write_bytes(b"invalid package")
        with self.assertRaises(ValueError):
            materials.attach(self.lecture, bad)
        self.assertEqual(materials.list_materials(self.lecture), [item])
        (item.pdf.parent / ".page-1.png").symlink_to(self.pdf)
        with self.assertRaises(ValueError):
            materials.preview_page(self.lecture, item, 1)
        (self.lecture.library.vault / "Notes" / "Materials").symlink_to(self.directory, target_is_directory=True)
        with self.assertRaises(ValueError):
            materials.page_notes_path(self.lecture, item)

    def test_cache_only_review_never_uploads_after_another_window_changes_the_cache(self):
        item = materials.attach(self.lecture, self.pdf)
        client = Mock()
        client.responses.create.return_value = response()
        materials.analyze_pages(self.lecture, item, 1, 1, client=client)
        client.reset_mock()
        materials.analyze_pages(self.lecture, item, 1, 1, client=client, allow_remote=False)
        (item.pdf.parent / ".analysis.json").unlink()
        with self.assertRaisesRegex(ValueError, "saved analysis changed"):
            materials.analyze_pages(self.lecture, item, 1, 1, client=client, allow_remote=False)
        client.responses.create.assert_not_called()

    @unittest.skipUnless(shutil.which("libreoffice"), "LibreOffice Impress required")
    def test_powerpoint_render_preserves_entire_diagram_and_text(self):
        doc = self.directory / "Circuit.fodp"
        doc.write_text('''<?xml version="1.0" encoding="UTF-8"?>
<office:document xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
 xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0"
 xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0"
 xmlns:svg="urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0"
 xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"
 xmlns:presentation="urn:oasis:names:tc:opendocument:xmlns:presentation:1.0"
 office:version="1.3" office:mimetype="application/vnd.oasis.opendocument.presentation">
 <office:automatic-styles><style:style style:name="Blue" style:family="graphic">
 <style:graphic-properties draw:fill="solid" draw:fill-color="#0055ee"/>
 </style:style></office:automatic-styles>
 <office:body><office:presentation><draw:page draw:name="Circuit">
 <draw:rect draw:style-name="Blue" svg:x="2cm" svg:y="2cm" svg:width="5cm" svg:height="4cm">
 <text:p>Thermistor bridge</text:p></draw:rect></draw:page>
 <draw:page draw:name="Appendix" presentation:visibility="hidden"/>
 </office:presentation></office:body></office:document>''', encoding="utf-8")
        subprocess.run(["libreoffice", "-env:UserInstallation=" + (self.directory / "fixture-profile").as_uri(),
                        "--headless", "--convert-to", "pptx", "--outdir", str(self.directory), str(doc)],
                       stdin=subprocess.DEVNULL, capture_output=True, timeout=40, check=True)
        item = materials.attach(self.lecture, doc.with_suffix(".pptx"))
        self.assertEqual(item.source.suffix, ".pptx")
        self.assertEqual(item.pages, 2)
        image = materials.preview_page(self.lecture, item, 1)
        self.assertTrue(image.is_file())
        # Verify the specific blue shape from the slide, using Poppler's raw RGB output.
        rgb = subprocess.check_output(["pdftoppm", "-f", "1", "-l", "1", "-singlefile", "-scale-to", "200",
                                       str(item.pdf)])
        self.assertIn(b"\x00\x55\xee" * 10, rgb)
        words = subprocess.check_output(["pdftotext", str(item.pdf), "-"])
        self.assertIn(b"Thermistor bridge", b" ".join(words.split()))
