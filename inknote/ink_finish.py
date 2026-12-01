"""Apply a faint monochrome scan finish to an isolated worksheet ink layer."""

import base64
from io import BytesIO
from math import ceil, floor

import cv2
import numpy as np
from PIL import Image
import resvg_py


SCAN_DPI = 300
SAMPLE_DPI = 600
SCAN_SIGMA = .88
SCAN_TILT_DEGREES = .28
SCAN_FINISHES = ("scan", "scan-contrast")
INK_FINISHES = ("clean", *SCAN_FINISHES)
INK_GRAY = 25
TEXTURE_SIGMA = 4.5
DENSITY_MEAN = .945
DENSITY_STD = .043
DENSITY_FLOOR = .835
EDGE_SPREAD_MEAN = .16
EDGE_SPREAD_STD = .09
EDGE_SPREAD_FLOOR = .025
EDGE_SPREAD_CAP = .34
EDGE_NEIGHBORS = np.array([[0, 1, 0], [1, 1, 1], [0, 1, 0]], dtype=np.uint8)
CONTRAST_NEIGHBORS = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))


def scan_settings(finish="scan"):
    if finish not in SCAN_FINISHES:
        raise ValueError("Use a scan finish")
    settings = dict(raster_dpi=SCAN_DPI, sample_dpi=SAMPLE_DPI, gaussian_sigma_sample_px=SCAN_SIGMA,
                    maximum_rotation_degrees=SCAN_TILT_DEGREES, ink_gray=INK_GRAY,
                    texture_sigma_sample_px=TEXTURE_SIGMA, opacity_mean=DENSITY_MEAN,
                    opacity_std=DENSITY_STD, opacity_floor=DENSITY_FLOOR,
                    edge_spread_radius_sample_px=1, edge_spread_mean=EDGE_SPREAD_MEAN,
                    edge_spread_std=EDGE_SPREAD_STD, edge_spread_floor=EDGE_SPREAD_FLOOR,
                    edge_spread_cap=EDGE_SPREAD_CAP)
    if finish == "scan-contrast":
        settings.update(ink_gray=0, texture_sigma_sample_px=5.5, edge_spread_radius_sample_px=2,
                        edge_spread_mean=.55, edge_spread_std=.33, edge_spread_floor=.06,
                        edge_spread_cap=.94, output_opacity_gain=1.16)
    return settings


def deposit_ink(alpha, texture, finish="scan"):
    """Let denser ink spread fractionally into immediate paper neighbors."""
    settings = scan_settings(finish)
    amount = np.clip(settings["edge_spread_mean"] + settings["edge_spread_std"] * texture,
                     settings["edge_spread_floor"], settings["edge_spread_cap"])
    neighbors = CONTRAST_NEIGHBORS if finish == "scan-contrast" else EDGE_NEIGHBORS
    spread = cv2.dilate(alpha, neighbors)
    spread -= alpha
    spread *= amount
    spread += alpha
    return spread


def scan_opacity(alpha, seed, finish="scan"):
    """Vary the ink deposit before softening and sampling its grayscale edges."""
    settings = scan_settings(finish)
    rng = np.random.default_rng(seed)
    texture = cv2.GaussianBlur(rng.standard_normal(alpha.shape, dtype=np.float32), (0, 0),
                              settings["texture_sigma_sample_px"])
    texture /= max(float(texture.std()), 1e-6)
    ink = deposit_ink(alpha, texture, finish)
    texture *= DENSITY_STD
    texture += DENSITY_MEAN
    np.clip(texture, DENSITY_FLOOR, 1., out=texture)
    texture *= ink
    softened = cv2.GaussianBlur(texture, (7, 7), SCAN_SIGMA)
    rows, cols = alpha.shape
    opacity = cv2.resize(softened, (cols // 2, rows // 2), interpolation=cv2.INTER_AREA)
    if finish == "scan-contrast":
        np.minimum(opacity * settings["output_opacity_gain"], 1., out=opacity)
    return opacity


def scan_layer(body, bounds, page_box, seed, finish="scan"):
    """Return a transparent cropped raster SVG fragment in page coordinates."""
    scale = SCAN_DPI / 72
    x0, y0, x1, y1 = bounds
    px, py, qx, qy = page_box
    # The worksheet reserves two points around each row. A one-point halo
    # contains the ink spread, Gaussian, and two-to-one resampling footprint.
    left = max(floor(px * scale), floor((x0 - 1) * scale))
    top = max(floor(py * scale), floor((y0 - 1) * scale))
    right = min(ceil(qx * scale), ceil((x1 + 1) * scale))
    bottom = min(ceil(qy * scale), ceil((y1 + 1) * scale))
    cols, rows = right - left, bottom - top
    x, y, w, h = left / scale, top / scale, cols / scale, rows / scale
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
           f'width="{cols * 2}" height="{rows * 2}" viewBox="{x:.7f} {y:.7f} {w:.7f} {h:.7f}">{body}</svg>')
    png = resvg_py.svg_to_bytes(svg_string=svg, dpi=96)
    with Image.open(BytesIO(png)) as image:
        alpha = np.asarray(image.convert("RGBA").getchannel("A"), dtype=np.float32) / 255
    opacity = scan_opacity(alpha, seed, finish)
    gray = scan_settings(finish)["ink_gray"]
    raster = Image.new("RGBA", (cols, rows), (gray, gray, gray, 255))
    raster.putalpha(Image.fromarray(np.rint(opacity * 255).astype(np.uint8)))
    with BytesIO() as stream:
        raster.save(stream, format="PNG")
        encoded = base64.b64encode(stream.getvalue()).decode("ascii")
    return (f'<image x="{x:.7f}" y="{y:.7f}" width="{w:.7f}" height="{h:.7f}" '
            f'preserveAspectRatio="none" xlink:href="data:image/png;base64,{encoded}"/>')
