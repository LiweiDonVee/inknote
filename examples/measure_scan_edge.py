"""Estimate 300 DPI edge response through the actual isolated scan layer."""

import base64
from io import BytesIO
import json
from math import hypot, radians, tan

import numpy as np
from PIL import Image

from inknote.ink_finish import SCAN_DPI, scan_layer, scan_settings


def main():
    cols, rows = 192, 360
    point = 72 / SCAN_DPI
    width, height = cols * point, rows * point
    slope = tan(radians(5))
    midpoint = cols / 2
    start, end = [(midpoint + y * slope) * point for y in (-rows / 2, rows / 2)]
    shape = f'<path d="M0 0H{start}L{end} {height}H0Z" fill="black"/>'
    area = (0, 0, width, height)
    overlay = scan_layer(shape, area, area, seed=27)
    png = base64.b64decode(overlay.split("data:image/png;base64,", 1)[1].split('"', 1)[0])
    with Image.open(BytesIO(png)) as image:
        alpha = np.asarray(image.getchannel("A"), dtype=np.float64) / 255
    if alpha.shape != (rows, cols):
        raise ValueError("The synthetic target dimensions have changed")

    y, x = np.indices(alpha.shape, dtype=np.float64)
    distance = (x + .5 - midpoint - slope * (y + .5 - rows / 2)) / hypot(1., slope)
    step = .125
    bins = np.arange(-5., 5. + step, step)
    count, _ = np.histogram(distance, bins)
    summed, _ = np.histogram(distance, bins, weights=alpha)
    profile = summed / count
    interior = alpha[distance < -6]
    baseline = interior.mean()
    normalized = profile / baseline
    positions = (bins[:-1] + bins[1:]) / 2
    descending = np.minimum.accumulate(np.clip(normalized, 0, 1))
    x_del = np.interp([.8, .2], descending[::-1], positions[::-1])

    line = -np.diff(profile)
    line *= np.hanning(len(line))
    n_fft = 4096
    mod = np.abs(np.fft.rfft(line, n=n_fft))
    mod /= mod[0]
    frequencies = np.fft.rfftfreq(n_fft, step)
    first = np.flatnonzero(mod <= .5)[0]
    f50 = np.interp(.5, mod[first - 1:first + 1][::-1], frequencies[first - 1:first + 1][::-1])
    settings = scan_settings()
    gray_on_white = np.rint(255 - (255 - settings["ink_gray"]) * interior)
    gray_p10, gray_p90 = np.percentile(gray_on_white, [10, 90])
    print(json.dumps(dict(
        seed=27, target_width_px=cols, target_height_px=rows, target_angle_degrees=5,
        edge_width_20_to_80_px=round(float(x_del[1] - x_del[0]), 4),
        sfr50_cycles_per_px=round(float(f50), 4),
        sfr50_percent_of_nyquist=round(float(f50) * 200, 1),
        interior_gray_p10_p90=[float(gray_p10), float(gray_p90)],
        settings=settings,
    ), indent=2))


if __name__ == "__main__":
    main()
