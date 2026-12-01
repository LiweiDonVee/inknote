"""Build auditable, local reference sets for experiments."""

from collections import Counter
from pathlib import Path
import re

import numpy as np
from PIL import Image, ImageDraw, ImageOps

from .common import WORD, read_json, sha256, within, write_json
from .dataset import enforce_split, load_dataset, load_review, sheet, write_review
from .printmask import strong_print_conflict


PROFILE = "inknote-profile/1"


def screened_word(row):
    if (row["kind"] != "word" or row["category"] != "handwriting" or row["evidence"] != "screened handwriting region"
            or row.get("template_score", 1.) >= .76 or row.get("line_template_score", 1.) >= .76
            or strong_print_conflict(row.get("p_print", [])) or strong_print_conflict(row.get("line_p_print", []))):
        return False
    local = max(row.get("p_print", [1.])) <= .30 and max(row.get("line_p_print", [1.])) <= .18
    vote = row.get("visual", {}).get("label")
    if vote in {"printed", "mixed"}:
        return False
    return local or (vote == row.get("line_visual") == "handwriting")


def shortlist(dataset, out, amount=18):
    import cmudict

    if (out / "priority-review.csv").exists():
        raise ValueError("Choose a new shortlist output directory to preserve earlier review")
    root, data = load_dataset(dataset)
    words = set(cmudict.words())
    candidates = [row for row in data["records"] if row["split"] == "train" and screened_word(row)
                  and 3 <= len(row["draft"]) <= 10 and WORD.fullmatch(row["draft"])
                  and (row["draft"].islower() or row["draft"].istitle())
                  and row["draft"].lower() in words and row["ocr_score"] >= .74]
    covered, seen, parents, picks = set(), set(), Counter(), []
    while candidates and len(picks) < amount:
        def rank(row):
            new = len(set(row["draft"]) - covered)
            x, y, r, b = row["bbox_px"]
            aspect = (r - x) / (b - y) / len(row["draft"])
            return (row["ocr_score"] + min(4, new) * .04 - abs(aspect - .55) * .15
                    - parents[row["parent"]] * .1 - max(row["p_print"]) * .7)
        rec = max(candidates, key=rank)
        candidates.remove(rec)
        if rec["draft"] in seen or parents[rec["parent"]] >= 2:
            continue
        enforce_split(data, rec, "train")
        picks.append(rec)
        covered.update(rec["draft"])
        seen.add(rec["draft"])
        parents[rec["parent"]] += 1
    if not picks:
        raise ValueError("No clear English word remained after the print screen")
    out.mkdir(parents=True, exist_ok=True)
    write_review(out / "priority-review.csv", picks)
    sheet([(r["id"], root / r["path"]) for r in picks], out, "priority-words",
          "Word review | copy the printed ID; confirm the image and exact letters", (3, 6), (345, 88))
    priority_context(root, data, picks, out)
    write_json(out / "priority-ids.json", [r["id"] for r in picks])
    return picks


def priority_context(root, data, picks, out):
    pages = {(p["doc_id"], p["page"]): p for p in data["pages"]}
    by_id = {r["id"]: r for r in data["records"]}
    panels = out / "context"
    panels.mkdir(exist_ok=True)
    items = []
    for rec in picks:
        x, y, r, b = rec["bbox_px"]
        px, py, pr, pb = by_id[rec["parent"]]["bbox_px"]
        page = pages[(rec["doc_id"], rec["page"])]
        path = panels / (rec["id"] + ".png")
        with Image.open(root / page["paths"]["original"]) as image:
            left, top = max(0, min(px - 18, x - 34)), max(0, min(py - 24, y - 28))
            im = image.crop((left, top, min(image.width, max(pr + 18, r + 34)), min(image.height, max(pb + 24, b + 28))))
        ImageDraw.Draw(im).rectangle((x - left, y - top, r - left, b - top), outline="#07825c", width=2)
        im.save(path)
        items.append((rec["id"], path))
    sheet(items, out, "priority-context", "Word review | Original page context with the selected word outlined", (1, 9), (1050, 113))


def reference_from_review(dataset, review, limit=10):
    root, data = load_dataset(dataset)
    rows = load_review(root, data, review)
    selected = [r for r in rows if r["status"] == "approved" and r["kind"] == "word" and r["split"] == "train"][:limit]
    if len(selected) < 3:
        raise ValueError(f"Found {len(selected)} human-approved training words. Need at least 3. OCR drafts are excluded.")
    return reference_paths(root, data, selected), data["dpi"]


def reference_paths(root, data, selected):
    prepared = []
    for r in selected:
        enforce_split(data, r, "train")
        path = within(root, r["path"])
        prepared.append(dict(r, path=str(path), sha256=sha256(path)))
    return prepared


def build_reference(rows, out, *, dpi=None, allow_transcriptions=False):
    """Same crop order for both models. No review draft goes to Eruku."""
    words = []
    for row in rows:
        path = Path(row["path"])
        if sha256(path) != row["sha256"]:
            raise ValueError(f"Reference image changed: {row['id']}")
        with Image.open(path) as image:
            a = np.asarray(image.convert("L"))
        ys, xs = np.nonzero(a < 172)
        if not len(ys):
            raise ValueError(f"A reference crop has no ink: {row['id']}")
        im = Image.fromarray(a[ys.min():ys.max() + 1, xs.min():xs.max() + 1])
        words.append((im, int(np.quantile(np.max(np.where(np.asarray(im) < 185, np.arange(im.height)[:, None], -1), 0), .7))))
    med_h = float(np.median([im.height for im, _ in words]))
    gap = max(5, round(med_h * .43))
    top = max(base for _, base in words) + gap
    bottom = max(im.height - base for im, base in words) + gap
    # Keep natural relative crop heights and align estimated baseline across the strip.
    ref = Image.new("L", (sum(im.width for im, _ in words) + gap * (len(words) + 1), top + bottom), 255)
    x = gap
    for im, base in words:
        ref.paste(im, (x, top - base))
        x += im.width + gap
    out.mkdir(parents=True, exist_ok=True)
    path = out / "reference.png"
    ref.save(path)
    nominal = float(np.clip(med_h * 25.4 / dpi, 2.1, 5.8)) if dpi else 3.65
    return dict(path=path.name, sha256=sha256(path), refs=[{"id": row["id"], "crop_sha256": row["sha256"],
                "source_sha256": row["source_sha256"], "page": row.get("page"), "bbox_px": row.get("bbox_px")} for row in rows],
                reference_transcription=" ".join(r["transcription"] for r in rows) if allow_transcriptions else "",
                geometry=dict(ink_height_mm=nominal, line_pitch_mm=round(max(6.5, nominal * 2.14), 3),
                              gap_mm=round(nominal * .43, 3), reference_ink_height_px=med_h,
                              reference_height_px=ref.height, baseline_fraction=top / ref.height))


def private_eruku_reference(dataset, shortlist_file, out, *, limit=5, approved_review=None):
    root, data = load_dataset(dataset)
    if approved_review:
        refs, dpi = reference_from_review(dataset, approved_review, limit)
        scope = "personal-reviewed"
    else:
        ids = read_json(shortlist_file)[:limit]
        if not ids:
            raise ValueError("No screened words in the shortlist")
        by_id = {r["id"]: r for r in data["records"]}
        selected = [by_id[i] for i in ids]
        if any(not screened_word(r) for r in selected):
            raise ValueError("Image-only reference requires word and surrounding-line print screening")
        refs, dpi, scope = reference_paths(root, data, selected), data["dpi"], "personal-image-only-pending-review"
    ref = build_reference(refs, out, dpi=dpi, allow_transcriptions=False)
    ref["print_screen"] = data["print_screen"]
    profile = {"format": PROFILE, "scope": scope, "pengpt": None, "reference": ref}
    write_json(out / "profile.json", profile)
    return profile


def holdout_contact(dataset, out, review=None):
    if (out / "holdout-review.csv").exists():
        raise ValueError("Choose a new holdout output directory to preserve earlier review")
    root, data = load_dataset(dataset)
    records = load_review(root, data, review)
    items = [r for r in records if r["split"] == "holdout" and r["kind"] == "line" and r["status"] == "approved"]
    title = "Genuine held-out scan crops | human reviewed"
    if not items:
        title = "Held-out original scan crops | candidate lines | check print vs handwriting"
        items = [r for r in records if r["split"] == "holdout" and r["kind"] == "line" and r["ocr_score"]
                 and re.search(r"[A-Za-z]{3}", r["draft"]) and 7 <= len(r["draft"]) <= 75 and r["status"] != "rejected"]
        items = sorted(items, key=lambda r: (-r["ocr_score"], r["id"]))[:18]
    for r in items:
        enforce_split(data, r, "holdout")
    out.mkdir(parents=True, exist_ok=True)
    sheet([(r["id"], root / r["path"]) for r in items], out, "holdout-original", title, (2, 9), (600, 112))
    write_review(out / "holdout-review.csv", items)
    return len(items)
