"""Render handwriting contours inside MathText's positioned glyph boxes."""

from functools import lru_cache
from itertools import cycle
from pathlib import Path
from random import Random
import re

from matplotlib.font_manager import FontProperties
from matplotlib.ft2font import FT2Font, LoadFlags
from matplotlib.mathtext import MathTextParser
from matplotlib.path import Path as PlotPath
from matplotlib.transforms import Affine2D, Bbox

from . import matchmath


KALAM = Path(__file__).with_name("data") / "Kalam-Regular.ttf"
MATH_FONT = FontProperties(size=14, math_fontfamily="stix")
COLOR = "#102238"

# These signs need a clear handwritten form or a close fit to a structural rule.
SYMBOL_STROKES = {
    "1": "M 9 25 Q 35 17 66 2 Q 63 40 58 90 M 10 99 Q 48 92 97 97",
    "θ": "M 88 9 C 69 -2 46 7 31 26 C 6 51 2 83 19 95 C 42 111 68 88 85 60 C 99 38 104 16 88 9 M 14 58 Q 51 53 88 57",
    "′": "M 86 4 Q 66 38 12 96",
    "→": "M 1 51 Q 48 55 98 50 M 70 3 Q 83 25 98 50 L 71 97",
    "√": "M 0 59 Q 11 59 23 51 Q 34 65 45 100 L 94 1 L 100 1",
}
FAMILY = re.compile(r"STIX(?:General-(?:Regular|Italic)|Size(?:One|Two|Three|Four|Five)Sym-Regular)")
SVG_COMMANDS = {
    PlotPath.MOVETO: "M",
    PlotPath.LINETO: "L",
    PlotPath.CURVE3: "Q",
    PlotPath.CURVE4: "C",
    PlotPath.CLOSEPOLY: "Z",
}


@lru_cache(maxsize=1)
def sources():
    return MathTextParser("path"), FT2Font(str(KALAM))


def outline(font, size, code):
    font.clear()
    font.set_size(size, 72)
    font.load_char(code, flags=LoadFlags.NO_HINTING)
    return PlotPath(*font.get_path())


def to_svg(path):
    commands = []
    for points, code in path.iter_segments(curves=True, simplify=False):
        command = SVG_COMMANDS[code]
        data = " ".join(f"{value:.4f}" for value in points) if code != PlotPath.CLOSEPOLY else ""
        commands.append(command + data)
    return "".join(commands)


def symbol_path(char, box, size):
    if char == "⋅":
        x, y = (box.x0 + box.x1) / 2, (box.y0 + box.y1) / 2
        return f'<ellipse cx="{x:.4f}" cy="{y:.4f}" rx="{box.width/2:.4f}" ry="{box.height/2:.4f}"/>'
    half = min(size * .034, box.width * .19, box.height * .16)
    axes = cycle(((box.x0 + half, (box.width - 2 * half) / 100),
                  (box.y1 - half, -(box.height - 2 * half) / 100)))

    def coordinate(match):
        offset, scale = next(axes)
        return f"{offset + float(match[0]) * scale:.4f}"

    path = re.sub(r"-?\d+", coordinate, SYMBOL_STROKES[char])
    return f'<path d="{path}" fill="none" stroke="{COLOR}" stroke-width="{half*2:.4f}" stroke-linecap="round" stroke-linejoin="round"/>'


def hand_math_svg(expression, width, height, top, *, pen=None, seed=27):
    parser, hand = sources()
    parsed = parser.parse("$" + expression + "$", dpi=72, prop=MATH_FONT)
    jitter = Random(seed)
    drawings, boxes, slots, unsupported = [], [], [], set()
    for font, size, code, x, y in parsed.glyphs:
        name = font.postscript_name
        char = chr(code)
        present = matchmath.available(char, pen[1]) if pen else (
            char in SYMBOL_STROKES or char == "⋅" or hand.get_char_index(code))
        if not FAMILY.fullmatch(name) or not present:
            unsupported.add(f"{name} U+{code:04X}")
            continue
        target = outline(font, size, code).get_extents().translated(x, y)
        if not target.width > 0 or not target.height > 0:
            unsupported.add(f"{name} U+{code:04X}")
            continue
        boxes.append(target)
        if pen:
            slots.append((char, size, target))
        elif char in SYMBOL_STROKES or char == "⋅":
            drawings.append(symbol_path(char, target, size))
        else:
            original = outline(hand, size, code)
            box = original.get_extents()
            if not box.width > 0 or not box.height > 0:
                unsupported.add(f"{name} U+{code:04X}")
                continue
            transform = (Affine2D().translate(-box.x0, -box.y0)
                         .scale(target.width / box.width, target.height / box.height)
                         .translate(target.x0, target.y0))
            drawings.append(f'<path d="{to_svg(original.transformed(transform))}"/>')
    if unsupported:
        return None, tuple(sorted(unsupported))
    if pen:
        rules = [Bbox.from_bounds(*rect) for rect in parsed.rects]
        drawings, boxes = matchmath.draw_formula(slots, rules, *pen, jitter)
    else:
        for x, y, w, h in parsed.rects:
            boxes.append(Bbox.from_bounds(x, y, w, h))
            drawings.append(f'<rect x="{x:.4f}" y="{y:.4f}" width="{w:.4f}" height="{h:.4f}"/>')
    if not boxes:
        return None, ("No positionable formula glyphs",)
    extent = Bbox.union(boxes)
    sx, sy = width / extent.width, height / extent.height
    placement = f"matrix({sx:.7f} 0 0 {-sy:.7f} {-extent.x0*sx:.7f} {top + extent.y1*sy:.7f})"
    return f'<g fill="{COLOR}" transform="{placement}">{"".join(drawings)}</g>', ()
