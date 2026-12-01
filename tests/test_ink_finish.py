from collections import defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np
import pymupdf as pdf

from inknote.ink_finish import DENSITY_FLOOR, deposit_ink, scan_opacity
from inknote.worksheet import LABEL, save_worksheet


class InkFinishTests(unittest.TestCase):
    def test_opacity_is_reproducible_and_leaves_clear_paper(self):
        alpha = np.zeros((64, 84), dtype=np.float32)
        alpha[25:38, 15:68] = 1
        ink = scan_opacity(alpha, 27)
        self.assertEqual(ink.shape, (32, 42))
        np.testing.assert_array_equal(ink, scan_opacity(alpha, 27))
        self.assertFalse(np.array_equal(ink, scan_opacity(alpha, 29)))
        self.assertEqual(float(ink[:8, :].max()), 0)
        self.assertGreaterEqual(float(ink[14:17, 14:21].min()), DENSITY_FLOOR - 1e-6)

    def test_a_thin_minus_stays_contiguous_after_softening(self):
        alpha = np.zeros((44, 64), dtype=np.float32)
        alpha[22:25, 16:48] = 1
        ink = scan_opacity(alpha, 27)
        self.assertTrue(np.all(ink[11, 9:23] >= .5))
        self.assertFalse((ink[:8] > 0).any())

    def test_deposit_varies_at_edges_and_keeps_the_original_stroke(self):
        alpha = np.zeros((16, 24), dtype=np.float32)
        alpha[7:10, 4:20] = .8
        texture = np.full_like(alpha, -1)
        texture[:, 12:] = 1
        ink = deposit_ink(alpha, texture)
        np.testing.assert_array_equal(ink[alpha > 0], alpha[alpha > 0])
        self.assertGreater(float(ink[6, 15]), float(ink[6, 9]))
        self.assertGreater(float(ink[6, 9]), 0)
        self.assertEqual(float(ink[:6].max()), 0)

    def test_small_marks_stay_visible_and_separate(self):
        alpha = np.zeros((44, 64), dtype=np.float32)
        alpha[18:21, 16:19] = 1
        alpha[18:21, 26:45] = 1
        ink = scan_opacity(alpha, 27)
        self.assertGreater(float(ink[9, 8]), .5)
        self.assertLess(float(ink[9:11, 11].max()), .1)
        self.assertTrue(np.all(ink[9, 14:21] >= .5))

    def test_high_contrast_darkens_the_core_and_leaves_the_gap(self):
        alpha = np.zeros((48, 72), dtype=np.float32)
        alpha[16:31, 8:26] = 1
        alpha[22:25, 40:65] = 1
        normal = scan_opacity(alpha, 27)
        strong = scan_opacity(alpha, 27, "scan-contrast")
        np.testing.assert_array_equal(strong, scan_opacity(alpha, 27, "scan-contrast"))
        self.assertGreater(float(strong[10:13, 6:10].mean()), float(normal[10:13, 6:10].mean()))
        self.assertTrue(np.all(strong[11, 21:31] >= .5))
        self.assertFalse(strong[:, 16].any())

    def test_scan_layer_fits_fractional_bounds_on_a_rotated_crop(self):
        with TemporaryDirectory() as folder, pdf.open() as doc:
            target = Path(folder)
            page = doc.new_page(width=440, height=540)
            crop = pdf.Rect(14, 22, 428, 512)
            page.set_cropbox(crop)
            page.insert_text((43, 57), "Original printed prompt")
            page.set_rotation(90)
            old = page.get_pixmap()
            box = pdf.Rect(100.27, 130.13, 152.74, 161.17)
            layers = defaultdict(list, {1: [f'<rect x="{box.x0}" y="{box.y0}" width="{box.width}" '
                                             f'height="{box.height}" fill="navy"/>']})
            save_worksheet(doc, layers, {1: ((24, 390), None)}, target, 120, ink_bounds={1: box}, seed=27)
            with pdf.open(target / "worksheet.pdf") as exported:
                actual = exported[0]
                self.assertEqual(actual.cropbox, crop)
                self.assertEqual(actual.rotation, 90)
                self.assertIn("Original printed prompt", actual.get_text())
                self.assertIn("GENERATED PRACTICE", actual.get_text())
                new = actual.get_pixmap()
            rgb = np.frombuffer(new.samples, dtype=np.uint8).reshape(new.height, new.width, 3)
            self.assertLess(int(rgb[145, 120].max()), 48)
            original = np.frombuffer(old.samples, dtype=np.uint8).reshape(rgb.shape)
            delta = np.abs(original.astype(np.int16) - rgb).max(axis=2)
            delta[126:165, 96:157] = 0
            delta[375:397, 20:400] = 0
            # MuPDF can round antialiasing at existing print edges to a nearby
            # shade when the PDF contains a transparency group.
            self.assertLessEqual(int(delta.max()), 2)
            self.assertFalse(delta[original.min(axis=2) == 255].any())
            svg = (target / "answers-001.svg").read_text(encoding="utf-8")
            self.assertIn('fill="navy"', svg)
            self.assertIn(LABEL, svg)
            self.assertNotIn("<image", svg)


if __name__ == "__main__":
    unittest.main()
