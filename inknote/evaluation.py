from collections import Counter, defaultdict
import csv
from pathlib import Path
import random
from statistics import median
from time import perf_counter

import numpy as np
from PIL import Image, ImageDraw, ImageOps

from .common import normalize_text, read_json, verify_assets, within, write_json
from .dataset import enforce_split, fonts, load_dataset, load_review, ocr_engine, pdf_from_images


TROCR_REV = "eaacaf452b06415df8f10bb6fad3a4c11e609406"
TROCR_HASH = "25a40cddc7e6120140a3d5b9e3dd3878a92ada7b4f312953ab22edc19c2a5acc"


def align(expected, read):
    """Levenshtein distance with deterministic, explicit substitution/deletion/insertion alignment."""
    n, m = len(expected), len(read)
    cost = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n + 1):
        cost[i][0] = i
    for j in range(m + 1):
        cost[0][j] = j
    for i, a in enumerate(expected, 1):
        for j, b in enumerate(read, 1):
            cost[i][j] = min(cost[i - 1][j - 1] + (a != b), cost[i - 1][j] + 1, cost[i][j - 1] + 1)
    out = []
    i, j = n, m
    while i or j:
        if i and j and cost[i][j] == cost[i - 1][j - 1] + (expected[i - 1] != read[j - 1]):
            a, b = expected[i - 1], read[j - 1]
            out.append(("match" if a == b else "substitution", a, b))
            i, j = i - 1, j - 1
        elif i and cost[i][j] == cost[i - 1][j] + 1:
            out.append(("deletion", expected[i - 1], ""))
            i -= 1
        else:
            out.append(("insertion", "", read[j - 1]))
            j -= 1
    return list(reversed(out))


class RapidReader:
    def __init__(self):
        from importlib.metadata import version

        self.ocr = ocr_engine()
        self.meta = dict(name="RapidOCR PP-OCRv4, bundled recognition model", version=version("rapidocr-onnxruntime"), device="cpu")

    def read_many(self, paths):
        strings = []
        for path in paths:
            with Image.open(path) as img:
                samples = np.asarray(img.convert("RGB"))[:, :, ::-1].copy()
            values, _ = self.ocr(samples, use_det=False, use_cls=False)
            strings.append(normalize_text(values[0][0]) if values else "")
        return strings


class TrOCRReader:
    def __init__(self, cache, device):
        import torch
        from transformers import TrOCRProcessor, VisionEncoderDecoderModel

        source = cache / "trocr"
        verify_assets(cache, [f"trocr/{f}" for f in ("model.safetensors", "config.json", "generation_config.json",
                      "preprocessor_config.json", "tokenizer_config.json", "special_tokens_map.json", "merges.txt", "vocab.json")])
        torch.set_num_threads(4)
        self.device, self.torch = device, torch
        self.dtype = torch.float16 if device == "cuda" else torch.float32
        self.processor = TrOCRProcessor.from_pretrained(source, local_files_only=True, use_fast=False)
        self.model = VisionEncoderDecoderModel.from_pretrained(source, local_files_only=True, use_safetensors=True,
                                                              dtype=self.dtype).to(device).eval()
        self.meta = dict(name="microsoft/trocr-base-handwritten", revision=TROCR_REV, weight_sha256=TROCR_HASH, device=device)

    def read_many(self, paths):
        strings = []
        for start in range(0, len(paths), 8):
            photos = []
            for path in paths[start:start + 8]:
                with Image.open(path) as img:
                    photos.append(img.convert("RGB"))
            values = self.processor(images=photos, return_tensors="pt").pixel_values.to(self.device, self.dtype)
            with self.torch.inference_mode():
                tokens = self.model.generate(values, do_sample=False, num_beams=1, max_new_tokens=128)
            strings.extend(normalize_text(s) for s in self.processor.batch_decode(tokens, skip_special_tokens=True))
        return strings


def csv_rows(path, rows, columns):
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def cases_for(run_dir, metadata, reader, expected):
    by_section = defaultdict(list)
    lines = [row for row in metadata["lines"] if row["kind"] == "ink"]
    valid = [row for row in lines if not row["warning"]]
    image_files = [within(run_dir, r["image"]) for r in valid]
    read_lines = dict(zip([r["id"] for r in valid], reader.read_many(image_files)))
    for row in lines:
        by_section[row["section"]].append(row)
    cases, char_counts, manual = [], defaultdict(Counter), []
    for index, target in expected.items():
        rows = by_section[index]
        if normalize_text(" ".join(r["text"] for r in rows)) != target:
            raise ValueError("Run manifest diverges from the original source text")
        recognized = normalize_text(" ".join(read_lines.get(r["id"], "") for r in rows))
        edits = align(target, recognized)
        totals = Counter(kind for kind, _, _ in edits)
        error = totals["substitution"] + totals["deletion"] + totals["insertion"]
        for kind, a, b in edits:
            if a:
                char_counts[a][kind] += 1
        failures = [r["warning"] for r in rows if r["warning"]]
        result = {"backend": metadata["backend"], "section": index + 1, "target": target, "ocr_text": recognized,
                  "characters": len(target), "substitutions": totals["substitution"], "deletions": totals["deletion"],
                  "insertions": totals["insertion"], "cer": error / len(target), "failures": failures,
                  "edit_trace": [[k, a, b] for k, a, b in edits if k != "match"], "rows": [r["id"] for r in rows]}
        if error or failures:
            manual.append(dict(result, human_read="", notes=""))
        cases.append(result)
    chars = [dict(backend=metadata["backend"], character=a, exact=counts["match"], substitutions=counts["substitution"],
                  deletions=counts["deletion"], occurrences=sum(counts.values())) for a, counts in sorted(char_counts.items())]
    return cases, chars, manual, by_section


def blind_sheet(out, ordered, expected, seed):
    rand = random.Random(seed)
    width, height = 1760, 1890
    pages, key, draw, page = [], [], None, None
    y = height
    for k, target in expected.items():
        images = []
        for run_dir, metadata, by_section in ordered:
            pictures = []
            for row in by_section[k]:
                with Image.open(within(run_dir, row["image"])) as src:
                    image = ImageOps.contain(src.convert("RGB"), (width - 190, 61), Image.Resampling.LANCZOS)
                pictures.append(image)
            images.append((metadata["backend"], pictures))
        rand.shuffle(images)
        need = 85 + sum(13 + sum(im.height + 3 for im in photos) for _, photos in images)
        if y + need > height - 30:
            if page is not None:
                pages.append(page)
            page = Image.new("RGB", (width, height), "white")
            draw = ImageDraw.Draw(page)
            draw.text((42, 29), "Generated samples | Blind comparison", fill="#253548", font=fonts(34))
            draw.text((42, 77), "Assess letter shapes, joins, spacing and natural variation. The method key is a separate file.",
                      fill="#4d6579", font=fonts(22))
            y = 131
        draw.line((42, y, width - 42, y), fill="#c4cfda", width=2)
        draw.text((42, y + 11), f"{k + 1:02}  " + (target[:119] + "..." if len(target) > 119 else target),
                  font=fonts(23), fill="#243648")
        y += 47
        order = {}
        for letter, (name, photos) in zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ", images):
            order[letter] = name
            draw.text((61, y + 6), letter, fill="#38597b", font=fonts(22))
            for im in photos:
                page.paste(im, (104, y))
                y += im.height + 3
            y += 13
        y += 11
        key.append(dict(section=k + 1, mapping=order))
    if page is not None:
        pages.append(page)
    names = []
    for i, p in enumerate(pages, 1):
        path = out / f"blind-{i:02}.png"
        p.save(path)
        names.append(path)
    pdf_from_images(names, out / "blind.pdf")
    write_json(out / "blind-key.json", dict(seed=seed, mapping=key))


def evaluate(run_dirs, out, seed, ocr, cache, device, dataset=None, holdout_review=None):
    from .rendering import note_sections

    start = perf_counter()
    out.mkdir(parents=True, exist_ok=True)
    runs = [(path.resolve(), read_json(path / "run.json")) for path in run_dirs]
    if len({r["backend"] for _, r in runs}) != len(runs):
        raise ValueError("Provide at most one run per backend")
    inputs = {run["input_sha256"] for _, run in runs}
    if len(inputs) != 1 or len({run["root_seed"] for _, run in runs}) != 1:
        raise ValueError("Evaluation runs must share the exact source file and root seed")
    model_refs = {(r["scope"], r["reference_sha256"], tuple(r["reference_ids"])) for _, r in runs if r["backend"] != "font"}
    if len(model_refs) > 1:
        raise ValueError("Model comparison requires the same scope and reference crops")
    source = within(runs[0][0], runs[0][1]["source"]).read_text(encoding="utf-8-sig")
    expected = {i: text for i, (kind, text) in enumerate(note_sections(source)) if kind == "ink"}
    if not expected:
        raise ValueError("No English prose to evaluate")
    reader = TrOCRReader(cache, device) if ocr == "trocr" else RapidReader()
    totals, cases, chars, manual, ordered = [], [], [], [], []
    for rd, run in runs:
        result, letters, difficult, by_section = cases_for(rd, run, reader, expected)
        nums = {k: sum(r[k] for r in result) for k in ("characters", "substitutions", "deletions", "insertions")}
        edits = sum(nums[k] for k in ("substitutions", "deletions", "insertions"))
        ink = [r for r in run["lines"] if r["kind"] == "ink"]
        totals.append(dict(backend=run["backend"], scope=run["scope"], cases=len(result), **nums, cer=edits / nums["characters"],
                           failed_cases=sum(bool(r["failures"]) for r in result), raw_lines=len(ink),
                           median_line_seconds=median(r["seconds"] for r in ink), page_seconds=run["pages"],
                           elapsed_seconds=run["elapsed_seconds"], page_size_px=run["page_size_px"], dpi=run["dpi"],
                           hardware=run["hardware"], renderer=run["renderer"],
                           ocr_unconfirmed_characters="".join(r["character"] for r in letters if not r["exact"])))
        ordered.append((rd, run, by_section))
        cases.extend(result)
        chars.extend(letters)
        manual.extend(difficult)

    heldout = []
    if dataset:
        root, data = load_dataset(dataset)
        rows = [r for r in load_review(root, data, holdout_review) if r["split"] == "holdout" and r["kind"] == "line" and r["status"] == "approved"]
        for r in rows:
            enforce_split(data, r, "holdout")
        if rows:
            readings = reader.read_many([within(root, r["path"]) for r in rows])
            for record, ocr_text in zip(rows, readings):
                ref = normalize_text(record["transcription"])
                counts = Counter(kind for kind, _, _ in align(ref, ocr_text))
                heldout.append(dict(id=record["id"], characters=len(ref), substitutions=counts["substitution"],
                                    deletions=counts["deletion"], insertions=counts["insertion"], reference=ref, ocr=ocr_text))
    write_json(out / "metrics.json", dict(format="inknote-evaluation/1", local_ocr=reader.meta, rows=totals,
               heldout_reviewed=heldout, heldout_status="OCR only scored on explicit human transcripts", elapsed_seconds=perf_counter()-start,
               normalization="whitespace folded; case and punctuation preserved", characters="spaces included",
               measure="CER = (substitutions + deletions + insertions) / reference characters; content only"))
    write_json(out / "cases.json", cases)
    csv_rows(out / "character-audit.csv", chars, ["backend", "character", "occurrences", "exact", "substitutions", "deletions"])
    csv_rows(out / "manual-review.csv", manual, ["backend", "section", "target", "ocr_text", "cer", "rows", "failures", "human_read", "notes"])
    blind_sheet(out, ordered, expected, seed)
    print(f"Evaluated {len(expected)} sections across {len(runs)} methods with {reader.meta['name']}")
