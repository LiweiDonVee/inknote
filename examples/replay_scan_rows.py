"""Replay a manually transcribed scan on a separate, labeled worksheet page."""

from argparse import ArgumentParser
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
from time import perf_counter

import pymupdf as pdf

import inknote
from inknote.common import block_network, instance_seed, read_json, sha256, write_json
from inknote.ink_finish import SCAN_DPI, SCAN_TILT_DEGREES, scan_settings
from inknote.rendering import Line, PenRenderer, load_profile, math_line, math_pen, note_sections, translate
from inknote.worksheet import POINTS_PER_MM, OriginalInk, label_location, place, save_worksheet


STAMP = "GENERATED PRACTICE  /  MATCHED-CONTENT STUDY"


def replay_row(row, pen, engine, seed, width):
    top, bottom, x = 0., 0., 0.
    pieces, source, fallbacks = [], [], []
    for index, part in enumerate(row["parts"]):
        part_seed = instance_seed(seed, f"part:{index}")
        if "math" in part and len(part) == 1:
            expression = part["math"]
            line = math_line(expression, show_label=False, style="matched", pen=pen, seed=part_seed)
            fallbacks.extend(line.math_fallback)
            source.append("$" + expression + "$")
        elif "text" in part and len(part) == 1:
            sections = note_sections(part["text"])
            if len(sections) != 1 or sections[0][0] != "ink":
                raise ValueError("Use one line of validated English in each text part")
            sampled = list(engine.independent_rows(sections[0][1], part_seed, width))
            if len(sampled) != 1:
                raise ValueError(f"{row['id']}: a fragment is too wide for one row")
            _, line = sampled[0]
            source.append(line.source)
        else:
            raise ValueError("Each part must contain one text or math field")
        if pieces:
            x += engine.gap
        pieces.append(translate(line.svg, x, 0))
        x += line.width
        top, bottom = min(top, line.top), max(bottom, line.bottom)
    if not pieces:
        raise ValueError(f"{row['id']}: the row has no content")
    return Line(" ".join(source), x, top, bottom, "".join(pieces), math_fallback=tuple(fallbacks))


def replay(template, rows_path, profile_path, cache, glyphs, out, seed, *, ink_finish="scan", ink_scale=.87):
    started = perf_counter()
    annotated = read_json(rows_path)
    rows = annotated["rows"]
    if annotated["format"] != "inknote-scan-replay/1" or not rows:
        raise ValueError("Use the scan replay row template from the Inknote Skill")
    if len({row["id"] for row in rows}) != len(rows):
        raise ValueError("Row IDs must be unique")
    profile = load_profile(profile_path)
    geometry = profile["reference"]["geometry"]
    engine = PenRenderer(cache, profile_path.parent, profile["pengpt"], geometry)
    pen = math_pen("matched", glyphs, profile_path, geometry)
    layers, metadata, bounds = [], [], pdf.Rect()
    base_scale = POINTS_PER_MM * ink_scale
    finish_arg = {} if ink_finish == "scan" else {"ink_finish": ink_finish}
    template_hash = sha256(template)
    out.parent.mkdir(parents=True, exist_ok=True)
    with pdf.open(template) as document, TemporaryDirectory(dir=out.parent, prefix=".inknote-replay-") as tmp:
        if not document.is_pdf or len(document) != 1 or document.needs_pass:
            raise ValueError("Use a one-page, readable local PDF template")
        page = document[0]
        original = OriginalInk(page)
        anchor, label_box = label_location(page.rect, original, [], STAMP)
        occupied = [label_box]
        for row in rows:
            area = pdf.Rect(row["box_pt"])
            if area.is_empty or not page.rect.contains(area):
                raise ValueError(f"{row['id']}: the row box must lie within the page")
            row_seed = instance_seed(seed, row["id"])
            line = replay_row(row, pen, engine, row_seed, area.width / base_scale)
            angle = Random(instance_seed(row_seed, "scan-angle")).uniform(-SCAN_TILT_DEGREES, SCAN_TILT_DEGREES)
            scale = min(base_scale, (area.width - 8) / line.width)
            if scale < base_scale * .76:
                raise ValueError(f"{row['id']}: widen the box for this row")
            try:
                visible, layer, _, tilt, _ = place(line, -engine.stroke, scale, area.y0, area, (0., 0., angle),
                                                    original, occupied)
            except ValueError as exc:
                raise ValueError(f"{row['id']}: {exc}") from exc
            layers.append(layer)
            occupied.append(visible)
            bounds.include_rect(visible)
            metadata.append(dict(id=row["id"], source=line.source, seed=row_seed, rotation_degrees=tilt,
                                 scale_pt_per_mm=scale, bounds_pt=list(visible), math_fallback=line.math_fallback))
        stage = Path(tmp) / "export"
        stage.mkdir()
        save_worksheet(document, {1: layers}, {1: (anchor, label_box)}, stage, SCAN_DPI,
                       stamp=STAMP, ink_bounds={1: bounds}, seed=seed, **finish_arg)
        if sha256(template) != template_hash:
            raise ValueError("The input PDF changed during replay")
        write_json(stage / "run.json",
                   dict(format=annotated["format"], version=inknote.__version__, dpi=SCAN_DPI,
                        seed=seed, template_sha256=template_hash, rows_sha256=sha256(rows_path),
                        profile_sha256=sha256(profile_path), ink_finish=ink_finish, ink_scale=ink_scale,
                        ink_finish_params=scan_settings(ink_finish) if finish_arg else scan_settings(),
                        label_pt=list(label_box), rows=metadata, elapsed_seconds=perf_counter() - started))
        stage.rename(out)
    return metadata


def main():
    parser = ArgumentParser(description=__doc__)
    for name in ("template", "rows", "profile", "cache", "out"):
        parser.add_argument("--" + name, required=True, type=Path)
    parser.add_argument("--math-glyphs", type=Path)
    parser.add_argument("--seed", type=int, default=27)
    parser.add_argument("--ink-finish", choices=("scan", "scan-contrast"), default="scan")
    parser.add_argument("--ink-scale", type=float, default=.87)
    args = parser.parse_args()
    if args.out.exists():
        parser.error("Use a new output directory")
    if not .7 <= args.ink_scale <= 1.2:
        parser.error("--ink-scale must be between 0.7 and 1.2")
    block_network(worker=False)
    rows = replay(args.template, args.rows, args.profile, args.cache, args.math_glyphs, args.out, args.seed,
                  ink_finish=args.ink_finish, ink_scale=args.ink_scale)
    print(f"{len(rows)} matched-content rows at {SCAN_DPI} DPI, "
          f"{sum(bool(row['math_fallback']) for row in rows)} math fallback rows")


if __name__ == "__main__":
    main()
