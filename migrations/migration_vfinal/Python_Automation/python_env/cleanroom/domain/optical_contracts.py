"""Existing optical measurement settings, data validation and summaries."""
from __future__ import annotations

import math
import statistics
from datetime import datetime, timezone
from typing import Any
from cleanroom.domain import optical_strategies as strategies

JsonDict = dict[str, Any]

START_CHOICE_CURRENT = "current"


START_CHOICE_SAVED = "saved"


START_CHOICE_BEST = "best"


ROI_SOURCE_OPERATOR = "operator_drawn"


ROI_SOURCE_SAVED_DEFAULT = "saved_run_default"


SCORE_DEFINITION_VERSION = 3


PRIMARY_SCORE_ID = "roi_integrated_signal_counts_per_exposure"


LOW_FLUX_CENSOR_SIGMA = 3.0


MIN_POSITIVE_SCORE = math.nextafter(0.0, math.inf)


EXPOSURE_NORMALIZATION_POLICY = (
    "integrated_signal_divided_by_fresh_measured_exposure_equivalent_to_"
    "scaling_each_frame_to_the_initial_exposure"
)


ABORT_COUNTDOWN_MS = 3000


ROBUST_MAD_SCALE = 1.4826


OPTIMIZER_INITIAL_STEP_UM = strategies.STEP_SCHEDULE_UM[0]


OPTIMIZER_MIN_STEP_UM = strategies.STEP_SCHEDULE_UM[-1]


OPTIMIZER_AXIS_ORDER = (
    "Align_Z1",
    "Align_Y1",
    "Align_Z2",
    "Align_Y2",
)


STAGE_TO_POSITION_FIELD = {
    "Camera_X": ("camera", "machine_x_um"),
    "Camera_Y": ("camera", "machine_y_um"),
    "Camera_Z": ("camera", "machine_z_um"),
    "Align_X1": ("tower_1", "machine_x_um"),
    "Align_Z1": ("tower_1", "machine_z_um"),
    "Align_Y1": ("tower_1", "machine_y_um"),
    "Align_X2": ("tower_2", "machine_x_um"),
    "Align_Z2": ("tower_2", "machine_z_um"),
    "Align_Y2": ("tower_2", "machine_y_um"),
    "Zoom": ("zoom", "zoom_um"),
}


MIN_ROI_SIZE_PX = 8.0


ROI_BACKGROUND_BORDER_FRACTION = 0.10


ROI_BACKGROUND_GUIDANCE = (
    "Scoring uses the outer 10% of the selected ROI as same-frame local background. "
    "Include a background margin and keep the light dot out of that border at every "
    "probed position."
)


ANALOG_FIELDS = (
    ("camera_exposure", "camera_exposure_last_change_time"),
    ("illu_coax", "illu_coax_last_change_time"),
    ("illu_1", "illu_1_last_change_time"),
    ("illu_2", "illu_2_last_change_time"),
)


FIXED_OPTIMIZER_COMMANDED_SETTINGS = {
    "camera_exposure": 10000.0,
    "illu_coax": 0.0,
    "illu_1": 0.0,
    "illu_2": 0.0,
}


def selected_algorithm_id(state: JsonDict) -> str:
    return strategies.require_algorithm_id(as_dict(state.get("selection")).get("algorithm_id"))


def algorithm_display_name(algorithm_id: str) -> str:
    return next(
        str(spec["display_name"])
        for spec in strategies.algorithm_specs()
        if spec["id"] == algorithm_id
    )


def state_samples(state: JsonDict) -> list[JsonDict]:
    samples = state.setdefault("samples", [])
    if not isinstance(samples, list):
        raise TypeError("optical state samples are malformed")
    return samples


def validated_optimizer_pose(value: JsonDict, label: str) -> JsonDict:
    if set(value) != set(OPTIMIZER_AXIS_ORDER):
        raise ValueError(f"{label} must contain exactly Z1/Y1/Z2/Y2")
    return {
        stage: finite_float(value.get(stage), f"{label}.{stage}")
        for stage in OPTIMIZER_AXIS_ORDER
    }


def validated_analog_readbacks(value: JsonDict, label: str) -> JsonDict:
    if set(value) != {key for pair in ANALOG_FIELDS for key in pair}:
        raise ValueError(
            f"{label} must contain exposure and all three illumination readbacks with timestamps"
        )
    return {
        key: finite_float(value.get(key), f"{label}.{key}")
        for pair in ANALOG_FIELDS
        for key in pair
    }


def stage_pose(machine_positions: JsonDict) -> JsonDict:
    return {
        stage: finite_float(as_dict(machine_positions[group]).get(field), f"{group}.{field}")
        for stage in OPTIMIZER_AXIS_ORDER
        for group, field in (STAGE_TO_POSITION_FIELD[stage],)
    }


def integer_roi(roi: JsonDict, image_shape: tuple[int, ...]) -> tuple[int, int, int, int]:
    height, width = int(image_shape[0]), int(image_shape[1])
    x1 = max(0, min(width - 1, math.floor(finite_float(roi.get("x1"), "roi.x1"))))
    y1 = max(0, min(height - 1, math.floor(finite_float(roi.get("y1"), "roi.y1"))))
    x2 = max(x1 + 1, min(width, math.ceil(finite_float(roi.get("x2"), "roi.x2"))))
    y2 = max(y1 + 1, min(height, math.ceil(finite_float(roi.get("y2"), "roi.y2"))))
    return x1, y1, x2, y2


def exact_integer(value: Any, label: str) -> int:
    """Accept only a JSON integer, never a float/string/bool lookalike."""

    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{label} must be an exact integer")
    return value


def required_text(mapping: JsonDict, key: str) -> str:
    value = str(mapping.get(key) or "").strip()
    if not value:
        raise ValueError(f"{key} is required")
    return value


def finite_float(value: Any, label: str) -> float:
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"{label} must be finite")
    return result


def as_dict(value: Any) -> JsonDict:
    return value if isinstance(value, dict) else {}


def utc_now_text() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def parsed_utc_datetime(value: Any, field: str) -> datetime:
    text = str(value or "").strip()
    if not text:
        raise ValueError(f"{field} must be a UTC timestamp")
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be an ISO-8601 timestamp") from exc
    if parsed.tzinfo is None:
        raise ValueError(f"{field} must include a timezone")
    return parsed.astimezone(timezone.utc)


def session_elapsed_seconds(state: JsonDict, *, ended_at_utc: str | None = None) -> float:
    explicit = state.get("duration_seconds")
    if explicit is not None:
        return max(0.0, finite_float(explicit, "state.duration_seconds"))
    started = parsed_utc_datetime(state.get("started_at_utc"), "state.started_at_utc")
    end_text = ended_at_utc or str(state.get("completed_at_utc") or "") or utc_now_text()
    ended = parsed_utc_datetime(end_text, "state.completed_at_utc")
    return max(0.0, (ended - started).total_seconds())


def format_duration_seconds(value: Any) -> str:
    if value is None:
        return "n/a"
    total_seconds = max(0, int(round(float(value))))
    hours, remainder = divmod(total_seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    if hours:
        return f"{hours:d}h {minutes:02d}m {seconds:02d}s"
    return f"{minutes:d}m {seconds:02d}s"


def format_optional(value: Any) -> str:
    return "not measured" if value is None else f"{float(value):.6g}"
