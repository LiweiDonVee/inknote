import json
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
import unittest

from matplotlib.transforms import Bbox

from inknote.common import sha256
from inknote.matchmath import draw_formula, draw_rule, load_glyphs
from inknote.rendering import math_line


class HandMathTests(unittest.TestCase):
    def test_hand_style_keeps_core_formula_boxes_and_tokens(self):
        examples = (
            r"x^2", r"x_{i+1}", r"\frac{1}{2}", r"\int_{-\pi/3}^{\pi/3}x^2\,dx",
            r"\lim_{x\to0^-}\frac{\sin x}{x}=1", r"\sqrt[3]{1+\frac{\theta^2}{y^2}}",
            r"y'\ne \theta\cdot x",
        )
        for expression in examples:
            with self.subTest(expression=expression):
                plain = math_line(expression, show_label=False)
                hand = math_line(expression, show_label=False, style="handwritten")
                self.assertEqual((plain.width, plain.top, plain.bottom), (hand.width, hand.top, hand.bottom))
                self.assertEqual(hand.source, expression)
                self.assertEqual(hand.math_style, "handwritten")
                self.assertFalse(hand.math_fallback)
                self.assertIn("<path ", hand.svg)
                self.assertNotIn("<image ", hand.svg)
                if r"\frac" in expression:
                    self.assertIn("<rect ", hand.svg)

    def test_special_math_face_is_printed_with_visible_label(self):
        for expression in (r"\mathcal{F}(x)", r"\mathbf{x}"):
            with self.subTest(expression=expression):
                row = math_line(expression, show_label=False, style="handwritten")
                self.assertEqual(row.math_style, "typeset")
                self.assertTrue(row.math_fallback)
                self.assertIn(">TYPESET<", row.svg)
                self.assertIn("<image ", row.svg)

    def test_matched_strokes_are_seeded_and_keep_parser_geometry(self):
        expression = r"\lim_{x\to0^-}\frac{\sin x}{x}=1,\qquad \int_0^1x_t^2\,dx=\sqrt{\theta}"
        ordinary = math_line(expression, show_label=False)
        pen = (.32, {"x": [[[[0., .1], [1., .9]], [[.95, 0.], [.07, 1.]]]]})
        first = math_line(expression, show_label=False, style="matched", pen=pen, seed=13)
        repeat = math_line(expression, show_label=False, style="matched", pen=pen, seed=13)
        another = math_line(expression, show_label=False, style="matched", pen=pen, seed=14)
        self.assertEqual(first.math_style, "matched")
        self.assertEqual(first.source, expression)
        self.assertEqual((first.width, first.top, first.bottom), (ordinary.width, ordinary.top, ordinary.bottom))
        self.assertIn('stroke-linecap="round"', first.svg)
        self.assertNotIn("<image ", first.svg)
        self.assertEqual(first.svg, repeat.svg)
        self.assertNotEqual(first.svg, another.svg)

    def test_reviewed_glyphs_are_bound_to_their_profile(self):
        with TemporaryDirectory() as name:
            root = Path(name)
            profile = root / "profile.json"
            profile.write_text("{}", encoding="utf-8")
            bank = root / "glyphs.json"
            data = {"format": "inknote-math-glyphs/1", "profile_sha256": sha256(profile),
                    "glyphs": {"x": [[[[0, 0], [1, 1]]]]}}
            bank.write_text(json.dumps(data), encoding="utf-8")
            self.assertEqual(load_glyphs(bank, profile), data["glyphs"])
            profile.write_text('{"style": "different"}', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "different PenGPT profile"):
                load_glyphs(bank, profile)

    def test_implication_keeps_adjacent_math_in_handwritten_paths(self):
        expression = r"f'(x)>0\Rightarrow x>0"
        regular = math_line(expression, show_label=False)
        styled = math_line(expression, show_label=False, style="matched")
        self.assertEqual(styled.source, expression)
        self.assertEqual(styled.math_style, "matched")
        self.assertEqual((styled.width, styled.top, styled.bottom), (regular.width, regular.top, regular.bottom))
        self.assertFalse(styled.math_fallback)
        self.assertNotIn("<image", styled.svg)

    def test_curved_fraction_rule_keeps_numerator_and_denominator_clearance(self):
        bar = Bbox.from_extents(2, 4, 18, 4.83)
        numerator = Bbox.from_extents(3, 5.35, 12, 10)
        denominator = Bbox.from_extents(4, -1, 13, 3.30)
        path, visible = draw_rule(bar, [bar, numerator, denominator], None, .32, Random(4))
        self.assertIn(" Q", path)
        self.assertGreaterEqual(visible.y0, denominator.y1 + .38 - 1e-6)
        self.assertLessEqual(visible.y1, numerator.y0 - .38 + 1e-6)

    def test_radical_hinge_and_roof_share_one_path(self):
        root = Bbox.from_extents(0, -2, 4.33, 7)
        roof = Bbox.from_extents(4, 6.22, 16, 7.06)
        strokes, _ = draw_formula([("√", 14, root)], [roof], .32, {}, Random(8))
        self.assertEqual(len(strokes), 1)
        self.assertEqual(strokes[0].count("M"), 1)
        self.assertIn(" L", strokes[0])


if __name__ == "__main__":
    unittest.main()
