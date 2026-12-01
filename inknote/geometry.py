"""Measure the ink in visually reviewed regions of a local PDF."""

from collections import defaultdict
from pathlib import Path
import json

import cv2
import numpy as np
import pymupdf as pdf

from .baseline import baseline_measurement, validate_landmarks
from .common import read_json, sha256


ANNOTATIONS = "inknote-geometry/1"
KINDS = ("line", "word", "glyph")
NEIGHBORS = np.ones((3, 3), dtype=np.uint8)
DEFAULT_THRESHOLD = 140


def checked_regions(spec, digest, page_count):
    if not isinstance(spec, dict) or spec.get("format") != ANNOTATIONS:
        raise ValueError(f"Regions must use format {ANNOTATIONS}")
    if spec.get("source_sha256") != digest:
        raise ValueError("Regions were prepared for a different PDF SHA-256")
    dpi, rows = spec.get("dpi"), spec.get("regions")
    if type(dpi) is not int or not 120 <= dpi <= 600:
        raise ValueError("Region DPI must be an integer from 120 to 600")
    if not isinstance(rows, list) or not rows:
        raise ValueError("Provide at least one visually reviewed region")
    ids = set()
    for index, row in enumerate(rows, start=1):
        if not isinstance(row, dict):
            raise ValueError(f"Region {index} must be an object")
        name, kind, page, box = (row.get(k) for k in ("id", "kind", "page", "bbox_px"))
        if not isinstance(name, str) or not name.strip() or name in ids:
            raise ValueError(f"Region {index} needs a unique id")
        if kind not in KINDS or type(page) is not int or not 1 <= page <= page_count:
            raise ValueError(f"{name}: provide a supported kind and a one-based page number")
        if (not isinstance(box, list) or len(box) != 4 or any(type(n) is not int for n in box)
                or not 0 <= box[0] < box[2] or not 0 <= box[1] < box[3]):
            raise ValueError(f"{name}: bbox_px must be a nonempty top-left pixel rectangle")
        for key in ("group", "category"):
            if key in row and (not isinstance(row[key], str) or not row[key].strip()):
                raise ValueError(f"{name}: {key} must be a nonempty string when present")
        validate_landmarks(row)
        ids.add(name)
    return dpi, rows


def distribution(values):
    if len(values) == 0:
        return None
    lo, med, hi = np.percentile(values, (25, 50, 75))
    return dict(n=len(values), p25=round(float(lo), 3), median=round(float(med), 3), p75=round(float(hi), 3))


def ink_mask(pixels, threshold):
    mask = np.uint8(pixels < threshold)
    _, components, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    keep = stats[:, cv2.CC_STAT_AREA] >= 6
    keep[0] = False
    return np.uint8(keep[components])


def apparent_thickness(mask, mm_per_px):
    distance = cv2.distanceTransform(np.pad(mask, 1), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)[1:-1, 1:-1]
    ridge = (distance > 1) & (distance >= cv2.dilate(distance, NEIGHBORS) - 1e-6)
    return distribution(2 * distance[ridge] * mm_per_px)


def measure_region(pixels, region, threshold, mm_per_px, ink_columns=None):
    x, y, right, bottom = region["bbox_px"]
    height, width = pixels.shape
    if right > width or bottom > height:
        raise ValueError(f"{region['id']}: box exceeds page raster dimensions {width} × {height}")
    crop = pixels[y:bottom, x:right]
    mask = ink_mask(crop, threshold)
    left, top, ink_width, ink_height = cv2.boundingRect(mask)
    if not ink_width:
        raise ValueError(f"{region['id']}: the reviewed region has no usable ink at threshold {threshold}")
    item = {key: region[key] for key in ("id", "page", "kind", "bbox_px", "group", "category") if key in region}
    item.update(ink_bbox_px=[x + left, y + top, x + left + ink_width, y + top + ink_height],
                at_crop_edge=(not left or not top or left + ink_width == crop.shape[1]
                              or top + ink_height == crop.shape[0]),
                width_mm=round(ink_width * mm_per_px, 3),
                height_mm=round(ink_height * mm_per_px, 3),
                apparent_stroke_mm=apparent_thickness(mask, mm_per_px))
    if "baseline_px" in region:
        item["baseline"] = baseline_measurement(region["baseline_px"], region.get("stems_px"), mm_per_px)
    if ink_columns is not None and region["kind"] == "line":
        present = np.any(mask, axis=0)
        tops = np.where(present, y + np.argmax(mask, axis=0), np.nan)
        bottoms = np.where(present, bottom - np.argmax(mask[::-1], axis=0), np.nan)
        ink_columns[region["id"]] = (x, tops, bottoms)
    return item


def window_clearance(upper, lower, mm_per_px):
    upper_x, _, upper_bottom = upper
    lower_x, lower_top, _ = lower
    start = max(upper_x, lower_x)
    end = min(upper_x + len(upper_bottom), lower_x + len(lower_top))
    width = max(1, round(10 / mm_per_px))
    samples = []
    for x in range(start, end, width):
        limit = min(x + width, end)
        top = lower_top[x-lower_x:limit-lower_x]
        bottom = upper_bottom[x-upper_x:limit-upper_x]
        if np.isfinite(top).any() and np.isfinite(bottom).any():
            samples.append((np.nanmin(top) - np.nanmax(bottom)) * mm_per_px)
    answer = dict(n=len(samples), window_mm=round(width * mm_per_px, 3), p10=None, median=None)
    if samples:
        lo, med = np.percentile(samples, (10, 50))
        answer.update(p10=round(float(lo), 3), median=round(float(med), 3))
    return answer


def baseline_pitch(upper, lower, mm_per_px):
    a, b = (np.asarray(points, dtype=float) * mm_per_px for points in (upper, lower))
    start, end = max(a[0, 0], b[0, 0]), min(a[-1, 0], b[-1, 0])
    if end <= start:
        return None
    x = np.linspace(start, end, max(2, int((end - start) / 2.) + 1))
    return distribution(np.interp(x, b[:, 0], b[:, 1]) - np.interp(x, a[:, 0], a[:, 1]))


def adjacent_spans(items, mm_per_px, ink_columns=None, baselines=None):
    groups = defaultdict(list)
    for item in items:
        if "group" in item:
            groups[(item["page"], item["kind"], item["group"])].append(item)
    pairs = []
    for (page, kind, group), members in groups.items():
        ordered = sorted(members, key=lambda row: row["ink_bbox_px"][1 if kind == "line" else 0])
        for one, two in zip(ordered, ordered[1:]):
            a, b = one["ink_bbox_px"], two["ink_bbox_px"]
            pair = dict(page=page, kind=kind, group=group, first=one["id"], second=two["id"])
            if kind == "line":
                pair.update(center_pitch_mm=round((b[1] + b[3] - a[1] - a[3]) * mm_per_px / 2, 3),
                            vertical_clearance_mm=round((b[1] - a[3]) * mm_per_px, 3),
                            left_shift_mm=round((b[0] - a[0]) * mm_per_px, 3))
                if ink_columns is not None:
                    pair["window_clearance_mm"] = window_clearance(ink_columns[one["id"]], ink_columns[two["id"]], mm_per_px)
                if baselines and one["id"] in baselines and two["id"] in baselines:
                    pair["baseline_pitch_mm"] = baseline_pitch(baselines[one["id"]], baselines[two["id"]], mm_per_px)
            else:
                pair["gap_mm"] = round((b[0] - a[2]) * mm_per_px, 3)
            pairs.append(pair)
    return pairs


def summarize(items, pairs):
    values = defaultdict(list)
    for item in items:
        if item["kind"] == "line" and item["apparent_stroke_mm"] is not None:
            values["apparent_line_stroke_mm"].append(item["apparent_stroke_mm"]["median"])
        if "baseline" in item:
            measured = item["baseline"]
            values["line_baseline_angle_deg"].append(measured["angle_deg"])
            if measured["undulation_mm"] is not None:
                values["line_baseline_undulation_mm"].append(measured["undulation_mm"])
        if item["kind"] == "glyph":
            prefix = item.get("category", "glyph")
            values[f"{prefix}_width_mm"].append(item["width_mm"])
            values[f"{prefix}_height_mm"].append(item["height_mm"])
    for pair in pairs:
        key = "center_pitch_mm" if pair["kind"] == "line" else "gap_mm"
        values[f"{pair['kind']}_{key}"].append(pair[key])
        if "window_clearance_mm" in pair:
            values["line_left_shift_mm"].append(pair["left_shift_mm"])
            if pair["window_clearance_mm"]["n"]:
                values["line_window_clearance_mm"].append(pair["window_clearance_mm"]["median"])
        if pair.get("baseline_pitch_mm"):
            values["line_baseline_pitch_mm"].append(pair["baseline_pitch_mm"]["median"])
    return {key: distribution(samples) for key, samples in sorted(values.items())}


def measure(source, annotations, out, *, threshold=DEFAULT_THRESHOLD):
    """Measure boxed ink without trying to identify the writer or classify print."""
    source, annotations, out = map(Path, (source, annotations, out))
    if type(threshold) is not int or not 1 <= threshold <= 254:
        raise ValueError("The ink threshold must be an integer from 1 to 254")
    if out.exists():
        raise ValueError("Choose a new measurement output file")
    source_digest, annotation_digest = sha256(source), sha256(annotations)
    spec = read_json(annotations)
    results, page_info = [], []
    with pdf.open(source) as document:
        if not document.is_pdf or document.needs_pass or not len(document):
            raise ValueError("Use a readable, unencrypted PDF")
        dpi, regions = checked_regions(spec, source_digest, len(document))
        mm_per_px = 25.4 / dpi
        baselines = {row["id"]: row["baseline_px"] for row in regions if "baseline_px" in row}
        ink_columns = {} if baselines else None
        by_page = defaultdict(list)
        for row in regions:
            by_page[row["page"]].append(row)
        for number, rows in sorted(by_page.items()):
            page = document[number - 1]
            pix = page.get_pixmap(dpi=dpi, colorspace=pdf.csGRAY, alpha=False)
            pixels = np.frombuffer(pix.samples, dtype=np.uint8).reshape((pix.height, pix.width))
            page_info.append(dict(page=number, size_px=[pix.width, pix.height], size_pt=[page.rect.width, page.rect.height]))
            results.extend(measure_region(pixels, row, threshold, mm_per_px, ink_columns) for row in rows)
    if sha256(source) != source_digest or sha256(annotations) != annotation_digest:
        raise ValueError("The PDF or region file changed during measurement")
    pairs = adjacent_spans(results, mm_per_px, ink_columns, baselines)
    report = dict(format="inknote-geometry-report/1", source_sha256=source_digest,
                  annotation_sha256=annotation_digest, dpi=dpi, ink_threshold=threshold, mm_per_px=mm_per_px,
                  coordinate_system="top-left half-open pixels of the PDF raster", pages=page_info,
                  regions=results, pairs=pairs, summary=summarize(results, pairs))
    serialized = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("x", encoding="utf-8", newline="\n") as file:
        file.write(serialized)
    return report
