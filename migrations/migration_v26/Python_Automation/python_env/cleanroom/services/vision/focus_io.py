"""Read image and saved-circle files for focus measurements."""
from __future__ import annotations

import json
from pathlib import Path
import cv2
import numpy as np
from cleanroom.domain.focus_metrics import CircleShape, circle_shape_from_dict

def load_manual_circle(path: str | Path) -> CircleShape:
    """Load a hand-drawn circle from a JSON file using the ``{"roi": {...}}`` schema."""

    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return circle_shape_from_dict(data)


def read_grayscale_image(path: str | Path) -> np.ndarray:
    """Load an image (including camera BMP captures) as a float64 grayscale array."""

    path = Path(path)
    image = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
    if image is None:
        raise ValueError(f"could not read image: {path}")
    return image.astype(np.float64, copy=False)
