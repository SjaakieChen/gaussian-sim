"""Shared evidence-first R/B vision for Vision Lab and cleanroom review.

Cyan shows target evidence selected independently from the geometry fit.  It is
a thresholded target component, an observed side-band boundary, or
full-resolution radial-gradient arcs.  Structural side context may confirm or
reject a target band, but it is never painted into cyan and cannot validate its
own yellow proposal.  Yellow is fitted target geometry and some rectangle
endpoints are refined from separate raw-intensity evidence.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
import json
import math
from pathlib import Path
import time
from typing import Any, Iterable

import cv2
import numpy as np


LASER_RECTANGLE_MAX_HEIGHT_FRACTION = 0.5
CYAN_RECTANGLE_MIN_SUPPORT_FRACTION = 0.70
SEGMENTATION_DOWNSAMPLE = 8
SIDE_SEGMENTATION_DOWNSAMPLE = 4
BALL_DETECTION_DOWNSAMPLE = 4
RB_DATASET_FILENAME = "cleanroom_rb_dataset_v1.json"
RB_PROFILES_FILENAME = "cleanroom_rb_step_profiles_v1.json"
BALL_CONTEXT_DESCRIPTOR_LENGTH = 146
BALL_CONTEXT_CANDIDATE_LIMIT = 8
# Versioned fail-closed calibration from retained current-step evidence. The
# closest known wrong ball choice has a 0.0322459 final-rank margin; the nearest
# reviewed correct choice has 0.0467221. This is not a universal vision constant
# and must be revalidated when the profile/evidence corpus changes.
BALL_FINAL_SELECTION_MIN_MARGIN = 0.04
SIDE_PHASE_SHIFT_PX = SIDE_SEGMENTATION_DOWNSAMPLE // 2
SIDE_PHASE_MIN_AGREEMENT = 0.72
SIDE_FINAL_SELECTION_MIN_MARGIN = 0.025
TRENCH_RIGHT_MIN_VERTICAL_SPAN_FRACTION = 0.05
TRENCH_RIGHT_CONTRAST_BAND_FRACTION = 0.005
TRENCH_RIGHT_CLUSTER_SEPARATION_FRACTION = 0.01
TRENCH_RIGHT_AMBIGUITY_RATIO = 0.8
# Retained 6.1.1R reviews show that the semantic trench-right role is the part
# of the independently detected vertical edge within the calibrated vertical
# window around the laser rectangle, not every collinear pixel up to the frame boundary. This relative,
# translation-invariant window is a corpus calibration, not a commissioned
# physical constant.
TRENCH_RIGHT_REFERENCE_SPAN_EXTENSION_RATIO = 1.5


@dataclass(frozen=True)
class AuthorityRectangleExpectation:
    """Rectangle geometry measured from reviewed authority roles."""

    capture_id: str
    view: str
    polarity: str
    expected_height_px: float
    observed_spread_px: float
    bridge_gap_px: float
    expected_width_px: float | None
    observed_width_spread_px: float
    provenance: tuple[str, ...]


@dataclass(frozen=True)
class SegmentedCyanRegion:
    """One detector evidence mask rendered as cyan."""

    contours: tuple[tuple[tuple[float, float], ...], ...]
    threshold: float
    area_fraction: float
    sampled_mask: np.ndarray
    sample_scale: int


@dataclass(frozen=True)
class CyanRectangleCandidate:
    """One coherent pair of cyan crossings tracked across X."""

    bounds: tuple[float, float, float, float]
    contour_index: int
    support_fraction: float
    height_error_px: float
    flatness_px: float
    score: float


@dataclass(frozen=True)
class LabYellowRectangle:
    """Selected rectangle, optionally with raw-intensity endpoint refinement."""

    kind: str
    bounds: tuple[float, float, float, float]


@dataclass(frozen=True)
class LabYellowCircle:
    """Yellow circle robustly fitted only to the selected cyan boundary."""

    kind: str
    center: tuple[float, float]
    radius_px: float
    residual_px: float
    visible_arc_fraction: float


@dataclass(frozen=True)
class LabPreprocessedImage:
    """Reduced-resolution data shared by R/B detections of one image."""

    image: np.ndarray
    small: np.ndarray
    enhanced: np.ndarray
    gradient: np.ndarray
    scale: int


@dataclass(frozen=True)
class LabDetectorInputPreview:
    """Literal reduced image used by the first task-specific detector pass."""

    task_id: str
    target_kind: str
    view: str
    purpose: str
    scale: int
    source_size_px: tuple[int, int]
    sampled_size_px: tuple[int, int]
    sampled_image: np.ndarray
    full_resolution_refinement: bool


@dataclass(frozen=True)
class LabCyanYellowResult:
    """Discriminated lab-only cyan/yellow result for one R or B task."""

    task_id: str
    source_capture_id: str | None
    target_kind: str | None
    view: str | None
    cyan_contours: tuple[tuple[tuple[float, float], ...], ...]
    yellow: LabYellowRectangle | LabYellowCircle | None
    confidence: float
    status: str
    selected_component_area_rank: int | None
    cyan_support: float
    cyan_area_fraction: float
    threshold: float | None
    profile_version: str | None
    profile_provenance: tuple[str, ...]
    geometry_error_px: float | None
    candidate_count: int | None
    selection_margin: float | None
    selection_margin_threshold: float | None
    elapsed_ms: float


@dataclass(frozen=True)
class CyanTrenchRightProposal:
    """One independently ranked near-vertical cyan trench-right proposal."""

    x1: float
    y1: float
    x2: float
    y2: float
    score: float
    contrast: float
    support_fraction: float
    vertical_span_px: float


@dataclass(frozen=True)
class CyanTrenchRightDetection:
    """Review result; ambiguous or missing evidence has no proposal."""

    status: str
    proposal: CyanTrenchRightProposal | None
    candidate_count: int
    ambiguity_ratio: float | None


@dataclass(frozen=True)
class _BallCandidateSelection:
    """One location-free ball candidate after boundary and context validation."""

    selection_score: float
    context_similarity: float
    center: tuple[float, float]
    contours: tuple[tuple[tuple[float, float], ...], ...]
    cyan_support: float
    fit: tuple[float, float, float, float]
    rank_score: float
    runner_up_margin: float | None
    candidate_count: int


@dataclass(frozen=True)
class _SideReferenceLine:
    """One robust near-horizontal signed-gradient line in reduced pixels."""

    slope: float
    intercept: float
    support_fraction: float
    strength: float

    def y_at(self, x: np.ndarray | float) -> np.ndarray | float:
        return self.slope * x + self.intercept


@dataclass(frozen=True)
class _TrenchPair:
    """Opposite-polarity edges bounding one dark horizontal chip reference."""

    upper: _SideReferenceLine
    lower: _SideReferenceLine
    support_fraction: float
    contrast: float
    score: float


@dataclass(frozen=True)
class _TrenchRelativeCandidate:
    """A laser candidate and the trench pair that supplies its ruler."""

    rectangle: CyanRectangleCandidate
    trench: _TrenchPair
    offset_ratio: float
    context_score: float
    score: float


@dataclass(frozen=True)
class _SideBandEvidence:
    """One independently segmented bright side band before yellow fitting."""

    mask: np.ndarray
    threshold: float
    scale: int
    area: int
    candidate: CyanRectangleCandidate
    rank_key: tuple[float, ...]


@dataclass(frozen=True)
class _CyanFirstSideCandidate:
    """One cyan chip-horizon interpretation and its contained laser band."""

    cyan_mask: np.ndarray
    rectangle: CyanRectangleCandidate
    horizon_y: float
    horizon_score: float
    cyan_support: float
    score: float


@dataclass(frozen=True)
class _SideConsensusCandidate:
    """One target band observed in both half-cell downsample phases."""

    evidence: _SideBandEvidence
    rectangle: CyanRectangleCandidate
    phase_agreement: float
    score: float
    phase_rank: int


AUTHORITY_RECTANGLE_EXPECTATIONS: dict[str, AuthorityRectangleExpectation] = {}


def _detector_uint8_image(image: np.ndarray) -> np.ndarray:
    """Convert an input frame without changing ordinary 8-bit evidence.

    Matplotlib exposes an 8-bit BMP as normalized floating point in the Lab,
    while OpenCV exposes the same file as uint8 in batch audits.  Treating the
    normalized copy as an arbitrary floating-point scientific image used to
    percentile-stretch it, so the UI and batch detector did not necessarily
    see identical pixels.  The explicit 0..1 path below keeps those two entry
    points byte-equivalent.
    """

    raw = np.asarray(image)
    if raw.ndim == 3:
        raw = cv2.cvtColor(raw, cv2.COLOR_BGR2GRAY)
    if raw.ndim != 2 or raw.size == 0:
        raise ValueError("Vision Lab target detection requires a non-empty image")
    if raw.dtype == np.uint8:
        return raw
    finite = raw[np.isfinite(raw)]
    if not finite.size:
        raise ValueError("Vision Lab target image has no finite pixels")
    finite_low = float(np.min(finite))
    finite_high = float(np.max(finite))
    if finite_low >= 0.0 and finite_high <= 1.0:
        normalized = np.nan_to_num(raw, nan=0.0, posinf=1.0, neginf=0.0)
        return np.clip(np.rint(normalized * 255.0), 0, 255).astype(np.uint8)
    low, high = np.percentile(finite, (0.5, 99.5))
    if high <= low:
        return np.zeros(raw.shape, dtype=np.uint8)
    scaled = (raw - low) * 255.0 / (high - low)
    scaled = np.nan_to_num(scaled, nan=0.0, posinf=255.0, neginf=0.0)
    return np.clip(scaled, 0, 255).astype(np.uint8)


def _area_downsample(image: np.ndarray, scale: int) -> np.ndarray:
    """Return the shared whole-frame INTER_AREA reduction for one scale."""

    if int(scale) != scale or int(scale) <= 0:
        raise ValueError("detector downsample scale must be a positive integer")
    factor = int(scale)
    return cv2.resize(
        image,
        (
            max(1, image.shape[1] // factor),
            max(1, image.shape[0] // factor),
        ),
        interpolation=cv2.INTER_AREA,
    )


def _selected_role_shape(review: dict[str, Any], role: str) -> dict[str, Any] | None:
    role_rows = (review.get("roles_in_raw_image_pixels") or {}).get(role) or ()
    if not role_rows:
        return None
    shape = role_rows[0].get("shape")
    return shape if isinstance(shape, dict) else None


def _line_y(shape: dict[str, Any]) -> float:
    return (float(shape["y1"]) + float(shape["y2"])) / 2.0


def _shape_x_extent(*shapes: dict[str, Any]) -> tuple[int, int]:
    xs = [float(shape[key]) for shape in shapes for key in ("x1", "x2")]
    return int(math.floor(min(xs))), int(math.ceil(max(xs)))


def _authority_bridge_gap(
    image: np.ndarray,
    first_edge: dict[str, Any],
    second_edge: dict[str, Any],
    polarity: str,
) -> float:
    """Measure narrow opposite-polarity interruptions inside reviewed edges."""

    top = int(math.floor(min(_line_y(first_edge), _line_y(second_edge))))
    bottom = int(math.ceil(max(_line_y(first_edge), _line_y(second_edge)))) + 1
    left, right = _shape_x_extent(first_edge, second_edge)
    top = max(0, top)
    bottom = min(image.shape[0], bottom)
    left = max(0, left)
    right = min(image.shape[1], right + 1)
    if bottom - top < 2 or right - left < 3:
        return 0.0

    reviewed_band = image[top:bottom, left:right]
    blurred = cv2.GaussianBlur(reviewed_band, (0, 0), 1.0)
    threshold, bright = cv2.threshold(
        blurred,
        0,
        255,
        cv2.THRESH_BINARY + cv2.THRESH_OTSU,
    )
    del threshold
    selected = bright > 0 if polarity == "bright" else bright == 0
    support = np.mean(selected, axis=0)
    support_u8 = np.rint(support * 255.0).astype(np.uint8)
    support_threshold, _unused = cv2.threshold(
        support_u8,
        0,
        255,
        cv2.THRESH_BINARY + cv2.THRESH_OTSU,
    )
    active = support_u8 > support_threshold
    gaps: list[int] = []
    gap_start: int | None = None
    for index, is_active in enumerate(np.append(active, True)):
        if not is_active and gap_start is None:
            gap_start = index
            continue
        if not is_active or gap_start is None:
            continue
        gap_end = index
        if gap_start > 0 and gap_end < len(active):
            width = gap_end - gap_start
            reviewed_height = bottom - top
            if 0 < width < reviewed_height:
                gaps.append(width)
        gap_start = None
    return float(max(gaps, default=0))


def _authority_side_width(
    image: np.ndarray,
    first_edge: dict[str, Any],
    second_edge: dict[str, Any],
    short_edge: dict[str, Any],
) -> float | None:
    """Measure the bright run ending at the reviewed side short edge."""

    top = int(round(min(_line_y(first_edge), _line_y(second_edge))))
    bottom = int(round(max(_line_y(first_edge), _line_y(second_edge)))) + 1
    endpoint = int(
        round((float(short_edge["x1"]) + float(short_edge["x2"])) / 2.0)
    )
    top = max(0, top)
    bottom = min(image.shape[0], bottom)
    endpoint = min(image.shape[1] - 1, max(0, endpoint))
    if bottom - top < 2:
        return None
    blurred = cv2.GaussianBlur(image, (0, 0), 1.0)
    _threshold, bright = cv2.threshold(
        blurred,
        0,
        255,
        cv2.THRESH_BINARY + cv2.THRESH_OTSU,
    )
    support = np.mean(bright[top:bottom] > 0, axis=0)
    support_u8 = np.rint(support * 255.0).astype(np.uint8)
    support_threshold, _unused = cv2.threshold(
        support_u8,
        0,
        255,
        cv2.THRESH_BINARY + cv2.THRESH_OTSU,
    )
    active = support_u8 > support_threshold
    index = endpoint
    while index >= 0 and not active[index]:
        index -= 1
    if index < 0:
        return None
    while index >= 0 and active[index]:
        index -= 1
    width = endpoint - (index + 1)
    return float(width) if width > 0 else None


def _review_record(
    active_module: Any,
    chip_name: str,
    capture_id: str,
) -> tuple[dict[str, Any], Path] | None:
    capture_path = active_module._authority_capture_path(chip_name, capture_id)
    if capture_path is None:
        return None
    review_path = capture_path / "review.json"
    try:
        review = json.loads(review_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return review, capture_path


def load_authority_rectangle_expectations(
    active_module: Any,
) -> dict[str, AuthorityRectangleExpectation]:
    """Build geometry from reviewed roles without search coordinates."""

    records: dict[tuple[str, str], tuple[dict[str, Any], Path]] = {}
    for chip_name in active_module.STRUCTURAL_ANCHOR_AUTHORITY_CHIP_ORDER:
        for capture_id in active_module.STRUCTURAL_ANCHOR_PROFILES:
            record = _review_record(active_module, chip_name, capture_id)
            if record is not None:
                records[(chip_name, capture_id)] = record

    expectations: dict[str, AuthorityRectangleExpectation] = {}
    for capture_id, profile in active_module.STRUCTURAL_ANCHOR_PROFILES.items():
        measurements: list[float] = []
        bridge_gaps: list[float] = []
        width_measurements: list[float] = []
        provenance: list[str] = []
        if profile.view == "top":
            first_role = "laser_top_long_edge_topview"
            second_role = "laser_bottom_long_edge_topview"
            polarity = "dark"
        else:
            first_role = "laser_lasing_edge_sideview"
            second_role = "laser_air_edge_sideview"
            polarity = "bright"

        for chip_name in active_module.STRUCTURAL_ANCHOR_AUTHORITY_CHIP_ORDER:
            record = records.get((chip_name, capture_id))
            if record is None:
                continue
            review, capture_path = record
            first_edge = _selected_role_shape(review, first_role)
            second_edge = _selected_role_shape(review, second_role)
            source_capture_id = capture_id

            if first_edge is None or second_edge is None:
                contract = review.get("capture_contract") or {}
                position_id = contract.get("position_id")
                target = contract.get("target")
                sibling = next(
                    (
                        (candidate_id, candidate_review, candidate_path)
                        for (candidate_chip, candidate_id), (
                            candidate_review,
                            candidate_path,
                        ) in records.items()
                        if candidate_chip == chip_name
                        and (candidate_review.get("capture_contract") or {}).get(
                            "position_id"
                        )
                        == position_id
                        and (candidate_review.get("capture_contract") or {}).get(
                            "target"
                        )
                        == target
                        and (candidate_review.get("capture_contract") or {}).get(
                            "view"
                        )
                        == "fine_top_laser"
                        and _selected_role_shape(candidate_review, first_role) is not None
                        and _selected_role_shape(candidate_review, second_role) is not None
                    ),
                    None,
                )
                if sibling is None:
                    continue
                source_capture_id, review, capture_path = sibling
                first_edge = _selected_role_shape(review, first_role)
                second_edge = _selected_role_shape(review, second_role)

            if first_edge is None or second_edge is None:
                continue
            height = abs(_line_y(second_edge) - _line_y(first_edge))
            if not (0.0 < height < active_module.STRUCTURAL_ANCHOR_IMAGE_SIZE_PX[1]):
                continue
            image = cv2.imread(
                str(capture_path / "raw_image.bmp"),
                cv2.IMREAD_GRAYSCALE,
            )
            if image is None:
                continue
            measurements.append(height)
            bridge_gaps.append(
                _authority_bridge_gap(image, first_edge, second_edge, polarity)
            )
            if profile.view == "side":
                short_edge = _selected_role_shape(
                    review,
                    "laser_short_edge_sideview",
                )
                if short_edge is not None:
                    measured_width = _authority_side_width(
                        image,
                        first_edge,
                        second_edge,
                        short_edge,
                    )
                    if measured_width is not None:
                        width_measurements.append(measured_width)
            provenance.append(
                f"{chip_name}:{source_capture_id}:revision_{int(review.get('revision', 0)):03d}"
            )

        if not measurements:
            continue
        expected_height = float(np.median(np.asarray(measurements, dtype=float)))
        observed_spread = float(
            np.max(np.abs(np.asarray(measurements, dtype=float) - expected_height))
        )
        expected_width = (
            None
            if not width_measurements
            else float(np.median(np.asarray(width_measurements, dtype=float)))
        )
        observed_width_spread = (
            0.0
            if expected_width is None
            else float(
                np.max(
                    np.abs(
                        np.asarray(width_measurements, dtype=float) - expected_width
                    )
                )
            )
        )
        expectations[capture_id] = AuthorityRectangleExpectation(
            capture_id=capture_id,
            view=profile.view,
            polarity=polarity,
            expected_height_px=expected_height,
            observed_spread_px=observed_spread,
            bridge_gap_px=float(max(bridge_gaps, default=0.0)),
            expected_width_px=expected_width,
            observed_width_spread_px=observed_width_spread,
            provenance=tuple(provenance),
        )
    return expectations


def _scaled_adaptive_mask(
    image: np.ndarray,
    polarity: str,
    *,
    scale: int = SEGMENTATION_DOWNSAMPLE,
) -> tuple[np.ndarray, float, int]:
    small = _area_downsample(image, scale)
    small = cv2.GaussianBlur(small, (0, 0), 1.0)
    threshold, bright = cv2.threshold(
        small.astype(np.uint8),
        0,
        255,
        cv2.THRESH_BINARY + cv2.THRESH_OTSU,
    )
    mask = bright if polarity == "bright" else cv2.bitwise_not(bright)
    return mask, float(threshold), scale


def _close_horizontal(
    mask: np.ndarray,
    bridge_gap_px: float,
    scale: int,
) -> np.ndarray:
    bridge = int(math.ceil(max(0.0, bridge_gap_px) / scale))
    if bridge <= 0:
        return mask
    return cv2.morphologyEx(
        mask,
        cv2.MORPH_CLOSE,
        cv2.getStructuringElement(cv2.MORPH_RECT, (bridge + 1, 1)),
    )


def _largest_dark_component(mask: np.ndarray) -> tuple[np.ndarray, int] | None:
    component_count, labels, statistics, _centroids = cv2.connectedComponentsWithStats(
        mask,
        connectivity=8,
    )
    if component_count <= 1:
        return None
    # Top-view cyan is the complete dark component that reaches the upper
    # half.  Its lower appendages remain intact; only detached lower trench
    # components are ineligible.
    eligible = [
        label
        for label in range(1, component_count)
        if int(statistics[label, cv2.CC_STAT_TOP]) < mask.shape[0] / 2.0
    ]
    if not eligible:
        return None
    upper_half = mask.shape[0] // 2
    selected_label = max(
        eligible,
        key=lambda label: int(np.count_nonzero(labels[:upper_half] == label)),
    )
    selected = np.zeros_like(mask)
    selected[labels == selected_label] = 255
    return selected, int(statistics[selected_label, cv2.CC_STAT_AREA])


def _side_bright_band_component(
    image: np.ndarray,
    bridge_gap_px: float,
) -> tuple[np.ndarray, float, int, int] | None:
    """Select a strong, vertically enclosed white region over the full frame.

    This is deliberately independent from the authority rectangle geometry.
    Every vertically enclosed white run participates.  Runs are joined only
    across interruptions allowed by the reviewed gap calibration, and the
    region with the strongest continuous dark-above/dark-below evidence wins.
    """

    bright, threshold, scale = _scaled_adaptive_mask(
        image,
        "bright",
        scale=SIDE_SEGMENTATION_DOWNSAMPLE,
    )
    prepared = _close_horizontal(bright, bridge_gap_px, scale)
    small = _area_downsample(image, scale)
    blurred = cv2.GaussianBlur(small, (0, 0), 1.0).astype(np.float32)
    vertical_gradient = cv2.Sobel(blurred, cv2.CV_32F, 0, 1, ksize=3)
    samples_by_x: list[list[tuple[int, int, int, float]]] = []
    for x in range(prepared.shape[1]):
        active = prepared[:, x] > 0
        column: list[tuple[int, int, int, float]] = []
        run_start: int | None = None
        for y, is_active in enumerate(np.append(active, False)):
            if is_active and run_start is None:
                run_start = y
                continue
            if is_active or run_start is None:
                continue
            run_end = y
            if run_start > 0 and run_end < prepared.shape[0]:
                score = max(
                    0.0,
                    float(
                        vertical_gradient[run_start, x]
                        - vertical_gradient[run_end, x]
                    ),
                )
                column.append((x, run_start, run_end, score))
            run_start = None
        samples_by_x.append(column)

    maximum_gap = max(
        1,
        int(math.ceil(max(0.0, bridge_gap_px) / scale)) + 1,
    )
    tracks: list[list[tuple[int, int, int, float]]] = []
    active_tracks: list[int] = []
    for x, samples in enumerate(samples_by_x):
        live = [
            index
            for index in active_tracks
            if x - tracks[index][-1][0] <= maximum_gap
        ]
        matches: list[tuple[float, int, int]] = []
        for track_index in live:
            _old_x, old_top, old_bottom, _old_score = tracks[track_index][-1]
            old_span = old_bottom - old_top
            for sample_index, (_x, top, bottom, _score) in enumerate(samples):
                span = bottom - top
                overlap = max(0, min(old_bottom, bottom) - max(old_top, top))
                if overlap <= 0:
                    continue
                overlap_fraction = overlap / float(max(1, min(old_span, span)))
                matches.append((-overlap_fraction, track_index, sample_index))
        used_tracks: set[int] = set()
        used_samples: set[int] = set()
        for _distance, track_index, sample_index in sorted(matches):
            if track_index in used_tracks or sample_index in used_samples:
                continue
            tracks[track_index].append(samples[sample_index])
            used_tracks.add(track_index)
            used_samples.add(sample_index)
        for sample_index, sample in enumerate(samples):
            if sample_index in used_samples:
                continue
            tracks.append([sample])
            used_tracks.add(len(tracks) - 1)
        active_tracks = list(dict.fromkeys([*used_tracks, *live]))
    if not tracks:
        return None

    def track_rank(rows: list[tuple[int, int, int, float]]):
        xs = np.asarray([row[0] for row in rows], dtype=float)
        tops = np.asarray([row[1] for row in rows], dtype=float)
        bottoms = np.asarray([row[2] for row in rows], dtype=float)
        x_span = max(1.0, float(xs[-1] - xs[0] + 1.0))
        continuity = len(np.unique(xs)) / x_span
        boundary_evidence = sum(row[3] for row in rows) * continuity
        enclosed_area = sum(row[2] - row[1] for row in rows)
        return boundary_evidence, enclosed_area, len(rows)

    track = max(
        tracks,
        key=track_rank,
    )
    if len(track) < 2:
        return None

    component = np.zeros_like(prepared)
    for x, top, bottom, _score in track:
        component[top:bottom, x] = prepared[top:bottom, x]
    component = _close_horizontal(component, bridge_gap_px, scale)
    area = int(np.count_nonzero(component))
    if area <= 0:
        return None
    return (
        component,
        threshold,
        scale,
        area,
    )


def _calibrated_side_bright_band_evidence(
    image: np.ndarray,
    expectation: AuthorityRectangleExpectation,
    *,
    small_image: np.ndarray | None = None,
) -> tuple[_SideBandEvidence, ...]:
    """Enumerate reviewed-height enclosed white bands over the full frame."""

    scale = SIDE_SEGMENTATION_DOWNSAMPLE
    expected_size = (
        max(1, image.shape[1] // scale),
        max(1, image.shape[0] // scale),
    )
    if small_image is None or tuple(small_image.shape[::-1]) != expected_size:
        small = _area_downsample(image, scale)
    else:
        small = np.asarray(small_image, dtype=np.uint8)
    blurred_u8 = cv2.GaussianBlur(small, (0, 0), 1.0)
    threshold, bright = cv2.threshold(
        blurred_u8,
        0,
        255,
        cv2.THRESH_BINARY + cv2.THRESH_OTSU,
    )
    blurred = blurred_u8.astype(np.float32)
    vertical_gradient = cv2.Sobel(blurred, cv2.CV_32F, 0, 1, ksize=3)
    horizontal_gradient = cv2.Sobel(blurred, cv2.CV_32F, 1, 0, ksize=3)
    minimum_span = max(
        1,
        int(
            math.floor(
                (expectation.expected_height_px - expectation.observed_spread_px)
                / scale
            )
        ),
    )
    maximum_span = max(
        minimum_span,
        int(
            math.ceil(
                (expectation.expected_height_px + expectation.observed_spread_px)
                / scale
            )
        ),
    )

    candidate_batches: list[np.ndarray] = []
    for span in range(minimum_span, maximum_span + 1):
        if span >= bright.shape[0]:
            continue
        pair_scores = vertical_gradient[:-span] - vertical_gradient[span:]
        if not pair_scores.size:
            continue
        before = np.vstack(
            (
                np.full((1, pair_scores.shape[1]), -np.inf, dtype=np.float32),
                pair_scores[:-1],
            )
        )
        after = np.vstack(
            (
                pair_scores[1:],
                np.full((1, pair_scores.shape[1]), -np.inf, dtype=np.float32),
            )
        )
        tops, xs = np.nonzero(
            (pair_scores > 0.0)
            & (pair_scores >= before)
            & (pair_scores > after)
        )
        if not len(xs):
            continue
        candidate_batches.append(
            np.column_stack(
                (
                    xs,
                    tops,
                    np.full_like(xs, span),
                    pair_scores[tops, xs],
                )
            )
        )
    if not candidate_batches:
        return ()

    candidates = np.vstack(candidate_batches)
    # Keep the strongest span for each (X, top) coordinate without a Python
    # loop over every pixel/span combination.
    order = np.lexsort((-candidates[:, 3], candidates[:, 1], candidates[:, 0]))
    candidates = candidates[order]
    coordinate_keys = (
        candidates[:, 0].astype(np.int64) * bright.shape[0]
        + candidates[:, 1].astype(np.int64)
    )
    keep = np.r_[True, coordinate_keys[1:] != coordinate_keys[:-1]]
    candidates = candidates[keep]

    score_values = np.clip(
        candidates[:, 3],
        0.0,
        float(np.iinfo(np.uint16).max),
    ).astype(np.uint16)
    score_threshold, _unused = cv2.threshold(
        score_values.reshape(-1, 1),
        0,
        np.iinfo(np.uint16).max,
        cv2.THRESH_BINARY + cv2.THRESH_OTSU,
    )
    candidates = candidates[candidates[:, 3] >= score_threshold]
    samples_by_x: list[list[tuple[int, int, int, float]]] = [
        [] for _x in range(bright.shape[1])
    ]
    for x, top, span, score in candidates:
        samples_by_x[int(x)].append(
            (int(x), int(top), int(span), float(score))
        )

    vertical_tolerance = max(
        1,
        int(math.ceil(expectation.observed_spread_px / scale)) + 1,
    )
    maximum_gap = max(
        1,
        int(math.ceil(expectation.bridge_gap_px / scale)) + 1,
    )
    tracks: list[list[tuple[int, int, int, float]]] = []
    active_tracks: list[int] = []
    for x, samples in enumerate(samples_by_x):
        live = [
            index
            for index in active_tracks
            if x - tracks[index][-1][0] <= maximum_gap
        ]
        matches: list[tuple[float, float, int, int]] = []
        for track_index in live:
            _old_x, old_top, old_span, _old_score = tracks[track_index][-1]
            for sample_index, (_x, top, span, _score) in enumerate(samples):
                if (
                    abs(top - old_top) <= vertical_tolerance
                    and abs(span - old_span) <= vertical_tolerance
                ):
                    matches.append(
                        (
                            abs(top - old_top) + abs(span - old_span),
                            -_score,
                            track_index,
                            sample_index,
                        )
                    )
        used_tracks: set[int] = set()
        used_samples: set[int] = set()
        for _distance, _negative_score, track_index, sample_index in sorted(matches):
            if track_index in used_tracks or sample_index in used_samples:
                continue
            tracks[track_index].append(samples[sample_index])
            used_tracks.add(track_index)
            used_samples.add(sample_index)
        for sample_index, sample in enumerate(samples):
            if sample_index in used_samples:
                continue
            tracks.append([sample])
            used_tracks.add(len(tracks) - 1)
        active_tracks = list(dict.fromkeys([*used_tracks, *live]))

    tracks = [rows for rows in tracks if len(rows) >= 2]
    if not tracks:
        return ()

    def track_rank(rows: list[tuple[int, int, int, float]]):
        width_px = float((rows[-1][0] - rows[0][0]) * scale)
        total_edge_evidence = sum(row[3] for row in rows)
        mean_edge_evidence = total_edge_evidence / float(len(rows))
        endpoint_x = rows[-1][0]
        endpoint_top = rows[-1][1]
        endpoint_bottom = min(
            horizontal_gradient.shape[0],
            endpoint_top + rows[-1][2],
        )
        endpoint_evidence = (
            0.0
            if endpoint_x >= horizontal_gradient.shape[1] - 1
            else float(
                np.mean(
                    np.abs(
                        horizontal_gradient[
                            endpoint_top:endpoint_bottom,
                            max(0, endpoint_x - 1) : endpoint_x + 2,
                        ]
                    )
                )
            )
        )
        below_dark_support_rows: list[float] = []
        for x, top, span, _score in rows:
            bottom = min(bright.shape[0], top + span)
            strip = max(1, span // 4)
            below = bright[bottom : min(bright.shape[0], bottom + strip), x]
            if below.size:
                below_dark_support_rows.append(float(np.mean(below == 0)))
        below_dark_support = (
            float(np.mean(below_dark_support_rows))
            if below_dark_support_rows
            else 0.0
        )
        # A side overhang is a bright band with dark material directly below.
        # Blend that translation-invariant relation with calibrated width so a
        # tiny enclosed speck cannot win merely by having perfect dark support.
        if expectation.expected_width_px is None:
            return (
                1.0 - below_dark_support,
                -mean_edge_evidence,
                -endpoint_evidence,
                -width_px,
                -total_edge_evidence,
            )
        width_uncertainty = max(
            float(scale),
            expectation.observed_width_spread_px
            + expectation.bridge_gap_px
            + scale,
        )
        width_error = abs(width_px - expectation.expected_width_px)
        endpoint_per_width_error = endpoint_evidence / (float(scale) + width_error)
        edge_per_relative_width_error = mean_edge_evidence / (
            1.0 + width_error / expectation.expected_width_px
        )
        return (
            width_error / width_uncertainty
            + 2.0 * (1.0 - below_dark_support),
            -edge_per_relative_width_error,
            -endpoint_per_width_error,
            -total_edge_evidence,
            -width_px,
            -below_dark_support,
        )

    evidence_rows: list[_SideBandEvidence] = []
    for rank_key, track in sorted((track_rank(track), track) for track in tracks)[:16]:
        selected = np.zeros_like(bright)
        for x, top, span, _score in track:
            selected[top : top + span, x] = 255
        selected = _close_horizontal(
            selected,
            expectation.bridge_gap_px,
            scale,
        )
        area = int(np.count_nonzero(selected))
        if area <= 0:
            continue
        xs = np.asarray([row[0] for row in track], dtype=float)
        tops = np.asarray([row[1] for row in track], dtype=float)
        bottoms = np.asarray([row[1] + row[2] for row in track], dtype=float)
        top = float(np.median(tops) * scale)
        bottom = float(np.median(bottoms) * scale)
        left = float(xs[0] * scale)
        right = float(min(image.shape[1] - 1, (xs[-1] + 1.0) * scale))
        if right <= left or bottom <= top:
            continue
        expected_samples = max(1, int(round((xs[-1] - xs[0]) + 1.0)))
        support = min(1.0, len(np.unique(xs)) / float(expected_samples))
        height_error = abs((bottom - top) - expectation.expected_height_px)
        flatness = float(
            np.median(np.abs(tops - np.median(tops)) + np.abs(bottoms - np.median(bottoms)))
            * scale
        )
        uncertainty = float(scale) + expectation.observed_spread_px
        candidate = CyanRectangleCandidate(
            bounds=(left, top, right, bottom),
            contour_index=0,
            support_fraction=support,
            height_error_px=height_error,
            flatness_px=flatness,
            score=float(
                support
                / (
                    1.0
                    + height_error / max(1.0, uncertainty)
                    + flatness / max(1.0, uncertainty)
                )
            ),
        )
        evidence_rows.append(
            _SideBandEvidence(
                mask=selected,
                threshold=float(threshold),
                scale=scale,
                area=area,
                candidate=candidate,
                rank_key=tuple(float(value) for value in rank_key),
            )
        )
    return tuple(evidence_rows)


def _calibrated_side_bright_band_component(
    image: np.ndarray,
    expectation: AuthorityRectangleExpectation,
    *,
    small_image: np.ndarray | None = None,
) -> tuple[np.ndarray, float, int, int] | None:
    """Return the strongest independently segmented calibrated bright band."""

    evidence = _calibrated_side_bright_band_evidence(
        image,
        expectation,
        small_image=small_image,
    )
    if not evidence:
        return None
    selected = evidence[0]
    return selected.mask, selected.threshold, selected.scale, selected.area


def _side_candidates_represent_same_target(
    first: tuple[float, float, float, float],
    second: tuple[float, float, float, float],
    expectation: AuthorityRectangleExpectation,
) -> bool:
    """Compare observed top, bottom, and right edges; left may be occluded."""

    vertical_tolerance = max(
        16.0,
        2.0 * (expectation.observed_spread_px + SIDE_SEGMENTATION_DOWNSAMPLE),
    )
    endpoint_tolerance = max(
        24.0,
        0.12 * float(expectation.expected_width_px or expectation.expected_height_px),
        0.35 * expectation.observed_width_spread_px,
    )
    return (
        abs(first[1] - second[1]) <= vertical_tolerance
        and abs(first[3] - second[3]) <= vertical_tolerance
        and abs(first[2] - second[2]) <= endpoint_tolerance
    )


def _side_phase_agreement(
    first: tuple[float, float, float, float],
    second: tuple[float, float, float, float],
    expectation: AuthorityRectangleExpectation,
) -> float:
    """Score the same target edges under two half-cell sampling phases."""

    vertical_scale = max(8.0, expectation.observed_spread_px + 8.0)
    endpoint_scale = max(
        24.0,
        0.12 * float(expectation.expected_width_px or expectation.expected_height_px),
        0.35 * expectation.observed_width_spread_px,
    )
    left_scale = max(
        endpoint_scale,
        0.25 * float(expectation.expected_width_px or expectation.expected_height_px),
    )
    top_score = math.exp(-abs(first[1] - second[1]) / vertical_scale)
    bottom_score = math.exp(-abs(first[3] - second[3]) / vertical_scale)
    endpoint_score = math.exp(-abs(first[2] - second[2]) / endpoint_scale)
    left_score = math.exp(-abs(first[0] - second[0]) / left_scale)
    return float(
        0.92 * (top_score + bottom_score + endpoint_score) / 3.0
        + 0.08 * left_score
    )


def _independent_side_band_consensus(
    image: np.ndarray,
    expectation: AuthorityRectangleExpectation,
    *,
    small_image: np.ndarray | None = None,
) -> tuple[
    _SideConsensusCandidate | None,
    tuple[_SideConsensusCandidate, ...],
    float | None,
]:
    """Rank target bands that survive a second phase of the same camera frame.

    The second pass translates the pixels by half of one 4x sampling cell and
    maps its result back.  It is a computational robustness check, not another
    acquisition or machine scan.
    """

    base_evidence = _calibrated_side_bright_band_evidence(
        image,
        expectation,
        small_image=small_image,
    )
    if not base_evidence:
        return None, (), None
    shift = int(SIDE_PHASE_SHIFT_PX)
    shifted = cv2.warpAffine(
        np.asarray(image, dtype=np.uint8),
        np.float32(((1.0, 0.0, shift), (0.0, 1.0, shift))),
        (int(image.shape[1]), int(image.shape[0])),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_REFLECT_101,
    )
    shifted_evidence = _calibrated_side_bright_band_evidence(
        shifted,
        expectation,
    )
    if not shifted_evidence:
        return None, (), None

    phase_rectangles: list[CyanRectangleCandidate] = []
    for evidence in shifted_evidence:
        refined = refine_side_rectangle_to_intensity_edge(
            shifted,
            evidence.candidate,
            expectation,
        )
        left, top, right, bottom = refined.bounds
        phase_rectangles.append(
            replace(
                refined,
                bounds=(left - shift, top - shift, right - shift, bottom - shift),
            )
        )

    ranked: list[_SideConsensusCandidate] = []
    for base_rank, evidence in enumerate(base_evidence):
        refined = refine_side_rectangle_to_intensity_edge(
            image,
            evidence.candidate,
            expectation,
        )
        phase_rows = [
            (
                _side_phase_agreement(
                    refined.bounds,
                    phase_rectangle.bounds,
                    expectation,
                ),
                phase_rank,
            )
            for phase_rank, phase_rectangle in enumerate(phase_rectangles)
            if _side_candidates_represent_same_target(
                refined.bounds,
                phase_rectangle.bounds,
                expectation,
            )
        ]
        if not phase_rows:
            continue
        phase_agreement, phase_rank = max(
            phase_rows,
            key=lambda row: (row[0], -row[1]),
        )
        if phase_agreement < SIDE_PHASE_MIN_AGREEMENT:
            continue
        score = float(
            phase_agreement
            - 0.012 * base_rank
            - 0.006 * phase_rank
        )
        ranked.append(
            _SideConsensusCandidate(
                evidence=evidence,
                rectangle=replace(
                    refined,
                    score=score,
                ),
                phase_agreement=float(phase_agreement),
                score=score,
                phase_rank=int(phase_rank),
            )
        )
    ranked.sort(key=lambda row: row.score, reverse=True)
    distinct: list[_SideConsensusCandidate] = []
    for candidate in ranked:
        if any(
            _side_candidates_represent_same_target(
                candidate.rectangle.bounds,
                previous.rectangle.bounds,
                expectation,
            )
            for previous in distinct
        ):
            continue
        distinct.append(candidate)
    if not distinct:
        return None, (), None
    margin = (
        float(distinct[0].score - distinct[1].score)
        if len(distinct) > 1
        else None
    )
    return distinct[0], tuple(distinct), margin


def _side_target_cyan_region(
    selection: _SideConsensusCandidate | _SideBandEvidence,
) -> SegmentedCyanRegion | None:
    """Render only the independently observed target band as cyan."""

    evidence = selection.evidence if isinstance(selection, _SideConsensusCandidate) else selection
    contours = _mask_contours(evidence.mask, evidence.scale, external_only=True)
    if not contours:
        return None
    return SegmentedCyanRegion(
        contours=contours,
        threshold=float(evidence.threshold),
        area_fraction=float(evidence.area) / float(evidence.mask.size),
        sampled_mask=evidence.mask,
        sample_scale=evidence.scale,
    )


def _mask_contours(
    selected: np.ndarray,
    scale: int,
    *,
    external_only: bool = False,
) -> tuple[tuple[tuple[float, float], ...], ...]:
    raw_contours, _hierarchy = cv2.findContours(
        selected,
        cv2.RETR_EXTERNAL if external_only else cv2.RETR_LIST,
        cv2.CHAIN_APPROX_SIMPLE,
    )
    if not raw_contours:
        return ()
    contours: list[tuple[tuple[float, float], ...]] = []
    for contour in sorted(raw_contours, key=cv2.contourArea, reverse=True):
        points = tuple(
            (float(point[0][0] * scale), float(point[0][1] * scale))
            for point in contour
        )
        if len(points) >= 3:
            contours.append((*points, points[0]))
    return tuple(contours)


def _side_context_values(profile: dict[str, Any]) -> dict[str, Any]:
    """Return validated relational calibration for trench-relative side tasks."""

    raw = profile.get("side_context") or {}
    values: dict[str, Any] = {
        "reference_feature": str(raw.get("reference_feature") or "edge_pair"),
        "expected_pair_gap_height_ratio": float(
            raw["expected_pair_gap_height_ratio"]
        ),
        "pair_gap_ratio_tolerance": float(raw["pair_gap_ratio_tolerance"]),
        "expected_laser_top_offset_height_ratio": float(
            raw["expected_laser_top_offset_height_ratio"]
        ),
        "laser_top_offset_ratio_tolerance": float(
            raw["laser_top_offset_ratio_tolerance"]
        ),
        "max_abs_slope": float(raw["max_abs_slope"]),
        "max_interruption_height_ratio": float(
            raw["max_interruption_height_ratio"]
        ),
    }
    if values["reference_feature"] == "bright_u_surface":
        values.update(
            {
                "fallback_pair_gap_height_ratio": float(
                    raw["fallback_pair_gap_height_ratio"]
                ),
                "fallback_pair_gap_ratio_tolerance": float(
                    raw["fallback_pair_gap_ratio_tolerance"]
                ),
                "fallback_laser_top_offset_height_ratio": float(
                    raw["fallback_laser_top_offset_height_ratio"]
                ),
                "fallback_laser_top_offset_ratio_tolerance": float(
                    raw["fallback_laser_top_offset_ratio_tolerance"]
                ),
                "expected_surface_to_lower_edge_height_ratio": float(
                    raw["expected_surface_to_lower_edge_height_ratio"]
                ),
                "surface_to_lower_edge_ratio_tolerance": float(
                    raw["surface_to_lower_edge_ratio_tolerance"]
                ),
            }
        )
    elif values["reference_feature"] == "bright_in_dark_surface":
        values.update(
            {
                "expected_surface_to_laser_top_height_ratio": float(
                    raw["expected_surface_to_laser_top_height_ratio"]
                ),
                "surface_to_laser_top_ratio_tolerance": float(
                    raw["surface_to_laser_top_ratio_tolerance"]
                ),
            }
        )
    return values


def _side_local_maximum_rows(scores: np.ndarray, limit: int = 18) -> tuple[int, ...]:
    rows = [
        row
        for row in range(4, int(scores.size) - 4)
        if float(scores[row]) >= float(np.max(scores[row - 4 : row + 5]))
    ]
    return tuple(sorted(rows, key=lambda row: float(scores[row]), reverse=True)[:limit])


def _fit_side_reference_line(
    signed_gradient: np.ndarray,
    center_row: int,
    *,
    expected_height: float,
    max_abs_slope: float,
) -> _SideReferenceLine | None:
    """Fit a robust line through the strongest same-polarity edge per column."""

    height, width = signed_gradient.shape
    center_x = 0.5 * float(width - 1)
    radius = max(
        4,
        int(math.ceil(0.55 * expected_height + max_abs_slope * center_x)),
    )
    top = max(0, int(center_row) - radius)
    bottom = min(height, int(center_row) + radius + 1)
    if bottom - top < 3:
        return None
    window = np.maximum(signed_gradient[top:bottom], 0.0)
    offsets = np.argmax(window, axis=0)
    strengths = window[offsets, np.arange(width)]
    finite = strengths[np.isfinite(strengths)]
    if finite.size < max(12, width // 8) or float(np.max(finite)) <= 0.0:
        return None
    threshold = max(
        4.0,
        float(np.percentile(finite, 62.0)),
        0.12 * float(np.max(finite)),
    )
    keep = strengths >= threshold
    xs = np.arange(width, dtype=np.float64)
    ys = (top + offsets).astype(np.float64)
    tolerance = max(1.5, 0.22 * float(expected_height))
    for _iteration in range(4):
        if int(np.count_nonzero(keep)) < max(12, width // 10):
            return None
        coefficients = np.polyfit(
            xs[keep],
            ys[keep],
            1,
            w=np.sqrt(np.maximum(strengths[keep], 1.0)),
        )
        residuals = np.abs(ys - np.polyval(coefficients, xs))
        updated = (strengths >= threshold) & (residuals <= tolerance)
        if np.array_equal(updated, keep):
            break
        keep = updated
    slope = float(coefficients[0])
    if abs(slope) > max_abs_slope:
        return None
    support = float(np.count_nonzero(keep)) / float(width)
    if support < 0.18:
        return None
    intercept = float(coefficients[1])
    return _SideReferenceLine(
        slope=slope,
        intercept=intercept,
        support_fraction=support,
        strength=float(np.mean(strengths[keep])),
    )


def _trench_column_contrast(
    small: np.ndarray,
    upper: _SideReferenceLine,
    lower: _SideReferenceLine,
) -> np.ndarray:
    """Measure dark-between-lines evidence against both adjacent image sides."""

    height, width = small.shape
    xs = np.arange(width, dtype=np.float64)
    upper_y = np.rint(upper.y_at(xs)).astype(int)
    lower_y = np.rint(lower.y_at(xs)).astype(int)
    contrast = np.zeros(width, dtype=np.float32)
    for x in range(width):
        first = max(0, min(height - 1, int(upper_y[x])))
        second = max(first + 1, min(height, int(lower_y[x])))
        gap = second - first
        strip = max(1, gap // 3)
        above = small[max(0, first - strip) : first, x]
        inside = small[first:second, x]
        below = small[second : min(height, second + strip), x]
        if not above.size or not inside.size or not below.size:
            continue
        contrast[x] = max(
            0.0,
            min(
                float(np.mean(above) - np.mean(inside)),
                float(np.mean(below) - np.mean(inside)),
            ),
        )
    return contrast


def _detect_trench_pairs(
    small: np.ndarray,
    vertical_gradient: np.ndarray,
    *,
    expected_height: float,
    context: dict[str, float],
) -> tuple[_TrenchPair, ...]:
    """Detect dark horizontal chip bands as negative/positive edge pairs."""

    width = small.shape[1]
    coverage = max(1, int(round(0.20 * width)))

    def row_scores(values: np.ndarray) -> np.ndarray:
        positive = np.maximum(values, 0.0)
        return np.mean(
            np.partition(positive, -coverage, axis=1)[:, -coverage:],
            axis=1,
        )

    upper_scores = row_scores(-vertical_gradient)
    lower_scores = row_scores(vertical_gradient)
    upper_rows = _side_local_maximum_rows(upper_scores)
    lower_rows = _side_local_maximum_rows(lower_scores)
    max_slope = context["max_abs_slope"]
    upper_lines = {
        row: _fit_side_reference_line(
            -vertical_gradient,
            row,
            expected_height=expected_height,
            max_abs_slope=max_slope,
        )
        for row in upper_rows
    }
    lower_lines = {
        row: _fit_side_reference_line(
            vertical_gradient,
            row,
            expected_height=expected_height,
            max_abs_slope=max_slope,
        )
        for row in lower_rows
    }
    expected_gap = context["expected_pair_gap_height_ratio"]
    gap_tolerance = context["pair_gap_ratio_tolerance"]
    minimum_gap = max(2.0, (expected_gap - gap_tolerance) * expected_height)
    maximum_gap = (expected_gap + gap_tolerance) * expected_height
    center_x = 0.5 * float(width - 1)
    pairs: list[_TrenchPair] = []
    for upper_row, upper in upper_lines.items():
        if upper is None:
            continue
        for lower_row, lower in lower_lines.items():
            if lower is None:
                continue
            gap = float(lower.y_at(center_x) - upper.y_at(center_x))
            if not minimum_gap <= gap <= maximum_gap:
                continue
            if abs(lower.slope - upper.slope) > max(0.012, 0.5 * max_slope):
                continue
            column_contrast = _trench_column_contrast(small, upper, lower)
            contrast_threshold = max(3.0, 0.10 * float(np.std(small)))
            support = float(np.mean(column_contrast >= contrast_threshold))
            positive = column_contrast[column_contrast > 0.0]
            contrast = 0.0 if not positive.size else float(np.mean(positive)) / 255.0
            if support < 0.12 or contrast < 0.015:
                continue
            gap_fit = max(0.0, 1.0 - abs(gap / expected_height - expected_gap) / gap_tolerance)
            line_support = 0.5 * (
                upper.support_fraction + lower.support_fraction
            )
            line_strength = min(1.0, (upper.strength + lower.strength) / 700.0)
            contrast_score = min(1.0, contrast / 0.22)
            score = (
                0.27 * support
                + 0.23 * contrast_score
                + 0.20 * line_support
                + 0.18 * line_strength
                + 0.12 * gap_fit
            )
            pairs.append(
                _TrenchPair(
                    upper=upper,
                    lower=lower,
                    support_fraction=support,
                    contrast=contrast,
                    score=float(score),
                )
            )
    return tuple(sorted(pairs, key=lambda pair: pair.score, reverse=True)[:12])


def _shift_side_reference_line(
    line: _SideReferenceLine,
    delta_y: float,
) -> _SideReferenceLine:
    return _SideReferenceLine(
        slope=line.slope,
        intercept=line.intercept + float(delta_y),
        support_fraction=line.support_fraction,
        strength=line.strength,
    )


def _detect_bright_chip_surfaces(
    small: np.ndarray,
    *,
    expected_height: float,
    context: dict[str, Any],
) -> tuple[_TrenchPair, ...]:
    """Find a thin U/notch horizon embedded in the bright chip field.

    A mirror edge is also long and horizontal, but it has dark material on one
    side.  The chip-surface horizon is a thin dark trace with bright white
    structure on both sides, plus upward notch evidence where it is visible.
    """

    height, width = small.shape
    distance = max(4, int(round(0.75 * expected_height)))
    if height <= 2 * distance + 6:
        return ()
    local_white = cv2.boxFilter(
        small,
        cv2.CV_32F,
        (1, 2 * distance + 1),
        normalize=True,
    )
    dark_trace = np.maximum(local_white - small, 0.0)
    bright_floor = max(150.0, 0.72 * float(np.percentile(small, 75.0)))
    contrast_floor = max(6.0, 0.055 * float(np.std(small)))
    row_scores = np.zeros(height, dtype=np.float32)
    row_support = np.zeros(height, dtype=np.float32)
    for row in range(distance + 2, height - distance - 2):
        center = np.mean(small[row - 1 : row + 2], axis=0)
        above = np.mean(small[row - distance : row - distance // 2], axis=0)
        below = np.mean(small[row + distance // 2 : row + distance], axis=0)
        contrast = np.minimum(above - center, below - center)
        active = (
            (above >= bright_floor)
            & (below >= bright_floor)
            & (contrast >= contrast_floor)
        )
        support = float(np.mean(active))
        if support < 0.045:
            continue
        strongest_count = max(1, width // 5)
        strongest = np.partition(np.maximum(contrast, 0.0), -strongest_count)[
            -strongest_count:
        ]
        row_support[row] = support
        row_scores[row] = float(np.mean(strongest)) * (
            0.30 + min(1.0, support / 0.20)
        )

    rows = _side_local_maximum_rows(row_scores, limit=24)
    candidates: list[_TrenchPair] = []
    xs = np.arange(width, dtype=np.int32)
    rise = max(5, int(round(3.2 * expected_height)))
    for row in rows:
        if row_scores[row] <= 0.0:
            continue
        line = _fit_side_reference_line(
            dark_trace,
            row,
            expected_height=expected_height,
            max_abs_slope=context["max_abs_slope"],
        )
        if line is None:
            continue
        line_rows = np.rint(line.y_at(xs)).astype(np.int32)
        valid = (
            (line_rows >= distance + 1)
            & (line_rows < height - distance - 1)
        )
        if int(np.count_nonzero(valid)) < max(12, width // 10):
            continue
        valid_x = xs[valid]
        valid_y = line_rows[valid]
        above = small[valid_y - distance, valid_x]
        below = small[valid_y + distance, valid_x]
        center = small[valid_y, valid_x]
        contrast = np.minimum(above - center, below - center)
        supported = (
            (above >= bright_floor)
            & (below >= bright_floor)
            & (contrast >= contrast_floor)
        )
        support = float(np.count_nonzero(supported)) / float(width)
        if support < 0.055:
            continue
        white_score = min(
            1.0,
            float(np.mean(np.minimum(above[supported], below[supported]))) / 235.0,
        )
        contrast_score = min(1.0, float(np.mean(contrast[supported])) / 90.0)

        elevated = np.zeros(width, dtype=bool)
        for x in valid_x:
            baseline = int(line_rows[x])
            top = max(0, baseline - rise)
            stop = max(top + 1, baseline - max(2, int(0.40 * expected_height)))
            column = dark_trace[top:stop, x]
            elevated[x] = bool(
                column.size and float(np.max(column)) >= max(10.0, 1.25 * contrast_floor)
            )
        elevated = _close_boolean_runs(
            elevated,
            max(1, int(round(0.60 * expected_height))),
        )
        notch_support = float(np.mean(elevated))
        notch_score = min(1.0, notch_support / 0.16)
        score = (
            0.34 * support
            + 0.26 * contrast_score
            + 0.22 * white_score
            + 0.12 * notch_score
            + 0.06 * min(1.0, line.support_fraction / 0.35)
        )
        candidates.append(
            _TrenchPair(
                upper=_shift_side_reference_line(line, -1.0),
                lower=_shift_side_reference_line(line, 1.0),
                support_fraction=support,
                contrast=float(np.mean(contrast[supported])) / 255.0,
                score=float(score),
            )
        )
    ranked = sorted(candidates, key=lambda candidate: candidate.score, reverse=True)
    deduplicated: list[_TrenchPair] = []
    center_x = 0.5 * float(width - 1)
    for candidate in ranked:
        candidate_y = float(candidate.lower.y_at(center_x))
        if any(
            abs(candidate_y - float(previous.lower.y_at(center_x)))
            < max(3.0, 0.55 * expected_height)
            for previous in deduplicated
        ):
            continue
        deduplicated.append(candidate)
        if len(deduplicated) >= 12:
            break
    return tuple(deduplicated)


def _associate_chip_surface_with_lower_edge(
    small: np.ndarray,
    surfaces: tuple[_TrenchPair, ...],
    lower_edges: tuple[_TrenchPair, ...],
    *,
    expected_height: float,
    context: dict[str, Any],
) -> tuple[tuple[_TrenchPair, _TrenchPair], ...]:
    """Associate a bright-field U horizon with the chip's lower mirror edge."""

    height, width = small.shape
    xs = np.arange(width, dtype=np.int32)
    center_x = 0.5 * float(width - 1)
    expected_gap = context["expected_surface_to_lower_edge_height_ratio"]
    gap_tolerance = context["surface_to_lower_edge_ratio_tolerance"]
    associations: list[tuple[float, _TrenchPair, _TrenchPair]] = []
    for surface in surfaces:
        surface_center = float(surface.lower.y_at(center_x))
        for lower_edge in lower_edges:
            lower_center = float(lower_edge.upper.y_at(center_x))
            gap_ratio = (lower_center - surface_center) / expected_height
            if abs(gap_ratio - expected_gap) > gap_tolerance:
                continue
            surface_rows = np.rint(surface.lower.y_at(xs)).astype(np.int32)
            lower_rows = np.rint(lower_edge.upper.y_at(xs)).astype(np.int32)
            valid = (
                (surface_rows >= 0)
                & (lower_rows < height)
                & (lower_rows - surface_rows >= max(3, int(expected_height)))
            )
            bright_columns: list[float] = []
            for x in xs[valid]:
                top = int(surface_rows[x]) + 1
                bottom = int(lower_rows[x])
                if bottom > top:
                    bright_columns.append(float(np.mean(small[top:bottom, x])))
            if not bright_columns:
                continue
            white_support = float(np.mean(np.asarray(bright_columns) >= 150.0))
            if white_support < 0.12:
                continue
            gap_fit = max(0.0, 1.0 - abs(gap_ratio - expected_gap) / gap_tolerance)
            score = (
                0.38 * surface.score
                + 0.34 * lower_edge.score
                + 0.18 * white_support
                + 0.10 * gap_fit
            )
            associated_edge = _TrenchPair(
                upper=lower_edge.upper,
                lower=lower_edge.lower,
                support_fraction=lower_edge.support_fraction,
                contrast=lower_edge.contrast,
                score=float(score),
            )
            associations.append((float(score), associated_edge, surface))
    associations.sort(key=lambda item: item[0], reverse=True)
    return tuple((edge, surface) for _score, edge, surface in associations[:12])


def _close_boolean_runs(active: np.ndarray, maximum_gap: int) -> np.ndarray:
    result = np.asarray(active, dtype=np.uint8)[None, :] * 255
    if maximum_gap > 0:
        result = cv2.morphologyEx(
            result,
            cv2.MORPH_CLOSE,
            cv2.getStructuringElement(cv2.MORPH_RECT, (maximum_gap + 1, 1)),
        )
    return result[0] > 0


def _boolean_runs(active: np.ndarray) -> tuple[tuple[int, int], ...]:
    runs: list[tuple[int, int]] = []
    start: int | None = None
    for index, enabled in enumerate(np.append(active, False)):
        if enabled and start is None:
            start = index
        elif not enabled and start is not None:
            runs.append((start, index))
            start = None
    return tuple(runs)


def _rectangle_iou(
    first: tuple[float, float, float, float],
    second: tuple[float, float, float, float],
) -> float:
    left = max(first[0], second[0])
    top = max(first[1], second[1])
    right = min(first[2], second[2])
    bottom = min(first[3], second[3])
    intersection = max(0.0, right - left) * max(0.0, bottom - top)
    if intersection <= 0.0:
        return 0.0
    first_area = (first[2] - first[0]) * (first[3] - first[1])
    second_area = (second[2] - second[0]) * (second[3] - second[1])
    return intersection / max(1.0, first_area + second_area - intersection)


def _trench_relative_laser_candidates(
    small: np.ndarray,
    vertical_gradient: np.ndarray,
    horizontal_gradient: np.ndarray,
    trench: _TrenchPair,
    *,
    expectation: AuthorityRectangleExpectation,
    context: dict[str, float],
    scale: int,
) -> tuple[_TrenchRelativeCandidate, ...]:
    """Find bright laser bands at a calibrated offset below one trench pair."""

    height, width = small.shape
    expected_height = expectation.expected_height_px / scale
    height_uncertainty = max(
        1.5,
        (expectation.observed_spread_px + scale) / scale,
    )
    minimum_span = max(2, int(math.floor(expected_height - height_uncertainty)))
    maximum_span = max(minimum_span, int(math.ceil(expected_height + height_uncertainty)))
    expected_offset = context["expected_laser_top_offset_height_ratio"]
    offset_tolerance = context["laser_top_offset_ratio_tolerance"]
    center_x = 0.5 * float(width - 1)
    lower_center = float(trench.lower.y_at(center_x))
    minimum_top = int(
        math.floor(lower_center + (expected_offset - offset_tolerance) * expected_height)
    )
    maximum_top = int(
        math.ceil(lower_center + (expected_offset + offset_tolerance) * expected_height)
    )
    minimum_top = max(1, minimum_top)
    maximum_top = min(height - minimum_span - 2, maximum_top)
    if maximum_top < minimum_top:
        return ()
    xs = np.arange(width, dtype=np.int32)
    maximum_gap = max(
        1,
        int(math.ceil(context["max_interruption_height_ratio"] * expected_height)),
    )
    candidates: list[_TrenchRelativeCandidate] = []
    for center_top in range(minimum_top, maximum_top + 1):
        base_top = center_top + trench.lower.slope * (xs.astype(float) - center_x)
        for span in range(minimum_span, maximum_span + 1):
            tops = np.rint(base_top).astype(np.int32)
            bottoms = tops + span
            valid = (tops >= 1) & (bottoms < height - 2)
            if int(np.count_nonzero(valid)) < max(12, width // 10):
                continue
            top_edge = np.zeros(width, dtype=np.float32)
            bottom_edge = np.zeros(width, dtype=np.float32)
            middle_brightness = np.zeros(width, dtype=np.float32)
            below_brightness = np.zeros(width, dtype=np.float32)
            valid_x = xs[valid]
            valid_top = tops[valid]
            valid_bottom = bottoms[valid]
            top_edge[valid] = np.maximum(
                vertical_gradient[valid_top, valid_x],
                0.0,
            )
            bottom_edge[valid] = np.maximum(
                -vertical_gradient[valid_bottom, valid_x],
                0.0,
            )
            middle_rows = np.minimum(height - 1, valid_top + max(1, span // 2))
            below_rows = np.minimum(height - 1, valid_bottom + max(1, span // 3))
            middle_brightness[valid] = small[middle_rows, valid_x]
            below_brightness[valid] = small[below_rows, valid_x]
            brightness_contrast = middle_brightness - below_brightness
            evidence = top_edge + bottom_edge + 1.5 * np.maximum(brightness_contrast, 0.0)
            finite = evidence[valid]
            if not finite.size or float(np.max(finite)) <= 0.0:
                continue
            evidence_threshold = max(
                8.0,
                float(np.percentile(finite, 64.0)),
                0.16 * float(np.max(finite)),
            )
            raw_active = valid & (evidence >= evidence_threshold) & (
                brightness_contrast >= -0.08 * float(np.std(small))
            )
            active = _close_boolean_runs(raw_active, maximum_gap)
            for run_start, run_stop in _boolean_runs(active):
                run_width = run_stop - run_start
                if run_width < max(3, int(math.floor(expected_height))):
                    continue
                raw_support = float(np.mean(raw_active[run_start:run_stop]))
                if raw_support < 0.20:
                    continue
                run_top = float(np.median(tops[run_start:run_stop]) * scale)
                run_bottom = float(np.median(bottoms[run_start:run_stop]) * scale)
                left = float(run_start * scale)
                right = float(min(width * scale - 1, run_stop * scale))
                candidate_height = run_bottom - run_top
                height_error = abs(candidate_height - expectation.expected_height_px)
                if height_error > expectation.observed_spread_px + 2.0 * scale:
                    continue
                offset_ratio = (
                    float(np.median(tops[run_start:run_stop]))
                    - float(np.median(trench.lower.y_at(xs[run_start:run_stop])))
                ) / expected_height
                offset_fit = max(
                    0.0,
                    1.0 - abs(offset_ratio - expected_offset) / offset_tolerance,
                )
                height_fit = max(0.0, 1.0 - height_error / (height_uncertainty * scale))
                local_contrast = np.maximum(
                    brightness_contrast[run_start:run_stop],
                    0.0,
                )
                contrast_score = min(
                    1.0,
                    float(np.mean(local_contrast)) / max(8.0, 0.30 * float(np.std(small))),
                )
                right_sample = min(width - 2, max(1, run_stop - 1))
                endpoint_rows = np.arange(
                    max(0, int(round(run_top / scale))),
                    min(height, int(round(run_bottom / scale)) + 1),
                )
                endpoint_strength = (
                    0.0
                    if not endpoint_rows.size
                    else float(
                        np.max(
                            np.maximum(
                                -horizontal_gradient[
                                    endpoint_rows,
                                    max(0, right_sample - 1) : min(width, right_sample + 2),
                                ],
                                0.0,
                            )
                        )
                    )
                )
                endpoint_score = min(1.0, endpoint_strength / 300.0)
                if endpoint_score < 0.025:
                    continue
                width_px = right - left
                if expectation.expected_width_px is None:
                    width_fit = min(1.0, width_px / max(1.0, expectation.expected_height_px))
                else:
                    width_uncertainty = max(
                        0.40 * expectation.expected_width_px,
                        2.0 * expectation.observed_width_spread_px + 2.0 * scale,
                    )
                    width_fit = max(
                        0.0,
                        1.0
                        - abs(width_px - expectation.expected_width_px) / width_uncertainty,
                    )
                edge_score = min(
                    1.0,
                    float(np.mean(evidence[run_start:run_stop])) / 420.0,
                )
                joint_score = (
                    0.25 * trench.score
                    + 0.22 * offset_fit
                    + 0.15 * raw_support
                    + 0.11 * edge_score
                    + 0.10 * contrast_score
                    + 0.08 * endpoint_score
                    + 0.05 * height_fit
                    + 0.04 * width_fit
                )
                rectangle = CyanRectangleCandidate(
                    bounds=(left, run_top, right, run_bottom),
                    contour_index=0,
                    support_fraction=raw_support,
                    height_error_px=height_error,
                    flatness_px=float(abs(trench.lower.slope) * width_px),
                    score=float(joint_score),
                )
                candidates.append(
                    _TrenchRelativeCandidate(
                        rectangle=rectangle,
                        trench=trench,
                        offset_ratio=float(offset_ratio),
                        context_score=trench.score,
                        score=float(joint_score),
                    )
                )
    ranked = sorted(candidates, key=lambda candidate: candidate.score, reverse=True)
    deduplicated: list[_TrenchRelativeCandidate] = []
    for candidate in ranked:
        if any(
            _rectangle_iou(candidate.rectangle.bounds, previous.rectangle.bounds) >= 0.62
            for previous in deduplicated
        ):
            continue
        deduplicated.append(candidate)
        if len(deduplicated) >= 16:
            break
    return tuple(deduplicated)


def _trench_context_mask(
    small: np.ndarray,
    trench: _TrenchPair,
    *,
    candidates: tuple[_TrenchRelativeCandidate, ...] = (),
    maximum_gap: int,
) -> np.ndarray:
    """Build context evidence from the observed chip ruler only.

    ``candidates`` remains an input for call-site compatibility, but candidate
    rectangles are deliberately never painted into this mask.
    """

    del candidates
    height, width = small.shape
    xs = np.arange(width, dtype=np.float64)
    upper_y = np.rint(trench.upper.y_at(xs)).astype(int)
    lower_y = np.rint(trench.lower.y_at(xs)).astype(int)
    column_contrast = _trench_column_contrast(small, trench.upper, trench.lower)
    contrast_threshold = max(2.0, 0.08 * float(np.std(small)))
    supported = _close_boolean_runs(column_contrast >= contrast_threshold, maximum_gap)
    mask = np.zeros_like(small, dtype=np.uint8)
    for x in np.flatnonzero(supported):
        top = max(0, min(height - 1, int(upper_y[x])))
        bottom = max(top + 1, min(height, int(lower_y[x])))
        mask[top:bottom, x] = 255
    return mask


def _bright_chip_context_mask(
    small: np.ndarray,
    surface: _TrenchPair,
    *,
    candidates: tuple[_TrenchRelativeCandidate, ...],
    expected_height: float,
    maximum_gap: int,
) -> np.ndarray:
    """Render observed trench-bearing chip context without target painting."""

    del candidates
    height, width = small.shape
    xs = np.arange(width, dtype=np.int32)
    surface_rows = np.rint(surface.lower.y_at(xs)).astype(np.int32)
    mask = np.zeros_like(small, dtype=np.uint8)
    local_white = cv2.boxFilter(
        small,
        cv2.CV_32F,
        (1, max(3, 2 * int(round(3.2 * expected_height)) + 1)),
        normalize=True,
    )
    dark_trace = np.maximum(local_white - small, 0.0)
    trace_threshold = max(12.0, float(np.percentile(dark_trace, 91.0)))
    baseline_supported = np.zeros(width, dtype=bool)
    for x in xs:
        baseline = int(surface_rows[x])
        top = max(0, baseline - 2)
        bottom = min(height, baseline + 3)
        baseline_supported[x] = bool(
            bottom > top
            and float(np.max(dark_trace[top:bottom, x])) >= 0.70 * trace_threshold
        )
    baseline_supported = _close_boolean_runs(
        baseline_supported,
        max(maximum_gap, int(round(8.0 * expected_height))),
    )
    baseline_half_width = max(1, int(round(0.18 * expected_height)))
    for x in np.flatnonzero(baseline_supported):
        baseline = int(surface_rows[x])
        top = max(0, baseline - baseline_half_width)
        bottom = min(height, baseline + baseline_half_width + 1)
        mask[top:bottom, x] = 255

    trace = np.zeros_like(mask)
    rise = max(4, int(round(3.2 * expected_height)))
    for x in xs:
        baseline = int(surface_rows[x])
        top = max(0, baseline - rise)
        bottom = min(height, baseline + 3)
        trace[top:bottom, x] = np.where(
            dark_trace[top:bottom, x] >= trace_threshold,
            255,
            0,
        )
    trace = cv2.dilate(trace, cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3)))
    count, labels, statistics, _centroids = cv2.connectedComponentsWithStats(
        (trace > 0).astype(np.uint8),
        connectivity=8,
    )
    clean_trace = np.zeros_like(trace)
    minimum_area = max(8, int(round(0.12 * expected_height * expected_height)))
    minimum_width = max(4, int(round(0.65 * expected_height)))
    minimum_rise = max(2, int(round(0.35 * expected_height)))
    for label in range(1, count):
        x = int(statistics[label, cv2.CC_STAT_LEFT])
        y = int(statistics[label, cv2.CC_STAT_TOP])
        component_width = int(statistics[label, cv2.CC_STAT_WIDTH])
        component_height = int(statistics[label, cv2.CC_STAT_HEIGHT])
        area = int(statistics[label, cv2.CC_STAT_AREA])
        right = min(width, x + component_width)
        local_baseline = float(np.median(surface_rows[x:right]))
        touches_surface = y + component_height >= local_baseline - 4.0
        rises_above_surface = y <= local_baseline - minimum_rise
        if (
            area >= minimum_area
            and component_width >= minimum_width
            and touches_surface
            and rises_above_surface
        ):
            clean_trace[labels == label] = 255
    mask = cv2.bitwise_or(mask, clean_trace)
    return mask


def _bright_in_dark_surface_context(
    small: np.ndarray,
    candidate: _TrenchRelativeCandidate,
    *,
    expected_height: float,
    context: dict[str, Any],
) -> tuple[np.ndarray, float] | None:
    """Find the bright chip/surface assembly containing a candidate laser."""

    height, width = small.shape
    threshold, _unused = cv2.threshold(
        small.astype(np.uint8),
        0,
        255,
        cv2.THRESH_BINARY + cv2.THRESH_OTSU,
    )
    bright = (small >= max(150.0, float(threshold))).astype(np.uint8)
    left, top, right, bottom = (
        value / SIDE_SEGMENTATION_DOWNSAMPLE
        for value in candidate.rectangle.bounds
    )
    x1 = max(0, min(width - 1, int(math.floor(left))))
    x2 = max(x1 + 1, min(width, int(math.ceil(right))))
    y1 = max(0, min(height - 1, int(math.floor(top))))
    y2 = max(y1 + 1, min(height, int(math.ceil(bottom))))
    expected_offset = context["expected_surface_to_laser_top_height_ratio"]
    offset_tolerance = context["surface_to_laser_top_ratio_tolerance"]
    candidate_width = max(1.0, right - left)
    horizontal_margin = max(4.0 * expected_height, 1.25 * candidate_width)
    roi_x1 = max(0, int(math.floor(left - 0.35 * horizontal_margin)))
    roi_x2 = min(width, int(math.ceil(right + horizontal_margin)))
    roi_y1 = max(
        0,
        int(math.floor(top - (expected_offset + offset_tolerance + 0.75) * expected_height)),
    )
    roi_y2 = min(height, int(math.ceil(bottom + expected_height)))
    roi = bright[roi_y1:roi_y2, roi_x1:roi_x2]
    if not roi.size:
        return None
    count, local_labels, statistics, _centroids = cv2.connectedComponentsWithStats(
        roi,
        connectivity=8,
    )
    ranked: list[tuple[float, int]] = []
    for label in range(1, count):
        component_x = roi_x1 + int(statistics[label, cv2.CC_STAT_LEFT])
        component_y = roi_y1 + int(statistics[label, cv2.CC_STAT_TOP])
        component_width = int(statistics[label, cv2.CC_STAT_WIDTH])
        component_height = int(statistics[label, cv2.CC_STAT_HEIGHT])
        component_area = int(statistics[label, cv2.CC_STAT_AREA])
        if component_y <= roi_y1 + 1 or component_height > 6.5 * expected_height:
            continue
        overlap = float(
            np.mean(
                local_labels[
                    max(0, y1 - roi_y1) : min(roi.shape[0], y2 - roi_y1),
                    max(0, x1 - roi_x1) : min(roi.shape[1], x2 - roi_x1),
                ]
                == label
            )
        )
        if overlap < 0.18:
            continue
        horizon_offset = (top - float(component_y)) / expected_height
        if horizon_offset < 0.45 or abs(horizon_offset - expected_offset) > offset_tolerance:
            continue
        below_top = min(height, component_y + component_height + 2)
        below_bottom = min(
            height,
            below_top + max(2, int(round(0.55 * expected_height))),
        )
        below = small[
            below_top:below_bottom,
            component_x : min(width, component_x + component_width),
        ]
        dark_below = 0.0 if not below.size else float(np.mean(below < threshold))
        if dark_below < 0.18:
            continue
        offset_fit = max(
            0.0,
            1.0 - abs(horizon_offset - expected_offset) / offset_tolerance,
        )
        density = component_area / max(1.0, float(component_width * component_height))
        width_score = min(1.0, component_width / max(1.0, 6.0 * expected_height))
        score = (
            0.32 * overlap
            + 0.24 * offset_fit
            + 0.18 * min(1.0, dark_below / 0.65)
            + 0.16 * min(1.0, density / 0.55)
            + 0.10 * width_score
        )
        ranked.append((float(score), label))
    if not ranked:
        return None
    score, label = max(ranked)
    mask = np.zeros_like(bright, dtype=np.uint8)
    mask[roi_y1:roi_y2, roi_x1:roi_x2] = np.where(
        local_labels == label,
        255,
        0,
    ).astype(np.uint8)
    return mask, score


def _side_mask_rectangle_support(
    mask: np.ndarray,
    bounds: tuple[float, float, float, float],
    *,
    scale: int,
) -> float:
    """Return the horizontal fraction of a rectangle contained in cyan."""

    left, top, right, bottom = bounds
    x1 = max(0, min(mask.shape[1] - 1, int(math.floor(left / scale))))
    x2 = max(x1 + 1, min(mask.shape[1], int(math.ceil(right / scale))))
    y1 = max(0, min(mask.shape[0] - 1, int(math.floor(top / scale))))
    y2 = max(y1 + 1, min(mask.shape[0], int(math.ceil(bottom / scale))))
    columns = mask[y1:y2, x1:x2] > 0
    if not columns.size:
        return 0.0
    return float(np.mean(np.mean(columns, axis=0) >= 0.50))


def _cyan_first_chip_horizon(
    small: np.ndarray,
    evidence: _SideBandEvidence,
    *,
    expected_height: float,
    context: dict[str, Any],
) -> tuple[np.ndarray, float, float] | None:
    """Find the chip/trench horizon above an independently segmented band."""

    height, width = small.shape
    scale = evidence.scale
    left, top, right, bottom = (
        value / scale for value in evidence.candidate.bounds
    )
    seed_left = max(0, min(width - 1, int(math.floor(left))))
    seed_right = max(seed_left + 1, min(width, int(math.ceil(right))))
    seed_top = max(1, min(height - 2, int(round(top))))
    seed_bottom = max(seed_top + 1, min(height - 1, int(round(bottom))))
    expected_offset = context["expected_laser_top_offset_height_ratio"]
    offset_tolerance = context["laser_top_offset_ratio_tolerance"]
    minimum_gap = max(0.45, expected_offset - offset_tolerance)
    maximum_gap = expected_offset + offset_tolerance
    first_row = max(4, int(math.floor(seed_top - maximum_gap * expected_height)))
    last_row = min(
        height - 5,
        int(math.ceil(seed_top - minimum_gap * expected_height)),
    )
    if last_row < first_row:
        return None

    blurred = cv2.GaussianBlur(small, (0, 0), 1.0).astype(np.float32)
    vertical_gradient = cv2.Sobel(blurred, cv2.CV_32F, 0, 1, ksize=3)
    positive = np.maximum(vertical_gradient, 0.0)
    coverage = max(
        8,
        min(
            width,
            int(round(max(0.12 * width, 0.35 * (seed_right - seed_left)))),
        ),
    )
    row_scores = np.mean(
        np.partition(positive, -coverage, axis=1)[:, -coverage:],
        axis=1,
    )
    rows = [
        row
        for row in range(first_row, last_row + 1)
        if float(row_scores[row])
        >= float(np.max(row_scores[max(first_row, row - 4) : min(last_row + 1, row + 5)]))
    ]
    rows.sort(key=lambda row: float(row_scores[row]), reverse=True)
    gradient_floor = max(6.0, 0.08 * float(np.std(small)))
    xs = np.arange(width, dtype=np.int32)
    ranked: list[tuple[float, _SideReferenceLine, np.ndarray, np.ndarray]] = []
    for row in rows[:18]:
        line = _fit_side_reference_line(
            vertical_gradient,
            row,
            expected_height=expected_height,
            max_abs_slope=context["max_abs_slope"],
        )
        if line is None:
            continue
        line_rows = np.rint(line.y_at(xs)).astype(np.int32)
        valid = (line_rows >= 2) & (line_rows < height - 2)
        strengths = np.zeros(width, dtype=np.float32)
        valid_x = xs[valid]
        valid_y = line_rows[valid]
        strengths[valid] = np.max(
            positive[
                np.clip(valid_y[:, None] + np.arange(-2, 3)[None, :], 0, height - 1),
                valid_x[:, None],
            ],
            axis=1,
        )
        seed_strengths = strengths[seed_left:seed_right]
        seed_support = float(np.mean(seed_strengths >= gradient_floor))
        if seed_support < 0.25:
            continue
        horizon_y = float(np.median(line_rows[seed_left:seed_right]))
        gap_ratio = (float(seed_top) - horizon_y) / expected_height
        if not minimum_gap <= gap_ratio <= maximum_gap:
            continue
        gap_fit = max(
            0.0,
            1.0 - abs(gap_ratio - expected_offset) / max(offset_tolerance, 1e-9),
        )
        strength_score = min(1.0, float(np.mean(seed_strengths)) / 420.0)
        score = (
            0.38 * seed_support
            + 0.27 * line.support_fraction
            + 0.20 * strength_score
            + 0.15 * gap_fit
        )
        ranked.append((float(score), line, line_rows, strengths))
    if not ranked:
        return None

    horizon_score, _line, line_rows, strengths = max(ranked, key=lambda row: row[0])
    threshold = max(150.0, evidence.threshold)
    bright = (small >= threshold).astype(np.uint8)
    band = np.zeros_like(bright)
    pad_above = max(1, int(round(0.30 * expected_height)))
    pad_below = max(1, int(round(0.60 * expected_height)))
    for x in xs:
        y1 = max(0, int(line_rows[x]) - pad_above)
        y2 = min(height, seed_bottom + pad_below)
        if y2 > y1:
            band[y1:y2, x] = bright[y1:y2, x]
    maximum_gap = max(
        1,
        int(math.ceil(context["max_interruption_height_ratio"] * expected_height)),
    )
    band = cv2.morphologyEx(
        band,
        cv2.MORPH_CLOSE,
        cv2.getStructuringElement(cv2.MORPH_RECT, (maximum_gap + 1, 1)),
    )
    count, labels, statistics, _centroids = cv2.connectedComponentsWithStats(
        band,
        connectivity=8,
    )
    selected = np.zeros_like(band)
    for label in range(1, count):
        component = labels == label
        seed_overlap = int(np.count_nonzero(component & (evidence.mask > 0)))
        x = int(statistics[label, cv2.CC_STAT_LEFT])
        y = int(statistics[label, cv2.CC_STAT_TOP])
        component_width = int(statistics[label, cv2.CC_STAT_WIDTH])
        component_height = int(statistics[label, cv2.CC_STAT_HEIGHT])
        component_right = min(width, x + component_width)
        local_horizon = float(np.median(line_rows[x:component_right]))
        crosses_horizon = (
            y <= local_horizon + pad_above
            and y + component_height >= local_horizon - pad_above
            and component_width >= max(4, int(round(expected_height)))
        )
        if seed_overlap > 0 or crosses_horizon:
            selected[component] = 255
    supported_horizon = strengths >= gradient_floor
    trace_half_height = max(1, int(round(0.12 * expected_height)))
    for x in np.flatnonzero(supported_horizon):
        y = int(line_rows[x])
        selected[max(0, y - trace_half_height) : min(height, y + trace_half_height + 1), x] = 255
    selected[evidence.mask > 0] = 255
    if int(np.count_nonzero(selected)) <= evidence.area:
        return None
    horizon_y = float(np.median(line_rows[seed_left:seed_right]) * scale)
    return selected, horizon_y, float(horizon_score)


def _cyan_first_intermediate_side_detection(
    image: np.ndarray,
    profile: dict[str, Any],
    expectation: AuthorityRectangleExpectation,
    *,
    small_image: np.ndarray | None = None,
) -> tuple[
    SegmentedCyanRegion | None,
    CyanRectangleCandidate | None,
    str | None,
    float,
    int,
    float | None,
    float,
]:
    """Select an independent target band only after chip-horizon confirmation."""

    context = _side_context_values(profile)
    evidence_rows = _calibrated_side_bright_band_evidence(
        image,
        expectation,
        small_image=small_image,
    )
    if not evidence_rows:
        return None, None, "NO_TRENCH_REFERENCE", 0.0, 0, None, 0.08
    scale = SIDE_SEGMENTATION_DOWNSAMPLE
    expected_size = (
        max(1, image.shape[1] // scale),
        max(1, image.shape[0] // scale),
    )
    if small_image is None or tuple(small_image.shape[::-1]) != expected_size:
        small = _area_downsample(image, scale)
    else:
        small = np.asarray(small_image, dtype=np.uint8)
    expected_height = expectation.expected_height_px / scale
    ranked: list[_CyanFirstSideCandidate] = []
    unsupported: list[_CyanFirstSideCandidate] = []
    for evidence in evidence_rows:
        structural = _cyan_first_chip_horizon(
            small,
            evidence,
            expected_height=expected_height,
            context=context,
        )
        if structural is None:
            continue
        _context_mask, horizon_y, horizon_score = structural
        rectangle = refine_side_rectangle_to_intensity_edge(
            image,
            evidence.candidate,
            expectation,
        )
        support = float(evidence.candidate.support_fraction)
        width = rectangle.bounds[2] - rectangle.bounds[0]
        if expectation.expected_width_px is None:
            width_fit = min(1.0, width / max(1.0, expectation.expected_height_px))
        else:
            width_uncertainty = max(
                0.40 * expectation.expected_width_px,
                2.0 * expectation.observed_width_spread_px + 2.0 * scale,
            )
            width_fit = max(
                0.0,
                1.0 - abs(width - expectation.expected_width_px) / width_uncertainty,
            )
        gap_ratio = (
            rectangle.bounds[1] - horizon_y
        ) / expectation.expected_height_px
        gap_fit = max(
            0.0,
            1.0
            - abs(
                gap_ratio
                - context["expected_laser_top_offset_height_ratio"]
            )
            / context["laser_top_offset_ratio_tolerance"],
        )
        score = (
            0.30 * horizon_score
            + 0.18 * support
            + 0.18 * evidence.candidate.score
            + 0.22 * gap_fit
            + 0.12 * width_fit
        )
        candidate = _CyanFirstSideCandidate(
            cyan_mask=evidence.mask,
            rectangle=CyanRectangleCandidate(
                bounds=rectangle.bounds,
                contour_index=rectangle.contour_index,
                support_fraction=support,
                height_error_px=rectangle.height_error_px,
                flatness_px=rectangle.flatness_px,
                score=float(score),
            ),
            horizon_y=horizon_y,
            horizon_score=horizon_score,
            cyan_support=support,
            score=float(score),
        )
        (ranked if support >= CYAN_RECTANGLE_MIN_SUPPORT_FRACTION else unsupported).append(
            candidate
        )
    candidates = ranked or unsupported
    if not candidates:
        return None, None, "NO_TRENCH_REFERENCE", 0.0, 0, None, 0.08
    candidates.sort(key=lambda candidate: candidate.score, reverse=True)
    selected = candidates[0]
    contours = _mask_contours(selected.cyan_mask, scale, external_only=True)
    if not contours:
        return None, None, "NO_TRENCH_REFERENCE", 0.0, 0, None, 0.08
    cyan = SegmentedCyanRegion(
        contours=contours,
        threshold=float(evidence_rows[0].threshold),
        area_fraction=float(np.count_nonzero(selected.cyan_mask))
        / float(selected.cyan_mask.size),
        sampled_mask=selected.cyan_mask,
        sample_scale=scale,
    )
    if not ranked:
        return (
            cyan,
            selected.rectangle,
            "YELLOW_UNSUPPORTED",
            0.0,
            len(candidates),
            None,
            0.08,
        )
    distinct = [
        candidate
        for candidate in candidates[1:]
        if _rectangle_iou(candidate.rectangle.bounds, selected.rectangle.bounds) < 0.45
    ]
    ambiguous = bool(distinct and selected.score - distinct[0].score < 0.08)
    selection_margin = (
        float(selected.score - distinct[0].score) if distinct else None
    )
    status = "OK_AMBIGUOUS" if ambiguous else "OK"
    confidence = selected.score
    if ambiguous:
        score_gap = selected.score - distinct[0].score if distinct else 0.0
        confidence *= max(0.35, score_gap / 0.08)
    return (
        cyan,
        selected.rectangle,
        status,
        float(max(0.0, min(1.0, confidence))),
        1 + len(distinct),
        selection_margin,
        0.08,
    )


def _trench_relative_side_detection(
    image: np.ndarray,
    profile: dict[str, Any],
    expectation: AuthorityRectangleExpectation,
    *,
    small_image: np.ndarray | None = None,
) -> tuple[
    SegmentedCyanRegion | None,
    CyanRectangleCandidate | None,
    str | None,
    float,
    int,
    float | None,
    float,
]:
    """Detect the target first, then use trench context only as confirmation."""

    scale = SIDE_SEGMENTATION_DOWNSAMPLE
    expected_size = (
        max(1, image.shape[1] // scale),
        max(1, image.shape[0] // scale),
    )
    if small_image is None or tuple(small_image.shape[::-1]) != expected_size:
        small = _area_downsample(image, scale)
    else:
        small = np.asarray(small_image, dtype=np.uint8)
    blurred = cv2.GaussianBlur(small, (0, 0), 1.0).astype(np.float32)
    vertical_gradient = cv2.Sobel(blurred, cv2.CV_32F, 0, 1, ksize=3)
    horizontal_gradient = cv2.Sobel(blurred, cv2.CV_32F, 1, 0, ksize=3)
    context = _side_context_values(profile)
    expected_height = expectation.expected_height_px / scale
    independent, independent_candidates, independent_margin = (
        _independent_side_band_consensus(
            image,
            expectation,
            small_image=small,
        )
    )

    def target_only_result(failure_status: str):
        if independent is None:
            return (
                None,
                None,
                failure_status,
                0.0,
                0,
                None,
                SIDE_FINAL_SELECTION_MIN_MARGIN,
            )
        cyan = _side_target_cyan_region(independent)
        if cyan is None:
            return (
                None,
                None,
                "NO_CYAN",
                0.0,
                len(independent_candidates),
                independent_margin,
                SIDE_FINAL_SELECTION_MIN_MARGIN,
            )
        margin_is_clear = (
            independent_margin is None
            or independent_margin >= SIDE_FINAL_SELECTION_MIN_MARGIN
        )
        status = "OK" if margin_is_clear else "OK_AMBIGUOUS"
        confidence = independent.phase_agreement
        if not margin_is_clear and independent_margin is not None:
            confidence *= max(
                0.35,
                independent_margin / SIDE_FINAL_SELECTION_MIN_MARGIN,
            )
        return (
            cyan,
            independent.rectangle,
            status,
            float(max(0.0, min(1.0, confidence))),
            len(independent_candidates),
            independent_margin,
            SIDE_FINAL_SELECTION_MIN_MARGIN,
        )

    reference_feature = context["reference_feature"]
    semantic_fallback = False
    semantic_surfaces: dict[_TrenchPair, _TrenchPair] = {}
    bright_context_masks: dict[_TrenchRelativeCandidate, np.ndarray] = {}
    if reference_feature == "bright_u_surface":
        candidate_context = dict(context)
        candidate_context.update(
            {
                "expected_pair_gap_height_ratio": context[
                    "fallback_pair_gap_height_ratio"
                ],
                "pair_gap_ratio_tolerance": context[
                    "fallback_pair_gap_ratio_tolerance"
                ],
                "expected_laser_top_offset_height_ratio": context[
                    "fallback_laser_top_offset_height_ratio"
                ],
                "laser_top_offset_ratio_tolerance": context[
                    "fallback_laser_top_offset_ratio_tolerance"
                ],
            }
        )
        surfaces = _detect_bright_chip_surfaces(
            blurred,
            expected_height=expected_height,
            context=context,
        )
        lower_edges = _detect_trench_pairs(
            blurred,
            vertical_gradient,
            expected_height=expected_height,
            context=candidate_context,
        )
        associations = _associate_chip_surface_with_lower_edge(
            blurred,
            surfaces,
            lower_edges,
            expected_height=expected_height,
            context=context,
        )
        if associations:
            trench_pairs = tuple(edge for edge, _surface in associations)
            semantic_surfaces = {
                edge: surface for edge, surface in associations
            }
        else:
            semantic_fallback = True
            trench_pairs = lower_edges
    else:
        candidate_context = context
        trench_pairs = _detect_trench_pairs(
            blurred,
            vertical_gradient,
            expected_height=expected_height,
            context=context,
        )
    if not trench_pairs:
        return target_only_result("NO_TRENCH_REFERENCE")
    all_candidates: list[_TrenchRelativeCandidate] = []
    for trench in trench_pairs:
        all_candidates.extend(
            _trench_relative_laser_candidates(
                blurred,
                vertical_gradient,
                horizontal_gradient,
                trench,
                expectation=expectation,
                context=candidate_context,
                scale=scale,
            )
        )
    if reference_feature == "bright_in_dark_surface" and all_candidates:
        contextual_candidates: list[_TrenchRelativeCandidate] = []
        for candidate in all_candidates:
            contextual = _bright_in_dark_surface_context(
                blurred,
                candidate,
                expected_height=expected_height,
                context=context,
            )
            if contextual is None:
                contextual_candidates.append(candidate)
                continue
            contextual_mask, contextual_score = contextual
            combined_score = 0.74 * candidate.score + 0.26 * contextual_score
            enhanced = _TrenchRelativeCandidate(
                rectangle=CyanRectangleCandidate(
                    bounds=candidate.rectangle.bounds,
                    contour_index=candidate.rectangle.contour_index,
                    support_fraction=candidate.rectangle.support_fraction,
                    height_error_px=candidate.rectangle.height_error_px,
                    flatness_px=candidate.rectangle.flatness_px,
                    score=float(combined_score),
                ),
                trench=candidate.trench,
                offset_ratio=candidate.offset_ratio,
                context_score=float(contextual_score),
                score=float(combined_score),
            )
            contextual_candidates.append(enhanced)
            bright_context_masks[enhanced] = contextual_mask
        all_candidates = contextual_candidates
    all_candidates.sort(key=lambda candidate: candidate.score, reverse=True)
    selected = all_candidates[0] if all_candidates else None
    if (
        reference_feature == "bright_in_dark_surface"
        and selected is not None
        and selected not in bright_context_masks
    ):
        semantic_fallback = True
    if selected is None:
        return target_only_result("NO_YELLOW")
    distinct = [
        candidate
        for candidate in all_candidates[1:]
        if _rectangle_iou(candidate.rectangle.bounds, selected.rectangle.bounds) < 0.45
    ]
    ambiguous = semantic_fallback or bool(
        distinct and selected.score - distinct[0].score < 0.08
    )
    if ambiguous:
        return target_only_result("OK_AMBIGUOUS")

    matching_independent = [
        candidate
        for candidate in independent_candidates
        if _side_candidates_represent_same_target(
            candidate.rectangle.bounds,
            selected.rectangle.bounds,
            expectation,
        )
    ]
    if not matching_independent:
        if independent is None:
            return (
                None,
                None,
                "YELLOW_UNSUPPORTED",
                0.0,
                0,
                None,
                SIDE_FINAL_SELECTION_MIN_MARGIN,
            )
        cyan = _side_target_cyan_region(independent)
        return (
            cyan,
            independent.rectangle,
            "CONTEXT_CONFLICT",
            float(0.35 * independent.phase_agreement),
            len(independent_candidates),
            independent_margin,
            SIDE_FINAL_SELECTION_MIN_MARGIN,
        )
    confirmed = max(matching_independent, key=lambda candidate: candidate.score)
    cyan = _side_target_cyan_region(confirmed)
    if cyan is None:
        return (
            None,
            None,
            "NO_CYAN",
            0.0,
            len(independent_candidates),
            independent_margin,
            SIDE_FINAL_SELECTION_MIN_MARGIN,
        )
    confidence = 0.55 * confirmed.phase_agreement + 0.45 * selected.score
    return (
        cyan,
        confirmed.rectangle,
        "OK",
        float(max(0.0, min(1.0, confidence))),
        len(independent_candidates),
        independent_margin,
        SIDE_FINAL_SELECTION_MIN_MARGIN,
    )


def segment_cyan_region(
    image: np.ndarray,
    polarity: str,
    bridge_gap_px: float,
    expectation: AuthorityRectangleExpectation | None = None,
    *,
    small_image: np.ndarray | None = None,
) -> SegmentedCyanRegion | None:
    """Segment cyan independently over the full image."""

    if image.ndim != 2 or image.size == 0 or polarity not in {"dark", "bright"}:
        return None
    if polarity == "bright":
        side_result = (
            _side_bright_band_component(image, bridge_gap_px)
            if expectation is None
            else _calibrated_side_bright_band_component(
                image,
                expectation,
                small_image=small_image,
            )
        )
        if side_result is None:
            return None
        selected, threshold, scale, area = side_result
        mask = selected
        selected_result = (selected, area)
    else:
        mask, threshold, scale = _scaled_adaptive_mask(image, polarity)
    if polarity == "dark":
        prepared = _close_horizontal(mask, bridge_gap_px, scale)
        selected_result = _largest_dark_component(prepared)
    if selected_result is None:
        return None
    selected, area = selected_result
    contours = _mask_contours(
        selected,
        scale,
        external_only=polarity == "dark",
    )
    if not contours:
        return None
    return SegmentedCyanRegion(
        contours=contours,
        threshold=threshold,
        area_fraction=area / float(mask.size),
        sampled_mask=selected,
        sample_scale=scale,
    )


def cyan_vertical_interval_pairs(
    contours: Iterable[Iterable[tuple[float, float]]],
    x: float,
    image_height: int,
) -> tuple[tuple[float, float], ...]:
    """Pair consecutive crossings independently within each cyan contour."""

    maximum_height = LASER_RECTANGLE_MAX_HEIGHT_FRACTION * float(image_height)
    crossings: list[float] = []
    for raw_contour in contours:
        contour = tuple(raw_contour)
        if len(contour) < 3:
            continue
        if contour[0] != contour[-1]:
            contour = (*contour, contour[0])
        for (x1, y1), (x2, y2) in zip(contour, contour[1:]):
            if abs(x2 - x1) <= 1e-9:
                continue
            if (x1 <= x < x2) or (x2 <= x < x1):
                crossings.append(y1 + (x - x1) * (y2 - y1) / (x2 - x1))
    crossings.sort()
    pairs: list[tuple[float, float]] = []
    for top, bottom in zip(crossings[::2], crossings[1::2]):
        if (
            0.0 <= top < bottom <= float(image_height - 1)
            and bottom - top < maximum_height
        ):
            pairs.append((top, bottom))
    return tuple(pairs)


def cyan_rectangle_support_fraction(
    contours: Iterable[Iterable[tuple[float, float]]],
    bounds: tuple[float, float, float, float],
    image_height: int,
    *,
    vertical_tolerance: float,
    sample_step: int = SEGMENTATION_DOWNSAMPLE,
) -> float:
    """Measure the X continuum supporting one yellow rectangle."""

    left, top, right, bottom = bounds
    if (
        not (0.0 <= left < right)
        or not (0.0 <= top < bottom <= float(image_height - 1))
        or bottom - top >= LASER_RECTANGLE_MAX_HEIGHT_FRACTION * image_height
    ):
        return 0.0
    step = max(1, int(sample_step))
    if right - left <= step:
        xs = np.asarray([(left + right) / 2.0], dtype=float)
    else:
        xs = np.arange(
            left + step * 0.5,
            right - step * 0.5 + step * 0.25,
            step,
            dtype=float,
        )
    if not len(xs):
        return 0.0
    contours = tuple(tuple(contour) for contour in contours)
    supported = 0
    for x in xs:
        pairs = cyan_vertical_interval_pairs(contours, float(x), image_height)
        if any(
            abs(pair_top - top) <= vertical_tolerance
            and abs(pair_bottom - bottom) <= vertical_tolerance
            for pair_top, pair_bottom in pairs
        ):
            supported += 1
    return supported / float(len(xs))


def cyan_rectangle_candidates(
    contours: Iterable[Iterable[tuple[float, float]]],
    *,
    expectation: AuthorityRectangleExpectation,
    image_width: int,
    image_height: int,
    sample_step: int = SEGMENTATION_DOWNSAMPLE,
    sampled_mask: np.ndarray | None = None,
) -> tuple[CyanRectangleCandidate, ...]:
    """Track every cyan crossing pair over the contour's complete X extent."""

    contours = tuple(tuple(contour) for contour in contours)
    if not contours or image_width < 3 or image_height < 3:
        return ()
    step = max(1, int(sample_step))
    tolerance = 2.0 * float(step) + expectation.observed_spread_px
    maximum_gap = max(float(step), expectation.bridge_gap_px + step)
    all_x = [point[0] for contour in contours for point in contour]
    first_x = max(0, int(math.ceil(min(all_x) / step) * step))
    last_x = min(image_width - 1, int(math.floor(max(all_x) / step) * step))
    if last_x <= first_x:
        return ()

    tracks: list[list[tuple[float, int, float, float]]] = []
    active_tracks: list[int] = []
    for x_int in range(first_x, last_x + 1, step):
        x = float(x_int)
        if sampled_mask is None:
            pairs = cyan_vertical_interval_pairs(contours, x, image_height)
        else:
            mask_x = min(sampled_mask.shape[1] - 1, max(0, x_int // step))
            active = sampled_mask[:, mask_x] > 0
            pairs_list: list[tuple[float, float]] = []
            run_start: int | None = None
            for mask_y, is_active in enumerate(np.append(active, False)):
                if is_active and run_start is None:
                    run_start = mask_y
                    continue
                if is_active or run_start is None:
                    continue
                run_end = mask_y
                top = float(run_start * step)
                bottom = float(min(image_height - 1, run_end * step))
                if 0.0 < bottom - top < LASER_RECTANGLE_MAX_HEIGHT_FRACTION * image_height:
                    pairs_list.append((top, bottom))
                run_start = None
            pairs = tuple(pairs_list)
        samples: list[tuple[int, float, float]] = [
            (0, top, bottom) for top, bottom in pairs
        ]
        live_tracks = [
            index
            for index in active_tracks
            if x - tracks[index][-1][0] <= maximum_gap
        ]
        matches: list[tuple[float, int, int]] = []
        for track_index in live_tracks:
            _old_x, old_contour, old_top, old_bottom = tracks[track_index][-1]
            for sample_index, (contour_index, top, bottom) in enumerate(samples):
                if contour_index != old_contour:
                    continue
                if abs(top - old_top) <= tolerance and abs(bottom - old_bottom) <= tolerance:
                    matches.append(
                        (
                            abs(top - old_top) + abs(bottom - old_bottom),
                            track_index,
                            sample_index,
                        )
                    )
        used_tracks: set[int] = set()
        used_samples: set[int] = set()
        for _distance, track_index, sample_index in sorted(matches):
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
        active_tracks = list(dict.fromkeys([*used_tracks, *live_tracks]))

    candidates: list[CyanRectangleCandidate] = []
    maximum_height = LASER_RECTANGLE_MAX_HEIGHT_FRACTION * float(image_height)
    for track in tracks:
        if len(track) < 2:
            continue
        xs = np.asarray([row[0] for row in track], dtype=float)
        tops = np.asarray([row[2] for row in track], dtype=float)
        bottoms = np.asarray([row[3] for row in track], dtype=float)
        top = float(np.median(tops))
        bottom = float(np.median(bottoms))
        height = bottom - top
        left = float(xs[0])
        right = float(xs[-1])
        if right <= left or not (0.0 < height < maximum_height):
            continue
        if right - left < expectation.expected_height_px:
            continue
        width = right - left
        if expectation.expected_width_px is not None:
            width_uncertainty = (
                float(step)
                + 2.0 * expectation.observed_width_spread_px
                + expectation.bridge_gap_px
            )
            if abs(width - expectation.expected_width_px) > width_uncertainty:
                continue
        bounds = (left, top, right, bottom)
        expected_samples = int(round((right - left) / step)) + 1
        support = min(
            1.0,
            len(np.unique(xs)) / float(max(expected_samples, 1)),
        )
        if support < CYAN_RECTANGLE_MIN_SUPPORT_FRACTION:
            continue
        height_error = abs(height - expectation.expected_height_px)
        flatness = float(np.median(np.abs(tops - top) + np.abs(bottoms - bottom)))
        uncertainty = float(step) + expectation.observed_spread_px
        if height_error > uncertainty:
            continue
        if flatness > 2.5 * uncertainty:
            # A long interval through a diagonal probe can have the expected
            # median height while its two cyan edges drift heavily through X.
            # It is not a stable rectangle pair and must not outrank the laser.
            continue
        score = support / (
            1.0 + height_error / uncertainty + flatness / uncertainty
        )
        candidates.append(
            CyanRectangleCandidate(
                bounds=bounds,
                contour_index=track[0][1],
                support_fraction=support,
                height_error_px=height_error,
                flatness_px=flatness,
                score=float(score),
            )
        )
    if expectation.expected_width_px is None:
        ranked = sorted(
            candidates,
            key=lambda candidate: (
                -(candidate.bounds[2] - candidate.bounds[0])
                * candidate.support_fraction,
                candidate.flatness_px / uncertainty,
                candidate.height_error_px / uncertainty,
            ),
        )
    else:
        width_uncertainty = max(
            float(step),
            2.0 * expectation.observed_width_spread_px
            + expectation.bridge_gap_px,
        )
        ranked = sorted(
            candidates,
            key=lambda candidate: (
                abs(
                    (candidate.bounds[2] - candidate.bounds[0])
                    - expectation.expected_width_px
                )
                / width_uncertainty,
                0
                if candidate.bounds[2] < float(image_width - step)
                else 1,
                candidate.flatness_px / uncertainty,
                candidate.height_error_px / uncertainty,
                -candidate.support_fraction,
            ),
        )
    return tuple(ranked)


def _cyan_horizontal_edge_run_right(
    cyan: SegmentedCyanRegion,
    *,
    edge_y_px: float,
    edge_kind: str,
    candidate_bounds: tuple[float, float, float, float],
    expectation: AuthorityRectangleExpectation,
) -> float | None:
    """Follow one cyan horizontal edge through calibrated interruptions."""

    mask = np.asarray(cyan.sampled_mask) > 0
    if mask.ndim != 2 or not mask.size or edge_kind not in {"top", "bottom"}:
        return None
    scale = max(1, int(cyan.sample_scale))
    edge_row = int(round(float(edge_y_px) / scale))
    row_tolerance = max(
        1,
        int(
            math.ceil(
                (float(expectation.observed_spread_px) + float(scale)) / scale
            )
        ),
    )
    probe = 2
    support = np.zeros(mask.shape[1], dtype=bool)
    for row in range(edge_row - row_tolerance, edge_row + row_tolerance + 1):
        if row - probe < 0 or row + probe >= mask.shape[0]:
            continue
        if edge_kind == "top":
            support |= mask[row + probe] & ~mask[row - probe]
        else:
            support |= mask[row - probe] & ~mask[row + probe]
    if not np.any(support):
        return None

    bridge_samples = max(
        1,
        int(math.ceil(float(expectation.bridge_gap_px) / scale)) + 1,
    )
    connected = cv2.morphologyEx(
        (support.astype(np.uint8) * 255)[None, :],
        cv2.MORPH_CLOSE,
        np.ones((1, bridge_samples), dtype=np.uint8),
    )[0] > 0
    left_sample = float(candidate_bounds[0]) / scale
    right_sample = float(candidate_bounds[2]) / scale
    runs: list[tuple[int, int]] = []
    start: int | None = None
    for index, active in enumerate(np.append(connected, False)):
        if active and start is None:
            start = index
        elif not active and start is not None:
            runs.append((start, index - 1))
            start = None
    overlapping = [
        run
        for run in runs
        if min(float(run[1]), right_sample) >= max(float(run[0]), left_sample)
    ]
    if not overlapping:
        return None
    selected = max(
        overlapping,
        key=lambda run: (
            min(float(run[1]), right_sample) - max(float(run[0]), left_sample),
            run[1],
        ),
    )
    return float(selected[1] * scale)


def _cyan_vertical_corner_support(
    contours: Iterable[Iterable[tuple[float, float]]],
    *,
    x_px: float,
    top_px: float,
    bottom_px: float,
    tolerance_px: float,
) -> float:
    """Measure a cyan vertical corner meeting either rectangle long edge."""

    strongest = 0.0
    for raw_contour in contours:
        contour = tuple(raw_contour)
        for (x1, y1), (x2, y2) in zip(contour, contour[1:]):
            midpoint_x = 0.5 * (float(x1) + float(x2))
            if (
                abs(float(x2) - float(x1)) > tolerance_px
                or abs(midpoint_x - x_px) > tolerance_px
            ):
                continue
            low = min(float(y1), float(y2))
            high = max(float(y1), float(y2))
            meets_edge = (
                low - tolerance_px <= top_px <= high + tolerance_px
                or low - tolerance_px <= bottom_px <= high + tolerance_px
                or min(
                    abs(low - top_px),
                    abs(high - top_px),
                    abs(low - bottom_px),
                    abs(high - bottom_px),
                )
                <= tolerance_px
            )
            if meets_edge:
                strongest = max(strongest, high - low)
    return strongest


def _vertical_texture_change_endpoint(
    image: np.ndarray,
    *,
    candidate_bounds: tuple[float, float, float, float],
    expectation: AuthorityRectangleExpectation,
) -> tuple[float, float] | None:
    """Find the image-derived onset of the vertical grating at the R edge."""

    raw = np.asarray(image)
    if raw.ndim != 2 or min(raw.shape) < 16:
        return None
    scale = 4
    small = _area_downsample(raw, scale)
    # The interactive library stores grayscale images as normalized float64,
    # while authority renders normally arrive as uint8.  OpenCV 4.13 does not
    # implement a CV_64F source -> CV_32F Sobel path on this Windows build.
    small = np.asarray(small, dtype=np.float32)
    small = cv2.GaussianBlur(small, (3, 3), 0.8)
    gradient_x = np.abs(cv2.Sobel(small, cv2.CV_32F, 1, 0, ksize=3))
    gradient_y = np.abs(cv2.Sobel(small, cv2.CV_32F, 0, 1, ksize=3))
    cutoff = max(1.0, float(np.percentile(gradient_x, 72.0)))
    vertical_texture = (gradient_x >= cutoff) & (gradient_x >= 1.15 * gradient_y)

    top = int(round(float(candidate_bounds[1]) / scale))
    expected_height = max(
        8,
        int(round(float(expectation.expected_height_px) / scale)),
    )
    if expectation.expected_height_px >= 0.20 * float(raw.shape[0]):
        # At fine top zoom, the ball often hides the band itself.  The grating
        # onset remains visible immediately above the rectangle's top edge.
        row_start = max(0, top - expected_height)
        row_stop = min(vertical_texture.shape[0], max(row_start + 8, top))
    else:
        # At coarse and intermediate zoom, use both sides of the long edge so
        # probes or isolated markings above it cannot dominate the endpoint.
        row_start = max(0, top - expected_height // 2)
        row_stop = min(vertical_texture.shape[0], top + expected_height)
    if row_stop - row_start < 4:
        return None

    density = np.mean(vertical_texture[row_start:row_stop], axis=0).astype(
        np.float32
    )
    density = cv2.boxFilter(
        density[None, :],
        -1,
        (7, 1),
        normalize=True,
    )[0]
    comparison_width = max(7, int(round(0.30 * expected_height)))
    if density.size <= 2 * comparison_width:
        return None
    prefix = np.concatenate(([0.0], np.cumsum(density, dtype=np.float64)))
    current_right = float(candidate_bounds[2]) / scale
    search_start = max(
        comparison_width,
        int(
            math.floor(
                current_right - 0.35 * float(expectation.expected_height_px) / scale
            )
        ),
    )
    search_stop = min(
        density.size - comparison_width,
        int(
            math.ceil(
                current_right + 3.0 * float(expectation.expected_height_px) / scale
            )
        ),
    )
    if search_stop <= search_start:
        return None

    best: tuple[float, int] | None = None
    for x in range(search_start, search_stop):
        left_mean = (prefix[x] - prefix[x - comparison_width]) / comparison_width
        right_mean = (prefix[x + comparison_width] - prefix[x]) / comparison_width
        score = float(right_mean - left_mean + 0.35 * right_mean)
        if best is None or score > best[0]:
            best = (score, x)
    if best is None or best[0] <= 0.05:
        return None
    return float(best[1] * scale), float(best[0])


def extend_top_rectangle_to_image_edge(
    image: np.ndarray,
    cyan: SegmentedCyanRegion,
    candidate: CyanRectangleCandidate,
    expectation: AuthorityRectangleExpectation,
) -> CyanRectangleCandidate:
    """Extend top yellow to the physical grating edge, not an internal line."""

    if expectation.view != "top":
        return candidate
    left, top, current_right, bottom = candidate.bounds
    top_right = _cyan_horizontal_edge_run_right(
        cyan,
        edge_y_px=top,
        edge_kind="top",
        candidate_bounds=candidate.bounds,
        expectation=expectation,
    )
    bottom_right = _cyan_horizontal_edge_run_right(
        cyan,
        edge_y_px=bottom,
        edge_kind="bottom",
        candidate_bounds=candidate.bounds,
        expectation=expectation,
    )
    texture_result = _vertical_texture_change_endpoint(
        image,
        candidate_bounds=candidate.bounds,
        expectation=expectation,
    )
    texture_right = None if texture_result is None else texture_result[0]
    uncertainty = max(
        3.0 * float(cyan.sample_scale),
        2.0 * float(expectation.observed_spread_px),
    )

    endpoint = texture_right
    is_fine_top = expectation.expected_height_px >= 0.20 * float(image.shape[0])
    if is_fine_top:
        if (
            top_right is not None
            and bottom_right is not None
            and abs(top_right - bottom_right) <= uncertainty
        ):
            endpoint = 0.5 * (top_right + bottom_right)
        elif top_right is not None:
            vertical_support = _cyan_vertical_corner_support(
                cyan.contours,
                x_px=top_right,
                top_px=top,
                bottom_px=bottom,
                tolerance_px=uncertainty,
            )
            if vertical_support >= 0.20 * expectation.expected_height_px:
                endpoint = top_right
    if endpoint is None:
        available = [
            value for value in (top_right, bottom_right) if value is not None
        ]
        if available:
            endpoint = max(available)
    if endpoint is None:
        return candidate

    endpoint = min(float(image.shape[1] - 1), max(float(current_right), endpoint))
    if endpoint <= current_right:
        return candidate
    return CyanRectangleCandidate(
        bounds=(float(left), float(top), endpoint, float(bottom)),
        contour_index=candidate.contour_index,
        support_fraction=candidate.support_fraction,
        height_error_px=candidate.height_error_px,
        flatness_px=candidate.flatness_px,
        score=candidate.score,
    )


def refine_side_rectangle_to_intensity_edge(
    image: np.ndarray,
    candidate: CyanRectangleCandidate,
    expectation: AuthorityRectangleExpectation,
) -> CyanRectangleCandidate:
    """Put side yellow on the strongest white-to-black overhang endpoint."""

    if expectation.view != "side":
        return candidate
    raw = np.asarray(image)
    if raw.ndim != 2 or min(raw.shape) < 16:
        return candidate
    left, top, current_right, bottom = candidate.bounds
    height = bottom - top
    if height <= 0:
        return candidate

    scale = 4
    small = _area_downsample(raw, scale)
    inner_top = int(round((top + 0.15 * height) / scale))
    inner_bottom = int(round((bottom - 0.15 * height) / scale))
    inner_top = min(small.shape[0] - 1, max(0, inner_top))
    inner_bottom = min(small.shape[0], max(inner_top + 1, inner_bottom))
    column_brightness = np.mean(
        small[inner_top:inner_bottom], axis=0
    ).astype(np.float32)
    column_brightness = cv2.GaussianBlur(
        column_brightness[None, :],
        (0, 0),
        2.0,
    )[0]
    derivative = np.gradient(column_brightness)
    search_radius_px = max(
        0.75 * float(expectation.expected_height_px),
        2.0 * float(expectation.observed_width_spread_px) + 4.0 * scale,
    )
    search_start = max(2, int(math.floor((current_right - search_radius_px) / scale)))
    search_stop = min(
        derivative.size - 3,
        int(math.ceil((current_right + search_radius_px) / scale)),
    )
    if search_stop <= search_start:
        return candidate
    endpoint_sample = min(
        range(search_start, search_stop + 1),
        key=lambda index: float(derivative[index]),
    )
    local_derivative = derivative[search_start : search_stop + 1]
    required_drop = max(2.0, float(np.percentile(np.abs(local_derivative), 70.0)))
    if float(derivative[endpoint_sample]) >= -required_drop:
        return candidate
    endpoint = float(endpoint_sample * scale)
    if endpoint <= left + expectation.expected_height_px:
        return candidate
    return CyanRectangleCandidate(
        bounds=(float(left), float(top), endpoint, float(bottom)),
        contour_index=candidate.contour_index,
        support_fraction=candidate.support_fraction,
        height_error_px=candidate.height_error_px,
        flatness_px=candidate.flatness_px,
        score=candidate.score,
    )


def _anchor_yellow_bounds(anchor: Any):
    return (
        getattr(anchor, "appendage_bounds", None)
        if getattr(anchor, "view", None) == "top"
        else getattr(anchor, "side_overhang_bounds", None)
    )


def cyan_rectangle_is_supported(anchor: Any, image_height: int) -> bool:
    """Validate yellow only against the preserved independent cyan contour."""

    bounds = _anchor_yellow_bounds(anchor)
    contours = getattr(anchor, "silhouette_contours", ())
    expectation = AUTHORITY_RECTANGLE_EXPECTATIONS.get(
        str(getattr(anchor, "capture_id", ""))
    )
    if bounds is None or not contours or expectation is None:
        return False
    left, top, right, bottom = bounds
    if (
        0.0 <= left < right
        and 0.0 <= top < bottom <= float(image_height - 1)
        and bottom - top
        < LASER_RECTANGLE_MAX_HEIGHT_FRACTION * float(image_height)
        and float(getattr(anchor, "endpoint_score", 0.0))
        >= CYAN_RECTANGLE_MIN_SUPPORT_FRACTION
    ):
        # The root detector records this from the independent cyan sampled
        # mask before constructing StructuralAnchor.  Re-scanning simplified
        # display contours can lose crossings at holes and exact endpoints.
        return True
    tolerance = (
        float(SEGMENTATION_DOWNSAMPLE) + expectation.observed_spread_px
    )
    return (
        cyan_rectangle_support_fraction(
            contours,
            bounds,
            image_height,
            vertical_tolerance=tolerance,
        )
        >= CYAN_RECTANGLE_MIN_SUPPORT_FRACTION
    )


def structural_anchor_status(anchor: Any, image_height: int) -> str:
    if anchor is None or not getattr(anchor, "silhouette_contours", ()):
        return "NO_CYAN"
    if str(getattr(anchor, "capture_id", "")) not in AUTHORITY_RECTANGLE_EXPECTATIONS:
        return "MISSING_EXPECTED_GEOMETRY"
    if _anchor_yellow_bounds(anchor) is None:
        return "NO_YELLOW"
    if not cyan_rectangle_is_supported(anchor, image_height):
        return "YELLOW_UNSUPPORTED"
    return "OK"


def load_rb_curated_dataset() -> dict[str, Any]:
    """Load and validate the frozen lab-only R/B curation manifest."""

    path = Path(__file__).resolve().with_name(RB_DATASET_FILENAME)
    document = json.loads(path.read_text(encoding="utf-8"))
    if (
        document.get("record_type") != "vision_lab_frozen_rb_dataset"
        or document.get("schema_version") != 1
        or document.get("frozen_before_algorithm_tuning") is not True
    ):
        raise ValueError(f"invalid frozen R/B dataset: {path}")
    if len(document.get("cases") or ()) != int(document["potential_case_count"]):
        raise ValueError("R/B dataset case count does not match its frozen header")
    return document


def validate_lab_step_profile_document(
    document: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    """Reject chip-specific and spatial candidate biases in shared profiles."""

    if (
        document.get("record_type") != "vision_lab_rb_step_profiles"
        or document.get("schema_version") != 1
        or document.get("chip_specific_overrides_allowed") is not False
        or document.get("spatial_candidate_priors_allowed") is not False
    ):
        raise ValueError("invalid R/B profile document")
    profiles = document.get("profiles") or {}
    forbidden_spatial_keys = {
        "x1",
        "x2",
        "y1",
        "y2",
        "left_px",
        "right_px",
        "top_px",
        "bottom_px",
        "search_radius_px",
        "endpoint_margin_px",
        "tiles",
        "decay_normalized",
        "candidate_order_score_band",
    }

    def nested_keys(value: Any) -> set[str]:
        if isinstance(value, dict):
            return {
                *(str(key) for key in value),
                *(key for nested in value.values() for key in nested_keys(nested)),
            }
        if isinstance(value, (list, tuple)):
            return {key for nested in value for key in nested_keys(nested)}
        return set()

    for task_id, profile in profiles.items():
        profile_keys = nested_keys(profile)
        if "chip_" in task_id.lower() or any(
            "chip_" in key.lower() for key in profile_keys
        ):
            raise ValueError(f"chip-specific R/B profile is forbidden: {task_id}")
        if forbidden_spatial_keys.intersection(profile_keys):
            raise ValueError(f"arbitrary pixel search window is forbidden: {task_id}")
        search_prior = profile.get("search_prior") or {}
        if (
            search_prior.get("kind") != "none"
            or search_prior.get("hard_crop") is not False
            or not set(search_prior).issubset({"kind", "hard_crop", "rationale"})
        ):
            raise ValueError(f"spatial candidate prior is forbidden: {task_id}")
        if profile.get("detector_method") in {
            "trench_relative_side_rectangle_v1",
            "cyan_first_chip_horizon_side_rectangle_v2",
        }:
            context = profile.get("side_context") or {}
            required_context = {
                "reference_feature",
                "expected_pair_gap_height_ratio",
                "pair_gap_ratio_tolerance",
                "expected_laser_top_offset_height_ratio",
                "laser_top_offset_ratio_tolerance",
                "max_abs_slope",
                "max_interruption_height_ratio",
            }
            reference_feature = context.get("reference_feature")
            if reference_feature == "bright_u_surface":
                required_context.update(
                    {
                        "fallback_pair_gap_height_ratio",
                        "fallback_pair_gap_ratio_tolerance",
                        "fallback_laser_top_offset_height_ratio",
                        "fallback_laser_top_offset_ratio_tolerance",
                        "expected_surface_to_lower_edge_height_ratio",
                        "surface_to_lower_edge_ratio_tolerance",
                    }
                )
            elif reference_feature == "bright_in_dark_surface":
                required_context.update(
                    {
                        "expected_surface_to_laser_top_height_ratio",
                        "surface_to_laser_top_ratio_tolerance",
                    }
                )
            if (
                profile.get("target_kind") != "rectangle"
                or profile.get("view") != "side"
                or reference_feature
                not in {
                    "edge_pair",
                    "bright_u_surface",
                    "bright_in_dark_surface",
                    "cyan_chip_horizon",
                }
                or set(context) != required_context
            ):
                raise ValueError(f"invalid trench-relative side context: {task_id}")
            numeric = {
                key: float(context[key])
                for key in required_context
                if key != "reference_feature"
            }
            if (
                not all(math.isfinite(value) and value > 0.0 for value in numeric.values())
                or numeric["pair_gap_ratio_tolerance"]
                >= numeric["expected_pair_gap_height_ratio"]
                or numeric["laser_top_offset_ratio_tolerance"]
                >= numeric["expected_laser_top_offset_height_ratio"]
                or numeric["max_abs_slope"] > 0.10
            ):
                raise ValueError(f"unsafe trench-relative side context: {task_id}")
            if reference_feature == "bright_u_surface" and (
                numeric["fallback_pair_gap_ratio_tolerance"]
                >= numeric["fallback_pair_gap_height_ratio"]
                or numeric["fallback_laser_top_offset_ratio_tolerance"]
                >= numeric["fallback_laser_top_offset_height_ratio"]
                or numeric["surface_to_lower_edge_ratio_tolerance"]
                >= numeric["expected_surface_to_lower_edge_height_ratio"]
            ):
                raise ValueError(f"unsafe bright-U fallback context: {task_id}")
            if reference_feature == "bright_in_dark_surface" and (
                numeric["surface_to_laser_top_ratio_tolerance"]
                >= numeric["expected_surface_to_laser_top_height_ratio"]
            ):
                raise ValueError(f"unsafe bright-in-dark context: {task_id}")
        if profile.get("target_kind") == "ball":
            descriptor = profile.get("context_descriptor") or {}
            vector = descriptor.get("vector") or ()
            if (
                profile.get("candidate_order_tiebreak") != "appearance_context"
                or descriptor.get("kind") != "normalized_hog_radial_v1"
                or int(descriptor.get("feature_length", -1))
                != BALL_CONTEXT_DESCRIPTOR_LENGTH
                or len(vector) != BALL_CONTEXT_DESCRIPTOR_LENGTH
                or not all(math.isfinite(float(value)) for value in vector)
            ):
                raise ValueError(f"invalid location-free ball context: {task_id}")
            accumulator_thresholds = profile.get("hough_accumulator_thresholds")
            sensitive_method = (
                profile.get("detector_method")
                == "radial_gradient_large_sensitive_v2"
            )
            parsed_accumulator_thresholds: tuple[float, ...] = ()
            if isinstance(accumulator_thresholds, list):
                try:
                    parsed_accumulator_thresholds = tuple(
                        float(value) for value in accumulator_thresholds
                    )
                except (TypeError, ValueError):
                    parsed_accumulator_thresholds = ()
            if sensitive_method:
                if (
                    profile.get("view") != "side"
                    or float(profile.get("expected_radius_px", 0.0)) < 150.0
                    or len(parsed_accumulator_thresholds) < 2
                    or len(set(parsed_accumulator_thresholds))
                    != len(parsed_accumulator_thresholds)
                    or not all(
                        math.isfinite(value) and 4.0 <= value <= 100.0
                        for value in parsed_accumulator_thresholds
                    )
                ):
                    raise ValueError(f"invalid sensitive ball candidates: {task_id}")
            elif accumulator_thresholds is not None:
                raise ValueError(f"unexpected Hough threshold override: {task_id}")
    return {str(key): dict(value) for key, value in profiles.items()}


def load_lab_step_profiles() -> dict[str, dict[str, Any]]:
    """Load shared per-task profiles and reject forbidden spatial overrides."""

    path = Path(__file__).resolve().with_name(RB_PROFILES_FILENAME)
    document = json.loads(path.read_text(encoding="utf-8"))
    return validate_lab_step_profile_document(document)


LAB_RB_DATASET: dict[str, Any] = {}
LAB_STEP_PROFILES: dict[str, dict[str, Any]] = {}

# The active task ID is also the source ID. There is no legacy combined-ID
# alias or runtime translation in the shared detector.
LAB_RB_REVIEW_TASKS: tuple[tuple[str, str, str | None], ...] = (
    ("2.1.1R", "2.1.1R", "rectangle"),
    ("2.1.1B", "2.1.1B", "ball"),
    ("2.1.2R", "2.1.2R", "rectangle"),
    ("2.1.2B", "2.1.2B", "ball"),
    ("2.2.1", "2.2.1", None),
    ("3.1.1R", "3.1.1R", "rectangle"),
    ("3.1.1B", "3.1.1B", "ball"),
    ("3.1.2R", "3.1.2R", "rectangle"),
    ("3.1.2B", "3.1.2B", "ball"),
    ("4.1.1R", "4.1.1R", "rectangle"),
    ("4.1.1B", "4.1.1B", "ball"),
    ("4.1.2R", "4.1.2R", "rectangle"),
    ("4.1.2B", "4.1.2B", "ball"),
    ("4.1.3R", "4.1.3R", "rectangle"),
    ("4.1.4B", "4.1.4B", "ball"),
    ("6.1.1R", "6.1.1R", "rectangle"),
    ("6.1.1B", "6.1.1B", "ball"),
    ("6.1.2R", "6.1.2R", "rectangle"),
    ("6.1.2B", "6.1.2B", "ball"),
    ("6.2.1", "6.2.1", None),
    ("7.1.1R", "7.1.1R", "rectangle"),
    ("7.1.1B", "7.1.1B", "ball"),
    ("7.1.2R", "7.1.2R", "rectangle"),
    ("7.1.2B", "7.1.2B", "ball"),
    ("8.1.1R", "8.1.1R", "rectangle"),
    ("8.1.1B", "8.1.1B", "ball"),
    ("8.1.2R", "8.1.2R", "rectangle"),
    ("8.1.2B", "8.1.2B", "ball"),
    ("8.1.3R", "8.1.3R", "rectangle"),
    ("8.1.4B", "8.1.4B", "ball"),
)
LAB_RB_TASK_SOURCE_CAPTURE_IDS: dict[str, str] = {
    task_id: source_capture_id
    for task_id, source_capture_id, _target_kind in LAB_RB_REVIEW_TASKS
}
LAB_RB_TASK_TARGET_KINDS: dict[str, str | None] = {
    task_id: target_kind
    for task_id, _source_capture_id, target_kind in LAB_RB_REVIEW_TASKS
}


def _lab_rb_task_label(active_module: Any, task_id: str) -> str:
    source_capture_id = LAB_RB_TASK_SOURCE_CAPTURE_IDS[task_id]
    base = str(
        active_module.CAPTURE_REVIEW_CONTEXT_LABELS.get(
            source_capture_id,
            source_capture_id,
        )
    )
    target_kind = LAB_RB_TASK_TARGET_KINDS[task_id]
    if target_kind == "rectangle":
        return f"{base} - RECTANGLE REVIEW (R)"
    if target_kind == "ball":
        return f"{base} - BALL REVIEW (B)"
    return f"{base} - VISUAL ONLY"


def _lab_rb_role_options(active_module: Any, task_id: str):
    """Keep only roles belonging to the single target shown by this task."""

    source_capture_id = LAB_RB_TASK_SOURCE_CAPTURE_IDS[task_id]
    source_options = tuple(
        active_module.CAPTURE_FEATURE_ROLE_OPTIONS.get(source_capture_id, ())
    )
    target_kind = LAB_RB_TASK_TARGET_KINDS[task_id]
    if target_kind is None:
        return ()
    if target_kind == "ball":
        selected = [option for option in source_options if "ball" in option[0]]
    else:
        selected = [
            option
            for option in source_options
            if option[0] != "ignore" and "ball" not in option[0]
        ]
    if any(role == "ignore" for role, _label in source_options):
        selected.append(("ignore", "Ignore this detection"))
    return tuple(selected)


def build_lab_rb_review_library(active_module: Any, library: Any):
    """Keep only evidence already recorded under the active R/B task names."""

    source_positions = {position.id: position for position in library.positions}
    source_images: dict[str, list[Any]] = {}
    for image in library.images:
        source_images.setdefault(str(image.position_id), []).append(image)

    positions: list[Any] = []
    images: list[Any] = []
    for task_id, source_capture_id, _target_kind in LAB_RB_REVIEW_TASKS:
        source_position = source_positions.get(source_capture_id)
        if source_position is None:
            continue
        label = _lab_rb_task_label(active_module, task_id)
        positions.append(
            active_module.VisionPosition(
                id=task_id,
                label=label,
                batches=source_position.batches,
                machine_positions_um=source_position.machine_positions_um,
                camera_settings=source_position.camera_settings,
            )
        )
        for source_image in source_images.get(source_capture_id, ()):
            images.append(
                active_module.VisionPositionImage(
                    position_id=task_id,
                    position_label=label,
                    batch=source_image.batch,
                    path=source_image.path,
                    machine_positions_um=source_image.machine_positions_um,
                    camera_settings=source_image.camera_settings,
                    standard_positions_path=source_image.standard_positions_path,
                    # Old saved ROIs contain combined R+B roles.  They must not
                    # leak into either of the new single-target review screens.
                    default_rois=(),
                    default_roi_roles=(),
                )
            )
    return active_module.VisionPositionLibrary(
        positions=tuple(positions),
        images=tuple(images),
    )


def preprocess_lab_image(image: np.ndarray) -> LabPreprocessedImage:
    """Preprocess one image once so paired R/B tasks can reuse the work."""

    raw = _detector_uint8_image(image)
    scale = BALL_DETECTION_DOWNSAMPLE
    small = _area_downsample(raw, scale)
    enhanced = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(small)
    enhanced = cv2.GaussianBlur(enhanced, (5, 5), 1.2)
    gradient = cv2.magnitude(
        cv2.Sobel(enhanced, cv2.CV_32F, 1, 0, ksize=3),
        cv2.Sobel(enhanced, cv2.CV_32F, 0, 1, ksize=3),
    )
    return LabPreprocessedImage(
        image=raw,
        small=small,
        enhanced=enhanced,
        gradient=gradient,
        scale=scale,
    )


def lab_detector_input_preview(
    image: np.ndarray,
    task_id: str,
) -> LabDetectorInputPreview | None:
    """Return the exact primary downsample for one configured R/B task.

    This is the image *before* task-specific blur, CLAHE, thresholding, or
    gradient work.  It is therefore the honest common point at which the
    operator can inspect information lost by whole-frame downsampling.
    """

    if not LAB_STEP_PROFILES:
        LAB_STEP_PROFILES.update(load_lab_step_profiles())
    profile = LAB_STEP_PROFILES.get(str(task_id))
    if profile is None:
        return None
    prepared = preprocess_lab_image(image)
    target_kind = str(profile["target_kind"])
    view = str(profile["view"])
    if target_kind == "rectangle" and view == "top":
        scale = SEGMENTATION_DOWNSAMPLE
        sampled = _area_downsample(prepared.image, scale)
        purpose = "cyan component search"
        full_resolution_refinement = False
    else:
        scale = prepared.scale
        sampled = prepared.small
        if target_kind == "ball":
            purpose = "ball candidate search"
            full_resolution_refinement = True
        else:
            purpose = "cyan side-band search"
            full_resolution_refinement = False
    return LabDetectorInputPreview(
        task_id=str(task_id),
        target_kind=target_kind,
        view=view,
        purpose=purpose,
        scale=scale,
        source_size_px=tuple(int(value) for value in prepared.image.shape[::-1]),
        sampled_size_px=tuple(int(value) for value in sampled.shape[::-1]),
        sampled_image=sampled,
        full_resolution_refinement=full_resolution_refinement,
    )


def reconstruct_lab_detector_input_preview(
    preview: LabDetectorInputPreview,
) -> np.ndarray:
    """Enlarge reduced samples without inventing intermediate pixel detail."""

    return cv2.resize(
        preview.sampled_image,
        preview.source_size_px,
        interpolation=cv2.INTER_NEAREST,
    )


def _empty_lab_result(
    task_id: str,
    status: str,
    *,
    profile: dict[str, Any] | None = None,
    elapsed_ms: float = 0.0,
) -> LabCyanYellowResult:
    return LabCyanYellowResult(
        task_id=str(task_id),
        source_capture_id=None if profile is None else str(profile["source_capture_id"]),
        target_kind=None if profile is None else str(profile["target_kind"]),
        view=None if profile is None else str(profile["view"]),
        cyan_contours=(),
        yellow=None,
        confidence=0.0,
        status=status,
        selected_component_area_rank=None,
        cyan_support=0.0,
        cyan_area_fraction=0.0,
        threshold=None,
        profile_version=None if profile is None else str(profile["profile_version"]),
        profile_provenance=()
        if profile is None
        else tuple(str(value) for value in profile.get("provenance") or ()),
        geometry_error_px=None,
        candidate_count=None,
        selection_margin=None,
        selection_margin_threshold=None,
        elapsed_ms=float(elapsed_ms),
    )


def _expectation_from_lab_profile(profile: dict[str, Any]) -> AuthorityRectangleExpectation:
    capture_id = str(profile["source_capture_id"])
    return AuthorityRectangleExpectation(
        capture_id=capture_id,
        view=str(profile["view"]),
        polarity=str(profile["polarity"]),
        expected_height_px=float(profile["expected_height_px"]),
        observed_spread_px=float(profile["observed_height_spread_px"]),
        bridge_gap_px=float(profile["interruption_scale_px"]),
        expected_width_px=None
        if profile.get("expected_width_px") is None
        else float(profile["expected_width_px"]),
        observed_width_spread_px=float(profile.get("observed_width_spread_px", 0.0)),
        provenance=tuple(str(value) for value in profile.get("geometry_provenance") or ()),
    )


def _component_area_rank(mask: np.ndarray, x: float, y: float) -> int | None:
    count, labels, statistics, _centroids = cv2.connectedComponentsWithStats(mask, 8)
    if count <= 1:
        return None
    ix = min(mask.shape[1] - 1, max(0, int(round(x))))
    iy = min(mask.shape[0] - 1, max(0, int(round(y))))
    label = int(labels[iy, ix])
    if label <= 0:
        return None
    ordered = sorted(
        range(1, count),
        key=lambda value: int(statistics[value, cv2.CC_STAT_AREA]),
        reverse=True,
    )
    return ordered.index(label) + 1


def _rectangle_component_candidates(
    image: np.ndarray,
    profile: dict[str, Any],
    preprocessed: LabPreprocessedImage | None = None,
) -> tuple[
    SegmentedCyanRegion | None,
    CyanRectangleCandidate | None,
    int | None,
    str | None,
    float | None,
    int | None,
    float | None,
    float | None,
]:
    expectation = _expectation_from_lab_profile(profile)
    if profile["view"] == "side":
        if (
            profile.get("detector_method")
            == "cyan_first_chip_horizon_side_rectangle_v2"
        ):
            cyan, candidate, status, confidence, count, margin, margin_gate = (
                _cyan_first_intermediate_side_detection(
                    image,
                    profile,
                    expectation,
                    small_image=None if preprocessed is None else preprocessed.small,
                )
            )
            return (
                cyan,
                candidate,
                1 if cyan is not None else None,
                status,
                confidence,
                count,
                margin,
                margin_gate,
            )
        if profile.get("detector_method") == "trench_relative_side_rectangle_v1":
            cyan, candidate, status, confidence, count, margin, margin_gate = _trench_relative_side_detection(
                image,
                profile,
                expectation,
                small_image=None if preprocessed is None else preprocessed.small,
            )
            return (
                cyan,
                candidate,
                1 if cyan is not None else None,
                status,
                confidence,
                count,
                margin,
                margin_gate,
            )
        cyan = segment_cyan_region(
            image,
            "bright",
            expectation.bridge_gap_px,
            expectation,
            small_image=None if preprocessed is None else preprocessed.small,
        )
        if cyan is None:
            return None, None, None, None, None, 0, None, SIDE_FINAL_SELECTION_MIN_MARGIN
        candidates = cyan_rectangle_candidates(
            cyan.contours,
            expectation=expectation,
            image_width=image.shape[1],
            image_height=image.shape[0],
            sample_step=cyan.sample_scale,
            sampled_mask=cyan.sampled_mask,
        )
        candidate = candidates[0] if candidates else None
        if candidate is not None:
            candidate = refine_side_rectangle_to_intensity_edge(
                image,
                candidate,
                expectation,
            )
        margin = (
            float(candidates[0].score - candidates[1].score)
            if len(candidates) > 1
            else None
        )
        return (
            cyan,
            candidate,
            1,
            None,
            None,
            len(candidates),
            margin,
            SIDE_FINAL_SELECTION_MIN_MARGIN,
        )

    mask, threshold, scale = _scaled_adaptive_mask(image, "dark")
    small = _area_downsample(image, scale)
    small = cv2.GaussianBlur(small, (0, 0), 1.0)
    intensity_scale = max(8.0, float(np.std(small)))
    primary_factor = float(profile.get("adaptive_threshold_sigma", 0.0))
    factors = list(
        dict.fromkeys((primary_factor, 0.0, -0.40, 0.40, -0.75, 0.75))
    )
    threshold_values = [
        float(np.clip(threshold + factor * intensity_scale, 1.0, 254.0))
        for factor in factors
    ]
    fallback: tuple[SegmentedCyanRegion, int] | None = None
    minimum_area = max(4, int((expectation.expected_height_px / scale) ** 2 * 0.12))
    for candidate_threshold in threshold_values:
        plausible: list[
            tuple[
                tuple[float, float, float, float],
                SegmentedCyanRegion,
                CyanRectangleCandidate,
                int,
            ]
        ] = []
        threshold_mask = np.where(small <= candidate_threshold, 255, 0).astype(
            np.uint8
        )
        prepared = _close_horizontal(
            threshold_mask, expectation.bridge_gap_px, scale
        )
        count, labels, statistics, _centroids = cv2.connectedComponentsWithStats(
            prepared, 8
        )
        ordered = sorted(
            range(1, count),
            key=lambda label: int(statistics[label, cv2.CC_STAT_AREA]),
            reverse=True,
        )
        for area_rank, label in enumerate(ordered, 1):
            area = int(statistics[label, cv2.CC_STAT_AREA])
            if area < minimum_area:
                continue
            selected = np.where(labels == label, 255, 0).astype(np.uint8)
            contours = _mask_contours(selected, scale, external_only=True)
            if not contours:
                continue
            cyan = SegmentedCyanRegion(
                contours=contours,
                threshold=candidate_threshold,
                area_fraction=area / float(mask.size),
                sampled_mask=selected,
                sample_scale=scale,
            )
            if fallback is None or area_rank < fallback[1]:
                fallback = (cyan, area_rank)
            candidates = cyan_rectangle_candidates(
                contours,
                expectation=expectation,
                image_width=image.shape[1],
                image_height=image.shape[0],
                sample_step=scale,
                sampled_mask=selected,
            )
            if not candidates:
                continue
            candidate = candidates[0]
            # A vertically clipped component has no measured outer edge on
            # that side, so it cannot establish a rectangle. Continue through
            # the adaptive thresholds instead of letting an early border band
            # hide a fully observed candidate at a later threshold.
            if (
                candidate.bounds[1] <= 0.0
                or candidate.bounds[3] >= float(image.shape[0] - 1)
            ):
                continue
            width = candidate.bounds[2] - candidate.bounds[0]
            # Geometry selects among independently enumerated components.  It
            # does not alter the component mask or synthesize cyan.
            rank_key = (
                candidate.score,
                width * candidate.support_fraction,
                area,
                -candidate.height_error_px,
            )
            plausible.append((rank_key, cyan, candidate, area_rank))
        if plausible:
            _rank, cyan, candidate, area_rank = max(
                plausible, key=lambda row: row[0]
            )
            candidate = extend_top_rectangle_to_image_edge(
                image,
                cyan,
                candidate,
                expectation,
            )
            return cyan, candidate, area_rank, None, None, None, None, None
    if fallback is None:
        return None, None, None, None, None, None, None, None
    return fallback[0], None, fallback[1], None, None, None, None, None


def ball_context_descriptor(
    image: np.ndarray,
    center: tuple[float, float],
    radius: float,
) -> tuple[float, ...]:
    """Describe local ball and attachment appearance without using location."""

    radius = max(2.0, float(radius))
    patch_size = max(16, int(round(3.2 * radius)))
    patch = cv2.getRectSubPix(
        np.asarray(image, dtype=np.uint8),
        (patch_size, patch_size),
        (float(center[0]), float(center[1])),
    )
    patch = cv2.resize(patch, (48, 48), interpolation=cv2.INTER_AREA)
    patch = cv2.equalizeHist(patch)
    gradient_x = cv2.Sobel(patch, cv2.CV_32F, 1, 0, ksize=3)
    gradient_y = cv2.Sobel(patch, cv2.CV_32F, 0, 1, ksize=3)
    magnitude, angle = cv2.cartToPolar(gradient_x, gradient_y)
    angle = np.mod(angle, np.pi)
    features: list[float] = []
    for top in range(0, 48, 12):
        for left in range(0, 48, 12):
            local_angle = angle[top : top + 12, left : left + 12]
            local_magnitude = magnitude[top : top + 12, left : left + 12]
            bins = np.minimum(7, (local_angle * 8.0 / np.pi).astype(int))
            histogram = np.bincount(
                bins.ravel(),
                weights=local_magnitude.ravel(),
                minlength=8,
            ).astype(np.float32)
            histogram /= float(np.linalg.norm(histogram)) + 1e-6
            features.extend(float(value) for value in histogram)

    normalized = patch.astype(np.float32)
    normalized = (normalized - float(np.mean(normalized))) / (
        float(np.std(normalized)) + 1e-6
    )
    yy, xx = np.mgrid[:48, :48]
    radial_distance = np.sqrt((xx - 23.5) ** 2 + (yy - 23.5) ** 2) / 15.0
    for lower in np.linspace(0.0, 1.8, 9, endpoint=False):
        annulus = (radial_distance >= lower) & (radial_distance < lower + 0.2)
        features.extend(
            (
                float(np.mean(normalized[annulus])),
                float(np.std(normalized[annulus])),
            )
        )
    vector = np.asarray(features, dtype=np.float32)
    vector /= float(np.linalg.norm(vector)) + 1e-6
    return tuple(float(value) for value in vector)


def _radial_candidate_features(
    preprocessed: LabPreprocessedImage,
    x: float,
    y: float,
    radius: float,
    expected_radius: float,
    global_gradient_cutoff: float,
) -> tuple[float, float]:
    scale = preprocessed.scale
    sx, sy = x / scale, y / scale
    sample_radius = expected_radius / scale
    angles = np.linspace(0.0, 2.0 * np.pi, 64, endpoint=False)
    radial = np.arange(
        max(1, int(math.floor(0.76 * sample_radius))),
        max(2, int(math.ceil(1.24 * sample_radius)) + 1),
    )
    best_gradients: list[float] = []
    for angle in angles:
        xs = np.rint(sx + radial * math.cos(float(angle))).astype(int)
        ys = np.rint(sy + radial * math.sin(float(angle))).astype(int)
        valid = (
            (xs >= 0)
            & (ys >= 0)
            & (xs < preprocessed.gradient.shape[1])
            & (ys < preprocessed.gradient.shape[0])
        )
        if np.any(valid):
            best_gradients.append(
                float(np.max(preprocessed.gradient[ys[valid], xs[valid]]))
            )
    if not best_gradients:
        return 0.0, 0.0
    arc_support = float(
        np.mean(np.asarray(best_gradients) >= global_gradient_cutoff)
    )

    local_radius = int(math.ceil(1.30 * sample_radius))
    left = max(0, int(math.floor(sx)) - local_radius)
    right = min(preprocessed.small.shape[1], int(math.ceil(sx)) + local_radius + 1)
    top = max(0, int(math.floor(sy)) - local_radius)
    bottom = min(preprocessed.small.shape[0], int(math.ceil(sy)) + local_radius + 1)
    yy, xx = np.ogrid[top:bottom, left:right]
    distance = np.sqrt((xx - sx) ** 2 + (yy - sy) ** 2)
    local = preprocessed.small[top:bottom, left:right]
    interior = local[distance <= 0.62 * sample_radius]
    annulus = local[
        (distance >= 1.02 * sample_radius) & (distance <= 1.28 * sample_radius)
    ]
    contrast = (
        0.0
        if not len(interior) or not len(annulus)
        else (float(np.mean(annulus)) - float(np.mean(interior))) / 255.0
    )
    return contrast, arc_support


def _enumerate_ball_candidates(
    preprocessed: LabPreprocessedImage,
    profile: dict[str, Any],
) -> list[tuple[float, float, float, float, float, float]]:
    expected_radius = float(profile["expected_radius_px"])
    scale = preprocessed.scale
    sample_radius = expected_radius / scale
    default_accumulator_threshold = 16.0 if expected_radius < 130.0 else 20.0
    accumulator_thresholds = tuple(
        float(value)
        for value in profile.get(
            "hough_accumulator_thresholds",
            (default_accumulator_threshold,),
        )
    )
    raw_hough_rows: list[np.ndarray] = []
    if (
        profile["view"] == "side"
        or expected_radius >= 150.0
        or bool(profile.get("use_hough_candidates", False))
    ):
        for accumulator_threshold in accumulator_thresholds:
            raw_hough = cv2.HoughCircles(
                preprocessed.enhanced,
                cv2.HOUGH_GRADIENT,
                dp=1.0,
                minDist=max(8.0, 0.65 * sample_radius),
                param1=80.0,
                param2=accumulator_threshold,
                minRadius=max(3, int(math.floor(0.48 * sample_radius))),
                maxRadius=max(4, int(math.ceil(1.52 * sample_radius))),
            )
            if raw_hough is not None:
                raw_hough_rows.extend(raw_hough[0][:48])
    raw_candidates: list[tuple[float, float, float]] = []
    raw_candidates.extend(
        (float(x * scale), float(y * scale), float(radius * scale))
        for x, y, radius in raw_hough_rows
    )

    _threshold, bright = cv2.threshold(
        cv2.GaussianBlur(preprocessed.small, (0, 0), 1.0),
        0,
        255,
        cv2.THRESH_BINARY + cv2.THRESH_OTSU,
    )
    foreground = cv2.bitwise_not(bright) if profile["polarity"] == "dark" else bright
    distance = cv2.distanceTransform(foreground, cv2.DIST_L2, 5)
    local_maximum = cv2.dilate(distance, np.ones((9, 9), dtype=np.uint8))
    minimum_peak = 0.42 * sample_radius
    maximum_peak = 1.55 * sample_radius
    ys, xs = np.where(
        (distance >= local_maximum - 1e-5)
        & (distance >= minimum_peak)
        & (distance <= maximum_peak)
    )
    distance_candidates = [
        (
            float(x * scale),
            float(y * scale),
            float(distance[y, x] * scale),
        )
        for x, y in zip(xs, ys)
    ]
    distance_candidates.sort(
        key=lambda row: abs(row[2] - expected_radius)
    )
    # Keep a broad full-frame pool before appearance scoring. Translation can
    # expose extra border/background maxima, so truncating this stage too
    # aggressively can silently discard the unchanged ball candidate.
    raw_candidates.extend(distance_candidates[:128])

    deduplicated: list[tuple[float, float, float]] = []
    for candidate in raw_candidates:
        if any(
            math.hypot(candidate[0] - old[0], candidate[1] - old[1])
            < 0.18 * expected_radius
            for old in deduplicated
        ):
            continue
        deduplicated.append(candidate)

    expected_contrast = float(profile.get("expected_radial_contrast", 0.0))
    contrast_scale = max(
        0.10,
        float(profile.get("observed_radial_contrast_spread", 0.0)) + 0.06,
    )
    radius_scale = max(
        0.16 * expected_radius,
        float(profile.get("observed_radius_spread_px", 0.0)) + 4.0,
    )
    scored: list[tuple[float, float, float, float, float, float]] = []
    global_gradient_cutoff = float(np.percentile(preprocessed.gradient, 85.0))
    for x, y, radius in deduplicated:
        contrast, arc_support = _radial_candidate_features(
            preprocessed,
            x,
            y,
            radius,
            expected_radius,
            global_gradient_cutoff,
        )
        radius_score = math.exp(-abs(radius - expected_radius) / radius_scale)
        contrast_score = math.exp(-abs(contrast - expected_contrast) / contrast_scale)
        score = (
            0.40 * radius_score
            + 0.40 * contrast_score
            + 0.20 * arc_support
        )
        scored.append((score, x, y, radius, contrast, arc_support))
    scored.sort(reverse=True)
    return scored


def _outer_circle_cyan_boundary(
    image: np.ndarray,
    gradient: np.ndarray,
    center: tuple[float, float],
    expected_radius: float,
) -> tuple[tuple[tuple[float, float], ...], float]:
    cx, cy = center
    lower = max(2, int(math.floor(0.55 * expected_radius)))
    upper = max(lower + 2, int(math.ceil(1.45 * expected_radius)))
    radii = np.arange(lower, upper + 1, dtype=float)
    final_points: tuple[tuple[float, float], ...] = ()
    final_angle_points: tuple[tuple[float, tuple[float, float]], ...] = ()
    final_support = 0.0
    for _iteration in range(3):
        angle_rows: list[tuple[float, float, float]] = []
        total_visible = 0
        for angle in np.linspace(0.0, 2.0 * np.pi, 160, endpoint=False):
            xs = np.rint(cx + radii * math.cos(float(angle))).astype(int)
            ys = np.rint(cy + radii * math.sin(float(angle))).astype(int)
            valid = (
                (xs >= 0)
                & (ys >= 0)
                & (xs < image.shape[1])
                & (ys < image.shape[0])
            )
            if np.count_nonzero(valid) < max(2, len(radii) // 3):
                continue
            total_visible += 1
            local_radii = radii[valid]
            local_values = gradient[ys[valid], xs[valid]]
            normalized_strength = local_values / (float(np.max(local_values)) + 1e-6)
            # A bright ring often has a stronger inner edge.  Prefer strong
            # evidence near the calibrated outer radius so cyan follows the
            # physical ball boundary instead of collapsing onto that inner rim.
            radial_score = normalized_strength - 4.0 * np.abs(
                local_radii - expected_radius
            ) / expected_radius
            index = int(np.argmax(radial_score))
            radius = float(local_radii[index])
            angle_rows.append((float(angle), radius, float(local_values[index])))
        if len(angle_rows) < 12:
            return (), 0.0
        strengths = np.asarray([row[2] for row in angle_rows], dtype=float)
        strength_cutoff = max(8.0, float(np.percentile(strengths, 20.0)))
        kept = [row for row in angle_rows if row[2] >= strength_cutoff]
        if len(kept) < 12:
            return (), 0.0
        final_points = tuple(
            (
                cx + radius * math.cos(angle),
                cy + radius * math.sin(angle),
            )
            for angle, radius, _strength in kept
        )
        final_angle_points = tuple(
            (angle, point)
            for (angle, _radius, _strength), point in zip(kept, final_points)
        )
        final_support = len(kept) / float(max(1, total_visible))
        fit = _robust_circle_fit((final_points,))
        if fit is None:
            return (), 0.0
        cx, cy = fit[0], fit[1]
    if not final_angle_points:
        return (), 0.0
    nominal_step = 2.0 * np.pi / 160.0
    maximum_connected_gap = 1.5 * nominal_step
    arcs: list[list[tuple[float, float]]] = []
    active_arc: list[tuple[float, float]] = []
    previous_angle: float | None = None
    for angle, point in final_angle_points:
        if (
            previous_angle is not None
            and angle - previous_angle > maximum_connected_gap
        ):
            if active_arc:
                arcs.append(active_arc)
            active_arc = []
        active_arc.append(point)
        previous_angle = angle
    if active_arc:
        arcs.append(active_arc)
    if len(arcs) > 1:
        wrap_gap = (
            final_angle_points[0][0]
            + 2.0 * np.pi
            - final_angle_points[-1][0]
        )
        if wrap_gap <= maximum_connected_gap:
            arcs[0] = [*arcs[-1], *arcs[0]]
            arcs.pop()
    visible_arcs = tuple(tuple(arc) for arc in arcs if len(arc) >= 2)
    return visible_arcs, float(min(1.0, final_support))


def _polar_cyan_boundary(
    image: np.ndarray,
    center: tuple[float, float],
    expected_radius: float,
    radius_spread: float,
) -> tuple[tuple[tuple[float, float], ...], float]:
    del radius_spread
    blurred = cv2.GaussianBlur(image, (0, 0), 1.2)
    gradient = cv2.magnitude(
        cv2.Sobel(blurred, cv2.CV_32F, 1, 0, ksize=3),
        cv2.Sobel(blurred, cv2.CV_32F, 0, 1, ksize=3),
    )
    return _outer_circle_cyan_boundary(
        image,
        gradient,
        center,
        expected_radius,
    )


def _robust_circle_fit(
    contours: Iterable[Iterable[tuple[float, float]]],
) -> tuple[float, float, float, float] | None:
    points = np.asarray(
        [point for contour in contours for point in contour], dtype=np.float64
    )
    if points.shape[0] < 12:
        return None
    active = np.ones(points.shape[0], dtype=bool)
    center_x = center_y = radius = residual = 0.0
    for _iteration in range(4):
        selected = points[active]
        if selected.shape[0] < 12:
            return None
        matrix = np.column_stack(
            (2.0 * selected[:, 0], 2.0 * selected[:, 1], np.ones(len(selected)))
        )
        target = np.sum(selected * selected, axis=1)
        solution, _residuals, _rank, _singular = np.linalg.lstsq(
            matrix, target, rcond=None
        )
        center_x, center_y, constant = (float(value) for value in solution)
        radius_squared = constant + center_x * center_x + center_y * center_y
        if radius_squared <= 0.0:
            return None
        radius = math.sqrt(radius_squared)
        errors = np.abs(
            np.hypot(points[:, 0] - center_x, points[:, 1] - center_y) - radius
        )
        median_error = float(np.median(errors[active]))
        mad = float(np.median(np.abs(errors[active] - median_error)))
        cutoff = max(3.0, median_error + 3.0 * max(1.0, 1.4826 * mad))
        new_active = errors <= cutoff
        if np.array_equal(new_active, active):
            break
        active = new_active
    selected_errors = np.abs(
        np.hypot(points[active, 0] - center_x, points[active, 1] - center_y) - radius
    )
    residual = float(np.sqrt(np.mean(selected_errors * selected_errors)))
    return center_x, center_y, radius, residual


def _select_ball_candidate(
    preprocessed: LabPreprocessedImage,
    profile: dict[str, Any],
    candidates: Iterable[tuple[float, float, float, float, float, float]],
) -> _BallCandidateSelection | None:
    """Select by local image context after refining each possible outer circle."""

    expected_radius = float(profile["expected_radius_px"])
    descriptor_row = profile.get("context_descriptor") or {}
    template = np.asarray(descriptor_row.get("vector") or (), dtype=np.float32)
    if template.size:
        template /= float(np.linalg.norm(template)) + 1e-6
    raw_rows = tuple(candidates)
    if template.size == BALL_CONTEXT_DESCRIPTOR_LENGTH:
        prescored: list[
            tuple[float, tuple[float, float, float, float, float, float]]
        ] = []
        for raw_candidate in raw_rows:
            raw_score, x, y, _radius, _contrast, _arc = raw_candidate
            descriptor = np.asarray(
                ball_context_descriptor(
                    preprocessed.image,
                    (x, y),
                    expected_radius,
                ),
                dtype=np.float32,
            )
            prescored.append(
                (float(np.dot(descriptor, template)) + 0.02 * raw_score, raw_candidate)
            )
        shortlisted = tuple(
            row[1]
            for row in sorted(prescored, key=lambda row: row[0], reverse=True)[
                :BALL_CONTEXT_CANDIDATE_LIMIT
            ]
        )
    else:
        shortlisted = raw_rows[:BALL_CONTEXT_CANDIDATE_LIMIT]
    blurred = cv2.GaussianBlur(preprocessed.image, (0, 0), 1.2)
    gradient = cv2.magnitude(
        cv2.Sobel(blurred, cv2.CV_32F, 1, 0, ksize=3),
        cv2.Sobel(blurred, cv2.CV_32F, 0, 1, ksize=3),
    )
    ranked: list[tuple[float, _BallCandidateSelection]] = []
    for raw_candidate in shortlisted:
        raw_score, x, y, _radius, _contrast, _arc = raw_candidate
        contours, cyan_support = _outer_circle_cyan_boundary(
            preprocessed.image,
            gradient,
            (x, y),
            expected_radius,
        )
        if not contours:
            continue
        fit = _robust_circle_fit(contours)
        if fit is None:
            continue
        center_x, center_y, _fit_radius, residual = fit
        if template.size == BALL_CONTEXT_DESCRIPTOR_LENGTH:
            descriptor = np.asarray(
                ball_context_descriptor(
                    preprocessed.image,
                    (center_x, center_y),
                    expected_radius,
                ),
                dtype=np.float32,
            )
            context_similarity = float(np.dot(descriptor, template))
        else:
            # Bootstrap compatibility while a new profile is being generated.
            context_similarity = float(raw_score)
        residual_scale = max(4.0, 0.14 * expected_radius)
        rank_score = (
            context_similarity
            + 0.02 * float(raw_score)
            - 0.02 * min(2.0, residual / residual_scale)
        )
        ranked.append(
            (
                rank_score,
                _BallCandidateSelection(
                    selection_score=float(max(0.0, min(1.0, context_similarity))),
                    context_similarity=context_similarity,
                    center=(center_x, center_y),
                    contours=contours,
                    cyan_support=cyan_support,
                    fit=fit,
                    rank_score=float(rank_score),
                    runner_up_margin=None,
                    candidate_count=0,
                ),
            )
        )
    if not ranked:
        return None
    ranked.sort(key=lambda row: row[0], reverse=True)
    # Multiple Hough/distance seeds can converge onto the same physical ball.
    # Collapse those duplicate refinements before measuring ambiguity between
    # genuinely distinct objects.
    distinct: list[tuple[float, _BallCandidateSelection]] = []
    for rank_score, selection in ranked:
        if any(
            math.hypot(
                selection.center[0] - other.center[0],
                selection.center[1] - other.center[1],
            )
            < 0.50 * expected_radius
            for _other_score, other in distinct
        ):
            continue
        distinct.append((rank_score, selection))
    best_rank, best = distinct[0]
    runner_up_margin = (
        float(best_rank - distinct[1][0]) if len(distinct) > 1 else None
    )
    return replace(
        best,
        rank_score=float(best_rank),
        runner_up_margin=runner_up_margin,
        candidate_count=len(distinct),
    )


def detect_lab_target(
    image: np.ndarray,
    task_id: str,
    *,
    preprocessed: LabPreprocessedImage | None = None,
) -> LabCyanYellowResult:
    """Detect one configured R/B task as cyan evidence then yellow geometry."""

    started = time.perf_counter()
    if not LAB_STEP_PROFILES:
        LAB_STEP_PROFILES.update(load_lab_step_profiles())
    profile = LAB_STEP_PROFILES.get(str(task_id))
    if profile is None:
        return _empty_lab_result(
            str(task_id),
            "MISSING_STEP_PROFILE",
            elapsed_ms=(time.perf_counter() - started) * 1000.0,
        )
    try:
        prepared = preprocessed or preprocess_lab_image(image)
    except ValueError:
        return _empty_lab_result(
            str(task_id),
            "PROFILE_MISMATCH",
            profile=profile,
            elapsed_ms=(time.perf_counter() - started) * 1000.0,
        )
    if list(prepared.image.shape[::-1]) != list(profile["frame_size_px"]):
        return _empty_lab_result(
            str(task_id),
            "PROFILE_MISMATCH",
            profile=profile,
            elapsed_ms=(time.perf_counter() - started) * 1000.0,
        )

    if profile["target_kind"] == "rectangle":
        (
            cyan,
            candidate,
            area_rank,
            status_hint,
            confidence_hint,
            rectangle_candidate_count,
            rectangle_selection_margin,
            rectangle_selection_margin_threshold,
        ) = (
            _rectangle_component_candidates(
            prepared.image,
            profile,
            prepared,
            )
        )
        elapsed = (time.perf_counter() - started) * 1000.0
        if cyan is None:
            return _empty_lab_result(
                str(task_id),
                status_hint or "NO_CYAN",
                profile=profile,
                elapsed_ms=elapsed,
            )
        yellow = None
        status = "NO_YELLOW"
        confidence = 0.0
        support = 0.0
        geometry_error = None
        if candidate is not None:
            yellow = LabYellowRectangle(kind="rectangle", bounds=candidate.bounds)
            support = candidate.support_fraction
            geometry_error = candidate.height_error_px
            uncertainty = max(
                float(cyan.sample_scale),
                float(profile["observed_height_spread_px"]) + cyan.sample_scale,
            )
            geometry_confidence = max(0.0, 1.0 - geometry_error / uncertainty)
            if status_hint is not None:
                confidence = float(confidence_hint or 0.0)
                status = status_hint
            else:
                confidence = float(support * geometry_confidence)
                status = (
                    "OK"
                    if support >= CYAN_RECTANGLE_MIN_SUPPORT_FRACTION
                    else "YELLOW_UNSUPPORTED"
                )
        elif status_hint is not None:
            status = status_hint
            confidence = float(confidence_hint or 0.0)
        if (
            candidate is not None
            and str(profile["view"]) == "side"
            and candidate.bounds[0] <= 0.0
            and status == "OK"
        ):
            # Top, bottom, and the right endpoint remain useful evidence, but
            # the image boundary is not an observed left edge.
            status = "PARTIAL_LEFT_CLIPPED"
            confidence *= 0.85
        return LabCyanYellowResult(
            task_id=str(task_id),
            source_capture_id=str(profile["source_capture_id"]),
            target_kind="rectangle",
            view=str(profile["view"]),
            cyan_contours=cyan.contours,
            yellow=yellow,
            confidence=confidence,
            status=status,
            selected_component_area_rank=area_rank,
            cyan_support=support,
            cyan_area_fraction=cyan.area_fraction,
            threshold=cyan.threshold,
            profile_version=str(profile["profile_version"]),
            profile_provenance=tuple(str(v) for v in profile.get("provenance") or ()),
            geometry_error_px=geometry_error,
            candidate_count=rectangle_candidate_count,
            selection_margin=rectangle_selection_margin,
            selection_margin_threshold=rectangle_selection_margin_threshold,
            elapsed_ms=elapsed,
        )

    candidates = _enumerate_ball_candidates(prepared, profile)
    if not candidates:
        return _empty_lab_result(
            str(task_id),
            "NO_CYAN",
            profile=profile,
            elapsed_ms=(time.perf_counter() - started) * 1000.0,
        )
    selection = _select_ball_candidate(prepared, profile, candidates)
    elapsed = (time.perf_counter() - started) * 1000.0
    if selection is None:
        return _empty_lab_result(
            str(task_id), "NO_CYAN", profile=profile, elapsed_ms=elapsed
        )
    selection_score = selection.selection_score
    contours = selection.contours
    cyan_support = selection.cyan_support
    fit = selection.fit
    center_x, center_y, _radius, _residual = fit
    _threshold, binary = cv2.threshold(
        prepared.small,
        0,
        255,
        cv2.THRESH_BINARY + cv2.THRESH_OTSU,
    )
    foreground = (
        cv2.bitwise_not(binary) if profile["polarity"] == "dark" else binary
    )
    area_rank = _component_area_rank(
        foreground, center_x / prepared.scale, center_y / prepared.scale
    )
    yellow = None
    status = "NO_YELLOW"
    confidence = 0.0
    geometry_error = None
    if fit is not None:
        center_x, center_y, radius, residual = fit
        expected_radius = float(profile["expected_radius_px"])
        geometry_error = abs(radius - expected_radius)
        radius_tolerance = max(
            10.0,
            2.0 * float(profile["observed_radius_spread_px"]),
            float(profile.get("radius_tolerance_fraction", 0.20))
            * expected_radius,
        )
        supported = (
            geometry_error <= radius_tolerance
            and residual <= max(4.0, 0.14 * expected_radius)
            and cyan_support >= 0.45
        )
        yellow = LabYellowCircle(
            kind="circle",
            center=(center_x, center_y),
            radius_px=radius,
            residual_px=residual,
            visible_arc_fraction=cyan_support,
        )
        ambiguous = (
            selection.runner_up_margin is not None
            and selection.runner_up_margin < BALL_FINAL_SELECTION_MIN_MARGIN
        )
        status = (
            "OK_AMBIGUOUS"
            if supported and ambiguous
            else ("OK" if supported else "YELLOW_UNSUPPORTED")
        )
        confidence = float(
            max(0.0, min(1.0, selection_score))
            * max(0.0, 1.0 - geometry_error / radius_tolerance)
            * max(0.0, 1.0 - residual / max(4.0, 0.14 * expected_radius))
            * min(1.0, cyan_support / 0.75)
        )
        if ambiguous:
            confidence *= max(
                0.0,
                selection.runner_up_margin / BALL_FINAL_SELECTION_MIN_MARGIN,
            )
    return LabCyanYellowResult(
        task_id=str(task_id),
        source_capture_id=str(profile["source_capture_id"]),
        target_kind="ball",
        view=str(profile["view"]),
        cyan_contours=contours,
        yellow=yellow,
        confidence=confidence,
        status=status,
        selected_component_area_rank=area_rank,
        cyan_support=cyan_support,
        cyan_area_fraction=float(
            math.pi * float(profile["expected_radius_px"]) ** 2
            / float(prepared.image.size)
        ),
        threshold=float(_threshold),
        profile_version=str(profile["profile_version"]),
        profile_provenance=tuple(str(v) for v in profile.get("provenance") or ()),
        geometry_error_px=geometry_error,
        candidate_count=selection.candidate_count,
        selection_margin=selection.runner_up_margin,
        selection_margin_threshold=BALL_FINAL_SELECTION_MIN_MARGIN,
        elapsed_ms=(time.perf_counter() - started) * 1000.0,
    )


def detect_cyan_trench_right(
    image: np.ndarray,
    *,
    reference_rectangle: LabYellowRectangle | tuple[float, float, float, float] | None = None,
) -> CyanTrenchRightDetection:
    """Propose trench right relative to the detected top-view laser rectangle.

    The target rectangle supplies only a translation-invariant laser-short-edge and
    vertical reference span.  The proposed X coordinate still requires an
    independently observed near-vertical dark-left to bright-right edge.  A
    close spatially distinct runner-up fails closed.  When the caller already
    has the 6.1.1R yellow result it should pass it to avoid duplicate work.
    """

    array = np.asarray(image)
    if array.ndim == 3:
        array = cv2.cvtColor(array, cv2.COLOR_BGR2GRAY)
    if array.ndim != 2 or array.size == 0:
        raise ValueError("trench-right detection requires a non-empty grayscale image")
    gray = np.clip(array, 0, 255).astype(np.uint8, copy=False)
    height, width = gray.shape

    if reference_rectangle is None:
        automatic_reference = detect_lab_target(gray, "6.1.1R")
        if isinstance(automatic_reference.yellow, LabYellowRectangle):
            reference_rectangle = automatic_reference.yellow
    reference_bounds: tuple[float, float, float, float] | None
    if isinstance(reference_rectangle, LabYellowRectangle):
        reference_bounds = tuple(float(value) for value in reference_rectangle.bounds)
    elif reference_rectangle is None:
        reference_bounds = None
    else:
        values = tuple(float(value) for value in reference_rectangle)
        reference_bounds = values if len(values) == 4 else None

    contrast_band = max(2, int(round(TRENCH_RIGHT_CONTRAST_BAND_FRACTION * width)))
    search_x1 = 0
    search_y1 = 0
    search_y2 = height
    reference_span = float(height)
    if reference_bounds is not None:
        left, top, laser_short_edge, bottom = reference_bounds
        reference_height = bottom - top
        if laser_short_edge <= left or reference_height <= 0.0:
            reference_bounds = None
        else:
            minimum_gap = max(2 * contrast_band + 2, int(round(0.05 * (laser_short_edge - left))))
            search_x1 = max(0, min(width - 1, int(math.floor(laser_short_edge + minimum_gap))))
            extension = TRENCH_RIGHT_REFERENCE_SPAN_EXTENSION_RATIO * reference_height
            search_y1 = max(0, int(math.floor(top - extension)))
            search_y2 = min(height, int(math.ceil(bottom + extension)) + 1)
            reference_span = float(max(1, search_y2 - search_y1))
    if search_x1 >= width - 2 or search_y2 - search_y1 < 3:
        return CyanTrenchRightDetection("MISSING", None, 0, None)

    search = gray[search_y1:search_y2, search_x1:]
    blurred = cv2.GaussianBlur(search, (0, 0), 1.2)
    horizontal_gradient = cv2.Sobel(blurred, cv2.CV_32F, 1, 0, ksize=3)
    magnitude = np.abs(horizontal_gradient)
    edge_threshold = float(np.percentile(magnitude, 92.0))
    if not math.isfinite(edge_threshold) or edge_threshold <= 0.0:
        return CyanTrenchRightDetection("MISSING", None, 0, None)
    edge_mask = np.where(magnitude >= edge_threshold, 255, 0).astype(np.uint8)
    raw_lines = cv2.HoughLinesP(
        edge_mask,
        1.0,
        np.pi / 1800.0,
        threshold=max(20, int(round(0.03 * min(height, search.shape[0])))),
        minLineLength=max(30, int(round(TRENCH_RIGHT_MIN_VERTICAL_SPAN_FRACTION * height))),
        maxLineGap=max(5, int(round(0.02 * height))),
    )
    if raw_lines is None:
        return CyanTrenchRightDetection("MISSING", None, 0, None)

    dynamic_range = float(np.percentile(gray, 95.0) - np.percentile(gray, 5.0))
    minimum_contrast = max(5.0, 0.05 * dynamic_range)
    candidates: list[CyanTrenchRightProposal] = []
    for raw_line in raw_lines:
        local_x1, local_y1, local_x2, local_y2 = (int(value) for value in raw_line[0])
        x1 = local_x1 + search_x1
        x2 = local_x2 + search_x1
        y1 = local_y1 + search_y1
        y2 = local_y2 + search_y1
        horizontal_span = abs(x2 - x1)
        vertical_span = abs(y2 - y1)
        if vertical_span < max(
            TRENCH_RIGHT_MIN_VERTICAL_SPAN_FRACTION * height,
            2.0 * horizontal_span,
        ):
            continue
        sample_step = max(1, int(vertical_span // 40) or 1)
        contrasts: list[float] = []
        local_polarities: list[float] = []
        for sample_y in range(
            max(0, min(y1, y2)),
            min(height, max(y1, y2) + 1),
            sample_step,
        ):
            line_x = (
                0.5 * (x1 + x2)
                if y2 == y1
                else x1 + (x2 - x1) * (sample_y - y1) / (y2 - y1)
            )
            sample_x = int(round(line_x))
            if sample_x - 2 * contrast_band < 0 or sample_x + 2 * contrast_band >= width:
                continue
            left = float(
                np.median(gray[sample_y, sample_x - 2 * contrast_band : sample_x - contrast_band])
            )
            right = float(
                np.median(gray[sample_y, sample_x + contrast_band : sample_x + 2 * contrast_band])
            )
            contrasts.append(right - left)
            immediate_left = float(
                np.median(gray[sample_y, sample_x - contrast_band : sample_x])
            )
            immediate_right = float(
                np.median(
                    gray[
                        sample_y,
                        sample_x + 1 : sample_x + contrast_band + 1,
                    ]
                )
            )
            local_polarities.append(immediate_right - immediate_left)
        if not contrasts:
            continue
        contrast = float(np.median(contrasts))
        support = float(sum(value > 0.0 for value in contrasts) / len(contrasts))
        local_contrast = float(np.median(local_polarities))
        local_support = float(
            sum(value > 0.0 for value in local_polarities) / len(local_polarities)
        )
        if (
            contrast < minimum_contrast
            or support < 0.75
            or local_contrast <= 0.0
            or local_support < 0.60
        ):
            continue
        normalized_span = min(1.0, vertical_span / max(1.0, reference_span))
        separation_score = 1.0
        if reference_bounds is not None:
            reference_width = max(1.0, reference_bounds[2] - reference_bounds[0])
            midpoint_x = 0.5 * (x1 + x2)
            separation_score = min(
                1.0,
                max(0.0, midpoint_x - reference_bounds[2])
                / (0.65 * reference_width),
            )
        candidates.append(
            CyanTrenchRightProposal(
                x1=float(x1),
                y1=float(y1),
                x2=float(x2),
                y2=float(y2),
                score=float(
                    contrast
                    * support
                    * normalized_span
                    * separation_score
                ),
                contrast=contrast,
                support_fraction=support,
                vertical_span_px=float(vertical_span),
            )
        )
    if not candidates:
        return CyanTrenchRightDetection("MISSING", None, 0, None)

    candidates.sort(key=lambda candidate: candidate.score, reverse=True)
    spatially_distinct: list[CyanTrenchRightProposal] = []
    separation = TRENCH_RIGHT_CLUSTER_SEPARATION_FRACTION * width
    for candidate in candidates:
        midpoint_x = 0.5 * (candidate.x1 + candidate.x2)
        if all(
            abs(midpoint_x - 0.5 * (other.x1 + other.x2)) > separation
            for other in spatially_distinct
        ):
            spatially_distinct.append(candidate)
    best = spatially_distinct[0]
    ambiguity_ratio = (
        spatially_distinct[1].score / best.score
        if len(spatially_distinct) > 1 and best.score > 0.0
        else 0.0
    )
    if ambiguity_ratio >= TRENCH_RIGHT_AMBIGUITY_RATIO:
        return CyanTrenchRightDetection(
            "AMBIGUOUS",
            None,
            len(spatially_distinct),
            float(ambiguity_ratio),
        )
    return CyanTrenchRightDetection(
        "OK",
        best,
        len(spatially_distinct),
        float(ambiguity_ratio),
    )


def _build_uint8_intensity_fast_path(active_module: Any, original_converter):
    def root_lab_anchor_intensity_image(gray_image: np.ndarray):
        if (
            gray_image.ndim == 2
            and gray_image.shape[::-1] == active_module.STRUCTURAL_ANCHOR_IMAGE_SIZE_PX
        ):
            image = np.asarray(gray_image)
            if image.size and image.dtype == np.uint8 and int(np.max(image)) > 1:
                return image
        return original_converter(gray_image)

    root_lab_anchor_intensity_image.__name__ = "_root_lab_anchor_intensity_image"
    return root_lab_anchor_intensity_image


def install_root_lab_vision_logic(active_module: Any) -> None:
    """Install the shared segmentation-first structural detector in the Lab."""

    if getattr(active_module, "_ROOT_LAB_VISION_LOGIC_INSTALLED", False):
        return

    original_converter = active_module._anchor_intensity_image
    original_anchored_default_rois = active_module.anchored_default_rois
    original_draw_structural_anchor_overlay = (
        active_module.VisionRecognitionLab._draw_structural_anchor_overlay
    )
    original_install_library = active_module.VisionRecognitionLab._install_library
    original_load_image = active_module.VisionRecognitionLab._load_image
    original_expected_role_for_capture = active_module.expected_role_for_capture
    active_module._anchor_intensity_image = _build_uint8_intensity_fast_path(
        active_module,
        original_converter,
    )

    expectations = load_authority_rectangle_expectations(active_module)
    AUTHORITY_RECTANGLE_EXPECTATIONS.clear()
    AUTHORITY_RECTANGLE_EXPECTATIONS.update(expectations)
    LAB_RB_DATASET.clear()
    dataset_path = Path(__file__).resolve().with_name(RB_DATASET_FILENAME)
    if dataset_path.is_file():
        LAB_RB_DATASET.update(load_rb_curated_dataset())
    LAB_STEP_PROFILES.clear()
    LAB_STEP_PROFILES.update(load_lab_step_profiles())

    # The standalone UI and cleanroom UI use the same active task names.  Old
    # combined capture IDs are deliberately not translated into this contract.
    active_module.DEFAULT_START_POSITION_ID = "2.1.1R"
    active_module.VISION_RECOGNITION_LAB_VERSION = "v5-rb"
    active_module.VISION_RECOGNITION_LAB_TITLE = (
        "Vision Recognition Lab v5 - Separate R/B Reviews"
    )
    for task_id in LAB_RB_TASK_SOURCE_CAPTURE_IDS:
        active_module.CAPTURE_REVIEW_CONTEXT_LABELS[task_id] = _lab_rb_task_label(
            active_module,
            task_id,
        )
        active_module.CAPTURE_FEATURE_ROLE_OPTIONS[task_id] = _lab_rb_role_options(
            active_module,
            task_id,
        )

    def root_lab_expected_role_for_capture(capture_id: str, shape_kind: str) -> str:
        task_id = str(capture_id)
        source_capture_id = LAB_RB_TASK_SOURCE_CAPTURE_IDS.get(task_id)
        if source_capture_id is None:
            return original_expected_role_for_capture(task_id, shape_kind)
        allowed_roles = tuple(
            role
            for role, _label in active_module.CAPTURE_FEATURE_ROLE_OPTIONS.get(
                task_id,
                (),
            )
            if role != "ignore"
        )
        preferred = original_expected_role_for_capture(source_capture_id, shape_kind)
        if preferred in allowed_roles:
            return preferred
        return allowed_roles[0] if allowed_roles else "ignore"

    root_lab_expected_role_for_capture.__name__ = (
        "root_lab_expected_role_for_capture"
    )
    active_module.expected_role_for_capture = root_lab_expected_role_for_capture

    def root_lab_detect_structural_anchor(gray_image: np.ndarray, capture_id: str):
        profile = active_module.STRUCTURAL_ANCHOR_PROFILES.get(str(capture_id))
        image = active_module._anchor_intensity_image(gray_image)
        if profile is None or image is None:
            return None
        expectation = AUTHORITY_RECTANGLE_EXPECTATIONS.get(str(capture_id))
        polarity = "dark" if profile.view == "top" else "bright"
        bridge_gap = 0.0 if expectation is None else expectation.bridge_gap_px
        cyan = segment_cyan_region(image, polarity, bridge_gap, expectation)
        if cyan is None:
            return None

        selected = None
        if expectation is not None:
            candidates = cyan_rectangle_candidates(
                cyan.contours,
                expectation=expectation,
                image_width=image.shape[1],
                image_height=image.shape[0],
                sample_step=cyan.sample_scale,
                sampled_mask=cyan.sampled_mask,
            )
            if candidates:
                selected = candidates[0]
                if profile.view == "top":
                    selected = extend_top_rectangle_to_image_edge(
                        image,
                        cyan,
                        selected,
                        expectation,
                    )
                else:
                    selected = refine_side_rectangle_to_intensity_edge(
                        image,
                        selected,
                        expectation,
                    )

        points = [point for contour in cyan.contours for point in contour]
        cyan_left = min(point[0] for point in points)
        cyan_top = min(point[1] for point in points)
        cyan_right = max(point[0] for point in points)
        cyan_bottom = max(point[1] for point in points)
        if selected is None:
            anchor_x = cyan_right
            anchor_y = (cyan_top + cyan_bottom) / 2.0
            anchor_span = cyan_bottom - cyan_top
            bounds = None
            pair_score = 0.0
            support = 0.0
        else:
            left, top, right, bottom = selected.bounds
            bounds = (float(left), float(top), float(right), float(bottom))
            anchor_x = right
            anchor_y = (top + bottom) / 2.0
            anchor_span = bottom - top
            pair_score = selected.score
            support = selected.support_fraction

        return active_module.StructuralAnchor(
            capture_id=str(capture_id),
            view=profile.view,
            x=float(anchor_x),
            y=float(anchor_y),
            span=float(anchor_span),
            edge_pair_score=float(pair_score),
            endpoint_score=float(support),
            area_score=cyan.area_fraction,
            dark_threshold=cyan.threshold if polarity == "dark" else None,
            bright_threshold=cyan.threshold if polarity == "bright" else None,
            silhouette_contours=cyan.contours,
            appendage_bounds=bounds if profile.view == "top" else None,
            side_overhang_bounds=bounds if profile.view == "side" else None,
        )

    root_lab_detect_structural_anchor.__name__ = "root_lab_detect_structural_anchor"
    active_module.detect_structural_anchor = root_lab_detect_structural_anchor

    def root_lab_anchored_default_rois(gray_image: np.ndarray, capture_id: str):
        result = original_anchored_default_rois(gray_image, capture_id)
        if result is None:
            return None
        if structural_anchor_status(result.anchor, gray_image.shape[0]) != "OK":
            return active_module.AnchoredROIResult(
                anchor=result.anchor,
                role_rois=(),
            )
        return result

    root_lab_anchored_default_rois.__name__ = "root_lab_anchored_default_rois"
    active_module.anchored_default_rois = root_lab_anchored_default_rois

    def root_lab_install_library(self, library) -> None:
        position_ids = {str(position.id) for position in library.positions}
        already_split = any(
            position_id.endswith(("R", "B"))
            for position_id in position_ids
        )
        review_library = (
            library
            if already_split
            else build_lab_rb_review_library(active_module, library)
        )
        original_install_library(self, review_library)

    root_lab_install_library.__name__ = "root_lab_install_library"
    active_module.VisionRecognitionLab._install_library = root_lab_install_library

    def root_lab_result_to_anchor(result: LabCyanYellowResult):
        if not result.cyan_contours:
            return None
        points = [point for contour in result.cyan_contours for point in contour]
        if not points:
            return None
        left = min(point[0] for point in points)
        top = min(point[1] for point in points)
        right = max(point[0] for point in points)
        bottom = max(point[1] for point in points)
        rectangle_bounds = None
        if isinstance(result.yellow, LabYellowRectangle):
            rectangle_bounds = tuple(float(value) for value in result.yellow.bounds)
            anchor_x = rectangle_bounds[2]
            anchor_y = 0.5 * (rectangle_bounds[1] + rectangle_bounds[3])
            anchor_span = rectangle_bounds[3] - rectangle_bounds[1]
        elif isinstance(result.yellow, LabYellowCircle):
            anchor_x, anchor_y = result.yellow.center
            anchor_span = 2.0 * result.yellow.radius_px
        else:
            anchor_x = right
            anchor_y = 0.5 * (top + bottom)
            anchor_span = bottom - top
        profile = LAB_STEP_PROFILES.get(result.task_id) or {}
        polarity = str(profile.get("polarity") or "")
        return active_module.StructuralAnchor(
            capture_id=result.task_id,
            view=str(result.view or profile.get("view") or "top"),
            x=float(anchor_x),
            y=float(anchor_y),
            span=float(anchor_span),
            edge_pair_score=float(result.confidence),
            endpoint_score=float(result.cyan_support),
            area_score=float(result.cyan_area_fraction),
            dark_threshold=result.threshold if polarity == "dark" else None,
            bright_threshold=result.threshold if polarity == "bright" else None,
            silhouette_contours=result.cyan_contours,
            appendage_bounds=(
                rectangle_bounds if result.view == "top" else None
            ),
            side_overhang_bounds=(
                rectangle_bounds if result.view == "side" else None
            ),
        )

    def root_lab_load_image(self, image) -> None:
        # Prevent a previous task's result from being redrawn during the base
        # loader's initial render.
        self._lab_cyan_yellow_result = None
        original_load_image(self, image)
        task_id = str(image.position_id)
        if task_id not in LAB_RB_TASK_TARGET_KINDS:
            return
        target_kind = LAB_RB_TASK_TARGET_KINDS[task_id]
        if target_kind is None:
            self._structural_anchor = None
            self.tool_status_var.set(
                f"{task_id} is visual-only; no rectangle or ball detector runs"
            )
            self._render_current_image()
            return
        source_image = getattr(self, "_source_gray_image", None)
        if source_image is None:
            return
        result = detect_lab_target(source_image, task_id)
        self._lab_cyan_yellow_result = result
        self._structural_anchor = root_lab_result_to_anchor(result)
        self._rois.clear()
        self._roi_role_hints = {}
        self._predicted_active_roi_indices = set()
        self._recognition_result = None
        self._populate_recognition_tree(None)
        self._update_roi_count()
        self._refresh_parameter_visibility()
        if target_kind == "ball":
            margin = (
                "-"
                if result.selection_margin is None
                else f"{result.selection_margin:.4f}"
            )
            detector_detail = (
                f"candidates {result.candidate_count if result.candidate_count is not None else '-'} | "
                f"margin {margin}"
            )
        elif result.view == "top":
            area_rank = (
                "-"
                if result.selected_component_area_rank is None
                else str(result.selected_component_area_rank)
            )
            detector_detail = (
                f"pair support {result.cyan_support:.2f} | component rank {area_rank}"
            )
        else:
            detector_detail = f"pair support {result.cyan_support:.2f}"
        self.tool_status_var.set(
            f"{task_id} {target_kind.upper()} | {result.status} | "
            f"confidence {result.confidence:.2f} | {detector_detail} | "
            f"{result.elapsed_ms:.0f} ms"
        )
        self._render_current_image()

    root_lab_load_image.__name__ = "root_lab_load_image"
    active_module.VisionRecognitionLab._load_image = root_lab_load_image

    def root_lab_draw_structural_anchor_overlay(self) -> None:
        task_id = str(getattr(self, "_capture_id", "") or "")
        if task_id in LAB_RB_TASK_TARGET_KINDS:
            result = getattr(self, "_lab_cyan_yellow_result", None)
            if result is None:
                return
            legacy_variable = getattr(self, "show_structural_anchor_var", None)

            def overlay_enabled(variable_name: str) -> bool:
                variable = getattr(self, variable_name, None)
                if variable is not None:
                    return bool(variable.get())
                return legacy_variable is None or bool(legacy_variable.get())

            show_cyan = overlay_enabled("show_silhouette_overlay_var")
            show_yellow = overlay_enabled("show_feature_bounds_overlay_var")
            if not show_cyan and not show_yellow:
                return
            tags = ("structural_anchor_overlay", "root_lab_rb_overlay")
            cyan_color = "#00f0ff"
            yellow_color = "#ffe45c"
            status_color = (
                "#5cff72"
                if result.status == "OK"
                else (
                    "#ff4d6d"
                    if result.status in {"NO_CYAN", "YELLOW_UNSUPPORTED"}
                    else "#ffb000"
                )
            )
            canvas_contours = tuple(
                tuple(
                    self._image_to_canvas_point(point_x, point_y)
                    for point_x, point_y in contour
                )
                for contour in result.cyan_contours
                if len(contour) >= 2
            )
            target_kind = LAB_RB_TASK_TARGET_KINDS.get(task_id) or "visual"
            if show_cyan:
                for contour in canvas_contours:
                    closed = (
                        contour
                        if target_kind == "ball"
                        else (contour + (contour[0],) if len(contour) >= 3 else contour)
                    )
                    self.image_canvas.create_line(
                        *(coordinate for point in closed for coordinate in point),
                        fill=cyan_color,
                        width=2,
                        tags=tags,
                    )
            if show_yellow and isinstance(result.yellow, LabYellowRectangle):
                left, top, right, bottom = result.yellow.bounds
                corners = tuple(
                    self._image_to_canvas_point(point_x, point_y)
                    for point_x, point_y in (
                        (left, top),
                        (right, top),
                        (right, bottom),
                        (left, bottom),
                        (left, top),
                    )
                )
                self.image_canvas.create_line(
                    *(coordinate for point in corners for coordinate in point),
                    fill=yellow_color,
                    width=3,
                    tags=tags,
                )
            elif show_yellow and isinstance(result.yellow, LabYellowCircle):
                center_x, center_y = result.yellow.center
                canvas_x, canvas_y = self._image_to_canvas_point(
                    center_x,
                    center_y,
                )
                radius_x, _radius_y = self._image_to_canvas_point(
                    center_x + result.yellow.radius_px,
                    center_y,
                )
                canvas_radius = abs(radius_x - canvas_x)
                self.image_canvas.create_oval(
                    canvas_x - canvas_radius,
                    canvas_y - canvas_radius,
                    canvas_x + canvas_radius,
                    canvas_y + canvas_radius,
                    outline=yellow_color,
                    width=3,
                    tags=tags,
                )
            if canvas_contours:
                label_x = min(point[0] for contour in canvas_contours for point in contour)
                label_y = min(point[1] for contour in canvas_contours for point in contour) - 5
            else:
                label_x, label_y = self._image_to_canvas_point(12.0, 32.0)
            self.image_canvas.create_text(
                label_x,
                label_y,
                text=(
                    f"{task_id} {target_kind.upper()} | {result.status} | "
                    f"c={result.confidence:.2f}"
                ),
                fill=status_color,
                anchor="sw",
                font=("Segoe UI", 9, "bold"),
                tags=tags,
            )
            self.image_canvas.tag_raise("structural_anchor_overlay")
            return
        original_draw_structural_anchor_overlay(self)
        anchor = getattr(self, "_structural_anchor", None)
        source_image = getattr(self, "_source_gray_image", None)
        if anchor is None or source_image is None:
            return
        status = structural_anchor_status(anchor, source_image.shape[0])
        if status == "OK":
            return
        canvas_x, canvas_y = self._image_to_canvas_point(anchor.x, anchor.y)
        color = (
            "#ff4d6d"
            if status in {"NO_CYAN", "YELLOW_UNSUPPORTED"}
            else "#ffb000"
        )
        self.image_canvas.create_text(
            canvas_x,
            canvas_y,
            text=f"VISION: {status}",
            fill=color,
            anchor="sw",
            font=("Segoe UI", 10, "bold"),
            tags=("structural_anchor_overlay", "root_lab_vision_status"),
        )
        self.image_canvas.tag_raise("structural_anchor_overlay")

    root_lab_draw_structural_anchor_overlay.__name__ = (
        "root_lab_draw_structural_anchor_overlay"
    )
    active_module.VisionRecognitionLab._draw_structural_anchor_overlay = (
        root_lab_draw_structural_anchor_overlay
    )

    active_module.AuthorityRectangleExpectation = AuthorityRectangleExpectation
    active_module.SegmentedCyanRegion = SegmentedCyanRegion
    active_module.CyanRectangleCandidate = CyanRectangleCandidate
    active_module.LabYellowRectangle = LabYellowRectangle
    active_module.LabYellowCircle = LabYellowCircle
    active_module.LabPreprocessedImage = LabPreprocessedImage
    active_module.LabDetectorInputPreview = LabDetectorInputPreview
    active_module.LabCyanYellowResult = LabCyanYellowResult
    active_module.AUTHORITY_RECTANGLE_EXPECTATIONS = AUTHORITY_RECTANGLE_EXPECTATIONS
    active_module.load_authority_rectangle_expectations = (
        load_authority_rectangle_expectations
    )
    active_module.segment_cyan_region = segment_cyan_region
    active_module.cyan_vertical_interval_pairs = cyan_vertical_interval_pairs
    active_module.cyan_rectangle_candidates = cyan_rectangle_candidates
    active_module.extend_top_rectangle_to_image_edge = (
        extend_top_rectangle_to_image_edge
    )
    active_module.refine_side_rectangle_to_intensity_edge = (
        refine_side_rectangle_to_intensity_edge
    )
    active_module.cyan_rectangle_support_fraction = cyan_rectangle_support_fraction
    active_module.cyan_rectangle_is_supported = cyan_rectangle_is_supported
    active_module.structural_anchor_status = structural_anchor_status
    active_module.load_rb_curated_dataset = load_rb_curated_dataset
    active_module.load_lab_step_profiles = load_lab_step_profiles
    active_module.validate_lab_step_profile_document = (
        validate_lab_step_profile_document
    )
    active_module.preprocess_lab_image = preprocess_lab_image
    active_module.lab_detector_input_preview = lab_detector_input_preview
    active_module.reconstruct_lab_detector_input_preview = (
        reconstruct_lab_detector_input_preview
    )
    active_module.ball_context_descriptor = ball_context_descriptor
    active_module.detect_lab_target = detect_lab_target
    active_module.robust_lab_circle_fit = _robust_circle_fit
    active_module.LAB_RB_DATASET = LAB_RB_DATASET
    active_module.LAB_STEP_PROFILES = LAB_STEP_PROFILES
    active_module.LAB_RB_REVIEW_TASKS = LAB_RB_REVIEW_TASKS
    active_module.LAB_RB_TASK_SOURCE_CAPTURE_IDS = (
        LAB_RB_TASK_SOURCE_CAPTURE_IDS
    )
    active_module.LAB_RB_TASK_TARGET_KINDS = LAB_RB_TASK_TARGET_KINDS
    active_module.build_lab_rb_review_library = (
        lambda library: build_lab_rb_review_library(active_module, library)
    )
    active_module.LASER_RECTANGLE_MAX_HEIGHT_FRACTION = (
        LASER_RECTANGLE_MAX_HEIGHT_FRACTION
    )
    active_module.CYAN_RECTANGLE_MIN_SUPPORT_FRACTION = (
        CYAN_RECTANGLE_MIN_SUPPORT_FRACTION
    )
    active_module.SEGMENTATION_DOWNSAMPLE = SEGMENTATION_DOWNSAMPLE
    active_module.SIDE_SEGMENTATION_DOWNSAMPLE = SIDE_SEGMENTATION_DOWNSAMPLE
    active_module.BALL_DETECTION_DOWNSAMPLE = BALL_DETECTION_DOWNSAMPLE
    active_module.BALL_CONTEXT_CANDIDATE_LIMIT = BALL_CONTEXT_CANDIDATE_LIMIT
    active_module.BALL_FINAL_SELECTION_MIN_MARGIN = BALL_FINAL_SELECTION_MIN_MARGIN
    active_module._root_lab_original_anchor_intensity_image = original_converter
    active_module._root_lab_original_draw_structural_anchor_overlay = (
        original_draw_structural_anchor_overlay
    )
    active_module._root_lab_original_install_library = original_install_library
    active_module._root_lab_original_load_image = original_load_image
    active_module._ROOT_LAB_VISION_LOGIC_INSTALLED = True
