"""Offline entry point for the audited PenGPT/InkSight functions."""

import argparse
import functools
from pathlib import Path
import sys
from time import perf_counter
from xml.etree import ElementTree as ET

import numpy as np
from PIL import Image

from .common import WORD, block_network, read_json, sha256, verify_assets, write_json


PEN_REV = "3637f5c29989cd511bc3af90e3af1d2cbcdcb3e5"
HAND_HASH = "4470544dc428d1da41a7c5c6096652556b1dc6afc4c87d1ccd1ee62716153514"
INK_HASH = "0f64b70c5baec9a07560e7c8b5d8add6ded5dade032f0b896227f4099c22eabe"
SPM_HASH = "6ddd8c381ab9608a0dde7c517da11874b301011734d3b846b5ca5c28875e9884"
PEN_FILES = {"hand.npz": HAND_HASH, "inksight-weights.npz": INK_HASH, "inksight-spm.model": SPM_HASH}

# Human-transcribed boxes in the upstream public-domain NIST photo (display coordinates).
PUBLIC_BOXES = [
    ("more", [229, 62, 429, 131]), ("perfect", [449, 65, 777, 146]),
    ("Justice", [1405, 73, 1687, 138]), ("insure", [0, 133, 259, 193]),
    ("provide", [1128, 132, 1384, 202]), ("secure", [122, 251, 379, 317]),
    ("liberty", [1081, 264, 1347, 332]), ("establish", [0, 374, 400, 455]),
    ("ordain", [1174, 318, 1402, 376]), ("America", [802, 454, 1225, 541]),
]


def pen_modules(cache):
    root = cache / "pengpt"
    verify_assets(cache, ["pengpt/inference/pen.py"])
    sys.path[:0] = [str(root / "inference"), str(root)]
    import pen
    return pen


def checked_assets(cache):
    base = cache / "pengpt" / "data"
    for name, digest in PEN_FILES.items():
        asset = base / name
        if not asset.is_file() or sha256(asset) != digest:
            raise ValueError(f"Missing or invalid pinned model: {name}")
    return base


def public_selection(cache, destination):
    source = cache / "pengpt" / "static" / "sample_print.jpg"
    verify_assets(cache, ["pengpt/static/sample_print.jpg"])
    destination.mkdir(parents=True, exist_ok=True)
    images = []
    with Image.open(source) as photo:
        sx, sy = photo.width / 1734, photo.height / 558
        for i, (label, (a, b, c, d)) in enumerate(PUBLIC_BOXES, 1):
            box = [round(a * sx), round(b * sy), round(c * sx), round(d * sy)]
            path = destination / f"nist-{i:02}.png"
            photo.crop(box).convert("L").save(path)
            images.append(dict(id=f"NIST-{i:02}", path=str(path.resolve()), sha256=sha256(path), transcription=label,
                               status="approved", category="handwriting", bbox_px=box, source_sha256=sha256(source)))
    return images


def select_reviewed(rows):
    if len(rows) < 3:
        raise ValueError("At least three human-reviewed words are required. Six to ten are preferable.")
    for row in rows:
        label = row["transcription"]
        if row.get("status") != "approved" or row.get("category") != "handwriting" or not WORD.fullmatch(label) or not 2 <= len(label) <= 12:
            raise ValueError(f"A crop needs a human-approved English word: {row['id']}")
        if sha256(row["path"]) != row["sha256"]:
            raise ValueError(f"Crop has changed since selection: {row['id']}")
    return rows


def fit(cache, rows, out, device):
    import torch
    torch.set_num_threads(4)
    model_dir = checked_assets(cache)
    pen = pen_modules(cache)
    verify_assets(cache, [f"pengpt/{f}" for f in ("inference/hand.py", "inference/tracing.py", "pengpt.py", "polar.py",
                                                   "strokes.py", "vectors.py", "utils.py")])
    # Import guarded definitions only. No call to hand.main, load_env, trace_words or Transcriber.
    from hand import fit_style
    from tracing import InkSight, PLAIN, TEXT, pick, shrink, standardize, trace_round, variants

    rows = select_reviewed(rows)
    start = perf_counter()
    ink_dir = cache / "pengpt" / "inksight"
    ink_dir.mkdir(exist_ok=True)
    for from_name, to_name in (("inksight-weights.npz", "weights.npz"), ("inksight-spm.model", "spm.model")):
        from shutil import copyfile
        target = ink_dir / to_name
        if not target.exists():
            try:
                target.hardlink_to(model_dir / from_name)
            except OSError:
                copyfile(model_dir / from_name, target)
        if sha256(target) != PEN_FILES[from_name]:
            raise ValueError(f"Invalid InkSight cache file {to_name}")
    tracer = InkSight(str(ink_dir), device=device)
    tracer.trace = functools.partial(tracer.trace, graphs=False)
    preps = []
    for row in rows:
        with Image.open(row["path"]) as source:
            im, scale = shrink(source.convert("RGB"))
            preps.append(dict(row={"text": row["transcription"]}, scale=scale, variants=variants(im)))
    traced = trace_round(tracer, preps, [("mono", PLAIN), ("raw", PLAIN), ("clean", TEXT), ("mono", TEXT)], 8)
    seconds = dict(trace=perf_counter() - start)
    accepted, outcomes = [], []
    for row, prep, traces in zip(rows, preps, traced):
        text = row["transcription"]
        best = pick((prep["variants"]["clean"], text, traces, None)) or {}
        passed, quality = best.get("key", (False, 0))
        qc = best.get("qc", {})
        outcomes.append(dict(id=row["id"], passed=bool(passed), quality=float(quality), candidate=best.get("candidate"),
                             trace_coverage=float(qc.get("coverage", 0)), trace_precision=float(qc.get("precision", 0))))
        if passed:
            accepted.append(dict(text=text, id=row["id"], strokes=[np.asarray(s, float) / prep["scale"] for s in best["strokes"]],
                                 frame="me", writer="me", style="me", source="local", license="", baseline=None))
    write_json(out / "trace-review.json", outcomes)
    if len(accepted) < 3:
        raise ValueError(f"Only {len(accepted)}/{len(rows)} reviewed words passed InkSight geometry/consistency checks")
    start = perf_counter()
    standard = standardize(accepted)
    points = [np.concatenate([np.r_[np.c_[s, np.ones(len(s))], [[*s[-1], 0]]] for s in map(np.asarray, r["strokes"])]) for r in standard]
    model = pen.Pen(str(model_dir / "hand.npz"))
    vector, temperature = fit_style(model, [r["text"] for r in accepted], points)
    if not np.all(np.isfinite(vector)) or not np.isfinite(temperature):
        raise ValueError("Nonfinite PenGPT profile")
    np.save(out / "style.npy", np.r_[vector, temperature], allow_pickle=False)
    seconds["fit"] = perf_counter() - start
    return [r["id"] for r in accepted], seconds, float(temperature)


def demo_svg(cache, out):
    # Take the same command path as `inference/pen.py write … --writer style.npy`.
    pen = pen_modules(cache)
    argv = sys.argv
    try:
        sys.argv = ["pen.py", "write", "A velvet notebook lies beside the window.", "--seed", "27", "--top_k", "5",
                    "--model", str(cache / "pengpt" / "data" / "hand.npz"), "--writer", str(out / "style.npy"),
                    "--out", str(out / "official-generated.svg")]
        pen.main()
    finally:
        sys.argv = argv
    result = out / "official-generated.svg"
    if result.stat().st_size < 300 or "<path " not in result.read_text(encoding="utf-8"):
        raise ValueError("Official pen.py did not produce a drawable SVG")
    label_proof_svg(result)
    return sha256(result)


def label_proof_svg(path):
    """Mark the upstream command's fit-check sample before recording its digest."""
    tree = ET.parse(path)
    root = tree.getroot()
    x, y, width, height = map(float, root.attrib["viewBox"].split())
    font_size = min(14., width / 29)
    padding = font_size * .5
    addition = font_size + 2 * padding
    root.set("viewBox", f"{x:g} {y:g} {width:g} {height + addition:g}")
    root.set("height", f"{float(root.attrib['height']) * (height + addition) / height:g}")
    namespace = "http://www.w3.org/2000/svg"
    ET.register_namespace("", namespace)
    label = ET.SubElement(root, f"{{{namespace}}}text", {
        "x": f"{x + padding:g}", "y": f"{y + height + font_size + padding:g}",
        "font-size": f"{font_size:g}", "font-family": "sans-serif", "fill": "#38526b",
    })
    label.text = "GENERATED HANDWRITING / LOCAL FIT CHECK"
    tree.write(path, encoding="utf-8")


def check_proof(proof):
    detail = read_json(proof / "proof.json")
    if (detail.get("revision") != PEN_REV or detail.get("offline_probe") != "dns-and-connect-denied"
            or detail.get("kind") != "public-nist" or detail.get("svg_sha256") != sha256(proof / "official-generated.svg")
            or len(detail.get("used_ids", [])) < 3 or detail.get("weights") != PEN_FILES):
        raise ValueError("Public PenGPT proof failed verification. Run public-check with the current pinned assets.")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--cache", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--device", default="cuda", choices=["cuda", "cpu"])
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--public", action="store_true")
    src.add_argument("--manifest", type=Path)
    p.add_argument("--public-proof", type=Path)
    args = p.parse_args()
    block_network()
    args.cache = args.cache.resolve()
    args.out = args.out.resolve()
    args.out.mkdir(parents=True, exist_ok=True)
    if args.public:
        rows = public_selection(args.cache, args.out / "reference-words")
        write_json(args.out / "public-reviewed.json", rows)
    else:
        if not args.public_proof:
            p.error("Private fitting requires --public-proof")
        check_proof(args.public_proof)
        rows = read_json(args.manifest)
    used, elapsed, temp = fit(args.cache, rows, args.out, args.device)
    svg_hash = demo_svg(args.cache, args.out)
    write_json(args.out / "proof.json", dict(kind="public-nist" if args.public else "personal", revision=PEN_REV,
               weights=PEN_FILES, used_ids=used, seconds=elapsed, temperature=temp, svg_sha256=svg_hash,
               offline_probe="dns-and-connect-denied", credentials="allow-listed worker environment, no Anthropic variables",
               device=args.device))
    print(f"PenGPT {len(used)}/{len(rows)} crops passed; trace {elapsed['trace']:.2f}s, fit {elapsed['fit']:.2f}s; SVG verified", flush=True)


if __name__ == "__main__":
    main()
