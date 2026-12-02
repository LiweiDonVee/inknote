"""Draw math with the same pen width as the generated English."""

from itertools import cycle
from math import isfinite, pi, sin
from random import Random
import re

from .common import read_json, sha256


# The paths use a top-left, 0..100 coordinate frame.
STROKES = {
    "0": "M 72 5 C 42 0 17 13 8 45 C 1 71 14 96 46 96 C 79 99 94 79 94 52 Q 94 17 72 5 Z",
    "1": "M 11 27 Q 41 18 66 3 Q 62 49 57 96 M 10 99 Q 58 95 96 96",
    "2": "M 4 24 Q 20 1 46 1 C 73 1 94 13 88 36 Q 80 57 5 95 Q 54 91 96 98",
    "3": "M 6 12 Q 60 0 87 15 Q 93 35 43 49 Q 96 44 95 70 Q 91 100 5 92",
    "4": "M 64 2 L 8 64 Q 59 67 96 63 M 71 28 Q 72 62 68 97",
    "5": "M 94 4 Q 57 8 19 5 L 10 49 C 51 34 91 49 92 70 C 91 100 35 100 5 85",
    "6": "M 87 2 Q 43 2 18 36 C 2 61 2 96 49 98 C 100 98 103 58 57 56 Q 29 53 10 75",
    "7": "M 3 10 Q 50 3 95 5 Q 58 48 26 97",
    "8": "M 53 49 C 14 64 2 96 48 98 C 97 99 98 69 55 47 C 21 32 5 15 32 6 C 72 0 99 12 75 33 Q 67 41 53 49",
    "9": "M 84 61 Q 44 73 17 57 C 0 46 3 17 20 9 C 50 0 83 3 90 26 Q 100 61 74 97",
    "A": "M 3 96 L 45 3 Q 63 34 98 96 M 24 65 Q 51 63 79 66",
    "B": "M 8 97 L 11 3 C 91 0 104 36 49 48 C 100 52 104 90 71 95 Q 40 99 8 97",
    "C": "M 95 15 Q 52 0 25 13 C 0 32 1 72 30 90 Q 57 100 94 87",
    "D": "M 7 96 Q 12 47 8 5 C 55 0 94 20 96 43 C 100 75 64 99 7 96",
    "E": "M 96 4 L 9 8 Q 12 50 8 96 Q 46 94 97 93 M 15 51 Q 54 48 84 48",
    "F": "M 9 99 Q 13 57 10 7 Q 57 3 98 6 M 13 49 Q 53 48 82 45",
    "G": "M 95 16 Q 68 0 34 9 C 3 19 1 74 27 88 Q 60 105 91 84 L 93 57 L 61 59",
    "H": "M 9 2 Q 13 44 6 98 M 90 5 Q 86 45 91 94 M 11 50 Q 48 45 88 48",
    "I": "M 6 5 Q 51 7 94 4 M 54 4 Q 50 54 46 96 M 3 96 Q 51 94 97 98",
    "J": "M 26 6 L 96 5 M 73 6 L 71 77 Q 61 105 9 86",
    "K": "M 8 3 L 6 96 M 92 3 L 10 57 L 96 95",
    "L": "M 9 2 Q 10 64 8 95 Q 48 98 96 94",
    "M": "M 5 95 L 11 4 L 52 70 L 89 7 L 96 97",
    "N": "M 6 97 L 8 5 L 93 93 L 93 2",
    "O": "M 73 7 C 44 0 17 16 7 51 C 0 81 17 97 48 97 C 78 99 94 74 95 50 Q 95 20 73 7 Z",
    "P": "M 8 98 L 11 5 C 94 0 104 50 53 56 L 14 57",
    "Q": "M 73 7 C 44 0 17 16 7 51 C 0 81 17 97 48 97 C 78 99 94 74 95 50 Q 95 20 73 7 Z M 57 68 L 96 99",
    "R": "M 9 96 L 12 6 C 93 1 99 43 53 50 L 13 51 M 43 50 L 95 96",
    "S": "M 95 12 C 56 0 15 3 10 24 C 1 46 87 50 91 72 C 97 97 45 101 5 86",
    "T": "M 3 7 Q 47 2 97 8 M 51 7 Q 50 57 48 97",
    "U": "M 8 5 C 1 58 7 96 49 96 Q 93 96 92 3",
    "V": "M 4 4 Q 29 57 49 96 Q 76 48 95 4",
    "W": "M 4 4 L 25 96 L 52 31 L 73 96 L 96 4",
    "X": "M 5 3 Q 52 51 94 96 M 94 4 Q 66 36 6 97",
    "Y": "M 6 4 L 50 52 L 96 3 M 50 53 L 48 97",
    "Z": "M 4 6 Q 52 9 96 5 L 5 93 Q 52 91 96 96",
    "a": "M 77 24 C 38 0 7 26 5 64 C 4 106 50 104 78 59 M 80 24 Q 68 70 86 95",
    "b": "M 9 2 Q 12 44 9 96 M 11 65 Q 32 35 66 51 C 101 62 96 98 47 97 Q 25 99 12 85",
    "c": "M 91 20 Q 64 0 32 13 C 6 29 0 68 24 86 Q 49 102 93 86",
    "d": "M 84 53 Q 55 40 27 53 C 0 64 0 95 36 98 Q 75 100 85 69 L 90 4",
    "e": "M 6 52 Q 69 54 91 32 C 92 8 62 4 36 16 C 4 32 1 73 26 85 Q 51 101 94 88",
    "f": "M 20 97 Q 26 57 29 31 Q 40 0 90 8 M 3 53 Q 45 47 87 48",
    "g": "M 79 14 Q 43 0 15 23 C 0 41 11 72 44 69 Q 71 67 81 37 M 84 11 Q 101 72 74 96 Q 48 106 14 89",
    "h": "M 10 2 L 7 98 M 9 73 Q 50 33 74 52 Q 97 61 94 97",
    "i": "M 54 5 L 54 7 M 50 42 Q 48 77 49 96",
    "j": "M 76 4 L 76 6 M 76 35 L 70 77 Q 66 107 10 91",
    "k": "M 12 3 L 8 97 M 88 41 L 16 72 L 96 97",
    "l": "M 38 3 Q 37 49 38 75 Q 42 98 71 96",
    "m": "M 7 13 L 8 98 M 9 58 Q 49 0 51 47 L 52 96 M 53 56 Q 96 0 95 51 L 93 95",
    "n": "M 7 11 L 7 97 M 9 62 Q 51 0 79 20 Q 97 27 93 95",
    "o": "M 75 12 C 44 0 15 19 7 51 C 3 81 22 101 51 94 C 80 91 95 71 93 48 Q 90 21 75 12 Z",
    "p": "M 11 8 L 8 97 M 13 40 Q 34 5 66 14 C 102 25 98 60 64 63 Q 41 64 13 48",
    "q": "M 83 18 Q 49 3 24 17 C 0 40 6 66 34 68 Q 62 70 84 48 M 88 17 L 85 96",
    "r": "M 10 13 L 10 96 M 12 62 Q 42 6 95 20",
    "s": "M 91 16 C 50 0 18 8 14 25 C 9 42 85 56 89 75 C 92 94 46 101 7 88",
    "t": "M 57 4 Q 51 34 47 67 Q 41 97 84 97 M 10 36 Q 50 35 90 33",
    "u": "M 9 5 Q 2 60 18 86 Q 43 111 78 71 M 85 4 Q 74 60 86 96",
    "v": "M 5 6 Q 25 58 47 96 Q 71 52 95 4",
    "w": "M 4 9 L 23 93 L 51 32 L 76 95 L 96 7",
    "x": "M 6 8 Q 52 37 93 94 M 94 7 Q 46 46 7 95",
    "y": "M 5 8 Q 25 45 58 53 M 95 6 Q 76 50 24 98",
    "z": "M 7 10 Q 51 5 93 9 L 8 92 Q 52 88 95 95",
    "θ": "M 83 7 C 61 0 36 14 20 36 C 1 60 1 86 26 96 C 54 103 77 78 89 47 Q 102 19 83 7 M 16 55 Q 55 51 89 54",
    "π": "M 4 14 Q 48 5 96 13 M 31 12 Q 31 62 19 96 M 71 11 Q 63 73 83 93",
    "ℓ": "M 4 63 Q 78 41 89 19 C 99 0 61 0 47 21 Q 18 61 32 88 Q 53 105 96 86",
    "∫": "M 97 10 C 77 0 64 12 55 31 C 47 51 48 76 35 91 Q 22 101 3 93",
    "√": "M 0 60 Q 10 60 23 53 Q 34 65 45 100 L 94 1 L 100 1",
    "(": "M 93 3 Q 6 35 8 62 Q 12 83 89 98",
    ")": "M 7 3 Q 94 35 92 62 Q 88 83 11 98",
    "[": "M 96 3 L 8 5 Q 7 51 9 96 L 93 96",
    "]": "M 5 3 L 92 5 Q 93 51 91 96 L 5 96",
    "|": "M 50 1 Q 57 48 49 99",
    "+": "M 3 49 Q 52 53 97 48 M 50 3 Q 48 56 46 97",
    "−": "M 2 51 Q 52 46 98 51",
    "-": "M 2 51 Q 52 46 98 51",
    "=": "M 1 8 Q 51 13 98 8 M 5 95 Q 50 91 97 91",
    "<": "M 96 4 L 4 50 L 92 98",
    ">": "M 4 4 L 96 49 L 5 98",
    "≤": "M 94 4 L 4 37 L 91 69 M 6 96 Q 49 93 96 96",
    "≥": "M 6 4 L 96 37 L 9 69 M 7 96 Q 50 93 95 96",
    "≠": "M 2 32 L 96 31 M 5 70 L 96 68 M 74 4 Q 51 52 26 94",
    "×": "M 6 5 L 94 95 M 94 5 L 6 93",
    "±": "M 2 35 L 98 33 M 52 3 L 48 68 M 5 94 L 96 97",
    "∞": "M 48 49 C 27 7 1 4 3 49 C 5 96 35 88 48 49 C 72 4 99 10 97 52 Q 94 97 68 78 Z",
    "∑": "M 96 3 L 7 3 L 56 50 L 5 96 L 96 95",
    "/": "M 94 2 Q 61 55 4 98",
    ",": "M 73 4 Q 93 46 13 97",
    "′": "M 87 4 Q 63 41 12 97",
    "→": "M 2 51 L 98 49 M 70 3 Q 83 27 98 49 L 71 97",
    "⇒": "M 4 32 Q 44 38 84 32 M 5 69 Q 47 65 84 68 M 66 4 Q 81 27 97 50 Q 84 76 68 96",
}
DOTS = ".⋅"
COLOR = "#102238"
POINTS_PER_MM = 72 / 25.4

OPERATOR_SHAPES = {
    "=": (
        "M 2 24 Q 44 14 97 7 M 6 95 Q 49 81 93 72",
        "M 2 11 Q 39 16 96 6 M 7 82 Q 54 93 94 79",
        "M 7 6 Q 48 11 98 21 M 3 82 Q 57 87 95 96",
    ),
    "+": (
        "M 2 64 Q 51 48 96 41 M 60 3 Q 48 41 43 96",
        "M 4 41 Q 53 56 97 48 M 52 4 Q 42 50 58 98",
        "M 3 57 Q 43 61 98 39 M 58 2 Q 62 44 42 96",
    ),
    "−": (
        "M 2 69 Q 43 37 97 35",
        "M 3 59 Q 56 27 94 48",
        "M 3 35 Q 53 67 96 52",
    ),
    "|": (
        "M 37 2 Q 41 41 64 98",
        "M 41 4 Q 67 60 59 96",
        "M 35 1 Q 36 58 66 97",
    ),
    "[": ("M 95 4 L 9 12 Q 0 56 16 94 L 93 88", "M 96 10 L 9 5 Q 14 47 6 93 L 92 98"),
    "]": ("M 4 5 L 88 12 Q 96 56 83 94 L 6 89", "M 5 9 L 89 4 Q 81 55 94 97 L 6 91"),
    "≠": (
        "M 2 39 Q 49 29 95 26 M 5 77 Q 50 70 96 64 M 73 3 Q 57 46 26 95",
        "M 3 28 Q 48 35 98 27 M 7 68 Q 53 77 95 67 M 72 4 Q 54 54 30 96",
    ),
}


def load_glyphs(path, profile_path):
    if path is None:
        return {}
    data = read_json(path)
    if not isinstance(data, dict) or data.get("format") != "inknote-math-glyphs/1":
        raise ValueError("Math glyph file must use format inknote-math-glyphs/1")
    if data.get("profile_sha256") != sha256(profile_path):
        raise ValueError("Math glyph file belongs to a different PenGPT profile")
    glyphs = data.get("glyphs")
    if not isinstance(glyphs, dict):
        raise ValueError("Math glyph file needs a glyphs object")
    for char, variants in glyphs.items():
        if not re.fullmatch(r"[A-Za-z0-9]", char) or not isinstance(variants, list) or not 1 <= len(variants) <= 8:
            raise ValueError(f"Invalid math glyph variants for {char!r}")
        for strokes in variants:
            if not isinstance(strokes, list) or not 1 <= len(strokes) <= 24:
                raise ValueError(f"Invalid math glyph strokes for {char!r}")
            for stroke in strokes:
                if not isinstance(stroke, list) or not 1 <= len(stroke) <= 1500:
                    raise ValueError(f"Invalid math glyph path for {char!r}")
                if any(not isinstance(point, list) or len(point) != 2 or any(
                        type(value) not in (int, float) or not isfinite(value) or not 0 <= value <= 1
                        for value in point) for point in stroke):
                    raise ValueError(f"Math glyph coordinates must be within 0..1 for {char!r}")
    return glyphs


def available(char, glyphs):
    return char in STROKES or char in DOTS or char in glyphs


def pen_stroke_mm(geometry):
    return max(.18, geometry["ink_height_mm"] / 13.)


def draw_glyph(char, box, size, stroke_mm, glyphs, jitter):
    if char in DOTS:
        cx, cy = (box.x0 + box.x1) / 2, (box.y0 + box.y1) / 2
        radius = min(box.width, box.height, stroke_mm * POINTS_PER_MM * 1.15) / 2
        return f'<circle cx="{cx:.4f}" cy="{cy:.4f}" r="{radius:.4f}"/>'
    width = stroke_mm * POINTS_PER_MM * max(.60, (size / 14.) ** .65)
    width = min(width * jitter.uniform(.935, 1.045), box.width * .48, box.height * .48)
    half = width / 2
    span_x, span_y = box.width - width, box.height - width
    left, top = box.x0 + half, box.y1 - half
    if char != "√":
        # Small in-box movements preserve the positions of operands and scripts.
        x_slack, y_slack = min(.27, span_x * .09), min(.33, span_y * .08)
        left += jitter.uniform(0, x_slack)
        top -= jitter.uniform(0, y_slack)
        span_x -= x_slack
        span_y -= y_slack
    if char in glyphs:
        pieces = jitter.choice(glyphs[char])
        commands = []
        for piece in pieces:
            coords = [(left + span_x * x, top - span_y * y) for x, y in piece]
            if len(coords) == 1:
                x, y = coords[0]
                coords.append((x + .002, y))
            commands.append("M" + " L".join(f"{x:.4f} {y:.4f}" for x, y in coords))
        d = "".join(commands)
    else:
        axes = cycle(((left, span_x / 100), (top, -span_y / 100)))

        def coordinate(match):
            offset, scale = next(axes)
            return f"{offset + float(match[0]) * scale:.4f}"

        variants = OPERATOR_SHAPES.get("−" if char == "-" else char)
        shape = jitter.choice(variants) if variants else STROKES[char]
        d = re.sub(r"\d+", coordinate, shape)
    return stroke_path(d, width)


def stroke_path(d, width):
    return f'<path d="{d}" fill="none" stroke="{COLOR}" stroke-width="{width:.4f}" stroke-linecap="round" stroke-linejoin="round"/>'


def clearance(box, peers, *, axis, limit, guard=.38):
    """Available extra room on each side of a laid-out shape."""
    cross = 1 - axis
    before = after = limit
    bounds = box.extents
    for other in peers:
        if other is box:
            continue
        occupied = other.extents
        if occupied[cross] >= bounds[cross + 2] or occupied[cross + 2] <= bounds[cross]:
            continue
        low = bounds[axis] - occupied[axis + 2]
        high = occupied[axis] - bounds[axis + 2]
        if low >= 0:
            before = min(before, max(0, low - guard))
        elif high >= 0:
            after = min(after, max(0, high - guard))
        else:
            return 0, 0
    return before, after


def draw_rule(box, peers, root, stroke_mm, jitter):
    from matplotlib.transforms import Bbox

    width = min(stroke_mm * POINTS_PER_MM * .91, box.height, box.width * .13)
    half = width / 2
    center = (box.y0 + box.y1) / 2
    below, above = clearance(box, peers, axis=1, limit=min(1.15, box.height * 1.35))
    within = (box.height - width) / 2
    below, above = below + within, above + within
    direction = 1 if jitter.random() < .67 else -1
    if (above if direction > 0 else below) < .30:
        direction = 1 if above >= below else -1
    room = above if direction > 0 else below
    end_y = center + direction * min(room, jitter.uniform(.22, .57))
    control_y = center + direction * min(room, jitter.uniform(.72, 1.20))
    start_x, end_x = box.x0 + half, box.x1 - half
    prefix = rule_lead(root, start_x, center, half)
    d = f"{prefix} Q{(start_x+end_x)/2:.4f} {control_y:.4f} {end_x:.4f} {end_y:.4f}"
    envelope = Bbox.from_extents(box.x0, min(center, control_y, end_y) - half,
                                 box.x1, max(center, control_y, end_y) + half)
    return stroke_path(d, width), envelope


def rule_lead(root, start_x, center, half):
    if root is None:
        return f"M{start_x:.4f} {center:.4f}"
    left, bottom = root.x0 + half, root.y0 + half
    dx, dy = start_x - left, center - bottom
    return (f"M{left:.4f} {center - .61*dy:.4f} "
            f"Q{left + .13*dx:.4f} {center - .60*dy:.4f} {left + .24*dx:.4f} {center - .53*dy:.4f} "
            f"Q{left + .34*dx:.4f} {center - .68*dy:.4f} {left + .46*dx:.4f} {bottom:.4f} "
            f"L{start_x:.4f} {center:.4f}")


def tapered_rule(box, peers, root, stroke_mm, jitter, extent):
    """Fit a tapered stroke inside the clear area and the existing formula extent."""
    width = min(stroke_mm * POINTS_PER_MM * .91, box.height, box.width * .13)
    half = width / 2
    center = (box.y0 + box.y1) / 2
    below, above = clearance(box, peers, axis=1, limit=min(1.65, .052 * box.width), guard=.39)
    slack = (box.height - width) / 2
    below = max(0, min(below + slack, center - half - extent.y0))
    above = max(0, min(above + slack, extent.y1 - center - half))
    direction = 1 if root is not None or above > below else -1
    if root is None and abs(above - below) < .32:
        direction = jitter.choice((-1, 1))
    room = above if direction > 0 else below

    t = [index / 32 for index in range(33)]
    slope, bow = jitter.uniform(.62, 1.12), jitter.uniform(.44, .70)
    ripple, phase = jitter.uniform(-.09, .09), jitter.uniform(0, pi)
    offsets = [x * slope + sin(pi * x) * bow + sin(2 * pi * x) * ripple for x in t]
    gain = direction * min(1., room / max(offsets))
    centers = [center + gain * y for y in offsets]
    widths = [.96 + .057 * sin(2 * pi * x + phase) - .23 * x**7 for x in t]
    if root is None:
        widths = [w - .15 * (1 - x)**7 for w, x in zip(widths, t)]
    else:
        widths[0] = 1.
    radii = [half * max(.67, min(1., w)) for w in widths]
    start, end = box.x0 + radii[0], box.x1 - radii[-1]
    xs = [start + (end - start) * x for x in t]
    upper = [y + r for y, r in zip(centers, radii)]
    lower = [y - r for y, r in zip(centers, radii)]

    outline = "M" + " L".join(f"{x:.4f} {y:.4f}" for x, y in zip(xs, upper))
    outline += (f" Q{box.x1:.4f} {upper[-1]:.4f} {box.x1:.4f} {centers[-1]:.4f}"
                f" Q{box.x1:.4f} {lower[-1]:.4f} {end:.4f} {lower[-1]:.4f}")
    outline += "".join(f" L{x:.4f} {y:.4f}" for x, y in zip(xs[-2::-1], lower[-2::-1]))
    outline += (f" Q{box.x0:.4f} {lower[0]:.4f} {box.x0:.4f} {centers[0]:.4f}"
                f" Q{box.x0:.4f} {upper[0]:.4f} {start:.4f} {upper[0]:.4f} Z")
    path = f'<path fill="{COLOR}" d="{outline}"/>'
    if root is not None:
        # The round end of the hook overlaps the full-width start of the roof.
        path = stroke_path(rule_lead(root, start, center, half), width) + path
    return path


def copy_random(jitter):
    variant = Random(0)
    variant.setstate(jitter.getstate())
    return variant


def small_numeral_box(char, size, box, jitter):
    if not (char in "0123456789" and size < 10.6 and box.height >= 2.4):
        return box
    from matplotlib.transforms import Bbox

    variant = copy_random(jitter)
    slack = min(.78, box.height * variant.uniform(.065, .153))
    return Bbox.from_bounds(box.x0, box.y0 + variant.uniform(0, slack), box.width, box.height - slack)


def draw_formula(slots, rules, stroke_mm, glyphs, jitter):
    from matplotlib.transforms import Bbox

    boxes = [box for _, _, box in slots] + rules
    roots, joined = {}, set()
    for char, _, root in slots:
        if char != "√":
            continue
        for index, rule in enumerate(rules):
            if (index not in roots and root.x0 < rule.x0
                    and abs(root.x1 - rule.x0) <= 1.10 and abs(root.y1 - rule.y1) <= .72):
                roots[index] = root
                joined.add(id(root))
                break
    strokes, extents = [], list(boxes)
    for char, size, box in slots:
        if id(box) in joined:
            continue
        if char in "−-|":
            axis = 0 if char == "|" else 1
            before, after = clearance(box, boxes, axis=axis, limit=min(.65, size * .043))
            enlarged = box.extents.copy()
            enlarged[axis] -= before
            enlarged[axis + 2] += after
            box = Bbox.from_extents(*enlarged)
            extents.append(box)
        ink_box = small_numeral_box(char, size, box, jitter)
        strokes.append(draw_glyph(char, ink_box, size, stroke_mm, glyphs, jitter))
    tapered = []
    for index, rule in enumerate(rules):
        root = roots.get(index)
        peers = [other for other in boxes if other is not root]
        if rule.width >= 4.25 * POINTS_PER_MM:
            tapered.append((len(strokes), rule, peers, root, copy_random(jitter)))
        stroke, envelope = draw_rule(rule, peers, root, stroke_mm, jitter)
        strokes.append(stroke)
        extents.append(envelope)
    if tapered:
        # Keep the parser-to-render transform and neighboring marks fixed.
        extent = Bbox.union(extents)
        for index, rule, peers, root, variant in tapered:
            strokes[index] = tapered_rule(rule, peers, root, stroke_mm, variant, extent)
    return strokes, extents
