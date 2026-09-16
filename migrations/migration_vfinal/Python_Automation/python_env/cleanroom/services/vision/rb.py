"""Shared evidence-first R/B vision for Vision Lab and cleanroom review.

Cyan shows target evidence selected independently from the geometry fit.  It is
a thresholded target component, an observed side-band boundary, or
full-resolution radial-gradient arcs.  Structural side context may confirm or
reject a target band, but it is never painted into cyan and cannot validate its
own yellow proposal.  Yellow is fitted target geometry and some rectangle
endpoints are refined from separate raw-intensity evidence.
"""

from __future__ import annotations

from cleanroom.domain.rb_pixels import (
    _anchor_yellow_bounds,
    _area_downsample,
    _associate_chip_surface_with_lower_edge,
    _authority_bridge_gap,
    _authority_side_width,
    _boolean_runs,
    _bright_chip_context_mask,
    _bright_in_dark_surface_context,
    _build_uint8_intensity_fast_path,
    _calibrated_side_bright_band_component,
    _calibrated_side_bright_band_evidence,
    _close_boolean_runs,
    _close_horizontal,
    _component_area_rank,
    _cyan_first_chip_horizon,
    _cyan_first_intermediate_side_detection,
    _cyan_horizontal_edge_run_right,
    _cyan_vertical_corner_support,
    _detect_bright_chip_surfaces,
    _detect_trench_pairs,
    _detector_uint8_image,
    _empty_lab_result,
    _enumerate_ball_candidates,
    _expectation_from_lab_profile,
    _fit_side_reference_line,
    _independent_side_band_consensus,
    _lab_rb_role_options,
    _lab_rb_task_label,
    _largest_dark_component,
    _line_y,
    _mask_contours,
    _outer_circle_cyan_boundary,
    _polar_cyan_boundary,
    _radial_candidate_features,
    _rectangle_component_candidates,
    _rectangle_iou,
    _robust_circle_fit,
    _scaled_adaptive_mask,
    _select_ball_candidate,
    _selected_role_shape,
    _shape_x_extent,
    _shift_side_reference_line,
    _side_bright_band_component,
    _side_candidates_represent_same_target,
    _side_context_values,
    _side_local_maximum_rows,
    _side_mask_rectangle_support,
    _side_phase_agreement,
    _side_target_cyan_region,
    _trench_column_contrast,
    _trench_context_mask,
    _trench_relative_laser_candidates,
    _trench_relative_side_detection,
    _vertical_texture_change_endpoint,
    ball_context_descriptor,
    build_lab_rb_review_library,
    cyan_rectangle_candidates,
    cyan_rectangle_is_supported,
    cyan_rectangle_support_fraction,
    cyan_vertical_interval_pairs,
    extend_top_rectangle_to_image_edge,
    preprocess_lab_image,
    reconstruct_lab_detector_input_preview,
    refine_side_rectangle_to_intensity_edge,
    segment_cyan_region,
    structural_anchor_status,
    validate_lab_step_profile_document,
    LASER_RECTANGLE_MAX_HEIGHT_FRACTION,
    CYAN_RECTANGLE_MIN_SUPPORT_FRACTION,
    SEGMENTATION_DOWNSAMPLE,
    SIDE_SEGMENTATION_DOWNSAMPLE,
    BALL_DETECTION_DOWNSAMPLE,
    RB_DATASET_FILENAME,
    RB_PROFILES_FILENAME,
    BALL_CONTEXT_DESCRIPTOR_LENGTH,
    BALL_CONTEXT_CANDIDATE_LIMIT,
    BALL_FINAL_SELECTION_MIN_MARGIN,
    SIDE_PHASE_SHIFT_PX,
    SIDE_PHASE_MIN_AGREEMENT,
    SIDE_FINAL_SELECTION_MIN_MARGIN,
    TRENCH_RIGHT_MIN_VERTICAL_SPAN_FRACTION,
    TRENCH_RIGHT_CONTRAST_BAND_FRACTION,
    TRENCH_RIGHT_CLUSTER_SEPARATION_FRACTION,
    TRENCH_RIGHT_AMBIGUITY_RATIO,
    TRENCH_RIGHT_REFERENCE_SPAN_EXTENSION_RATIO,
    AuthorityRectangleExpectation,
    SegmentedCyanRegion,
    CyanRectangleCandidate,
    LabYellowRectangle,
    LabYellowCircle,
    LabPreprocessedImage,
    LabDetectorInputPreview,
    LabCyanYellowResult,
    CyanTrenchRightProposal,
    CyanTrenchRightDetection,
    _BallCandidateSelection,
    _SideReferenceLine,
    _TrenchPair,
    _TrenchRelativeCandidate,
    _SideBandEvidence,
    _CyanFirstSideCandidate,
    _SideConsensusCandidate,
    AUTHORITY_RECTANGLE_EXPECTATIONS,
    LAB_RB_DATASET,
    LAB_STEP_PROFILES,
    LAB_RB_REVIEW_TASKS,
    LAB_RB_TASK_SOURCE_CAPTURE_IDS,
    LAB_RB_TASK_TARGET_KINDS,
)

from cleanroom.services.paths import python_root

from dataclasses import dataclass, replace
import json
import math
from pathlib import Path
import time
from typing import Any, Iterable

import cv2
import numpy as np


# Versioned fail-closed calibration from retained current-step evidence. The
# closest known wrong ball choice has a 0.0322459 final-rank margin; the nearest
# reviewed correct choice has 0.0467221. This is not a universal vision constant
# and must be revalidated when the profile/evidence corpus changes.
# Retained 6.1.1R reviews show that the semantic trench-right role is the part
# of the independently detected vertical edge within the calibrated vertical
# window around the laser rectangle, not every collinear pixel up to the frame boundary. This relative,
# translation-invariant window is a corpus calibration, not a commissioned
# physical constant.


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


def load_rb_curated_dataset() -> dict[str, Any]:
    """Load and validate the frozen lab-only R/B curation manifest."""

    path = python_root() / RB_DATASET_FILENAME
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


def load_lab_step_profiles() -> dict[str, dict[str, Any]]:
    """Load shared per-task profiles and reject forbidden spatial overrides."""

    path = python_root() / RB_PROFILES_FILENAME
    document = json.loads(path.read_text(encoding="utf-8"))
    return validate_lab_step_profile_document(document)


# The active task ID is also the source ID. There is no legacy combined-ID
# alias or runtime translation in the shared detector.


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
    dataset_path = python_root() / RB_DATASET_FILENAME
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
