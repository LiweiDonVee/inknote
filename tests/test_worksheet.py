import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
import pymupdf as pdf

from inknote.common import sha256
from inknote.rendering import Line, PenRenderer, note_sections
from inknote.worksheet import LABEL, OriginalInk, load_blocks, place, rotated_bounds, save_worksheet, worksheet


class WorksheetTests(unittest.TestCase):
    def test_word_wrap_precedes_independent_generation(self):
        engine = object.__new__(PenRenderer)
        engine.char_width = 1.
        engine.scale, engine.stroke, engine.gap = 1., .25, 1.
        engine.pen = SimpleNamespace(strokes=lambda _: [(0, 3)])
        sampled = []

        def sample(text, seed):
            sampled.append((text, seed))
            pairs = [(word, np.array([[0., -.5, 1], [len(word), 2., 1], [0., 0., 1]])) for word in text.split()]
            return pairs, .01

        engine.sample = sample
        text = "A short note with useful words."
        rows = list(engine.independent_rows(text, 27, 11))
        self.assertEqual(" ".join(line.source for _, line in rows), text)
        self.assertGreater(len(rows), 1)
        self.assertEqual(len({seed for seed, _ in rows}), len(rows))
        self.assertEqual(sampled, [(line.source, seed) for seed, line in rows])

        sampled.clear()
        curved = list(engine.independent_rows(text, 27, 11, curve_scale=.87))
        self.assertEqual([row_seed for row_seed, _ in curved], [row_seed for row_seed, _ in rows])
        self.assertEqual(sampled, [(line.source, seed) for seed, line in rows])
        self.assertTrue(all(line.curved[0].width == line.width for _, line in curved))
        self.assertTrue(any(line.curved[0].svg != line.svg for _, line in curved))

    def test_contains_rotated_descenders_and_detects_print(self):
        rotated = rotated_bounds((0, -9, 280, 3), 1, 1)
        self.assertAlmostEqual(rotated.y1, 7.886, places=2)
        with pdf.open() as doc:
            page = doc.new_page(width=360, height=440)
            page.draw_line((38, 70), (215, 70), width=3)
            shape = Line("Printed line", 140, -7, 3, "")
            with self.assertRaisesRegex(ValueError, "original ink"):
                place(shape, 0, 1, 65, pdf.Rect(32, 61, 230, 90), (0, 0, 0), OriginalInk(page), [])

    def test_template_hash_and_exactly_once_lines(self):
        sections = note_sections("First line\n\nSecond line")
        pages = [pdf.Rect(0, 0, 360, 400)]
        data = {"format": "inknote-worksheet/1", "template_sha256": "digest",
                "blocks": [{"id": "first", "page": 1, "box_pt": [30, 60, 330, 130], "lines": [1, 1]}]}
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            load_blocks(data, "other", sections, pages)
        with self.assertRaisesRegex(ValueError, "Unplaced source lines: 3"):
            load_blocks(data, "digest", sections, pages)
        data["blocks"].append({"id": "second", "page": 1, "box_pt": [30, 180, 330, 255], "lines": [1, 3]})
        with self.assertRaisesRegex(ValueError, "overlaps another block"):
            load_blocks(data, "digest", sections, pages)

    def test_repeatable_overlay_preserves_original_pixels(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            template = root / "printed.pdf"
            with pdf.open() as doc:
                page = doc.new_page(width=360, height=440)
                page.insert_text((35, 47), "Original prompt", fontsize=12)
                page.draw_rect(pdf.Rect(240, 33, 325, 110), color=(0, 0, .4), fill=(.8, .9, 1))
                page.insert_link({"kind": pdf.LINK_URI, "from": pdf.Rect(30, 32, 133, 50), "uri": "https://example.invalid/"})
                doc.save(template)
            digest = sha256(template)
            text_file = root / "answers.txt"
            text_file.write_text("This is an answer.\nAnother line.\n$$\\lim_{x\\to0^-}x=0$$\n", encoding="utf-8")
            layout_path = root / "layout.json"
            layout_path.write_text(json.dumps({"format": "inknote-worksheet/1", "template_sha256": digest,
                "blocks": [{"id": "Q1", "page": 1, "box_pt": [34, 69, 230, 235], "lines": [1, 3]}]}), encoding="utf-8")
            profile = root / "profile.json"
            profile.write_text("{}", encoding="utf-8")
            fitted = {"scope": "public-nist", "reference": {"geometry": {"line_pitch_mm": 7.}}, "pengpt": {"cached": True}}
            mock_engine = SimpleNamespace(stroke=.1, independent_rows=lambda text, seed, width: [
                (seed, Line(text, 19, -3, 2, '<path d="M0 0 L9 -2 L18 1" stroke="navy" fill="none"/>'))])
            with patch("inknote.worksheet.load_profile", return_value=fitted), patch("inknote.worksheet.PenRenderer", return_value=mock_engine):
                first = worksheet(template, layout_path, text_file, profile, root, root / "one", seed=27, dpi=120)
                second = worksheet(template, layout_path, text_file, profile, root, root / "two", seed=27, dpi=120)
            self.assertEqual(first["lines"][:2], second["lines"][:2])
            self.assertNotEqual(first["lines"][0]["rotation_deg"], first["lines"][1]["rotation_deg"])
            self.assertEqual(first["lines"][-1]["rotation_deg"], 0)
            self.assertEqual(sha256(template), digest)
            self.assertEqual(sha256(root / "one/page-001.png"), sha256(root / "two/page-001.png"))
            with pdf.open(template) as before, pdf.open(root / "one/worksheet.pdf") as after:
                self.assertEqual(before[0].rect, after[0].rect)
                self.assertEqual(before[0].get_links()[0]["uri"], after[0].get_links()[0]["uri"])
                self.assertIn(LABEL.replace("  ", " "), " ".join(after[0].get_text().split()))
                clip = pdf.Rect(30, 30, 330, 67)
                old = np.frombuffer(before[0].get_pixmap(clip=clip).samples, dtype=np.uint8).astype(int)
                new = np.frombuffer(after[0].get_pixmap(clip=clip).samples, dtype=np.uint8).astype(int)
                self.assertLessEqual(np.abs(old - new).max(), 1)

    def test_image_only_uses_the_exact_png_and_displayed_page_extent(self):
        with TemporaryDirectory() as folder, pdf.open() as doc:
            target = Path(folder)
            page = doc.new_page(width=252.42, height=363.77)
            page.set_cropbox(pdf.Rect(12.5, 15, 232.35, 349.57))
            crop = page.cropbox
            page.insert_text((24, 38), "Synthetic public prompt")
            widget = pdf.Widget()
            widget.field_type = pdf.PDF_WIDGET_TYPE_TEXT
            widget.field_name = "synthetic-field"
            widget.field_value = "Sample value"
            widget.rect = pdf.Rect(32, 66, 115, 86)
            page.add_widget(widget)
            page.add_text_annot((135, 95), "Synthetic note")
            page.set_rotation(90)
            view = page.rect
            save_worksheet(doc, {1: ['<rect x="100" y="130" width="53" height="30" fill="green"/>']},
                           {1: ((24, 200), pdf.Rect(20, 185, 320, 205))},
                           target, 180, pdf_mode="image-only")
            self.assertIn("GENERATED PRACTICE", doc[0].get_text())
            self.assertEqual(doc[0].rotation, 90)
            self.assertEqual(doc[0].cropbox, crop)
            expected = pdf.Pixmap(target / "page-001.png")
            self.assertEqual(expected.samples, doc[0].get_pixmap(dpi=180).samples)
            with pdf.open(target / "worksheet.pdf") as export:
                page = export[0]
                images = page.get_images(full=True)
                self.assertEqual(page.rect, view)
                self.assertEqual(page.rotation, 0)
                self.assertEqual(len(images), 1)
                self.assertEqual(page.get_bboxlog(), [("fill-image", tuple(view))])
                self.assertFalse(page.get_fonts() or page.annot_xrefs())
                self.assertEqual(export.xref_get_key(export.pdf_catalog(), "AcroForm")[0], "null")
                self.assertEqual(pdf.Pixmap(export, images[0][0]).samples, expected.samples)
                red, green, _ = page.get_pixmap().pixel(120, 145)
                self.assertGreater(green, red + 60)

    def test_image_only_rejects_an_image_that_does_not_fill_the_page(self):
        insert_image = pdf.Page.insert_image

        def insert_inset_image(page, rect, **options):
            return insert_image(page, pdf.Rect(rect.x0 + 12, rect.y0, rect.x1, rect.y1), **options)

        with TemporaryDirectory() as folder, pdf.open() as doc:
            doc.new_page(width=240, height=280)
            with patch.object(pdf.Page, "insert_image", insert_inset_image):
                with self.assertRaisesRegex(ValueError, "single full-page image"):
                    save_worksheet(doc, {1: []}, {1: ((20, 250), pdf.Rect(20, 240, 215, 260))},
                                   Path(folder), 120, pdf_mode="image-only")

    def test_rotated_crop_keeps_print_and_view_coordinates(self):
        with TemporaryDirectory() as folder, pdf.open() as doc:
            target = Path(folder)
            page = doc.new_page(width=440, height=540)
            crop = pdf.Rect(14, 22, 428, 512)
            page.set_cropbox(crop)
            page.insert_text((43, 57), "Rotated printed question")
            page.set_rotation(90)
            view = page.rect
            old = page.get_pixmap()
            save_worksheet(doc, {1: ['<rect x="100" y="130" width="53" height="30" fill="green"/>']},
                           {1: ((24, 390), pdf.Rect(20, 378, 400, 395))}, target, 120)
            with pdf.open(target / "worksheet.pdf") as exported:
                actual = exported[0]
                self.assertEqual(actual.cropbox, crop)
                self.assertEqual(actual.rotation, 90)
                self.assertEqual(actual.rect, view)
                self.assertIn("Rotated printed question", actual.get_text())
                new = actual.get_pixmap()
            rgb = np.frombuffer(new.samples, dtype=np.uint8).reshape(new.height, new.width, 3)
            self.assertGreater(int(rgb[145, 120, 1]), int(rgb[145, 120, 0]) + 60)
            delta = np.abs(np.frombuffer(old.samples, dtype=np.uint8).astype(int).reshape(rgb.shape) - rgb)
            delta[127:164, 97:157] = 0
            delta[375:397, 20:400] = 0
            self.assertLessEqual(delta.max(), 1)


if __name__ == "__main__":
    unittest.main()
