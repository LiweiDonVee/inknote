"""Analyze reviewed baseline and stem landmarks in physical page coordinates."""

from math import atan2, cos, degrees, isfinite, sin

import numpy as np


WINDOW_MM = 30.
STEP_MM = 2.


def validate_landmarks(region):
    """Validate optional landmarks without changing historical box-only inputs."""
    if "baseline_px" not in region and "stems_px" not in region:
        return
    name = region["id"]
    left, top, right, bottom = region["bbox_px"]

    def point(value):
        return (isinstance(value, list) and len(value) == 2
                and all(type(v) in (int, float) and isfinite(v) for v in value)
                and left <= value[0] < right and top <= value[1] < bottom)

    anchors = region.get("baseline_px")
    if (region["kind"] != "line" or not isinstance(anchors, list) or len(anchors) < 2
            or not all(point(p) for p in anchors)
            or not all(a[0] < b[0] for a, b in zip(anchors, anchors[1:]))):
        raise ValueError(f"{name}: baseline_px needs at least two in-box line landmarks in increasing x order")
    if "stems_px" in region:
        stems = region["stems_px"]
        if (not isinstance(stems, list) or not stems
                or not all(isinstance(s, list) and len(s) == 2 and all(point(p) for p in s)
                           and s[1][1] < s[0][1] for s in stems)):
            raise ValueError(f"{name}: stems_px needs in-box [base, top] pairs on a reviewed baseline")


def baseline_measurement(anchors, stems, mm_per_px):
    x, y = (np.asarray(anchors, dtype=float) * mm_per_px).T
    i, j = np.triu_indices(x.size, 1)
    dx = x[j] - x[i]
    slopes = (y[j] - y[i]) / dx
    far = dx >= 5.
    slope = float(np.median(slopes[far] if far.any() else slopes))
    intercept = float(np.median(y - slope * x))
    angle = degrees(atan2(-slope, 1.))
    half = WINDOW_MM / 2

    def fit_at(center):
        offsets = x - center
        selected = np.abs(offsets) <= half
        u = offsets[selected]
        if len(u) < 5 or u[0] >= 0 or u[-1] <= 0 or center < x[0] + half or center > x[-1] - half:
            return None
        _, tangent, height = np.polyfit(u, y[selected], 2)
        return float(tangent), float(height)

    estimate = dict(anchor_count=int(x.size), span_mm=round(float(x[-1]-x[0]), 3),
                    angle_deg=round(angle, 3), window_mm=WINDOW_MM, step_mm=STEP_MM)
    first, last = x[0] + half, x[-1] - half
    samples = []
    for center in np.arange(first, last + 1e-8, STEP_MM):
        found = fit_at(center)
        if found is not None:
            local_slope, height = found
            samples.append((center, height - intercept - slope * center, degrees(atan2(-local_slope, 1.)) - angle))
    estimate.update(local_windows=len(samples), undulation_mm=None, tangent_delta_deg=None)
    if samples:
        coordinates, residual, turns = np.asarray(samples).T
        estimate["local_span_mm"] = round(float(coordinates[-1] - coordinates[0]), 3)
        if len(samples) >= 2:
            low, high = np.percentile(residual, (10, 90))
            estimate["undulation_mm"] = round(float(high - low), 3)
        lo, med, hi = np.percentile(turns, (10, 50, 90))
        estimate["tangent_delta_deg"] = dict(p10=round(float(lo), 3), median=round(float(med), 3),
                                             p90=round(float(hi), 3))

    if stems:
        slants = []
        local_count = 0
        for base, top in stems:
            local = fit_at(base[0] * mm_per_px)
            theta = atan2(-(local[0] if local else slope), 1.)
            local_count += local is not None
            vx, vy = top[0]-base[0], top[1]-base[1]
            tangent = vx * cos(theta) - vy * sin(theta)
            upward = -vx * sin(theta) - vy * cos(theta)
            slants.append(round(degrees(atan2(tangent, upward)), 3))
        estimate["stem_slant"] = dict(values_deg=slants, median_deg=round(float(np.median(slants)), 3),
                                      count=len(slants), local_normal_count=local_count)
    return estimate
