"""Image-space plate-corner proposals. No machine coordinates or plate size.

Frame-edge vertices describe clipping, not physical corners. The evidence
score ranks candidate outlines; it is not a calibrated probability.
"""
from __future__ import annotations

from pathlib import Path
import math

import cv2
import numpy as np
from PIL import Image


CORNERS = {"top_left": (0, 0), "top_right": (1, 0),
           "bottom_right": (1, 1), "bottom_left": (0, 1)}


def image_pixels(image_path):
    with Image.open(Path(image_path)) as image:
        image.load()
        if min(image.size) < 16:
            raise ValueError("Image is too small for corner review")
        return np.asarray(image.convert("RGB"))


def validate_outline(outline, image_size):
    """Require a simple, non-degenerate polygon in original image pixels."""
    if not isinstance(outline, (list, tuple)) or not 3 <= len(outline) <= 64:
        raise ValueError("Draw an outline with 3 to 64 vertices")
    width, height = image_size
    points = []
    for point in outline:
        if not isinstance(point, (list, tuple)) or len(point) != 2:
            raise ValueError("Each outline vertex needs x and y")
        if any(isinstance(value, bool) for value in point):
            raise ValueError("Outline coordinates must be finite numbers")
        x, y = map(float, point)
        if not math.isfinite(x) or not math.isfinite(y) or not (0 <= x < width and 0 <= y < height):
            raise ValueError("Outline vertices must lie inside the image")
        points.append([x, y])
    if points[-1] == points[0]:
        points.pop()
    if len(points) < 3 or len({tuple(point) for point in points}) != len(points):
        raise ValueError("Outline needs distinct vertices")
    polygon = np.asarray(points, dtype=np.float32)
    if abs(cv2.contourArea(polygon)) < 4:
        raise ValueError("Outline has no usable area")

    def cross(a, b, c):
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    def on_segment(a, b, p):
        return abs(cross(a, b, p)) < 1e-7 and all(
            min(a[k], b[k]) - 1e-7 <= p[k] <= max(a[k], b[k]) + 1e-7 for k in (0, 1))

    for i, a in enumerate(points):
        b = points[(i + 1) % len(points)]
        for j in range(i + 1, len(points)):
            if j == i + 1 or (i == 0 and j == len(points) - 1):
                continue
            c, d = points[j], points[(j + 1) % len(points)]
            if (cross(a, b, c) * cross(a, b, d) < 0 and cross(c, d, a) * cross(c, d, b) < 0) or any(
                (on_segment(a, b, c), on_segment(a, b, d), on_segment(c, d, a), on_segment(c, d, b))
            ):
                raise ValueError("Outline edges must not cross or overlap")
    return points


def select_outline_corner(outline, image_size, expected_corner, *, border_margin=3.0):
    """Select an interior polygon vertex; never use a clipped frame boundary."""
    if expected_corner not in CORNERS:
        raise ValueError("Expected corner must be top_left, top_right, bottom_left or bottom_right")
    points = validate_outline(outline, image_size)
    width, height = image_size
    candidates = [point for point in points if
                  border_margin <= point[0] <= width - 1 - border_margin and
                  border_margin <= point[1] <= height - 1 - border_margin]
    if not candidates:
        raise ValueError("No physical corner is visible away from the image boundary")
    target = CORNERS[expected_corner]
    return min(candidates, key=lambda point:
               (point[0] / (width - 1) - target[0]) ** 2 +
               (point[1] / (height - 1) - target[1]) ** 2)


def _straight_edge_polygon(contour, polygon, image_size):
    """Recover corners from long edge interiors, excluding endpoint marks.

    A coarse polygon supplies adjacency only. Robust fits use the middle of
    each supported edge; a small protrusion at the intersection cannot become
    the physical corner. The same calculation works for rotated edges.
    """
    points = contour.reshape(-1, 2).astype(np.float64)
    vertices = polygon.reshape(-1, 2).astype(np.float64)
    band = max(2.0, min(image_size) * .0025)
    lines, errors = [], []
    for index, start in enumerate(vertices):
        delta = vertices[(index + 1) % len(vertices)] - start
        length = np.linalg.norm(delta)
        if length < 8:
            return None
        unit = delta / length
        relative = points - start
        along = relative @ unit
        across = np.abs(relative[:, 0] * unit[1] - relative[:, 1] * unit[0])
        supported = points[(along >= length * .12) & (along <= length * .88) & (across <= band)]
        if len(supported) < 8:
            return None
        fitted = cv2.fitLine(supported.astype(np.float32), cv2.DIST_WELSCH, 0, .01, .01).reshape(-1)
        direction, position = fitted[:2].astype(float), fitted[2:].astype(float)
        differences = supported - position
        residual = float(np.percentile(np.abs(differences[:, 0] * direction[1] -
                                              differences[:, 1] * direction[0]), 90))
        if residual > max(1.5, band * .4):
            return None
        lines.append((position, direction))
        errors.append(residual)
    corners = []
    for index, (position, direction) in enumerate(lines):
        previous, previous_direction = lines[index - 1]
        matrix = np.column_stack((previous_direction, -direction))
        if abs(np.linalg.det(matrix)) < .12:
            return None
        distance = np.linalg.solve(matrix, position - previous)[0]
        corner = previous + distance * previous_direction
        if any(corner[axis] < -2 or corner[axis] > image_size[axis] + 1 for axis in (0, 1)):
            return None
        corners.append([float(np.clip(corner[axis], 0, image_size[axis] - 1)) for axis in (0, 1)])
    if not cv2.isContourConvex(np.asarray(corners, dtype=np.float32)):
        return None
    return corners, max(errors)


def detect_plate_corner(image_path, *, expected_corner="top_left", outline=None):
    """Propose a supported polygon or request manual review when ambiguous.

    Otsu separates light/dark surfaces in both polarities. Candidate boundaries
    must be convex, cover >=0.5% of the frame, have an interior corner, and show
    >=6 gray levels of median contrast at >=3 robust noise units. Two similarly
    supported outlines (runner-up score >=80% of best) are not auto-selected.
    All thresholds are image-analysis defaults, never physical machine limits.
    """
    if expected_corner not in CORNERS:
        raise ValueError("Unsupported expected corner")
    pixels = image_pixels(image_path)
    height, width = pixels.shape[:2]
    size = [width, height]
    result = {"schema_version": 1, "status": "not_found", "image_size": size,
              "expected_corner": expected_corner, "outline": [], "corner": None,
              "metrics": {}, "candidates": [], "reason": "No supported plate outline; draw it or retake."}
    if outline is not None:
        points = validate_outline(outline, size)
        result.update(status="manual", outline=points,
                      corner=select_outline_corner(points, size, expected_corner),
                      reason="Manual image outline; operator acceptance is required.")
        return result
    gray = cv2.cvtColor(pixels, cv2.COLOR_RGB2GRAY)
    spread = float(np.percentile(gray, 99) - np.percentile(gray, 1))
    result["metrics"] = {"robust_gray_range": spread}
    if spread < 8:
        result["reason"] = "Too little image contrast; draw the visible outline or retake."
        return result
    smooth = cv2.GaussianBlur(gray, (5, 5), 0)
    _, foreground = cv2.threshold(smooth, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    candidates = []
    kernel = np.ones((5, 5), dtype=np.uint8)
    # Remove thin marks/whiskers, not broad plate surfaces. The scale depends
    # only on the image size, not a known corner or emulator decoration.
    opening_size = max(7, min(15, round(min(size) * .006))) | 1
    opening = np.ones((opening_size, opening_size), dtype=np.uint8)
    for binary in (foreground, cv2.bitwise_not(foreground)):
        cleaned = cv2.morphologyEx(binary, cv2.MORPH_OPEN, opening)
        contours, _ = cv2.findContours(cleaned, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        for contour in contours:
            area = abs(cv2.contourArea(contour))
            if not .005 <= area / (width * height) <= .97:
                continue
            hull_area = abs(cv2.contourArea(cv2.convexHull(contour)))
            solidity = area / max(hull_area, 1)
            if solidity < .95:
                continue
            polygon = cv2.approxPolyDP(contour, max(1.2, .008 * cv2.arcLength(contour, True)), True)
            if not 3 <= len(polygon) <= 8 or not cv2.isContourConvex(polygon):
                continue
            fitted = _straight_edge_polygon(contour, polygon, size)
            if fitted is None:
                continue
            points, line_error = fitted
            try:
                corner = select_outline_corner(points, size, expected_corner)
            except ValueError:
                continue
            mask = np.zeros_like(gray)
            cv2.fillPoly(mask, [np.rint(points).astype(np.int32)], 255)
            inside = gray[cv2.erode(mask, kernel) > 0].astype(float)
            outside = gray[(cv2.dilate(mask, kernel) > 0) & (mask == 0)].astype(float)
            if min(len(inside), len(outside)) < 20:
                continue
            inner, outer = float(np.median(inside)), float(np.median(outside))
            noise = max(1.0, 1.4826 * float(np.median(np.abs(inside - inner))),
                        1.4826 * float(np.median(np.abs(outside - outer))))
            contrast = abs(inner - outer)
            snr = contrast / noise
            if contrast < 6 or snr < 3:
                continue
            score = math.sqrt(area / (width * height)) * solidity * min(snr / 10, 1) * min(contrast / 32, 1)
            candidate = {"outline": points, "corner": corner,
                         "metrics": {"area_fraction": area / (width * height), "solidity": solidity,
                                     "median_contrast_gray": contrast, "robust_noise_gray": noise,
                                     "contrast_to_noise": snr, "evidence_score": score,
                                     "edge_fit_residual_px": line_error}}
            candidates.append(candidate)
    candidates.sort(key=lambda value: value["metrics"]["evidence_score"], reverse=True)
    distinct = []
    for candidate in candidates:
        polygon = np.asarray(candidate["outline"], dtype=np.float32)
        if any(cv2.intersectConvexConvex(polygon, np.asarray(other["outline"], dtype=np.float32))[0]
               / min(abs(cv2.contourArea(polygon)), abs(cv2.contourArea(np.asarray(other["outline"], dtype=np.float32)))) > .85
               for other in distinct):
            continue
        distinct.append(candidate)
    result["candidates"] = distinct[:8]
    if not distinct:
        return result
    if len(distinct) > 1 and distinct[1]["metrics"]["evidence_score"] >= .8 * distinct[0]["metrics"]["evidence_score"]:
        result.update(status="ambiguous", reason="Several supported outlines are visible; draw the intended plate boundary.")
        return result
    best = distinct[0]
    result.update(status="detected", outline=best["outline"], corner=best["corner"],
                  metrics=best["metrics"], reason="Image-space proposal; confirm the intended plate and corner.")
    return result
