"""Place independently sampled lines in explicit blank areas of a local PDF."""

from collections import defaultdict
from dataclasses import dataclass
from math import ceil, cos, floor, isfinite, radians, sin
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
from time import perf_counter

import numpy as np
import pymupdf as pdf

from . import __version__
from .common import instance_seed, read_json, sha256, write_json
from .ink_finish import INK_FINISHES, SCAN_FINISHES, SCAN_TILT_DEGREES, scan_layer, scan_settings
from .rendering import PenRenderer, load_profile, math_line, math_pen, note_sections, svg_root, svg_text


LAYOUT_FORMAT = "inknote-worksheet/1"
POINTS_PER_MM = 72 / 25.4
LABEL = "GENERATED PRACTICE  /  PERSONAL NOTES  /  TYPESET MATH"
HAND_MATH_LABEL = "GENERATED PRACTICE  /  PERSONAL NOTES  /  HAND-STYLE MATH"
LABEL_FONT = "hebo"
LABEL_SIZE = 9
PAD = 2.0


@dataclass(frozen=True)
class Block:
    name: str
    page: int
    box: pdf.Rect
    first: int
    last: int
    ink_scale: float


def load_blocks(layout, digest, sections, pages):
    if not isinstance(layout, dict) or layout.get("format") != LAYOUT_FORMAT:
        raise ValueError(f"Layout must use format {LAYOUT_FORMAT}")
    if layout.get("template_sha256") != digest:
        raise ValueError("Layout template SHA-256 does not match the input PDF")
    rows = layout.get("blocks")
    if not isinstance(rows, list) or not rows:
        raise ValueError("Layout requires a nonempty blocks list")
    assigned, names, blocks = set(), set(), []
    for index, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            raise ValueError(f"Layout block {index} must be an object")
        name = row.get("id")
        if not isinstance(name, str) or not name.strip() or name in names:
            raise ValueError(f"Layout block {index} needs a unique id")
        page = row.get("page")
        if type(page) is not int or not 1 <= page <= len(pages):
            raise ValueError(f"{name}: page must be between 1 and {len(pages)}")
        coords, lines = row.get("box_pt"), row.get("lines")
        if (not isinstance(coords, list) or len(coords) != 4
                or any(type(x) not in (int, float) or not isfinite(x) for x in coords)):
            raise ValueError(f"{name}: box_pt must have four finite point coordinates")
        box = pdf.Rect(coords)
        if box.is_empty or not pages[page - 1].contains(box) or min(box.width, box.height) < 24:
            raise ValueError(f"{name}: box_pt must lie inside page {page} and measure at least 24 points per side")
        if (not isinstance(lines, list) or len(lines) != 2 or any(type(n) is not int for n in lines)
                or not 1 <= lines[0] <= lines[1] <= len(sections)):
            raise ValueError(f"{name}: lines must be an inclusive, one-based range in the source text")
        first, last = lines
        content = {i for i in range(first, last + 1) if sections[i - 1][0] != "space"}
        if not content or assigned.intersection(content):
            raise ValueError(f"{name}: a source range is empty or overlaps another block")
        scale = row.get("ink_scale", .87)
        if type(scale) not in (int, float) or not .7 <= scale <= 1.2:
            raise ValueError(f"{name}: ink_scale must be between 0.7 and 1.2")
        assigned.update(content)
        names.add(name)
        blocks.append(Block(name, page, box, first, last, scale))
    missing = [i for i, (kind, _) in enumerate(sections, 1) if kind != "space" and i not in assigned]
    if missing:
        raise ValueError(f"Unplaced source lines: {', '.join(map(str, missing))}")
    return blocks


def rotated_bounds(bounds, scale, angle):
    """Transform all four corners, with the SVG's y-down rotation about (0, 0)."""
    a = radians(angle)
    c, s = cos(a) * scale, sin(a) * scale
    x0, y0, x1, y1 = bounds
    corners = [(c * x - s * y, s * x + c * y) for x in (x0, x1) for y in (y0, y1)]
    return pdf.Rect(min(x for x, _ in corners), min(y for _, y in corners),
                    max(x for x, _ in corners), max(y for _, y in corners))


def expand(rect, margin):
    return pdf.Rect(rect.x0 - margin, rect.y0 - margin, rect.x1 + margin, rect.y1 + margin)


class OriginalInk:
    def __init__(self, page):
        self.scale = 1.5
        pix = page.get_pixmap(matrix=pdf.Matrix(self.scale, self.scale), alpha=False)
        rgba = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
        # Inspect the visible page, including vector math, figures and existing annotations.
        self.ink = np.min(rgba, axis=2) < 240

    def touches(self, rect):
        x0, y0, x1, y1 = (v * self.scale for v in rect)
        return bool(self.ink[max(0, floor(y0)):ceil(y1), max(0, floor(x0)):ceil(x1)].any())


def label_location(page, ink, blocks, stamp=LABEL):
    width = pdf.get_text_length(stamp, fontname=LABEL_FONT, fontsize=LABEL_SIZE)
    for y in (page.height - 17, page.height - 34, 21, 38):
        for x in (24, page.width - width - 24):
            box = pdf.Rect(x - PAD, y - LABEL_SIZE - PAD, x + width + PAD, y + LABEL_SIZE * .30 + PAD)
            if page.contains(box) and not any(box.intersects(block.box) for block in blocks) and not ink.touches(box):
                return (x, y), box
    raise ValueError("No clear margin for the generated-practice label on this page")


def place(line, left, scale, cursor, area, variations, ink, occupied):
    dx, dy, angle = variations
    for amount in (1.0, .5, 0.0) if angle or dx or dy else (1.0,):
        tilt = angle * amount
        bounds = rotated_bounds((left, line.top, line.width, line.bottom), scale, tilt)
        x = max(area.x0 + 5 + dx * amount, area.x0 - bounds.x0)
        y = cursor + 1.4 + dy * amount - bounds.y0
        actual = bounds + (x, y, x, y)
        if not area.contains(actual):
            error = f"row would end at ({actual.x1:.1f}, {actual.y1:.1f}) pt past the assigned box ({area.x1:.1f}, {area.y1:.1f}) pt"
            continue
        if ink.touches(expand(actual, PAD)):
            error = "row touches original ink"
            continue
        if any(expand(actual, 1.1).intersects(other) for other in occupied):
            error = "row touches another placed row or the generated-practice label"
            continue
        svg = f'<g transform="translate({x:.6f} {y:.6f}) rotate({tilt:.6f}) scale({scale:.6f})">{line.svg}</g>'
        return actual, svg, (x, y), tilt, (dx * amount, dy * amount)
    raise ValueError(error)


def layout_block(block, sections, engine, original, occupied, seed, pitch, *, math_style, pen, ink_finish):
    area = expand(block.box, -PAD)
    cursor, layers, manifest = area.y0, [], []
    ink_scale = POINTS_PER_MM * block.ink_scale
    block_pen = (pen[0] * block.ink_scale, pen[1]) if pen else None
    for number in range(block.first, block.last + 1):
        kind, content = sections[number - 1]
        if kind == "space":
            cursor += 3.3
            continue
        try:
            is_ink = kind == "ink"
            if is_ink:
                input_seed = instance_seed(seed, f"{block.name}:source:{number - block.first}")
                rows = engine.independent_rows(content, input_seed, (area.width - 13) / ink_scale)
            else:
                math_seed = instance_seed(seed, f"{block.name}:math:{number - block.first}")
                rows = [(math_seed if block_pen else None,
                         math_line(content, show_label=False, style=math_style, pen=block_pen, seed=math_seed))]
            for index, (model_seed, line) in enumerate(rows, 1):
                left = -engine.stroke if is_ink else 0.0
                if is_ink:
                    jitter = Random(instance_seed(model_seed, "placement"))
                    variations = (jitter.uniform(-3.2, 3.8), jitter.uniform(-1.25, 1.25),
                                  jitter.choice((-1, 1)) * jitter.uniform(.32, 1.18))
                    scale = ink_scale
                else:
                    if line.math_style == "matched":
                        jog = Random(instance_seed(model_seed, "placement"))
                        variations = (jog.uniform(-2.3, 3.0), jog.uniform(-.55, .55), jog.uniform(-.47, .47))
                    else:
                        variations = (0.0, 0.0, 0.0)
                    scale = min(POINTS_PER_MM, (area.width - 8) / line.width)
                    if scale < POINTS_PER_MM * .82:
                        raise ValueError("formula is too wide at the minimum size; split it on separate math lines")
                if ink_finish in SCAN_FINISHES and (is_ink or line.math_style in {"handwritten", "matched"}):
                    tilt_seed = model_seed if is_ink else math_seed
                    angle = Random(instance_seed(tilt_seed, "scan-angle")).uniform(-SCAN_TILT_DEGREES, SCAN_TILT_DEGREES)
                    variations = (*variations[:2], angle)
                bounds, svg, anchor, tilt, offset = place(line, left, scale, cursor, area, variations, original, occupied)
                layers.append(svg)
                occupied.append(bounds)
                manifest.append(dict(page=block.page, block=block.name, source_line=number, row=index, kind=kind,
                                     text=line.source, seed=model_seed, rotation_deg=tilt, anchor_pt=anchor,
                                     jog_pt=offset, bounds_pt=tuple(bounds), seconds=line.seconds))
                if not is_ink:
                    manifest[-1].update(math_style=line.math_style, math_fallback=line.math_fallback)
                row_pitch = pitch * ink_scale * .71 if is_ink else 0
                cursor = max(cursor + row_pitch, bounds.y1 + (4.0 if is_ink else 3.2))
        except ValueError as exc:
            raise ValueError(f"Page {block.page}, {block.name}, source line {number}: {exc}") from exc
    return layers, manifest


def save_worksheet(document, page_layers, labels, stage, dpi, *, stamp=LABEL, ink_bounds=None, seed=27, ink_finish="scan"):
    for page_no, page in enumerate(document, 1):
        body = "".join(page_layers[page_no])
        view, rotation, inverse = page.rect, page.rotation, page.derotation_matrix
        label = labels[page_no][0]
        if body:
            labeled = svg_root(body + svg_text(stamp, *label, LABEL_SIZE, color="#38526b"),
                               view.width, view.height, transparent=True)
            (stage / f"answers-{page_no:03}.svg").write_text(labeled, encoding="utf-8")
            if ink_bounds is not None:
                body = scan_layer(body, ink_bounds[page_no], view, instance_seed(seed, f"scan-page:{page_no}"), ink_finish)
        # Insert only in PDF page coordinates. Restore the original orientation and crop settings.
        if rotation:
            coefficients = " ".join(f"{value:.6f}" for value in inverse)
            body = f'<g transform="matrix({coefficients})">{body}</g>' if body else ""
            page.set_rotation(0)
        try:
            if body:
                svg = svg_root(body, page.rect.width, page.rect.height, transparent=True)
                with pdf.open(stream=svg.encode("utf-8"), filetype="svg") as overlay:
                    with pdf.open(stream=overlay.convert_to_pdf(), filetype="pdf") as converted:
                        page.show_pdf_page(page.rect, converted, 0)
            label_anchor = pdf.Point(label) * inverse
            page.insert_text(label_anchor, stamp, fontname=LABEL_FONT, fontsize=LABEL_SIZE,
                             rotate=rotation, color=(.22, .32, .42))
        finally:
            if rotation:
                page.set_rotation(rotation)
    metadata = document.metadata
    producer = f"Inknote / PyMuPDF {pdf.VersionBind}"
    if metadata.get("producer"):
        producer = f"{metadata['producer']}; {producer}"
    document.set_metadata({**metadata, "title": "Generated practice answers | Personal notes",
                           "subject": "Generated English handwriting with structured math", "producer": producer})
    document.save(stage / "worksheet.pdf", deflate=True, garbage=3)
    with pdf.open(stage / "worksheet.pdf") as proof:
        for page in proof:
            page.get_pixmap(dpi=dpi, alpha=False).save(stage / f"page-{page.number + 1:03}.png")


def worksheet(template, layout_path, text_path, profile_path, cache, out, *, seed, dpi,
              math_style="typeset", math_glyphs=None, ink_finish="clean"):
    start = perf_counter()
    if ink_finish not in INK_FINISHES:
        raise ValueError("Choose an ink finish from " + ", ".join(INK_FINISHES))
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        raise ValueError("Choose a new output directory for the worksheet")
    template_digest = sha256(template)
    source = text_path.read_text(encoding="utf-8-sig")
    sections, layout = note_sections(source), read_json(layout_path)
    with pdf.open(template) as document:
        if not document.is_pdf or not document.page_count or document.needs_pass:
            raise ValueError("Use a readable PDF with at least one page")
        blocks = load_blocks(layout, template_digest, sections, [page.rect for page in document])
        profile = load_profile(profile_path)
        if not profile.get("pengpt"):
            raise ValueError("Worksheet handwriting requires a fitted PenGPT profile")
        geometry = profile["reference"]["geometry"]
        pen = math_pen(math_style, math_glyphs, profile_path, geometry)
        engine = PenRenderer(cache, profile_path.parent, profile["pengpt"], geometry)
        stamp = LABEL if math_style == "typeset" else HAND_MATH_LABEL
        page_layers, labels, manifest = defaultdict(list), {}, []
        ink_bounds = defaultdict(pdf.Rect) if ink_finish in SCAN_FINISHES else None
        for page in document:
            page_no = page.number + 1
            original = OriginalInk(page)
            on_page = [block for block in blocks if block.page == page_no]
            try:
                labels[page_no] = label_location(page.rect, original, on_page, stamp)
            except ValueError as exc:
                raise ValueError(f"Page {page_no}: {exc}") from exc
            occupied = [labels[page_no][1]]
            for block in on_page:
                layers, rows = layout_block(block, sections, engine, original, occupied, seed, geometry["line_pitch_mm"],
                                            math_style=math_style, pen=pen, ink_finish=ink_finish)
                page_layers[page_no].extend(layers)
                manifest.extend(rows)
                if ink_bounds is not None:
                    for row in rows:
                        ink_bounds[page_no].include_rect(pdf.Rect(row["bounds_pt"]))
        page_meta = [dict(page=p.number + 1, size_pt=tuple(p.rect)[2:],
                          label_pt=tuple(labels[p.number + 1][1])) for p in document]
        out.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=out.parent, prefix=".inknote-worksheet-") as scratch:
            stage = Path(scratch) / "export"
            stage.mkdir()
            save_worksheet(document, page_layers, labels, stage, dpi, stamp=stamp, ink_bounds=ink_bounds,
                           seed=seed, ink_finish=ink_finish)
            if template_digest != sha256(template):
                raise ValueError("The input PDF changed during rendering")
            (stage / "source.txt").write_text(source, encoding="utf-8", newline="\n")
            write_json(stage / "layout.json", layout)
            result = dict(format="inknote-worksheet-run/1", tool_version=__version__, backend="pengpt", scope=profile["scope"],
                          template_sha256=template_digest, input_sha256=sha256(text_path), layout_sha256=sha256(layout_path),
                          profile_sha256=sha256(profile_path), root_seed=seed, dpi=dpi, pages=page_meta, lines=manifest,
                          math_style=math_style, math_glyphs_sha256=sha256(math_glyphs) if math_glyphs else None,
                          ink_finish=ink_finish, ink_finish_params=scan_settings(ink_finish) if ink_bounds is not None else None,
                          elapsed_seconds=perf_counter() - start, pdf="worksheet.pdf",
                          png=sorted(p.name for p in stage.glob("page-*.png")),
                          svg=sorted(p.name for p in stage.glob("answers-*.svg")))
            write_json(stage / "run.json", result)
            if out.exists():
                out.rmdir()  # Only the empty directory accepted above can be replaced.
            stage.rename(out)
    return result
