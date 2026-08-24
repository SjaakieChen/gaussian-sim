"""Root-only structural-vision experiments for the standalone Vision Lab.

This module deliberately patches only the module object loaded by the root
launcher.  Direct cleanroom and migration imports do not execute this file.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
import math
from typing import Any, Iterable

import cv2
import numpy as np


LASER_RECTANGLE_MAX_HEIGHT_FRACTION = 0.5
CYAN_RECTANGLE_MIN_SUPPORT_FRACTION = 0.70


@dataclass(frozen=True)
class CyanRectangleCandidate:
    """One horizontal rectangle supported by one cyan contour over X and Y."""

    bounds: tuple[float, float, float, float]
    contour_index: int
    silhouette_contour: tuple[tuple[float, float], ...]
    support_fraction: float
    score: float


def cyan_vertical_interval_pairs(
    contours: Iterable[Iterable[tuple[float, float]]],
    x: float,
    image_height: int,
) -> tuple[tuple[float, float], ...]:
    """Pair consecutive crossings of each closed cyan contour at one x slice.

    The half-open segment rule counts a polygon vertex once.  Pairing is done
    inside each contour, so crossings from unrelated outlines are never mixed.
    Candidates as tall as half the frame are excluded: a laser rectangle may
    be smaller than that, while the trench-scale vertical region may not.
    """

    maximum_height = LASER_RECTANGLE_MAX_HEIGHT_FRACTION * float(image_height)
    pairs: list[tuple[float, float]] = []
    for raw_contour in contours:
        contour = tuple(raw_contour)
        if len(contour) < 3:
            continue
        if contour[0] != contour[-1]:
            contour = (*contour, contour[0])
        crossings: list[float] = []
        for (x1, y1), (x2, y2) in zip(contour, contour[1:]):
            if abs(x2 - x1) <= 1e-9:
                continue
            if (x1 <= x < x2) or (x2 <= x < x1):
                crossings.append(y1 + (x - x1) * (y2 - y1) / (x2 - x1))
        crossings.sort()
        for top, bottom in zip(crossings[::2], crossings[1::2]):
            if (
                1.0 <= top < bottom < float(image_height - 1)
                and bottom - top < maximum_height
            ):
                pairs.append((top, bottom))
    return tuple(pairs)


def _pair_geometry_cost(
    pair: tuple[int, int],
    coarse_y: float,
    expected_span: float,
) -> float:
    top, bottom = pair
    span = max(float(bottom - top), 1.0)
    centre = (top + bottom) / 2.0
    scale = max(expected_span, 1.0)
    return abs(centre - coarse_y) / scale + abs(math.log(span / scale))


def cyan_rectangle_support_fraction(
    contours: Iterable[Iterable[tuple[float, float]]],
    bounds: tuple[float, float, float, float],
    image_height: int,
    *,
    sample_count: int = 11,
) -> float:
    """Return how much of a rectangle's width has the same cyan interval.

    The top and bottom must be crossings of one contour at the rectangle's own
    X positions.  This deliberately rejects the old failure mode where a cyan
    pair measured on the left was combined with unrelated edges on the right.
    """

    left, top, right, bottom = bounds
    height = bottom - top
    if (
        sample_count < 2
        or not (0.0 <= left < right)
        or not (1.0 <= top < bottom < float(image_height - 1))
        or height >= LASER_RECTANGLE_MAX_HEIGHT_FRACTION * float(image_height)
    ):
        return 0.0

    tolerance = max(8.0, 0.08 * height)
    inset = min(max(1.0, 0.01 * (right - left)), 4.0)
    sample_left = min(right, left + inset)
    sample_right = max(left, right - inset)
    xs = np.linspace(sample_left, sample_right, sample_count)
    best_supported = 0
    for contour in contours:
        supported = 0
        for x in xs:
            pairs = cyan_vertical_interval_pairs((contour,), float(x), image_height)
            if any(
                abs(pair_top - top) <= tolerance
                and abs(pair_bottom - bottom) <= tolerance
                for pair_top, pair_bottom in pairs
            ):
                supported += 1
        best_supported = max(best_supported, supported)
    return best_supported / float(sample_count)


def cyan_rectangle_is_supported(anchor: Any, image_height: int) -> bool:
    """Whether an anchor's yellow guide is actually supported by its cyan."""

    bounds = getattr(anchor, "appendage_bounds", None)
    contours = getattr(anchor, "silhouette_contours", ())
    if bounds is None or not contours:
        return False
    return (
        cyan_rectangle_support_fraction(contours, bounds, image_height)
        >= CYAN_RECTANGLE_MIN_SUPPORT_FRACTION
    )


def cyan_rectangle_candidates(
    contours: Iterable[Iterable[tuple[float, float]]],
    *,
    anchor_x: float,
    coarse_y: float,
    expected_span: float,
    image_width: int,
    image_height: int,
    sample_step: int = 4,
) -> tuple[CyanRectangleCandidate, ...]:
    """Track each cyan interval across X and return coherent rectangles.

    A track retains its contour identity and every sample's X coordinate.  A
    short contour blemish may create a small gap, but a track cannot teleport
    to a different vertical interval or a different contour.
    """

    contours = tuple(tuple(contour) for contour in contours)
    if not contours or image_width < 3 or image_height < 3:
        return ()

    step = max(1, int(sample_step))
    scale = max(float(expected_span), 1.0)
    pair_tolerance = max(8.0, 0.08 * scale)
    maximum_gap = max(16.0, 0.12 * scale)
    search_width = max(900.0, 3.5 * scale)
    search_left = max(2.0, float(anchor_x) - search_width)
    search_right = min(float(image_width - 2), float(anchor_x))
    first_x = int(math.ceil(search_left / step) * step)
    last_x = int(math.floor(search_right / step) * step)
    if last_x <= first_x:
        return ()

    # Track rows are (x, contour_index, top, bottom).  Tracks stay available
    # across a small missing stretch so tiny contour notches do not split one
    # otherwise coherent rectangle.
    tracks: list[list[tuple[float, int, float, float]]] = []
    active_track_indices: list[int] = []
    for x_int in range(first_x, last_x + 1, step):
        x = float(x_int)
        samples: list[tuple[int, float, float]] = []
        for contour_index, contour in enumerate(contours):
            samples.extend(
                (contour_index, top, bottom)
                for top, bottom in cyan_vertical_interval_pairs(
                    (contour,),
                    x,
                    image_height,
                )
            )

        match_options: list[tuple[float, int, int]] = []
        still_active = [
            track_index
            for track_index in active_track_indices
            if x - tracks[track_index][-1][0] <= maximum_gap
        ]
        for track_index in still_active:
            _last_x, contour_index, last_top, last_bottom = tracks[track_index][-1]
            for sample_index, (sample_contour, top, bottom) in enumerate(samples):
                if sample_contour != contour_index:
                    continue
                if (
                    abs(top - last_top) <= pair_tolerance
                    and abs(bottom - last_bottom) <= pair_tolerance
                ):
                    match_options.append(
                        (
                            abs(top - last_top) + abs(bottom - last_bottom),
                            track_index,
                            sample_index,
                        )
                    )

        used_tracks: set[int] = set()
        used_samples: set[int] = set()
        for _distance, track_index, sample_index in sorted(match_options):
            if track_index in used_tracks or sample_index in used_samples:
                continue
            contour_index, top, bottom = samples[sample_index]
            tracks[track_index].append((x, contour_index, top, bottom))
            used_tracks.add(track_index)
            used_samples.add(sample_index)

        for sample_index, (contour_index, top, bottom) in enumerate(samples):
            if sample_index in used_samples:
                continue
            tracks.append([(x, contour_index, top, bottom)])
            used_tracks.add(len(tracks) - 1)

        active_track_indices = list(
            dict.fromkeys(
                [*used_tracks]
                + [
                    track_index
                    for track_index in still_active
                    if x - tracks[track_index][-1][0] <= maximum_gap
                ]
            )
        )

    candidates: list[CyanRectangleCandidate] = []
    maximum_height = LASER_RECTANGLE_MAX_HEIGHT_FRACTION * float(image_height)
    candidate_tracks: list[list[tuple[float, int, float, float]]] = []
    for track in tracks:
        track_tops = np.asarray([row[2] for row in track], dtype=float)
        track_bottoms = np.asarray([row[3] for row in track], dtype=float)
        median_top = float(np.median(track_tops))
        median_bottom = float(np.median(track_bottoms))
        inliers = [
            row
            for row in track
            if abs(row[2] - median_top) <= pair_tolerance
            and abs(row[3] - median_bottom) <= pair_tolerance
        ]
        segment: list[tuple[float, int, float, float]] = []
        for row in inliers:
            if segment and row[0] - segment[-1][0] > maximum_gap:
                candidate_tracks.append(segment)
                segment = []
            segment.append(row)
        if segment:
            candidate_tracks.append(segment)

    for track in candidate_tracks:
        xs = np.asarray([row[0] for row in track], dtype=float)
        tops = np.asarray([row[2] for row in track], dtype=float)
        bottoms = np.asarray([row[3] for row in track], dtype=float)
        left = float(xs[0])
        right = float(xs[-1])
        width = right - left
        top = float(np.median(tops))
        bottom = float(np.median(bottoms))
        height = bottom - top
        if width <= 0.0 or not (0.0 < height < maximum_height):
            continue
        if width < max(40.0, 0.20 * height):
            continue

        sampled_width = width + step
        support_fraction = min(
            1.0,
            len(np.unique(xs)) * step / max(sampled_width, 1.0),
        )
        if support_fraction < CYAN_RECTANGLE_MIN_SUPPORT_FRACTION:
            continue
        centre = (top + bottom) / 2.0
        height_score = math.exp(-2.0 * abs(math.log(max(height, 1.0) / scale)))
        centre_score = math.exp(-4.0 * abs(centre - coarse_y) / scale)
        flatness = float(np.median(np.abs(tops - top) + np.abs(bottoms - bottom)))
        flatness_scale = max(8.0, 0.04 * scale)
        score = (
            width
            * support_fraction
            * height_score
            * centre_score
            / (1.0 + flatness / flatness_scale)
        )
        bounds = (left, top, right, bottom)
        direct_support = cyan_rectangle_support_fraction(
            contours,
            bounds,
            image_height,
        )
        if direct_support < CYAN_RECTANGLE_MIN_SUPPORT_FRACTION:
            continue
        branch_points = np.asarray(
            [
                *[(row[0], row[2]) for row in track],
                *[(row[0], row[3]) for row in reversed(track)],
            ],
            dtype=np.float32,
        ).reshape((-1, 1, 2))
        branch_perimeter = float(cv2.arcLength(branch_points, True))
        simplified_branch = cv2.approxPolyDP(
            branch_points,
            max(1.0, 0.002 * branch_perimeter),
            True,
        )
        branch_contour = tuple(
            (float(point[0][0]), float(point[0][1]))
            for point in simplified_branch
        )
        if len(branch_contour) < 3:
            continue
        if branch_contour[0] != branch_contour[-1]:
            branch_contour = (*branch_contour, branch_contour[0])
        candidates.append(
            CyanRectangleCandidate(
                bounds=bounds,
                contour_index=track[0][1],
                silhouette_contour=branch_contour,
                support_fraction=direct_support,
                score=float(score),
            )
        )

    return tuple(sorted(candidates, key=lambda candidate: candidate.score, reverse=True))


def _silhouette_contours(
    active_module: Any,
    image: np.ndarray,
    profile: Any,
    coarse_x: float,
    coarse_top: float,
    coarse_bottom: float,
) -> tuple[tuple[tuple[float, float], ...], ...]:
    detector = active_module._top_dark_silhouette_contours
    support_bounds = (0.0, float(coarse_top), float(coarse_x), float(coarse_bottom))
    try:
        return detector(image, profile, support_bounds)
    except TypeError:
        # Compatibility with the earlier root launcher dependency, whose
        # helper did not yet accept support bounds.
        return detector(image, profile)


def _build_pair_refiner(active_module: Any, original_refiner):
    pending_cyan_bounds: dict[int, tuple[float, float, float, float]] = {}

    def refine_top_dark_anchor(
        image: np.ndarray,
        capture_id: str,
        profile: Any,
        coarse_x: float,
        coarse_y: float,
        *coarse_geometry: float,
    ):
        if len(coarse_geometry) == 4:
            coarse_top, coarse_bottom, area_score, dark_threshold = coarse_geometry
        elif len(coarse_geometry) == 2:
            area_score, dark_threshold = coarse_geometry
            coarse_top = coarse_y - profile.expected_span_px / 2.0
            coarse_bottom = coarse_y + profile.expected_span_px / 2.0
        else:
            return original_refiner(
                image,
                capture_id,
                profile,
                coarse_x,
                coarse_y,
                *coarse_geometry,
            )

        contours = _silhouette_contours(
            active_module,
            image,
            profile,
            coarse_x,
            coarse_top,
            coarse_bottom,
        )
        candidates = cyan_rectangle_candidates(
            contours,
            anchor_x=coarse_x,
            coarse_y=coarse_y,
            expected_span=float(profile.expected_span_px),
            image_width=image.shape[1],
            image_height=image.shape[0],
            sample_step=max(1, int(getattr(active_module, "TOP_DARK_DOWNSAMPLE", 4))),
        )
        if not candidates:
            # Keep the visible cyan diagnostic, but do not manufacture a
            # yellow guide or silently project ROIs from an unsupported pair.
            return active_module.StructuralAnchor(
                capture_id=capture_id,
                view="top",
                x=float(coarse_x),
                y=float(coarse_y),
                span=float(coarse_bottom - coarse_top),
                edge_pair_score=0.0,
                endpoint_score=0.0,
                area_score=area_score,
                dark_threshold=dark_threshold,
                silhouette_contours=contours,
                appendage_bounds=None,
            )

        selected = candidates[0]
        appendage_left, appendage_top, appendage_right, appendage_bottom = (
            selected.bounds
        )
        best_top = int(round(appendage_top))
        best_bottom = int(round(appendage_bottom))
        blurred = cv2.GaussianBlur(image, (5, 5), 0)
        horizontal_edges = np.abs(cv2.Sobel(blurred, cv2.CV_64F, 0, 1, ksize=3))
        selected_endpoint_x, selected_endpoint_score = active_module._top_endpoint_candidate(
            horizontal_edges,
            best_top,
            best_bottom,
            profile,
        )
        anchor_x = float(coarse_x)
        endpoint_score = 0.0
        if selected_endpoint_score >= profile.min_endpoint_score:
            endpoint_score = selected_endpoint_score

        slice_left = max(0, int(math.floor(appendage_left)))
        slice_right = min(image.shape[1], int(math.ceil(appendage_right)) + 1)
        pair_score = 0.0
        if slice_right > slice_left:
            row_profile = np.mean(blurred[:, slice_left:slice_right], axis=1)
            row_profile = np.convolve(
                row_profile,
                np.ones(15, dtype=float) / 15.0,
                mode="same",
            )
            row_gradient = np.gradient(row_profile)
            if 1 <= best_top < best_bottom < len(row_gradient) - 1:
                pair_score = max(
                    0.0,
                    float(-row_gradient[best_top] + row_gradient[best_bottom]),
                )
        appendage_bounds = (
            float(appendage_left),
            float(appendage_top),
            float(appendage_right),
            float(appendage_bottom),
        )
        anchor = active_module.StructuralAnchor(
            capture_id=capture_id,
            view="top",
            x=anchor_x,
            y=float((best_top + best_bottom) / 2.0),
            span=float(best_bottom - best_top),
            edge_pair_score=pair_score,
            endpoint_score=endpoint_score,
            area_score=area_score,
            dark_threshold=dark_threshold,
            # Cyan shows the exact interval branch that produced yellow.  The
            # original largest component can cover the whole frame when the
            # laser, trench, ball, and border clutter touch after thresholding.
            silhouette_contours=(selected.silhouette_contour,),
            # Leave this empty until the outer root-only detector wrapper.
            # The underlying active detector otherwise overwrites the cyan
            # track's right edge with the separate trench anchor X.
            appendage_bounds=None,
        )
        pending_cyan_bounds[id(anchor)] = appendage_bounds
        return anchor

    refine_top_dark_anchor.__name__ = "_root_lab_refine_top_dark_anchor_from_cyan_pairs"
    refine_top_dark_anchor._root_pending_cyan_bounds = pending_cyan_bounds
    return refine_top_dark_anchor


def _build_uint8_intensity_fast_path(active_module: Any, original_converter):
    def root_lab_anchor_intensity_image(gray_image: np.ndarray):
        if (
            gray_image.ndim == 2
            and gray_image.shape[::-1] == active_module.STRUCTURAL_ANCHOR_IMAGE_SIZE_PX
        ):
            image = np.asarray(gray_image)
            if image.size and image.dtype == np.uint8 and int(np.max(image)) > 1:
                # Camera BMPs already have the exact 0..255 representation the
                # OpenCV stages need.  Avoid converting each 5 MP frame to a
                # separate 40 MB float64 array.
                return image
        return original_converter(gray_image)

    root_lab_anchor_intensity_image.__name__ = "_root_lab_anchor_intensity_image"
    return root_lab_anchor_intensity_image


def install_root_lab_vision_logic(active_module: Any) -> None:
    """Install the root-only pair selector and uint8 frame fast path."""

    if getattr(active_module, "_ROOT_LAB_VISION_LOGIC_INSTALLED", False):
        return

    original_refiner = active_module._refine_top_dark_anchor
    original_intensity_converter = active_module._anchor_intensity_image
    original_detect_structural_anchor = active_module.detect_structural_anchor
    original_anchored_default_rois = active_module.anchored_default_rois

    active_module._anchor_intensity_image = _build_uint8_intensity_fast_path(
        active_module,
        original_intensity_converter,
    )
    active_module._refine_top_dark_anchor = _build_pair_refiner(
        active_module,
        original_refiner,
    )

    def root_lab_detect_structural_anchor(gray_image: np.ndarray, capture_id: str):
        anchor = original_detect_structural_anchor(gray_image, capture_id)
        if anchor is None or anchor.view != "top":
            return anchor
        if cyan_rectangle_is_supported(anchor, gray_image.shape[0]):
            return anchor

        pending_bounds = getattr(
            active_module._refine_top_dark_anchor,
            "_root_pending_cyan_bounds",
            {},
        ).pop(id(anchor), None)
        if pending_bounds is None:
            return replace(anchor, appendage_bounds=None)
        left, top, right, bottom = pending_bounds
        repaired = replace(
            anchor,
            y=float((top + bottom) / 2.0),
            span=float(bottom - top),
            appendage_bounds=(left, top, right, bottom),
        )
        if not cyan_rectangle_is_supported(repaired, gray_image.shape[0]):
            return replace(anchor, appendage_bounds=None)

        # The active detector may just have cached the authority baseline
        # before this root-only wrapper repaired it.  Replace only that exact
        # object so translated gallery frames inherit the supported bounds.
        for cache_key, cache_value in tuple(active_module._AUTHORITY_ANCHOR_CACHE.items()):
            cached_anchor, origin_dx, origin_dy = cache_value
            if cached_anchor is anchor:
                active_module._AUTHORITY_ANCHOR_CACHE[cache_key] = (
                    repaired,
                    origin_dx,
                    origin_dy,
                )
        return repaired

    root_lab_detect_structural_anchor.__name__ = (
        "root_lab_detect_structural_anchor"
    )
    active_module.detect_structural_anchor = root_lab_detect_structural_anchor

    def root_lab_anchored_default_rois(gray_image: np.ndarray, capture_id: str):
        result = original_anchored_default_rois(gray_image, capture_id)
        if result is None:
            return None
        if result.anchor.view == "top" and not cyan_rectangle_is_supported(
            result.anchor,
            gray_image.shape[0],
        ):
            return None
        return result

    root_lab_anchored_default_rois.__name__ = "root_lab_anchored_default_rois"
    active_module.anchored_default_rois = root_lab_anchored_default_rois

    active_module.cyan_vertical_interval_pairs = cyan_vertical_interval_pairs
    active_module.cyan_rectangle_candidates = cyan_rectangle_candidates
    active_module.cyan_rectangle_support_fraction = cyan_rectangle_support_fraction
    active_module.cyan_rectangle_is_supported = cyan_rectangle_is_supported
    active_module.CyanRectangleCandidate = CyanRectangleCandidate
    active_module._root_lab_original_anchor_intensity_image = original_intensity_converter
    active_module.LASER_RECTANGLE_MAX_HEIGHT_FRACTION = (
        LASER_RECTANGLE_MAX_HEIGHT_FRACTION
    )
    active_module.CYAN_RECTANGLE_MIN_SUPPORT_FRACTION = (
        CYAN_RECTANGLE_MIN_SUPPORT_FRACTION
    )
    active_module._ROOT_LAB_VISION_LOGIC_INSTALLED = True
