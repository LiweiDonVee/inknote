from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from PIL import Image
import numpy as np
import pymupdf as pdf

from inknote.common import ENGLISH, offline_env, write_json
from inknote.dataset import build_page_masks, enforce_split, load_dataset, load_review, source_files
from inknote.evaluation import align
from inknote.pen_adapter import label_proof_svg
from inknote.printmask import native_text_removed, rgb_page, type_pixels
from inknote.references import screened_word
from inknote.rendering import A4, math_line, note_sections, print_pdf, render_png, svg_root, wrap


class DatasetTests(unittest.TestCase):
    def test_unicode_paths_and_same_hash_holdout(self):
        with tempfile.TemporaryDirectory(prefix="手写 测试 ") as t:
            p = Path(t)
            (p / "第一 份.pdf").write_bytes(b"train")
            (p / "第二 份.pdf").write_bytes(b"held out bytes")
            (p / "第二 份(1).pdf").write_bytes(b"held out bytes")
            docs = source_files(p, "第二 份.pdf")
            self.assertEqual(len(docs), 2)
            held = next(d for d in docs if d["split"] == "holdout")
            self.assertEqual(held["name"], "第二 份.pdf")
            self.assertEqual(held["duplicates"], ["第二 份(1).pdf"])
            held["pages"] = 3
            record = dict(id="word", doc_id=held["id"], source_sha256=held["sha256"], split="train", page=1)
            with self.assertRaisesRegex(ValueError, "escapes"):
                enforce_split(dict(docs=docs, pages=[]), record, "train")

    def test_draft_cannot_fill_approved_transcription(self):
        records = [dict(id="legible", path="crops/word.png", kind="word", category="handwriting",
                        status="pending", draft="pebble", transcription="")]
        data = dict(records=records)
        with tempfile.TemporaryDirectory(prefix="审核 ") as t:
            path = Path(t) / "checked.json"
            write_json(path, [dict(id="legible", status="approved", transcription="")])
            with self.assertRaisesRegex(ValueError, "human transcription"):
                load_review(Path(t), data, path)
            write_json(path, [dict(id="legible", status="approved", transcription="Pebble")])
            self.assertEqual(load_review(Path(t), data, path)[0]["transcription"], "Pebble")

    def test_remove_visible_text_while_preserving_vectors(self):
        with pdf.open() as source:
            page = source.new_page(width=200, height=130)
            page.insert_text((21, 39), "Printed prompt", fontsize=15)
            page.draw_polyline([(42, 72), (64, 84), (90, 52), (120, 70)], color=(0, .2, .6), width=2.)
            page.set_rotation(90)
            original = rgb_page(page, 144)
            with native_text_removed(source) as clone:
                retained = rgb_page(clone[0], 144)
                changed = type_pixels(original, retained)
                self.assertGreater(changed.sum(), 50)
                self.assertFalse(clone[0].get_text().strip())
                self.assertGreater(np.count_nonzero(retained[..., 0] < 145), 40)
                self.assertEqual(page.get_text().strip(), "Printed prompt")

    def test_print_and_mixed_regions_cannot_leak_through_keep(self):
        gray = np.zeros((20, 60), np.uint8)
        native = np.zeros(gray.shape, bool)
        native[8, 33] = True
        cases = [dict(kind="handwriting", bbox_px=[0, 2, 50, 18]),
                 dict(kind="printed", bbox_px=[2, 5, 10, 13]),
                 dict(kind="unclassified", bbox_px=[20, 4, 26, 12])]
        retained, print_mask, excluded = build_page_masks(gray, native, [], cases)
        self.assertTrue(np.all(retained[excluded] == 255))
        self.assertTrue(np.all(retained[0] == 255))
        self.assertTrue(print_mask[8, 33])
        self.assertEqual(retained[8, 15], 0)

    def test_old_candidates_and_conflicting_visual_vote_are_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder) / "dataset.json"
            write_json(p, dict(format="inknote-dataset/1"))
            with self.assertRaisesRegex(ValueError, "superseded"):
                load_dataset(p)
        shared = dict(kind="word", category="handwriting", p_print=[.02, .03], line_p_print=[.02, .07],
                      template_score=0., line_template_score=0.)
        self.assertFalse(screened_word(dict(shared, evidence="blue-ink")))
        self.assertFalse(screened_word(dict(shared, evidence="screened handwriting region", visual=dict(label="printed"))))
        self.assertTrue(screened_word(dict(shared, evidence="screened handwriting region")))
        self.assertFalse(screened_word(dict(shared, evidence="screened handwriting region", visual=dict(label="handwriting"),
                                           line_visual="handwriting", line_p_print=[.971, .968])))


class OutputTests(unittest.TestCase):
    def test_official_fit_probe_has_a_visible_generation_label(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "proof.svg"
            path.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 240 40" width="240" height="40">'
                            '<path d="M4 4L20 20"/></svg>', encoding="utf-8")
            label_proof_svg(path)
            with pdf.open(path) as rendered:
                self.assertGreater(rendered[0].rect.height, 40)
                self.assertIn("GENERATED HANDWRITING", rendered[0].get_text())

    def test_drill_covers_allowed_alphabet(self):
        fixture = Path(__file__).resolve().parents[1] / "examples" / "benchmark.txt"
        text = fixture.read_text(encoding="utf-8")
        self.assertEqual(set(ENGLISH) - set(text), set())
        self.assertEqual(len([s for k, s in note_sections(text) if k == "ink"]), 22)

    def test_word_wrap_and_missing_char(self):
        self.assertEqual(list(wrap("long word short".split(), 9, len, 1)), [["long", "word"], ["short"]])
        with self.assertRaisesRegex(ValueError, "Unvalidated prose character"):
            note_sections("abc \N{GREEK SMALL LETTER PI}")

    def test_math_blocks_and_a4_raster_pdf(self):
        source = Path(__file__).resolve().parents[1] / "examples" / "notes-with-math.txt"
        expr = [item for kind, item in note_sections(source.read_text(encoding="utf-8")) if kind == "math"]
        self.assertEqual(len(expr), 4)
        lines = [math_line(value) for value in expr]
        self.assertGreater(lines[-1].bottom - lines[-1].top, lines[0].bottom - lines[0].top)
        with tempfile.TemporaryDirectory(prefix="打印 300 ") as t:
            svg = svg_root('<path d="M20 30 H110" stroke="black"/>', *A4, paper=True)
            png, output = Path(t) / "图.png", Path(t) / "纸.pdf"
            render_png(svg, png, *A4)
            print_pdf([svg], output)
            with Image.open(png) as img:
                self.assertEqual(img.size, (2480, 3508))
                self.assertEqual(img.getpixel((2479, 3507)), (255, 255, 255))
            with pdf.open(output) as document:
                self.assertEqual(len(document), 1)
                self.assertAlmostEqual(document[0].rect.width, 595.2756, places=2)
                self.assertAlmostEqual(document[0].rect.height, 841.8898, places=2)


class EvaluationTests(unittest.TestCase):
    def test_edit_operations_and_case(self):
        result = align("Cab middleX end", "cab middle end!")
        self.assertIn(("substitution", "C", "c"), result)
        self.assertIn(("deletion", "X", ""), result)
        self.assertIn(("insertion", "", "!"), result)

    def test_offline_worker_probes(self):
        env = offline_env()
        self.assertEqual(env["HF_HUB_OFFLINE"], "1")
        self.assertFalse(any(key.startswith("ANTHROPIC_") for key in env))
        command = "from inknote.common import block_network; block_network(); print('offline')"
        run = subprocess.run([sys.executable, "-c", command], cwd=Path(__file__).resolve().parents[1], env=env,
                             capture_output=True, text=True, check=True)
        self.assertEqual(run.stdout.strip(), "offline")


if __name__ == "__main__":
    unittest.main()
