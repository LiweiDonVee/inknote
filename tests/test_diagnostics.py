from pathlib import Path
import runpy
from tempfile import TemporaryDirectory
import unittest

from inknote.common import read_json, sha256, write_json
from inknote.diagnostics import diagnose


DEMO = Path(__file__).resolve().parents[1] / "examples" / "make_diagnosis_demo.py"


class DiagnosisTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "允许 复核"
        runpy.run_path(str(DEMO))["generate"](self.root)
        self.run_dir = self.root / "run"
        self.manifest = self.run_dir / "run.json"
        self.profile = self.root / "profile.json"
        self.reference = self.root / "reference.pdf"
        self.review = self.root / "review.json"

    def compare(self, name):
        return diagnose(self.run_dir, self.root / name, profile=self.profile, reference=self.reference, review=self.review)

    def test_same_texture_words_have_spacing_difference(self):
        result = self.compare("compare")
        self.assertEqual(result["evidence"]["profile_status"], "verified")
        self.assertEqual(result["evidence"]["fit"]["status"], "not_applicable")
        self.assertEqual(result["comparison"]["reference_kind"], "synthetic")
        pair = result["comparison"]["pairs"][0]
        self.assertEqual(pair["review_focus"], "review_word_spacing")
        self.assertAlmostEqual(pair["generated_minus_reference"]["word_width_sum_mm"], 0, delta=.18)
        self.assertAlmostEqual(pair["generated_minus_reference"]["word_gap_sum_mm"], -52 * 25.4 / 300, delta=.18)
        self.assertEqual(pair["words"], 3)
        self.assertTrue((self.root / "compare" / pair["comparison"]).is_file())
        self.assertEqual(sha256(self.manifest), result["run_sha256"])

    def test_worksheet_uses_the_recorded_page(self):
        manifest = read_json(self.manifest)
        width, height = manifest["page_size_px"]
        px_to_pt = 72 / manifest["dpi"]
        manifest["format"] = "inknote-worksheet-run/1"
        manifest["png"] = ["unused-first.png", "page-001.png"]
        manifest["pages"] = [dict(page=page, size_pt=[width * px_to_pt, height * px_to_pt]) for page in (1, 2)]
        manifest["lines"][0]["page"] = 2
        write_json(self.manifest, manifest)
        review = read_json(self.review)
        review["run_sha256"] = sha256(self.manifest)
        write_json(self.review, review)
        self.assertEqual(self.compare("worksheet")["comparison"]["pairs"][0]["generated_page"], 2)

    def test_pair_rejects_changed_text_or_page(self):
        review = read_json(self.review)
        review["pairs"][0]["generated"]["text"] = "A Clear note."
        write_json(self.review, review)
        with self.assertRaisesRegex(ValueError, "visible reference and generated text"):
            self.compare("wrong")
        self.assertFalse((self.root / "wrong").exists())
        review["pairs"][0]["generated"]["text"] = "A clear note."
        review["pairs"][0]["generated"]["page_sha256"] = "0" * 64
        write_json(self.review, review)
        with self.assertRaisesRegex(ValueError, "generated page changed"):
            self.compare("replaced")

    def test_profile_mismatch_and_training_source_block_the_comparison(self):
        profile = read_json(self.profile)
        profile["scope"] = "synthetic-replacement"
        write_json(self.profile, profile)
        blocked = self.compare("profile")
        self.assertEqual(blocked["evidence"]["profile_status"], "mismatch")
        self.assertEqual(blocked["comparison"]["reason"], "profile_unverified")
        profile["reference"]["refs"][0]["source_sha256"] = sha256(self.reference)
        write_json(self.profile, profile)
        manifest = read_json(self.manifest)
        manifest["profile_sha256"] = sha256(self.profile)
        write_json(self.manifest, manifest)
        review = read_json(self.review)
        review["run_sha256"] = sha256(self.manifest)
        write_json(self.review, review)
        overlap = self.compare("overlap")
        self.assertEqual(overlap["comparison"]["reason"], "source_overlap")

    def test_audit_counts_used_words_from_bound_proof(self):
        profile = read_json(self.profile)
        style = self.root / "style.npy"
        style.write_bytes(b"synthetic test vector")
        proof = self.root / "proof.json"
        word = profile["reference"]["refs"][0]
        word_id = word["id"]
        write_json(proof, dict(kind="personal", used_ids=[word_id], revision="test"))
        write_json(self.root / "reviewed-words.json", [
            dict(id=word_id, transcription="clear", status="approved", category="handwriting",
                 sha256=word["crop_sha256"], source_sha256=word["source_sha256"],
                 path="../unused-crop.png"),
        ])
        write_json(self.root / "trace-review.json",
                   [dict(id=word_id, passed=True, trace_coverage=.94),
                    dict(id="reject", passed=False, trace_coverage=.2)])
        profile["pengpt"] = dict(path=style.name, sha256=sha256(style), revision="test",
                                 offline_proof_sha256=sha256(proof))
        write_json(self.profile, profile)
        manifest = read_json(self.manifest)
        manifest.update(backend="pengpt", scope=profile["scope"], profile_sha256=sha256(self.profile))
        write_json(self.manifest, manifest)
        result = diagnose(self.run_dir, self.root / "audit", profile=self.profile)
        fit = result["evidence"]["fit"]
        self.assertEqual(fit["style_asset"], "verified")
        self.assertEqual(fit["accepted_word_count"], 1)
        self.assertEqual(fit["accepted_letter_coverage"], "acelr")
        self.assertEqual(fit["trace_reject_count"], 1)
        proof.unlink()
        missing = diagnose(self.run_dir, self.root / "legacy", profile=self.profile)
        self.assertEqual(missing["evidence"]["fit"]["status"], "missing")
        self.assertNotIn("accepted_word_count", missing["evidence"]["fit"])
