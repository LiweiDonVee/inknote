from dataclasses import dataclass
import base64
from io import BytesIO
from pathlib import Path
from random import Random
import platform
import re
import subprocess
import sys
from time import perf_counter
from xml.sax.saxutils import escape

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps
import pymupdf as pdf
import resvg_py

from . import __version__
from .common import ENGLISH, instance_seed, normalize_text, offline_env, read_json, sha256, within, write_json
from .matchmath import load_glyphs, pen_stroke_mm
from .pen_adapter import HAND_HASH, PEN_REV, pen_modules
from .printmask import MASK_METHOD
from .references import PROFILE


A4 = (210, 297)
MARGIN = 17
MAX_WIDTH = A4[0] - 2 * MARGIN
SVG_NS = "http://www.w3.org/2000/svg"


@dataclass
class Line:
    source: str
    width: float
    top: float
    bottom: float
    svg: str
    seconds: float = 0.0
    kind: str = "ink"
    warning: str | None = None
    math_style: str | None = None
    math_fallback: tuple[str, ...] = ()
    curved: tuple["Line", float] | None = None


def number(value):
    return f"{value:.3f}"


def svg_root(body, width, height, *, paper=False, transparent=False):
    unit = "mm" if paper else ""
    background = '' if transparent else '<rect width="100%" height="100%" fill="white"/>'
    return (f'<svg xmlns="{SVG_NS}" xmlns:xlink="http://www.w3.org/1999/xlink" width="{number(width)}{unit}" '
            f'height="{number(height)}{unit}" viewBox="0 0 {number(width)} {number(height)}">'
            f'{background}{body}</svg>')


def translate(body, x, y):
    return f'<g transform="translate({number(x)} {number(y)})">{body}</g>'


def svg_text(text, x, y, size, *, color="#263445", anchor="start"):
    return (f'<text x="{number(x)}" y="{number(y)}" font-size="{size}" font-family="Arial,sans-serif" '
            f'text-anchor="{anchor}" fill="{color}">{escape(text)}</text>')


def render_png(svg, out, width, height, dpi=300):
    factor = dpi / 25.4
    with Image.open(BytesIO(resvg_py.svg_to_bytes(svg_string=svg, dpi=96, width=round(width * factor),
                                                  height=round(height * factor)))) as im:
        white = Image.new("RGBA", im.size, "white")
        white.alpha_composite(im.convert("RGBA"))
        white.convert("RGB").save(out, dpi=(dpi, dpi))


def embedded_png(image, width, height, top):
    f = BytesIO()
    image.save(f, format="PNG")
    encoded = base64.b64encode(f.getvalue()).decode("ascii")
    return (f'<image x="0" y="{number(top)}" width="{number(width)}" height="{number(height)}" '
            f'preserveAspectRatio="none" xlink:href="data:image/png;base64,{encoded}"/>')


def note_sections(text):
    sections = []
    for n, raw in enumerate(text.split("\n"), 1):
        s = raw.strip(" \t")
        if not s:
            sections.append(("space", ""))
        elif s.startswith("$$") and s.endswith("$$") and len(s) > 4:
            sections.append(("math", s[2:-2].strip()))
        else:
            unsupported = sorted(set(s) - set(ENGLISH) - {"\t"})
            if unsupported:
                pretty = ", ".join(f"{repr(c)} U+{ord(c):04X}" for c in unsupported)
                raise ValueError(f"Unvalidated prose character(s) on input line {n}: {pretty}. Put a formula on a $$...$$ line.")
            sections.append(("ink", normalize_text(s)))
    if not any(kind != "space" for kind, _ in sections):
        raise ValueError("Input has no text or formula")
    return sections


def wrap(items, maximum, width_of, gap=0):
    row, width = [], 0.0
    for item in items:
        actual = width_of(item)
        if actual > maximum:
            raise ValueError("A single word exceeds the printable width")
        if row and width + actual + gap > maximum:
            yield row
            row, width = [], 0.0
        width += actual + (gap if row else 0)
        row.append(item)
    if row:
        yield row


def math_line(expression, *, show_label=True, style="typeset", pen=None, seed=27):
    # Use MathText's local TeX subset. No OCR, language model or external TeX subprocess is involved.
    from matplotlib import rc_context
    from matplotlib.font_manager import FontProperties
    from matplotlib.mathtext import math_to_image

    t = perf_counter()
    stream = BytesIO()
    if "$" in expression or not expression:
        raise ValueError("Empty or nested formula delimiters")
    with rc_context({"savefig.transparent": not show_label}):
        math_to_image(f"${expression}$", stream, prop=FontProperties(size=14, math_fontfamily="stix"),
                      dpi=600, format="png", color="#172231")
    stream.seek(0)
    with Image.open(stream) as image:
        im = image.convert("RGBA")
    white = Image.new("RGBA", im.size, "white")
    white.alpha_composite(im)
    gray = np.asarray(white.convert("L"))
    ys, xs = np.nonzero(gray < 234)
    if not len(xs):
        raise ValueError("Empty typeset formula")
    bounds = (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)
    im = white.crop(bounds).convert("RGB") if show_label else im.crop(bounds)
    w, h = [v * 25.4 / 600 for v in im.size]
    top = -h + .7
    fallback = ()
    rendered_style = "typeset"
    expression_svg = None
    if style in {"handwritten", "matched"}:
        from .handmath import hand_math_svg

        pen = (pen or (.33, {})) if style == "matched" else None
        expression_svg, fallback = hand_math_svg(expression, w, h, top, pen=pen, seed=seed)
        if expression_svg is not None:
            rendered_style = style
    if expression_svg is None:
        expression_svg = embedded_png(im, w, h, top)
    if not show_label and not fallback:
        return Line(expression, w, top, .7, expression_svg, perf_counter() - t, kind="math", math_style=rendered_style)
    label_text = "TYPESET" if fallback else ("HAND MATH" if rendered_style != "typeset" else "MATH")
    label_width = 17 if label_text == "MATH" else 23
    if show_label and w + label_width + 1 > MAX_WIDTH:
        raise ValueError("Formula exceeds the printable width")
    label = svg_text(label_text, w + 4, -.2, 2.3, color="#57697c")
    return Line(expression, w + label_width, min(top, -2.1) if fallback else top, .7, expression_svg + label,
                perf_counter() - t, kind="math", math_style=rendered_style, math_fallback=fallback)


def ink_paths(pen, words, scale, gap, stroke_mm, *, shift=None):
    x = 0.
    all_y = []
    pieces = []
    for word in words:
        units = word[:, :2] * scale
        units[:, 0] += x - units[:, 0].min()
        if shift is not None:
            units[:, 1] += shift(units[:, 0])
        all_y.extend(units[:, 1])
        for a, b in pen.strokes(word):
            xy = units[a:b]
            if len(xy) == 1:
                xy = np.r_[xy, xy + .01]
            if len(xy):
                points = " L".join(f"{number(u)} {number(v)}" for u, v in xy)
                pieces.append(f'<path d="M{points}"/>')
        x = float(units[:, 0].max()) + gap
    if not pieces:
        raise ValueError("PenGPT returned no strokes")
    top, bottom = float(min(all_y)) - stroke_mm, float(max(all_y)) + stroke_mm
    svg = (f'<g fill="none" stroke="#102238" stroke-width="{number(stroke_mm)}" '
           'stroke-linecap="round" stroke-linejoin="round">' + "".join(pieces) + "</g>")
    return x - gap + stroke_mm, top, bottom, svg


def baseline_curve(width, ink_scale, seed):
    """Create a smooth, seeded vertical drift in the existing ink coordinates."""
    rng = Random(instance_seed(seed, "baseline-curve"))
    width_mm = width * ink_scale
    rate = 2 * np.pi * width_mm / rng.uniform(97., 162.)
    phase, detail = rng.uniform(-np.pi, np.pi), rng.uniform(-np.pi, np.pi)

    def wave(t):
        return np.sin(rate * t + phase) + .31 * np.sin(1.71 * rate * t + detail)

    first, last = wave(0.), wave(1.)

    def residual(t):
        return wave(t) - (first + t * (last - first))

    height_mm = rng.uniform(.68, 1.42) * min(1., (width_mm / 82.) ** 1.4)
    span = float(np.ptp(residual(np.linspace(0, 1., 65))))
    gain = height_mm / (max(span, 1e-6) * ink_scale)
    return lambda x: residual(np.clip(x / width, 0, 1)) * gain, height_mm


class PenRenderer:
    calibration_text = "minimum velvet quick pencil"

    def __init__(self, cache, pp, profile, geometry):
        weight = cache / "pengpt" / "data" / "hand.npz"
        if sha256(weight) != HAND_HASH:
            raise ValueError("PenGPT weights have changed")
        self.pen = pen_modules(cache)
        self.model = self.pen.Pen(str(weight))
        vpath = within(pp, profile["path"])
        if sha256(vpath) != profile["sha256"]:
            raise ValueError("PenGPT profile has changed")
        vec = np.load(vpath, allow_pickle=False)
        if vec.shape != (self.model.w["writer_emb.weight"].shape[1] + 1,) or not np.isfinite(vec).all():
            raise ValueError("Invalid PenGPT profile shape or values")
        self.style, self.temperature = vec[:-1], float(vec[-1])
        sample = self.model.write(self.calibration_text, self.style, 0.0, 5, 0)
        sizes = [np.ptp(x[:, 1]) for x in sample if len(x)]
        self.scale = geometry["ink_height_mm"] / max(.1, float(np.median(sizes)) if sizes else .22)
        self.gap = geometry["gap_mm"]
        self.stroke = pen_stroke_mm(geometry)
        spans = [float(np.ptp(points[:, 0])) / len(word) for word, points in zip(self.calibration_text.split(), sample)
                 if len(points)]
        self.char_width = max(.2, float(np.median(spans)) * self.scale * 1.10) if spans else self.scale * .08

    def sample(self, text, seed):
        words = text.split()
        if any(len(word.encode()) > self.model.max_text_length for word in words):
            raise ValueError(f"A word exceeds the PenGPT text limit of {self.model.max_text_length} bytes")
        start = perf_counter()
        drawn = self.model.write(text, self.style, self.temperature, 5, seed)
        elapsed = perf_counter() - start
        if len(drawn) != len(words) or any(not len(word) or not np.any(word[:, 2] == 1) for word in drawn):
            raise ValueError("PenGPT omitted a whole word or returned an empty stroke sequence")
        return list(zip(words, drawn)), elapsed

    def lines(self, text, seed):
        pairs, elapsed = self.sample(text, seed)
        lines = []
        for row in wrap(pairs, MAX_WIDTH - self.stroke, lambda entry: float(np.ptp(entry[1][:, 0])) * self.scale, self.gap):
            w, y0, y1, svg = ink_paths(self.pen, [z[1] for z in row], self.scale, self.gap, self.stroke)
            lines.append(Line(" ".join(x[0] for x in row), w, y0, y1, svg, elapsed * len(row) / len(pairs)))
        return lines

    def independent_rows(self, text, seed, width, *, curve_scale=None):
        """Choose word boundaries before sampling. Each emitted row gets its own seed."""
        remaining = text.split()
        index = 0
        while remaining:
            end, estimate, elapsed = 1, len(remaining[0]) * self.char_width, 0.0
            for word in remaining[1:]:
                next_width = estimate + self.gap + len(word) * self.char_width
                if next_width > width:
                    break
                end += 1
                estimate = next_width
            row_seed = instance_seed(seed, f"row:{index}")
            while True:
                phrase = " ".join(remaining[:end])
                pairs, seconds = self.sample(phrase, row_seed)
                elapsed += seconds
                w, y0, y1, svg = ink_paths(self.pen, [points for _, points in pairs], self.scale, self.gap, self.stroke)
                if w + self.stroke <= width:
                    break
                if end == 1:
                    raise ValueError(f"Word {phrase!r} exceeds the available row width")
                end = max(1, min(end - 1, int(end * width / (w + self.stroke))))
            line = Line(phrase, w, y0, y1, svg, elapsed)
            if curve_scale is not None:
                shift, height_mm = baseline_curve(w, curve_scale, row_seed)
                w, y0, y1, svg = ink_paths(self.pen, [points for _, points in pairs], self.scale, self.gap,
                                          self.stroke, shift=shift)
                line.curved = Line(phrase, w, y0, y1, svg, elapsed), height_mm
            yield row_seed, line
            remaining = remaining[end:]
            index += 1


def load_profile(profile_path):
    profile = read_json(profile_path)
    if profile.get("format") != PROFILE:
        raise ValueError("Unrecognised profile")
    if (profile.get("scope", "").startswith("personal")
            and profile["reference"].get("print_screen", {}).get("method") != MASK_METHOD):
        raise ValueError("Personal reference predates the revised print mask. Prepare a new reference from the corrected audit.")
    return profile


def math_pen(style, glyph_file, profile_path, geometry):
    if style == "matched":
        return pen_stroke_mm(geometry), load_glyphs(glyph_file, profile_path)
    if glyph_file is not None:
        raise ValueError("A math glyph file requires --math-style matched")
    return None


class FontRenderer:
    def __init__(self, font, geometry):
        from fontTools.ttLib import TTFont

        self.font = ImageFont.truetype(str(font), 120)
        with TTFont(font) as ttf:
            self.available = ttf.getBestCmap()
        bounds = [self.font.getbbox(text, anchor="ls") for text in ("minimum", "velvet", "quick", "pencil")]
        self.scale = geometry["ink_height_mm"] / np.median([y1 - y0 for _, y0, _, y1 in bounds])

    def lines(self, text, seed):
        if any(ord(c) not in self.available for c in text):
            raise ValueError("Generic handwriting font is missing an input glyph")
        start = perf_counter()
        lines = []
        for row in wrap(text.split(), MAX_WIDTH - 1, lambda x: self.font.getlength(x) * self.scale,
                        self.font.getlength(" ") * self.scale):
            phrase = " ".join(row)
            x, y, r, b = self.font.getbbox(phrase, anchor="ls")
            w, h = r - x, b - y
            im = Image.new("L", (w + 4, h + 4), 255)
            ImageDraw.Draw(im).text((2 - x, 2 - y), phrase, anchor="ls", font=self.font, fill=21)
            spacing_y = (y - 2) * self.scale
            scale_w, scale_h = im.width * self.scale, im.height * self.scale
            lines.append(Line(phrase, scale_w, spacing_y, spacing_y + scale_h,
                              embedded_png(im, scale_w, scale_h, spacing_y)))
        sec = perf_counter() - start
        for row in lines:
            row.seconds = sec / len(lines)
        return lines


def worker_jobs(sections, geom, seed):
    jobs, parts = [], {}
    nominal_width = geom["ink_height_mm"] * .56
    for index, (kind, text) in enumerate(sections):
        if kind != "ink":
            continue
        row_limit = min(MAX_WIDTH * .88 / nominal_width, 66)
        for words in wrap(text.split(), row_limit, len, 1):
            phrase = " ".join(words)
            n = len(jobs) + 1
            case_seed = instance_seed(seed, f"section:{index}") if index not in parts else instance_seed(seed, f"section:{index}:{n}")
            jobs.append(dict(id=n, text=phrase, seed=case_seed))
            parts.setdefault(index, []).append(n)
    return jobs, parts


def raster_line(job, outcome, worker, geometry):
    if not outcome.get("eog") or not outcome.get("path"):
        return failed(job["text"], "Eruku missed EOG or failed", outcome.get("seconds", 0))
    path = worker / outcome["path"]
    with Image.open(path) as raw:
        source = np.asarray(raw.convert("L"))
    ys, xs = np.nonzero(source < 165)
    if len(xs) < 6:
        return failed(job["text"], "Eruku returned a blank line", outcome["seconds"])
    y, b, x, r = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    if r <= x or b <= y:
        return failed(job["text"], "Eruku ink bounding box is empty", outcome["seconds"])
    cropped = source[y:b, x:r]
    lower = np.max(np.where(cropped < 165, np.arange(b - y)[:, None], -1), 0)
    baseline = float(np.quantile(lower[lower >= 0], .73))
    # Eruku models a 64 px reference strip. Convert back with the measured strip scale at fit time.
    v = geometry["ink_height_mm"] * geometry["reference_height_px"] / (64 * geometry["reference_ink_height_px"])
    w, h = (r - x) * v, (b - y) * v
    if w > MAX_WIDTH:
        return failed(job["text"], "Eruku output exceeded the row width; shorten the source line", outcome["seconds"])
    top = -baseline * v
    return Line(job["text"], w, top, top + h, embedded_png(Image.fromarray(cropped), w, h, top), outcome["seconds"])


def failed(text, reason, sec=0):
    return Line(text, 143., -4., 2., svg_text("[GENERATION FAILED - SEE SOURCE AND RUN LOG]", .3, 0, 3, color="#a12a27"),
                seconds=sec, warning=reason)


def page_svg(rows, index, count, scope):
    names = {"personal-reviewed": "PERSONAL STYLE | REVIEWED REFERENCES", "public-nist": "PUBLIC NIST REFERENCE",
             "personal-image-only-pending-review": "PERSONAL IMAGE REFERENCE | REVIEW PENDING",
             "font-only": "GENERIC HANDWRITING FONT"}
    body = [svg_text("GENERATED HANDWRITING  /  PERSONAL NOTES", MARGIN, 13, 3.25),
            svg_text(names[scope], MARGIN, 18.1, 2.4, color="#566981"),
            f'<path d="M{MARGIN} 21 H{A4[0] - MARGIN}" stroke="#b4c0ce" stroke-width=".25"/>']
    for y, row in rows:
        body.append(translate(row.svg, MARGIN + .35, y))
    body.extend([f'<path d="M{MARGIN} 280 H{A4[0] - MARGIN}" stroke="#d9e0e8" stroke-width=".22"/>',
                 svg_text(f"{index} / {count}", A4[0] - MARGIN, 285, 2.7, color="#566981", anchor="end")])
    return svg_root("".join(body), *A4, paper=True)


def paginate(lines, pitch):
    pages, rows = [], []
    y = 25.
    for row in lines:
        if row is None:
            if rows:
                y += pitch * .55
            continue
        ascent, height = max(0, -row.top), row.bottom - row.top
        if y + height > 272 and rows:
            pages.append(rows)
            rows, y = [], 25.
        y += ascent
        rows.append((y, row))
        y += max(pitch - ascent, row.bottom + 1.7)
    if rows:
        pages.append(rows)
    return pages


def print_pdf(svg_pages, path):
    mm = 72 / 25.4
    with pdf.open() as document:
        for svg in svg_pages:
            with pdf.open(stream=svg.encode("utf-8"), filetype="svg") as source:
                with pdf.open(stream=source.convert_to_pdf(), filetype="pdf") as converted:
                    page = document.new_page(width=A4[0] * mm, height=A4[1] * mm)
                    page.show_pdf_page(page.rect, converted, 0, keep_proportion=False)
        document.set_metadata(dict(title="Generated handwriting | Personal notes", subject="Generated material for personal use",
                                   producer=f"Inknote / PyMuPDF {pdf.VersionBind}"))
        document.save(str(path), deflate=True, garbage=3)


def render(profile_path, text_path, cache, out, *, method, seed, dpi, font=None, eruku_python=None, device="cuda", cfg=1.,
           continue_failures=False, math_style="typeset", math_glyphs=None):
    start = perf_counter()
    text = text_path.read_text(encoding="utf-8-sig")
    sections = note_sections(text)
    profile = load_profile(profile_path)
    geom, root = profile["reference"]["geometry"], profile_path.parent
    pen = math_pen(math_style, math_glyphs, profile_path, geom)
    out.mkdir(parents=True, exist_ok=True)
    if (out / "run.json").exists():
        raise ValueError("Use a new output directory so a completed run stays reproducible")
    (out / "source.txt").write_text(text, encoding="utf-8", newline="\n")
    (out / "lines").mkdir(exist_ok=True)
    metadata = {}
    if method == "pengpt":
        if not profile.get("pengpt"):
            raise ValueError("A PenGPT render needs a fitted human-reviewed profile")
        engine = PenRenderer(cache, root, profile["pengpt"], geom)
        metadata = dict(revision=PEN_REV, model_sha256=HAND_HASH, temperature=engine.temperature, top_k=5)
    elif method == "font":
        if not font or not font.is_file():
            raise ValueError("Choose a local handwriting font with --font")
        engine = FontRenderer(font, geom)
        metadata = dict(font=font.name, font_sha256=sha256(font))
    elif method == "eruku":
        if not eruku_python or not eruku_python.is_file():
            raise ValueError("Set --eruku-python to the isolated Eruku environment")
        worker = out / "eruku-raw"
        worker.mkdir(exist_ok=True)
        jobs, parts = worker_jobs(sections, geom, seed)
        request = dict(reference=str(within(root, profile["reference"]["path"])), reference_sha256=profile["reference"]["sha256"],
                       reference_transcription=profile["reference"].get("reference_transcription", ""),
                       device=device, cfg=cfg, jobs=jobs)
        write_json(worker / "request.json", request)
        if jobs:
            entry = Path(__file__).resolve().with_name("_eruku_entry.py")
            subprocess.run([str(eruku_python.resolve()), "-I", "-X", "utf8", str(entry), "--cache", str(cache.resolve()),
                            "--out", str(worker.resolve()), "--request", str((worker / "request.json").resolve())],
                           env=offline_env(), stdout=sys.stderr, check=False)
            if not (worker / "worker.json").exists():
                raise RuntimeError("Eruku worker could not load or run. Inspect the worker output.")
            metadata = read_json(worker / "worker.json")
            outcomes = {r["id"]: r for r in metadata.pop("rows")}
            job_map = {j["id"]: j for j in jobs}
        else:
            outcomes, job_map = {}, {}
    else:
        raise ValueError(f"Unknown renderer: {method}")

    lines, line_meta = [], []
    for index, (kind, content) in enumerate(sections):
        row_seed = instance_seed(seed, f"section:{index}")
        if kind == "space":
            lines.append(None)
            continue
        if kind == "math":
            generated = [math_line(content, style=math_style, pen=pen, seed=row_seed)]
        elif method == "eruku":
            generated = [raster_line(job_map[i], outcomes[i], worker, geom) for i in parts[index]]
        else:
            try:
                generated = engine.lines(content, row_seed)
            except ValueError as exc:
                if not continue_failures:
                    raise
                generated = [failed(content, str(exc))]
        for line_index, line in enumerate(generated, 1):
            if line.warning and not continue_failures:
                raise ValueError(f"Section {index + 1}: {line.warning}")
            i = len(line_meta) + 1
            img_name = f"lines/line-{i:03}.png"
            thumb = svg_root(translate(line.svg, 2.0, 1.8 - line.top), max(15, line.width + 4), line.bottom - line.top + 3.6)
            render_png(thumb, out / img_name, max(15, line.width + 4), line.bottom - line.top + 3.6, max(300, dpi))
            line_seed = job_map[parts[index][line_index - 1]]["seed"] if method == "eruku" and kind == "ink" else row_seed
            line_meta.append(dict(id=i, section=index, segment=line_index, kind=kind, text=line.source, seed=line_seed,
                                  image=img_name, warning=line.warning, seconds=line.seconds, width_mm=line.width,
                                  height_mm=line.bottom - line.top))
            if kind == "math":
                line_meta[-1].update(math_style=line.math_style, math_fallback=line.math_fallback)
            lines.append(line)
    pages = paginate(lines, geom["line_pitch_mm"])
    scope = "font-only" if method == "font" else profile["scope"]
    pngs, svgs, document, page_stats = [], [], [], []
    for i, page in enumerate(pages, 1):
        tick = perf_counter()
        svg = page_svg(page, i, len(pages), scope)
        document.append(svg)
        image_name, svg_name = f"page-{i:03}.png", f"page-{i:03}.svg"
        render_png(svg, out / image_name, *A4, dpi)
        pngs.append(image_name)
        if method == "pengpt":
            (out / svg_name).write_text(svg, encoding="utf-8")
            svgs.append(svg_name)
        page_stats.append(dict(page=i, line_count=len(page), generation_seconds=sum(line.seconds for _, line in page),
                               png_layout_seconds=perf_counter() - tick))
    tick = perf_counter()
    print_pdf(document, out / "preview.pdf")
    result = dict(format="inknote-run/1", tool_version=__version__, backend=method, scope=scope, profile_sha256=sha256(profile_path),
                  reference_sha256=profile["reference"].get("sha256"), reference_ids=[x["id"] for x in profile["reference"].get("refs", [])],
                  input_sha256=sha256(text_path), source="source.txt", root_seed=seed, seed_protocol="SHA256(seed:section:index) LE32",
                  dpi=dpi, page_size_mm=A4, page_size_px=[round(v * dpi / 25.4) for v in A4], png=pngs, svg=svgs, pdf="preview.pdf",
                  renderer=metadata, geometry=geom, lines=line_meta, pages=page_stats, pdf_seconds=perf_counter() - tick,
                  elapsed_seconds=perf_counter() - start, math="Matplotlib MathText/STIX, TeX subset, no neural model",
                  math_style=math_style, math_glyphs_sha256=sha256(math_glyphs) if math_glyphs else None,
                  hardware=dict(platform=platform.platform(), cpu=platform.processor(), python=sys.version.split()[0]))
    write_json(out / "run.json", result)
    return result
