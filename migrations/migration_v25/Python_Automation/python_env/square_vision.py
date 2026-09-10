"""Pixel measurements for the explicitly synthetic red-square experiment.

This detector knows colours, not emulator objects or their coordinates.
"""
from pathlib import Path
import hashlib

import cv2
import numpy as np
from PIL import Image


def measure_frame(path):
    source = Path(path)
    rgb = np.asarray(Image.open(source).convert("RGB"), dtype=np.float32)
    r, g, b = rgb[:, :, 0], rgb[:, :, 1], rgb[:, :, 2]
    mask = ((r > 25) & (r > 2.6 * g) & (r > 3 * b)).astype(np.uint8)
    count, _, stats, centres = cv2.connectedComponentsWithStats(mask, 8)
    candidates = []
    for index in range(1, count):
        x, y, width, height, area = map(int, stats[index])
        if area > 100 and .65 < width / height < 1.5 and area / (width * height) > .65:
            candidates.append((area, index, [x, y, width, height]))
    candidates.sort(reverse=True)
    if not candidates or (len(candidates) > 1 and candidates[1][0] > candidates[0][0] * .25):
        raise ValueError("Expected one clearly visible red square; adjust camera/light and retake")
    area, index, box = candidates[0]
    x, y, width, height = box
    if x < 3 or y < 3 or x + width > rgb.shape[1] - 3 or y + height > rgb.shape[0] - 3:
        raise ValueError("Square touches the image edge; move camera before continuing")
    arm_masks = {
        "1": (b > 20) & (b > 3 * r) & (b > 1.4 * g),
        "2": (r > 25) & (r > 1.5 * g) & (r < 2.4 * g) & (g > 2 * b),
    }
    arms = {}
    for arm, pixels in arm_masks.items():
        ys, xs = np.nonzero(pixels)
        if len(xs) > 100:
            arms[arm] = {"left": int(xs.min()), "right": int(xs.max()),
                         "top": int(ys.min()), "bottom": int(ys.max())}
    return {"centre_px": centres[index].tolist(), "box_px": box, "area_px": area,
            "image_size_px": [rgb.shape[1], rgb.shape[0]], "arms": arms,
            "sha256": hashlib.sha256(source.read_bytes()).hexdigest()}
