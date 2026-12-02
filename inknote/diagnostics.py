"""Audit a local handwriting run and measure human-reviewed same-text pairs."""

from dataclasses import dataclass
from hashlib import sha256 as digest_bytes
from io import BytesIO
from math import ceil, isfinite
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from PIL import Image, ImageDraw, ImageFont
import pymupdf as pdf

from .baseline import validate_landmarks
from .common import ENGLISH, normalize_text, read_json, sha256, within, write_json
from .geometry import DEFAULT_THRESHOLD, adjacent_spans, distribution, measure_region
from .references import PROFILE


REPORT = "inknote-diagnosis/1"
REVIEW = "inknote-diagnosis-review/1"
RENDER = "inknote-run/1"
WORKSHEET = "inknote-worksheet-run/1"


def is_digest(value):
    return isinstance(value, str) and len(value) == 64 and all(ch in "0123456789abcdef" for ch in value)


def asset_status(root, relative, expected):
    if not isinstance(relative, str) or not is_digest(expected):
        return "not_recorded"
    path = within(root, relative)
    if not path.is_file():
        return "missing"
    return "verified" if sha256(path) == expected else "mismatch"


def index_words(rows, label):
    if not isinstance(rows, list):
        raise ValueError(f"{label} must contain a list of words")
    indexed = {}
    for row in rows:
        key = row.get("id") if isinstance(row, dict) else None
        if not isinstance(key, str) or not key.strip() or key in indexed:
            raise ValueError(f"{label} contains a missing or duplicate word ID")
        indexed[key] = row
    return indexed


def reviewed_trace(root, proof_kind, used_ids, references):
    """Describe trace-review QC and approved texts without following crop paths."""
    trace_path = within(root, "trace-review.json")
    reviewed_name = "public-reviewed.json" if proof_kind == "public-nist" else "reviewed-words.json"
    reviewed_path = within(root, reviewed_name)
    outcomes = index_words(read_json(trace_path), "trace-review.json") if trace_path.is_file() else {}
    reviewed = index_words(read_json(reviewed_path), reviewed_name) if reviewed_path.is_file() else {}
    accepted = []
    for word_id in used_ids:
        approved = reviewed.get(word_id, {})
        recorded = references.get(word_id, {})
        text = approved.get("transcription")
        if (approved.get("status") != "approved" or approved.get("category") != "handwriting"
                or not isinstance(text, str) or not text.strip()
                or not is_digest(recorded.get("crop_sha256"))
                or recorded["crop_sha256"] != approved.get("sha256")
                or recorded.get("source_sha256") != approved.get("source_sha256")):
            text = None
        accepted.append(dict(id=word_id, transcription=text))
    rows = []
    for word_id, outcome in outcomes.items():
        stats = dict(id=word_id, passed=outcome.get("passed") is True, used=word_id in used_ids)
        for key in ("quality", "trace_coverage", "trace_precision"):
            value = outcome.get(key)
            if type(value) in (int, float) and isfinite(value):
                stats[key] = value
        rows.append(stats)
    passed = sum(r["passed"] for r in rows)
    consistent = {r["id"] for r in rows if r["passed"]} == set(used_ids)
    letters = "".join(sorted({ch.lower() for w in accepted for ch in (w["transcription"] or "")
                              if ch.isascii() and ch.isalpha()}))
    return dict(accepted=accepted, accepted_letter_coverage=letters, trace_rows=rows,
                reviewed_transcript_count=sum(w["transcription"] is not None for w in accepted),
                trace_review_status=("consistent_with_proof" if consistent else "inconsistent_with_proof")
                if trace_path.is_file() else "missing",
                trace_pass_count=passed if trace_path.is_file() else None,
                trace_reject_count=len(rows) - passed if trace_path.is_file() else None)


def audit_profile(run, profile_path, reference_digest):
    backend = run.get("backend")
    result = dict(profile_status="not_supplied", reference_asset="not_checked",
                  holdout="not_supplied" if reference_digest is None else "unverified",
                  fit=dict(status="not_applicable" if backend in {"font", "eruku"} else "unverified"))
    if profile_path is None:
        return result
    result["reference_asset"] = "not_recorded"
    if not is_digest(run.get("profile_sha256")):
        result["profile_status"] = "not_recorded"
        return result
    if sha256(profile_path) != run["profile_sha256"]:
        result["profile_status"] = "mismatch"
        return result
    profile = read_json(profile_path)
    if not isinstance(profile, dict) or profile.get("format") != PROFILE:
        raise ValueError("Use an Inknote profile JSON bound to the selected run")
    reference = profile.get("reference")
    if not isinstance(reference, dict):
        raise ValueError("Profile reference information must be an object")
    if backend in {"pengpt", "eruku"} and run.get("scope") != profile.get("scope"):
        result["profile_status"] = "scope_mismatch"
        return result
    if run.get("reference_sha256") and run["reference_sha256"] != reference.get("sha256"):
        result["profile_status"] = "reference_hash_mismatch"
        return result
    refs = index_words(reference.get("refs", []), "profile references")
    root = profile_path.parent
    result.update(profile_status="verified", profile_scope=profile.get("scope"), reference_word_count=len(refs),
                  reference_asset=asset_status(root, reference.get("path"), reference.get("sha256")))
    sources = [r.get("source_sha256") for r in refs.values()]
    if reference_digest is not None:
        if reference_digest in sources:
            result["holdout"] = "source_overlap"
        elif sources and all(is_digest(value) for value in sources):
            result["holdout"] = "different_source_hash"
    settings = reference.get("geometry")
    if isinstance(settings, dict):
        result["profile_geometry"] = {key: settings[key] for key in ("ink_height_mm", "gap_mm", "line_pitch_mm")
                                      if type(settings.get(key)) in (float, int) and isfinite(settings[key])}
    if backend != "pengpt":
        return result

    pen = profile.get("pengpt")
    if not isinstance(pen, dict):
        result["fit"]["status"] = "not_recorded"
        return result
    status = asset_status(root, "proof.json", pen.get("offline_proof_sha256"))
    fit = dict(status=status, style_asset=asset_status(root, pen.get("path"), pen.get("sha256")))
    result["fit"] = fit
    if status == "verified":
        proof = read_json(within(root, "proof.json"))
        if not isinstance(proof, dict):
            raise ValueError("proof.json must contain an object")
        ids = proof.get("used_ids")
        if (not isinstance(ids, list) or not ids or not all(isinstance(i, str) and i for i in ids)
                or len(set(ids)) != len(ids) or set(ids) != set(refs)
                or proof.get("kind") not in {"personal", "public-nist"}
                or proof.get("revision") != pen.get("revision")):
            fit["status"] = "inconsistent_ids_or_revision"
        else:
            fit.update(accepted_word_count=len(ids), offline_probe=proof.get("offline_probe"),
                       **reviewed_trace(root, proof["kind"], ids, refs))
    return result


def page_for_row(run, number):
    if run["format"] == WORKSHEET:
        return run["lines"][number - 1].get("page")
    offset = number
    for index, page in enumerate(run.get("pages", []), 1):
        count = page.get("line_count")
        if type(count) is not int or count < 1:
            break
        if offset <= count:
            return index
        offset -= count
    raise ValueError("The render run does not contain a page mapping for this line")


def page_pixels(run, root, number):
    files = run.get("png", [])
    if type(number) is not int or not 1 <= number <= len(files):
        raise ValueError("The mapped generated page is missing from run.json")
    path = within(root, files[number - 1])
    raw = path.read_bytes()
    with Image.open(BytesIO(raw)) as page:
        if page.format != "PNG":
            raise ValueError("Review needs the original generated page PNG")
        if run["format"] == WORKSHEET:
            width, height = run["pages"][number - 1]["size_pt"]
            expected = [ceil(value * run["dpi"] / 72) for value in (width, height)]
            valid = all(abs(have - want) <= 1 for have, want in zip(page.size, expected, strict=True))
        else:
            valid = list(page.size) == run.get("page_size_px")
        if not valid:
            raise ValueError("Generated PNG dimensions disagree with the run and its print scale")
        return page.convert("RGB"), digest_bytes(raw).hexdigest()


def contained(box, parent):
    return (isinstance(box, list) and len(box) == 4 and all(type(x) is int for x in box)
            and parent[0] <= box[0] < box[2] <= parent[2] and parent[1] <= box[1] < box[3] <= parent[3])


@dataclass
class Side:
    line: dict
    words: list[dict]
    image: Image.Image

    def metrics(self, mm):
        spans = [word["ink_bbox_px"] for word in self.words]
        widths = [b[2] - b[0] for b in spans]
        gaps = [b[0] - a[2] for a, b in zip(spans, spans[1:])]
        span = spans[-1][2] - spans[0][0]
        a = self.line["ink_bbox_px"]
        return dict(
            line_width_mm=round((a[2] - a[0]) * mm, 3), line_height_mm=self.line["height_mm"],
            word_span_mm=round(span * mm, 3), word_width_sum_mm=round(sum(widths) * mm, 3),
            word_gap_sum_mm=round(sum(gaps) * mm, 3),
            word_widths_mm=[round(x * mm, 3) for x in widths],
            word_gaps_mm=[round(x * mm, 3) for x in gaps], gap_mm=distribution([x * mm for x in gaps]),
            unassigned_line_extent_mm=round((a[2] - a[0] - span) * mm, 3),
            apparent_stroke_mm=self.line["apparent_stroke_mm"], baseline=self.line.get("baseline"),
            crop_edge=self.line["at_crop_edge"] or any(w["at_crop_edge"] for w in self.words),
        )


def measure_side(image, sample, length, name, page, group, dpi, threshold):
    if not isinstance(sample, dict):
        raise ValueError(f"{name}: a side must contain reviewed line and word boxes")
    box = sample.get("line_px")
    if not contained(box, [0, 0, *image.size]):
        raise ValueError(f"{name}: line_px must be a rectangle on the source image")
    boxes = sample.get("words_px")
    if (not isinstance(boxes, list) or len(boxes) != length
            or not all(contained(word, box) for word in boxes)):
        raise ValueError(f"{name}: give one in-line word box per confirmed word")
    if any(a[0] >= b[0] or a[2] >= b[2] for a, b in zip(boxes, boxes[1:])):
        raise ValueError(f"{name}: word boxes must follow the written order")
    pixels = np.asarray(image.convert("L"))
    region = dict(id=name, page=page, kind="line", bbox_px=box)
    if group:
        region["group"] = group
    if "baseline_px" in sample:
        region["baseline_px"] = sample["baseline_px"]
        validate_landmarks(region)
    mm = 25.4 / dpi
    line = measure_region(pixels, region, threshold, mm)
    words = [measure_region(pixels, dict(id=f"{name}-{index}", page=page, kind="word", bbox_px=word),
                            threshold, mm) for index, word in enumerate(boxes, 1)]
    ink = [item["ink_bbox_px"] for item in words]
    if any(a[0] >= b[0] or a[2] >= b[2] for a, b in zip(ink, ink[1:])):
        raise ValueError(f"{name}: the measured words run out of order within the boxes")
    return Side(line, words, image)


def write_sheet(path, genuine, generated, dpi, reference_kind):
    sides = (genuine, generated)
    pairs = [[side.image.crop(region["bbox_px"]) for side, region in zip(sides, regions, strict=True)]
             for regions in zip(*([s.line, *s.words] for s in sides), strict=True)]
    label = "SYNTHETIC REFERENCE" if reference_kind == "synthetic" else "Reviewed genuine writing"
    labels = (label, "GENERATED PRACTICE")
    font = ImageFont.load_default()
    columns = [max(int(font.getlength(label)) + 1, *(tile.width for tile in column)) + 16
               for label, column in zip(labels, zip(*pairs, strict=True), strict=True)]
    height = 36 + sum(max(left.height, right.height) + 13 for left, right in pairs)
    sheet = Image.new("RGB", (sum(columns) + 16, height), "#e8edf0")
    draw = ImageDraw.Draw(sheet)
    for index, label in enumerate(labels):
        draw.text((8 + index * columns[0], 10), label, font=font, fill="#172b34")
    y = 32
    for left, right in pairs:
        sheet.paste(left, (8, y))
        sheet.paste(right, (8 + columns[0], y))
        y += max(left.height, right.height) + 13
    sheet.save(path, dpi=(dpi, dpi))


def width_difference(reference, generated, mm):
    keys = ("line_width_mm", "line_height_mm", "word_span_mm", "word_width_sum_mm", "word_gap_sum_mm")
    delta = {key: round(generated[key] - reference[key], 3) for key in keys}
    tolerance = 2 * mm
    words, gaps = abs(delta["word_width_sum_mm"]), abs(delta["word_gap_sum_mm"])
    if any(side["crop_edge"] or side["unassigned_line_extent_mm"] > tolerance
           for side in (reference, generated)):
        focus = "review_word_and_line_boxes"
    elif len(reference["word_widths_mm"]) == 1:
        focus = "single_word_shape_review"
    elif max(words, gaps) <= tolerance:
        focus = "compare_word_shapes_and_baseline"
    elif gaps > words + tolerance:
        focus = "review_word_spacing"
    elif words > gaps + tolerance:
        focus = "review_word_width_and_letter_shapes"
    else:
        focus = "review_spacing_and_word_width"
    return delta, focus


def compare(run, root, reference_path, review, stage, threshold):
    dpi = run.get("dpi")
    if type(dpi) is not int or not 120 <= dpi <= 600 or review.get("dpi") != dpi:
        raise ValueError("The review DPI must equal the run's print DPI")
    reference_kind = review.get("reference_kind", "genuine")
    if reference_kind not in ("genuine", "synthetic"):
        raise ValueError("Choose genuine or synthetic for reference_kind")
    cases = index_words(review.get("pairs"), "review pairs")
    if not cases:
        raise ValueError("Review at least one genuine and generated line")
    lines = run["lines"]
    measurements, ref_lines, gen_lines, rows_seen = [], [], [], set()
    with pdf.open(reference_path) as source:
        if not source.is_pdf or not len(source) or source.needs_pass:
            raise ValueError("Review an original, readable genuine PDF")
        for index, (name, case) in enumerate(cases.items(), 1):
            page, line = case.get("reference_page"), case.get("run_line")
            if (type(page) is not int or not 1 <= page <= len(source)
                    or type(line) is not int or not 1 <= line <= len(lines) or line in rows_seen):
                raise ValueError(f"{name}: select a reference page and a distinct one-based run line")
            rows_seen.add(line)
            row = lines[line - 1]
            if row.get("kind") != "ink" or row.get("warning"):
                raise ValueError(f"{name}: select a successfully generated prose line")
            left, right = case.get("reference"), case.get("generated")
            affirmed = [item.get("text", "") if isinstance(item, dict) else "" for item in (left, right)]
            if not all(isinstance(text, str) for text in affirmed):
                raise ValueError(f"{name}: record the confirmed visible text on both sides")
            intended = normalize_text(row["text"])
            if (not intended or any(ch not in ENGLISH for ch in intended)
                    or any(normalize_text(text) != intended for text in affirmed)):
                raise ValueError(f"{name}: visible reference and generated text must match the run line")
            group = case.get("group")
            if group is not None and (not isinstance(group, str) or not group.strip()):
                raise ValueError(f"{name}: use a nonempty group for adjacent rows")
            gen_page = page_for_row(run, line)
            gen_image, page_hash = page_pixels(run, root, gen_page)
            if right.get("page_sha256") != page_hash:
                raise ValueError(f"{name}: generated page changed since the word review")
            pixels = source[page - 1].get_pixmap(dpi=dpi, colorspace=pdf.csRGB, alpha=False)
            ref_image = Image.frombytes("RGB", (pixels.width, pixels.height), pixels.samples)
            length = len(intended.split())
            original = measure_side(ref_image, left, length, name, page, group, dpi, threshold)
            replay = measure_side(gen_image, right, length, name, gen_page, group, dpi, threshold)
            mm = 25.4 / dpi
            genuine, generated = original.metrics(mm), replay.metrics(mm)
            delta, focus = width_difference(genuine, generated, mm)
            sheet = f"comparison-{index:03}.png"
            write_sheet(stage / sheet, original, replay, dpi, reference_kind)
            measurements.append(dict(id=name, reference_page=page, generated_page=gen_page, run_line=line,
                                     words=length, comparison=sheet, generated_page_sha256=page_hash,
                                     reference=genuine, generated=generated, generated_minus_reference=delta,
                                     review_focus=focus))
            ref_lines.append(original.line)
            gen_lines.append(replay.line)
    return dict(status="compared", content_basis="reviewed_visible_text", reference_kind=reference_kind,
                dpi=dpi, ink_threshold=threshold,
                pairs=measurements, layout=dict(reference=adjacent_spans(ref_lines, 25.4 / dpi),
                                                generated=adjacent_spans(gen_lines, 25.4 / dpi)))


def diagnose(run_dir, out, *, profile=None, reference=None, review=None, threshold=DEFAULT_THRESHOLD):
    run_dir, out = Path(run_dir).resolve(), Path(out).resolve()
    if not run_dir.is_dir():
        raise ValueError("Give the render run directory containing run.json")
    if type(threshold) is not int or not 1 <= threshold <= 254:
        raise ValueError("The ink threshold must be an integer from 1 to 254")
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        raise ValueError("Choose a new diagnosis output directory")
    profile = Path(profile).resolve() if profile else None
    reference = Path(reference).resolve() if reference else None
    if review and reference is None:
        raise ValueError("Use --reference with the completed review")
    manifest = within(run_dir, "run.json")
    run_hash = sha256(manifest)
    run = read_json(manifest)
    if not isinstance(run, dict):
        raise ValueError("The run manifest must contain an object")
    ref_hash = sha256(reference) if reference else None
    review_hash = sha256(review) if review else None
    profile_hash = sha256(profile) if profile else None
    audit = audit_profile(run, profile, ref_hash)
    report = dict(format=REPORT, run_sha256=run_hash, reference_sha256=ref_hash, review_sha256=review_hash,
                  run={key: run.get(key) for key in ("format", "tool_version", "backend", "scope", "root_seed",
                                                     "dpi", "ink_finish", "math_style", "rhythm", "profile_sha256")},
                  evidence=audit, comparison=dict(status="not_requested"))
    if not review and reference is not None and run.get("format") in {RENDER, WORKSHEET}:
        pages = []
        for index, name in enumerate(run.get("png", []), 1):
            image = within(run_dir, name)
            pages.append(dict(page=index, page_sha256=sha256(image) if image.is_file() else None))
        report["generated_pages"] = pages
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent, prefix=".inknote-diagnose-") as scratch:
        stage = Path(scratch) / "proof"
        stage.mkdir()
        if review:
            spec = read_json(review)
            if (not isinstance(spec, dict) or spec.get("format") != REVIEW
                    or spec.get("run_sha256") != run_hash or spec.get("reference_sha256") != ref_hash):
                raise ValueError("Review must bind the exact run.json and genuine PDF SHA-256 values")
            reason = None
            if run.get("format") not in {RENDER, WORKSHEET}:
                reason = "unrecognized_run_format"
            elif audit["profile_status"] != "verified":
                reason = "profile_unverified"
            elif audit["holdout"] != "different_source_hash":
                reason = audit["holdout"]
            report["comparison"] = (dict(status="blocked", reason=reason) if reason else
                                    compare(run, run_dir, reference, spec, stage, threshold))
        for file, digest in ((manifest, run_hash), (reference, ref_hash), (profile, profile_hash),
                             (review, review_hash)):
            if file is not None and sha256(file) != digest:
                raise ValueError("A diagnosis input changed during measurement")
        write_json(stage / "report.json", report)
        if out.exists():
            out.rmdir()
        stage.rename(out)
    return report
