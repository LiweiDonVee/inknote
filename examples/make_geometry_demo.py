"""Make an original synthetic reference and reviewed geometry boxes."""

from argparse import ArgumentParser
from io import BytesIO
from pathlib import Path

import pymupdf as pdf
from PIL import Image, ImageDraw

from inknote.common import sha256, write_json


DPI = 300
SIZE = (1000, 620)


def generate(out):
    out.mkdir(parents=True, exist_ok=False)
    page_path = out / "synthetic.pdf"
    im = Image.new("L", SIZE, 255)
    draw = ImageDraw.Draw(im)
    regions = []
    for line_no, top in enumerate((170, 291), start=1):
        line = f"r{line_no}"
        start = 144 + (line_no - 1) * 14
        for index, dx in enumerate((0, 30, 95, 125), start=1):
            x = start + dx
            draw.line([(x, top + 24), (x + 4, top + 5), (x + 12, top + 1),
                       (x + 19, top + 9), (x + 20, top + 24)], fill=14, width=5, joint="curve")
            regions.append(dict(id=f"{line}-{index}", page=1, kind="glyph", category="synthetic_body",
                                group=f"{line}-word{(index + 1) // 2}", bbox_px=[x - 4, top - 4, x + 25, top + 29]))
        for word_no, dx in enumerate((0, 95), start=1):
            regions.append(dict(id=f"{line}-word{word_no}", page=1, kind="word",
                                group=line, bbox_px=[start + dx - 5, top - 5, start + dx + 56, top + 30]))
        regions.append(dict(id=line, page=1, kind="line", group="sample-paragraph",
                            bbox_px=[start - 6, top - 6, start + 152, top + 31]))
    with BytesIO() as stream, pdf.open() as document:
        im.save(stream, format="PNG")
        page = document.new_page(width=SIZE[0] * 72 / DPI, height=SIZE[1] * 72 / DPI)
        page.insert_image(page.rect, stream=stream.getvalue(), keep_proportion=False)
        page.insert_text((18, 17), "SYNTHETIC GEOMETRY FIXTURE", fontsize=10)
        document.set_metadata({"title": "Synthetic Inknote geometry fixture", "producer": f"Inknote / PyMuPDF {pdf.VersionBind}"})
        document.save(page_path, deflate=True)
    write_json(out / "regions.json", dict(format="inknote-geometry/1", dpi=DPI,
                                          source_sha256=sha256(page_path), regions=regions))


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    generate(parser.parse_args().out)
