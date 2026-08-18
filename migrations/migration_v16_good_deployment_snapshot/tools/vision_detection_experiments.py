"""Experimental vision detectors for large, uncertain ROIs with blurry edges.

These strategies are for offline benchmarking only. They do not modify the
production cleanroom or vision recognition lab modules.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Sequence

import cv2
import numpy as np
from skimage.feature import blob_log, canny
from skimage.transform import hough_circle, hough_circle_peaks


@dataclass(frozen=True)
class ExperimentalDetection:
    shape_kind: str
    x: float
    y: float
    radius: float | None
    score: float
    label: str
    x1: float | None = None
    y1: float | None = None
    x2: float | None = None
    y2: float | None = None


def _roi_bounds(roi: Any) -> tuple[int, int, int, int]:
    normalized = roi.normalized if hasattr(roi, "normalized") else roi
    x1 = int(math.floor(min(normalized.x1, normalized.x2)))
    y1 = int(math.floor(min(normalized.y1, normalized.y2)))
    x2 = int(math.ceil(max(normalized.x1, normalized.x2)))
    y2 = int(math.ceil(max(normalized.y1, normalized.y2)))
    return x1, y1, x2, y2


def _roi_center(roi: Any) -> tuple[float, float]:
    x1, y1, x2, y2 = _roi_bounds(roi)
    return (x1 + x2) / 2.0, (y1 + y2) / 2.0


def _expected_circle_radius(roi: Any) -> float:
    x1, y1, x2, y2 = _roi_bounds(roi)
    return min(x2 - x1, y2 - y1) / 4.0


def _gray_crop(gray_image: np.ndarray, roi: Any) -> tuple[np.ndarray, int, int]:
    height, width = gray_image.shape
    x1, y1, x2, y2 = _roi_bounds(roi)
    x1 = max(0, min(width, x1))
    y1 = max(0, min(height, y1))
    x2 = max(0, min(width, x2))
    y2 = max(0, min(height, y2))
    return gray_image[y1:y2, x1:x2], x1, y1


def _to_u8(crop: np.ndarray) -> np.ndarray:
    if crop.dtype == np.uint8:
        return crop
    scaled = crop.astype(np.float64)
    if scaled.size and float(np.nanmax(scaled)) <= 1.0:
        scaled = scaled * 255.0
    return np.clip(scaled, 0.0, 255.0).astype(np.uint8)


def blur_tolerant_hough_circle(
    gray_image: np.ndarray,
    roi: Any,
    *,
    blur_sigma: float = 2.5,
    sensitivity: float = 0.65,
) -> ExperimentalDetection | None:
    """Gaussian blur before Canny + Hough to tolerate soft ball edges."""

    crop, x0, y0 = _gray_crop(gray_image, roi)
    if crop.size == 0:
        return None
    crop_u8 = _to_u8(crop)
    blurred = cv2.GaussianBlur(crop_u8, (0, 0), blur_sigma)
    edges = canny(blurred / 255.0, sigma=1.2 + 1.8 * (1.0 - sensitivity))
    expected = _expected_circle_radius(roi)
    min_r = max(8, int(expected * (0.45 - 0.15 * sensitivity)))
    max_r = max(min_r + 4, int(expected * (1.35 + 0.45 * sensitivity)))
    radii = np.arange(min_r, max_r, max(2, int((max_r - min_r) / 24)))
    if radii.size == 0:
        return None
    hough = hough_circle(edges, radii)
    _, cx, cy, radius = hough_circle_peaks(
        hough,
        radii,
        total_num_peaks=8,
        min_xdistance=max(8, int(expected * 0.25)),
        min_ydistance=max(8, int(expected * 0.25)),
    )
    if cx.size == 0:
        return None
    cx_c, cy_c = _roi_center(roi)
    best_index = int(np.argmin((cx + x0 - cx_c) ** 2 + (cy + y0 - cy_c) ** 2))
    return ExperimentalDetection(
        shape_kind="circle",
        x=float(cx[best_index] + x0),
        y=float(cy[best_index] + y0),
        radius=float(radius[best_index]),
        score=float(hough[best_index, cy[best_index], cx[best_index]]),
        label="blur-tolerant hough",
    )


def center_weighted_circle_pick(
    circles: Sequence[Any],
    roi: Any,
    *,
    score_weight: float = 0.35,
) -> ExperimentalDetection | None:
    """Re-rank lab circles: prefer high score and proximity to ROI center."""

    if not circles:
        return None
    cx, cy = _roi_center(roi)
    expected_r = _expected_circle_radius(roi)
    best: ExperimentalDetection | None = None
    best_rank = -math.inf
    for circle in circles:
        dist = math.hypot(float(circle.x) - cx, float(circle.y) - cy)
        radius_penalty = abs(float(circle.radius) - expected_r) / max(expected_r, 1.0)
        rank = float(circle.score) * score_weight + (1.0 - dist / max(expected_r * 3.0, 1.0)) * (
            1.0 - score_weight
        ) - 0.15 * radius_penalty
        if rank > best_rank:
            best_rank = rank
            best = ExperimentalDetection(
                shape_kind="circle",
                x=float(circle.x),
                y=float(circle.y),
                radius=float(circle.radius),
                score=float(circle.score),
                label=f"center-weighted ({circle.label})",
            )
    return best


def log_blob_circle(
    gray_image: np.ndarray,
    roi: Any,
    *,
    sensitivity: float = 0.65,
) -> ExperimentalDetection | None:
    """LoG blob detector for dark circular features in a large ROI."""

    crop, x0, y0 = _gray_crop(gray_image, roi)
    if crop.size == 0:
        return None
    crop_f = _to_u8(crop).astype(np.float64) / 255.0
    expected = _expected_circle_radius(roi)
    min_sigma = max(1.5, expected * (0.12 - 0.04 * sensitivity))
    max_sigma = max(min_sigma + 1.0, expected * (0.55 + 0.25 * sensitivity))
    blobs = blob_log(
        crop_f,
        min_sigma=min_sigma,
        max_sigma=max_sigma,
        num_sigma=12,
        threshold=0.04 + 0.06 * (1.0 - sensitivity),
    )
    if blobs.size == 0:
        return None
    cx, cy = _roi_center(roi)
    best = min(blobs, key=lambda blob: math.hypot(blob[1] + x0 - cx, blob[0] + y0 - cy))
    radius = float(best[2] * math.sqrt(2.0))
    return ExperimentalDetection(
        shape_kind="circle",
        x=float(best[1] + x0),
        y=float(best[0] + y0),
        radius=radius,
        score=float(1.0 / (1.0 + math.hypot(best[1] + x0 - cx, best[0] + y0 - cy) / max(expected, 1.0))),
        label="log blob",
    )


def dark_blob_center(
    gray_image: np.ndarray,
    roi: Any,
    *,
    sensitivity: float = 0.65,
) -> ExperimentalDetection | None:
    """Adaptive-threshold dark blob; center-of-mass for soft edges."""

    crop, x0, y0 = _gray_crop(gray_image, roi)
    if crop.size == 0:
        return None
    crop_u8 = _to_u8(crop)
    block = max(15, int(min(crop_u8.shape) * 0.12) | 1)
    binary = cv2.adaptiveThreshold(
        crop_u8,
        255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY_INV,
        block,
        int(4 + 8 * (1.0 - sensitivity)),
    )
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    binary = cv2.morphologyEx(binary, cv2.MORPH_OPEN, kernel, iterations=1)
    binary = cv2.morphologyEx(binary, cv2.MORPH_CLOSE, kernel, iterations=2)
    contours, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None
    expected_area = math.pi * (_expected_circle_radius(roi) ** 2)
    cx, cy = _roi_center(roi)

    def contour_rank(contour: np.ndarray) -> tuple[float, float]:
        area = float(cv2.contourArea(contour))
        moments = cv2.moments(contour)
        if moments["m00"] <= 0:
            return math.inf, 0.0
        px = float(moments["m10"] / moments["m00"]) + x0
        py = float(moments["m01"] / moments["m00"]) + y0
        area_penalty = abs(area - expected_area) / max(expected_area, 1.0)
        dist = math.hypot(px - cx, py - cy)
        return dist + 40.0 * area_penalty, area

    best_contour = min(contours, key=contour_rank)
    dist, area = contour_rank(best_contour)
    moments = cv2.moments(best_contour)
    px = float(moments["m10"] / moments["m00"]) + x0
    py = float(moments["m01"] / moments["m00"]) + y0
    radius = math.sqrt(area / math.pi)
    return ExperimentalDetection(
        shape_kind="circle",
        x=px,
        y=py,
        radius=radius,
        score=float(1.0 / (1.0 + dist / max(_expected_circle_radius(roi) * 2.0, 1.0))),
        label="dark blob center",
    )


def bright_rectangle_extent(
    gray_image: np.ndarray,
    roi: Any,
    *,
    sensitivity: float = 0.65,
) -> ExperimentalDetection | None:
    """Find bright rectangular laser feature via percentile threshold + min-area rect."""

    crop, x0, y0 = _gray_crop(gray_image, roi)
    if crop.size == 0:
        return None
    crop_f = _to_u8(crop).astype(np.float64) / 255.0
    threshold = float(np.quantile(crop_f, 0.985 - 0.08 * sensitivity))
    mask = (crop_f >= threshold).astype(np.uint8) * 255
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel, iterations=2)
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None
    best = max(contours, key=cv2.contourArea)
    rect = cv2.minAreaRect(best)
    box = cv2.boxPoints(rect)
    xs = box[:, 0] + x0
    ys = box[:, 1] + y0
    return ExperimentalDetection(
        shape_kind="rectangle",
        x=float(np.mean(xs)),
        y=float(np.mean(ys)),
        radius=None,
        score=float(cv2.contourArea(best) / max(crop.size, 1)),
        label="bright rectangle extent",
        x1=float(np.min(xs)),
        y1=float(np.min(ys)),
        x2=float(np.max(xs)),
        y2=float(np.max(ys)),
    )


def detection_to_dict(detection: ExperimentalDetection | None) -> dict[str, Any] | None:
    if detection is None:
        return None
    payload: dict[str, Any] = {
        "shape_kind": detection.shape_kind,
        "x": detection.x,
        "y": detection.y,
        "score": detection.score,
        "label": detection.label,
    }
    if detection.radius is not None:
        payload["radius"] = detection.radius
    if detection.x1 is not None:
        payload["x1"] = detection.x1
        payload["y1"] = detection.y1
        payload["x2"] = detection.x2
        payload["y2"] = detection.y2
    return payload
