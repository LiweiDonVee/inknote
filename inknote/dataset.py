import csv
from collections import Counter
from pathlib import Path
import re

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps
import pymupdf as pdf

from .common import ENGLISH, WORD, normalize_text, read_json, sha256, within, write_json
from .printmask import (CLASSIFIER_REV, CLASSIFIER_SHA, MASK_METHOD, TextType, TypeTemplates, native_text_removed,
                        rgb_page, slice_box, strong_print_conflict, type_pixels)


CLASSES = {"handwriting", "printed", "grading", "identity", "unclassified"}
STATES = {"pending", "approved", "rejected"}
ARTIFACT = "inknote-dataset/2"
METRIC_CHARS = set(ENGLISH) - {" "}


def fonts(size):
    return ImageFont.load_default(size=size)


def pdf_from_images(paths, output):
    with pdf.open() as doc:
        for path in paths:
            with Image.open(path) as im:
                p = doc.new_page(width=210 / 25.4 * 72, height=297 / 25.4 * 72)
                p.insert_image(p.rect + (16, 16, -16, -16), filename=str(path))
        if len(doc):
            doc.save(str(output), deflate=True)


def sheet(items, out, prefix, heading, grid=(3, 10), cell=(445, 105)):
    """A paginated local contact sheet for manual inspection."""
    if not items:
        return []
    cols, rows = grid
    width, height = cell
    per = cols * rows
    pages = []
    for index in range(0, len(items), per):
        view = Image.new("RGB", (cols * width + 48, rows * height + 91), "white")
        d = ImageDraw.Draw(view)
        d.text((24, 17), f"{heading}  |  {index // per + 1}/{(len(items) + per - 1) // per}", fill="#172537", font=fonts(22))
        for n, (label, path) in enumerate(items[index:index + per]):
            x = 24 + n % cols * width
            y = 59 + n // cols * height
            d.rectangle((x, y, x + width - 10, y + height - 9), outline="#c6cfda")
            d.text((x + 8, y + 5), label, font=fonts(15), fill="#172537")
            with Image.open(path) as raw:
                im = ImageOps.contain(raw.convert("RGB"), (width - 24, height - 35), Image.Resampling.LANCZOS)
            view.paste(im, (x + (width - im.width) // 2, y + 26 + (height - 31 - im.height) // 2))
        path = out / f"{prefix}-{index // per + 1:02}.png"
        view.save(path)
        pages.append(path)
    pdf_from_images(pages, out / f"{prefix}.pdf")
    return pages


def source_files(source, holdout):
    source = source.resolve()
    paths = [source] if source.is_file() else sorted(source.glob("*.pdf"), key=lambda p: p.name.casefold())
    if not paths:
        raise ValueError(f"No PDF files at {source}")
    unique = {}
    for path in paths:
        digest = sha256(path)
        if digest in unique:
            unique[digest]["duplicates"].append(path.name)
            # Prefer the native filename to a numbered download of the same bytes.
            if len(path.name) < len(unique[digest]["name"]):
                unique[digest]["duplicates"][-1] = unique[digest]["name"]
                unique[digest].update(name=path.name, path=str(path))
            continue
        unique[digest] = dict(id=f"D{len(unique) + 1:02}", sha256=digest, name=path.name,
                              path=str(path), duplicates=[], split="train")
    docs = list(unique.values())
    if len(docs) < 2:
        raise ValueError("A whole-assignment holdout needs at least two unique PDFs")
    if holdout:
        matches = [d for d in docs if holdout in (d["id"], d["name"], *d["duplicates"])]
        if len(matches) != 1:
            raise ValueError("--holdout must match one document ID or filename")
        selected = matches[0]
    else:
        selected = docs[-1]
    selected["split"] = "holdout"
    return docs


def clip(box, w, h, pad=0):
    x, y, r, b = box
    return [max(0, int(x) - pad), max(0, int(y) - pad), min(w, int(r) + pad), min(h, int(b) + pad)]


def rect_for_pix(rect, page, width, height):
    box = pdf.Rect(rect) * page.rotation_matrix
    sx, sy = width / page.rect.width, height / page.rect.height
    return clip((box.x0 * sx, box.y0 * sy, box.x1 * sx + 1, box.y1 * sy + 1), width, height, 2)


def bound(xs, ys):
    return [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1]


def groups(items):
    """Half-open runs of true coordinates."""
    transitions = np.diff(np.r_[False, items, False].astype(np.int8))
    return list(zip(np.flatnonzero(transitions == 1), np.flatnonzero(transitions == -1)))


def clean_page(rgb, number):
    h, w = rgb.shape[:2]
    zones = []
    def add(box, kind, source):
        zones.append(dict(bbox_px=[int(i) for i in box], kind=kind, evidence=source))

    grey = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    hue, saturation, value = np.moveaxis(cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV), -1, 0)
    red = ((hue < 16) | (hue > 151)) & (saturation > 46) & (value < 244)
    red = cv2.dilate(red.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    for contour in cv2.findContours(cv2.dilate(red.astype(np.uint8), np.ones((11, 17), np.uint8)),
                                    cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]:
        x, y, dx, dy = cv2.boundingRect(contour)
        if dx * dy >= 160:
            add([x, y, x + dx, y + dy], "grading", "red-ink candidate")

    # Exclude the header and edges even on raster pages. The original preview is kept locally.
    margin = int(h * (0.15 if number == 1 else 0.058))
    add([0, 0, w, margin], "identity", "header excluded; may also contain a title")
    bg = cv2.morphologyEx(grey, cv2.MORPH_CLOSE, np.ones((31, 31), np.uint8))
    ratio = np.clip(255 * grey.astype(np.float32) / np.maximum(bg, 1), 0, 255).astype(np.uint8)
    ratio[red | (ratio > 224)] = 255
    ratio[:margin, :] = 255
    ratio[int(h * .985):, :] = 255
    ratio[:, :int(w * .019)] = 255
    ratio[:, int(w * .982):] = 255
    rule = cv2.morphologyEx((ratio < 160).astype(np.uint8), cv2.MORPH_OPEN,
                            np.ones((1, max(75, w // 12)), np.uint8))
    ratio[cv2.dilate(rule, np.ones((5, 5), np.uint8)) > 0] = 255
    return ratio, zones


def tight_box(g, box, pad=4):
    h, w = g.shape
    x0, y0, x1, y1 = clip(box, w, h)
    ys, xs = np.nonzero(g[y0:y1, x0:x1] < 186)
    if len(xs) < 8:
        return None
    fit = bound(xs + x0, ys + y0)
    return clip(fit, w, h, pad)


def ocr_engine():
    from rapidocr_onnxruntime import RapidOCR
    return RapidOCR(intra_op_num_threads=3, inter_op_num_threads=1, text_score=0.46)


def detected_rows(clean, engine):
    hits, _ = engine(np.repeat(clean[:, :, None], 3, axis=2), use_cls=False, text_score=.34, box_thresh=.43)
    rows = []
    for quad, text, score in hits or []:
        x, y = np.min(quad, axis=0)
        r, b = np.max(quad, axis=0)
        if b - y > 135 or r - x < 12:
            continue
        box = tight_box(clean, clip((x, y, r, b), clean.shape[1], clean.shape[0], 3))
        if box:
            rows.append((box, normalize_text(text), round(float(score), 4)))
    return sorted(rows, key=lambda row: (row[0][1], row[0][0]))


def is_english(text):
    return bool(re.fullmatch(r"[A-Za-z0-9 .,!?;:'\"()\-]+", text) and
                sum(c.isalpha() for c in text) >= 4 and re.search(r"[a-z]{2,}", text))


def word_boxes(grey, expected):
    ys, xs = np.nonzero(grey < 180)
    if not len(xs) or expected < 1:
        return []
    h, w = grey.shape
    ink_h = int(ys.max() - ys.min() + 1)
    gaps = [(a, b) for a, b in groups(~(grey < 190).any(0)) if a > xs.min() and b <= xs.max()]
    plausible = [g for g in gaps if g[1] - g[0] >= max(3, round(ink_h * .12))]
    if len(plausible) < expected - 1:
        return []
    chosen = sorted(sorted(plausible, key=lambda g: g[1] - g[0], reverse=True)[:expected - 1])
    if expected == 1 and plausible and max(b - a for a, b in plausible) > 0.55 * ink_h:
        return []
    cuts = [0, *[int((a + b) / 2) for a, b in chosen], w]
    return [tight_box(grey, (a, 0, b, h), pad=3) for a, b in zip(cuts, cuts[1:])]


def num_candidates(clean, minimum=12):
    num, _, stats, _ = cv2.connectedComponentsWithStats((clean < 175).astype(np.uint8), connectivity=8)
    return [(x, y, x + w, y + h) for x, y, w, h, a in stats[1:num] if minimum <= h <= 72 and 5 <= w <= 50 and 24 <= a <= 820]


def native_boxes(page, pixels):
    h, w = pixels.shape
    boxes = []
    for block in page.get_text("dict", flags=pdf.TEXTFLAGS_TEXT)["blocks"]:
        for line in block.get("lines", []):
            box = rect_for_pix(line["bbox"], page, w, h)
            if slice_box(pixels, box).sum() >= 5:
                boxes.append(dict(bbox_px=box, kind="printed", evidence="visible native PDF glyphs"))
    return boxes


def build_type_templates(docs, dpi):
    templates = TypeTemplates()
    for doc in docs:
        if doc["split"] != "train":
            continue
        with pdf.open(doc["path"]) as source, native_text_removed(source) as no_text:
            for page, without in zip(source, no_text):
                words = page.get_text("words")
                if not words:
                    continue
                pixels = type_pixels(rgb_page(page, dpi), rgb_page(without, dpi))
                h, w = pixels.shape
                ink = np.where(pixels, 0, 255).astype(np.uint8)
                for x, y, r, b, token, *_ in words:
                    templates.add(token, slice_box(ink, rect_for_pix((x, y, r, b), page, w, h)))
    return templates


def isolate_tokens(grey, box, draft):
    x, y, _, _ = box
    tokens = draft.split()
    return [(token, [local[0] + x, local[1] + y, local[2] + x, local[3] + y])
            for token, local in zip(tokens, word_boxes(slice_box(grey, box), len(tokens))) if local]


def overlaps(box, other):
    return box[0] < other[2] and other[0] < box[2] and box[1] < other[3] and other[1] < box[3]


def annotate_rows(grey, rgb, printed_pixels, engine, model, templates):
    detected = detected_rows(grey, engine)
    views = [slice_box(im, box) for box, _, _ in detected for im in (rgb, grey)]
    probabilities = model.probabilities(views)
    observations = []
    for (box, draft, score), p0, p1 in zip(detected, probabilities[::2], probabilities[1::2]):
        tokens = isolate_tokens(grey, box, draft) if re.search(r"[A-Za-z]{3}", draft) else []
        match = max((templates.score(text, slice_box(grey, token_box)) or 0. for text, token_box in tokens), default=0.)
        native_overlap = int(slice_box(printed_pixels, box).sum())
        line_h = box[3] - box[1]
        line_w = box[2] - box[0]
        kind, cause = "unclassified", "mixed or insufficient visual evidence"
        if len(re.sub(r"\D", "", draft)) >= 7:
            kind, cause = "identity", "long numeric sequence"
        elif match >= .82:
            kind, cause = "printed", "match to visible typeset word template"
        elif min(p0, p1) >= .83:
            kind, cause = "printed", "probable rescan print: both local views agree"
        elif max(p0, p1) <= .18 and match < .76 and not native_overlap and line_w >= 1.45 * line_h:
            kind, cause = "handwriting", "screened handwriting region"
        observations.append(dict(bbox_px=box, kind=kind, evidence=cause, draft=draft, ocr_score=score, tokens=tokens,
                                 p_print=[round(p0, 4), round(p1, 4)], template_score=round(match, 4),
                                 visible_text_pixels=native_overlap))
    return observations


def visual_screen(observations, rgb, vision):
    eligible = [row for row in observations if row["kind"] != "identity"
                and row["template_score"] < .80 and not row["visible_text_pixels"]
                and row["bbox_px"][2] - row["bbox_px"][0] >= 1.05 * (row["bbox_px"][3] - row["bbox_px"][1])]
    for row, result in zip(eligible, vision.classify([slice_box(rgb, r["bbox_px"]) for r in eligible])):
        row["visual"] = result
        vote = result["label"]
        if vote == "handwriting" and strong_print_conflict(row["p_print"]):
            row.update(kind="unclassified", evidence="both print views strongly disagree with handwriting vote")
        elif vote == "handwriting" and row["template_score"] < .73:
            area, shape = result["votes"]
            robust = area["score"] >= .68 and shape["score"] >= .88
            if robust or min(row["p_print"]) < .60:
                row.update(kind="handwriting", evidence="screened handwriting region")
            else:
                row.update(kind="unclassified", evidence="visual and line classifiers disagree")
        elif vote == "printed" and max(row["p_print"]) >= .40:
            row.update(kind="printed", evidence="raster print confirmed by local visual comparison")
        elif vote in {"mixed", "printed"}:
            row.update(kind="unclassified", evidence="mixed print and ink or conflicting local classifiers")
        elif row["kind"] == "printed" and result["votes"][1]["label"] == "handwriting":
            row.update(kind="unclassified", evidence="raster print and handwriting classifiers disagree")
        elif row["kind"] == "handwriting" and max(row["p_print"]) > .08:
            row.update(kind="unclassified", evidence="visual confirmation unclear")


def build_page_masks(grey, visible, zones, observations):
    """Only the union of screened regions is exposed to crop extraction."""
    keep = np.zeros(grey.shape, bool)
    print_mask = visible.copy()
    block = np.zeros(grey.shape, bool)
    for zone in [*zones, *observations]:
        x, y, r, b = zone["bbox_px"]
        if zone["kind"] == "printed":
            print_mask[y:b, x:r] = True
        elif zone["kind"] == "handwriting":
            keep[y:b, x:r] = True
        else:
            block[y:b, x:r] = True
    excluded = print_mask | block
    clean = np.where(keep & ~excluded, grey, 255).astype(np.uint8)
    return clean, print_mask, excluded


def add_record(records, out, doc, number, box, pixels, kind, evidence, text="", score=None, cls="handwriting", parent=None):
    identifier = f"{doc['id']}-{number:02}-{kind[0].upper()}{len(records) + 1:05}"
    path = Path("crops") / f"{identifier}.png"
    x, y, r, b = box
    Image.fromarray(pixels[y:b, x:r]).save(out / path)
    rec = dict(id=identifier, doc_id=doc["id"], source_sha256=doc["sha256"], page=number, bbox_px=box,
               path=path.as_posix(), split=doc["split"], kind=kind, category=cls, evidence=evidence,
               status="pending", draft=text, ocr_score=score, transcription="", parent=parent)
    records.append(rec)
    return rec


def save_boxes(raw_path, out_path, zones):
    with Image.open(raw_path) as raw:
        im = raw.convert("RGB")
    drawer = ImageDraw.Draw(im)
    palette = {"printed": "#516a83", "grading": "#bd2d3a", "identity": "#bb6e2d", "handwriting": "#229574", "unclassified": "#3579c2"}
    for item in zones:
        a = item["bbox_px"]
        drawer.rectangle(tuple(a), outline=palette[item.get("category", item.get("kind"))], width=2)
    im.save(out_path)


def token_screen(observations, grey, rgb, model, templates, vision=None):
    tokens = [(word, box) for row in observations if row["kind"] == "handwriting" for word, box in row["tokens"]
              if len(word) >= 3 and WORD.fullmatch(word.strip(".,;:!?()\""))]
    scores = model.probabilities([slice_box(img, box) for _, box in tokens for img in (rgb, grey)])
    results, blocked = {}, []
    for (word, box), p0, p1 in zip(tokens, scores[::2], scores[1::2]):
        template = templates.score(word, slice_box(grey, box)) or 0.
        results[tuple(box)] = dict(p_print=[round(p0, 4), round(p1, 4)], template_score=round(template, 4))
        if template >= .82 or (not vision and min(p0, p1) >= .86):
            blocked.append(dict(bbox_px=box, kind="printed", evidence="word-level print veto"))
    if vision:
        candidates = [(word, box) for word, box in tokens if results[tuple(box)]["template_score"] < .82]
        vv = vision.classify([slice_box(rgb, box) for _, box in candidates])
        for (_, box), result in zip(candidates, vv):
            detail = results[tuple(box)]
            detail["visual"] = result
            if result["label"] == "handwriting" and strong_print_conflict(detail["p_print"]):
                blocked.append(dict(bbox_px=box, kind="unclassified", evidence="both print views strongly disagree with handwriting vote"))
            elif result["label"] == "printed" and min(detail["p_print"]) >= .55:
                blocked.append(dict(bbox_px=box, kind="printed", evidence="local visual word-level print veto"))
            elif result["label"] in {"printed", "mixed"}:
                blocked.append(dict(bbox_px=box, kind="unclassified", evidence="possibly mixed or printed word"))
    return results, blocked


def write_screened_crops(out, doc, number, records, grey, excluded, observations, token_scores, dpi):
    for row in observations:
        if row["kind"] != "handwriting":
            continue
        box, text = row["bbox_px"], row["draft"]
        crop = slice_box(grey, box)
        if np.count_nonzero(crop < 186) < 10:
            continue
        is_line = is_english(text) or crop.shape[1] > 2.8 * crop.shape[0]
        record = add_record(records, out, doc, number, box, grey, "line" if is_line else "symbol", row["evidence"],
                            text if not slice_box(excluded, box).any() else "", row["ocr_score"])
        record.update(p_print=row["p_print"], template_score=row["template_score"])
        if row.get("visual"):
            record["visual"] = row["visual"]
        for token, token_box in row["tokens"]:
            screen = token_scores.get(tuple(token_box))
            if slice_box(excluded, token_box).any() or np.count_nonzero(slice_box(grey, token_box) < 186) < 10:
                continue
            kind = "word" if WORD.fullmatch(token.strip(".,;:!?()\"")) else "symbol"
            item = add_record(records, out, doc, number, token_box, grey, kind, row["evidence"], token, row["ocr_score"],
                              parent=record["id"])
            if screen:
                item.update(**screen, line_p_print=row["p_print"], line_template_score=row["template_score"])
                if row.get("visual"):
                    item["line_visual"] = row["visual"]["label"]
    # Preserve isolated marks from the screened regions for optional math or symbol review.
    for box in num_candidates(grey, minimum=max(8, round(dpi / 22)))[:18]:
        add_record(records, out, doc, number, clip(box, grey.shape[1], grey.shape[0], 3), grey, "symbol",
                   "isolated component from a screened region", cls="unclassified")


def audit(source, out, *, dpi=220, holdout=None, cache=Path("models"), device="cuda", visual=False):
    out = out.resolve()
    if (out / "dataset.json").exists():
        raise ValueError("Dataset already exists. Use a new output directory to keep prior review results.")
    docs = source_files(source, holdout)
    for name in ("pages", "crops", "contact"):
        (out / name).mkdir(parents=True, exist_ok=True)
    pages, records = [], []
    engine = ocr_engine()
    model = TextType(cache, device)
    vision = None
    if visual:
        from .printmask_vision import VISION_REV, VisionCheck

        vision = VisionCheck(cache, device)
    templates = build_type_templates(docs, dpi)
    near_seen = {}
    for doc in docs:
        with pdf.open(doc["path"]) as source_pdf, native_text_removed(source_pdf) as no_text:
            doc["pages"] = len(source_pdf)
            for i, (page, blanked) in enumerate(zip(source_pdf, no_text), 1):
                rgb = rgb_page(page, dpi)
                height, width = rgb.shape[:2]
                no_type = rgb_page(blanked, dpi) if page.get_texttrace() else rgb
                visible = type_pixels(rgb, no_type)
                key = f"{doc['id']}-{i:02}"
                paths = {k: f"pages/{key}-{k}.png" for k in ("original", "ink", "overlay", "printed-mask", "excluded-mask", "after-print")}
                Image.fromarray(rgb).save(out / paths["original"])
                gray, zones = clean_page(no_type, i)
                zones.extend(native_boxes(page, visible))
                mode = "object-and-raster" if visible.any() else "raster-only"
                observations = annotate_rows(gray, no_type, visible, engine, model, templates)
                if vision:
                    visual_screen(observations, no_type, vision)
                tokens, rejected = token_screen(observations, gray, no_type, model, templates, vision)
                zones.extend(rejected)
                grey, print_mask, excluded = build_page_masks(gray, visible, zones, observations)
                Image.fromarray(grey).save(out / paths["ink"])
                Image.fromarray(print_mask).save(out / paths["printed-mask"])
                Image.fromarray(excluded).save(out / paths["excluded-mask"])
                Image.fromarray(np.where(print_mask, 255, gray).astype(np.uint8)).save(out / paths["after-print"])
                small = np.asarray(Image.fromarray(gray).resize((64, 90), Image.Resampling.BOX)) < 229
                duplicates = [old for old, arr in near_seen.items() if np.count_nonzero(small ^ arr) < 15 and small.sum() > 20]
                near_seen[key] = small
                meta = dict(id=key, doc_id=doc["id"], source_sha256=doc["sha256"], page=i, split=doc["split"], dpi=dpi,
                            width_px=width, height_px=height, mode=mode, paths=paths, zones=[*zones, *observations],
                            visible_font_pixels=int(visible.sum()), similar_page_candidates=duplicates)
                pages.append(meta)
                write_screened_crops(out, doc, i, records, grey, excluded, observations, tokens, dpi)
                save_boxes(out / paths["original"], out / paths["overlay"], meta["zones"])
                counts = Counter(x["kind"] for x in meta["zones"])
                print(f"{key} {doc['split']} [{mode}]: {counts['printed']} print / {counts['handwriting']} ink / "
                      f"{counts['unclassified']} uncertain", flush=True)
    manifest = dict(format=ARTIFACT, coordinate_system="top-left, half-open pixels in original page render", dpi=dpi,
                    docs=docs, pages=pages, records=records, print_screen=dict(method=MASK_METHOD, classifier_revision=CLASSIFIER_REV,
                    classifier_sha256=CLASSIFIER_SHA, template_tokens=len(templates.words),
                    visual_revision=VISION_REV if vision else None))
    write_json(out / "dataset.json", manifest)
    write_review(out / "review.csv", records)
    write_region_map(out / "print-regions.csv", pages)
    contacts(out, manifest)
    stats = coverage(manifest, records)
    write_json(out / "coverage.json", stats)
    return stats


def write_review(path, records):
    with path.open("w", encoding="utf-8-sig", newline="") as target:
        columns = ["id", "path", "split", "kind", "category", "draft", "ocr_score", "transcription", "status"]
        writer = csv.DictWriter(target, columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(records)


def write_region_map(path, pages):
    fields = ["page_id", "source_sha256", "page", "split", "category", "x0", "y0", "x1", "y1", "evidence"]
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        csvwriter = csv.DictWriter(stream, fields)
        csvwriter.writeheader()
        for p in pages:
            for zone in p["zones"]:
                if zone["kind"] == "handwriting":
                    continue
                box = dict(zip(("x0", "y0", "x1", "y1"), zone["bbox_px"]))
                csvwriter.writerow(dict(page_id=p["id"], source_sha256=p["source_sha256"], page=p["page"],
                                        split=p["split"], category=zone["kind"], evidence=zone["evidence"], **box))


def contacts(root, data):
    out = root / "contact"
    sheet([(f"{p['id']}  |  {p['split']}", root / p["paths"]["overlay"]) for p in data["pages"]], out, "pages",
          "Original scans | print grey / grading red / identity amber / ink green / uncertain blue", (3, 4), (400, 582))
    pairs = [(f"{p['id']}  |  {label}", root / p["paths"][kind]) for p in data["pages"]
             for kind, label in (("overlay", "original with regions"), ("ink", "screened ink"))]
    sheet(pairs, out, "before-after", "Printed-region masking | Original and retained regions", (2, 2), (560, 820))
    pdf_from_images([root / p["paths"]["overlay"] for p in data["pages"]], out / "marked-originals.pdf")
    pdf_from_images([root / p["paths"]["ink"] for p in data["pages"]], out / "masked-pages.pdf")
    for kind in ("line", "word", "symbol"):
        sheet([(f"{r['id']}  |  {r['split']}", root / r["path"]) for r in data["records"] if r["kind"] == kind],
              out, f"{kind}s", f"Print-screened crops | {kind}s | private local review",
              (2, 12) if kind == "line" else (5, 13), (680, 80) if kind == "line" else (222, 72))


def load_dataset(path):
    path = path.resolve()
    if path.is_dir():
        path = path / "dataset.json"
    data = read_json(path)
    if data.get("format") == "inknote-dataset/1":
        raise ValueError("The earlier color-based audit was superseded. Run the revised audit before preparing references.")
    if data.get("format") != ARTIFACT:
        raise ValueError("Unknown dataset format")
    if data.get("print_screen", {}).get("method") != MASK_METHOD:
        raise ValueError("This audit predates the current print screen. Rerun audit before preparing references.")
    return path.parent, data


def load_review(root, data, review=None):
    records = {r["id"]: r.copy() for r in data["records"]}
    review = review or root / "review.csv"
    if review.suffix.lower() == ".json":
        edits = read_json(review)
    else:
        with review.open(encoding="utf-8-sig", newline="") as f:
            edits = list(csv.DictReader(f))
    seen = set()
    for edit in edits:
        identifier = edit.get("id", "")
        if identifier in seen or identifier not in records:
            raise ValueError(f"Unknown or repeated review ID: {identifier}")
        seen.add(identifier)
        r = records[identifier]
        if edit.get("path") and edit["path"] != r["path"]:
            raise ValueError(f"Review path differs from audit: {identifier}")
        status, category = edit.get("status", "pending"), edit.get("category", r["category"])
        if status not in STATES or category not in CLASSES:
            raise ValueError(f"Invalid review status or category for {identifier}")
        text = edit.get("transcription", "").strip()
        if status == "approved" and (not text or category != "handwriting"):
            raise ValueError(f"Approved records need a human transcription and handwriting category: {identifier}")
        if status == "approved" and r["kind"] == "word" and (not WORD.fullmatch(text) or not 2 <= len(text) <= 12):
            raise ValueError(f"Approved word must be a single English word of 2 to 12 letters: {identifier}")
        r.update(status=status, category=category, transcription=text)
    return list(records.values())


def manual_boxes(dataset, boxes, out_review):
    root, data = load_dataset(dataset)
    records = list(data["records"])
    docs = {d["id"]: d for d in data["docs"]}
    pages = {(p["doc_id"], p["page"]): p for p in data["pages"]}
    for box in read_json(boxes):
        page = pages[(box["doc_id"], int(box["page"]))]
        x, y, r, b = box["bbox_px"]
        if not all(type(v) is int for v in (x, y, r, b)) or not 0 <= x < r <= page["width_px"] or not 0 <= y < b <= page["height_px"]:
            raise ValueError(f"Manual box outside page: {page['id']}")
        if box["kind"] not in {"line", "word", "symbol"}:
            raise ValueError("Manual box kind must be line, word, or symbol")
        for zone in page["zones"]:
            a, c, d, e = zone["bbox_px"]
            if zone["kind"] in {"identity", "printed", "grading"} and x < d and r > a and y < e and b > c:
                raise ValueError(f"Manual box intersects an excluded print, grading or identity region: {page['id']}")
        with Image.open(root / page["paths"]["after-print"]) as im:
            add_record(records, root, docs[page["doc_id"]], page["page"], [x, y, r, b], np.asarray(im),
                       box["kind"], "manual box outside screened print", cls="handwriting")
    existing = load_review(root, data) if (root / "review.csv").exists() else data["records"]
    data["records"] = records
    write_review(out_review, [*existing, *records[len(existing):]])
    write_json(root / "dataset.json", data)


def enforce_split(data, record, subset):
    docs = {doc["id"]: doc for doc in data["docs"]}
    doc = docs.get(record["doc_id"])
    if not doc or doc["sha256"] != record["source_sha256"] or doc["split"] != subset or record["split"] != subset:
        raise ValueError(f"Reference escapes the {subset} assignment split: {record['id']}")
    holds = {d["sha256"] for d in docs.values() if d["split"] != subset}
    if doc["sha256"] in holds or not 1 <= record["page"] <= doc["pages"]:
        raise ValueError(f"Invalid page or duplicate assignment across splits: {record['id']}")
    similar = {p["id"]: set(p["similar_page_candidates"]) for p in data["pages"]}
    current = f"{doc['id']}-{record['page']:02}"
    different = {p["id"] for p in data["pages"] if p["split"] != subset}
    if similar.get(current, set()) & different or any(current in similar.get(key, set()) for key in different):
        raise ValueError(f"Possible duplicate scan across splits: {record['id']}")


def coverage(data, records):
    result = dict(documents=len(data["docs"]), pages=len(data["pages"]), duplicate_files=sum(len(d["duplicates"]) for d in data["docs"]),
                  candidates=dict(Counter(r["kind"] for r in records)), splits={})
    for part in ("train", "holdout"):
        rows = [r for r in records if r["split"] == part]
        audited = [r for r in rows if r["status"] == "approved" and r["category"] == "handwriting"]
        drafts = [r for r in rows if r["category"] == "handwriting" and r["kind"] == "line" and is_english(r["draft"])]
        counts = Counter(c for r in audited for c in r["transcription"] if c in METRIC_CHARS)
        draft_chars = Counter(c for r in drafts for c in r["draft"] if c in METRIC_CHARS)
        result["splits"][part] = dict(approved=dict(Counter(r["kind"] for r in audited)), english_line_drafts=len(drafts),
                                      reviewed_character_counts=dict(sorted(counts.items())),
                                      draft_character_counts=dict(sorted(draft_chars.items())),
                                      missing_reviewed="".join(c for c in ENGLISH if c in METRIC_CHARS and c not in counts))
    return result
