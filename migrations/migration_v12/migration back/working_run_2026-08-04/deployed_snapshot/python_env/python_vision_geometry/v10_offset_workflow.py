"""Migration v10 reviewed-vision alignment workflow.

Python validates reviewed measurements and proposes bounded absolute targets.
It does not open a hardware interface or move a stage. YASE remains the only
machine-motion boundary and confirms every image-derived move.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Sequence

try:
    from tmpython.statement import TMPythonStatementJ
except Exception:  # pragma: no cover - developer machines do not have TMPython

    class TMPythonStatementJ:  # type: ignore[no-redef]
        """Local fallback for repository tests."""


from .sequence_geometry_memory import (
    RectangleFeature,
    preferred_feature_item,
    rectangle_corners,
    selected_circle_feature,
    selected_rectangle_feature,
)


JsonDict = dict[str, Any]

SCHEMA_VERSION = 2
LEGACY_MEMORY_SCHEMA_VERSION = 1
MEMORY_ACTION = "v10_vision_workflow_memory"

DEFAULT_V10_STANDARD_DATA_DIR = Path(__file__).resolve().parents[1] / "standard_positions_v10"
DEFAULT_STANDARD_POSITIONS_PATH = DEFAULT_V10_STANDARD_DATA_DIR / "standard_positions.json"
DEFAULT_STANDARD_BASELINE_DIR = DEFAULT_V10_STANDARD_DATA_DIR / "vision_baselines"
DEFAULT_SAVED_POSITION_REFERENCES_PATH = DEFAULT_V10_STANDARD_DATA_DIR / "saved_position_references.json"

DEFAULT_LASER_RECTANGLE_SHORT_EDGE_UM = 500.0
DEFAULT_BALL_DIAMETER_UM = 500.0
DEFAULT_TRENCH_HEIGHT_UM = 300.0
DEFAULT_MOVE_TOLERANCE_UM = 1.0
DEFAULT_CAPTURE_STABILITY_TOLERANCE_UM = 1.0
DEFAULT_CAPTURE_POSE_TOLERANCE_UM = 2.0
DEFAULT_ZOOM_TOLERANCE_UM = 1.0
DEFAULT_DIVERGENCE_TOLERANCE_UM = 2.0
DEFAULT_MAX_CORRECTION_ATTEMPTS = 8
DEFAULT_MAX_TRANSITION_MOVE_UM = 200000.0
DEFAULT_MIN_TRENCH_LINE_SEPARATION_PX = 10.0
DEFAULT_MAX_TRENCH_LINE_SEPARATION_PX = 1000.0
DEFAULT_MIN_SIDE_SCALE_UM_PER_PX = 0.05
DEFAULT_MAX_SIDE_SCALE_UM_PER_PX = 20.0
DEFAULT_COLLISION_EPSILON_UM = 1.0e-6
DEFAULT_DIRECT_TOP_VIEW_MAX_Y_FRACTION = 0.65
DEFAULT_LAYOUT_SOURCE_MACHINE_X_UM = 0.0
DEFAULT_LAYOUT_TAPER_MACHINE_X_UM = 1278.0
DEFAULT_ATOMIC_REPLACE_ATTEMPTS = 20
DEFAULT_ATOMIC_REPLACE_RETRY_SECONDS = 0.05
FLAT_MOVE_FIELD_COUNT = 8
TRANSITION_STATUSES = {"in_progress", "complete"}
OFFSET_ACCEPTED_STATUSES = {
    "accepted_without_move",
    "accepted_after_single_correction",
    "converged",  # legacy memory compatibility; no generated V10 workflow loops anymore.
}
COARSE_SKIP_ACTION = "vision_lab_skip_coarse_assume_aligned"

MACHINE_AXES = ("machine_x_um", "machine_y_um", "machine_z_um")
AXIS_ALIASES = {
    "machine_x_um": "machine_x_um",
    "machine_y_um": "machine_y_um",
    "machine_z_um": "machine_z_um",
    "x": "machine_x_um",
    "y": "machine_y_um",
    "z": "machine_z_um",
}
STAGE_FOR_AXIS = {
    ("camera", "machine_x_um"): "Camera_X",
    ("camera", "machine_y_um"): "Camera_Y",
    ("camera", "machine_z_um"): "Camera_Z",
    ("tower_1", "machine_x_um"): "Align_X1",
    ("tower_1", "machine_y_um"): "Align_Y1",
    ("tower_1", "machine_z_um"): "Align_Z1",
    ("tower_2", "machine_x_um"): "Align_X2",
    ("tower_2", "machine_y_um"): "Align_Y2",
    ("tower_2", "machine_z_um"): "Align_Z2",
    ("zoom", "zoom_um"): "Zoom",
}
AXIS_FOR_STAGE = {stage: stage_axis for stage_axis, stage in STAGE_FOR_AXIS.items()}
TARGET_TOWER = {"ball_1": "tower_1", "ball_2": "tower_2"}
FINAL_TARGETS_UM = {
    "ball_1": {"machine_x_um": 289.0, "machine_y_um": 0.0, "machine_z_um": 0.0},
    "ball_2": {"machine_x_um": 989.0, "machine_y_um": 0.0, "machine_z_um": 0.0},
}
FINAL_CENTER_SPACING_UM = 700.0


CAPTURE_SPECS: dict[str, JsonDict] = {
    "2.1.1": {
        "position_id": "2.1",
        "target": "ball_1",
        "view": "dual_top_and_side",
        "result_use": "coarse_offset_correction",
    },
    "2.2.1": {
        "position_id": "2.2",
        "target": "ball_1",
        "view": "mirror_side_y",
        "result_use": "trench_drop_confirmation",
    },
    "2.2.2": {
        "position_id": "2.2",
        "target": "ball_1",
        "view": "mirror_side_y",
        "result_use": "side_measurement_basis",
    },
    "2.3.1": {
        "position_id": "2.3",
        "target": "ball_1",
        "view": "gross_top_xz",
        "result_use": "clear_of_laser_confirmation",
    },
    "2.4.1": {
        "position_id": "2.4",
        "target": "ball_1",
        "view": "fine_top_xz",
        "result_use": "laser_reference_registration",
    },
    "2.5.1": {
        "position_id": "2.5",
        "target": "ball_1",
        "view": "fine_top_xz",
        "result_use": "top_fine_offset_correction",
    },
    "4.1.1": {
        "position_id": "4.1",
        "target": "ball_2",
        "view": "dual_top_and_side",
        "result_use": "coarse_offset_correction",
    },
    "4.2.1": {
        "position_id": "4.2",
        "target": "ball_2",
        "view": "mirror_side_y",
        "result_use": "trench_drop_confirmation",
    },
    "4.2.2": {
        "position_id": "4.2",
        "target": "ball_2",
        "view": "mirror_side_y",
        "result_use": "side_measurement_basis",
    },
    "4.3.1": {
        "position_id": "4.3",
        "target": "ball_2",
        "view": "gross_top_xz",
        "result_use": "clear_of_laser_confirmation",
    },
    "4.4.1": {
        "position_id": "4.4",
        "target": "ball_2",
        "view": "fine_top_xz",
        "result_use": "laser_reference_registration",
    },
    "4.5.1": {
        "position_id": "4.5",
        "target": "ball_2",
        "view": "fine_top_xz",
        "result_use": "top_fine_offset_correction",
    },
}
SAVE_POSITION_STANDARD_LABELS: dict[str, JsonDict] = {
    "1.0": {"position_id": "1.0", "source": "standard_position"},
    "1.1": {"position_id": "1.1", "source": "standard_position"},
    "3.0": {"position_id": "3.0", "source": "standard_position"},
    "3.1": {"position_id": "3.1", "source": "standard_position"},
}
SAVE_POSITION_SPECS: dict[str, JsonDict] = {
    "1.0": copy.deepcopy(SAVE_POSITION_STANDARD_LABELS["1.0"]),
    "1.1": copy.deepcopy(SAVE_POSITION_STANDARD_LABELS["1.1"]),
    **{
        capture_id: {
            "position_id": spec["position_id"],
            "target": spec["target"],
            "view": spec["view"],
            "result_use": spec["result_use"],
            "settings_source_position_id": spec["position_id"],
            "source": "v10_capture_label",
        }
        for capture_id, spec in CAPTURE_SPECS.items()
        if capture_id.startswith("2.")
    },
    "3.0": copy.deepcopy(SAVE_POSITION_STANDARD_LABELS["3.0"]),
    "3.1": copy.deepcopy(SAVE_POSITION_STANDARD_LABELS["3.1"]),
    **{
        capture_id: {
            "position_id": spec["position_id"],
            "target": spec["target"],
            "view": spec["view"],
            "result_use": spec["result_use"],
            "settings_source_position_id": spec["position_id"],
            "source": "v10_capture_label",
        }
        for capture_id, spec in CAPTURE_SPECS.items()
        if capture_id.startswith("4.")
    },
}
SAVE_POSITION_LABELS = tuple(SAVE_POSITION_SPECS)
SKIPPABLE_CAPTURE_IDS = frozenset(
    capture_id
    for capture_id, spec in CAPTURE_SPECS.items()
    if spec["result_use"] == "coarse_offset_correction"
)
SIDE_MIRROR_RESULT_USES = frozenset({
    "side_mirror_y_offset_correction",
    "side_measurement_basis",
})
BALL_ROLE_CONTEXT_BY_RESULT_USE = {
    "coarse_offset_correction": "gross_ball",
    "top_fine_offset_correction": "top_ball",
    "side_mirror_y_offset_correction": "side_ball",
    "trench_drop_confirmation": "side_ball",
    "side_measurement_basis": "side_ball",
    "clear_of_laser_confirmation": "gross_ball",
}

OFFSET_SPECS: dict[str, JsonDict] = {
    "2.1.1": {
        "kind": "coarse_top",
        "target": "ball_1",
        "tower": "tower_1",
        "max_total_residual_um": 900.0,
        "tolerance_um": 10.0,
    },
    "4.1.1": {
        "kind": "coarse_top",
        "target": "ball_2",
        "tower": "tower_2",
        "max_total_residual_um": 900.0,
        "tolerance_um": 10.0,
    },
    "2.5.1": {
        "kind": "top_fine",
        "target": "ball_1",
        "tower": "tower_1",
        "reference_capture_id": "2.4.1",
        "max_total_residual_um": 1200.0,
        "tolerance_um": 2.0,
    },
    "4.5.1": {
        "kind": "top_fine",
        "target": "ball_2",
        "tower": "tower_2",
        "reference_capture_id": "4.4.1",
        "max_total_residual_um": 1200.0,
        "tolerance_um": 2.0,
    },
}

TRANSITION_SPECS: dict[str, JsonDict] = {
    "2.1_to_2.2": {
        "from_position_id": "2.1",
        "to_position_id": "2.2",
        "target": "ball_1",
        "kind": "vision_trench_entry_xz_and_trench_drop",
        "source_capture_id": "2.1.1",
    },
    "2.2_to_2.3": {
        "from_position_id": "2.2",
        "to_position_id": "2.3",
        "target": "ball_1",
        "kind": "vision_rise_and_clear_laser",
        "source_capture_id": "2.2.2",
    },
    "2.3_to_2.4": {"from_position_id": "2.3", "to_position_id": "2.4", "target": "ball_1", "kind": "camera_only"},
    "2.4_to_2.5": {"from_position_id": "2.4", "to_position_id": "2.5", "target": "ball_1", "kind": "camera_only"},
    "2.5_to_final": {
        "from_position_id": "2.5",
        "to_position_id": "2.5",
        "target": "ball_1",
        "kind": "vision_final_descent",
        "source_capture_id": "2.5.1",
    },
    "4.1_to_4.2": {
        "from_position_id": "4.1",
        "to_position_id": "4.2",
        "target": "ball_2",
        "kind": "vision_trench_entry_xz_and_trench_drop",
        "source_capture_id": "4.1.1",
    },
    "4.2_to_4.3": {
        "from_position_id": "4.2",
        "to_position_id": "4.3",
        "target": "ball_2",
        "kind": "vision_rise_and_clear_laser",
        "source_capture_id": "4.2.2",
    },
    "4.3_to_4.4": {"from_position_id": "4.3", "to_position_id": "4.4", "target": "ball_2", "kind": "camera_only"},
    "4.4_to_4.5": {"from_position_id": "4.4", "to_position_id": "4.5", "target": "ball_2", "kind": "camera_only"},
    "4.5_to_final": {
        "from_position_id": "4.5",
        "to_position_id": "4.5",
        "target": "ball_2",
        "kind": "vision_final_descent",
        "source_capture_id": "4.5.1",
    },
}

WORKFLOW_CAPTURE_IDS = tuple(CAPTURE_SPECS)
FINE_TOP_CAPTURE_BY_TARGET = {"ball_1": "2.5.1", "ball_2": "4.5.1"}
FINAL_DESCENT_TRANSITION_BY_TARGET = {"ball_1": "2.5_to_final", "ball_2": "4.5_to_final"}
CORRECTION_PREREQUISITES: dict[str, JsonDict] = {
    # ball_1 and ball_2 are independent towers/chains with no cross-ball
    # prerequisite - each ball's coarse step (2.1.1/4.1.1) needs nothing, and
    # each ball's fine step (2.5.1/4.5.1) needs only that same ball's own
    # earlier records/one-pass offset acceptance/transitions. Neither ball's chain ever
    # completes its own X.5_to_final descent on its own (that runs later,
    # from SUB_V10EntryFinalPlacement_Guarded.xseq, only once both balls have
    # reached X.5.1), so neither entry may depend on it.
    "2.1.1": {},
    "2.5.1": {
        "records": ("2.4.1",),
        "accepted_offsets": ("2.1.1",),
        "transitions": ("2.1_to_2.2", "2.2_to_2.3", "2.3_to_2.4", "2.4_to_2.5"),
    },
    "4.1.1": {},
    "4.5.1": {
        "records": ("4.4.1",),
        "accepted_offsets": ("4.1.1",),
        "transitions": ("4.1_to_4.2", "4.2_to_4.3", "4.3_to_4.4", "4.4_to_4.5"),
    },
}


@dataclass(frozen=True)
class PlannedMove:
    stage: str
    target_um: float
    delta_um: float
    phase: str


@dataclass(frozen=True)
class ReviewedLine:
    role: str
    image_y_px: float
    image_x1_px: float
    image_x2_px: float
    image_y1_px: float
    image_y2_px: float
    source: str


class V10VisionWorkflowStep(TMPythonStatementJ):
    """TMPython entrypoint for V10 non-UI commands."""

    def run(self, params_in: JsonDict) -> JsonDict:
        try:
            return run_v10_vision_workflow(params_in)
        except Exception as exc:  # pragma: no cover - machine fail-closed boundary
            return abort_response(f"V10VisionWorkflowStep failed: {exc}", traceback_text=traceback.format_exc())


class V10VisionReviewRecordStep(TMPythonStatementJ):
    """TMPython entrypoint that opens review and records one stable capture."""

    def run(self, params_in: JsonDict) -> JsonDict:
        try:
            return review_and_record_capture(params_in)
        except Exception as exc:  # pragma: no cover - machine fail-closed boundary
            return abort_response(f"V10VisionReviewRecordStep failed: {exc}", traceback_text=traceback.format_exc())


class V10EntrySavePositionStep(TMPythonStatementJ):
    """TMPython entrypoint that opens the entry save-position archive UI."""

    def run(self, params_in: JsonDict) -> JsonDict:
        try:
            return save_position_image_archive(params_in)
        except Exception as exc:  # pragma: no cover - machine fail-closed boundary
            return abort_response(
                f"V10EntrySavePositionStep failed: {exc}",
                traceback_text=traceback.format_exc(),
            )


def run_v10_vision_workflow(params_in: JsonDict) -> JsonDict:
    """Run one schema-v2 V10 command and convert every failure to no-motion output."""

    try:
        require_schema(params_in)
        command = str(params_in.get("command") or "").strip()
        if command == "init":
            memory = initialize_v10_memory(params_in)
            write_json_if_requested(memory, params_in.get("memory_path") or params_in.get("output_path"))
            return memory
        if command in {"record_capture", "review_and_record_capture"}:
            return review_and_record_capture(params_in)
        if command == "next_offset_correction":
            result = next_offset_correction(params_in)
            write_json_if_requested(result, params_in.get("output_path"))
            return result
        if command == "accept_offset_correction":
            result = accept_offset_correction(params_in)
            write_json_if_requested(result, params_in.get("output_path"))
            return result
        if command == "next_transition_move":
            result = next_transition_move(params_in)
            write_json_if_requested(result, params_in.get("output_path"))
            return result
        if command == "verify_final_geometry":
            result = verify_final_geometry(params_in)
            write_json_if_requested(result, params_in.get("output_path"))
            return result
        if command == "record_arm_calibration":
            result = record_arm_calibration(params_in)
            write_json_if_requested(result, params_in.get("output_path"))
            return result
        if command == "require_fresh_arm_calibration":
            result = require_fresh_arm_calibration(params_in)
            write_json_if_requested(result, params_in.get("output_path"))
            return result
        if command == "next_saved_entry_reference_move":
            result = next_saved_entry_reference_move(params_in)
            write_json_if_requested(result, params_in.get("output_path"))
            return result
        if command == "save_position_image_archive":
            result = save_position_image_archive(params_in)
            write_json_if_requested(result, params_in.get("output_path"))
            return result
        raise ValueError(
            "command must be init, record_capture, next_offset_correction, "
            "accept_offset_correction, next_transition_move, verify_final_geometry, "
            "record_arm_calibration, require_fresh_arm_calibration, or "
            "next_saved_entry_reference_move, or save_position_image_archive"
        )
    except Exception as exc:
        return abort_response(str(exc))


def initialize_v10_memory(params_in: JsonDict) -> JsonDict:
    """Create empty V10 memory. The main YASE workflow calls this exactly once."""

    require_schema(params_in)
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": MEMORY_ACTION,
        "status": "v10 reviewed vision workflow memory initialized",
        "standard_positions_path": str(params_in.get("standard_positions_path") or DEFAULT_STANDARD_POSITIONS_PATH),
        "standard_baseline_dir": str(params_in.get("standard_baseline_dir") or DEFAULT_STANDARD_BASELINE_DIR),
        "capture_records": {},
        "capture_history": {},
        "capture_specs": deepcopy_json(CAPTURE_SPECS),
        "correction_plans": {},
        "correction_history": [],
        "convergence": {},
        "transition_records": {},
        "invalidation_history": [],
        "final_targets_um": deepcopy_json(FINAL_TARGETS_UM),
        "final_center_spacing_um": FINAL_CENTER_SPACING_UM,
        "updated_at_utc": utc_now_text(),
    }


ARM_CALIBRATION_POSITION_BY_TOWER = {"tower_1": "1.1", "tower_2": "3.1"}
ARM_CALIBRATION_AXES = ("machine_x_um", "machine_y_um", "machine_z_um")


def record_arm_calibration(params_in: JsonDict) -> JsonDict:
    """TRANSITION_LOGIC.md's Step 1/Step 3 day-to-day arm calibration.

    Not vision-based: reads the live tower X/Y/Z at the operator-confirmed
    vacuum-engaged pose and compares it against the stored default for that
    position, so the day's actual pickup offset, including pickup height, can
    be tracked.

    Read-only bookkeeping: this records the pickup pose and offset into
    memory but does not itself apply it to any move target. The first ball
    workflow move reads the live X/Y/Z pickup pose through
    ``next_saved_entry_reference_move`` and adds the copied saved-position
    archive delta to the first V10 capture pose.
    """

    require_schema(params_in)
    tower = required_text(params_in, "tower")
    if tower not in ("tower_1", "tower_2"):
        raise ValueError(f"unsupported arm calibration tower {tower!r}")
    position_id = ARM_CALIBRATION_POSITION_BY_TOWER[tower]
    memory = load_or_initialize_memory(params_in)
    standard_positions = load_standard_positions(params_in)
    position = as_dict(standard_positions.get(position_id))
    if not position:
        raise ValueError(f"standard position {position_id} was not found for arm calibration")
    default_axes = as_dict(position_target_axes(position).get(tower))
    missing_default = [axis for axis in ARM_CALIBRATION_AXES if axis not in default_axes]
    if missing_default:
        raise ValueError(
            f"standard position {position_id} has no default {tower} "
            f"{'/'.join(axis.replace('machine_', '').replace('_um', '').upper() for axis in missing_default)} "
            "to calibrate against"
        )
    live = {
        axis: finite_float(params_in.get(axis), axis)
        for axis in ARM_CALIBRATION_AXES
    }
    default = {
        axis: finite_float(default_axes[axis], f"{position_id}.{tower}.{axis}")
        for axis in ARM_CALIBRATION_AXES
    }
    delta = {axis: live[axis] - default[axis] for axis in ARM_CALIBRATION_AXES}
    machine_positions = normalize_machine_positions(
        as_dict(params_in.get("machine_positions_um")) or machine_positions_from_flat_params(params_in)
    )
    if machine_positions:
        require_complete_machine_pose(machine_positions, "arm_calibration_machine_positions_um")
    camera_settings = camera_settings_payload_from_params(params_in, machine_positions or None)
    recorded_at_utc = utc_now_text()
    offset = {
        "position_id": position_id,
        "reference_image_path": params_in.get("image_path"),
        **{f"default_{axis}": default[axis] for axis in ARM_CALIBRATION_AXES},
        **{f"live_{axis}": live[axis] for axis in ARM_CALIBRATION_AXES},
        **{f"offset_{axis}": delta[axis] for axis in ARM_CALIBRATION_AXES},
        "recorded_at_utc": recorded_at_utc,
    }
    if machine_positions:
        offset["machine_positions_um"] = machine_positions
    if camera_settings:
        offset["camera_settings"] = camera_settings
    evidence = save_record_evidence(
        params_in=params_in,
        category="arm_calibration",
        record_id=tower,
        folder_leaf=f"recorded_{safe_path_component(recorded_at_utc)}",
        source_image_path=params_in.get("image_path"),
        metadata={
            "schema_version": SCHEMA_VERSION,
            "record_type": "v10_arm_calibration",
            "tower": tower,
            "position_id": position_id,
            "recorded_at_utc": recorded_at_utc,
            "coordinates_um": {
                "default": default,
                "live": live,
                "offset": delta,
                "machine_positions": machine_positions,
            },
            "camera_settings": camera_settings,
            "lighting_settings": lighting_settings_from_camera_settings(camera_settings),
            "source_image_path": params_in.get("image_path"),
        },
    )
    if evidence:
        offset["record_artifacts"] = evidence
    calibrations = as_dict(memory.setdefault("arm_calibration_offset", {}))
    calibrations[tower] = offset
    memory["arm_calibration_offset"] = calibrations
    memory["updated_at_utc"] = utc_now_text()
    memory["ok"] = True
    memory["action"] = MEMORY_ACTION
    memory["status"] = f"recorded {tower} arm calibration offset at {position_id}"
    write_json_if_requested(memory, params_in.get("memory_output_path") or params_in.get("memory_path"))
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "arm_calibration_recorded",
        "status": memory["status"],
        "tower": tower,
        "position_id": position_id,
        "offset": offset,
        "read_only": True,
        "move_count": 0,
    }


CALIBRATION_FRESHNESS_ACTION = "daily_calibration_required"


def require_fresh_arm_calibration(params_in: JsonDict) -> JsonDict:
    """Fail closed unless today's Step 1/Step 3 arm calibration (TRANSITION_LOGIC.md)
    was already recorded for this tower.

    Ball 1 and ball 2 now run as separate guarded workflows
    (SUB_V10EntryBall1Workflow_Guarded.xseq / SUB_V10EntryBall2Workflow_Guarded.xseq) and no
    longer perform arm calibration themselves. SUB_V10EntryDailyCalibration_Guarded.xseq
    is the once-per-day subprocess that records it for both towers. Each ball
    workflow calls this command first so it fails closed - with a clear operator
    message - instead of silently reusing a missing or stale offset.

    "Once per day" is judged by UTC calendar date on ``recorded_at_utc``, the
    same timestamp ``record_arm_calibration`` already writes.
    """

    require_schema(params_in)
    tower = required_text(params_in, "tower")
    if tower not in ("tower_1", "tower_2"):
        raise ValueError(f"unsupported arm calibration tower {tower!r}")
    today = utc_now_text()[:10]
    try:
        memory = load_memory_from_params(params_in)
    except FileNotFoundError:
        return {
            "schema_version": SCHEMA_VERSION,
            "ok": False,
            "action": CALIBRATION_FRESHNESS_ACTION,
            "status": (
                "v10 memory does not exist yet; run SUB_V10EntryDailyCalibration_Guarded.xseq "
                "once before either ball workflow today"
            ),
            "tower": tower,
            "today_utc_date": today,
        }
    offset = as_dict(as_dict(memory.get("arm_calibration_offset")).get(tower))
    recorded_at = str(offset.get("recorded_at_utc") or "")
    fresh = bool(recorded_at) and recorded_at[:10] == today
    missing_offset = [f"offset_{axis}" for axis in ARM_CALIBRATION_AXES if f"offset_{axis}" not in offset]
    if not fresh:
        return {
            "schema_version": SCHEMA_VERSION,
            "ok": False,
            "action": CALIBRATION_FRESHNESS_ACTION,
            "status": (
                f"{tower} arm calibration has not been recorded today ({today}); "
                "run SUB_V10EntryDailyCalibration_Guarded.xseq before this ball workflow"
            ),
            "tower": tower,
            "today_utc_date": today,
            "last_recorded_at_utc": recorded_at or None,
        }
    if missing_offset:
        return {
            "schema_version": SCHEMA_VERSION,
            "ok": False,
            "action": CALIBRATION_FRESHNESS_ACTION,
            "status": (
                f"{tower} arm calibration recorded today does not include X/Y/Z offsets; "
                "rerun SUB_V10EntryDailyCalibration_Guarded.xseq before this ball workflow"
            ),
            "tower": tower,
            "today_utc_date": today,
            "recorded_at_utc": recorded_at,
            "missing_offsets": missing_offset,
        }
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "daily_calibration_fresh",
        "status": f"{tower} arm calibration already recorded today ({today}); no re-calibration needed",
        "tower": tower,
        "today_utc_date": today,
        "recorded_at_utc": recorded_at,
    }


SAVED_ENTRY_REFERENCE_TARGET_POSITION_BY_TOWER = {"tower_1": "2.1", "tower_2": "4.1"}
SAVED_ENTRY_REFERENCE_CAPTURE_BY_TOWER = {"tower_1": "2.1.1", "tower_2": "4.1.1"}


def next_saved_entry_reference_move(params_in: JsonDict) -> JsonDict:
    """Plan the first V10 post-pickup move from migration-back saved positions.

    The daily calibration record supplies today's live pickup pose at 1.1 or
    3.1. V10 then adds the archived, operator-saved tower delta from the
    migration-back snapshot (1.1 -> 2.1.1 or 3.1 -> 4.1.1). Camera and zoom
    axes are intentionally not calibrated; they use the static standard target
    for the first capture position.
    """

    require_schema(params_in)
    tower = required_text(params_in, "tower")
    if tower not in SAVED_ENTRY_REFERENCE_TARGET_POSITION_BY_TOWER:
        raise ValueError(f"unsupported saved entry reference tower {tower!r}")

    memory = load_memory_from_params(params_in)
    calibration = as_dict(as_dict(memory.get("arm_calibration_offset")).get(tower))
    missing_live = [f"live_{axis}" for axis in ARM_CALIBRATION_AXES if f"live_{axis}" not in calibration]
    missing_recorded_offset = [
        f"offset_{axis}" for axis in ARM_CALIBRATION_AXES if f"offset_{axis}" not in calibration
    ]
    if missing_live or missing_recorded_offset:
        missing = missing_live + missing_recorded_offset
        raise ValueError(
            f"{tower} has no complete live pickup calibration record; "
            f"missing {', '.join(missing)}"
        )

    current_positions = required_machine_positions_payload(params_in)
    standard_positions = load_standard_positions(params_in)
    references = load_saved_position_references(params_in)
    entry_references = as_dict(references.get("entry_transition_references"))
    reference = as_dict(entry_references.get(tower))
    if not reference:
        raise ValueError(f"saved position reference for {tower} was not found")

    expected_position_id = SAVED_ENTRY_REFERENCE_TARGET_POSITION_BY_TOWER[tower]
    position_id = str(reference.get("target_position_id") or expected_position_id)
    if position_id != expected_position_id:
        raise ValueError(
            f"saved position reference for {tower} targets {position_id}, expected {expected_position_id}"
        )
    expected_capture_id = SAVED_ENTRY_REFERENCE_CAPTURE_BY_TOWER[tower]
    target_capture_id = str(reference.get("target_capture_id") or expected_capture_id)
    if target_capture_id != expected_capture_id:
        raise ValueError(
            f"saved position reference for {tower} targets {target_capture_id}, expected {expected_capture_id}"
        )

    position = as_dict(standard_positions.get(position_id))
    if not position:
        raise ValueError(f"standard position {position_id} was not found for saved entry reference move")
    standard_targets = position_target_axes(position)
    target_positions: JsonDict = {}
    for stage_name in ("camera", "zoom"):
        axes = deepcopy_json(as_dict(standard_targets.get(stage_name)))
        if axes:
            target_positions[stage_name] = axes

    pickup_live = {
        axis: finite_float(calibration[f"live_{axis}"], f"{tower}.live_{axis}")
        for axis in ARM_CALIBRATION_AXES
    }
    reference_delta = as_dict(reference.get("delta_machine_positions_um"))
    missing_delta = [axis for axis in ARM_CALIBRATION_AXES if axis not in reference_delta]
    if missing_delta:
        raise ValueError(
            f"saved position reference for {tower} is missing delta axes: {', '.join(missing_delta)}"
        )
    tower_targets = {
        axis: pickup_live[axis] + finite_float(reference_delta[axis], f"{tower}.saved_reference_delta.{axis}")
        for axis in ARM_CALIBRATION_AXES
    }
    target_positions[tower] = tower_targets

    tolerance_um = non_negative_float(
        params_in.get("move_tolerance_um", DEFAULT_MOVE_TOLERANCE_UM),
        "move_tolerance_um",
    )
    moves = planned_moves_to_targets(
        current_positions,
        target_positions,
        move_tolerance_um=tolerance_um,
        phase="v10_saved_entry_reference_move",
    )

    record = {
        "tower": tower,
        "position_id": position_id,
        "target_capture_id": target_capture_id,
        "reference": deepcopy_json(reference),
        "pickup_live_machine_positions_um": pickup_live,
        "target_positions_um": target_positions,
        "last_checked_positions_um": deepcopy_json(current_positions),
        "saved_entry_reference_planned_moves": [
            {
                "stage": move.stage,
                "target_um": move.target_um,
                "delta_um": move.delta_um,
                "phase": move.phase,
            }
            for move in moves
        ],
        "updated_at_utc": utc_now_text(),
    }
    saved_reference_moves = as_dict(memory.setdefault("saved_entry_reference_moves", {}))
    saved_reference_moves[tower] = record
    memory["saved_entry_reference_moves"] = saved_reference_moves
    memory["updated_at_utc"] = utc_now_text()
    write_transition_memory_if_requested(memory, params_in)

    if not moves:
        return no_move_response(
            action="saved_entry_reference_move_complete",
            status=(
                f"{tower} is at the V10 saved entry reference target for "
                f"{target_capture_id}; continue with vision capture"
            ),
            extra=record,
        )
    return flat_move_response(
        action="saved_entry_reference_move",
        status=(
            f"V10 saved entry reference for {tower}: applying {len(moves)} "
            f"move(s) toward {target_capture_id}"
        ),
        moves=moves,
        extra=record,
    )


def save_position_choices_payload(standard_positions: dict[str, JsonDict]) -> list[JsonDict]:
    choices = []
    for save_label, raw_spec in SAVE_POSITION_SPECS.items():
        spec = deepcopy_json(raw_spec)
        position_id = str(spec["position_id"])
        position = as_dict(standard_positions.get(position_id))
        position_label = str(position.get("label") or "").strip()
        settings_source = str(spec.get("settings_source_position_id") or position_id)
        display_label = f"{save_label} - {position_label}" if position_label else save_label
        if settings_source != position_id:
            display_label = f"{display_label} (settings source {settings_source})"
        choices.append(
            {
                "save_label": save_label,
                "position_id": position_id,
                "position_label": position_label,
                "display_label": display_label,
                "settings_source_position_id": settings_source,
                **spec,
            }
        )
    return choices


def validated_save_position_choice(save_label: Any, standard_positions: dict[str, JsonDict]) -> JsonDict:
    label = str(save_label or "").strip()
    if not label:
        raise ValueError("selected_save_label is required")
    if label not in SAVE_POSITION_SPECS:
        raise ValueError(
            f"unsupported save position label {label!r}; expected one of {', '.join(SAVE_POSITION_LABELS)}"
        )
    choices = {choice["save_label"]: choice for choice in save_position_choices_payload(standard_positions)}
    return choices[label]


def save_position_image_archive(params_in: JsonDict) -> JsonDict:
    """Archive one live machine pose and the exact CAM_12 BMP selected by the operator.

    This is intentionally independent of the V10 motion/review memory. It does
    not update standard positions, calibration offsets, capture records, or
    transition state; it only copies the image and writes a metadata sidecar.
    """

    require_schema(params_in)
    ui_result = as_dict(params_in.get("ui_result"))
    selected_label = (
        params_in.get("selected_save_label")
        or params_in.get("save_label")
        or params_in.get("position_label")
        or ui_result.get("selected_save_label")
        or ui_result.get("save_label")
    )
    if not selected_label and truthy(ui_result.get("cancelled")):
        return save_position_cancelled_response("operator cancelled save-position archive")

    standard_positions = load_standard_positions(params_in)
    machine_positions = required_machine_positions_payload(params_in)
    camera_settings = camera_settings_payload_from_params(params_in, machine_positions)
    choices = save_position_choices_payload(standard_positions)

    if not selected_label:
        ui_result = open_v10_save_position_image_ui(
            required_text(params_in, "image_path"),
            choices=choices,
            machine_positions=machine_positions,
            camera_settings=camera_settings,
        )
        if truthy(ui_result.get("cancelled")):
            return save_position_cancelled_response("operator cancelled save-position archive")
        selected_label = ui_result.get("selected_save_label") or ui_result.get("save_label")

    choice = validated_save_position_choice(selected_label, standard_positions)
    raw_root = params_in.get("archive_root") or params_in.get("save_archive_root")
    if not raw_root:
        raise ValueError("archive_root is required for save_position_image_archive")
    root = Path(str(raw_root))
    if not root.is_absolute():
        root = Path.cwd() / root

    source = Path(required_text(params_in, "image_path"))
    if not source.is_absolute():
        source = Path.cwd() / source
    if not source.is_file():
        raise FileNotFoundError(f"save-position image was not found at {source}")

    saved_at_utc = utc_now_text()
    label_folder = root / safe_path_component(choice["save_label"])
    folder, copy_number = next_save_position_archive_folder(label_folder, saved_at_utc)
    saved_image = folder / f"image{source.suffix or '.bmp'}"
    metadata_path = folder / "metadata.json"

    source_sha256 = sha256_file(source)
    copy_file_atomic(source, saved_image)
    saved_sha256 = sha256_file(saved_image)
    if saved_sha256 != source_sha256:
        raise ValueError(
            f"save-position image hash mismatch for {source}: "
            f"source {source_sha256}, saved {saved_sha256}"
        )

    analog_readbacks = analog_readbacks_payload(params_in)
    metadata = {
        "schema_version": SCHEMA_VERSION,
        "record_type": "v10_saved_position_image",
        "archive_type": "save_position_image",
        "read_only": True,
        "save_label": choice["save_label"],
        "position_id": choice["position_id"],
        "position_label": choice.get("position_label"),
        "settings_source_position_id": choice.get("settings_source_position_id"),
        "copy_number": copy_number,
        "saved_at_utc": saved_at_utc,
        "source_image_path": machine_path_text(source),
        "saved_image_path": machine_path_text(saved_image),
        "saved_metadata_path": machine_path_text(metadata_path),
        "archive_folder": machine_path_text(folder),
        "coordinates_um": {"recorded": machine_positions},
        "machine_positions_um": machine_positions,
        "camera_settings": camera_settings,
        "lighting_settings": lighting_settings_from_camera_settings(camera_settings),
        "analog_readbacks": analog_readbacks,
        "source_image_sha256": source_sha256,
        "saved_image_sha256": saved_sha256,
        "operator_selection": {
            "selected_save_label": choice["save_label"],
            "ui_result": deepcopy_json(ui_result),
        },
    }
    write_json_if_requested(metadata, metadata_path)
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "save_position_image_archived",
        "status": (
            f"saved V10 position/image archive {choice['save_label']} "
            f"copy {copy_number:03d}"
        ),
        "read_only": True,
        "move_count": 0,
        "save_label": choice["save_label"],
        "position_id": choice["position_id"],
        "copy_number": copy_number,
        "archive_folder": machine_path_text(folder),
        "saved_image_path": machine_path_text(saved_image),
        "saved_metadata_path": machine_path_text(metadata_path),
        "source_image_sha256": source_sha256,
        "saved_image_sha256": saved_sha256,
    }


def save_position_cancelled_response(status: str) -> JsonDict:
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "save_position_image_cancelled",
        "status": status,
        "read_only": True,
        "archive_saved": False,
        "move_count": 0,
    }


def next_save_position_archive_folder(label_folder: Path, saved_at_utc: str) -> tuple[Path, int]:
    label_folder.mkdir(parents=True, exist_ok=True)
    highest = 0
    for child in label_folder.iterdir():
        if not child.is_dir() or not child.name.startswith("copy_"):
            continue
        pieces = child.name.split("_", 2)
        if len(pieces) >= 2 and pieces[1].isdigit():
            highest = max(highest, int(pieces[1]))
    copy_number = highest + 1
    timestamp = safe_path_component(saved_at_utc)
    while True:
        folder = label_folder / f"copy_{copy_number:03d}_{timestamp}"
        try:
            folder.mkdir(parents=True, exist_ok=False)
            return folder, copy_number
        except FileExistsError:
            copy_number += 1


def analog_readbacks_payload(params_in: JsonDict) -> JsonDict:
    specs = {
        "cam_12_ExpTime": ("camera_exposure", "camera_exposure_last_change_time"),
        "Illu_Coax": ("illu_coax", "illu_coax_last_change_time"),
        "Illu_1": ("illu_1", "illu_1_last_change_time"),
        "Illu_2": ("illu_2", "illu_2_last_change_time"),
    }
    readbacks: JsonDict = {}
    for line, (value_key, time_key) in specs.items():
        if params_in.get(value_key) is None:
            continue
        entry: JsonDict = {"value": finite_float(params_in[value_key], value_key)}
        if params_in.get(time_key) is not None:
            entry["last_change_time"] = finite_float(params_in[time_key], time_key)
        readbacks[line] = entry
    return readbacks


def truthy(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "y"}
    return bool(value)


def review_and_record_capture(params_in: JsonDict) -> JsonDict:
    """Validate one stable grab, open operator review, then version its record."""

    require_schema(params_in)
    capture_id = required_text(params_in, "capture_id")
    spec = as_dict(CAPTURE_SPECS.get(capture_id))
    if not spec:
        raise ValueError(f"unsupported v10 capture_id {capture_id!r}")
    image_path = required_text(params_in, "image_path")
    memory = load_or_initialize_memory(params_in)

    before, after = capture_pose_pair(params_in)
    stability = validate_capture_stability(
        before,
        after,
        tolerance_um=non_negative_float(
            params_in.get("capture_stability_tolerance_um", DEFAULT_CAPTURE_STABILITY_TOLERANCE_UM),
            "capture_stability_tolerance_um",
        ),
    )

    review_session = as_dict(params_in.get("review_session"))
    if not review_session:
        baseline = as_dict(params_in.get("initial_review_session"))
        if not baseline:
            baseline = standard_session_for_capture(capture_id, memory, params_in)
        review_session = open_v10_vision_review_ui(
            image_path,
            capture_id=capture_id,
            initial_session=baseline,
            roi_output_path=params_in.get("roi_output_path"),
            result_output_path=params_in.get("review_session_output_path")
            or params_in.get("vision_session_output_path"),
        )
    if review_session_is_testing_bypass(review_session):
        raise ValueError(
            f"capture {capture_id} is marked TEST BYPASS/testing_bypass; "
            "standard geometry is not live alignment evidence and cannot be recorded "
            "by the guarded V10 workflow"
        )
    if review_requests_retake(review_session):
        return no_move_response(
            action="vision_review_retake_requested",
            status=f"operator requested a fresh image for {capture_id}; V10 memory was not updated",
            extra={
                "capture_id": capture_id,
                "read_only": True,
                "memory_updated": False,
                "retake_requested": True,
            },
        )
    skip_assume_aligned = review_requests_coarse_skip(review_session)
    if skip_assume_aligned and capture_id not in SKIPPABLE_CAPTURE_IDS:
        raise ValueError(
            f"assume-aligned skip is not allowed for {capture_id}; "
            "only coarse captures 2.1.1 and 4.1.1 may be skipped"
        )
    if not skip_assume_aligned and review_was_cancelled(review_session):
        return abort_response(f"operator cancelled review for {capture_id}; v10 memory was not updated")
    if not skip_assume_aligned:
        validate_reviewed_capture_session(capture_id, review_session, params_in)

    image_dimensions = image_dimensions_payload(image_path, review_session)
    settings = capture_settings_payload(params_in, after)
    records = as_dict(memory.setdefault("capture_records", {}))
    previous = as_dict(records.get(capture_id))
    revision = int(previous.get("revision") or 0) + 1
    if previous:
        history = as_dict(memory.setdefault("capture_history", {}))
        prior_versions = history.get(capture_id)
        if not isinstance(prior_versions, list):
            prior_versions = []
        archived = deepcopy_json(previous)
        archived["superseded_at_utc"] = utc_now_text()
        prior_versions.append(archived)
        history[capture_id] = prior_versions
        memory["capture_history"] = history

    now = utc_now_text()
    record = {
        **deepcopy_json(spec),
        "capture_id": capture_id,
        "review_status": "assumed_aligned" if skip_assume_aligned else "reviewed",
        "revision": revision,
        "recorded_at_utc": now,
        "image_path": image_path,
        "image_dimensions_px": image_dimensions,
        "session": deepcopy_json(review_session),
        "machine_positions_before_grab_um": before,
        "machine_positions_after_grab_um": after,
        "machine_positions_um": after,
        "capture_stability": stability,
        "camera_settings": settings,
        "calibration_context": {
            "view": spec["view"],
            "zoom_um": axis_value(after, "zoom", "zoom_um"),
            "image_width_px": image_dimensions.get("image_width_px"),
            "image_height_px": image_dimensions.get("image_height_px"),
        },
        "scale_source": (
            {
                "kind": "operator_assumption",
                "calibration_used": False,
                "scope": "coarse_alignment_only",
            }
            if skip_assume_aligned
            else scale_source_for_capture(capture_id)
        ),
    }
    if skip_assume_aligned:
        record["operator_assumption"] = {
            "decision": "assume_current_coarse_position_is_correct",
            "vision_measurement_used": False,
            "motion_requested": False,
            "capture_id": capture_id,
            "recorded_at_utc": now,
        }
    evidence = save_record_evidence(
        params_in=params_in,
        category="captures",
        record_id=capture_id,
        folder_leaf=f"revision_{revision:03d}",
        source_image_path=image_path,
        metadata=capture_record_evidence_metadata(record),
    )
    if evidence:
        record["record_artifacts"] = evidence
    records[capture_id] = record
    memory["capture_records"] = records
    invalidated = invalidate_dependent_plans(memory, capture_id, revision)
    memory["updated_at_utc"] = now
    memory["ok"] = True
    memory["action"] = MEMORY_ACTION
    memory["status"] = (
        f"recorded operator-assumed coarse alignment {capture_id} revision {revision}"
        if skip_assume_aligned
        else f"recorded reviewed capture {capture_id} revision {revision}"
    )
    write_json_if_requested(memory, params_in.get("memory_output_path") or params_in.get("memory_path"))

    result = {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": (
            "coarse_alignment_assumption_recorded"
            if skip_assume_aligned
            else "reviewed_capture_recorded"
        ),
        "status": memory["status"],
        "capture_id": capture_id,
        "revision": revision,
        "position_id": spec["position_id"],
        "target": spec["target"],
        "view": spec["view"],
        "result_use": spec["result_use"],
        "machine_positions_um": deepcopy_json(after),
        "capture_stability": stability,
        "invalidated_plan_ids": invalidated,
        "sequence_memory_summary": memory_summary(memory),
    }
    if evidence:
        result["record_artifacts"] = evidence
    if skip_assume_aligned:
        result["skip_assume_aligned"] = True
        result["vision_measurement_used"] = False
    write_json_if_requested(result, params_in.get("result_output_path") or params_in.get("output_path"))
    return result


def next_offset_correction(params_in: JsonDict) -> JsonDict:
    """Return the next bounded correction step for one fresh reviewed capture."""

    require_schema(params_in)
    capture_id = required_text(params_in, "capture_id")
    spec = as_dict(OFFSET_SPECS.get(capture_id))
    if not spec:
        raise ValueError(f"capture_id {capture_id!r} does not have a v10 offset correction")
    memory = load_memory_from_params(params_in)
    current_positions = required_machine_positions_payload(params_in)
    record = recorded_capture(memory, capture_id)
    validate_current_pose_matches_capture(
        current_positions,
        record,
        tower=str(spec["tower"]),
        tolerance_um=non_negative_float(
            params_in.get("capture_pose_tolerance_um", DEFAULT_CAPTURE_POSE_TOLERANCE_UM),
            "capture_pose_tolerance_um",
        ),
    )
    motion_safety = validate_offset_correction_prerequisites(
        memory,
        capture_id=capture_id,
        spec=spec,
        current_positions=current_positions,
        params_in=params_in,
    )

    max_total_residual_um = positive_float(
        params_in.get("max_total_residual_um", spec["max_total_residual_um"]),
        "max_total_residual_um",
    )
    tolerance_um = non_negative_float(
        params_in.get("correction_tolerance_um", spec["tolerance_um"]),
        "correction_tolerance_um",
    )

    assumed_aligned = record_is_assumed_coarse_alignment(record)
    if assumed_aligned:
        if spec["kind"] != "coarse_top":
            raise ValueError(
                f"capture {capture_id} contains an invalid assume-aligned record "
                "for a non-coarse correction"
            )
        correction = assumed_coarse_alignment_correction(capture_id, spec, record)
    elif spec["kind"] == "coarse_top":
        correction = coarse_top_correction(capture_id, spec, memory, params_in)
    elif spec["kind"] == "top_fine":
        correction = top_fine_correction(capture_id, spec, memory, params_in)
    elif spec["kind"] == "side_mirror_y":
        correction = side_mirror_y_correction(capture_id, spec, memory, params_in)
    else:  # pragma: no cover - constant table guard
        raise ValueError(f"unsupported correction kind {spec['kind']!r}")

    residuals = as_dict(correction.get("axis_residuals_um"))
    acceptance_state = evaluate_offset_acceptance(
        memory,
        capture_id=capture_id,
        capture_revision=int(record.get("revision") or 1),
        residuals_um=residuals,
        tolerance_um=tolerance_um,
        params_in=params_in,
    )
    if assumed_aligned:
        acceptance_state["assumed_aligned"] = True
        acceptance_state["evidence"] = "operator_assumption_only"
        acceptance_state["vision_measurement_used"] = False
    try:
        planned_moves = moves_from_axis_corrections(
            current_positions,
            tower=str(spec["tower"]),
            axis_deltas_um=residuals,
            max_total_residual_um=max_total_residual_um,
            tolerance_um=tolerance_um,
            phase=f"v10_{spec['kind']}_offset_correction",
        )
        clearance_move = clearance_move_before_correction(
            current_positions,
            planned_moves,
            params_in=params_in,
            move_tolerance_um=tolerance_um,
        )
        if clearance_move is not None:
            planned_moves = [clearance_move, *planned_moves]
        planned_moves, collision_path = collision_ordered_offset_moves(
            memory,
            capture_id=capture_id,
            spec=spec,
            correction=correction,
            planned_moves=planned_moves,
            params_in=params_in,
            current_positions=current_positions,
        )
    except Exception:
        acceptance_state["status"] = "bounds_rejected"
        acceptance_state["updated_at_utc"] = utc_now_text()
        persist_memory(memory, params_in)
        raise

    response = correction_response(
        capture_id=capture_id,
        spec=spec,
        correction=correction,
        planned_moves=planned_moves,
        tolerance_um=tolerance_um,
        max_total_residual_um=max_total_residual_um,
        acceptance_state=acceptance_state,
        motion_safety=motion_safety,
        collision_path=collision_path,
    )
    save_correction_plan(memory, capture_id, record, response)
    if not planned_moves:
        accept_no_move_offset_correction(memory, capture_id, record, response)
    persist_memory(memory, params_in)
    return response


def record_is_assumed_coarse_alignment(record: JsonDict) -> bool:
    session = as_dict(record.get("session"))
    return (
        str(record.get("review_status") or "") == "assumed_aligned"
        and session.get("skip_assume_aligned") is True
        and str(session.get("action") or "") == COARSE_SKIP_ACTION
    )


def assumed_coarse_alignment_correction(
    capture_id: str,
    spec: JsonDict,
    record: JsonDict,
) -> JsonDict:
    return {
        "source": "operator_assumption_no_vision_correction",
        "capture_id": capture_id,
        "target": spec["target"],
        "tower": spec["tower"],
        "axis_residuals_um": {
            "machine_x_um": 0.0,
            "machine_z_um": 0.0,
        },
        "operator_assumption": deepcopy_json(record.get("operator_assumption")),
        "vision_measurement_used": False,
        "motion_requested": False,
    }


def coarse_top_correction(capture_id: str, spec: JsonDict, memory: JsonDict, params_in: JsonDict) -> JsonDict:
    """Place the gross ball at the reviewed standard pixels in the same view."""

    standard_session = standard_session_for_capture(capture_id, memory, params_in)
    live_session = recorded_session(memory, capture_id)
    standard_ball = selected_circle_feature(
        standard_session,
        f"{capture_id} standard gross ball",
        target=str(spec["target"]),
        role_context="gross_ball",
    )
    live_ball = selected_circle_feature(
        live_session,
        f"{capture_id} live gross ball",
        target=str(spec["target"]),
        role_context="gross_ball",
    )
    if standard_ball is None or live_ball is None:  # pragma: no cover - required=True
        raise ValueError(f"{capture_id} gross ball is missing")
    um_per_pixel = ball_um_per_pixel(live_ball.radius_px or standard_ball.radius_px)
    image_shift = {
        "image_x_px": live_ball.center_px["x"] - standard_ball.center_px["x"],
        "image_y_px": live_ball.center_px["y"] - standard_ball.center_px["y"],
    }
    # Screen right is +machine X. Screen up is +machine Z, while image Y grows down.
    residuals = {
        "machine_x_um": -image_shift["image_x_px"] * um_per_pixel,
        "machine_z_um": image_shift["image_y_px"] * um_per_pixel,
    }
    estimated_current_common_xz_um = coarse_common_xz_estimate(
        capture_id=capture_id,
        spec=spec,
        residuals_um=residuals,
        params_in=params_in,
    )
    return {
        "source": "standard_gross_ball_pixels_minus_live_gross_ball_pixels",
        "standard_ball_center_px": image_point(standard_ball.center_px),
        "live_ball_center_px": image_point(live_ball.center_px),
        "image_shift_live_minus_standard_px": image_shift,
        "scale_context": {
            "view": CAPTURE_SPECS[capture_id]["view"],
            "source": "reviewed_ball_diameter",
            "known_distance_um": DEFAULT_BALL_DIAMETER_UM,
            "um_per_pixel": um_per_pixel,
        },
        "view_mapping": {
            "image_right": {"machine_axis": "machine_x_um", "sign": 1.0},
            "image_up": {"machine_axis": "machine_z_um", "sign": 1.0},
            "image_y_down": {"machine_axis": "machine_z_um", "sign": -1.0},
        },
        "estimated_current_common_xz_um": estimated_current_common_xz_um,
        "axis_residuals_um": residuals,
        "axis_corrections_um": deepcopy_json(residuals),
    }


def coarse_common_xz_estimate(
    *,
    capture_id: str,
    spec: JsonDict,
    residuals_um: JsonDict,
    params_in: JsonDict,
) -> JsonDict:
    """Estimate the coarse ball center in the final common X/Z frame."""

    target = str(spec["target"])
    tower = str(spec["tower"])
    fine_capture_id = FINE_TOP_CAPTURE_BY_TARGET[target]
    standard_positions = load_standard_positions(params_in)
    coarse_position_id = str(CAPTURE_SPECS[capture_id]["position_id"])
    fine_position_id = str(CAPTURE_SPECS[fine_capture_id]["position_id"])
    coarse_position = as_dict(standard_positions.get(coarse_position_id))
    fine_position = as_dict(standard_positions.get(fine_position_id))
    if not coarse_position or not fine_position:
        raise ValueError(
            f"coarse collision estimate requires standard positions "
            f"{coarse_position_id} and {fine_position_id}"
        )
    coarse_axes = as_dict(position_target_axes(coarse_position).get(tower))
    fine_axes = as_dict(position_target_axes(fine_position).get(tower))
    nominal = {
        axis: FINAL_TARGETS_UM[target][axis]
        + finite_float(coarse_axes.get(axis), f"{coarse_position_id}.{tower}.{axis}")
        - finite_float(fine_axes.get(axis), f"{fine_position_id}.{tower}.{axis}")
        for axis in ("machine_x_um", "machine_z_um")
    }
    return {
        "machine_x_um": nominal["machine_x_um"]
        - finite_float(residuals_um.get("machine_x_um"), "coarse machine_x_um residual"),
        "machine_z_um": nominal["machine_z_um"]
        - finite_float(residuals_um.get("machine_z_um"), "coarse machine_z_um residual"),
        "nominal_machine_x_um": nominal["machine_x_um"],
        "nominal_machine_z_um": nominal["machine_z_um"],
        "source": "final_target_plus_standard_coarse_minus_fine_tower_delta",
    }


def top_fine_correction(capture_id: str, spec: JsonDict, memory: JsonDict, params_in: JsonDict) -> JsonDict:
    """Move one ball to its absolute target relative to the laser rectangle."""

    measurement = top_ball_measurement(
        memory,
        reference_capture_id=required_text(spec, "reference_capture_id"),
        ball_capture_id=capture_id,
        target=str(spec["target"]),
        params_in=params_in,
    )
    desired = FINAL_TARGETS_UM[str(spec["target"])]
    residuals = {
        "machine_x_um": desired["machine_x_um"] - measurement["measured_machine_x_um"],
        "machine_z_um": desired["machine_z_um"] - measurement["measured_machine_z_um"],
    }
    return {
        "source": "reviewed_ball_center_relative_to_reviewed_laser_rectangle_with_camera_compensation",
        "reference_capture_id": spec["reference_capture_id"],
        "ball_capture_id": capture_id,
        "target_coordinates_um": {
            "machine_x_um": desired["machine_x_um"],
            "machine_z_um": desired["machine_z_um"],
        },
        **measurement,
        "axis_residuals_um": residuals,
        "axis_corrections_um": deepcopy_json(residuals),
    }


def top_ball_measurement(
    memory: JsonDict,
    *,
    reference_capture_id: str,
    ball_capture_id: str,
    target: str,
    params_in: JsonDict | None = None,
) -> JsonDict:
    """Measure machine X/Z from two same-view, same-zoom reviewed captures."""

    params_in = params_in or {}
    reference_record = recorded_capture(memory, reference_capture_id)
    ball_record = recorded_capture(memory, ball_capture_id)
    assert_matching_top_calibration_context(
        reference_record,
        ball_record,
        zoom_tolerance_um=non_negative_float(
            params_in.get("zoom_tolerance_um", DEFAULT_ZOOM_TOLERANCE_UM),
            "zoom_tolerance_um",
        ),
    )
    rectangle = selected_rectangle_feature(
        as_dict(reference_record.get("session")),
        DEFAULT_LASER_RECTANGLE_SHORT_EDGE_UM,
    )
    ball = selected_circle_feature(
        as_dict(ball_record.get("session")),
        f"{ball_capture_id} reviewed top ball",
        target=target,
        role_context="top_ball",
    )
    if ball is None:  # pragma: no cover - required=True
        raise ValueError(f"{ball_capture_id} top ball is missing")

    reference_pose = normalize_machine_positions(as_dict(reference_record.get("machine_positions_um")))
    ball_pose = normalize_machine_positions(as_dict(ball_record.get("machine_positions_um")))
    camera_compensation = {
        "machine_x_um": axis_value(ball_pose, "camera", "machine_x_um")
        - axis_value(reference_pose, "camera", "machine_x_um"),
        "machine_z_um": axis_value(ball_pose, "camera", "machine_z_um")
        - axis_value(reference_pose, "camera", "machine_z_um"),
    }
    image_delta = {
        "image_x_px": ball.center_px["x"] - rectangle.center_px["x"],
        "image_y_px": ball.center_px["y"] - rectangle.center_px["y"],
    }
    frame = laser_rectangle_top_frame(rectangle)
    camera_delta_px = {
        "image_x_px": camera_compensation["machine_x_um"] / rectangle.um_per_pixel,
        "image_y_px": -camera_compensation["machine_z_um"] / rectangle.um_per_pixel,
    }
    compensated_delta = {
        "image_x_px": image_delta["image_x_px"] + camera_delta_px["image_x_px"],
        "image_y_px": image_delta["image_y_px"] + camera_delta_px["image_y_px"],
    }
    local_delta = project_image_delta_to_top_frame(compensated_delta, frame)
    measured_machine_x_um = local_delta["machine_x_axis_px"] * rectangle.um_per_pixel
    measured_machine_z_um = local_delta["machine_z_axis_px"] * rectangle.um_per_pixel
    return {
        "reference_center_px": image_point(rectangle.center_px),
        "ball_center_px": image_point(ball.center_px),
        "image_delta_ball_minus_reference_px": image_delta,
        "camera_compensation_px_equivalent": camera_delta_px,
        "image_delta_camera_compensated_px": compensated_delta,
        "rectangle_local_delta_px": local_delta,
        "camera_compensation_um": camera_compensation,
        "measured_machine_x_um": measured_machine_x_um,
        "measured_machine_z_um": measured_machine_z_um,
        "laser_rectangle_frame": frame,
        "scale_context": {
            "view": "fine_top_xz",
            "measurement_frame": "laser_rectangle_local_axes",
            "zoom_um": zoom_value(reference_pose),
            "source": "laser_rectangle_short_edge_local_frame",
            "known_distance_um": DEFAULT_LASER_RECTANGLE_SHORT_EDGE_UM,
            "measured_pixels": rectangle.short_edge_length_px,
            "um_per_pixel": rectangle.um_per_pixel,
        },
        "view_mapping": {
            "laser_rectangle_long_axis": {"machine_axis": "machine_x_um", "sign": 1.0},
            "laser_rectangle_up_normal": {"machine_axis": "machine_z_um", "sign": 1.0},
        },
    }


def accepted_top_ball_measurement(
    memory: JsonDict,
    *,
    reference_capture_id: str,
    ball_capture_id: str,
    target: str,
    params_in: JsonDict | None = None,
) -> JsonDict:
    reviewed_measurement = top_ball_measurement(
        memory,
        reference_capture_id=reference_capture_id,
        ball_capture_id=ball_capture_id,
        target=target,
        params_in=params_in,
    )
    acceptance = require_offset_correction_accepted(memory, ball_capture_id)
    estimate = as_dict(acceptance.get("estimated_post_correction_coordinates_um"))
    if not estimate:
        if str(acceptance.get("status") or "") == "converged":
            return reviewed_measurement
        raise ValueError(
            f"{ball_capture_id} accepted one-pass offset correction is missing the post-correction "
            "X/Z estimate required for final verification"
        )
    result = deepcopy_json(reviewed_measurement)
    result["reviewed_pre_correction_measurement"] = reviewed_measurement
    result["measured_machine_x_um"] = finite_float(
        estimate.get("machine_x_um"),
        f"{ball_capture_id}.estimated_post_correction_coordinates_um.machine_x_um",
    )
    result["measured_machine_z_um"] = finite_float(
        estimate.get("machine_z_um"),
        f"{ball_capture_id}.estimated_post_correction_coordinates_um.machine_z_um",
    )
    result["measurement_source"] = "accepted_one_pass_offset_estimate"
    result["offset_acceptance_status"] = acceptance["status"]
    result["offset_acceptance"] = deepcopy_json(acceptance)
    return result


def laser_rectangle_top_frame(rectangle: RectangleFeature) -> JsonDict:
    """Local top-view frame for final X/Z alignment.

    The final ball positions are relative to the reviewed laser rectangle, not
    the image raster. If the rectangle is slanted, local X follows its long
    edge and local Z follows the perpendicular "up" normal. With an axis-aligned
    rectangle this is identical to the old image-right/image-up convention.
    """

    corners = tuple(rectangle.corners_px)
    if len(corners) != 4:
        raise ValueError("laser rectangle frame requires four reviewed corners")
    edges = []
    for index, start in enumerate(corners):
        end = corners[(index + 1) % len(corners)]
        dx = end[0] - start[0]
        dy = end[1] - start[1]
        length = math.hypot(dx, dy)
        if length <= 0.0 or not math.isfinite(length):
            raise ValueError("laser rectangle has an invalid edge length")
        edges.append({"index": index, "dx": dx, "dy": dy, "length_px": length})
    long_edge = max(edges, key=lambda edge: edge["length_px"])
    ux = finite_float(long_edge["dx"], "laser_rectangle.long_edge.dx") / finite_float(
        long_edge["length_px"], "laser_rectangle.long_edge.length_px"
    )
    uy = finite_float(long_edge["dy"], "laser_rectangle.long_edge.dy") / finite_float(
        long_edge["length_px"], "laser_rectangle.long_edge.length_px"
    )
    if ux < 0.0 or (abs(ux) <= 1e-12 and uy > 0.0):
        ux = -ux
        uy = -uy
    # Image Y grows down, so positive machine Z is the upward normal to the
    # local long-axis direction.
    zx = uy
    zy = -ux
    return {
        "source": "reviewed_laser_rectangle_corners",
        "center_px": image_point(rectangle.center_px),
        "corners_px": [{"x": x, "y": y} for x, y in corners],
        "long_edge_index": int(long_edge["index"]),
        "long_edge_length_px": long_edge["length_px"],
        "short_edge_length_px": rectangle.short_edge_length_px,
        "machine_x_axis_image_unit": {"x": ux, "y": uy},
        "machine_z_axis_image_unit": {"x": zx, "y": zy},
    }


def project_image_delta_to_top_frame(delta_px: JsonDict, frame: JsonDict) -> JsonDict:
    dx = finite_float(delta_px.get("image_x_px"), "image_delta.image_x_px")
    dy = finite_float(delta_px.get("image_y_px"), "image_delta.image_y_px")
    x_axis = as_dict(frame.get("machine_x_axis_image_unit"))
    z_axis = as_dict(frame.get("machine_z_axis_image_unit"))
    ux = finite_float(x_axis.get("x"), "machine_x_axis_image_unit.x")
    uy = finite_float(x_axis.get("y"), "machine_x_axis_image_unit.y")
    zx = finite_float(z_axis.get("x"), "machine_z_axis_image_unit.x")
    zy = finite_float(z_axis.get("y"), "machine_z_axis_image_unit.y")
    return {
        "machine_x_axis_px": dx * ux + dy * uy,
        "machine_z_axis_px": dx * zx + dy * zy,
    }


def top_frame_point_to_image(rectangle: RectangleFeature, frame: JsonDict, *, local_x_px: float, local_z_px: float) -> JsonDict:
    x_axis = as_dict(frame.get("machine_x_axis_image_unit"))
    z_axis = as_dict(frame.get("machine_z_axis_image_unit"))
    ux = finite_float(x_axis.get("x"), "machine_x_axis_image_unit.x")
    uy = finite_float(x_axis.get("y"), "machine_x_axis_image_unit.y")
    zx = finite_float(z_axis.get("x"), "machine_z_axis_image_unit.x")
    zy = finite_float(z_axis.get("y"), "machine_z_axis_image_unit.y")
    return {
        "image_x_px": rectangle.center_px["x"] + local_x_px * ux + local_z_px * zx,
        "image_y_px": rectangle.center_px["y"] + local_x_px * uy + local_z_px * zy,
    }


def laser_rectangle_local_bounds(rectangle: RectangleFeature, frame: JsonDict) -> JsonDict:
    corners = []
    for x_px, y_px in rectangle.corners_px:
        corners.append(
            project_image_delta_to_top_frame(
                {
                    "image_x_px": x_px - rectangle.center_px["x"],
                    "image_y_px": y_px - rectangle.center_px["y"],
                },
                frame,
            )
        )
    local_x_values = [finite_float(corner["machine_x_axis_px"], "rectangle.local_x_px") for corner in corners]
    local_z_values = [finite_float(corner["machine_z_axis_px"], "rectangle.local_z_px") for corner in corners]
    return {
        "right_short_edge_local_x_px": max(local_x_values),
        "left_short_edge_local_x_px": min(local_x_values),
        "top_edge_local_z_px": max(local_z_values),
        "bottom_edge_local_z_px": min(local_z_values),
    }


def side_mirror_y_correction(capture_id: str, spec: JsonDict, memory: JsonDict, params_in: JsonDict) -> JsonDict:
    """Align the reviewed ball center to the physical trench top in the mirror."""

    record = recorded_capture(memory, capture_id)
    session = as_dict(record.get("session"))
    target = str(spec["target"])
    ball = selected_circle_feature(
        session,
        f"{capture_id} reviewed side ball",
        target=target,
        role_context="side_ball",
    )
    if ball is None:  # pragma: no cover - required=True
        raise ValueError(f"{capture_id} side ball is missing")
    geometry = reviewed_trench_geometry(session, params_in=params_in, capture_id=capture_id)
    ball_transform = mirror_point_transform(
        image_x_px=ball.center_px["x"],
        image_y_px=ball.center_px["y"],
    )
    top_transform = geometry["trench_top_transform"]
    residual_flipped_px = ball_transform["mirror_flipped"]["image_y_px"] - top_transform["mirror_flipped"][
        "image_y_px"
    ]
    # Mirror-flipped image Y grows toward the physical trench floor (down).
    # Machine +Y is up, so the measured machine-Y height has the opposite sign.
    measured_machine_y_um = -residual_flipped_px * geometry["um_per_pixel"]
    residuals = {"machine_y_um": -measured_machine_y_um}
    return {
        "source": "reviewed_mirror_ball_center_to_physical_trench_top",
        "mirror_view": True,
        "mirror_flip_y": True,
        "target_machine_y_um": 0.0,
        "measured_machine_y_um": measured_machine_y_um,
        "ball_transform": ball_transform,
        "trench_top_transform": top_transform,
        "trench_floor_transform": geometry["trench_floor_transform"],
        "residual_flipped_y_px": residual_flipped_px,
        "scale_context": geometry["scale_context"],
        "mirror_transform": {
            "formula": "flipped_y_px = -full_image_y_px",
            "physical_order": "trench floor is above trench top after mirror flip",
        },
        "view_mapping": {
            "mirror_corrected_vertical": {"machine_axis": "machine_y_um", "sign": 1.0},
            "machine_note": "smaller machine_y_um is downward",
        },
        "axis_residuals_um": residuals,
        "axis_corrections_um": deepcopy_json(residuals),
    }


def reviewed_trench_geometry(
    session: JsonDict,
    *,
    params_in: JsonDict | None = None,
    capture_id: str = "",
) -> JsonDict:
    """Return fail-closed two-line side calibration in mirror-corrected pixels."""

    params_in = params_in or {}
    top_line, floor_line = trench_lines_for_session(session)
    validate_reviewed_line(top_line, "trench_top_surface")
    validate_reviewed_line(floor_line, "trench_bottom_floor")
    if floor_line.image_y_px >= top_line.image_y_px:
        raise ValueError(
            "reversed side features: in the raw bottom-mirror image the physical trench floor "
            "must be above the physical trench top"
        )

    top_transform = mirror_point_transform(
        image_x_px=0.5 * (top_line.image_x1_px + top_line.image_x2_px),
        image_y_px=top_line.image_y_px,
    )
    floor_transform = mirror_point_transform(
        image_x_px=0.5 * (floor_line.image_x1_px + floor_line.image_x2_px),
        image_y_px=floor_line.image_y_px,
    )
    separation_px = floor_transform["mirror_flipped"]["image_y_px"] - top_transform["mirror_flipped"][
        "image_y_px"
    ]
    minimum = positive_float(
        params_in.get("min_trench_line_separation_px", DEFAULT_MIN_TRENCH_LINE_SEPARATION_PX),
        "min_trench_line_separation_px",
    )
    maximum = positive_float(
        params_in.get("max_trench_line_separation_px", DEFAULT_MAX_TRENCH_LINE_SEPARATION_PX),
        "max_trench_line_separation_px",
    )
    if separation_px < minimum or separation_px > maximum:
        raise ValueError(
            f"implausible trench-line separation {separation_px:.6g} px; expected {minimum:.6g}..{maximum:.6g} px"
        )
    um_per_pixel = DEFAULT_TRENCH_HEIGHT_UM / separation_px
    minimum_scale = positive_float(
        params_in.get("min_side_scale_um_per_px", DEFAULT_MIN_SIDE_SCALE_UM_PER_PX),
        "min_side_scale_um_per_px",
    )
    maximum_scale = positive_float(
        params_in.get("max_side_scale_um_per_px", DEFAULT_MAX_SIDE_SCALE_UM_PER_PX),
        "max_side_scale_um_per_px",
    )
    if um_per_pixel < minimum_scale or um_per_pixel > maximum_scale:
        raise ValueError(
            f"implausible side scale {um_per_pixel:.6g} um/px; expected {minimum_scale:.6g}..{maximum_scale:.6g}"
        )
    return {
        "trench_top_line": line_payload(top_line),
        "trench_floor_line": line_payload(floor_line),
        "trench_top_transform": top_transform,
        "trench_floor_transform": floor_transform,
        "line_separation_px": separation_px,
        "um_per_pixel": um_per_pixel,
        "scale_context": {
            "view": "mirror_side_y",
            "source": "reviewed_trench_top_to_floor",
            "known_distance_um": DEFAULT_TRENCH_HEIGHT_UM,
            "measured_pixels": separation_px,
            "um_per_pixel": um_per_pixel,
            "valid_only_for_this_view_and_zoom": True,
        },
    }


def trench_lines_for_session(session: JsonDict) -> tuple[ReviewedLine, ReviewedLine]:
    """Resolve exactly one reviewed physical top line and one physical floor line."""

    explicit_top = as_dict(session.get("trench_top_line"))
    explicit_floor = as_dict(session.get("trench_floor_line") or session.get("trench_bottom_line"))
    top_lines: list[ReviewedLine] = []
    floor_lines: list[ReviewedLine] = []
    if explicit_top:
        top_lines.append(reviewed_line_from_payload(explicit_top, "trench_top_surface"))
    if explicit_floor:
        floor_lines.append(reviewed_line_from_payload(explicit_floor, "trench_bottom_floor"))

    for item in selected_items(session):
        if str(item.get("shape_kind") or "").strip() != "line":
            continue
        role = normalized_role(item)
        if role not in {"trench_top_surface", "trench_top", "trench_bottom_floor", "trench_floor"}:
            continue
        line = reviewed_line_from_payload(as_dict(item.get("shape")), role, source=str(item.get("source") or "selected_line"))
        if role in {"trench_top_surface", "trench_top"}:
            top_lines.append(line)
        else:
            floor_lines.append(line)

    if len(top_lines) != 1:
        raise ValueError(
            "side review must contain exactly one line with role trench_top_surface; "
            f"found {len(top_lines)}"
        )
    if len(floor_lines) != 1:
        raise ValueError(
            "side review must contain exactly one line with role trench_bottom_floor; "
            f"found {len(floor_lines)}"
        )
    return top_lines[0], floor_lines[0]


def reviewed_line_from_payload(payload: JsonDict, role: str, *, source: str = "reviewed_line") -> ReviewedLine:
    if "y_px" in payload:
        y1 = y2 = finite_float(payload["y_px"], f"{role}.y_px")
        x1 = finite_float(payload.get("x1_px", payload.get("x1", 0.0)), f"{role}.x1_px")
        x2 = finite_float(payload.get("x2_px", payload.get("x2", 0.0)), f"{role}.x2_px")
    else:
        x1 = finite_float(payload.get("x1"), f"{role}.x1")
        x2 = finite_float(payload.get("x2"), f"{role}.x2")
        y1 = finite_float(payload.get("y1"), f"{role}.y1")
        y2 = finite_float(payload.get("y2"), f"{role}.y2")
    return ReviewedLine(
        role=role,
        image_y_px=0.5 * (y1 + y2),
        image_x1_px=x1,
        image_x2_px=x2,
        image_y1_px=y1,
        image_y2_px=y2,
        source=str(payload.get("source") or source),
    )


def validate_reviewed_line(line: ReviewedLine, label: str) -> None:
    length = abs(line.image_x2_px - line.image_x1_px)
    if length < 5.0:
        raise ValueError(f"{label} is too short to be a reviewed trench line")
    max_vertical_delta = max(3.0, 0.02 * length)
    if abs(line.image_y2_px - line.image_y1_px) > max_vertical_delta:
        raise ValueError(f"{label} is not horizontal enough for side scaling")


def mirror_point_transform(*, image_x_px: float, image_y_px: float) -> JsonDict:
    """Every real caller only ever differences two mirror_flipped values from
    the same side-view capture, so any constant mirror-boundary offset added
    to both sides would cancel out - flipping the raw pixel Y's sign is the
    entire correction needed. There is no reviewed mirror ROI to be inside or
    outside of."""

    x = finite_float(image_x_px, "image_x_px")
    y = finite_float(image_y_px, "image_y_px")
    return {
        "full_image": {"image_x_px": x, "image_y_px": y},
        "mirror_flipped": {"image_x_px": x, "image_y_px": -y},
    }


FIRST_CAPTURE_BY_TARGET = {"ball_1": "2.1.1", "ball_2": "4.1.1"}
REFINE_CAPTURE_BY_TARGET = {"ball_1": "2.2.2", "ball_2": "4.2.2"}
TRENCH_DROP_CLEARANCE_UM = 100.0
TRENCH_RISE_CLEARANCE_UM = 100.0
TRENCH_ENTRY_SIDE_CLEARANCE_UM = 50.0
DEFAULT_CLEAR_OF_LASER_RECTANGLE_UM = 100.0
CLEAR_OF_LASER_RECTANGLE_UM = {
    # Operator-specified on 2026-07-27, not derived from a machine measurement:
    # 2.3.1.PNG/4.3.1.PNG (the confirmation photos for this step) were checked
    # first, but neither reliably shows an identifiable ball - the visible
    # small circle is more likely a fixed chip feature or a bare pickup-tool
    # tip, and the top-view region has several rectangle-shaped features with
    # no recorded role tag to disambiguate the true laser_reference ROI. This
    # value is therefore a reasoned decision, not photographic evidence; it
    # still has not been confirmed by an actual guarded test move on hardware
    # - see MOTION_SAFETY_AUDIT.md's "Remaining Machine-Side Checks".
    "ball_1": DEFAULT_CLEAR_OF_LASER_RECTANGLE_UM,
    "ball_2": DEFAULT_CLEAR_OF_LASER_RECTANGLE_UM,
}


def right_short_edge_feature(session: JsonDict, short_edge_length_um: float) -> RectangleFeature:
    """Right short edge midpoint of the reviewed laser/reference rectangle.

    Deliberately different from ``selected_rectangle_short_edge()``'s
    ball-proximal rule (vision_recognition_lab.py): a transition placement
    move needs a stable physical anchor that never shifts depending on
    where the ball currently is (TRANSITION_LOGIC.md's "Divergence from
    existing code" note). ``selected_rectangle_feature()`` isn't it either
    since it returns the whole rectangle's centroid, not one short edge.
    """

    rectangles = [
        item
        for item in selected_items(session)
        if str(item.get("shape_kind") or "").strip() == "rectangle"
    ]
    if not rectangles:
        raise ValueError("reviewed session must contain a selected rectangle")
    item = preferred_feature_item(
        rectangles,
        {"laser_reference", "laser_rectangle", "machine_reference", "chip_reference", "reference_rectangle"},
    )
    shape = as_dict(item.get("shape"))
    corners = rectangle_corners(shape)
    edges = []
    for index, start in enumerate(corners):
        end = corners[(index + 1) % len(corners)]
        length = math.hypot(end[0] - start[0], end[1] - start[1])
        midpoint = {"x": 0.5 * (start[0] + end[0]), "y": 0.5 * (start[1] + end[1])}
        edges.append((length, midpoint))
    short_length = min(length for length, _midpoint in edges)
    short_edges = [edge for edge in edges if abs(edge[0] - short_length) < 1e-6]
    right_edge = max(short_edges, key=lambda edge: edge[1]["x"])
    short_edge_px = right_edge[0]
    if short_edge_px <= 0.0 or not math.isfinite(short_edge_px):
        raise ValueError("selected rectangle short edge has invalid pixel length")
    return RectangleFeature(
        corners_px=corners,
        center_px=right_edge[1],
        short_edge_length_px=short_edge_px,
        long_edge_length_px=max(length for length, _midpoint in edges),
        um_per_pixel=positive_float(short_edge_length_um, "laser_rectangle_short_edge_um") / short_edge_px,
    )


def chip_reference_line_for_session(session: JsonDict) -> ReviewedLine:
    for item in selected_items(session):
        if str(item.get("shape_kind") or "").strip() != "line":
            continue
        if normalized_role(item) != "chip_reference":
            continue
        return reviewed_line_from_payload(
            as_dict(item.get("shape")), "chip_reference", source=str(item.get("source") or "selected_line")
        )
    raise ValueError("session must contain a selected chip_reference line")


def _line_center_x_px(line: ReviewedLine) -> float:
    return 0.5 * (line.image_x1_px + line.image_x2_px)


def top_trench_side_lines_for_session(session: JsonDict) -> tuple[ReviewedLine, ReviewedLine]:
    lines: dict[str, list[ReviewedLine]] = {"trench_side_left": [], "trench_side_right": []}
    for item in selected_items(session):
        if str(item.get("shape_kind") or "").strip() != "line":
            continue
        role = normalized_role(item)
        if role not in lines:
            continue
        lines[role].append(reviewed_line_from_payload(as_dict(item.get("shape")), role, source=str(item.get("source") or "selected_line")))
    for role, values in lines.items():
        if len(values) != 1:
            raise ValueError(f"top review must contain exactly one line with role {role}; found {len(values)}")
    left = lines["trench_side_left"][0]
    right = lines["trench_side_right"][0]
    if _line_center_x_px(right) <= _line_center_x_px(left):
        raise ValueError("top trench side features are reversed: trench_side_right must be right of trench_side_left")
    return left, right


def trench_entry_xz_move(memory: JsonDict, capture_id: str, target: str, params_in: JsonDict) -> JsonDict:
    """Top-view coarse trench entry: X from trench side margin, Z from chip edge.

    Ball 1 targets a 50 um surface gap from the left trench side. Ball 2 targets
    the same surface gap from the right trench side. Since the ball diameter is
    500 um, the center sits 300 um from the selected side.
    """

    record = recorded_capture(memory, capture_id)
    session = as_dict(record.get("session"))
    capture_machine_positions_um = as_dict(record.get("machine_positions_um"))
    chip_line = chip_reference_line_for_session(session)
    trench_left, trench_right = top_trench_side_lines_for_session(session)
    ball = selected_circle_feature(session, f"{capture_id} reviewed top ball", target=target, role_context="gross_ball")
    if ball is None:  # pragma: no cover - required=True
        raise ValueError(f"{capture_id} top ball is missing")
    diameter_um = positive_float(params_in.get("ball_diameter_um", DEFAULT_BALL_DIAMETER_UM), "ball_diameter_um")
    radius_um = 0.5 * diameter_um
    side_clearance_um = non_negative_float(
        params_in.get("trench_entry_side_clearance_um", TRENCH_ENTRY_SIDE_CLEARANCE_UM),
        "trench_entry_side_clearance_um",
    )
    center_from_side_um = radius_um + side_clearance_um
    left_x_px = _line_center_x_px(trench_left)
    right_x_px = _line_center_x_px(trench_right)
    trench_width_px = right_x_px - left_x_px
    um_per_pixel = ball_um_per_pixel(ball.radius_px)
    trench_width_um = trench_width_px * um_per_pixel
    if target == "ball_1":
        target_trench_relative_x_um = center_from_side_um
        target_ball_x_px = left_x_px + (center_from_side_um / um_per_pixel)
        reference_side = "trench_side_left"
    elif target == "ball_2":
        target_trench_relative_x_um = trench_width_um - center_from_side_um
        target_ball_x_px = right_x_px - (center_from_side_um / um_per_pixel)
        reference_side = "trench_side_right"
    else:  # pragma: no cover - constant-table guard
        raise ValueError(f"unsupported trench-entry target {target!r}")
    if target_ball_x_px <= left_x_px or target_ball_x_px >= right_x_px:
        raise ValueError(
            f"{target} trench-entry target is not strictly inside the reviewed trench sides; "
            f"trench width is {trench_width_um:.6g} um and center-from-side target is "
            f"{center_from_side_um:.6g} um"
        )
    chip_edge_y_px = chip_line.image_y_px
    delta_x_px = target_ball_x_px - ball.center_px["x"]
    delta_z_px = chip_edge_y_px - ball.center_px["y"]
    delta_machine_x_um = delta_x_px * um_per_pixel
    # Top image Y grows downward while positive machine Z is image-up.
    delta_machine_z_um = -delta_z_px * um_per_pixel
    return {
        "source": "top_trench_sides_and_chip_edge_relative",
        "capture_id": capture_id,
        "target": target,
        "capture_machine_positions_um": capture_machine_positions_um,
        "reference_side": reference_side,
        "trench_side_left_x_px": left_x_px,
        "trench_side_right_x_px": right_x_px,
        "trench_width_px": trench_width_px,
        "trench_width_um": trench_width_um,
        "target_trench_relative_x_um": target_trench_relative_x_um,
        "target_center_from_reference_side_um": center_from_side_um,
        "target_side_surface_clearance_um": side_clearance_um,
        "target_ball_x_px": target_ball_x_px,
        "chip_edge_y_px": chip_edge_y_px,
        "ball_center_x_px": ball.center_px["x"],
        "ball_center_y_px": ball.center_px["y"],
        "image_delta_x_px": delta_x_px,
        "image_delta_z_px": delta_z_px,
        "um_per_pixel": um_per_pixel,
        "scale_source": "reviewed_gross_ball_diameter",
        "delta_machine_x_um": delta_machine_x_um,
        "delta_machine_z_um": delta_machine_z_um,
    }


def trench_drop_y_move(memory: JsonDict, capture_id: str, target: str, params_in: JsonDict) -> JsonDict:
    """TRANSITION_LOGIC.md's 2.1->2.2 Step 2 (mirrored 4.1->4.2): side view, drop the
    ball to a 100 um coarse clearance above the trench floor."""

    record = recorded_capture(memory, capture_id)
    session = as_dict(record.get("session"))
    capture_machine_positions_um = as_dict(record.get("machine_positions_um"))
    ball = selected_circle_feature(session, f"{capture_id} reviewed side ball", target=target, role_context="side_ball")
    if ball is None:  # pragma: no cover - required=True
        raise ValueError(f"{capture_id} side ball is missing")
    geometry = reviewed_trench_geometry(session, params_in=params_in, capture_id=capture_id)
    ball_transform = mirror_point_transform(
        image_x_px=ball.center_px["x"], image_y_px=ball.center_px["y"]
    )
    floor_flipped_y_px = geometry["trench_floor_transform"]["mirror_flipped"]["image_y_px"]
    ball_flipped_y_px = ball_transform["mirror_flipped"]["image_y_px"]
    um_per_pixel = geometry["um_per_pixel"]
    current_gap_center_to_floor_um = (floor_flipped_y_px - ball_flipped_y_px) * um_per_pixel
    ball_radius_um = 0.5 * positive_float(params_in.get("ball_diameter_um", DEFAULT_BALL_DIAMETER_UM), "ball_diameter_um")
    current_gap_surface_to_floor_um = current_gap_center_to_floor_um - ball_radius_um
    clearance_um = non_negative_float(
        params_in.get("trench_drop_clearance_um", TRENCH_DROP_CLEARANCE_UM), "trench_drop_clearance_um"
    )
    required_additional_drop_um = current_gap_surface_to_floor_um - clearance_um
    delta_machine_y_um = -required_additional_drop_um
    return {
        "source": "mirror_corrected_trench_floor_relative",
        "capture_id": capture_id,
        "capture_machine_positions_um": capture_machine_positions_um,
        "um_per_pixel": um_per_pixel,
        "current_gap_surface_to_floor_um": current_gap_surface_to_floor_um,
        "target_clearance_um": clearance_um,
        "required_additional_drop_um": required_additional_drop_um,
        "delta_machine_y_um": delta_machine_y_um,
    }


def trench_rise_y_move(memory: JsonDict, capture_id: str, target: str, params_in: JsonDict) -> JsonDict:
    """TRANSITION_LOGIC.md's 2.2->2.3 Step 1 (mirrored 4.2->4.3): side view, rise to a
    100 um clearance above the chip/trench top, measured fresh from X.2.2 (not X.2.1)."""

    record = recorded_capture(memory, capture_id)
    session = as_dict(record.get("session"))
    ball = selected_circle_feature(session, f"{capture_id} reviewed side ball", target=target, role_context="side_ball")
    if ball is None:  # pragma: no cover - required=True
        raise ValueError(f"{capture_id} side ball is missing")
    geometry = reviewed_trench_geometry(session, params_in=params_in, capture_id=capture_id)
    ball_transform = mirror_point_transform(
        image_x_px=ball.center_px["x"], image_y_px=ball.center_px["y"]
    )
    top_flipped_y_px = geometry["trench_top_transform"]["mirror_flipped"]["image_y_px"]
    ball_flipped_y_px = ball_transform["mirror_flipped"]["image_y_px"]
    um_per_pixel = geometry["um_per_pixel"]
    current_gap_center_to_top_um = (ball_flipped_y_px - top_flipped_y_px) * um_per_pixel
    ball_radius_um = 0.5 * positive_float(params_in.get("ball_diameter_um", DEFAULT_BALL_DIAMETER_UM), "ball_diameter_um")
    current_gap_surface_to_top_um = current_gap_center_to_top_um - ball_radius_um
    clearance_um = non_negative_float(
        params_in.get("trench_rise_clearance_um", TRENCH_RISE_CLEARANCE_UM), "trench_rise_clearance_um"
    )
    required_additional_rise_um = clearance_um - current_gap_surface_to_top_um
    delta_machine_y_um = required_additional_rise_um
    # Same y=0-at-trench-top convention as side_mirror_y_correction(): smaller
    # machine_y_um is downward, so a positive gap below the top is negative y.
    measured_machine_y_um = -current_gap_center_to_top_um
    return {
        "source": "mirror_corrected_trench_top_relative",
        "capture_id": capture_id,
        "um_per_pixel": um_per_pixel,
        "current_gap_surface_to_top_um": current_gap_surface_to_top_um,
        "target_clearance_um": clearance_um,
        "required_additional_rise_um": required_additional_rise_um,
        "delta_machine_y_um": delta_machine_y_um,
        "measured_machine_y_um": measured_machine_y_um,
    }


def clear_laser_top_xz_move(memory: JsonDict, capture_id: str, target: str, params_in: JsonDict) -> JsonDict:
    """TRANSITION_LOGIC.md's X.2->X.3 Step 2: top-view X/Z laser-clear move.

    The target is expressed as ball surface geometry in the reviewed laser
    rectangle frame: both balls put their right edge on the rectangle's right
    short edge; ball 1 is above the rectangle with 100 um surface clearance,
    and ball 2 is below it with the same clearance.
    """

    record = recorded_capture(memory, capture_id)
    session = as_dict(record.get("session"))
    capture_machine_positions_um = as_dict(record.get("machine_positions_um"))
    rectangle = selected_rectangle_feature(
        session,
        positive_float(
            params_in.get("laser_rectangle_short_edge_um", DEFAULT_LASER_RECTANGLE_SHORT_EDGE_UM),
            "laser_rectangle_short_edge_um",
        ),
    )
    ball = selected_circle_feature(session, f"{capture_id} reviewed top ball", target=target, role_context="gross_ball")
    if ball is None:  # pragma: no cover - required=True
        raise ValueError(f"{capture_id} top ball is missing")
    clearance_um = non_negative_float(
        params_in.get("clear_of_laser_rectangle_um", CLEAR_OF_LASER_RECTANGLE_UM.get(target, DEFAULT_CLEAR_OF_LASER_RECTANGLE_UM)),
        "clear_of_laser_rectangle_um",
    )
    ball_radius_um = 0.5 * positive_float(params_in.get("ball_diameter_um", DEFAULT_BALL_DIAMETER_UM), "ball_diameter_um")
    ball_radius_px = ball_radius_um / rectangle.um_per_pixel
    clearance_px = clearance_um / rectangle.um_per_pixel
    frame = laser_rectangle_top_frame(rectangle)
    bounds = laser_rectangle_local_bounds(rectangle, frame)
    ball_local = project_image_delta_to_top_frame(
        {
            "image_x_px": ball.center_px["x"] - rectangle.center_px["x"],
            "image_y_px": ball.center_px["y"] - rectangle.center_px["y"],
        },
        frame,
    )
    target_ball_local_x_px = bounds["right_short_edge_local_x_px"] - ball_radius_px
    if target == "ball_1":
        target_ball_local_z_px = bounds["top_edge_local_z_px"] + clearance_px + ball_radius_px
        reference_edge = "rectangle_top_edge"
    elif target == "ball_2":
        target_ball_local_z_px = bounds["bottom_edge_local_z_px"] - clearance_px - ball_radius_px
        reference_edge = "rectangle_bottom_edge"
    else:  # pragma: no cover - constant-table guard
        raise ValueError(f"unsupported laser-clearance target {target!r}")
    local_delta_x_px = target_ball_local_x_px - ball_local["machine_x_axis_px"]
    local_delta_z_px = target_ball_local_z_px - ball_local["machine_z_axis_px"]
    target_image = top_frame_point_to_image(
        rectangle,
        frame,
        local_x_px=target_ball_local_x_px,
        local_z_px=target_ball_local_z_px,
    )
    image_delta_x_px = target_image["image_x_px"] - ball.center_px["x"]
    image_delta_y_px = target_image["image_y_px"] - ball.center_px["y"]
    return {
        "source": "laser_rectangle_relative_top_view_reused",
        "capture_id": capture_id,
        "target": target,
        "capture_machine_positions_um": capture_machine_positions_um,
        "clearance_um": clearance_um,
        "ball_radius_um": ball_radius_um,
        "ball_radius_px": ball_radius_px,
        "target_surface_rule": "right_ball_edge_aligned_to_rectangle_right_short_edge",
        "target_vertical_reference_edge": reference_edge,
        "right_short_edge_local_x_px": bounds["right_short_edge_local_x_px"],
        "rectangle_top_edge_local_z_px": bounds["top_edge_local_z_px"],
        "rectangle_bottom_edge_local_z_px": bounds["bottom_edge_local_z_px"],
        "current_ball_local_x_px": ball_local["machine_x_axis_px"],
        "current_ball_local_z_px": ball_local["machine_z_axis_px"],
        "target_ball_local_x_px": target_ball_local_x_px,
        "target_ball_local_z_px": target_ball_local_z_px,
        "target_ball_x_px": target_image["image_x_px"],
        "target_ball_y_px": target_image["image_y_px"],
        "ball_center_x_px": ball.center_px["x"],
        "ball_center_y_px": ball.center_px["y"],
        "image_delta_x_px": image_delta_x_px,
        "image_delta_y_px": image_delta_y_px,
        "image_delta_px": image_delta_y_px,
        "local_delta_x_px": local_delta_x_px,
        "local_delta_z_px": local_delta_z_px,
        "um_per_pixel": rectangle.um_per_pixel,
        "scale_source": "reviewed_laser_rectangle_short_edge",
        "laser_rectangle_frame": frame,
        "delta_machine_x_um": local_delta_x_px * rectangle.um_per_pixel,
        "delta_machine_z_um": local_delta_z_px * rectangle.um_per_pixel,
    }


def clear_laser_z_move(memory: JsonDict, capture_id: str, target: str, params_in: JsonDict) -> JsonDict:
    return clear_laser_top_xz_move(memory, capture_id, target, params_in)


def record_y_tracking(memory: JsonDict, target: str, *, base_capture_id: str, base_measured_y_um: float, applied_delta_um: float) -> None:
    """Track the ball's Y height analytically once the last real side-view
    measurement is taken (X.2.2), since no side view is revisited afterward."""

    tracking = as_dict(memory.setdefault("y_position_tracking", {}))
    tracking[target] = {
        "base_capture_id": base_capture_id,
        "base_measured_y_um": base_measured_y_um,
        "applied_delta_um": applied_delta_um,
        "current_estimated_y_um": base_measured_y_um + applied_delta_um,
        "updated_at_utc": utc_now_text(),
    }
    memory["y_position_tracking"] = tracking


def tracked_current_y_um(memory: JsonDict, target: str) -> float:
    tracking = as_dict(as_dict(memory.get("y_position_tracking")).get(target))
    if not tracking:
        raise ValueError(
            f"{target} has no tracked side-view Y measurement; run the trench-rise transition first"
        )
    return finite_float(tracking.get("current_estimated_y_um"), f"{target}.y_position_tracking.current_estimated_y_um")


def final_descent_y_move(memory: JsonDict, target: str, params_in: JsonDict) -> JsonDict:
    """Final Y settle: bring the ball center level with the trench top / laser
    surface (y=0 in side_mirror_y_correction()'s convention), computed from the
    analytically-tracked current Y rather than a fresh side-view capture, since
    the chain no longer revisits the side view after X.2.2."""

    current_y_um = tracked_current_y_um(memory, target)
    delta_machine_y_um = 0.0 - current_y_um
    tracking = as_dict(memory.setdefault("y_position_tracking", {}))
    entry = as_dict(tracking.get(target))
    entry["applied_delta_um"] = finite_float(entry.get("applied_delta_um", 0.0), "applied_delta_um") + delta_machine_y_um
    entry["current_estimated_y_um"] = current_y_um + delta_machine_y_um
    entry["updated_at_utc"] = utc_now_text()
    tracking[target] = entry
    memory["y_position_tracking"] = tracking
    return {
        "target": target,
        "source": "tracked_since_side_view_measurement",
        "current_estimated_machine_y_um": current_y_um,
        "target_machine_y_um": 0.0,
        "delta_machine_y_um": delta_machine_y_um,
    }


def vision_placement_target_positions(
    spec: JsonDict,
    memory: JsonDict,
    current_positions: JsonDict,
    params_in: JsonDict,
) -> JsonDict:
    """Absolute stage targets for one vision-computed placement transition.

    Shaped exactly like ``rebased_transition_target_positions()``'s return
    value so ``first_transition_move()`` can walk it unchanged.
    """

    kind = str(spec.get("kind") or "")
    target = str(spec["target"])
    tower = TARGET_TOWER[target]
    if kind == "vision_trench_entry_xz_and_trench_drop":
        source_capture_id = FIRST_CAPTURE_BY_TARGET[target]
        top_move = trench_entry_xz_move(memory, source_capture_id, target, params_in)
        y_move = trench_drop_y_move(memory, source_capture_id, target, params_in)
        # top_move's X/Z delta and y_move's Y delta are both measured against
        # the ball's pixel position at source_capture_id's capture time, not
        # "wherever the tower is right now" - the coarse_top offset correction
        # for this same capture (2.1.1/4.1.1) may have already moved X/Z, and
        # (now that it also rises to clearance height before doing so) Y too,
        # in between. Anchoring on current_positions here would silently
        # double-count whatever that correction already did. Anchor both on
        # the same capture's own recorded pose instead - never on live
        # current_positions, which reflects motion the vision measurement
        # itself knows nothing about.
        capture_positions = as_dict(top_move.get("capture_machine_positions_um"))
        y_capture_positions = as_dict(y_move.get("capture_machine_positions_um"))
        return {
            tower: {
                "machine_x_um": axis_value(capture_positions, tower, "machine_x_um") + top_move["delta_machine_x_um"],
                "machine_y_um": axis_value(y_capture_positions, tower, "machine_y_um") + y_move["delta_machine_y_um"],
                "machine_z_um": axis_value(capture_positions, tower, "machine_z_um") + top_move["delta_machine_z_um"],
            }
        }
    if kind == "vision_rise_and_clear_laser":
        refine_capture_id = REFINE_CAPTURE_BY_TARGET[target]
        source_capture_id = FIRST_CAPTURE_BY_TARGET[target]
        y_move = trench_rise_y_move(memory, refine_capture_id, target, params_in)
        top_move = clear_laser_top_xz_move(memory, source_capture_id, target, params_in)
        record_y_tracking(
            memory,
            target,
            base_capture_id=refine_capture_id,
            base_measured_y_um=y_move["measured_machine_y_um"],
            applied_delta_um=y_move["delta_machine_y_um"],
        )
        # Same reasoning as above: top_move's X/Z delta is anchored on
        # source_capture_id's (2.1.1/4.1.1) recorded pose, which by this point
        # has had at least the coarse correction and the 2.1_to_2.2/4.1_to_4.2
        # transition's own X/Z move applied on top of it - use that capture's
        # own recorded pose as the base, not current_positions.
        capture_positions = as_dict(top_move.get("capture_machine_positions_um"))
        return {
            tower: {
                "machine_x_um": axis_value(capture_positions, tower, "machine_x_um") + top_move["delta_machine_x_um"],
                "machine_y_um": axis_value(current_positions, tower, "machine_y_um") + y_move["delta_machine_y_um"],
                "machine_z_um": axis_value(capture_positions, tower, "machine_z_um") + top_move["delta_machine_z_um"],
            }
        }
    if kind == "vision_final_descent":
        descent = final_descent_y_move(memory, target, params_in)
        return {
            tower: {
                "machine_y_um": axis_value(current_positions, tower, "machine_y_um") + descent["delta_machine_y_um"],
            }
        }
    raise ValueError(f"unsupported v10 vision placement kind {kind!r}")


def verify_final_geometry(params_in: JsonDict) -> JsonDict:
    """Read-only proof of the two final centers and their 700 um spacing."""

    require_schema(params_in)
    memory = load_memory_from_params(params_in)
    workflow_order = validate_final_workflow_prerequisites(memory)
    ball_1_top = accepted_top_ball_measurement(
        memory,
        reference_capture_id="2.4.1",
        ball_capture_id="2.5.1",
        target="ball_1",
        params_in=params_in,
    )
    ball_2_top = accepted_top_ball_measurement(
        memory,
        reference_capture_id="4.4.1",
        ball_capture_id="4.5.1",
        target="ball_2",
        params_in=params_in,
    )
    # No side view is revisited after 2.2.2/4.2.2, so the final Y is the analytically-tracked value the
    # 2.5_to_final/4.5_to_final descent left behind, not a fresh side-view capture.
    ball_1_y = {"measured_machine_y_um": tracked_current_y_um(memory, "ball_1"), "source": "tracked_since_2.2.2"}
    ball_2_y = {"measured_machine_y_um": tracked_current_y_um(memory, "ball_2"), "source": "tracked_since_4.2.2"}
    measured = {
        "ball_1": {
            "machine_x_um": ball_1_top["measured_machine_x_um"],
            "machine_y_um": ball_1_y["measured_machine_y_um"],
            "machine_z_um": ball_1_top["measured_machine_z_um"],
        },
        "ball_2": {
            "machine_x_um": ball_2_top["measured_machine_x_um"],
            "machine_y_um": ball_2_y["measured_machine_y_um"],
            "machine_z_um": ball_2_top["measured_machine_z_um"],
        },
    }
    residuals = {
        target: {
            axis: measured[target][axis] - FINAL_TARGETS_UM[target][axis]
            for axis in MACHINE_AXES
        }
        for target in ("ball_1", "ball_2")
    }
    spacing = measured["ball_2"]["machine_x_um"] - measured["ball_1"]["machine_x_um"]
    spacing_residual = spacing - FINAL_CENTER_SPACING_UM
    tolerance = non_negative_float(params_in.get("final_tolerance_um", 1.0), "final_tolerance_um")
    spacing_tolerance = non_negative_float(
        params_in.get("spacing_tolerance_um", tolerance),
        "spacing_tolerance_um",
    )
    collision_clearance = final_layout_clearance(measured, params_in=params_in)
    within = all(
        abs(residuals[target][axis]) <= tolerance
        for target in ("ball_1", "ball_2")
        for axis in MACHINE_AXES
    ) and abs(spacing_residual) <= spacing_tolerance and collision_clearance["strictly_clear"]
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "final_geometry_verified" if within else "final_geometry_out_of_tolerance",
        "status": (
            "final reviewed geometry is within tolerance"
            if within
            else "final reviewed geometry is outside tolerance; read-only verification requested no move"
        ),
        "read_only": True,
        "move_count": 0,
        "stage1": "",
        "target1_um": 0.0,
        "delta1_um": 0.0,
        "move_mode1": "Absolute",
        "target_coordinates_um": deepcopy_json(FINAL_TARGETS_UM),
        "measured_coordinates_um": measured,
        "coordinate_residuals_um": residuals,
        "measured_center_spacing_um": spacing,
        "target_center_spacing_um": FINAL_CENTER_SPACING_UM,
        "spacing_residual_um": spacing_residual,
        "tolerance_um": tolerance,
        "spacing_tolerance_um": spacing_tolerance,
        "collision_clearance": collision_clearance,
        "workflow_order": workflow_order,
        "diagnostics": {
            "ball_1_top": ball_1_top,
            "ball_2_top": ball_2_top,
            "ball_1_side": ball_1_y,
            "ball_2_side": ball_2_y,
        },
    }


def validate_final_workflow_prerequisites(memory: JsonDict) -> JsonDict:
    accepted_capture_ids = []
    assumed_aligned_capture_ids = []
    for capture_id in OFFSET_SPECS:
        acceptance = require_offset_correction_accepted(memory, capture_id)
        accepted_capture_ids.append(capture_id)
        if acceptance.get("assumed_aligned") is True:
            assumed_aligned_capture_ids.append(capture_id)
    completed_transition_ids = []
    for transition_id in TRANSITION_SPECS:
        require_completed_transition(memory, transition_id)
        completed_transition_ids.append(transition_id)
    return {
        "valid": True,
        "accepted_offset_capture_ids": accepted_capture_ids,
        "assumed_aligned_capture_ids": assumed_aligned_capture_ids,
        "completed_transition_ids": completed_transition_ids,
    }


def final_layout_clearance(
    measured: JsonDict,
    *,
    params_in: JsonDict | None = None,
) -> JsonDict:
    """Evaluate strict sphere and trench clearances in the common final frame."""

    params_in = params_in or {}
    diameter_um = positive_float(
        params_in.get("ball_diameter_um", DEFAULT_BALL_DIAMETER_UM),
        "ball_diameter_um",
    )
    radius_um = 0.5 * diameter_um
    source_x_um = finite_float(
        params_in.get("layout_source_machine_x_um", DEFAULT_LAYOUT_SOURCE_MACHINE_X_UM),
        "layout_source_machine_x_um",
    )
    taper_x_um = finite_float(
        params_in.get("layout_taper_machine_x_um", DEFAULT_LAYOUT_TAPER_MACHINE_X_UM),
        "layout_taper_machine_x_um",
    )
    trench_height_um = positive_float(
        params_in.get("trench_height_um", DEFAULT_TRENCH_HEIGHT_UM),
        "trench_height_um",
    )
    epsilon_um = positive_float(
        params_in.get("collision_epsilon_um", DEFAULT_COLLISION_EPSILON_UM),
        "collision_epsilon_um",
    )
    coordinates = {
        target: {
            axis: finite_float(
                as_dict(measured.get(target)).get(axis),
                f"{target}.{axis}",
            )
            for axis in MACHINE_AXES
        }
        for target in ("ball_1", "ball_2")
    }
    ball_1_x = coordinates["ball_1"]["machine_x_um"]
    ball_2_x = coordinates["ball_2"]["machine_x_um"]
    axial_gaps = {
        "source_to_ball_1_surface_gap_um": ball_1_x - radius_um - source_x_um,
        "ball_1_to_ball_2_surface_gap_um": ball_2_x - ball_1_x - diameter_um,
        "ball_2_to_taper_surface_gap_um": taper_x_um - ball_2_x - radius_um,
    }
    trench_floor_y_um = -trench_height_um
    trench_floor_gaps = {
        target: coordinates[target]["machine_y_um"] - radius_um - trench_floor_y_um
        for target in ("ball_1", "ball_2")
    }
    center_distance_um = math.sqrt(
        sum(
            (
                coordinates["ball_2"][axis]
                - coordinates["ball_1"][axis]
            )
            ** 2
            for axis in MACHINE_AXES
        )
    )
    sphere_surface_gap_um = center_distance_um - diameter_um
    checked_gaps = [
        *axial_gaps.values(),
        *trench_floor_gaps.values(),
        sphere_surface_gap_um,
    ]
    return {
        "strictly_clear": all(gap > epsilon_um for gap in checked_gaps),
        "ball_diameter_um": diameter_um,
        "ball_radius_um": radius_um,
        "source_machine_x_um": source_x_um,
        "taper_machine_x_um": taper_x_um,
        "trench_top_machine_y_um": 0.0,
        "trench_floor_machine_y_um": trench_floor_y_um,
        "collision_epsilon_um": epsilon_um,
        "axial_surface_gaps_um": axial_gaps,
        "trench_floor_surface_gaps_um": trench_floor_gaps,
        "ball_center_distance_3d_um": center_distance_um,
        "ball_to_ball_surface_gap_3d_um": sphere_surface_gap_um,
        "minimum_checked_surface_gap_um": min(checked_gaps),
        "coordinates_um": coordinates,
    }


def evaluate_offset_acceptance(
    memory: JsonDict,
    *,
    capture_id: str,
    capture_revision: int,
    residuals_um: JsonDict,
    tolerance_um: float,
    params_in: JsonDict,
) -> JsonDict:
    """Plan at most one correction for this reviewed capture revision."""

    offset_state_by_capture = as_dict(memory.setdefault("convergence", {}))
    previous = as_dict(offset_state_by_capture.get(capture_id))
    previous_revision = int(previous.get("capture_revision") or 0)
    if previous_revision == capture_revision and previous.get("status") == "move_planned":
        raise ValueError(
            f"capture {capture_id} revision {capture_revision} already produced a correction plan; "
            "apply or abort it, then take a fresh reviewed capture before requesting another correction"
        )
    if previous_revision == capture_revision and str(previous.get("status") or "") in OFFSET_ACCEPTED_STATUSES:
        raise ValueError(
            f"capture {capture_id} revision {capture_revision} already has an accepted one-pass "
            "offset correction; take a fresh reviewed capture before requesting another correction"
        )
    current_vector = {
        canonical_axis(axis): finite_float(value, f"axis_residuals_um.{axis}")
        for axis, value in residuals_um.items()
    }
    current_max = max((abs(value) for value in current_vector.values()), default=0.0)
    divergence_tolerance = non_negative_float(
        params_in.get("divergence_tolerance_um", DEFAULT_DIVERGENCE_TOLERANCE_UM),
        "divergence_tolerance_um",
    )
    if previous and previous_revision != capture_revision and previous.get("status") == "move_planned":
        previous_max = non_negative_float(previous.get("max_abs_residual_um", 0.0), "previous residual")
        previous_vector = {
            canonical_axis(axis): finite_float(value, f"previous.axis_residuals_um.{axis}")
            for axis, value in as_dict(previous.get("axis_residuals_um")).items()
        }
        diverged_axes = sorted(
            axis
            for axis, value in current_vector.items()
            if axis in previous_vector
            and abs(value) > abs(previous_vector[axis]) + divergence_tolerance
        )
        if diverged_axes or current_max > previous_max + divergence_tolerance:
            state = {
                **deepcopy_json(previous),
                "status": "diverged",
                "capture_revision": capture_revision,
                "previous_max_abs_residual_um": previous_max,
                "previous_axis_residuals_um": previous_vector,
                "max_abs_residual_um": current_max,
                "axis_residuals_um": current_vector,
                "diverged_axes": diverged_axes,
                "updated_at_utc": utc_now_text(),
            }
            offset_state_by_capture[capture_id] = state
            memory["convergence"] = offset_state_by_capture
            persist_memory(memory, params_in)
            axis_detail = (
                f"; increased axes: {', '.join(diverged_axes)}"
                if diverged_axes
                else ""
            )
            raise ValueError(
                f"{capture_id} residual increased from {previous_max:.6g} to {current_max:.6g} um "
                f"after correction{axis_detail}; possible sign, scale, or feature-selection error"
            )

    attempt_count = int(previous.get("attempt_count") or 0)
    needs_move = any(abs(value) > tolerance_um for value in current_vector.values())
    max_attempts = int(
        positive_float(
            params_in.get("max_correction_attempts", DEFAULT_MAX_CORRECTION_ATTEMPTS),
            "max_correction_attempts",
        )
    )
    if needs_move and attempt_count >= max_attempts:
        state = {
            "capture_id": capture_id,
            "capture_revision": capture_revision,
            "attempt_count": attempt_count,
            "max_attempts": max_attempts,
            "axis_residuals_um": current_vector,
            "max_abs_residual_um": current_max,
            "tolerance_um": tolerance_um,
            "divergence_tolerance_um": divergence_tolerance,
            "status": "max_attempts_exhausted",
            "updated_at_utc": utc_now_text(),
        }
        offset_state_by_capture[capture_id] = state
        memory["convergence"] = offset_state_by_capture
        persist_memory(memory, params_in)
        raise ValueError(
            f"{capture_id} still requires motion after {max_attempts} reviewed one-pass correction requests; "
            "refusing another correction plan for this capture chain"
        )
    if needs_move:
        attempt_count += 1
    state = {
        "capture_id": capture_id,
        "capture_revision": capture_revision,
        "attempt_count": attempt_count,
        "max_attempts": max_attempts,
        "axis_residuals_um": current_vector,
        "max_abs_residual_um": current_max,
        "tolerance_um": tolerance_um,
        "divergence_tolerance_um": divergence_tolerance,
        "status": "move_planned" if needs_move else "accepted_without_move",
        "single_pass_offset": True,
        "updated_at_utc": utc_now_text(),
    }
    offset_state_by_capture[capture_id] = state
    memory["convergence"] = offset_state_by_capture
    return state


def validate_offset_correction_prerequisites(
    memory: JsonDict,
    *,
    capture_id: str,
    spec: JsonDict,
    current_positions: JsonDict,
    params_in: JsonDict,
) -> JsonDict:
    """Enforce the reviewed workflow order before any collision-relevant move."""

    prerequisite = as_dict(CORRECTION_PREREQUISITES.get(capture_id))
    checked_records = []
    for required_capture_id in prerequisite.get("records") or ():
        recorded_capture(memory, str(required_capture_id))
        checked_records.append(str(required_capture_id))
    checked_acceptance = []
    for required_capture_id in prerequisite.get("accepted_offsets") or ():
        require_offset_correction_accepted(memory, str(required_capture_id))
        checked_acceptance.append(str(required_capture_id))
    checked_transitions = []
    for transition_id in prerequisite.get("transitions") or ():
        require_completed_transition(memory, str(transition_id))
        checked_transitions.append(str(transition_id))

    lateral_height: JsonDict = {"required": False}
    if str(spec["kind"]) in {"coarse_top", "top_fine"}:
        standard_positions = load_standard_positions(params_in)
        position_id = str(CAPTURE_SPECS[capture_id]["position_id"])
        position = as_dict(standard_positions.get(position_id))
        tower = str(spec["tower"])
        standard_y = as_dict(position_target_axes(position).get(tower)).get("machine_y_um")
        if standard_y is None:
            raise ValueError(
                f"{capture_id} has no reviewed standard machine_y_um for collision-safe lateral motion"
            )
        minimum_machine_y_um = finite_float(
            standard_y,
            f"{position_id}.{tower}.machine_y_um",
        )
        current_machine_y_um = axis_value(current_positions, tower, "machine_y_um")
        tolerance_um = non_negative_float(
            params_in.get("lateral_height_tolerance_um", DEFAULT_CAPTURE_POSE_TOLERANCE_UM),
            "lateral_height_tolerance_um",
        )
        if current_machine_y_um + tolerance_um < minimum_machine_y_um:
            raise ValueError(
                f"{capture_id} lateral correction is below its reviewed safe-height boundary: "
                f"{tower}.machine_y_um={current_machine_y_um:.6g}, required at least "
                f"{minimum_machine_y_um:.6g} um; raise, reframe, and take a fresh reviewed capture"
            )
        lateral_height = {
            "required": True,
            "tower": tower,
            "current_machine_y_um": current_machine_y_um,
            "minimum_reviewed_machine_y_um": minimum_machine_y_um,
            "tolerance_um": tolerance_um,
            "smaller_machine_y_is_down": True,
            "status": "at_or_above_reviewed_lateral_height",
        }

    insertion_clearance: JsonDict = {"required": False}
    if str(spec["kind"]) == "side_mirror_y":
        insertion_clearance = validate_side_insertion_clearance(
            memory,
            target=str(spec["target"]),
            params_in=params_in,
        )

    return {
        "workflow_order_valid": True,
        "checked_record_capture_ids": checked_records,
        "checked_accepted_offset_capture_ids": checked_acceptance,
        "checked_completed_transition_ids": checked_transitions,
        "lateral_height": lateral_height,
        "side_insertion_clearance": insertion_clearance,
    }


def require_offset_correction_accepted(memory: JsonDict, capture_id: str) -> JsonDict:
    record = recorded_capture(memory, capture_id)
    acceptance = as_dict(as_dict(memory.get("convergence")).get(capture_id))
    revision = int(record.get("revision") or 0)
    if (
        str(acceptance.get("status") or "") not in OFFSET_ACCEPTED_STATUSES
        or int(acceptance.get("capture_revision") or 0) != revision
    ):
        raise ValueError(
            f"collision-safe workflow requires capture {capture_id} revision {revision} "
            "to have an accepted one-pass offset correction before continuing"
        )
    return acceptance


def require_completed_transition(memory: JsonDict, transition_id: str) -> JsonDict:
    transition = as_dict(as_dict(memory.get("transition_records")).get(transition_id))
    if str(transition.get("status") or "") != "complete":
        raise ValueError(
            f"collision-safe workflow requires transition {transition_id} to be complete"
        )
    return transition


FINE_TOP_MEASUREMENT_CAPTURES = {"ball_1": ("2.4.1", "2.5.1"), "ball_2": ("4.4.1", "4.5.1")}
TOWER_FOR_TARGET = {"ball_1": "tower_1", "ball_2": "tower_2"}


def common_frame_reference_position(
    memory: JsonDict,
    *,
    target: str,
    current_positions: JsonDict,
    params_in: JsonDict,
) -> JsonDict:
    """Best-available common-frame X/Z for `target`.

    Ball 1 and ball 2 can now each run before the other, and before their own
    fine top-view one-pass correction is accepted, so any code that needs "where is this ball
    right now" (for a wall/ball clearance check, not the final placement
    itself) must not assume the fine `X.4.1`/`X.5.1` measurement already
    exists. Prefer that precise measurement when both required captures are
    already reviewed and recorded; otherwise fall back to the tower's current
    raw pose from `current_positions` - the same generous-epsilon tradeoff
    `validate_side_insertion_clearance` already accepted for ball_1's own
    first insertion, generalized to cover every case where a ball's fine
    measurement isn't available yet, for either ball.
    """

    reference_capture_id, ball_capture_id = FINE_TOP_MEASUREMENT_CAPTURES[target]
    records = as_dict(memory.get("capture_records"))
    has_reference = bool(as_dict(records.get(reference_capture_id)).get("session"))
    has_ball = bool(as_dict(records.get(ball_capture_id)).get("session"))
    for estimate_capture_id in (ball_capture_id, FIRST_CAPTURE_BY_TARGET[target]):
        acceptance = as_dict(as_dict(memory.get("convergence")).get(estimate_capture_id))
        accepted_estimate = as_dict(acceptance.get("estimated_post_correction_coordinates_um"))
        if (
            str(acceptance.get("status") or "") in OFFSET_ACCEPTED_STATUSES
            and int(acceptance.get("capture_revision") or 0)
            == int(as_dict(records.get(estimate_capture_id)).get("revision") or 0)
            and accepted_estimate.get("machine_x_um") is not None
            and accepted_estimate.get("machine_z_um") is not None
        ):
            return {
                "machine_x_um": finite_float(accepted_estimate.get("machine_x_um"), f"{target}.accepted_machine_x_um"),
                "machine_z_um": finite_float(accepted_estimate.get("machine_z_um"), f"{target}.accepted_machine_z_um"),
                "source": "accepted_one_pass_offset_estimate",
                "source_capture_id": estimate_capture_id,
            }
    if has_reference and has_ball:
        measurement = top_ball_measurement(
            memory,
            reference_capture_id=reference_capture_id,
            ball_capture_id=ball_capture_id,
            target=target,
            params_in=params_in,
        )
        return {
            "machine_x_um": finite_float(measurement["measured_machine_x_um"], f"{target}.machine_x_um"),
            "machine_z_um": finite_float(measurement["measured_machine_z_um"], f"{target}.machine_z_um"),
            "source": "fine_top_measurement",
        }
    tower = TOWER_FOR_TARGET[target]
    return {
        "machine_x_um": axis_value(current_positions, tower, "machine_x_um"),
        "machine_z_um": axis_value(current_positions, tower, "machine_z_um"),
        "source": "current_tower_pose",
    }


def validate_side_insertion_clearance(
    memory: JsonDict,
    *,
    target: str,
    params_in: JsonDict,
    current_positions: JsonDict | None = None,
) -> JsonDict:
    """Confirm the insertion move keeps clear of the fixed source/taper walls.

    Ball 1 and ball 2 can each run before the other and before their own fine
    offset correction is accepted, so ball_1's reference position (used as the "obstacle" when
    checking ball_2's insertion) and ball_2's own position both use
    `common_frame_reference_position()`'s precise-if-available-else-current
    fallback - not an assumption that the other chain, or this ball's own
    later steps, already finished.
    """

    if current_positions is None:
        raise ValueError("side insertion clearance requires current_positions")
    ball_1_position = common_frame_reference_position(
        memory,
        target="ball_1",
        current_positions=current_positions,
        params_in=params_in,
    )
    ball_1_x = ball_1_position["machine_x_um"]
    ball_1_z = ball_1_position["machine_z_um"]
    diameter_um = positive_float(
        params_in.get("ball_diameter_um", DEFAULT_BALL_DIAMETER_UM),
        "ball_diameter_um",
    )
    radius_um = 0.5 * diameter_um
    source_x_um = finite_float(
        params_in.get("layout_source_machine_x_um", DEFAULT_LAYOUT_SOURCE_MACHINE_X_UM),
        "layout_source_machine_x_um",
    )
    taper_x_um = finite_float(
        params_in.get("layout_taper_machine_x_um", DEFAULT_LAYOUT_TAPER_MACHINE_X_UM),
        "layout_taper_machine_x_um",
    )
    trench_height_um = positive_float(
        params_in.get("trench_height_um", DEFAULT_TRENCH_HEIGHT_UM),
        "trench_height_um",
    )
    epsilon_um = positive_float(
        params_in.get("collision_epsilon_um", DEFAULT_COLLISION_EPSILON_UM),
        "collision_epsilon_um",
    )
    ball_1_clearances = {
        "source_surface_gap_um": ball_1_x - radius_um - source_x_um,
        "taper_surface_gap_um": taper_x_um - ball_1_x - radius_um,
        "trench_floor_surface_gap_um": trench_height_um - radius_um,
    }
    if any(gap <= epsilon_um for gap in ball_1_clearances.values()):
        raise ValueError(
            "ball_1 side insertion does not preserve strict source, taper, and trench-floor "
            "surface gaps; no Y move was planned"
        )
    result: JsonDict = {
        "required": True,
        "target": target,
        "ball_diameter_um": diameter_um,
        "ball_radius_um": radius_um,
        "ball_1_common_xz_um": {
            "machine_x_um": ball_1_x,
            "machine_z_um": ball_1_z,
        },
        "ball_1_clearances_um": ball_1_clearances,
        "collision_epsilon_um": epsilon_um,
    }
    if target == "ball_1":
        result["status"] = "ball_1_axial_insertion_clearance_valid"
        return result

    ball_2_position = common_frame_reference_position(
        memory,
        target="ball_2",
        current_positions=current_positions,
        params_in=params_in,
    )
    measured = {
        "ball_1": {
            "machine_x_um": ball_1_x,
            "machine_y_um": 0.0,
            "machine_z_um": ball_1_z,
        },
        "ball_2": {
            "machine_x_um": ball_2_position["machine_x_um"],
            "machine_y_um": 0.0,
            "machine_z_um": ball_2_position["machine_z_um"],
        },
    }
    clearance = final_layout_clearance(measured, params_in=params_in)
    if not clearance["strictly_clear"]:
        raise ValueError(
            "ball_2 side insertion would violate the source/ball/ball/taper or trench-floor "
            "clearance model; no Y move was planned"
        )
    result.update({"status": "two_ball_axial_insertion_clearance_valid", "layout": clearance})
    return result


def collision_ordered_offset_moves(
    memory: JsonDict,
    *,
    capture_id: str,
    spec: JsonDict,
    correction: JsonDict,
    planned_moves: list[PlannedMove],
    params_in: JsonDict,
    current_positions: JsonDict,
) -> tuple[list[PlannedMove], JsonDict]:
    """Choose the axis order with the largest strict ball-to-ball path gap.

    Uses `common_frame_reference_position()` for ball_1's obstacle position,
    since ball_2 can now reach its very first correction (`4.1.1`) before
    ball_1 has recorded its fine `2.4.1`/`2.5.1` measurement, or at all.
    """

    preferred = sorted(planned_moves, key=offset_move_sort_key)
    xz_moves = [
        move
        for move in preferred
        if AXIS_FOR_STAGE[move.stage][1] in {"machine_x_um", "machine_z_um"}
    ]
    if str(spec["target"]) != "ball_2" or not xz_moves:
        return preferred, {
            "required": False,
            "status": "no_second_ball_xz_path_to_check",
            "move_order": [move.stage for move in preferred],
        }

    ball_1_position = common_frame_reference_position(
        memory,
        target="ball_1",
        current_positions=current_positions,
        params_in=params_in,
    )
    obstacle = {
        "machine_x_um": ball_1_position["machine_x_um"],
        "machine_z_um": ball_1_position["machine_z_um"],
    }
    if str(spec["kind"]) == "coarse_top":
        start = as_dict(correction.get("estimated_current_common_xz_um"))
    else:
        start = {
            "machine_x_um": finite_float(
                correction.get("measured_machine_x_um"),
                "ball_2.measured_machine_x_um",
            ),
            "machine_z_um": finite_float(
                correction.get("measured_machine_z_um"),
                "ball_2.measured_machine_z_um",
            ),
        }
    start_point = {
        "machine_x_um": finite_float(start.get("machine_x_um"), "ball_2 start machine_x_um"),
        "machine_z_um": finite_float(start.get("machine_z_um"), "ball_2 start machine_z_um"),
    }
    epsilon_um = positive_float(
        params_in.get("collision_epsilon_um", DEFAULT_COLLISION_EPSILON_UM),
        "collision_epsilon_um",
    )
    ball_diameter_um = positive_float(
        params_in.get("ball_diameter_um", DEFAULT_BALL_DIAMETER_UM),
        "ball_diameter_um",
    )
    orders = [preferred]
    if len(xz_moves) == 2:
        reversed_xz = list(reversed(xz_moves))
        non_xz = [move for move in preferred if move not in xz_moves]
        alternate = reversed_xz + non_xz
        if [move.stage for move in alternate] != [move.stage for move in preferred]:
            orders.append(alternate)

    candidates = [
        offset_path_clearance(
            order,
            start=start_point,
            obstacle=obstacle,
            ball_diameter_um=ball_diameter_um,
        )
        for order in orders
    ]
    valid = [
        (order, candidate)
        for order, candidate in zip(orders, candidates)
        if candidate["minimum_surface_gap_um"] > epsilon_um
    ]
    if not valid:
        best = max(candidates, key=lambda item: item["minimum_surface_gap_um"])
        raise ValueError(
            f"{capture_id} has no strict ball-to-ball-safe axis order; best projected "
            f"surface gap is {best['minimum_surface_gap_um']:.6g} um"
        )
    order, best = max(
        valid,
        key=lambda item: (
            item[1]["minimum_surface_gap_um"],
            [move.stage for move in item[0]] == [move.stage for move in preferred],
        ),
    )
    return order, {
        "required": True,
        "status": "strict_projected_ball_clearance_valid",
        "moving_target": "ball_2",
        "stationary_target": "ball_1",
        "ball_diameter_um": ball_diameter_um,
        "collision_epsilon_um": epsilon_um,
        "selected_move_order": [move.stage for move in order],
        "candidate_paths": candidates,
        "selected_path": best,
    }


def offset_path_clearance(
    moves: list[PlannedMove],
    *,
    start: JsonDict,
    obstacle: JsonDict,
    ball_diameter_um: float,
) -> JsonDict:
    current = (
        finite_float(start["machine_x_um"], "path start machine_x_um"),
        finite_float(start["machine_z_um"], "path start machine_z_um"),
    )
    obstacle_point = (
        finite_float(obstacle["machine_x_um"], "obstacle machine_x_um"),
        finite_float(obstacle["machine_z_um"], "obstacle machine_z_um"),
    )
    minimum_center_distance_um = math.dist(current, obstacle_point)
    waypoints = [
        {"machine_x_um": current[0], "machine_z_um": current[1]}
    ]
    for move in moves:
        _stage_name, axis = AXIS_FOR_STAGE[move.stage]
        next_point = current
        if axis == "machine_x_um":
            next_point = (current[0] + move.delta_um, current[1])
        elif axis == "machine_z_um":
            next_point = (current[0], current[1] + move.delta_um)
        minimum_center_distance_um = min(
            minimum_center_distance_um,
            point_to_segment_distance(obstacle_point, current, next_point),
        )
        current = next_point
        waypoints.append(
            {"machine_x_um": current[0], "machine_z_um": current[1]}
        )
    return {
        "move_order": [move.stage for move in moves],
        "stationary_ball_common_xz_um": {
            "machine_x_um": obstacle_point[0],
            "machine_z_um": obstacle_point[1],
        },
        "waypoints_common_xz_um": waypoints,
        "minimum_center_distance_um": minimum_center_distance_um,
        "minimum_surface_gap_um": minimum_center_distance_um - ball_diameter_um,
    }


def point_to_segment_distance(
    point: tuple[float, float],
    start: tuple[float, float],
    end: tuple[float, float],
) -> float:
    segment_x = end[0] - start[0]
    segment_y = end[1] - start[1]
    length_squared = segment_x * segment_x + segment_y * segment_y
    if length_squared == 0.0:
        return math.dist(point, start)
    projection = (
        (point[0] - start[0]) * segment_x
        + (point[1] - start[1]) * segment_y
    ) / length_squared
    projection = min(1.0, max(0.0, projection))
    closest = (
        start[0] + projection * segment_x,
        start[1] + projection * segment_y,
    )
    return math.dist(point, closest)


def moves_from_axis_corrections(
    current_positions: JsonDict,
    *,
    tower: str,
    axis_deltas_um: JsonDict,
    max_total_residual_um: float,
    tolerance_um: float,
    phase: str,
) -> list[PlannedMove]:
    """Move directly to the vision-computed target - no per-step clamping.

    This is a computed vision move (measure, calculate the correct target,
    go there), not a bounded incremental "offset" - the only genuinely
    blind/bounded offset in the v10 workflow is the calibration-based entry
    move (next_saved_entry_reference_move, 1.1->2.1.1 / 3.1->4.1.1).
    max_total_residual_um is kept as a measurement-sanity check (reject an
    implausibly large residual outright rather than silently trusting a bad
    detection), not a step-size cap.
    """

    moves: list[PlannedMove] = []
    for raw_axis, raw_delta in axis_deltas_um.items():
        axis = canonical_axis(raw_axis)
        delta = finite_float(raw_delta, f"axis_residuals_um.{axis}")
        if abs(delta) <= tolerance_um:
            continue
        if abs(delta) > max_total_residual_um:
            raise ValueError(
                f"{tower}.{axis} residual {delta:.6g} um exceeds max_total_residual_um "
                f"{max_total_residual_um:.6g}; no move was planned"
            )
        current = axis_value(current_positions, tower, axis)
        moves.append(
            PlannedMove(
                stage=STAGE_FOR_AXIS[(tower, axis)],
                target_um=current + delta,
                delta_um=delta,
                phase=phase,
            )
        )
    return sorted(moves, key=offset_move_sort_key)


def clearance_move_before_correction(
    current_positions: JsonDict,
    planned_moves: list[PlannedMove],
    *,
    params_in: JsonDict,
    move_tolerance_um: float,
) -> PlannedMove | None:
    """Raise to clearance height before an offset correction moves X/Z.

    moves_from_axis_corrections() has no Y component for a top-view coarse/fine
    correction (there is no Y information in a top view), so unlike a
    transition it never rises first - it was moving X/Z laterally at whatever
    height the tower already happened to be at. Reuses the same
    tower_clearance_move_before_lateral_motion() a transition uses, so both
    paths are consistently safe. Only raises; it does not also plan a return
    to the original Y - the next step (a transition) already rises further or
    proceeds correctly from an already-raised tower.
    """

    lateral_targets: JsonDict = {}
    for move in planned_moves:
        stage_name, axis = AXIS_FOR_STAGE[move.stage]
        if axis in ("machine_x_um", "machine_z_um"):
            lateral_targets.setdefault(stage_name, {})[axis] = move.target_um
    if not lateral_targets:
        return None
    standard_positions = load_standard_positions(params_in)
    clearance_y_by_tower = tower_clearance_y_by_tower(params_in, standard_positions)
    max_single_move_um = positive_float(
        params_in.get("max_single_move_um", DEFAULT_MAX_TRANSITION_MOVE_UM),
        "max_single_move_um",
    )
    return tower_clearance_move_before_lateral_motion(
        current_positions,
        lateral_targets,
        clearance_y_by_tower=clearance_y_by_tower,
        max_single_move_um=max_single_move_um,
        move_tolerance_um=move_tolerance_um,
    )


def correction_response(
    *,
    capture_id: str,
    spec: JsonDict,
    correction: JsonDict,
    planned_moves: list[PlannedMove],
    tolerance_um: float,
    max_total_residual_um: float,
    acceptance_state: JsonDict,
    motion_safety: JsonDict,
    collision_path: JsonDict,
) -> JsonDict:
    diagnostics = {
        "capture_id": capture_id,
        "target": spec["target"],
        "tower": spec["tower"],
        "correction_kind": spec["kind"],
        "tolerance_um": tolerance_um,
        "max_total_residual_um": max_total_residual_um,
        "correction": correction,
        "offset_acceptance": acceptance_state,
        "motion_safety": motion_safety,
        "collision_path": collision_path,
        "motion_policy": "operator_confirmed_yase_movestage_only",
    }
    if not planned_moves:
        assumed_aligned = correction.get("source") == "operator_assumption_no_vision_correction"
        return no_move_response(
            action="no_offset_correction_required",
            status=(
                f"{capture_id} coarse alignment was skipped and assumed correct; no move requested"
                if assumed_aligned
                else f"{capture_id} reviewed residual is within tolerance"
            ),
            extra={
                "diagnostics": diagnostics,
                "capture_id": capture_id,
                "skip_assume_aligned": assumed_aligned,
                "vision_measurement_used": not assumed_aligned,
            },
        )
    return flat_move_response(
        action="offset_correction_move",
        status=(
            f"{capture_id} one-pass offset correction requires {len(planned_moves)} bounded move(s)"
        ),
        moves=planned_moves,
        extra={"diagnostics": diagnostics, "capture_id": capture_id},
    )


def save_correction_plan(memory: JsonDict, capture_id: str, record: JsonDict, response: JsonDict) -> None:
    plans = as_dict(memory.setdefault("correction_plans", {}))
    plan_id = f"{capture_id}:r{int(record.get('revision') or 1)}"
    plans[plan_id] = {
        "plan_id": plan_id,
        "capture_id": capture_id,
        "capture_revision": int(record.get("revision") or 1),
        "action": response.get("action"),
        "planned_moves": deepcopy_json(response.get("planned_moves") or []),
        "diagnostics": deepcopy_json(response.get("diagnostics") or {}),
        "status": "active",
        "created_at_utc": utc_now_text(),
    }
    memory["correction_plans"] = plans
    history = memory.get("correction_history")
    if not isinstance(history, list):
        history = []
    history.append(deepcopy_json(plans[plan_id]))
    memory["correction_history"] = history
    memory["updated_at_utc"] = utc_now_text()


def accept_no_move_offset_correction(
    memory: JsonDict,
    capture_id: str,
    record: JsonDict,
    response: JsonDict,
) -> None:
    revision = int(record.get("revision") or 1)
    acceptance = as_dict(as_dict(memory.setdefault("convergence", {})).get(capture_id))
    acceptance.update(
        {
            "capture_id": capture_id,
            "capture_revision": revision,
            "status": "accepted_without_move",
            "single_pass_offset": True,
            "accepted_at_utc": utc_now_text(),
            "acceptance_source": "reviewed_residual_within_tolerance_or_operator_assumption",
            "planned_move_count": 0,
        }
    )
    estimate = estimated_post_offset_coordinates(capture_id, response)
    if estimate:
        acceptance["estimated_post_correction_coordinates_um"] = estimate
    memory.setdefault("convergence", {})[capture_id] = acceptance
    plan = as_dict(as_dict(memory.setdefault("correction_plans", {})).get(plan_id_for_capture(record, capture_id)))
    if plan:
        plan["status"] = "accepted_without_move"
        plan["accepted_at_utc"] = acceptance["accepted_at_utc"]
        plan["estimated_post_correction_coordinates_um"] = deepcopy_json(estimate)
        memory["correction_plans"][plan["plan_id"]] = plan


def accept_offset_correction(params_in: JsonDict) -> JsonDict:
    """Record that YASE successfully applied the one-pass offset move(s)."""

    require_schema(params_in)
    capture_id = required_text(params_in, "capture_id")
    spec = as_dict(OFFSET_SPECS.get(capture_id))
    if not spec:
        raise ValueError(f"capture_id {capture_id!r} does not have a v10 offset correction")
    memory = load_memory_from_params(params_in)
    current_positions = required_machine_positions_payload(params_in)
    record = recorded_capture(memory, capture_id)
    revision = int(record.get("revision") or 1)
    plan_id = plan_id_for_capture(record, capture_id)
    plan = as_dict(as_dict(memory.get("correction_plans")).get(plan_id))
    if not plan:
        raise ValueError(f"capture {capture_id} revision {revision} has no active correction plan to accept")
    if str(plan.get("action") or "") != "offset_correction_move":
        raise ValueError(
            f"capture {capture_id} revision {revision} correction plan action "
            f"{plan.get('action')!r} cannot be accepted as an applied move"
        )
    acceptance = as_dict(as_dict(memory.get("convergence")).get(capture_id))
    if (
        str(acceptance.get("status") or "") != "move_planned"
        or int(acceptance.get("capture_revision") or 0) != revision
    ):
        raise ValueError(
            f"capture {capture_id} revision {revision} is not waiting for one-pass move acceptance"
        )
    tolerance_um = non_negative_float(
        params_in.get("applied_move_tolerance_um", params_in.get("move_tolerance_um", DEFAULT_MOVE_TOLERANCE_UM)),
        "applied_move_tolerance_um",
    )
    applied_check = validate_applied_offset_moves(plan, current_positions, tolerance_um=tolerance_um)
    accepted_at = utc_now_text()
    acceptance.update(
        {
            "status": "accepted_after_single_correction",
            "single_pass_offset": True,
            "accepted_at_utc": accepted_at,
            "acceptance_source": "yase_guarded_move_returned_success_and_current_stage_targets_match",
            "applied_move_count": len(as_list(plan.get("planned_moves"))),
            "applied_move_check": applied_check,
            "post_move_positions_um": deepcopy_json(current_positions),
        }
    )
    estimate = estimated_post_offset_coordinates(capture_id, plan)
    if estimate:
        acceptance["estimated_post_correction_coordinates_um"] = estimate
    memory.setdefault("convergence", {})[capture_id] = acceptance
    plan["status"] = "accepted_after_single_correction"
    plan["accepted_at_utc"] = accepted_at
    plan["applied_move_check"] = applied_check
    plan["post_move_positions_um"] = deepcopy_json(current_positions)
    plan["estimated_post_correction_coordinates_um"] = deepcopy_json(estimate)
    memory.setdefault("correction_plans", {})[plan_id] = plan
    persist_memory(memory, params_in)
    return no_move_response(
        action="offset_correction_accepted",
        status=f"{capture_id} one-pass offset correction accepted after guarded move",
        extra={
            "capture_id": capture_id,
            "capture_revision": revision,
            "acceptance": acceptance,
            "correction_plan_id": plan_id,
        },
    )


def validate_applied_offset_moves(
    plan: JsonDict,
    current_positions: JsonDict,
    *,
    tolerance_um: float,
) -> JsonDict:
    mismatches = []
    checked = []
    for raw_move in as_list(plan.get("planned_moves")):
        move = as_dict(raw_move)
        stage = required_text(move, "stage")
        if stage not in AXIS_FOR_STAGE:
            raise ValueError(f"planned offset move stage {stage!r} is not a known stage")
        stage_name, axis = AXIS_FOR_STAGE[stage]
        target_um = finite_float(move.get("target_um"), f"planned move {stage}.target_um")
        current_um = axis_value(current_positions, stage_name, axis)
        delta_um = current_um - target_um
        checked.append(
            {
                "stage": stage,
                "stage_name": stage_name,
                "axis": axis,
                "target_um": target_um,
                "current_um": current_um,
                "delta_um": delta_um,
            }
        )
        if abs(delta_um) > tolerance_um:
            mismatches.append(f"{stage} current {current_um:.6g} um differs from target by {delta_um:.6g} um")
    if mismatches:
        raise ValueError(
            "one-pass offset correction was not accepted because current stage positions do not match "
            "the guarded move targets: " + "; ".join(mismatches)
        )
    return {
        "status": "applied_targets_match_current_pose",
        "tolerance_um": tolerance_um,
        "checked_moves": checked,
    }


def estimated_post_offset_coordinates(capture_id: str, response_or_plan: JsonDict) -> JsonDict:
    spec = as_dict(OFFSET_SPECS.get(capture_id))
    diagnostics = as_dict(response_or_plan.get("diagnostics"))
    correction = as_dict(diagnostics.get("correction"))
    if not correction:
        return {}
    deltas: JsonDict = {}
    tower = str(spec.get("tower") or "")
    for raw_move in as_list(response_or_plan.get("planned_moves")):
        move = as_dict(raw_move)
        stage = str(move.get("stage") or "")
        if stage not in AXIS_FOR_STAGE:
            continue
        stage_name, axis = AXIS_FOR_STAGE[stage]
        if stage_name != tower:
            continue
        deltas[axis] = deltas.get(axis, 0.0) + finite_float(move.get("delta_um"), f"{stage}.delta_um")
    if str(spec.get("kind") or "") == "top_fine":
        measured_x = finite_float(correction.get("measured_machine_x_um"), f"{capture_id}.measured_machine_x_um")
        measured_z = finite_float(correction.get("measured_machine_z_um"), f"{capture_id}.measured_machine_z_um")
        return {
            "machine_x_um": measured_x + finite_float(deltas.get("machine_x_um", 0.0), "post_offset_delta_x"),
            "machine_z_um": measured_z + finite_float(deltas.get("machine_z_um", 0.0), "post_offset_delta_z"),
            "source": "reviewed_measurement_plus_single_applied_offset",
            "capture_id": capture_id,
        }
    if str(spec.get("kind") or "") == "coarse_top":
        coarse_estimate = as_dict(correction.get("estimated_current_common_xz_um"))
        if coarse_estimate:
            return {
                "machine_x_um": finite_float(coarse_estimate.get("machine_x_um"), "coarse_estimate.machine_x_um")
                + finite_float(deltas.get("machine_x_um", 0.0), "post_offset_delta_x"),
                "machine_z_um": finite_float(coarse_estimate.get("machine_z_um"), "coarse_estimate.machine_z_um")
                + finite_float(deltas.get("machine_z_um", 0.0), "post_offset_delta_z"),
                "source": "coarse_common_estimate_plus_single_applied_offset",
                "capture_id": capture_id,
            }
    return {}


def plan_id_for_capture(record: JsonDict, capture_id: str) -> str:
    return f"{capture_id}:r{int(record.get('revision') or 1)}"


def next_transition_move(params_in: JsonDict) -> JsonDict:
    """Return at most one medium-speed transition target from a fixed anchor."""

    require_schema(params_in)
    transition_id = required_text(params_in, "transition_id")
    spec = as_dict(TRANSITION_SPECS.get(transition_id))
    if not spec:
        raise ValueError(f"unsupported v10 transition_id {transition_id!r}")
    current_positions = required_machine_positions_payload(params_in)
    standard_positions = load_standard_positions(params_in)
    from_position = as_dict(standard_positions.get(required_text(spec, "from_position_id")))
    to_position = as_dict(standard_positions.get(required_text(spec, "to_position_id")))
    if not from_position or not to_position:
        raise ValueError(f"transition {transition_id} could not find both standard positions")
    memory = load_transition_memory_if_available(params_in)
    if bool(params_in.get("reset_transition_plan")):
        clear_transition_record(memory, transition_id)
    transition_safety = validate_transition_source_prerequisite(
        memory,
        transition_id=transition_id,
        spec=spec,
        current_positions=current_positions,
        params_in=params_in,
        tolerance_um=non_negative_float(
            params_in.get("capture_pose_tolerance_um", DEFAULT_CAPTURE_POSE_TOLERANCE_UM),
            "capture_pose_tolerance_um",
        ),
    )
    transition_record = transition_record_for_current_plan(
        transition_id=transition_id,
        spec=spec,
        memory=memory,
        from_position=from_position,
        to_position=to_position,
        current_positions=current_positions,
        params_in=params_in,
    )
    target_positions = as_dict(transition_record["target_positions_um"])
    clearance_y_by_tower = tower_clearance_y_by_tower(params_in, standard_positions)
    max_single_move_um = positive_float(
        params_in.get("max_single_move_um", DEFAULT_MAX_TRANSITION_MOVE_UM),
        "max_single_move_um",
    )
    move_tolerance_um = non_negative_float(
        params_in.get("move_tolerance_um", DEFAULT_MOVE_TOLERANCE_UM),
        "move_tolerance_um",
    )
    move = first_transition_move(
        current_positions,
        target_positions,
        max_single_move_um=max_single_move_um,
        move_tolerance_um=move_tolerance_um,
        clearance_y_by_tower=clearance_y_by_tower,
    )
    extra = {
        "transition_id": transition_id,
        "from_position_id": from_position["id"],
        "to_position_id": to_position["id"],
        "target_positions_um": target_positions,
        "transition_anchor_positions_um": deepcopy_json(transition_record["anchor_positions_um"]),
        "tower_clearance_y_um": clearance_y_by_tower,
        "transition_safety": transition_safety,
    }
    if not move:
        transition_record["status"] = "complete"
        transition_record["completed_at_utc"] = utc_now_text()
        transition_record["last_checked_positions_um"] = deepcopy_json(current_positions)
        write_transition_memory_if_requested(memory, params_in)
        return no_move_response(
            action="transition_complete",
            status=f"v10 transition {transition_id} is at the rebased target",
            extra=extra,
        )
    transition_record["status"] = "in_progress"
    transition_record["last_planned_move"] = {
        "stage": move.stage,
        "target_um": move.target_um,
        "delta_um": move.delta_um,
        "phase": move.phase,
        "planned_at_utc": utc_now_text(),
    }
    transition_record["last_checked_positions_um"] = deepcopy_json(current_positions)
    write_transition_memory_if_requested(memory, params_in)
    return flat_move_response(
        action="transition_move",
        status=f"v10 transition {transition_id}: move {move.stage}, then rerun this subsequence",
        moves=[move],
        extra={**extra, "next_sequence_after_move": "rerun next_transition_move"},
    )


def rebased_transition_target_positions(
    from_position: JsonDict,
    to_position: JsonDict,
    current_positions: JsonDict,
) -> JsonDict:
    from_targets = position_target_axes(from_position)
    to_targets = position_target_axes(to_position)
    result: JsonDict = {}
    for stage_name, raw_axes in to_targets.items():
        axes: JsonDict = {}
        for axis, raw_to_value in as_dict(raw_axes).items():
            to_value = finite_float(raw_to_value, f"{to_position.get('id')}.{stage_name}.{axis}")
            raw_from_value = as_dict(from_targets.get(stage_name)).get(axis)
            if raw_from_value is None:
                axes[axis] = to_value
            else:
                axes[axis] = axis_value(current_positions, stage_name, axis) + (
                    to_value - finite_float(raw_from_value, f"{from_position.get('id')}.{stage_name}.{axis}")
                )
        if axes:
            result[stage_name] = axes
    return result


def position_target_axes(position: JsonDict) -> JsonDict:
    result: JsonDict = {}
    raw_machine = as_dict(position.get("machine_positions_um"))
    for stage_name in ("camera", "tower_1", "tower_2"):
        raw_axes = as_dict(raw_machine.get(stage_name))
        axes: JsonDict = {}
        for raw_axis, value in raw_axes.items():
            if value is not None:
                axes[canonical_axis(raw_axis)] = finite_float(
                    value,
                    f"{position.get('id')}.{stage_name}.{raw_axis}",
                )
        if axes:
            result[stage_name] = axes
    zoom = camera_setting_value(position, "zoom")
    if zoom is not None:
        result["zoom"] = {"zoom_um": zoom}
    return result


def first_transition_move(
    current_positions: JsonDict,
    target_positions: JsonDict,
    *,
    max_single_move_um: float,
    move_tolerance_um: float,
    clearance_y_by_tower: JsonDict | None = None,
) -> PlannedMove | None:
    clearance_move = tower_clearance_move_before_lateral_motion(
        current_positions,
        target_positions,
        clearance_y_by_tower=as_dict(clearance_y_by_tower),
        max_single_move_um=max_single_move_um,
        move_tolerance_um=move_tolerance_um,
    )
    if clearance_move is not None:
        return clearance_move
    candidates: list[PlannedMove] = []
    for stage_name, raw_axes in target_positions.items():
        for raw_axis, raw_target in as_dict(raw_axes).items():
            axis = canonical_stage_axis(stage_name, raw_axis)
            target = finite_float(raw_target, f"target_positions_um.{stage_name}.{axis}")
            current = axis_value(current_positions, stage_name, axis)
            delta = target - current
            if abs(delta) <= move_tolerance_um:
                continue
            if abs(delta) > max_single_move_um:
                raise ValueError(
                    f"transition move {stage_name}.{axis} delta {delta:.6g} um exceeds "
                    f"max_single_move_um {max_single_move_um:.6g}"
                )
            candidates.append(
                PlannedMove(
                    stage=STAGE_FOR_AXIS[(stage_name, axis)],
                    target_um=target,
                    delta_um=delta,
                    phase="v10_rebased_transition_move",
                )
            )
    return sorted(candidates, key=transition_move_sort_key)[0] if candidates else None


def planned_moves_to_targets(
    current_positions: JsonDict,
    target_positions: JsonDict,
    *,
    move_tolerance_um: float,
    phase: str,
) -> list[PlannedMove]:
    moves = []
    for stage_name, raw_axes in target_positions.items():
        axes = as_dict(raw_axes)
        for axis, raw_target in axes.items():
            target = finite_float(raw_target, f"target_positions_um.{stage_name}.{axis}")
            current = axis_value(current_positions, stage_name, axis)
            delta = target - current
            if abs(delta) <= move_tolerance_um:
                continue
            moves.append(
                PlannedMove(
                    stage=STAGE_FOR_AXIS[(stage_name, canonical_stage_axis(stage_name, axis))],
                    target_um=target,
                    delta_um=delta,
                    phase=phase,
                )
            )
    return sorted(moves, key=transition_move_sort_key)


def tower_clearance_move_before_lateral_motion(
    current_positions: JsonDict,
    target_positions: JsonDict,
    *,
    clearance_y_by_tower: JsonDict,
    max_single_move_um: float,
    move_tolerance_um: float,
) -> PlannedMove | None:
    candidates: list[PlannedMove] = []
    for tower in ("tower_1", "tower_2"):
        target_axes = as_dict(target_positions.get(tower))
        lateral = any(
            abs(
                finite_float(target_axes[axis], f"target_positions_um.{tower}.{axis}")
                - axis_value(current_positions, tower, axis)
            )
            > move_tolerance_um
            for axis in ("machine_x_um", "machine_z_um")
            if axis in target_axes
        )
        if not lateral:
            continue
        clearance = clearance_y_by_tower.get(tower)
        target_y = target_axes.get("machine_y_um")
        if clearance is None and target_y is None:
            continue
        clearance_target = finite_float(
            clearance if clearance is not None else target_y,
            f"tower_clearance_y_um.{tower}",
        )
        if target_y is not None:
            clearance_target = max(
                clearance_target,
                finite_float(target_y, f"target_positions_um.{tower}.machine_y_um"),
            )
        current_y = axis_value(current_positions, tower, "machine_y_um")
        delta = clearance_target - current_y
        if delta <= move_tolerance_um:
            continue
        if abs(delta) > max_single_move_um:
            raise ValueError(
                f"transition clearance move {tower}.machine_y_um delta {delta:.6g} um exceeds "
                f"max_single_move_um {max_single_move_um:.6g}"
            )
        candidates.append(
            PlannedMove(
                stage=STAGE_FOR_AXIS[(tower, "machine_y_um")],
                target_um=clearance_target,
                delta_um=delta,
                phase="v10_raise_tower_y_clearance_before_lateral_transition",
            )
        )
    return sorted(candidates, key=transition_move_sort_key)[0] if candidates else None


def transition_record_for_current_plan(
    *,
    transition_id: str,
    spec: JsonDict,
    memory: JsonDict | None,
    from_position: JsonDict,
    to_position: JsonDict,
    current_positions: JsonDict,
    params_in: JsonDict,
) -> JsonDict:
    if bool(params_in.get("reset_transition_plan")):
        clear_transition_record(memory, transition_id)
    record = existing_transition_record(memory, transition_id, spec)
    if record is not None:
        return record
    kind = str(spec.get("kind") or "camera_only")
    if kind == "camera_only":
        target_positions_um = rebased_transition_target_positions(
            from_position,
            to_position,
            current_positions,
        )
    else:
        if memory is None:
            raise ValueError(f"transition {transition_id} needs V10 memory to compute a vision-derived target")
        target_positions_um = vision_placement_target_positions(spec, memory, current_positions, params_in)
    record = {
        "transition_id": transition_id,
        "status": "in_progress",
        "from_position_id": from_position["id"],
        "to_position_id": to_position["id"],
        "anchor_positions_um": deepcopy_json(current_positions),
        "target_positions_um": target_positions_um,
        "standard_delta_um": standard_transition_delta_positions(from_position, to_position),
        "created_at_utc": utc_now_text(),
    }
    if memory is not None:
        records = as_dict(memory.setdefault("transition_records", {}))
        records[transition_id] = record
        memory["transition_records"] = records
        memory["updated_at_utc"] = utc_now_text()
    return record


def existing_transition_record(memory: JsonDict | None, transition_id: str, spec: JsonDict) -> JsonDict | None:
    if memory is None:
        return None
    record = as_dict(as_dict(memory.get("transition_records")).get(transition_id))
    if not record or str(record.get("status") or "") not in TRANSITION_STATUSES:
        return None
    if str(record.get("from_position_id") or "") != required_text(spec, "from_position_id"):
        return None
    if str(record.get("to_position_id") or "") != required_text(spec, "to_position_id"):
        return None
    if not as_dict(record.get("target_positions_um")) or not as_dict(record.get("anchor_positions_um")):
        return None
    return record


def validate_transition_source_prerequisite(
    memory: JsonDict | None,
    *,
    transition_id: str,
    spec: JsonDict,
    current_positions: JsonDict,
    params_in: JsonDict,
    tolerance_um: float,
) -> JsonDict:
    """Require a current reviewed source pose before anchoring a YASE transition."""

    if memory is None:
        return {
            "memory_checked": False,
            "status": "no_memory_payload_for_read_only_transition_planning",
        }
    if existing_transition_record(memory, transition_id, spec) is not None:
        return {
            "memory_checked": True,
            "status": "existing_anchored_transition_plan",
            "transition_id": transition_id,
        }

    explicit_source_capture_id = spec.get("source_capture_id")
    if explicit_source_capture_id:
        capture_id = str(explicit_source_capture_id)
    else:
        from_position_id = required_text(spec, "from_position_id")
        matching_capture_ids = [
            capture_id
            for capture_id, capture_spec in CAPTURE_SPECS.items()
            if str(capture_spec["position_id"]) == from_position_id
        ]
        if len(matching_capture_ids) != 1:  # pragma: no cover - constant table guard
            raise ValueError(
                f"transition source position {from_position_id} does not map to exactly one V10 capture; "
                "add an explicit source_capture_id to this TRANSITION_SPECS entry"
            )
        capture_id = matching_capture_ids[0]
    record = recorded_capture(memory, capture_id)
    result: JsonDict = {
        "memory_checked": True,
        "status": "current_reviewed_source_capture_valid",
        "transition_id": transition_id,
        "source_capture_id": capture_id,
        "source_capture_revision": int(record.get("revision") or 0),
    }
    if str(spec.get("kind") or "") == "vision_final_descent":
        result["status"] = "both_final_holding_points_valid"
        result["final_descent_ready"] = validate_final_descent_ready(
            memory,
            target=str(spec["target"]),
            current_positions=current_positions,
            params_in=params_in,
            tolerance_um=tolerance_um,
        )
        return result
    if capture_id not in OFFSET_SPECS:
        validate_full_pose_matches_capture(
            current_positions,
            record,
            tolerance_um=tolerance_um,
            context=f"transition {transition_id}",
        )
        return result

    acceptance = require_offset_correction_accepted(memory, capture_id)
    result["offset_acceptance_pose_check"] = validate_pose_matches_offset_acceptance(
        current_positions,
        record,
        acceptance,
        tolerance_um=tolerance_um,
        context=f"transition {transition_id}",
    )
    result["status"] = "current_reviewed_source_capture_and_offset_acceptance_valid"
    # validate_side_insertion_clearance() (source/detector/trench-floor X clearance for
    # 2.1_to_2.2/4.1_to_4.2) is intentionally not called here. Its detector-position
    # constant (DEFAULT_LAYOUT_TAPER_MACHINE_X_UM) was never calibrated against this
    # machine's real per-tower coordinate frame (tower_1 and tower_2 have very
    # different absolute X ranges, so one shared literal can't be right for both) and
    # isn't important at this early stage. Re-enable only after that constant is
    # replaced with a real, tower-specific measured detector position.
    return result


def validate_final_descent_ready(
    memory: JsonDict,
    *,
    target: str,
    current_positions: JsonDict,
    params_in: JsonDict,
    tolerance_um: float,
) -> JsonDict:
    """Require both balls to be at known X.5.1 hold states before final Y descent."""

    if target not in FINAL_DESCENT_TRANSITION_BY_TARGET:
        raise ValueError(f"unsupported final-descent target {target!r}")
    checks: JsonDict = {}
    for check_target in ("ball_1", "ball_2"):
        capture_id = FINE_TOP_CAPTURE_BY_TARGET[check_target]
        record = recorded_capture(memory, capture_id)
        acceptance = require_offset_correction_accepted(memory, capture_id)
        tower = TARGET_TOWER[check_target]
        tracking_y_um = tracked_current_y_um(memory, check_target)
        final_transition_id = FINAL_DESCENT_TRANSITION_BY_TARGET[check_target]
        final_transition = as_dict(as_dict(memory.get("transition_records")).get(final_transition_id))
        already_final = str(final_transition.get("status") or "") == "complete"
        if check_target == target or not already_final:
            pose_check = validate_stage_pose_matches_offset_acceptance(
                current_positions,
                record,
                acceptance,
                stage_name=tower,
                axes=("machine_x_um", "machine_y_um", "machine_z_um"),
                tolerance_um=tolerance_um,
                context=f"final descent {target} holding check for {check_target}",
            )
        else:
            pose_check = {
                "status": "already_final_descent_complete",
                "transition_id": final_transition_id,
            }
        checks[check_target] = {
            "capture_id": capture_id,
            "capture_revision": int(record.get("revision") or 0),
            "offset_acceptance_status": acceptance["status"],
            "tower": tower,
            "current_tracked_y_um": tracking_y_um,
            "pose_check": pose_check,
        }
    return {
        "required": True,
        "target": target,
        "status": "both_fine_holding_points_ready_for_final_descent",
        "checks": checks,
    }


def standard_transition_delta_positions(from_position: JsonDict, to_position: JsonDict) -> JsonDict:
    from_targets = position_target_axes(from_position)
    to_targets = position_target_axes(to_position)
    result: JsonDict = {}
    for stage_name, raw_to_axes in to_targets.items():
        axes: JsonDict = {}
        from_axes = as_dict(from_targets.get(stage_name))
        for axis, raw_to in as_dict(raw_to_axes).items():
            raw_from = from_axes.get(axis)
            if raw_from is not None:
                axes[axis] = finite_float(raw_to, f"{to_position.get('id')}.{stage_name}.{axis}") - finite_float(
                    raw_from,
                    f"{from_position.get('id')}.{stage_name}.{axis}",
                )
        if axes:
            result[stage_name] = axes
    return result


def flat_move_response(
    action: str,
    status: str,
    moves: list[PlannedMove],
    *,
    extra: JsonDict | None = None,
) -> JsonDict:
    response: JsonDict = {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": action,
        "status": status,
        "move_count": len(moves),
        "planned_moves": [
            {
                "index": index,
                "stage": move.stage,
                "target_um": move.target_um,
                "distance_um": move.target_um,
                "delta_um": move.delta_um,
                "move_mode": "Absolute",
                "phase": move.phase,
                "confirm_text": confirm_text_for_move(action, move, index),
            }
            for index, move in enumerate(moves, start=1)
        ],
    }
    for index in range(1, FLAT_MOVE_FIELD_COUNT + 1):
        if index <= len(moves):
            move = moves[index - 1]
            response[f"stage{index}"] = move.stage
            response[f"target{index}_um"] = move.target_um
            response[f"distance{index}_um"] = move.target_um
            response[f"delta{index}_um"] = move.delta_um
            response[f"move_mode{index}"] = "Absolute"
            response[f"confirm_text{index}"] = confirm_text_for_move(action, move, index)
        else:
            response[f"stage{index}"] = ""
            response[f"target{index}_um"] = 0.0
            response[f"distance{index}_um"] = 0.0
            response[f"delta{index}_um"] = 0.0
            response[f"move_mode{index}"] = "Absolute"
            response[f"confirm_text{index}"] = ""
    if extra:
        response.update(deepcopy_json(extra))
    return response


def no_move_response(action: str, status: str, *, extra: JsonDict | None = None) -> JsonDict:
    return flat_move_response(action, status, [], extra=extra)


def confirm_text_for_move(action: str, move: PlannedMove, index: int) -> str:
    if action == "offset_correction_move":
        label = "reviewed vision offset"
    elif action == "saved_entry_reference_move":
        label = "saved entry reference"
    else:
        label = "transition"
    return (
        f"V10 {label} move {index}: confirm {move.stage} absolute target "
        f"{move.target_um:.6g} um (delta {move.delta_um:.6g} um)."
    )


def offset_move_sort_key(move: PlannedMove) -> tuple[int, str]:
    stage_name, axis = AXIS_FOR_STAGE[move.stage]
    if axis == "machine_y_um" and move.delta_um > 0.0:
        return (0, move.stage)
    if axis == "machine_z_um":
        return (1, move.stage)
    if axis == "machine_x_um":
        return (2, move.stage)
    if axis == "machine_y_um":
        return (3, move.stage)
    return (4, f"{stage_name}.{move.stage}")


def transition_move_sort_key(move: PlannedMove) -> tuple[int, str]:
    stage_name, axis = AXIS_FOR_STAGE[move.stage]
    if stage_name.startswith("tower") and axis == "machine_y_um" and move.delta_um > 0.0:
        return (0, move.stage)
    if stage_name == "camera" and axis in {"machine_x_um", "machine_z_um"}:
        return (10, move.stage)
    if stage_name == "zoom":
        return (20, move.stage)
    if stage_name == "camera" and axis == "machine_y_um":
        return (30, move.stage)
    if stage_name.startswith("tower") and axis == "machine_z_um":
        return (40, move.stage)
    if stage_name.startswith("tower") and axis == "machine_x_um":
        return (41, move.stage)
    if stage_name.startswith("tower") and axis == "machine_y_um":
        return (50, move.stage)
    return (99, move.stage)


def capture_pose_pair(params_in: JsonDict) -> tuple[JsonDict, JsonDict]:
    common = as_dict(params_in.get("machine_positions_um"))
    before_raw = as_dict(params_in.get("machine_positions_before_grab_um"))
    after_raw = as_dict(params_in.get("machine_positions_after_grab_um"))
    before = normalize_machine_positions(before_raw or common or machine_positions_from_flat_params(params_in, "before_"))
    after = normalize_machine_positions(after_raw or common or machine_positions_from_flat_params(params_in, "after_"))
    if not before:
        before = required_machine_positions_payload(params_in)
    if not after:
        after = deepcopy_json(before)
    require_complete_machine_pose(before, "machine_positions_before_grab_um")
    require_complete_machine_pose(after, "machine_positions_after_grab_um")
    return before, after


def validate_capture_stability(before: JsonDict, after: JsonDict, *, tolerance_um: float) -> JsonDict:
    deltas: JsonDict = {}
    maximum = 0.0
    for stage_name, axis in STAGE_FOR_AXIS:
        delta = axis_value(after, stage_name, axis) - axis_value(before, stage_name, axis)
        deltas.setdefault(stage_name, {})[axis] = delta
        maximum = max(maximum, abs(delta))
    if maximum > tolerance_um:
        raise ValueError(
            f"capture rejected: stage motion during grab reached {maximum:.6g} um, "
            f"above stability tolerance {tolerance_um:.6g} um"
        )
    return {
        "stable": True,
        "tolerance_um": tolerance_um,
        "max_abs_delta_um": maximum,
        "axis_deltas_um": deltas,
    }


def validate_current_pose_matches_capture(
    current: JsonDict,
    record: JsonDict,
    *,
    tower: str,
    tolerance_um: float,
) -> None:
    capture_pose = as_dict(record.get("machine_positions_um"))
    if not capture_pose:
        raise ValueError(
            "reviewed capture is missing its exact machine_positions_um; "
            "take a fresh stable reviewed image before correction"
        )
    capture_pose = normalize_machine_positions(capture_pose)
    checked = [
        ("camera", "machine_x_um"),
        ("camera", "machine_z_um"),
        ("zoom", "zoom_um"),
        (tower, "machine_x_um"),
        (tower, "machine_y_um"),
        (tower, "machine_z_um"),
    ]
    stale = []
    for stage_name, axis in checked:
        delta = axis_value(current, stage_name, axis) - axis_value(capture_pose, stage_name, axis)
        if abs(delta) > tolerance_um:
            stale.append(f"{stage_name}.{axis} changed by {delta:.6g} um")
    if stale:
        raise ValueError(
            "capture pose is stale; take a fresh reviewed image before correction: " + "; ".join(stale)
        )


def validate_full_pose_matches_capture(
    current: JsonDict,
    record: JsonDict,
    *,
    tolerance_um: float,
    context: str,
) -> None:
    capture_pose = as_dict(record.get("machine_positions_um"))
    if not capture_pose:
        raise ValueError(
            f"{context} source capture is missing its exact machine_positions_um; "
            "take a fresh stable reviewed image"
        )
    capture_pose = normalize_machine_positions(capture_pose)
    require_complete_machine_pose(capture_pose, f"{context} source capture machine_positions_um")
    stale = []
    for stage_name, axis in STAGE_FOR_AXIS:
        delta = axis_value(current, stage_name, axis) - axis_value(capture_pose, stage_name, axis)
        if abs(delta) > tolerance_um:
            stale.append(f"{stage_name}.{axis} changed by {delta:.6g} um")
    if stale:
        raise ValueError(
            f"{context} source capture pose is stale; re-record it before anchoring: "
            + "; ".join(stale)
        )


def offset_acceptance_reference_pose(record: JsonDict, acceptance: JsonDict, context: str) -> tuple[JsonDict, str]:
    post_move_pose = normalize_machine_positions(as_dict(acceptance.get("post_move_positions_um")))
    if post_move_pose:
        require_complete_machine_pose(post_move_pose, f"{context} accepted post-correction positions")
        return post_move_pose, "accepted_post_correction_pose"
    capture_pose = normalize_machine_positions(as_dict(record.get("machine_positions_um")))
    if not capture_pose:
        raise ValueError(
            f"{context} accepted offset correction has no post-move pose and the source capture "
            "is missing machine_positions_um"
        )
    require_complete_machine_pose(capture_pose, f"{context} accepted no-move capture positions")
    return capture_pose, "accepted_no_move_capture_pose"


def validate_pose_matches_offset_acceptance(
    current: JsonDict,
    record: JsonDict,
    acceptance: JsonDict,
    *,
    tolerance_um: float,
    context: str,
) -> JsonDict:
    reference_pose, source = offset_acceptance_reference_pose(record, acceptance, context)
    current_pose = normalize_machine_positions(current)
    require_complete_machine_pose(current_pose, f"{context} current positions")
    stale = []
    deltas: JsonDict = {}
    for stage_name, axis in STAGE_FOR_AXIS:
        delta = axis_value(current_pose, stage_name, axis) - axis_value(reference_pose, stage_name, axis)
        deltas.setdefault(stage_name, {})[axis] = delta
        if abs(delta) > tolerance_um:
            stale.append(f"{stage_name}.{axis} changed by {delta:.6g} um")
    if stale:
        raise ValueError(
            f"{context} one-pass correction pose is stale; restore the accepted post-correction pose "
            "or rerun capture plus offset correction: " + "; ".join(stale)
        )
    return {
        "status": "current_pose_matches_accepted_offset_reference",
        "reference_source": source,
        "tolerance_um": tolerance_um,
        "axis_deltas_um": deltas,
    }


def validate_stage_pose_matches_capture(
    current: JsonDict,
    record: JsonDict,
    *,
    stage_name: str,
    axes: tuple[str, ...],
    tolerance_um: float,
    context: str,
) -> JsonDict:
    capture_pose = as_dict(record.get("machine_positions_um"))
    if not capture_pose:
        raise ValueError(
            f"{context} source capture is missing its exact machine_positions_um; "
            "take a fresh stable reviewed image"
        )
    current_pose = normalize_machine_positions(current)
    capture_pose = normalize_machine_positions(capture_pose)
    stale = []
    deltas: JsonDict = {}
    for axis in axes:
        canonical = canonical_axis(axis)
        delta = axis_value(current_pose, stage_name, canonical) - axis_value(capture_pose, stage_name, canonical)
        deltas[canonical] = delta
        if abs(delta) > tolerance_um:
            stale.append(f"{stage_name}.{canonical} changed by {delta:.6g} um")
    if stale:
        raise ValueError(
            f"{context} holding pose is stale; restore the recorded X.5.1 hold or re-run that ball workflow: "
            + "; ".join(stale)
        )
    return {
        "status": "current_stage_matches_recorded_hold_pose",
        "stage_name": stage_name,
        "checked_axes": list(axes),
        "tolerance_um": tolerance_um,
        "axis_deltas_um": deltas,
    }


def validate_stage_pose_matches_offset_acceptance(
    current: JsonDict,
    record: JsonDict,
    acceptance: JsonDict,
    *,
    stage_name: str,
    axes: tuple[str, ...],
    tolerance_um: float,
    context: str,
) -> JsonDict:
    reference_pose, source = offset_acceptance_reference_pose(record, acceptance, context)
    current_pose = normalize_machine_positions(current)
    stale = []
    deltas: JsonDict = {}
    for axis in axes:
        canonical = canonical_axis(axis)
        delta = axis_value(current_pose, stage_name, canonical) - axis_value(reference_pose, stage_name, canonical)
        deltas[canonical] = delta
        if abs(delta) > tolerance_um:
            stale.append(f"{stage_name}.{canonical} changed by {delta:.6g} um")
    if stale:
        raise ValueError(
            f"{context} holding pose is stale; restore the accepted one-pass correction hold or rerun "
            "that ball workflow: " + "; ".join(stale)
        )
    return {
        "status": "current_stage_matches_accepted_offset_reference",
        "reference_source": source,
        "stage_name": stage_name,
        "checked_axes": list(axes),
        "tolerance_um": tolerance_um,
        "axis_deltas_um": deltas,
    }


def assert_matching_top_calibration_context(
    reference_record: JsonDict,
    ball_record: JsonDict,
    *,
    zoom_tolerance_um: float,
) -> None:
    reference_view = str(reference_record.get("view") or "")
    ball_view = str(ball_record.get("view") or "")
    if reference_view != "fine_top_xz" or ball_view != "fine_top_xz":
        raise ValueError(
            f"top calibration context mismatch: expected fine_top_xz, got {reference_view!r} and {ball_view!r}"
        )
    reference_pose = normalize_machine_positions(as_dict(reference_record.get("machine_positions_um")))
    ball_pose = normalize_machine_positions(as_dict(ball_record.get("machine_positions_um")))
    zoom_delta = zoom_value(ball_pose) - zoom_value(reference_pose)
    if abs(zoom_delta) > zoom_tolerance_um:
        raise ValueError(
            f"top calibration zoom mismatch {zoom_delta:.6g} um exceeds tolerance "
            f"{zoom_tolerance_um:.6g} um; pixel scale cannot be transferred"
        )
    reference_dimensions = as_dict(reference_record.get("image_dimensions_px"))
    ball_dimensions = as_dict(ball_record.get("image_dimensions_px"))
    for key in ("image_width_px", "image_height_px"):
        reference_value = reference_dimensions.get(key)
        ball_value = ball_dimensions.get(key)
        if reference_value is None or ball_value is None:
            raise ValueError(
                f"top calibration context is missing {key}; take fresh reviewed reference and ball captures"
            )
        if int(reference_value) != int(ball_value):
            raise ValueError(
                f"top calibration image-size mismatch for {key}: "
                f"{reference_value} vs {ball_value}"
            )


def invalidate_dependent_plans(memory: JsonDict, capture_id: str, revision: int) -> list[str]:
    """Invalidate plans/offset acceptance/transitions downstream of a re-recorded capture.

    Scoped to the re-recorded capture's own target: ball_1 and ball_2 can each
    complete independently, so re-reviewing an early ball_1 capture must never
    invalidate ball_2's already-accepted, unrelated state (WORKFLOW_CAPTURE_IDS
    is a single flat tuple with every ball_1 id before every ball_2 id, so an
    unscoped "index >= this one" comparison would otherwise treat all of
    ball_2 as downstream of any ball_1 capture).
    """

    capture_index = WORKFLOW_CAPTURE_IDS.index(capture_id)
    target = str(as_dict(CAPTURE_SPECS.get(capture_id)).get("target") or "")
    dependent_capture_ids = {
        candidate_id
        for candidate_id in WORKFLOW_CAPTURE_IDS[capture_index:]
        if candidate_id in OFFSET_SPECS
        and str(as_dict(CAPTURE_SPECS.get(candidate_id)).get("target") or "") == target
    }
    invalidated: list[str] = []
    plans = as_dict(memory.get("correction_plans"))
    for plan_id, raw_plan in plans.items():
        plan = as_dict(raw_plan)
        if str(plan.get("capture_id") or "") in dependent_capture_ids and plan.get("status") == "active":
            plan["status"] = "invalidated"
            plan["invalidated_by_capture_id"] = capture_id
            plan["invalidated_by_revision"] = revision
            plan["invalidated_at_utc"] = utc_now_text()
            plans[plan_id] = plan
            invalidated.append(plan_id)
    memory["correction_plans"] = plans

    offset_state_by_capture = as_dict(memory.get("convergence"))
    downstream_offset_state_ids = dependent_capture_ids - {capture_id}
    for candidate_id in downstream_offset_state_ids:
        state = as_dict(offset_state_by_capture.get(candidate_id))
        if not state:
            continue
        state["status"] = "invalidated"
        state["invalidated_by_capture_id"] = capture_id
        state["invalidated_by_revision"] = revision
        state["invalidated_at_utc"] = utc_now_text()
        offset_state_by_capture[candidate_id] = state
        invalidated.append(f"offset_acceptance:{candidate_id}")
    memory["convergence"] = offset_state_by_capture

    invalidated.extend(
        clear_downstream_transition_records(
            memory,
            capture_index=capture_index,
            target=target,
        )
    )
    if memory.pop("final_verification", None) is not None:
        invalidated.append("final_verification")
    if invalidated:
        history = memory.get("invalidation_history")
        if not isinstance(history, list):
            history = []
        history.append(
            {
                "capture_id": capture_id,
                "capture_revision": revision,
                "invalidated_plan_ids": sorted(set(invalidated)),
                "timestamp_utc": utc_now_text(),
            }
        )
        memory["invalidation_history"] = history
    return sorted(set(invalidated))


def clear_downstream_transition_records(
    memory: JsonDict,
    *,
    capture_index: int,
    target: str,
) -> list[str]:
    records = as_dict(memory.get("transition_records"))
    position_capture_indices = {
        str(spec["position_id"]): index
        for index, spec in enumerate(CAPTURE_SPECS.values())
    }
    removed = [
        transition_id
        for transition_id, record in records.items()
        if str(as_dict(TRANSITION_SPECS.get(transition_id)).get("target") or "") == target
        and position_capture_indices.get(
            str(
                as_dict(record).get("from_position_id")
                or as_dict(TRANSITION_SPECS.get(transition_id)).get("from_position_id")
                or ""
            ),
            len(WORKFLOW_CAPTURE_IDS),
        )
        >= capture_index
    ]
    for transition_id in removed:
        records.pop(transition_id, None)
    memory["transition_records"] = records
    return [f"transition:{transition_id}" for transition_id in removed]


def clear_transition_record(memory: JsonDict | None, transition_id: str) -> None:
    if memory is None:
        return
    records = as_dict(memory.get("transition_records"))
    records.pop(transition_id, None)
    memory["transition_records"] = records
    memory["updated_at_utc"] = utc_now_text()


def load_transition_memory_if_available(params_in: JsonDict) -> JsonDict | None:
    if isinstance(params_in.get("memory"), dict) or params_in.get("memory_path"):
        return load_or_initialize_memory(params_in)
    return None


def write_transition_memory_if_requested(memory: JsonDict | None, params_in: JsonDict) -> None:
    if memory is not None:
        persist_memory(memory, params_in)


def persist_memory(memory: JsonDict, params_in: JsonDict) -> None:
    memory["schema_version"] = SCHEMA_VERSION
    memory["updated_at_utc"] = utc_now_text()
    write_json_if_requested(memory, params_in.get("memory_output_path") or params_in.get("memory_path"))


def standard_session_for_capture(capture_id: str, memory: JsonDict, params_in: JsonDict) -> JsonDict:
    inline = as_dict(memory.get("standard_baselines")).get(capture_id)
    if isinstance(inline, dict) and inline:
        return deepcopy_json(inline)
    baseline_dir = Path(
        str(
            params_in.get("standard_baseline_dir")
            or memory.get("standard_baseline_dir")
            or DEFAULT_STANDARD_BASELINE_DIR
        )
    )
    if not baseline_dir.is_absolute():
        baseline_dir = Path.cwd() / baseline_dir
    path = baseline_dir / f"{capture_id}.json"
    if not path.is_file():
        raise FileNotFoundError(f"standard baseline for {capture_id} was not found at {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def recorded_capture(memory: JsonDict, capture_id: str) -> JsonDict:
    record = as_dict(as_dict(memory.get("capture_records")).get(capture_id))
    if not record or not as_dict(record.get("session")):
        raise ValueError(f"v10 memory does not contain a reviewed capture record for {capture_id}")
    return record


def recorded_session(memory: JsonDict, capture_id: str) -> JsonDict:
    return as_dict(recorded_capture(memory, capture_id).get("session"))


def validate_reviewed_capture_session(capture_id: str, session: JsonDict, params_in: JsonDict) -> None:
    if not reviewed_session_has_selected_shapes(session):
        raise ValueError(f"operator review for {capture_id} saved no selected shapes")
    spec = CAPTURE_SPECS[capture_id]
    if spec["result_use"] == "laser_reference_registration":
        selected_rectangle_feature(session, DEFAULT_LASER_RECTANGLE_SHORT_EDGE_UM)
        return
    result_use = str(spec["result_use"])
    role_context = BALL_ROLE_CONTEXT_BY_RESULT_USE[result_use]
    reviewed_circle = selected_circle_feature(
        session,
        f"{capture_id} reviewed ball",
        target=str(spec["target"]),
        role_context=role_context,
    )
    if result_use == "coarse_offset_correction":
        dimensions = as_dict(session.get("image_dimensions_px"))
        image_height_px = dimensions.get("image_height_px")
        if image_height_px is not None:
            direct_view_max_y = (
                positive_float(image_height_px, "image_dimensions_px.image_height_px")
                * DEFAULT_DIRECT_TOP_VIEW_MAX_Y_FRACTION
            )
            if reviewed_circle.center_px["y"] >= direct_view_max_y:
                raise ValueError(
                    f"{capture_id} coarse top ball is in the lower mirror region; "
                    "select the upper direct-view ball"
                )
        selected_rectangle_feature(session, DEFAULT_LASER_RECTANGLE_SHORT_EDGE_UM)
        chip_reference_line_for_session(session)
        top_trench_side_lines_for_session(session)
        selected_circle_feature(
            session,
            f"{capture_id} reviewed side ball",
            target=str(spec["target"]),
            role_context="side_ball",
        )
        reviewed_trench_geometry(session, params_in=params_in, capture_id=capture_id)
    if result_use in SIDE_MIRROR_RESULT_USES:
        reviewed_trench_geometry(session, params_in=params_in, capture_id=capture_id)


def review_was_cancelled(session: JsonDict) -> bool:
    if not session:
        return True
    if session.get("ok") is False:
        return True
    return str(session.get("action") or "").strip() in {
        "cancel",
        "vision_lab_cancelled",
        "closed_without_save",
    }


def review_requests_coarse_skip(session: JsonDict) -> bool:
    if session.get("ok") is not True:
        return False
    return (
        session.get("skip_assume_aligned") is True
        and str(session.get("action") or "").strip() == COARSE_SKIP_ACTION
    )


def review_requests_retake(session: JsonDict) -> bool:
    if session.get("ok") is not True:
        return False
    return str(session.get("action") or "").strip() == "vision_lab_retake_requested"


def review_session_is_testing_bypass(session: JsonDict) -> bool:
    containers = (
        session,
        as_dict(session.get("review_evidence")),
        as_dict(session.get("metadata")),
    )
    for container in containers:
        raw_flag = container.get("testing_bypass")
        if raw_flag is True or str(raw_flag or "").strip().lower() in {
            "1",
            "true",
            "testing_bypass",
            "test bypass",
        }:
            return True
        for key in ("action", "review_mode", "review_source", "evidence", "status"):
            value = str(container.get(key) or "").strip().lower().replace("-", "_")
            if "testing_bypass" in value or "test bypass" in value:
                return True
    return False


def open_v10_vision_review_ui(
    image_path: str,
    *,
    capture_id: str,
    initial_session: JsonDict,
    roi_output_path: Any = None,
    result_output_path: Any = None,
) -> JsonDict:
    """Run the review GUI in its own subprocess with its own main thread.

    TestMaster's TMPython bridge calls this from a background worker thread.
    Tkinter's mainloop() is unreliable off the main thread on Windows and can
    leave the review window blank and "Not Responding" with no exception
    raised. Running it in a dedicated subprocess (launched with
    sys.executable, so the interpreter is never ambiguous) sidesteps that.
    Confirmed on the cleanroom machine on 2026-07-23; see COMMON_MISTAKES.md.
    """
    runner_script = Path(__file__).resolve().parents[1] / "_vision_review_subprocess_runner.py"
    python_env_dir = Path(__file__).resolve().parents[1]

    args_payload = {
        "image_path": image_path,
        "capture_id": capture_id,
        "initial_session": initial_session,
        "roi_output_path": str(roi_output_path) if roi_output_path else None,
        "result_output_path": str(result_output_path) if result_output_path else None,
    }

    with tempfile.TemporaryDirectory() as tmp_dir:
        args_path = Path(tmp_dir) / "args.json"
        out_path = Path(tmp_dir) / "out.json"
        args_path.write_text(json.dumps(args_payload), encoding="utf-8")

        proc = subprocess.run(
            [sys.executable, str(runner_script), str(args_path), str(out_path)],
            cwd=str(python_env_dir),
            capture_output=True,
            text=True,
        )

        if not out_path.exists():
            raise RuntimeError(
                "vision review subprocess produced no result "
                f"(exit code {proc.returncode}); stderr: {proc.stderr[-4000:]}"
            )
        payload = json.loads(out_path.read_text(encoding="utf-8"))

    if not payload.get("ok"):
        raise RuntimeError(
            f"vision review subprocess failed: {payload.get('error')}\n{payload.get('traceback', '')}"
        )
    return payload["result"]


def open_v10_save_position_image_ui(
    image_path: str,
    *,
    choices: list[JsonDict],
    machine_positions: JsonDict,
    camera_settings: JsonDict,
) -> JsonDict:
    """Run the save-position selection GUI in its own subprocess."""

    runner_script = Path(__file__).resolve().parents[1] / "_entry_save_position_subprocess_runner.py"
    python_env_dir = Path(__file__).resolve().parents[1]
    args_payload = {
        "image_path": image_path,
        "choices": choices,
        "machine_positions": machine_positions,
        "camera_settings": camera_settings,
    }

    with tempfile.TemporaryDirectory() as tmp_dir:
        args_path = Path(tmp_dir) / "args.json"
        out_path = Path(tmp_dir) / "out.json"
        args_path.write_text(json.dumps(args_payload), encoding="utf-8")

        proc = subprocess.run(
            [sys.executable, str(runner_script), str(args_path), str(out_path)],
            cwd=str(python_env_dir),
            capture_output=True,
            text=True,
        )

        if not out_path.exists():
            raise RuntimeError(
                "save-position subprocess produced no result "
                f"(exit code {proc.returncode}); stderr: {proc.stderr[-4000:]}"
            )
        payload = json.loads(out_path.read_text(encoding="utf-8"))

    if not payload.get("ok"):
        raise RuntimeError(
            f"save-position subprocess failed: {payload.get('error')}\n{payload.get('traceback', '')}"
        )
    return payload["result"]


def run_v10_save_position_image_selection_ui(
    image_path: str,
    *,
    choices: list[JsonDict],
    machine_positions: JsonDict,
    camera_settings: JsonDict,
) -> JsonDict:
    import tkinter as tk
    from tkinter import ttk

    root = tk.Tk()
    root.title("V10 Save Position Image")
    root.geometry("980x680")
    root.minsize(760, 520)

    selected_label = tk.StringVar(value="")
    result: JsonDict = {"cancelled": True}

    root.columnconfigure(0, weight=3)
    root.columnconfigure(1, weight=2)
    root.rowconfigure(0, weight=1)

    preview_frame = ttk.Frame(root, padding=8)
    preview_frame.grid(row=0, column=0, sticky="nsew")
    preview_frame.columnconfigure(0, weight=1)
    preview_frame.rowconfigure(0, weight=1)

    canvas = tk.Canvas(preview_frame, background="#111111", highlightthickness=0)
    canvas.grid(row=0, column=0, sticky="nsew")
    photo_ref: dict[str, Any] = {}

    try:
        from PIL import Image, ImageTk

        image = Image.open(image_path)
        image.thumbnail((620, 560), Image.LANCZOS)
        photo = ImageTk.PhotoImage(image)
        photo_ref["photo"] = photo
        canvas.create_image(10, 10, image=photo, anchor="nw")
        canvas.config(scrollregion=(0, 0, max(photo.width(), 620), max(photo.height(), 560)))
    except Exception as exc:
        canvas.create_text(
            20,
            20,
            text=f"Image preview unavailable\n{image_path}\n{type(exc).__name__}: {exc}",
            anchor="nw",
            fill="#ffffff",
            font=("Segoe UI", 10),
        )

    panel = ttk.Frame(root, padding=10)
    panel.grid(row=0, column=1, sticky="nsew")
    panel.columnconfigure(0, weight=1)
    panel.rowconfigure(2, weight=1)

    ttk.Label(panel, text="Position label").grid(row=0, column=0, sticky="w")
    labels = [str(choice["save_label"]) for choice in choices]
    display_by_label = {str(choice["save_label"]): str(choice.get("display_label") or choice["save_label"]) for choice in choices}
    combo = ttk.Combobox(panel, values=labels, textvariable=selected_label, state="readonly")
    combo.grid(row=1, column=0, sticky="ew", pady=(4, 10))

    details = tk.Text(panel, height=24, wrap="none")
    details.grid(row=2, column=0, sticky="nsew")
    details.insert("end", "Coordinates\n")
    details.insert("end", flattened_values_text(machine_positions))
    details.insert("end", "\nCamera and light\n")
    details.insert("end", flattened_values_text(camera_settings))
    details.configure(state="disabled")

    selected_display = ttk.Label(panel, text="", wraplength=340)
    selected_display.grid(row=3, column=0, sticky="ew", pady=(8, 8))

    button_row = ttk.Frame(panel)
    button_row.grid(row=4, column=0, sticky="e")
    save_button = ttk.Button(button_row, text="Save", state="disabled")
    cancel_button = ttk.Button(button_row, text="Cancel")
    save_button.grid(row=0, column=0, padx=(0, 6))
    cancel_button.grid(row=0, column=1)

    def on_select(_event: Any = None) -> None:
        value = selected_label.get()
        selected_display.configure(text=display_by_label.get(value, ""))
        save_button.configure(state="normal" if value else "disabled")

    def on_save() -> None:
        value = selected_label.get().strip()
        if not value:
            return
        result.clear()
        result.update({"cancelled": False, "selected_save_label": value})
        root.destroy()

    def on_cancel() -> None:
        result.clear()
        result.update({"cancelled": True})
        root.destroy()

    combo.bind("<<ComboboxSelected>>", on_select)
    save_button.configure(command=on_save)
    cancel_button.configure(command=on_cancel)
    root.protocol("WM_DELETE_WINDOW", on_cancel)
    root.mainloop()
    return result


def flattened_values_text(payload: JsonDict, *, prefix: str = "") -> str:
    lines: list[str] = []
    for key in sorted(payload):
        value = payload[key]
        label = f"{prefix}{key}"
        if isinstance(value, dict):
            lines.append(flattened_values_text(value, prefix=f"{label}."))
        else:
            lines.append(f"{label}: {value}")
    return "\n".join(line for line in lines if line) + ("\n" if lines else "")


def selected_items(session: JsonDict) -> Iterable[JsonDict]:
    selected = as_dict(session.get("selected_recognition"))
    for key in sorted(selected):
        values = selected.get(key)
        if isinstance(values, list):
            for value in values:
                item = as_dict(value)
                if normalized_role(item) != "ignore":
                    yield item


def normalized_role(item: JsonDict) -> str:
    for key in ("feature_role", "semantic_role", "role", "target_role"):
        value = str(item.get(key) or "").strip()
        if value:
            return value.lower().replace("-", "_").replace(" ", "_")
    return ""


def line_payload(line: ReviewedLine) -> JsonDict:
    return {
        "role": line.role,
        "image_x1_px": line.image_x1_px,
        "image_y1_px": line.image_y1_px,
        "image_x2_px": line.image_x2_px,
        "image_y2_px": line.image_y2_px,
        "image_y_px": line.image_y_px,
        "source": line.source,
    }


def image_point(point: JsonDict) -> JsonDict:
    return {
        "image_x_px": finite_float(point.get("x"), "point.x"),
        "image_y_px": finite_float(point.get("y"), "point.y"),
    }


def ball_um_per_pixel(radius_px: float | None) -> float:
    if radius_px is None:
        raise ValueError("selected ball circle must include radius for same-view gross scaling")
    return DEFAULT_BALL_DIAMETER_UM / (2.0 * positive_float(radius_px, "ball.radius_px"))


def scale_source_for_capture(capture_id: str) -> JsonDict:
    use = CAPTURE_SPECS[capture_id]["result_use"]
    if use == "coarse_offset_correction":
        return {"kind": "ball_diameter", "known_distance_um": DEFAULT_BALL_DIAMETER_UM}
    if use == "laser_reference_registration":
        return {
            "kind": "laser_rectangle_short_edge",
            "known_distance_um": DEFAULT_LASER_RECTANGLE_SHORT_EDGE_UM,
        }
    if use == "top_fine_offset_correction":
        return {"kind": "paired_laser_reference_capture", "valid_only_same_view_and_zoom": True}
    return {
        "kind": "trench_top_to_floor",
        "known_distance_um": DEFAULT_TRENCH_HEIGHT_UM,
        "mirror_flip_y": True,
    }


def capture_settings_payload(params_in: JsonDict, pose: JsonDict) -> JsonDict:
    return camera_settings_payload_from_params(params_in, pose)


def camera_settings_payload_from_params(params_in: JsonDict, pose: JsonDict | None = None) -> JsonDict:
    settings = as_dict(params_in.get("camera_settings"))
    result: JsonDict = {}
    if pose:
        result["zoom_um"] = zoom_value(pose)
    if settings.get("source"):
        result["source"] = str(settings["source"])
    aliases = {
        "exposure": ("exposure", "exposure_ms", "camera_exposure"),
        "Illu_Coax": ("Illu_Coax", "illu_coax"),
        "Illu_1": ("Illu_1", "illu_1"),
        "Illu_2": ("Illu_2", "illu_2"),
    }
    for output_name, keys in aliases.items():
        raw = next(
            (
                settings.get(key, params_in.get(key))
                for key in keys
                if settings.get(key, params_in.get(key)) is not None
            ),
            None,
        )
        if isinstance(raw, dict):
            raw = raw.get("value")
        if raw is not None:
            result[output_name] = finite_float(raw, f"camera_settings.{output_name}")
    return result


def lighting_settings_from_camera_settings(camera_settings: JsonDict) -> JsonDict:
    return {
        key: camera_settings[key]
        for key in ("Illu_Coax", "Illu_1", "Illu_2")
        if camera_settings.get(key) is not None
    }


def capture_record_evidence_metadata(record: JsonDict) -> JsonDict:
    camera_settings = as_dict(record.get("camera_settings"))
    return {
        "schema_version": SCHEMA_VERSION,
        "record_type": "v10_capture",
        "capture_id": record.get("capture_id"),
        "position_id": record.get("position_id"),
        "target": record.get("target"),
        "view": record.get("view"),
        "result_use": record.get("result_use"),
        "revision": record.get("revision"),
        "review_status": record.get("review_status"),
        "recorded_at_utc": record.get("recorded_at_utc"),
        "source_image_path": record.get("image_path"),
        "image_dimensions_px": deepcopy_json(record.get("image_dimensions_px")),
        "coordinates_um": {
            "before_grab": deepcopy_json(record.get("machine_positions_before_grab_um")),
            "after_grab": deepcopy_json(record.get("machine_positions_after_grab_um")),
            "recorded": deepcopy_json(record.get("machine_positions_um")),
        },
        "capture_stability": deepcopy_json(record.get("capture_stability")),
        "camera_settings": deepcopy_json(camera_settings),
        "lighting_settings": lighting_settings_from_camera_settings(camera_settings),
        "review_session": deepcopy_json(record.get("session")),
        "operator_assumption": deepcopy_json(record.get("operator_assumption")),
    }


def image_dimensions_payload(image_path: str, session: JsonDict) -> JsonDict:
    dimensions = as_dict(session.get("image_dimensions_px"))
    width = dimensions.get("image_width_px") or session.get("image_width_px")
    height = dimensions.get("image_height_px") or session.get("image_height_px")
    if width is not None and height is not None:
        return {"image_width_px": int(width), "image_height_px": int(height)}
    path = Path(image_path)
    if path.is_file():
        try:
            from PIL import Image

            with Image.open(path) as image:
                width_value, height_value = image.size
            return {"image_width_px": int(width_value), "image_height_px": int(height_value)}
        except Exception:
            pass
    return {"image_width_px": None, "image_height_px": None}


def required_machine_positions_payload(params_in: JsonDict) -> JsonDict:
    raw = as_dict(params_in.get("machine_positions_um"))
    if not raw:
        raw = machine_positions_from_flat_params(params_in)
    normalized = normalize_machine_positions(raw)
    if not normalized:
        raise ValueError("machine_positions_um or flat machine-position fields are required")
    require_complete_machine_pose(normalized, "machine_positions_um")
    return normalized


def normalize_machine_positions(raw_positions: JsonDict) -> JsonDict:
    if not raw_positions:
        return {}
    result: JsonDict = {}
    for stage_name in ("camera", "tower_1", "tower_2"):
        raw_axes = as_dict(raw_positions.get(stage_name))
        axes: JsonDict = {}
        for raw_axis, value in raw_axes.items():
            if value is None:
                continue
            axis = canonical_axis(raw_axis)
            axes[axis] = finite_float(value, f"machine_positions_um.{stage_name}.{raw_axis}")
        if axes:
            result[stage_name] = axes
    raw_zoom = as_dict(raw_positions.get("zoom"))
    if raw_zoom:
        value = raw_zoom.get("zoom_um", raw_zoom.get("value"))
        if value is not None:
            result["zoom"] = {"zoom_um": finite_float(value, "machine_positions_um.zoom.zoom_um")}
    elif raw_positions.get("zoom_um") is not None:
        result["zoom"] = {"zoom_um": finite_float(raw_positions["zoom_um"], "machine_positions_um.zoom_um")}
    return result


def machine_positions_from_flat_params(params_in: JsonDict, prefix: str = "") -> JsonDict:
    result: JsonDict = {}
    for stage_name in ("camera", "tower_1", "tower_2"):
        axes: JsonDict = {}
        for short_axis, canonical in (("x", "machine_x_um"), ("y", "machine_y_um"), ("z", "machine_z_um")):
            keys = (
                f"{prefix}{stage_name}_{canonical}",
                f"{prefix}{stage_name}_{short_axis}_um",
                f"{prefix}{stage_name}.{canonical}",
                f"{prefix}{stage_name}.{short_axis}",
                f"{prefix}{stage_name}_{short_axis}",
            )
            for key in keys:
                if params_in.get(key) is not None:
                    axes[canonical] = finite_float(params_in[key], key)
                    break
        if axes:
            result[stage_name] = axes
    for key in (f"{prefix}zoom_um", f"{prefix}zoom_value"):
        if params_in.get(key) is not None:
            result["zoom"] = {"zoom_um": finite_float(params_in[key], key)}
            break
    return result


def require_complete_machine_pose(positions: JsonDict, label: str) -> None:
    missing = []
    for stage_name in ("camera", "tower_1", "tower_2"):
        for axis in MACHINE_AXES:
            if as_dict(positions.get(stage_name)).get(axis) is None:
                missing.append(f"{stage_name}.{axis}")
    if as_dict(positions.get("zoom")).get("zoom_um") is None:
        missing.append("zoom.zoom_um")
    if missing:
        raise ValueError(f"{label} is missing: {', '.join(missing)}")


def axis_value(machine_positions: JsonDict, stage_name: str, axis: str) -> float:
    canonical = canonical_stage_axis(stage_name, axis)
    value = as_dict(machine_positions.get(stage_name)).get(canonical)
    if value is None:
        raise ValueError(f"current machine position is missing {stage_name}.{canonical}")
    return finite_float(value, f"machine_positions_um.{stage_name}.{canonical}")


def zoom_value(machine_positions: JsonDict) -> float:
    return axis_value(machine_positions, "zoom", "zoom_um")


def canonical_axis(axis: str) -> str:
    value = AXIS_ALIASES.get(str(axis))
    if value is None:
        raise ValueError(f"unsupported machine axis alias {axis!r}")
    return value


def canonical_stage_axis(stage_name: str, axis: str) -> str:
    if stage_name == "zoom":
        if axis in {"zoom_um", "value"}:
            return "zoom_um"
        raise ValueError(f"unsupported zoom axis alias {axis!r}")
    return canonical_axis(axis)


def load_or_initialize_memory(params_in: JsonDict) -> JsonDict:
    try:
        return load_memory_from_params(params_in)
    except FileNotFoundError:
        return initialize_v10_memory(params_in)


def load_memory_from_params(params_in: JsonDict) -> JsonDict:
    raw_memory = params_in.get("memory")
    if isinstance(raw_memory, dict):
        memory = deepcopy_json(raw_memory)
    else:
        raw_path = params_in.get("memory_path")
        if not raw_path:
            raise ValueError("memory or memory_path is required")
        path = Path(str(raw_path))
        if not path.is_absolute():
            path = Path.cwd() / path
        memory = json.loads(path.read_text(encoding="utf-8"))
    memory = upgrade_legacy_memory(memory)
    require_memory(memory)
    return memory


def upgrade_legacy_memory(memory: JsonDict) -> JsonDict:
    version = int(memory.get("schema_version") or 0)
    if version == SCHEMA_VERSION:
        return memory
    if version != LEGACY_MEMORY_SCHEMA_VERSION or str(memory.get("action") or "") != MEMORY_ACTION:
        return memory
    upgraded = deepcopy_json(memory)
    upgraded["schema_version"] = SCHEMA_VERSION
    upgraded.setdefault("capture_history", {})
    upgraded.setdefault("correction_plans", {})
    upgraded.setdefault("correction_history", [])
    upgraded.setdefault("convergence", {})
    upgraded.setdefault("transition_records", {})
    upgraded.setdefault("invalidation_history", [])
    upgraded.setdefault("final_targets_um", deepcopy_json(FINAL_TARGETS_UM))
    upgraded.setdefault("final_center_spacing_um", FINAL_CENTER_SPACING_UM)
    for capture_id, raw_record in as_dict(upgraded.get("capture_records")).items():
        record = as_dict(raw_record)
        if as_dict(record.get("machine_positions_um")):
            record["machine_positions_um"] = normalize_machine_positions(as_dict(record["machine_positions_um"]))
        record.setdefault("revision", 1)
        record.setdefault("view", as_dict(CAPTURE_SPECS.get(capture_id)).get("view"))
    upgraded["status"] = "legacy v10 memory normalized to schema version 2"
    return upgraded


def load_standard_positions(params_in: JsonDict) -> dict[str, JsonDict]:
    if isinstance(params_in.get("standard_positions"), dict):
        payload = as_dict(params_in["standard_positions"])
    else:
        memory: JsonDict = {}
        try:
            memory = load_memory_from_params(params_in)
        except Exception:
            pass
        path = Path(
            str(
                params_in.get("standard_positions_path")
                or memory.get("standard_positions_path")
                or DEFAULT_STANDARD_POSITIONS_PATH
            )
        )
        if not path.is_absolute():
            path = Path.cwd() / path
        payload = json.loads(path.read_text(encoding="utf-8"))
    raw_positions = payload.get("positions")
    if not isinstance(raw_positions, list):
        raise ValueError("standard positions payload must contain a positions list")
    return {
        str(position["id"]): as_dict(position)
        for position in raw_positions
        if isinstance(position, dict) and str(position.get("id") or "").strip()
    }


def load_saved_position_references(params_in: JsonDict) -> JsonDict:
    if isinstance(params_in.get("saved_position_references"), dict):
        return as_dict(params_in["saved_position_references"])

    path = Path(str(params_in.get("saved_position_references_path") or DEFAULT_SAVED_POSITION_REFERENCES_PATH))
    if not path.is_absolute():
        path = Path.cwd() / path
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("saved position references payload must be a JSON object")
    if int(payload.get("schema_version") or 0) != 1:
        raise ValueError("saved position references payload must have schema_version 1")
    if not isinstance(payload.get("entry_transition_references"), dict):
        raise ValueError("saved position references payload must contain entry_transition_references")
    return as_dict(payload)


def tower_clearance_y_by_tower(params_in: JsonDict, standard_positions: dict[str, JsonDict]) -> JsonDict:
    override = as_dict(params_in.get("tower_clearance_y_um"))
    result: JsonDict = {}
    for tower in ("tower_1", "tower_2"):
        if override.get(tower) is not None:
            result[tower] = finite_float(override[tower], f"tower_clearance_y_um.{tower}")
            continue
        values = []
        for position in standard_positions.values():
            raw = as_dict(as_dict(position.get("machine_positions_um")).get(tower))
            if raw.get("y") is not None:
                values.append(finite_float(raw["y"], f"{position.get('id')}.{tower}.y"))
            elif raw.get("machine_y_um") is not None:
                values.append(
                    finite_float(raw["machine_y_um"], f"{position.get('id')}.{tower}.machine_y_um")
                )
        if values:
            result[tower] = max(values)
    return result


def camera_setting_value(position: JsonDict, key: str) -> float | None:
    raw = as_dict(position.get("camera_settings")).get(key)
    if isinstance(raw, dict):
        raw = raw.get("value")
    return None if raw is None else finite_float(raw, f"{position.get('id')}.camera_settings.{key}")


def reviewed_session_has_selected_shapes(session: JsonDict) -> bool:
    return any(True for _ in selected_items(session))


def memory_summary(memory: JsonDict) -> JsonDict:
    records = as_dict(memory.get("capture_records"))
    return {
        "schema_version": SCHEMA_VERSION,
        "capture_count": len(records),
        "recorded_capture_ids": sorted(records),
        "assumed_aligned_capture_ids": sorted(
            capture_id
            for capture_id, record in records.items()
            if str(as_dict(record).get("review_status") or "") == "assumed_aligned"
        ),
        "capture_history_count": sum(
            len(value) for value in as_dict(memory.get("capture_history")).values() if isinstance(value, list)
        ),
        "standard_positions_path": memory.get("standard_positions_path"),
        "standard_baseline_dir": memory.get("standard_baseline_dir"),
    }


def write_json_if_requested(payload: JsonDict, raw_path: Any) -> None:
    if not raw_path:
        return
    path = Path(str(raw_path))
    if not path.is_absolute():
        path = Path.cwd() / path
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.",
        suffix=".tmp",
        dir=str(path.parent),
        text=True,
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(payload, indent=2, sort_keys=True))
        for attempt in range(DEFAULT_ATOMIC_REPLACE_ATTEMPTS):
            try:
                os.replace(temporary, path)
                break
            except PermissionError:
                if attempt + 1 >= DEFAULT_ATOMIC_REPLACE_ATTEMPTS:
                    raise
                time.sleep(DEFAULT_ATOMIC_REPLACE_RETRY_SECONDS)
    finally:
        temporary.unlink(missing_ok=True)


def save_record_evidence(
    *,
    params_in: JsonDict,
    category: str,
    record_id: str,
    folder_leaf: str,
    source_image_path: Any,
    metadata: JsonDict,
) -> JsonDict:
    raw_root = params_in.get("record_folder_root") or params_in.get("evidence_root_dir")
    if not raw_root:
        return {}
    root = Path(str(raw_root))
    if not root.is_absolute():
        root = Path.cwd() / root
    folder = root / safe_path_component(category) / safe_path_component(record_id) / safe_path_component(folder_leaf)
    folder.mkdir(parents=True, exist_ok=True)

    if not source_image_path:
        raise ValueError("image_path is required when record_folder_root is provided")
    source = Path(str(source_image_path))
    if not source.is_absolute():
        source = Path.cwd() / source
    if not source.is_file():
        raise FileNotFoundError(f"record evidence image was not found at {source}")

    saved_image = folder / f"image{source.suffix or '.bmp'}"
    source_sha256 = sha256_file(source)
    copy_file_atomic(source, saved_image)
    saved_sha256 = sha256_file(saved_image)
    if saved_sha256 != source_sha256:
        raise ValueError(
            f"record evidence image hash mismatch for {source}: "
            f"source {source_sha256}, saved {saved_sha256}"
        )

    metadata_path = folder / "metadata.json"
    evidence = {
        "record_folder": machine_path_text(folder),
        "saved_image_path": machine_path_text(saved_image),
        "saved_metadata_path": machine_path_text(metadata_path),
        "source_image_sha256": source_sha256,
        "saved_image_sha256": saved_sha256,
    }
    sidecar = {
        **deepcopy_json(metadata),
        **evidence,
        "saved_at_utc": utc_now_text(),
    }
    write_json_if_requested(sidecar, metadata_path)
    return evidence


def copy_file_atomic(source: Path, destination: Path) -> None:
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{destination.name}.",
        suffix=".tmp",
        dir=str(destination.parent),
    )
    os.close(descriptor)
    temporary = Path(temporary_name)
    try:
        shutil.copy2(source, temporary)
        for attempt in range(DEFAULT_ATOMIC_REPLACE_ATTEMPTS):
            try:
                os.replace(temporary, destination)
                break
            except PermissionError:
                if attempt + 1 >= DEFAULT_ATOMIC_REPLACE_ATTEMPTS:
                    raise
                time.sleep(DEFAULT_ATOMIC_REPLACE_RETRY_SECONDS)
    finally:
        temporary.unlink(missing_ok=True)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def safe_path_component(value: Any) -> str:
    text = str(value).strip()
    safe = "".join(char if char.isalnum() or char in "._-" else "_" for char in text)
    safe = "_".join(part for part in safe.split("_") if part)
    return safe or "record"


def machine_path_text(path: Path) -> str:
    return str(path).replace("\\", "/")


def require_memory(memory: JsonDict) -> None:
    if int(memory.get("schema_version") or 0) != SCHEMA_VERSION:
        raise ValueError(
            f"unsupported memory schema_version {memory.get('schema_version')!r}; expected {SCHEMA_VERSION}"
        )
    if str(memory.get("action") or "") != MEMORY_ACTION:
        raise ValueError(f"memory action must be {MEMORY_ACTION}")


def require_schema(params_in: JsonDict) -> None:
    version = params_in.get("schema_version")
    if int(version or 0) != SCHEMA_VERSION:
        raise ValueError(f"unsupported schema_version {version!r}; expected {SCHEMA_VERSION}")


def required_text(mapping: JsonDict, key: str) -> str:
    value = str(mapping.get(key) or "").strip()
    if not value:
        raise ValueError(f"{key} is required")
    return value


def as_dict(value: Any) -> JsonDict:
    return value if isinstance(value, dict) else {}


def as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def finite_float(value: Any, name: str) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a number") from exc
    if not math.isfinite(result):
        raise ValueError(f"{name} must be finite")
    return result


def positive_float(value: Any, name: str) -> float:
    result = finite_float(value, name)
    if result <= 0.0:
        raise ValueError(f"{name} must be positive")
    return result


def non_negative_float(value: Any, name: str) -> float:
    result = finite_float(value, name)
    if result < 0.0:
        raise ValueError(f"{name} must be non-negative")
    return result


def deepcopy_json(value: Any) -> Any:
    return copy.deepcopy(value)


def utc_now_text() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def abort_response(message: str, *, traceback_text: str | None = None) -> JsonDict:
    response = no_move_response("abort", message)
    response["ok"] = False
    if traceback_text:
        response["traceback"] = traceback_text
    return response


def _parse_args(argv: Sequence[str] | None = None) -> Any:
    import argparse

    parser = argparse.ArgumentParser(description="Run one V10 reviewed-vision JSON command.")
    parser.add_argument("input_json", help="ParamIn payload path")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> JsonDict:
    args = _parse_args(argv)
    payload = json.loads(Path(args.input_json).read_text(encoding="utf-8"))
    result = run_v10_vision_workflow(payload)
    print(json.dumps(result, indent=2, sort_keys=True))
    return result


if __name__ == "__main__":  # pragma: no cover - manual CLI helper
    main()
