"""Create an original synthetic comparison with constant word shapes and changed spacing."""

from argparse import ArgumentParser
from hashlib import sha256 as digest
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
import pymupdf as pdf

import inknote
from inknote.common import sha256, write_json


DPI = 300
SIZE = (960, 520)
WORDS = ("A", "clear", "note.")


def raster(textures, gap, label, path):
    image = Image.new("RGB", SIZE, "white")
    draw = ImageDraw.Draw(image)
    draw.text((34, 40), label, fill="black")
    left, top, boxes = 67, 175, []
    for word in textures:
        image.paste(word.convert("RGB"), (left, top))
        boxes.append([left - 4, top - 4, left + word.width + 4, top + word.height + 4])
        left += word.width + gap
    image.save(path, dpi=(DPI, DPI))
    return dict(text=" ".join(WORDS), line_px=[48, 159, left, 271], words_px=boxes)


def generate(out):
    out.mkdir(parents=True, exist_ok=False)
    run = out / "run"
    run.mkdir()
    font = ImageFont.truetype(str(Path(inknote.__file__).with_name("data") / "Kalam-Regular.ttf"), size=54)
    textures = []
    for word in WORDS:
        x, y, right, bottom = font.getbbox(word)
        glyph = Image.new("L", (right - x, bottom - y), 255)
        ImageDraw.Draw(glyph).text((-x, -y), word, fill=14, font=font)
        textures.append(glyph)
    source = out / "reference.pdf"
    # Build the reference PDF from a synthetic raster with its original print dimensions.
    from tempfile import TemporaryDirectory

    with TemporaryDirectory(dir=out) as scratch, pdf.open() as document:
        png = Path(scratch) / "synthetic-source.png"
        reference = raster(textures, 50, "SYNTHETIC REFERENCE | SPACING TEST", png)
        page = document.new_page(width=SIZE[0] * 72 / DPI, height=SIZE[1] * 72 / DPI)
        page.insert_image(page.rect, filename=str(png))
        document.save(source, deflate=True)
    png = run / "page-001.png"
    generated = raster(textures, 24, "GENERATED PRACTICE | SPACING TEST", png)
    generated["page_sha256"] = sha256(png)

    profile = out / "profile.json"
    sheet = out / "reference-strip.png"
    textures[1].save(sheet)
    write_json(profile, dict(format="inknote-profile/1", scope="synthetic-demo",
                             reference=dict(path=sheet.name, sha256=sha256(sheet),
                                            refs=[dict(id="demo-reference", crop_sha256=sha256(sheet),
                                                       source_sha256=digest(b"separate synthetic reference source").hexdigest())]),
                             pengpt=None))
    manifest = run / "run.json"
    write_json(manifest, dict(format="inknote-run/1", tool_version=inknote.__version__, backend="font",
                              scope="font-only", root_seed=27, dpi=DPI, profile_sha256=sha256(profile),
                              page_size_px=list(SIZE), png=[png.name],
                              pages=[dict(page=1, line_count=1)],
                              lines=[dict(id=1, kind="ink", text=" ".join(WORDS), warning=None)]))
    write_json(out / "review.json", dict(format="inknote-diagnosis-review/1", dpi=DPI, reference_kind="synthetic",
                                         reference_sha256=sha256(source), run_sha256=sha256(manifest),
                                         pairs=[dict(id="spacing", reference_page=1, run_line=1,
                                                     reference=reference, generated=generated)]))


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    generate(parser.parse_args().out)
