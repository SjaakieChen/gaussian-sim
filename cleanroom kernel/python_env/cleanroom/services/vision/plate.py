"""Path-based plate review adapter over pure pixel recognition."""
from __future__ import annotations

from pathlib import Path
import numpy as np
from PIL import Image
from cleanroom.domain.plate_vision import *

def image_pixels(image_path):
    with Image.open(Path(image_path)) as image:
        image.load()
        if min(image.size) < 16:
            raise ValueError("Image is too small for corner review")
        return np.asarray(image.convert("RGB"))


def detect_plate_corner(image_path, *, expected_corner="top_left", outline=None):
    return detect_plate_corner_pixels(image_pixels(image_path), expected_corner=expected_corner, outline=outline)
