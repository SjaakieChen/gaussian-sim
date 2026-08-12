"""Self-contained detectors used by the cleanroom review UI.

This loose module lives beside ``vision_recognition_lab.py`` in the configured
TMPython working directory. It deliberately has no repository-package or
archived-migration imports.
"""

from __future__ import annotations

import math
from typing import Any, Sequence


JsonDict = dict[str, Any]

DEFAULT_GROSS_AUTO_FEATURE_SPECS: dict[str, JsonDict] = {
    "2.1.1": {
        # August 7 operator-reviewed V14 source circle, expanded to the same
        # 130% ROI policy used by active role defaults.
        "roi": [959.7818061039206, 253.78180610392064, 1158.2181938960794, 452.21819389607936],
        "min_radius_px": 35,
        "max_radius_px": 85,
        "expected_center_px": [1064.5, 351.5],
        "expected_radius_px": 56.8,
    },
    "6.1.1": {
        # Active 6.1.1 is legacy V14 4.1.1. The prior key was never renamed,
        # so Ball 2 automatic coarse detection failed before running Hough.
        "roi": [1696.8279721113574, 399.82797211135744, 1855.1720278886426, 558.1720278886426],
        "min_radius_px": 35,
        "max_radius_px": 85,
        "expected_center_px": [1776.0, 479.0],
        "expected_radius_px": 60.9,
    },
}


def as_dict(value: Any) -> JsonDict:
    return value if isinstance(value, dict) else {}


def finite_float(value: Any, name: str) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be numeric") from exc
    if not math.isfinite(result):
        raise ValueError(f"{name} must be finite")
    return result


def gross_auto_feature_spec(params_in: JsonDict, capture_id: str) -> JsonDict:
    raw_specs = as_dict(params_in.get("gross_auto_feature_specs"))
    spec = dict(DEFAULT_GROSS_AUTO_FEATURE_SPECS.get(capture_id) or {})
    spec.update(as_dict(raw_specs.get(capture_id)))
    if not spec:
        raise ValueError(f"no gross auto feature spec is configured for {capture_id}")
    roi = spec.get("roi")
    if not isinstance(roi, list) or len(roi) != 4:
        raise ValueError(f"gross auto feature spec for {capture_id} must include roi [x1, y1, x2, y2]")
    spec["roi"] = [finite_float(value, f"{capture_id}.gross_auto_feature.roi") for value in roi]
    expected = spec.get("expected_center_px")
    if expected is not None:
        if not isinstance(expected, list) or len(expected) != 2:
            raise ValueError(f"gross auto feature spec for {capture_id} expected_center_px must be [x, y]")
        spec["expected_center_px"] = [
            finite_float(expected[0], f"{capture_id}.gross_auto_feature.expected_center_px.x"),
            finite_float(expected[1], f"{capture_id}.gross_auto_feature.expected_center_px.y"),
        ]
    expected_radius = spec.get("expected_radius_px")
    if expected_radius is not None:
        expected_radius = finite_float(expected_radius, f"{capture_id}.gross_auto_feature.expected_radius_px")
        if expected_radius <= 0.0:
            raise ValueError(f"{capture_id}.gross_auto_feature.expected_radius_px must be positive")
        spec["expected_radius_px"] = expected_radius
    return spec


def clipped_roi(raw_roi: Sequence[Any], width: int, height: int, capture_id: str) -> tuple[int, int, int, int]:
    if len(raw_roi) != 4:
        raise ValueError(f"{capture_id} ROI must contain four coordinates")
    x1, y1, x2, y2 = (int(round(finite_float(value, f"{capture_id}.roi"))) for value in raw_roi)
    left, right = sorted((max(0, min(width, x1)), max(0, min(width, x2))))
    top, bottom = sorted((max(0, min(height, y1)), max(0, min(height, y2))))
    if right <= left or bottom <= top:
        raise ValueError(f"{capture_id} gross ball ROI is empty")
    return left, top, right, bottom


def best_gross_circle_candidate(candidates: Sequence[JsonDict], spec: JsonDict) -> JsonDict:
    if not candidates:
        raise ValueError("no gross circle candidates")
    expected = spec.get("expected_center_px")
    if isinstance(expected, list) and len(expected) == 2:
        expected_x = finite_float(expected[0], "expected_center_px.x")
        expected_y = finite_float(expected[1], "expected_center_px.y")
        expected_radius = spec.get("expected_radius_px")

        def reviewed_shape_distance(candidate: JsonDict) -> float:
            distance_squared = (
                (finite_float(candidate["x"], "candidate.x") - expected_x) ** 2
                + (finite_float(candidate["y"], "candidate.y") - expected_y) ** 2
            )
            if expected_radius is not None:
                distance_squared += (
                    finite_float(candidate["radius"], "candidate.radius")
                    - finite_float(expected_radius, "expected_radius_px")
                ) ** 2
            return math.sqrt(distance_squared)

        return min(
            candidates,
            key=reviewed_shape_distance,
        )
    return candidates[0]


def gross_circle_payload(candidate: JsonDict, capture_id: str) -> JsonDict:
    return {
        "label": f"{capture_id} upper direct-view ball",
        "score": float(candidate["param2"]),
        "x": float(candidate["x"]),
        "y": float(candidate["y"]),
        "radius": float(candidate["radius"]),
        "auto_hough": {
            "capture_id": capture_id,
            "dp": float(candidate["dp"]),
            "param1": float(candidate["param1"]),
            "param2": float(candidate["param2"]),
        },
    }


def auto_detect_gross_ball_circle(gray: Any, spec: JsonDict, capture_id: str) -> JsonDict:
    """Return the most plausible Hough circle inside the configured top ROI."""

    import cv2  # type: ignore

    if getattr(gray, "ndim", 0) != 2:
        raise ValueError(f"{capture_id} gross ball detection requires a 2D grayscale image")
    x1, y1, x2, y2 = clipped_roi(spec["roi"], gray.shape[1], gray.shape[0], capture_id)
    crop = gray[y1:y2, x1:x2]
    if crop.size == 0:
        raise ValueError(f"{capture_id} gross ball ROI is empty")
    blur = cv2.medianBlur(crop, 5)
    min_radius = int(spec.get("min_radius_px", 1))
    max_radius = int(spec.get("max_radius_px", 999999))
    min_dist = int(spec.get("min_dist_px", max(80, min_radius)))
    param1_values = tuple(spec.get("param1_values") or (40, 60, 80, 100))
    param2_values = tuple(spec.get("param2_values") or (10, 14, 18, 22, 26, 30, 36, 44))
    dp_values = tuple(spec.get("dp_values") or (1.0, 1.2, 1.5, 2.0))
    candidates: list[JsonDict] = []
    for dp in dp_values:
        for param1 in param1_values:
            for param2 in param2_values:
                circles = cv2.HoughCircles(
                    blur,
                    cv2.HOUGH_GRADIENT,
                    dp=float(dp),
                    minDist=min_dist,
                    param1=float(param1),
                    param2=float(param2),
                    minRadius=min_radius,
                    maxRadius=max_radius,
                )
                if circles is None:
                    continue
                for circle in circles[0]:
                    candidates.append(
                        {
                            "x": float(circle[0] + x1),
                            "y": float(circle[1] + y1),
                            "radius": float(circle[2]),
                            "dp": float(dp),
                            "param1": float(param1),
                            "param2": float(param2),
                        }
                    )
                return gross_circle_payload(best_gross_circle_candidate(candidates, spec), capture_id)
    raise ValueError(f"{capture_id} auto gross circle detection found no circle")
