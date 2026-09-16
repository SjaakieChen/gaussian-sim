"""Read and identify the actual image used by the square demonstration."""
from __future__ import annotations

import hashlib
from pathlib import Path
import numpy as np
from PIL import Image
from cleanroom.domain.square_vision import measure_pixels


def measure_frame(path):
    source = Path(path)
    rgb = np.asarray(Image.open(source).convert("RGB"), dtype=np.float32)
    result = measure_pixels(rgb)
    result["sha256"] = hashlib.sha256(source.read_bytes()).hexdigest()
    return result
