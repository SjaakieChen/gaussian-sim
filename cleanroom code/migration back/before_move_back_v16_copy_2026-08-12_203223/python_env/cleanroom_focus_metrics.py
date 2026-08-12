"""Focus-quality scoring for a hand-fit circle, over an annulus mask.

Trimmed, self-contained port of the scoring primitives from
``autofocus lab/focus_metrics.py`` (built and validated against real camera
captures earlier in this project) for use inside ``python_env`` on the real
machine. Copied rather than imported across the repo root because only
``python_env`` is on the machine's configured TMPython working directory --
see COMMON_MISTAKES.md item #6 ("do not invent a package prefix unless that
importable package actually exists below the configured working directory").

Given a grayscale image and a circle (center + radius), only pixels in a
thin ring straddling the circle's boundary are scored, using two classic
no-reference sharpness metrics:

* variance of Laplacian -- cheap, standard, sensitive to high-frequency edge
  content. Flat/blurry crops have low variance; crisp edges push it up.
* Tenengrad -- mean squared Sobel gradient magnitude. Tends to be more
  robust to sensor noise than the Laplacian because it works on first
  derivatives rather than second derivatives.

Restricting the score to the ring (rather than a plain bounding box) keeps
the flat ball interior, flat background, and any textured background well
outside the ring from diluting or inflating the metric.

Neither metric means anything in isolation -- they are only meaningful when
comparing multiple images of the *same* scene through the *same* ROI, which
is exactly the hill-climb autofocus use case: same ball, same framing, same
exposure, different focus (Camera_Y).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

# Ring half-width (px) sampled either side of a hand-fit circle's radius.
DEFAULT_ANNULUS_HALF_WIDTH_PX = 45.0


@dataclass(frozen=True)
class CircleShape:
    """A circle in full-resolution pixel coordinates: center + radius."""

    center_x: float
    center_y: float
    radius: float

    @property
    def bbox(self) -> tuple[float, float, float, float]:
        return (
            self.center_x - self.radius,
            self.center_y - self.radius,
            self.center_x + self.radius,
            self.center_y + self.radius,
        )


@dataclass(frozen=True)
class FocusScore:
    """Focus-quality metrics computed over the annulus ring of one image."""

    label: str
    roi: tuple[int, int, int, int]
    laplacian_variance: float
    tenengrad: float


def variance_of_laplacian(gray_roi: np.ndarray) -> float:
    """Variance of the Laplacian -- higher means more high-frequency edge energy."""

    if gray_roi.ndim != 2:
        raise ValueError(f"expected a 2D grayscale ROI, got shape {gray_roi.shape}")
    if gray_roi.size == 0:
        raise ValueError("ROI is empty")
    return float(cv2.Laplacian(gray_roi, cv2.CV_64F).var())


def tenengrad(gray_roi: np.ndarray) -> float:
    """Mean squared Sobel gradient magnitude -- higher means sharper edges."""

    if gray_roi.ndim != 2:
        raise ValueError(f"expected a 2D grayscale ROI, got shape {gray_roi.shape}")
    if gray_roi.size == 0:
        raise ValueError("ROI is empty")
    gx = cv2.Sobel(gray_roi, cv2.CV_64F, 1, 0, ksize=3)
    gy = cv2.Sobel(gray_roi, cv2.CV_64F, 0, 1, ksize=3)
    return float(np.mean(gx**2 + gy**2))


def _clamp_box(
    image_shape: tuple[int, int], box: tuple[float, float, float, float]
) -> tuple[int, int, int, int]:
    height, width = image_shape
    x1, y1, x2, y2 = box
    x1c, x2c = sorted((max(0, min(int(round(x1)), width)), max(0, min(int(round(x2)), width))))
    y1c, y2c = sorted((max(0, min(int(round(y1)), height)), max(0, min(int(round(y2)), height))))
    return x1c, y1c, x2c, y2c


def crop_roi(gray_image: np.ndarray, roi: tuple[int, int, int, int]) -> np.ndarray:
    """Slice ``roi`` = (x1, y1, x2, y2) out of a grayscale image, clamped to bounds."""

    if gray_image.ndim != 2:
        raise ValueError(f"expected a 2D grayscale image, got shape {gray_image.shape}")
    x1, y1, x2, y2 = _clamp_box(gray_image.shape, roi)
    crop = gray_image[y1:y2, x1:x2]
    if crop.size == 0:
        raise ValueError(f"ROI {roi} does not overlap image of shape {gray_image.shape}")
    return crop


def circle_bounding_box(shape: CircleShape, margin: float) -> tuple[int, int, int, int]:
    """Integer (x1, y1, x2, y2) box enclosing ``shape`` plus ``margin`` pixels."""

    r = shape.radius + margin
    return (
        int(round(shape.center_x - r)),
        int(round(shape.center_y - r)),
        int(round(shape.center_x + r)),
        int(round(shape.center_y + r)),
    )


def annulus_mask(
    shape: CircleShape, half_width: float, box: tuple[int, int, int, int]
) -> np.ndarray:
    """Boolean mask, same shape as ``crop_roi(image, box)``, true within the ring."""

    x1, y1, x2, y2 = box
    ys, xs = np.mgrid[y1:y2, x1:x2]
    dist = np.hypot(xs - shape.center_x, ys - shape.center_y)
    return (dist >= shape.radius - half_width) & (dist <= shape.radius + half_width)


def crop_and_mask_annulus(
    gray_image: np.ndarray,
    shape: CircleShape,
    half_width: float = DEFAULT_ANNULUS_HALF_WIDTH_PX,
    *,
    margin: float | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """Return (crop, mask) for the ring straddling ``shape``'s boundary.

    The crop includes a little padding beyond the ring (``margin``, default
    ``half_width + 5``) so the Laplacian/Sobel convolutions have real
    neighboring pixels at the ring's inner and outer edges instead of the
    zero-padding OpenCV would otherwise use right at the crop boundary.
    """

    if margin is None:
        margin = half_width + 5.0
    box = _clamp_box(gray_image.shape, circle_bounding_box(shape, margin))
    crop = crop_roi(gray_image, box)
    mask = annulus_mask(shape, half_width, box)
    return crop, mask


def score_image_circle(
    gray_image: np.ndarray,
    shape: CircleShape,
    half_width: float = DEFAULT_ANNULUS_HALF_WIDTH_PX,
    *,
    label: str = "",
) -> FocusScore:
    """Compute both focus metrics over only the annulus ring around ``shape``."""

    crop, mask = crop_and_mask_annulus(gray_image, shape, half_width)
    if not mask.any():
        raise ValueError(f"annulus mask for {shape} at half_width={half_width} selects no pixels")
    lap = cv2.Laplacian(crop, cv2.CV_64F)
    gx = cv2.Sobel(crop, cv2.CV_64F, 1, 0, ksize=3)
    gy = cv2.Sobel(crop, cv2.CV_64F, 0, 1, ksize=3)
    energy = gx**2 + gy**2
    return FocusScore(
        label=label,
        roi=circle_bounding_box(shape, half_width + 5.0),
        laplacian_variance=float(lap[mask].var()),
        tenengrad=float(energy[mask].mean()),
    )


def circle_shape_to_dict(shape: CircleShape) -> dict:
    """Serialize for the autofocus state file (or the role-setter ``roi`` schema)."""

    x1, y1, x2, y2 = shape.bbox
    return {"kind": "circle", "orientation": "right", "x1": x1, "y1": y1, "x2": x2, "y2": y2}


def circle_shape_from_dict(data: dict) -> CircleShape:
    """Inverse of ``circle_shape_to_dict`` -- also reads a bare ``{"roi": {...}}`` wrapper."""

    roi = data["roi"] if "roi" in data else data
    if roi.get("kind") != "circle":
        raise ValueError(f"not a circle shape (kind={roi.get('kind')!r})")
    x1, y1, x2, y2 = roi["x1"], roi["y1"], roi["x2"], roi["y2"]
    return CircleShape(
        center_x=(x1 + x2) / 2.0,
        center_y=(y1 + y2) / 2.0,
        radius=(x2 - x1) / 2.0,
    )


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
