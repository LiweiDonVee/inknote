import json
from math import radians, tan
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np
import pymupdf as pdf

from inknote.baseline import baseline_measurement, validate_landmarks
from inknote.common import sha256, write_json
from inknote.geometry import adjacent_spans, apparent_thickness, measure


class GeometryTests(unittest.TestCase):
    def test_measurement_keeps_pdf_read_only_and_groups_adjacent_ink(self):
        with TemporaryDirectory() as directory, pdf.open() as document:
            root = Path(directory)
            source = root / "样本 sheet.pdf"
            page = document.new_page(width=144, height=144)
            for y in (10, 30):
                page.draw_rect(pdf.Rect(10, y, 22, y + 4), fill=(0, 0, 0), width=0)
                page.draw_rect(pdf.Rect(27, y, 39, y + 4), fill=(0, 0, 0), width=0)
            document.save(source)
            digest = sha256(source)
            spec = root / "reviewed.json"
            rows = [
                dict(id="line-a", kind="line", page=1, group="paragraph", bbox_px=[36, 36, 166, 63]),
                dict(id="line-b", kind="line", page=1, group="paragraph", bbox_px=[36, 122, 166, 146]),
                dict(id="word-a", kind="word", page=1, group="line-a", bbox_px=[39, 38, 96, 61]),
                dict(id="word-b", kind="word", page=1, group="line-a", bbox_px=[109, 38, 166, 61]),
            ]
            write_json(spec, dict(format="inknote-geometry/1", source_sha256=digest, dpi=300, regions=rows))
            result = measure(source, spec, root / "report.json")
            self.assertEqual(sha256(source), digest)
            self.assertAlmostEqual(result["summary"]["line_center_pitch_mm"]["median"], 20 * 25.4 / 72, delta=.1)
            self.assertAlmostEqual(result["summary"]["word_gap_mm"]["median"], 5 * 25.4 / 72, delta=.18)
            self.assertEqual(result, json.loads((root / "report.json").read_text(encoding="utf-8")))
            with self.assertRaisesRegex(ValueError, "new measurement"):
                measure(source, spec, root / "report.json")
            rows[0]["baseline_px"] = [[45, 55], [151, 55]]
            rows[1]["baseline_px"] = [[45, 138], [151, 138]]
            write_json(spec, dict(format="inknote-geometry/1", source_sha256=digest, dpi=300, regions=rows))
            anchored = measure(source, spec, root / "anchored.json")
            pair = next(pair for pair in anchored["pairs"] if pair["kind"] == "line")
            self.assertAlmostEqual(pair["baseline_pitch_mm"]["median"], 83 * 25.4 / 300, delta=.001)
            self.assertGreater(pair["window_clearance_mm"]["n"], 0)
            self.assertEqual(pair["left_shift_mm"], 0)
            write_json(spec, dict(format="inknote-geometry/1", source_sha256="0" * 64, dpi=300, regions=rows))
            with self.assertRaisesRegex(ValueError, "different PDF"):
                measure(source, spec, root / "invalid.json")

    def test_anchor_trend_curvature_and_stem_slant(self):
        points = [[x, 32 - tan(radians(1.2)) * x + 1.2 * ((x - 60) / 60) ** 2]
                  for x in range(0, 121, 4)]
        analysis = baseline_measurement(points, None, 1.)
        self.assertAlmostEqual(analysis["angle_deg"], 1.2, delta=.02)
        self.assertAlmostEqual(analysis["undulation_mm"], .552, delta=.02)
        self.assertLess(analysis["tangent_delta_deg"]["p10"], -1)
        self.assertGreater(analysis["tangent_delta_deg"]["p90"], 1)
        flat = baseline_measurement([[5., 20.], [125., 20.]], [[[65., 20.], [66., 15.]]], 1.)
        self.assertIsNone(flat["undulation_mm"])
        self.assertAlmostEqual(flat["stem_slant"]["median_deg"], 11.31, delta=.02)
        self.assertEqual(flat["stem_slant"]["local_normal_count"], 0)
        with self.assertRaisesRegex(ValueError, "increasing x"):
            validate_landmarks(dict(id="wrong", kind="line", bbox_px=[0, 0, 200, 100],
                                    baseline_px=[[37, 24], [37, 23]]))

    def test_full_ink_crop_has_finite_thickness(self):
        result = apparent_thickness(np.ones((5, 9), dtype=np.uint8), 25.4 / 300)
        self.assertLess(result["median"], 1)

    def test_pair_groups_respect_pages_and_retain_projection_overlap(self):
        rows = [dict(page=page, kind="glyph", group="word", id=key, ink_bbox_px=box)
                for page, key, box in [(1, "a", [1, 2, 8, 6]), (1, "b", [7, 2, 12, 6]),
                                       (2, "c", [1, 2, 6, 6])]]
        pairs = adjacent_spans(rows, .1)
        self.assertEqual(len(pairs), 1)
        self.assertEqual(pairs[0]["gap_mm"], -.1)
