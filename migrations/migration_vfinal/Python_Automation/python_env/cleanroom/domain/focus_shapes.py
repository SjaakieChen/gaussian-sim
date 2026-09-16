"""Existing autofocus shape conversion and image-bound validation."""
from __future__ import annotations

import math
from typing import Any
from cleanroom.domain.contracts import as_dict
from cleanroom.domain.focus_metrics import (
    BoxShape,
    CircleShape,
    box_shape_from_dict,
    box_shape_to_dict,
    circle_shape_from_dict,
    circle_shape_to_dict,
)

JsonDict = dict[str, Any]

def focus_shape_from_dict(value: JsonDict) -> BoxShape | CircleShape:
    kind = str(as_dict(value).get("kind") or "")
    if kind == "circle":
        return circle_shape_from_dict(value)
    if kind == "rectangle":
        return box_shape_from_dict(value)
    raise ValueError("autofocus ROI kind must be rectangle or circle")


def focus_shape_to_dict(shape: BoxShape | CircleShape) -> JsonDict:
    if isinstance(shape, CircleShape):
        return circle_shape_to_dict(shape)
    return box_shape_to_dict(shape)


def validate_focus_shape_bounds(
    shape: BoxShape | CircleShape,
    image_shape: tuple[int, ...],
) -> None:
    height, width = int(image_shape[0]), int(image_shape[1])
    x1, y1, x2, y2 = shape.bbox
    if not all(math.isfinite(value) for value in (x1, y1, x2, y2)):
        raise ValueError("autofocus ROI coordinates must be finite")
    if x1 < 0.0 or y1 < 0.0 or x2 > width or y2 > height:
        raise ValueError(
            f"autofocus ROI must be fully inside the {width}x{height} image"
        )
