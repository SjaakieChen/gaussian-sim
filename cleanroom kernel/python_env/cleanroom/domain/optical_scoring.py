"""Unchanged image-derived optical score and bright-blob analysis."""
from __future__ import annotations

import math
import statistics
from typing import Any
from cleanroom.domain.optical_contracts import (
    ABORT_COUNTDOWN_MS,
    ANALOG_FIELDS,
    EXPOSURE_NORMALIZATION_POLICY,
    FIXED_OPTIMIZER_COMMANDED_SETTINGS,
    LOW_FLUX_CENSOR_SIGMA,
    MIN_POSITIVE_SCORE,
    MIN_ROI_SIZE_PX,
    OPTIMIZER_AXIS_ORDER,
    OPTIMIZER_INITIAL_STEP_UM,
    OPTIMIZER_MIN_STEP_UM,
    PRIMARY_SCORE_ID,
    ROBUST_MAD_SCALE,
    ROI_BACKGROUND_BORDER_FRACTION,
    ROI_BACKGROUND_GUIDANCE,
    ROI_SOURCE_OPERATOR,
    ROI_SOURCE_SAVED_DEFAULT,
    SCORE_DEFINITION_VERSION,
    STAGE_TO_POSITION_FIELD,
    START_CHOICE_CURRENT,
    START_CHOICE_SAVED,
    selected_algorithm_id,
    state_samples,
    validated_optimizer_pose,
    validated_analog_readbacks,
    algorithm_display_name,
    as_dict,
    session_elapsed_seconds,
    required_text,
    exact_integer,
    finite_float,
    format_duration_seconds,
    format_optional,
    integer_roi,
    stage_pose,
    utc_now_text,
    parsed_utc_datetime,
)

JsonDict = dict[str, Any]

def analyze_optical_frame(
    gray: Any,
    rois: JsonDict,
    camera_exposure: Any,
    *,
    initial_exposure: Any = None,
) -> JsonDict:
    import numpy as np

    roi = as_dict(rois["grating_spot_roi"])
    x1, y1, x2, y2 = integer_roi(roi, gray.shape)
    crop = gray[y1:y2, x1:x2].astype(np.float64)
    if crop.size == 0:
        raise ValueError("light-dot ROI is empty")
    border_width = max(
        1, round(min(crop.shape) * ROI_BACKGROUND_BORDER_FRACTION)
    )
    border_mask = np.zeros(crop.shape, dtype=bool)
    border_mask[:border_width, :] = True
    border_mask[-border_width:, :] = True
    border_mask[:, :border_width] = True
    border_mask[:, -border_width:] = True
    border = crop[border_mask]
    exposure = finite_float(camera_exposure, "camera_exposure")
    raw_roi_sum = float(np.sum(crop, dtype=np.float64))
    local_background = float(np.median(border))
    border_raw_mad = float(np.median(np.abs(border - local_background)))
    border_robust_sigma = ROBUST_MAD_SCALE * border_raw_mad
    border_sample_count = int(border.size)
    # For approximately symmetric independent pixel noise, the standard error
    # of a sample median is about 1.2533*sigma/sqrt(n).  This is an explicitly
    # camera-count uncertainty estimate, not a calibrated optical-power error.
    background_median_standard_error = (
        1.2533 * border_robust_sigma / math.sqrt(border_sample_count)
        if border_sample_count
        else 0.0
    )
    background_counts = local_background * float(crop.size)
    integrated_signal = raw_roi_sum - background_counts
    pixel_sum_standard_error_counts = border_robust_sigma * math.sqrt(crop.size)
    background_subtraction_standard_error_counts = (
        background_median_standard_error * crop.size
    )
    integrated_signal_standard_error_counts = math.sqrt(
        pixel_sum_standard_error_counts * pixel_sum_standard_error_counts
        + background_subtraction_standard_error_counts
        * background_subtraction_standard_error_counts
    )
    saturated_pixel_count = int(np.count_nonzero(crop >= 255.0))
    saturated_fraction = float(saturated_pixel_count / crop.size)
    invalid_reasons: list[str] = []
    if exposure <= 0.0:
        invalid_reasons.append("nonpositive_camera_exposure")
    if saturated_pixel_count:
        invalid_reasons.append("saturated_roi_pixels")
    low_flux_censored = not invalid_reasons and integrated_signal <= 0.0
    censoring_reasons = (
        ["nonpositive_background_subtracted_signal"] if low_flux_censored else []
    )
    measurement_valid = not invalid_reasons
    score = integrated_signal / exposure if measurement_valid else None
    initial_exposure = finite_float(
        FIXED_OPTIMIZER_COMMANDED_SETTINGS["camera_exposure"] if initial_exposure is None else initial_exposure,
        "initial exposure",
    )
    if initial_exposure <= 0:
        raise ValueError("initial exposure must be positive")
    exposure_normalization_factor = initial_exposure / exposure if exposure > 0.0 else None
    initial_exposure_equivalent_signal = (
        integrated_signal * exposure_normalization_factor
        if exposure_normalization_factor is not None
        else None
    )
    score_standard_error = (
        integrated_signal_standard_error_counts / exposure
        if exposure > 0.0
        else None
    )
    score_upper_bound_3sigma = (
        max(
            MIN_POSITIVE_SCORE,
            float(score) + LOW_FLUX_CENSOR_SIGMA * float(score_standard_error),
        )
        if low_flux_censored
        else None
    )
    grating = detect_bright_blob(gray, roi)
    return {
        "grating_detection": grating,
        "measurement_valid": measurement_valid,
        "invalid_reasons": invalid_reasons,
        "low_flux_censored": low_flux_censored,
        "censoring_reasons": censoring_reasons,
        "grating_score": score,
        "score_upper_bound_3sigma": score_upper_bound_3sigma,
        "raw_roi_sum_counts": raw_roi_sum,
        "background_median_counts_per_pixel": local_background,
        "background_counts_estimate": background_counts,
        "signed_integrated_signal_counts": integrated_signal,
        "integrated_signal_standard_error_counts": (
            integrated_signal_standard_error_counts
        ),
        "pixel_sum_standard_error_counts": pixel_sum_standard_error_counts,
        "background_subtraction_standard_error_counts": (
            background_subtraction_standard_error_counts
        ),
        "score_standard_error": score_standard_error,
        "camera_exposure": exposure,
        "score_exposure_normalization_policy": EXPOSURE_NORMALIZATION_POLICY,
        "exposure_normalization_reference": initial_exposure,
        "exposure_normalization_factor": exposure_normalization_factor,
        "initial_exposure_equivalent_integrated_signal_counts": (
            initial_exposure_equivalent_signal
        ),
        "background_border_pixel_count": border_sample_count,
        "background_border_raw_mad_counts_per_pixel": border_raw_mad,
        "background_border_robust_sigma_counts_per_pixel": border_robust_sigma,
        "background_median_standard_error_counts_per_pixel": (
            background_median_standard_error
        ),
        "saturated_pixel_count": saturated_pixel_count,
        "saturated_fraction": saturated_fraction,
        "positive_residual_mean_counts": float(
            grating["positive_residual_mean_counts"]
        ),
        "score_definition_version": SCORE_DEFINITION_VERSION,
        "primary_score_id": PRIMARY_SCORE_ID,
        "image_min": int(np.min(gray)),
        "image_max": int(np.max(gray)),
    }


def detect_bright_blob(gray: Any, roi: JsonDict) -> JsonDict:
    import cv2
    import numpy as np

    x1, y1, x2, y2 = integer_roi(roi, gray.shape)
    crop = gray[y1:y2, x1:x2].astype(np.float32)
    if crop.size == 0:
        raise ValueError("light-dot ROI is empty")
    sigma = max(1.0, min(crop.shape) / 12.0)
    background = cv2.GaussianBlur(crop, (0, 0), sigmaX=sigma, sigmaY=sigma)
    residual = crop - background
    residual_median = float(np.median(residual))
    noise = max(
        1.0,
        1.4826 * float(np.median(np.abs(residual - residual_median))),
    )
    threshold = residual_median + 4.0 * noise
    binary = (residual > threshold).astype(np.uint8)
    count, labels, stats, centroids = cv2.connectedComponentsWithStats(binary, 8)
    best: JsonDict | None = None
    for label in range(1, count):
        area = int(stats[label, cv2.CC_STAT_AREA])
        if area <= 0:
            continue
        component = labels == label
        luminosity = float(np.sum(np.maximum(residual[component], 0.0)))
        candidate = {
            "area_px": area,
            "luminosity": luminosity,
            "center_x": float(x1 + centroids[label][0]),
            "center_y": float(y1 + centroids[label][1]),
        }
        if best is None or luminosity > float(best["luminosity"]):
            best = candidate
    roi_area = max(1, (x2 - x1) * (y2 - y1))
    positive_highpass_fraction = float(np.sum(np.maximum(residual, 0.0))) / float(
        roi_area * 255.0
    )
    border_width = max(1, round(min(crop.shape) * 0.1))
    border = np.concatenate(
        (
            crop[:border_width, :].ravel(),
            crop[-border_width:, :].ravel(),
            crop[:, :border_width].ravel(),
            crop[:, -border_width:].ravel(),
        )
    )
    local_background = float(np.median(border))
    positive_residual_mean_counts = float(
        np.mean(np.maximum(crop - local_background, 0.0))
    )
    if best is None:
        return {
            "presence": "absent",
            "center_x": None,
            "center_y": None,
            "area_px": 0,
            "positive_highpass_fraction_diagnostic": positive_highpass_fraction,
            "positive_residual_mean_counts": positive_residual_mean_counts,
            "local_background": local_background,
            "saturated_fraction": float(np.mean(crop >= 255.0)),
            "noise": noise,
            "threshold": threshold,
        }
    return {
        "presence": "present" if int(best["area_px"]) >= 2 else "ambiguous",
        "center_x": best["center_x"],
        "center_y": best["center_y"],
        "area_px": int(best["area_px"]),
        "positive_highpass_fraction_diagnostic": positive_highpass_fraction,
        "positive_residual_mean_counts": positive_residual_mean_counts,
        "local_background": local_background,
        "saturated_fraction": float(np.mean(crop >= 255.0)),
        "noise": noise,
        "threshold": threshold,
    }
