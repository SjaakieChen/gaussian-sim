"""Measured common/differential optical-profile evaluation for TMPython/YASE.

The generated YASE sequence owns every move, wait, fresh stage readback,
analog readback, and CAM_12 grab.  This module only proposes absolute targets,
records evidence, and plots the measured camera-derived grating score.  The
diagnostic never chooses an optimizer move and never treats a Gaussian or
quadratic fit as a motion recommendation.

Machine X is fixed.  The four ordered coordinates are Z1/Y1/Z2/Y2 and the
operator-confirmed starting pose is the zero of every reported modal axis.
Repository tests and generated-file checks are not physical commissioning.
"""

from __future__ import annotations

import base64
import csv
import json
import math
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import traceback
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import cleanroom_optical_alignment as optical

try:  # pragma: no cover - available only in the machine TMPython environment.
    from tmpython.statement import TMPythonStatementJ
except ModuleNotFoundError:  # pragma: no cover - repository-test fallback.

    class TMPythonStatementJ:  # type: ignore[no-redef]
        pass


JsonDict = dict[str, Any]

SCHEMA_VERSION = 2
RECORD_TYPE = "cleanroom_optical_optimization_evaluation_session"
FRAMES_PER_PLACEMENT = 3
MAX_PLACEMENTS = 1600
MIN_INCREMENT_UM = 0.25
MIN_STEPS_PER_ARM = 4
AXIS_ORDER = optical.OPTIMIZER_AXIS_ORDER
ALLOWED_ALIGNMENT_STAGES = optical.ALLOWED_ALIGNMENT_STAGES
STAGE_TO_POSITION_FIELD = optical.STAGE_TO_POSITION_FIELD
ATOMIC_REPLACE_ATTEMPTS = optical.ATOMIC_REPLACE_ATTEMPTS
ATOMIC_REPLACE_RETRY_SECONDS = optical.ATOMIC_REPLACE_RETRY_SECONDS

MODE_SPECS: tuple[JsonDict, ...] = (
    {
        "id": "z_common",
        "label": "Z common",
        "family": "common",
        "vector": (1.0, 0.0, 1.0, 0.0),
        "coordinate": "z_common_um",
    },
    {
        "id": "z_differential",
        "label": "Z differential",
        "family": "differential",
        "vector": (1.0, 0.0, -1.0, 0.0),
        "coordinate": "z_differential_um",
    },
    {
        "id": "y_common",
        "label": "Y common",
        "family": "common",
        "vector": (0.0, 1.0, 0.0, 1.0),
        "coordinate": "y_common_um",
    },
    {
        "id": "y_differential",
        "label": "Y differential",
        "family": "differential",
        "vector": (0.0, 1.0, 0.0, -1.0),
        "coordinate": "y_differential_um",
    },
)
MODE_BY_ID = {str(value["id"]): value for value in MODE_SPECS}
ANALOG_FIELDS = (
    ("camera_exposure", "camera_exposure_last_change_time"),
    ("illu_coax", "illu_coax_last_change_time"),
    ("illu_1", "illu_1_last_change_time"),
    ("illu_2", "illu_2_last_change_time"),
)


class CleanroomOpticalOptimizationEvaluationStep(TMPythonStatementJ):
    """Single schema-2 TMPython entry point for the profile diagnostic."""

    def run(self, params_in: JsonDict) -> JsonDict:
        try:
            return dispatch(params_in)
        except Exception as exc:  # noqa: BLE001 - fail closed at the machine boundary.
            result = {
                "schema_version": SCHEMA_VERSION,
                "ok": False,
                "action": "error",
                "status": f"CleanroomOpticalOptimizationEvaluationStep failed: {exc}",
                "move_count": 0,
                "traceback": traceback.format_exc(),
            }
            try:
                write_json_atomic(result, params_in.get("output_path"))
            except Exception:  # noqa: BLE001,S110 - preserve the original error.
                pass
            return result


def dispatch(params: JsonDict) -> JsonDict:
    require_schema(params)
    command = required_text(params, "command")
    if command == "start_session":
        result = start_session(params)
    elif command == "next_operation":
        result = next_operation(params)
    elif command == "record_move":
        result = record_move(params)
    elif command == "record_frame":
        result = record_frame(params)
    else:
        raise ValueError(
            "command must be start_session, next_operation, record_move, or record_frame"
        )
    result["schema_version"] = SCHEMA_VERSION
    write_json_atomic(result, params.get("output_path"))
    return result


def start_session(params: JsonDict) -> JsonDict:
    image_path = resolved_image_path(params)
    image = optical.read_gray(image_path)
    machine_positions = machine_positions_from_params(params)
    setup = as_dict(params.get("setup_result")) or open_setup_ui(str(image_path))
    if bool(setup.get("cancelled")):
        return response("cancelled", "operator cancelled before optical-stage motion")
    configuration = validate_setup(setup)
    rois = optical.validate_rois(as_dict(setup.get("rois")), image.shape)

    session_id = (
        datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
        + "_"
        + uuid.uuid4().hex[:8]
    )
    evidence_root = Path(
        str(
            params.get("evidence_root_dir")
            or image_path.parent / "cleanroom_optical_optimization_evaluation"
        )
    )
    evidence_dir = evidence_root / session_id
    for child in ("frames", "reports", "tables"):
        (evidence_dir / child).mkdir(parents=True, exist_ok=False)

    origin_pose = stage_pose(machine_positions)
    mode_states = []
    for spec in MODE_SPECS:
        family = str(spec["family"])
        half_range = float(configuration[f"{family}_half_range_um"])
        increment = float(configuration[f"{family}_increment_um"])
        mode_states.append(
            {
                "mode_id": spec["id"],
                "half_range_um": half_range,
                "increment_um": increment,
                "extension_count": 0,
                "pending_displacements_um": initial_scan_displacements(
                    half_range, increment
                ),
                "reviewed": False,
            }
        )

    state: JsonDict = {
        "schema_version": SCHEMA_VERSION,
        "record_type": RECORD_TYPE,
        "session_id": session_id,
        "started_at_utc": utc_now_text(),
        "status": "running",
        "phase": "scan",
        "configuration": {
            **configuration,
            "axis_order": list(AXIS_ORDER),
            "mode_order": [value["id"] for value in MODE_SPECS],
            "frames_per_placement": FRAMES_PER_PLACEMENT,
            "maximum_placements": MAX_PLACEMENTS,
            "minimum_increment_um": MIN_INCREMENT_UM,
            "minimum_steps_per_arm": MIN_STEPS_PER_ARM,
            "score_kind": "camera_derived_grating_score_not_calibrated_optical_power",
            "score_definition_version": optical.SCORE_DEFINITION_VERSION,
            "primary_score_id": optical.PRIMARY_SCORE_ID,
            "brightness_excess_score_id": optical.BRIGHTNESS_EXCESS_SCORE_ID,
            "differential_coordinate_definition": "half_difference_ball1_minus_ball2",
            "physical_separation_sign_commissioned": False,
        },
        "image_width": int(image.shape[1]),
        "image_height": int(image.shape[0]),
        "rois": rois,
        "original_machine_positions_um": machine_positions,
        "last_machine_positions_um": machine_positions,
        "origin_pose": origin_pose,
        "mode_states": mode_states,
        "current_mode_index": 0,
        "queue": [],
        "pending_operation": None,
        "placements": [],
        "review_history": [],
        "machine_readbacks": [
            {
                "record_type": "initial_machine_readback",
                "recorded_at_utc": utc_now_text(),
                "machine_positions_um": machine_positions,
            }
        ],
        "frame_counter": 0,
        "evidence_dir": str(evidence_dir),
        "restoration": None,
    }
    append_event(
        state,
        {
            "record_type": "evaluation_session_started",
            "recorded_at_utc": utc_now_text(),
            "session_id": session_id,
            "configuration": state["configuration"],
            "origin_pose": origin_pose,
        },
    )
    persist_state(state, params)
    return response(
        "loop",
        "evaluation configured; begin measured Z common profile",
        session_id=session_id,
        evidence_dir=str(evidence_dir),
        **response_context(state),
    )


def next_operation(params: JsonDict) -> JsonDict:
    state = load_state(params)
    state["last_machine_positions_um"] = machine_positions_from_params(params)
    if state.get("pending_operation"):
        raise ValueError("the previous evaluation operation has not been recorded")

    while True:
        queue = state_queue(state)
        if queue:
            operation = as_dict(queue.pop(0))
            state["pending_operation"] = operation
            persist_state(state, params)
            if operation.get("kind") == "move":
                return response(
                    "move",
                    str(operation["status"]),
                    move_count=1,
                    stage1=operation["stage"],
                    target1_um=float(operation["target_um"]),
                    purpose=operation["purpose"],
                    **response_context(state),
                )
            if operation.get("kind") == "sample":
                return response(
                    "capture",
                    f"capture evaluation frame {int(operation.get('frame_count') or 0) + 1}/{FRAMES_PER_PLACEMENT}",
                    purpose=operation["purpose"],
                    **response_context(state),
                )
            raise ValueError(f"unsupported queued operation {operation.get('kind')!r}")

        phase = str(state.get("phase") or "")
        if phase == "scan":
            drive_scan(state)
            persist_state(state, params)
            continue
        if phase == "mode_review":
            handle_mode_review(state, params)
            persist_state(state, params)
            continue
        if phase == "restoration_review":
            handle_restoration_review(state, params)
            persist_state(state, params)
            continue
        if phase == "restoration_failed":
            raise RuntimeError(
                "operator rejected the restoration readback; no recovery motion was attempted"
            )
        if phase == "complete":
            finalize_session(state, "complete")
            persist_state(state, params)
            return response(
                "complete",
                "all four profiles recorded; original starting pose restored",
                session_id=state["session_id"],
                evidence_dir=state["evidence_dir"],
                restoration=state.get("restoration"),
                **response_context(state),
            )
        if phase == "cancelled":
            finalize_session(state, "cancelled")
            persist_state(state, params)
            return response(
                "cancelled",
                "evaluation cancelled; original starting pose restored",
                session_id=state["session_id"],
                evidence_dir=state["evidence_dir"],
                restoration=state.get("restoration"),
                **response_context(state),
            )
        raise ValueError(f"evaluation state has no operation for phase {phase!r}")


def drive_scan(state: JsonDict) -> None:
    index = int(state.get("current_mode_index") or 0)
    if index >= len(MODE_SPECS):
        schedule_restore(state, cancelled=False)
        return
    mode_state = as_dict(list(state["mode_states"])[index])
    pending = mode_state.get("pending_displacements_um")
    if not isinstance(pending, list):
        raise ValueError("mode pending-displacement list is malformed")
    if not pending:
        state["phase"] = "mode_review"
        return
    displacement = finite_float(pending.pop(0), "pending modal displacement")
    mode_id = str(mode_state["mode_id"])
    target = modal_target_pose(as_dict(state["origin_pose"]), mode_id, displacement)
    meta = {
        "mode_id": mode_id,
        "mode_label": MODE_BY_ID[mode_id]["label"],
        "requested_modal_um": displacement,
        "half_range_um": float(mode_state["half_range_um"]),
        "increment_um": float(mode_state["increment_um"]),
        "extension_count": int(mode_state.get("extension_count") or 0),
    }
    schedule_pose_moves(
        state,
        target,
        purpose=f"evaluate_{mode_id}_{displacement:+.6g}_um",
        sample_after=True,
        sample_meta=meta,
        phase_after="scan",
    )


def handle_mode_review(state: JsonDict, params: JsonDict) -> None:
    mode_id = current_mode_id(state)
    report_path = render_mode_report(state, mode_id)
    render_combined_report(state)
    injected = as_dict(params.get("review_result"))
    result = injected or run_ui_subprocess(
        {
            "mode": "review",
            "mode_id": mode_id,
            "mode_label": MODE_BY_ID[mode_id]["label"],
            "report_path": str(report_path),
            "current_half_range_um": float(current_mode_state(state)["half_range_um"]),
            "increment_um": float(current_mode_state(state)["increment_um"]),
            "placement_count": len(state_placements(state)),
            "maximum_placements": MAX_PLACEMENTS,
            "planned_total_placements": planned_placement_count(state),
        }
    )
    action = str(result.get("action") or "cancel")
    review_record: JsonDict = {
        "record_type": "modal_profile_review",
        "recorded_at_utc": utc_now_text(),
        "mode_id": mode_id,
        "operator_action": action,
        "report_path": str(report_path),
    }
    if action == "accept":
        current_mode_state(state)["reviewed"] = True
        state["current_mode_index"] = int(state["current_mode_index"]) + 1
        state["phase"] = "scan"
    elif action == "extend":
        new_range = validate_extension(state, result.get("new_half_range_um"))
        mode_state = current_mode_state(state)
        old_range = float(mode_state["half_range_um"])
        increment = float(mode_state["increment_um"])
        mode_state["pending_displacements_um"] = extension_displacements(
            old_range, new_range, increment
        )
        mode_state["half_range_um"] = new_range
        mode_state["extension_count"] = int(mode_state.get("extension_count") or 0) + 1
        review_record["old_half_range_um"] = old_range
        review_record["new_half_range_um"] = new_range
        state["phase"] = "scan"
    elif action == "cancel":
        schedule_restore(state, cancelled=True)
    else:
        raise ValueError("review action must be accept, extend, or cancel")
    state.setdefault("review_history", []).append(review_record)
    append_event(state, review_record)


def schedule_restore(state: JsonDict, *, cancelled: bool) -> None:
    final_phase = "cancelled" if cancelled else "complete"
    state["restoration"] = {
        "requested_at_utc": utc_now_text(),
        "requested_pose": dict(as_dict(state["origin_pose"])),
        "intended_outcome": final_phase,
        "operator_confirmed": None,
        "verification_policy": "fresh_readback_operator_gate_no_invented_numeric_tolerance",
    }
    schedule_pose_moves(
        state,
        as_dict(state["origin_pose"]),
        purpose="cancel_restore_original_pose" if cancelled else "complete_restore_original_pose",
        phase_after="restoration_review",
    )
    if not state_queue(state):
        record_restoration_readback(state)


def record_move(params: JsonDict) -> JsonDict:
    state = load_state(params)
    pending = as_dict(state.get("pending_operation"))
    if pending.get("kind") != "move":
        raise ValueError("record_move requires a pending move operation")
    stage = str(pending.get("stage") or "")
    if stage not in ALLOWED_ALIGNMENT_STAGES:
        raise ValueError("pending move uses a stage outside the evaluation allowlist")
    previous_positions = as_dict(state["last_machine_positions_um"])
    actual_positions = machine_positions_from_params(params)
    requested_target = finite_float(pending.get("target_um"), "pending target_um")
    previous_position = stage_position(previous_positions, stage)
    actual_position = stage_position(actual_positions, stage)
    event = {
        "record_type": "move_readback",
        "recorded_at_utc": utc_now_text(),
        "purpose": pending.get("purpose"),
        "stage": stage,
        "requested_target_um": requested_target,
        "actual_target_um": actual_position,
        "target_error_um": actual_position - requested_target,
        "requested_displacement_um": requested_target - previous_position,
        "observed_displacement_um": actual_position - previous_position,
        "target_match_enforced": False,
        "target_match_policy": "diagnostic_only_until_machine_tolerance_is_commissioned",
        "machine_positions_um": actual_positions,
    }
    append_event(state, event)
    state.setdefault("machine_readbacks", []).append(event)
    state["last_machine_positions_um"] = actual_positions
    state["pending_operation"] = None
    if bool(pending.get("sample_after")):
        state_queue(state).insert(
            0,
            sample_operation(
                str(pending.get("sample_purpose") or pending["purpose"]),
                as_dict(pending.get("sample_meta")),
            ),
        )
    if pending.get("phase_after"):
        state["phase"] = str(pending["phase_after"])
    if state.get("restoration") and not state_queue(state):
        record_restoration_readback(state)
    persist_state(state, params)
    return response(
        "move_recorded",
        "fresh stage readback recorded; target error remains diagnostic only",
        **response_context(state),
    )


def record_frame(params: JsonDict) -> JsonDict:
    state = load_state(params)
    pending = as_dict(state.get("pending_operation"))
    if pending.get("kind") != "sample":
        raise ValueError("record_frame requires a pending sample operation")
    image_path = resolved_image_path(params)
    gray = optical.read_gray(image_path)
    actual_positions = machine_positions_from_params(params)
    analysis = optical.analyze_optical_frame(gray, as_dict(state["rois"]))
    roi_stats = roi_pixel_statistics(gray, as_dict(state["rois"]))
    analog = analog_readbacks_from_params(params)
    frame_index = int(state.get("frame_counter") or 0) + 1
    state["frame_counter"] = frame_index
    saved_path = evidence_frame_path(state, frame_index, str(pending["purpose"]))
    shutil.copy2(image_path, saved_path)
    source_hash = optical.sha256_file(image_path)
    saved_hash = optical.sha256_file(saved_path)
    if source_hash != saved_hash:
        raise ValueError("saved evaluation frame differs from its source image")
    pose = stage_pose(actual_positions)
    modal = modal_coordinates(as_dict(state["origin_pose"]), pose)
    frame_record = {
        "record_type": "evaluation_frame",
        "recorded_at_utc": utc_now_text(),
        "purpose": pending.get("purpose"),
        "meta": as_dict(pending.get("meta")),
        "source_image_sha256": source_hash,
        "saved_image_path": str(saved_path),
        "saved_image_sha256": saved_hash,
        "machine_positions_um": actual_positions,
        "pose": pose,
        "modal_coordinates_um": modal,
        "analysis": analysis,
        "roi_pixel_statistics": roi_stats,
        "analog_readbacks": analog,
    }
    pending.setdefault("frames", []).append(frame_record)
    pending["frame_count"] = int(pending.get("frame_count") or 0) + 1
    state["last_machine_positions_um"] = actual_positions
    if int(pending["frame_count"]) < FRAMES_PER_PLACEMENT:
        state["pending_operation"] = None
        state_queue(state).insert(0, pending)
        persist_state(state, params)
        return response(
            "frame_recorded",
            f"evaluation frame {pending['frame_count']}/{FRAMES_PER_PLACEMENT} recorded",
            grating_score=float(analysis["grating_score"]),
            brightness_excess_score=float(analysis["brightness_excess_score"]),
            **response_context(state),
        )

    placement = summarize_placement(state, pending)
    state_placements(state).append(placement)
    append_event(state, placement)
    state["pending_operation"] = None
    state["phase"] = "scan"
    persist_state(state, params)
    return response(
        "placement_recorded",
        f"three-frame placement score {float(placement['grating_score']):.6g}",
        grating_score=placement["grating_score"],
        grating_score_mad=placement["grating_score_mad"],
        brightness_excess_score=placement["brightness_excess_score"],
        brightness_excess_score_mad=placement["brightness_excess_score_mad"],
        actual_modal_um=placement["actual_modal_um"],
        **response_context(state),
    )


def summarize_placement(state: JsonDict, operation: JsonDict) -> JsonDict:
    frames = [as_dict(value) for value in list(operation.get("frames") or [])]
    if len(frames) != FRAMES_PER_PLACEMENT:
        raise ValueError("an evaluation placement requires exactly three fresh frames")
    meta = as_dict(operation.get("meta"))
    mode_id = require_mode_id(meta.get("mode_id"))
    scores = [float(as_dict(value["analysis"])["grating_score"]) for value in frames]
    score = float(statistics.median(scores))
    score_mad = float(statistics.median(abs(value - score) for value in scores))
    brightness_scores = [
        float(as_dict(value["analysis"])["brightness_excess_score"])
        for value in frames
    ]
    brightness_score = float(statistics.median(brightness_scores))
    brightness_score_mad = float(
        statistics.median(
            abs(value - brightness_score) for value in brightness_scores
        )
    )
    roi_stat_medians = {
        key: float(
            statistics.median(
                finite_float(
                    as_dict(value.get("roi_pixel_statistics")).get(key),
                    f"roi_pixel_statistics.{key}",
                )
                for value in frames
            )
        )
        for key in ("mean", "sum", "std", "min", "max")
    }
    pose = {
        stage: float(statistics.median(float(as_dict(value["pose"])[stage]) for value in frames))
        for stage in AXIS_ORDER
    }
    modal = modal_coordinates(as_dict(state["origin_pose"]), pose)
    coordinate = str(MODE_BY_ID[mode_id]["coordinate"])
    actual_modal = float(modal[coordinate])
    off_mode = {
        key: float(value)
        for key, value in modal.items()
        if key.endswith("_um") and key != coordinate
    }
    representative = min(
        frames,
        key=lambda value: abs(float(as_dict(value["analysis"])["grating_score"]) - score),
    )
    result: JsonDict = {
        "record_type": "evaluation_placement",
        "recorded_at_utc": utc_now_text(),
        "sequence": len(state_placements(state)) + 1,
        "purpose": operation.get("purpose"),
        "mode_id": mode_id,
        "mode_label": MODE_BY_ID[mode_id]["label"],
        "requested_modal_um": float(meta["requested_modal_um"]),
        "actual_modal_um": actual_modal,
        "differential_coordinate_difference_change_um": 2.0 * actual_modal
        if str(MODE_BY_ID[mode_id]["family"]) == "differential"
        else None,
        "physical_separation_sign_commissioned": False,
        "pose": pose,
        "modal_coordinates_um": modal,
        "off_mode_coordinates_um": off_mode,
        "maximum_absolute_off_mode_um": max((abs(value) for value in off_mode.values()), default=0.0),
        "grating_score": score,
        "grating_score_mad": score_mad,
        "brightness_excess_score": brightness_score,
        "brightness_excess_score_mad": brightness_score_mad,
        "roi_pixel_statistics_median": roi_stat_medians,
        "frame_count": len(frames),
        "representative_image_path": representative.get("saved_image_path"),
        "representative_image_sha256": representative.get("saved_image_sha256"),
        "frames": frames,
        "meta": meta,
    }
    return result


def validate_setup(setup: JsonDict) -> JsonDict:
    if setup.get("confirmed_good_alignment") is not True:
        raise ValueError("the operator must confirm that the starting pose is a good alignment")
    result: JsonDict = {"confirmed_good_alignment": True}
    for family in ("common", "differential"):
        half_range = finite_float(setup.get(f"{family}_half_range_um"), f"{family} half-range")
        increment = finite_float(setup.get(f"{family}_increment_um"), f"{family} increment")
        validate_range(half_range, increment, family)
        result[f"{family}_half_range_um"] = half_range
        result[f"{family}_increment_um"] = increment
    count = initial_placement_count(result)
    if count > MAX_PLACEMENTS:
        raise ValueError(
            f"configured scan needs {count} placements, above the {MAX_PLACEMENTS} ceiling"
        )
    result["initial_planned_placements"] = count
    return result


def validate_range(half_range: float, increment: float, label: str) -> int:
    if increment < MIN_INCREMENT_UM:
        raise ValueError(f"{label} increment must be at least {MIN_INCREMENT_UM:g} um")
    if half_range <= 0.0:
        raise ValueError(f"{label} half-range must be positive")
    steps = half_range / increment
    rounded = round(steps)
    if not math.isclose(steps, rounded, rel_tol=0.0, abs_tol=1e-9):
        raise ValueError(f"{label} half-range must be exactly divisible by its increment")
    if rounded < MIN_STEPS_PER_ARM:
        raise ValueError(
            f"{label} scan needs at least {MIN_STEPS_PER_ARM} increments on each arm"
        )
    return int(rounded)


def initial_placement_count(configuration: JsonDict) -> int:
    common = validate_range(
        float(configuration["common_half_range_um"]),
        float(configuration["common_increment_um"]),
        "common",
    )
    differential = validate_range(
        float(configuration["differential_half_range_um"]),
        float(configuration["differential_increment_um"]),
        "differential",
    )
    return 2 * (2 * common + 3) + 2 * (2 * differential + 3)


def initial_scan_displacements(half_range: float, increment: float) -> list[float]:
    steps = validate_range(half_range, increment, "profile")
    positive = [increment * value for value in range(1, steps + 1)]
    negative = [-increment * value for value in range(1, steps + 1)]
    return [0.0, *positive, 0.0, *negative, 0.0]


def extension_displacements(old_range: float, new_range: float, increment: float) -> list[float]:
    old_steps = validate_range(old_range, increment, "existing profile")
    new_steps = validate_range(new_range, increment, "extended profile")
    if new_steps <= old_steps:
        raise ValueError("extended half-range must be larger than the current half-range")
    positive = [increment * value for value in range(old_steps + 1, new_steps + 1)]
    negative = [-increment * value for value in range(old_steps + 1, new_steps + 1)]
    return [*positive, 0.0, *negative, 0.0]


def validate_extension(state: JsonDict, value: Any) -> float:
    mode_state = current_mode_state(state)
    new_range = finite_float(value, "new_half_range_um")
    increment = float(mode_state["increment_um"])
    added = extension_displacements(float(mode_state["half_range_um"]), new_range, increment)
    planned = len(state_placements(state)) + len(added)
    for candidate in list(state["mode_states"]):
        planned += len(as_dict(candidate).get("pending_displacements_um") or [])
    if planned > MAX_PLACEMENTS:
        raise ValueError(
            f"extension would require {planned} total placements, above the {MAX_PLACEMENTS} ceiling"
        )
    return new_range


def planned_placement_count(state: JsonDict) -> int:
    return len(state_placements(state)) + sum(
        len(as_dict(value).get("pending_displacements_um") or [])
        for value in list(state.get("mode_states") or [])
    )


def modal_target_pose(origin_pose: JsonDict, mode_id: str, displacement_um: float) -> JsonDict:
    spec = MODE_BY_ID[require_mode_id(mode_id)]
    vector = list(spec["vector"])
    return {
        stage: finite_float(origin_pose.get(stage), f"origin_pose.{stage}")
        + finite_float(displacement_um, "displacement_um") * float(component)
        for stage, component in zip(AXIS_ORDER, vector)
    }


def modal_coordinates(origin_pose: JsonDict, pose: JsonDict) -> JsonDict:
    dz1 = finite_float(pose.get("Align_Z1"), "pose.Align_Z1") - finite_float(
        origin_pose.get("Align_Z1"), "origin.Align_Z1"
    )
    dy1 = finite_float(pose.get("Align_Y1"), "pose.Align_Y1") - finite_float(
        origin_pose.get("Align_Y1"), "origin.Align_Y1"
    )
    dz2 = finite_float(pose.get("Align_Z2"), "pose.Align_Z2") - finite_float(
        origin_pose.get("Align_Z2"), "origin.Align_Z2"
    )
    dy2 = finite_float(pose.get("Align_Y2"), "pose.Align_Y2") - finite_float(
        origin_pose.get("Align_Y2"), "origin.Align_Y2"
    )
    return {
        "z_common_um": 0.5 * (dz1 + dz2),
        "z_differential_um": 0.5 * (dz1 - dz2),
        "y_common_um": 0.5 * (dy1 + dy2),
        "y_differential_um": 0.5 * (dy1 - dy2),
    }


def schedule_pose_moves(
    state: JsonDict,
    target_pose: JsonDict,
    *,
    purpose: str,
    sample_after: bool = False,
    sample_meta: JsonDict | None = None,
    phase_after: str | None = None,
) -> None:
    current = stage_pose(as_dict(state["last_machine_positions_um"]))
    moves: list[JsonDict] = []
    for stage in AXIS_ORDER:
        target = finite_float(target_pose.get(stage), f"target_pose.{stage}")
        if abs(target - float(current[stage])) <= 1e-12:
            continue
        moves.append(move_operation(stage, target, purpose))
        current[stage] = target
    if not moves:
        if sample_after:
            state_queue(state).append(sample_operation(purpose, sample_meta or {}))
        if phase_after:
            state["phase"] = phase_after
        return
    final = moves[-1]
    if sample_after:
        final["sample_after"] = True
        final["sample_purpose"] = purpose
        final["sample_meta"] = sample_meta or {}
    if phase_after:
        final["phase_after"] = phase_after
    state_queue(state).extend(moves)


def move_operation(stage: str, target_um: float, purpose: str) -> JsonDict:
    if stage not in ALLOWED_ALIGNMENT_STAGES:
        raise ValueError(f"stage {stage!r} is outside the evaluation allowlist")
    target = finite_float(target_um, "target_um")
    return {
        "kind": "move",
        "stage": stage,
        "target_um": target,
        "purpose": purpose,
        "sample_after": False,
        "status": f"{purpose}: {stage} -> {target:.3f} um",
    }


def sample_operation(purpose: str, meta: JsonDict) -> JsonDict:
    return {
        "kind": "sample",
        "purpose": purpose,
        "meta": meta,
        "frame_count": 0,
        "frames": [],
    }


def roi_pixel_statistics(gray: Any, rois: JsonDict) -> JsonDict:
    import numpy as np

    roi = as_dict(rois["grating_spot_roi"])
    x1, y1, x2, y2 = optical.integer_roi(roi, gray.shape)
    crop = gray[y1:y2, x1:x2].astype(np.float64)
    if crop.size == 0:
        raise ValueError("grating ROI is empty")
    return {
        "pixel_count": int(crop.size),
        "sum": float(np.sum(crop)),
        "mean": float(np.mean(crop)),
        "std": float(np.std(crop)),
        "min": float(np.min(crop)),
        "max": float(np.max(crop)),
    }


def analog_readbacks_from_params(params: JsonDict) -> JsonDict:
    result: JsonDict = {}
    for value_key, time_key in ANALOG_FIELDS:
        result[value_key] = finite_float(params.get(value_key), value_key)
        result[time_key] = finite_float(params.get(time_key), time_key)
    return result


def fit_profile(x_values: list[float], y_values: list[float]) -> JsonDict:
    """Return descriptive quadratic and offset-Gaussian fits without a verdict."""

    import numpy as np

    if len(x_values) != len(y_values) or len(x_values) < 3:
        return {"quadratic": {"ok": False}, "gaussian": {"ok": False}}
    x = np.asarray(x_values, dtype=float)
    y = np.asarray(y_values, dtype=float)
    if not np.all(np.isfinite(x)) or not np.all(np.isfinite(y)):
        raise ValueError("profile fit values must be finite")

    result: JsonDict = {}
    if len(np.unique(x)) >= 3:
        coefficients = np.polyfit(x, y, 2)
        predicted = np.polyval(coefficients, x)
        result["quadratic"] = fit_record(
            predicted,
            y,
            {"a": coefficients[0], "b": coefficients[1], "c": coefficients[2]},
        )
    else:
        result["quadratic"] = {"ok": False, "reason": "fewer than three unique positions"}

    try:
        from scipy.optimize import curve_fit

        span = max(float(np.max(x) - np.min(x)), 1e-9)
        floor = max(0.0, float(np.min(y)))
        amplitude = max(float(np.max(y) - floor), 1e-12)
        center = float(x[int(np.argmax(y))])
        sigma = max(span / 3.0, 1e-6)
        lower = (0.0, 0.0, float(np.min(x) - span), 1e-9)
        upper = (math.inf, math.inf, float(np.max(x) + span), max(10.0 * span, 1e-6))
        parameters, _ = curve_fit(
            offset_gaussian,
            x,
            y,
            p0=(floor, amplitude, center, sigma),
            bounds=(lower, upper),
            maxfev=20000,
        )
        predicted = offset_gaussian(x, *parameters)
        result["gaussian"] = fit_record(
            predicted,
            y,
            {
                "background": parameters[0],
                "amplitude": parameters[1],
                "mu_um": parameters[2],
                "sigma_um": parameters[3],
            },
        )
    except Exception as exc:  # noqa: BLE001 - a failed fit must not fail acquisition.
        result["gaussian"] = {"ok": False, "reason": str(exc)}
    return result


def offset_gaussian(x: Any, background: float, amplitude: float, mu: float, sigma: float) -> Any:
    import numpy as np

    return background + amplitude * np.exp(-0.5 * ((x - mu) / sigma) ** 2)


def fit_record(predicted: Any, observed: Any, parameters: JsonDict) -> JsonDict:
    import numpy as np

    residual = np.asarray(observed, dtype=float) - np.asarray(predicted, dtype=float)
    return {
        "ok": True,
        "parameters": {key: float(value) for key, value in parameters.items()},
        "predicted": [float(value) for value in predicted],
        "residuals": [float(value) for value in residual],
        "residual_rms": float(np.sqrt(np.mean(residual**2))),
        "maximum_absolute_residual": float(np.max(np.abs(residual))),
    }


def mode_profile_data(state: JsonDict, mode_id: str) -> JsonDict:
    mode_id = require_mode_id(mode_id)
    placements = [
        as_dict(value)
        for value in state_placements(state)
        if str(as_dict(value).get("mode_id")) == mode_id
    ]
    x = [float(value["actual_modal_um"]) for value in placements]
    y = [float(value["grating_score"]) for value in placements]
    fits = fit_profile(x, y) if placements else {"quadratic": {"ok": False}, "gaussian": {"ok": False}}
    brightness_y = [float(value["brightness_excess_score"]) for value in placements]
    brightness_fits = (
        fit_profile(x, brightness_y)
        if placements
        else {"quadratic": {"ok": False}, "gaussian": {"ok": False}}
    )
    return {
        "mode_id": mode_id,
        "mode_label": MODE_BY_ID[mode_id]["label"],
        "placements": placements,
        "fits": fits,
        "brightness_excess_fits": brightness_fits,
        "interpretation": (
            "Both plotted responses come from measured ROI pixels and are not calibrated "
            "optical power. The optimizer primary is a local high-pass score; the "
            "brightness-excess diagnostic is mean positive graylevel above the ROI-border "
            "median. Fits are visual diagnostics and do not produce a model verdict or motion."
        ),
    }


def render_mode_report(state: JsonDict, mode_id: str) -> Path:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    data = mode_profile_data(state, mode_id)
    placements = list(data["placements"])
    if not placements:
        raise ValueError(f"mode {mode_id} has no measured placements")
    x = np.asarray([float(value["actual_modal_um"]) for value in placements])
    requested = np.asarray([float(value["requested_modal_um"]) for value in placements])
    y = np.asarray([float(value["grating_score"]) for value in placements])
    mad = np.asarray([float(value["grating_score_mad"]) for value in placements])
    sequence = np.arange(1, len(placements) + 1)
    fits = as_dict(data["fits"])
    brightness_fits = as_dict(data["brightness_excess_fits"])
    x_curve = np.linspace(float(np.min(x)), float(np.max(x)), 500)

    brightness_y = np.asarray(
        [float(value["brightness_excess_score"]) for value in placements]
    )
    brightness_mad = np.asarray(
        [float(value["brightness_excess_score_mad"]) for value in placements]
    )
    fig, axes = plt.subplots(4, 2, figsize=(15, 17), constrained_layout=True)
    (
        raw_ax,
        normalized_ax,
        residual_ax,
        log_ax,
        brightness_ax,
        brightness_residual_ax,
        readback_ax,
        leakage_ax,
    ) = axes.flat
    frame_x: list[float] = []
    frame_y: list[float] = []
    for placement in placements:
        coordinate = str(MODE_BY_ID[mode_id]["coordinate"])
        for frame_value in list(as_dict(placement).get("frames") or []):
            frame = as_dict(frame_value)
            frame_x.append(float(as_dict(frame["modal_coordinates_um"])[coordinate]))
            frame_y.append(float(as_dict(frame["analysis"])["grating_score"]))
    raw_ax.scatter(frame_x, frame_y, s=16, alpha=0.35, label="individual frames")
    raw_ax.errorbar(x, y, yerr=mad, fmt="none", color="0.35", capsize=3)
    measured_points = raw_ax.scatter(
        x,
        y,
        c=sequence,
        cmap="viridis",
        label="placement median +/- MAD (colour = acquisition order)",
    )
    fig.colorbar(measured_points, ax=raw_ax, label="Placement acquisition order")
    add_fit_curves(raw_ax, x_curve, fits)
    raw_ax.set_title(f"{data['mode_label']}: optimizer primary local high-pass score")
    raw_ax.set_xlabel("Actual modal displacement (um)")
    raw_ax.set_ylabel("Positive local high-pass residual fraction")
    raw_ax.legend()
    raw_ax.grid(alpha=0.25)

    center_values = [float(value["grating_score"]) for value in placements if abs(float(value["requested_modal_um"])) <= 1e-12]
    center = center_values[0] if center_values else math.nan
    if math.isfinite(center) and abs(center) > 1e-15:
        normalized_ax.errorbar(x, y / center, yerr=mad / abs(center), fmt="o", capsize=3)
        normalized_ax.axhline(1.0, color="0.5", linestyle=":")
    else:
        normalized_ax.text(0.5, 0.5, "Starting-centre score is zero; normalization omitted", ha="center", va="center", transform=normalized_ax.transAxes)
    normalized_ax.set_title("Normalized to first measured centre")
    normalized_ax.set_xlabel("Actual modal displacement (um)")
    normalized_ax.set_ylabel("Score / starting-centre score")
    normalized_ax.grid(alpha=0.25)

    for fit_name, style in (("quadratic", "--"), ("gaussian", "-.")):
        fit = as_dict(fits.get(fit_name))
        if fit.get("ok"):
            residual_ax.plot(x, fit["residuals"], style, marker="o", label=fit_label(fit_name, fit))
    residual_ax.axhline(0.0, color="0.5", linewidth=1)
    residual_ax.set_title("Fit residuals at measured positions")
    residual_ax.set_xlabel("Actual modal displacement (um)")
    residual_ax.set_ylabel("Measured - fitted score")
    residual_ax.legend()
    residual_ax.grid(alpha=0.25)

    positive = y > 0.0
    log_ax.scatter(x[positive], np.log(y[positive]), label="log(measured score)")
    if int(np.sum(positive)) >= 3 and len(np.unique(x[positive])) >= 3:
        log_coefficients = np.polyfit(x[positive], np.log(y[positive]), 2)
        log_ax.plot(x_curve, np.polyval(log_coefficients, x_curve), "--", label="quadratic guide")
    omitted = int(np.sum(~positive))
    log_ax.set_title(f"Log-score diagnostic ({omitted} non-positive omitted)\nAdditive background breaks the simple log-Gaussian relation")
    log_ax.set_xlabel("Actual modal displacement (um)")
    log_ax.set_ylabel("log(grating score)")
    log_ax.legend()
    log_ax.grid(alpha=0.25)

    brightness_frame_x: list[float] = []
    brightness_frame_y: list[float] = []
    coordinate = str(MODE_BY_ID[mode_id]["coordinate"])
    for placement in placements:
        for frame_value in list(as_dict(placement).get("frames") or []):
            frame = as_dict(frame_value)
            brightness_frame_x.append(
                float(as_dict(frame["modal_coordinates_um"])[coordinate])
            )
            brightness_frame_y.append(
                float(as_dict(frame["analysis"])["brightness_excess_score"])
            )
    brightness_ax.scatter(
        brightness_frame_x,
        brightness_frame_y,
        s=16,
        alpha=0.35,
        label="individual frames",
    )
    brightness_ax.errorbar(
        x, brightness_y, yerr=brightness_mad, fmt="o", capsize=3, label="placement median +/- MAD"
    )
    add_fit_curves(brightness_ax, x_curve, brightness_fits)
    brightness_ax.set_title("ROI brightness excess above border median")
    brightness_ax.set_xlabel("Actual modal displacement (um)")
    brightness_ax.set_ylabel("Mean positive excess (graylevel)")
    brightness_ax.legend()
    brightness_ax.grid(alpha=0.25)

    for fit_name, style in (("quadratic", "--"), ("gaussian", "-.")):
        fit = as_dict(brightness_fits.get(fit_name))
        if fit.get("ok"):
            brightness_residual_ax.plot(
                x,
                fit["residuals"],
                style,
                marker="o",
                label=fit_label(fit_name, fit),
            )
    brightness_residual_ax.axhline(0.0, color="0.5", linewidth=1)
    brightness_residual_ax.set_title("Brightness-excess fit residuals")
    brightness_residual_ax.set_xlabel("Actual modal displacement (um)")
    brightness_residual_ax.set_ylabel("Measured - fitted graylevel")
    brightness_residual_ax.legend()
    brightness_residual_ax.grid(alpha=0.25)

    readback_ax.scatter(requested, x, c=sequence, cmap="viridis")
    limits = [min(float(np.min(requested)), float(np.min(x))), max(float(np.max(requested)), float(np.max(x)))]
    readback_ax.plot(limits, limits, ":", color="0.5", label="requested = read back")
    readback_ax.set_title("Commanded versus measured modal position")
    readback_ax.set_xlabel("Requested modal displacement (um)")
    readback_ax.set_ylabel("Actual modal displacement (um)")
    readback_ax.legend()
    readback_ax.grid(alpha=0.25)

    off_keys = [key for key in ("z_common_um", "z_differential_um", "y_common_um", "y_differential_um") if key != MODE_BY_ID[mode_id]["coordinate"]]
    for key in off_keys:
        leakage_ax.plot(sequence, [float(as_dict(value["modal_coordinates_um"])[key]) for value in placements], marker="o", label=key.replace("_um", ""))
    leakage_ax.axhline(0.0, color="0.5", linewidth=1)
    leakage_ax.set_title("Unintended off-mode readback")
    leakage_ax.set_xlabel("Placement acquisition order")
    leakage_ax.set_ylabel("Off-mode displacement (um)")
    leakage_ax.legend()
    leakage_ax.grid(alpha=0.25)

    fig.suptitle(
        "Measured points are primary. Gaussian B + A exp(-(d-mu)^2/(2 sigma^2)); quadratic is only a local smooth-peak approximation.",
        fontsize=11,
    )
    path = Path(str(state["evidence_dir"])) / "reports" / f"{mode_id}_profile.png"
    fig.savefig(path, dpi=150)
    plt.close(fig)
    write_json_atomic(data, path.with_suffix(".json"))
    return path


def add_fit_curves(axis: Any, x_curve: Any, fits: JsonDict) -> None:
    import numpy as np

    quadratic = as_dict(fits.get("quadratic"))
    if quadratic.get("ok"):
        params = as_dict(quadratic["parameters"])
        axis.plot(x_curve, params["a"] * x_curve**2 + params["b"] * x_curve + params["c"], "--", label=fit_label("quadratic", quadratic))
    gaussian = as_dict(fits.get("gaussian"))
    if gaussian.get("ok"):
        params = as_dict(gaussian["parameters"])
        axis.plot(x_curve, offset_gaussian(np.asarray(x_curve), params["background"], params["amplitude"], params["mu_um"], params["sigma_um"]), "-.", label=fit_label("gaussian", gaussian))


def fit_label(name: str, fit: JsonDict) -> str:
    return (
        f"{name} fit (RMS {float(fit['residual_rms']):.3g}, "
        f"max |residual| {float(fit['maximum_absolute_residual']):.3g})"
    )


def render_combined_report(state: JsonDict) -> Path | None:
    measured = [spec for spec in MODE_SPECS if any(str(as_dict(value).get("mode_id")) == spec["id"] for value in state_placements(state))]
    if not measured:
        return None
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    fig, axes = plt.subplots(2, 2, figsize=(14, 10), constrained_layout=True)
    for axis, spec in zip(axes.flat, MODE_SPECS):
        data = mode_profile_data(state, str(spec["id"]))
        placements = list(data["placements"])
        if not placements:
            axis.set_title(f"{spec['label']} - not yet measured")
            axis.axis("off")
            continue
        x = np.asarray([float(value["actual_modal_um"]) for value in placements])
        y = np.asarray([float(value["grating_score"]) for value in placements])
        mad = np.asarray([float(value["grating_score_mad"]) for value in placements])
        axis.errorbar(x, y, yerr=mad, fmt="o", capsize=2, label="measured")
        add_fit_curves(axis, np.linspace(float(np.min(x)), float(np.max(x)), 400), as_dict(data["fits"]))
        axis.set_title(str(spec["label"]))
        axis.set_xlabel("Actual modal displacement (um)")
        axis.set_ylabel("Optimizer primary local high-pass score")
        axis.grid(alpha=0.25)
        axis.legend(fontsize=8)
    fig.suptitle("Common/differential measured profiles - fits are visual diagnostics, not model verdicts")
    path = Path(str(state["evidence_dir"])) / "reports" / "combined_profile_comparison.png"
    fig.savefig(path, dpi=150)
    plt.close(fig)
    return path


def open_setup_ui(image_path: str) -> JsonDict:
    return run_ui_subprocess({"mode": "setup", "image_path": image_path})


def run_ui_subprocess(request: JsonDict) -> JsonDict:
    with tempfile.TemporaryDirectory(prefix="cleanroom_optical_evaluation_ui_") as temp_dir:
        request_path = Path(temp_dir) / "request.json"
        result_path = Path(temp_dir) / "result.json"
        request_path.write_text(json.dumps(request, indent=2), encoding="utf-8")
        subprocess.run(
            [sys.executable, str(Path(__file__)), "--ui", str(request_path), str(result_path)],
            check=True,
        )
        if not result_path.is_file():
            raise ValueError("optical-evaluation UI exited without a result")
        return as_dict(json.loads(result_path.read_text(encoding="utf-8")))


def run_ui(request: JsonDict) -> JsonDict:
    mode = str(request.get("mode") or "")
    if mode == "setup":
        return run_setup_ui(request)
    if mode == "review":
        return run_review_ui(request)
    if mode == "restoration_verification":
        return run_restoration_verification_ui(request)
    raise ValueError("unsupported optical-evaluation UI mode")


def run_setup_ui(request: JsonDict) -> JsonDict:
    import tkinter as tk
    from tkinter import messagebox, ttk

    import cv2

    gray = optical.read_gray(Path(required_text(request, "image_path")))
    root = tk.Tk()
    root.title("Cleanroom optical profile evaluation")
    root.geometry("1260x880")
    root.lift()
    root.attributes("-topmost", True)
    root.after(200, lambda: root.attributes("-topmost", False))
    result: JsonDict = {"cancelled": True}

    display_width = min(880, int(gray.shape[1]))
    scale = display_width / float(gray.shape[1])
    display_height = max(1, round(gray.shape[0] * scale))
    display = cv2.resize(gray, (display_width, display_height), interpolation=cv2.INTER_AREA)
    ok, encoded = cv2.imencode(".png", display)
    if not ok:
        raise ValueError("could not encode evaluation setup preview")
    photo = tk.PhotoImage(data=base64.b64encode(encoded.tobytes()))

    outer = ttk.Frame(root, padding=10)
    outer.pack(fill="both", expand=True)
    canvas = tk.Canvas(outer, width=display_width, height=display_height, bg="#11151d", highlightthickness=1)
    canvas.grid(row=0, column=0, sticky="nsew")
    canvas.create_image(0, 0, image=photo, anchor="nw")
    panel = ttk.Frame(outer, padding=(12, 0, 0, 0))
    panel.grid(row=0, column=1, sticky="nsew")

    ttk.Label(panel, text="Measured Gaussian-vs-quadratic diagnostic", font=("TkDefaultFont", 12, "bold")).pack(anchor="w")
    ttk.Label(panel, text="Draw one ROI around the grating light. Enter scan ranges from machine knowledge; no physical range is assumed.", wraplength=320, justify="left").pack(anchor="w", pady=(4, 10))
    ttk.Label(
        panel,
        text=(
            "Plots show measured local high-pass score and measured ROI-border "
            "brightness excess; neither is calibrated optical power. Differential "
            "d=(ball1-ball2)/2, so 2d is a signed coordinate difference, not a "
            "commissioned physical-separation sign."
        ),
        wraplength=320,
        justify="left",
        foreground="#555555",
    ).pack(anchor="w", pady=(0, 10))
    entries: dict[str, Any] = {}
    for key, label_text in (
        ("common_half_range_um", "Common half-range (um)"),
        ("common_increment_um", "Common increment (um)"),
        ("differential_half_range_um", "Differential half-range (um)"),
        ("differential_increment_um", "Differential increment (um)"),
    ):
        ttk.Label(panel, text=label_text).pack(anchor="w")
        entries[key] = ttk.Entry(panel)
        entries[key].pack(fill="x", pady=(0, 6))
    confirmed = tk.BooleanVar(value=False)
    ttk.Checkbutton(panel, text="I confirm the current pose is a good alignment and is the scan centre.", variable=confirmed).pack(anchor="w", pady=(6, 8))
    ttk.Label(panel, text=f"Requirements: increments >= {MIN_INCREMENT_UM:g} um, exactly divisible ranges, >= {MIN_STEPS_PER_ARM} increments/arm, {FRAMES_PER_PLACEMENT} frames/placement, {MAX_PLACEMENTS} placement ceiling. Machine X remains fixed.", wraplength=320, justify="left", foreground="#555555").pack(anchor="w", pady=(0, 8))

    boxes: list[tuple[float, float, float, float]] = []
    drag_start: tuple[float, float] | None = None
    active_rectangle: int | None = None

    def press(event: Any) -> None:
        nonlocal drag_start, active_rectangle
        boxes.clear()
        canvas.delete("roi")
        drag_start = (float(event.x), float(event.y))
        active_rectangle = canvas.create_rectangle(event.x, event.y, event.x, event.y, outline="#00ffff", width=2, tags="roi")

    def drag(event: Any) -> None:
        if drag_start is not None and active_rectangle is not None:
            canvas.coords(active_rectangle, drag_start[0], drag_start[1], event.x, event.y)

    def release(event: Any) -> None:
        nonlocal drag_start, active_rectangle
        if drag_start is None:
            return
        x1, x2 = sorted((drag_start[0], float(event.x)))
        y1, y2 = sorted((drag_start[1], float(event.y)))
        drag_start = None
        active_rectangle = None
        if (x2 - x1) / scale >= optical.MIN_ROI_SIZE_PX and (y2 - y1) / scale >= optical.MIN_ROI_SIZE_PX:
            boxes[:] = [(x1 / scale, y1 / scale, x2 / scale, y2 / scale)]
        else:
            canvas.delete("roi")

    def submit() -> None:
        if len(boxes) != 1:
            messagebox.showerror("ROI required", "Draw one valid grating-light ROI.")
            return
        setup: JsonDict = {"cancelled": False, "confirmed_good_alignment": bool(confirmed.get())}
        try:
            for key, entry in entries.items():
                setup[key] = float(entry.get())
            setup["rois"] = {"grating_spot_roi": dict(zip(("x1", "y1", "x2", "y2"), boxes[0]))}
            validate_setup(setup)
        except Exception as exc:  # noqa: BLE001 - show validation without closing UI.
            messagebox.showerror("Invalid evaluation setup", str(exc))
            return
        result.clear()
        result.update(setup)
        root.destroy()

    canvas.bind("<ButtonPress-1>", press)
    canvas.bind("<B1-Motion>", drag)
    canvas.bind("<ButtonRelease-1>", release)
    ttk.Button(panel, text="Reset ROI", command=lambda: (boxes.clear(), canvas.delete("roi"))).pack(fill="x", pady=4)
    ttk.Button(panel, text="Start measured evaluation", command=submit).pack(fill="x", pady=(12, 4))
    ttk.Button(panel, text="Cancel", command=root.destroy).pack(fill="x", pady=4)
    root.protocol("WM_DELETE_WINDOW", root.destroy)
    root.mainloop()
    return result


def run_review_ui(request: JsonDict) -> JsonDict:
    import tkinter as tk
    from tkinter import messagebox, ttk

    root = tk.Tk()
    root.title(f"Optical profile review - {request.get('mode_label')}")
    root.geometry("1280x920")
    root.lift()
    root.attributes("-topmost", True)
    root.after(200, lambda: root.attributes("-topmost", False))
    result: JsonDict = {"action": "cancel"}
    report = tk.PhotoImage(file=required_text(request, "report_path"))
    max_width, max_height = 1220, 790
    factor = max(1, math.ceil(max(report.width() / max_width, report.height() / max_height)))
    shown = report.subsample(factor, factor) if factor > 1 else report
    panel = ttk.Frame(root, padding=8)
    panel.pack(fill="both", expand=True)
    ttk.Label(panel, image=shown).pack(fill="both", expand=True)
    controls = ttk.Frame(panel)
    controls.pack(fill="x", pady=(6, 0))
    ttk.Label(controls, text=f"Measured {int(request.get('placement_count') or 0)}/{int(request.get('maximum_placements') or 0)} placements. Fits are descriptive only.").pack(side="left")
    extension = ttk.Entry(controls, width=12)
    extension.pack(side="right", padx=4)
    ttk.Label(controls, text="New symmetric half-range (um):").pack(side="right")

    def choose(action: str) -> None:
        if action == "extend":
            try:
                new_range = float(extension.get())
                current_range = float(request["current_half_range_um"])
                increment = float(request["increment_um"])
                if not math.isfinite(new_range) or new_range <= current_range:
                    raise ValueError("new half-range must be larger than the current half-range")
                steps = new_range / increment
                if not math.isclose(steps, round(steps), rel_tol=0.0, abs_tol=1e-9):
                    raise ValueError("new half-range must be exactly divisible by the existing increment")
                additional_steps = int(round(steps - current_range / increment))
                projected = int(request["planned_total_placements"]) + 2 * additional_steps + 2
                if projected > int(request["maximum_placements"]):
                    raise ValueError(
                        f"extension would require {projected} placements, above the ceiling"
                    )
                result["new_half_range_um"] = new_range
            except (KeyError, TypeError, ValueError) as exc:
                messagebox.showerror("Invalid extension", str(exc))
                return
        result["action"] = action
        root.destroy()

    buttons = ttk.Frame(panel)
    buttons.pack(fill="x", pady=(6, 0))
    ttk.Button(buttons, text="Accept profile and continue", command=lambda: choose("accept")).pack(side="left", padx=4)
    ttk.Button(buttons, text="Extend symmetrically", command=lambda: choose("extend")).pack(side="left", padx=4)
    ttk.Button(buttons, text="Cancel and return to start", command=lambda: choose("cancel")).pack(side="right", padx=4)
    root.protocol("WM_DELETE_WINDOW", lambda: choose("cancel"))
    root.mainloop()
    return result


def run_restoration_verification_ui(request: JsonDict) -> JsonDict:
    import tkinter as tk
    from tkinter import ttk

    restoration = as_dict(request.get("restoration"))
    requested = as_dict(restoration.get("requested_pose"))
    observed = as_dict(restoration.get("observed_pose"))
    errors = as_dict(restoration.get("error_um"))
    root = tk.Tk()
    root.title("Optical evaluation - verify restored start pose")
    root.geometry("800x410")
    root.lift()
    root.attributes("-topmost", True)
    root.after(200, lambda: root.attributes("-topmost", False))
    result: JsonDict = {"action": "reject"}
    panel = ttk.Frame(root, padding=14)
    panel.pack(fill="both", expand=True)
    ttk.Label(
        panel,
        text="Confirm the restored starting-pose readbacks",
        font=("TkDefaultFont", 13, "bold"),
    ).pack(anchor="w")
    ttk.Label(
        panel,
        text=(
            "Completion is blocked until you review these fresh readbacks. "
            "No numerical tolerance is assumed because one has not been "
            "commissioned for these stages. Rejecting stops with no further motion."
        ),
        wraplength=760,
        justify="left",
    ).pack(anchor="w", pady=(6, 12))
    table = ttk.Treeview(
        panel,
        columns=("stage", "requested", "observed", "error"),
        show="headings",
        height=4,
    )
    for key, label, width in (
        ("stage", "Stage", 120),
        ("requested", "Start target (um)", 190),
        ("observed", "Fresh readback (um)", 190),
        ("error", "Readback - start (um)", 210),
    ):
        table.heading(key, text=label)
        table.column(key, anchor="e" if key != "stage" else "w", width=width)
    for stage in AXIS_ORDER:
        table.insert(
            "",
            "end",
            values=(
                stage,
                f"{finite_float(requested.get(stage), stage):.6f}",
                f"{finite_float(observed.get(stage), stage):.6f}",
                f"{finite_float(errors.get(stage), stage):+.6f}",
            ),
        )
    table.pack(fill="x")
    ttk.Label(
        panel,
        text="Machine X was fixed; displayed axes are Z1, Y1, Z2, Y2 in machine coordinates.",
    ).pack(anchor="w", pady=(8, 12))

    def choose(action: str) -> None:
        result["action"] = action
        root.destroy()

    buttons = ttk.Frame(panel)
    buttons.pack(fill="x")
    ttk.Button(
        buttons,
        text="Confirm restored readbacks",
        command=lambda: choose("confirm"),
    ).pack(side="left")
    ttk.Button(
        buttons,
        text="Reject - enter error path",
        command=lambda: choose("reject"),
    ).pack(side="right")
    root.protocol("WM_DELETE_WINDOW", lambda: choose("reject"))
    root.mainloop()
    return result


def record_restoration_readback(state: JsonDict) -> None:
    restoration = as_dict(state.get("restoration"))
    if not restoration or restoration.get("observed_pose"):
        return
    observed = stage_pose(as_dict(state["last_machine_positions_um"]))
    requested = as_dict(state["origin_pose"])
    restoration["recorded_at_utc"] = utc_now_text()
    restoration["observed_pose"] = observed
    restoration["error_um"] = {
        stage: float(observed[stage]) - float(requested[stage]) for stage in AXIS_ORDER
    }


def handle_restoration_review(state: JsonDict, params: JsonDict) -> None:
    record_restoration_readback(state)
    restoration = as_dict(state.get("restoration"))
    if not restoration.get("observed_pose"):
        raise ValueError("restoration review has no fresh machine readback")
    injected = as_dict(params.get("review_result"))
    if injected:
        params["review_result"] = None
        result = injected
    else:
        result = run_ui_subprocess(
            {"mode": "restoration_verification", "restoration": restoration}
        )
    action = str(result.get("action") or "reject")
    restoration["reviewed_at_utc"] = utc_now_text()
    restoration["operator_action"] = action
    append_event(
        state,
        {
            "record_type": "restoration_readback_review",
            "recorded_at_utc": utc_now_text(),
            "action": action,
            "restoration": restoration,
        },
    )
    if action == "confirm":
        restoration["operator_confirmed"] = True
        state["phase"] = str(restoration["intended_outcome"])
        return
    if action == "reject":
        restoration["operator_confirmed"] = False
        state["status"] = "error"
        state["phase"] = "restoration_failed"
        return
    raise ValueError("restoration review action must be confirm or reject")


def finalize_session(state: JsonDict, status: str) -> None:
    if state.get("status") in {"complete", "cancelled"}:
        return
    record_restoration_readback(state)
    if as_dict(state.get("restoration")).get("operator_confirmed") is not True:
        raise ValueError("evaluation cannot finish without confirmed restoration readbacks")
    for spec in MODE_SPECS:
        if any(str(as_dict(value).get("mode_id")) == spec["id"] for value in state_placements(state)):
            render_mode_report(state, str(spec["id"]))
    render_combined_report(state)
    state["status"] = status
    state["completed_at_utc"] = utc_now_text()
    append_event(state, {"record_type": "evaluation_session_finished", "recorded_at_utc": utc_now_text(), "status": status, "restoration": state.get("restoration")})


def export_tabular_evidence(state: JsonDict) -> None:
    root = Path(str(state["evidence_dir"])) / "tables"
    placements = state_placements(state)
    frames = [as_dict(frame) for placement in placements for frame in list(as_dict(placement).get("frames") or [])]
    write_json_atomic(placements, root / "placements.json")
    write_json_atomic(frames, root / "frames.json")
    placement_fields = [
        "sequence", "recorded_at_utc", "mode_id", "requested_modal_um", "actual_modal_um",
        "differential_coordinate_difference_change_um",
        "physical_separation_sign_commissioned",
        "grating_score", "grating_score_mad", "brightness_excess_score",
        "brightness_excess_score_mad",
        "roi_mean", "roi_sum", "roi_std", "roi_min", "roi_max",
        "maximum_absolute_off_mode_um", "representative_image_path",
    ]
    with (root / "placements.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=placement_fields)
        writer.writeheader()
        for value in placements:
            row = {key: as_dict(value).get(key) for key in placement_fields}
            stats = as_dict(as_dict(value).get("roi_pixel_statistics_median"))
            for output_key, stat_key in (
                ("roi_mean", "mean"),
                ("roi_sum", "sum"),
                ("roi_std", "std"),
                ("roi_min", "min"),
                ("roi_max", "max"),
            ):
                row[output_key] = stats.get(stat_key)
            writer.writerow(row)
    frame_fields = [
        "recorded_at_utc", "saved_image_path", "mode_id", "requested_modal_um",
        "actual_modal_um", "grating_score", "brightness_excess_score",
        "roi_mean", "roi_sum", "roi_std",
        "roi_min", "roi_max", "camera_exposure", "illu_coax", "illu_1", "illu_2",
    ]
    with (root / "frames.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=frame_fields)
        writer.writeheader()
        for frame in frames:
            meta = as_dict(frame.get("meta"))
            mode_id = require_mode_id(meta.get("mode_id"))
            coordinate = str(MODE_BY_ID[mode_id]["coordinate"])
            stats = as_dict(frame.get("roi_pixel_statistics"))
            analog = as_dict(frame.get("analog_readbacks"))
            writer.writerow(
                {
                    "recorded_at_utc": frame.get("recorded_at_utc"),
                    "saved_image_path": frame.get("saved_image_path"),
                    "mode_id": mode_id,
                    "requested_modal_um": meta.get("requested_modal_um"),
                    "actual_modal_um": as_dict(frame.get("modal_coordinates_um")).get(coordinate),
                    "grating_score": as_dict(frame.get("analysis")).get("grating_score"),
                    "brightness_excess_score": as_dict(frame.get("analysis")).get(
                        "brightness_excess_score"
                    ),
                    "roi_mean": stats.get("mean"),
                    "roi_sum": stats.get("sum"),
                    "roi_std": stats.get("std"),
                    "roi_min": stats.get("min"),
                    "roi_max": stats.get("max"),
                    "camera_exposure": analog.get("camera_exposure"),
                    "illu_coax": analog.get("illu_coax"),
                    "illu_1": analog.get("illu_1"),
                    "illu_2": analog.get("illu_2"),
                }
            )


def write_manifest(state: JsonDict) -> None:
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "record_type": "cleanroom_optical_optimization_evaluation_manifest",
        "session_id": state["session_id"],
        "status": state["status"],
        "started_at_utc": state["started_at_utc"],
        "completed_at_utc": state.get("completed_at_utc"),
        "configuration": state["configuration"],
        "rois": state["rois"],
        "placement_count": len(state_placements(state)),
        "frame_count": int(state.get("frame_counter") or 0),
        "interpretation_limits": [
            "camera-derived grating score is not calibrated optical power",
            "the optimizer primary is a local high-pass residual score; brightness excess is reported separately in graylevels",
            "one-dimensional modal profiles do not prove a separable four-dimensional coupling",
            "quadratic and offset-Gaussian fits are descriptive and never control motion",
            "positive differential means ball-1 coordinate increases while ball-2 coordinate decreases; physical separation sign is not commissioned",
        ],
        "restoration": state.get("restoration"),
    }
    write_json_atomic(manifest, Path(str(state["evidence_dir"])) / "manifest.json")


def response(action: str, status: str, *, move_count: int = 0, **values: Any) -> JsonDict:
    return {"schema_version": SCHEMA_VERSION, "ok": True, "action": action, "status": status, "move_count": move_count, **values}


def response_context(state: JsonDict) -> JsonDict:
    return {
        "current_mode_id": current_mode_id(state, allow_finished=True),
        "placement_count": len(state_placements(state)),
        "maximum_placements": MAX_PLACEMENTS,
    }


def current_mode_id(state: JsonDict, *, allow_finished: bool = False) -> str | None:
    index = int(state.get("current_mode_index") or 0)
    if index >= len(MODE_SPECS):
        if allow_finished:
            return None
        raise ValueError("all evaluation modes are already complete")
    return str(MODE_SPECS[index]["id"])


def current_mode_state(state: JsonDict) -> JsonDict:
    index = int(state.get("current_mode_index") or 0)
    values = list(state.get("mode_states") or [])
    if index not in range(len(values)):
        raise ValueError("current evaluation mode index is invalid")
    return as_dict(values[index])


def state_queue(state: JsonDict) -> list[JsonDict]:
    queue = state.setdefault("queue", [])
    if not isinstance(queue, list):
        raise ValueError("evaluation queue is malformed")
    return queue


def state_placements(state: JsonDict) -> list[JsonDict]:
    placements = state.setdefault("placements", [])
    if not isinstance(placements, list):
        raise ValueError("evaluation placements are malformed")
    return placements


def append_event(state: JsonDict, event: JsonDict) -> None:
    path = Path(str(state["evidence_dir"])) / "events.jsonl"
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(event, sort_keys=True) + "\n")


def evidence_frame_path(state: JsonDict, index: int, purpose: str) -> Path:
    safe = "".join(ch if ch.isalnum() else "_" for ch in purpose).strip("_") or "placement"
    return Path(str(state["evidence_dir"])) / "frames" / f"{index:05d}_{safe}.bmp"


def load_state(params: JsonDict) -> JsonDict:
    path = Path(required_text(params, "state_path"))
    if not path.is_file():
        raise FileNotFoundError(f"optical evaluation state was not found at {path}")
    state = as_dict(json.loads(path.read_text(encoding="utf-8")))
    validate_session_state(state)
    return state


def persist_state(state: JsonDict, params: JsonDict) -> None:
    validate_session_state(state)
    write_json_atomic(state, Path(required_text(params, "state_path")))
    write_json_atomic(state, Path(str(state["evidence_dir"])) / "session.json")
    export_tabular_evidence(state)
    write_manifest(state)


def validate_session_state(state: JsonDict) -> None:
    if optical.exact_integer(state.get("schema_version"), "state.schema_version") != SCHEMA_VERSION:
        raise ValueError("evaluation state uses an incompatible schema")
    if str(state.get("record_type") or "") != RECORD_TYPE:
        raise ValueError("evaluation state has the wrong record type")
    if str(state.get("status") or "") not in {
        "running",
        "complete",
        "cancelled",
        "error",
    }:
        raise ValueError("evaluation state has an invalid status")
    if str(state.get("phase") or "") not in {
        "scan",
        "mode_review",
        "restoration_review",
        "restoration_failed",
        "complete",
        "cancelled",
    }:
        raise ValueError("evaluation state has an invalid phase")
    configuration = as_dict(state.get("configuration"))
    if tuple(configuration.get("axis_order") or ()) != AXIS_ORDER:
        raise ValueError("persisted evaluation axis order is incompatible")
    if tuple(configuration.get("mode_order") or ()) != tuple(value["id"] for value in MODE_SPECS):
        raise ValueError("persisted evaluation mode order is incompatible")
    if optical.exact_integer(
        configuration.get("frames_per_placement"),
        "configuration.frames_per_placement",
    ) != FRAMES_PER_PLACEMENT:
        raise ValueError("persisted evaluation frame count is incompatible")
    if optical.exact_integer(
        configuration.get("maximum_placements"),
        "configuration.maximum_placements",
    ) != MAX_PLACEMENTS:
        raise ValueError("persisted evaluation placement ceiling is incompatible")
    if optical.exact_integer(
        configuration.get("score_definition_version"),
        "configuration.score_definition_version",
    ) != optical.SCORE_DEFINITION_VERSION:
        raise ValueError("persisted evaluation score definition is incompatible")
    if str(configuration.get("primary_score_id") or "") != optical.PRIMARY_SCORE_ID:
        raise ValueError("persisted evaluation primary score is incompatible")
    if (
        str(configuration.get("brightness_excess_score_id") or "")
        != optical.BRIGHTNESS_EXCESS_SCORE_ID
    ):
        raise ValueError("persisted evaluation brightness score is incompatible")
    if configuration.get("physical_separation_sign_commissioned") is not False:
        raise ValueError("evaluation must not claim a commissioned separation sign")
    if len(state_placements(state)) > MAX_PLACEMENTS:
        raise ValueError("evaluation state exceeds the placement ceiling")
    mode_index = optical.exact_integer(state.get("current_mode_index"), "state.current_mode_index")
    if not 0 <= mode_index <= len(MODE_SPECS):
        raise ValueError("evaluation state has an invalid current mode index")
    if optical.exact_integer(state.get("frame_counter"), "state.frame_counter") < 0:
        raise ValueError("evaluation state has an invalid frame counter")
    stage_pose(as_dict(state.get("original_machine_positions_um")))
    stage_pose(as_dict(state.get("last_machine_positions_um")))
    origin = as_dict(state.get("origin_pose"))
    if set(origin) != set(AXIS_ORDER):
        raise ValueError("persisted evaluation origin has the wrong axes")
    for stage in AXIS_ORDER:
        finite_float(origin.get(stage), f"origin_pose.{stage}")
    restoration = as_dict(state.get("restoration"))
    if restoration:
        if str(restoration.get("intended_outcome") or "") not in {
            "complete",
            "cancelled",
        }:
            raise ValueError("persisted restoration outcome is invalid")
        requested = as_dict(restoration.get("requested_pose"))
        if set(requested) != set(AXIS_ORDER):
            raise ValueError("persisted restoration target has the wrong axes")
        for stage in AXIS_ORDER:
            finite_float(requested.get(stage), f"restoration.requested_pose.{stage}")
    mode_states = list(state.get("mode_states") or [])
    if [as_dict(value).get("mode_id") for value in mode_states] != [value["id"] for value in MODE_SPECS]:
        raise ValueError("persisted evaluation mode states are incompatible")
    for value in mode_states:
        mode_state = as_dict(value)
        if optical.exact_integer(
            mode_state.get("extension_count"),
            f"{mode_state.get('mode_id')}.extension_count",
        ) < 0:
            raise ValueError("persisted evaluation extension count is invalid")
        validate_range(float(mode_state["half_range_um"]), float(mode_state["increment_um"]), str(mode_state["mode_id"]))
        for displacement in list(mode_state.get("pending_displacements_um") or []):
            finite_float(displacement, "pending modal displacement")
    for operation_value in [*state_queue(state), state.get("pending_operation")]:
        operation = as_dict(operation_value)
        if not operation:
            continue
        if operation.get("kind") == "move":
            if str(operation.get("stage") or "") not in ALLOWED_ALIGNMENT_STAGES:
                raise ValueError("persisted evaluation move uses a stage outside the allowlist")
            finite_float(operation.get("target_um"), "persisted target_um")
        elif operation.get("kind") == "sample":
            if optical.exact_integer(
                operation.get("frame_count"),
                "persisted evaluation sample frame_count",
            ) not in range(FRAMES_PER_PLACEMENT):
                raise ValueError("persisted evaluation sample frame count is invalid")
        else:
            raise ValueError("persisted evaluation operation kind is invalid")


def write_json_atomic(payload: Any, path_value: Any) -> None:
    if not path_value:
        return
    path = Path(str(path_value))
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")
    temp.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    for attempt in range(ATOMIC_REPLACE_ATTEMPTS):
        try:
            os.replace(temp, path)
            return
        except PermissionError:
            if attempt + 1 >= ATOMIC_REPLACE_ATTEMPTS:
                raise
            import time

            time.sleep(ATOMIC_REPLACE_RETRY_SECONDS)


def resolved_image_path(params: JsonDict) -> Path:
    path = Path(required_text(params, "image_path"))
    if not path.is_absolute():
        path = Path.cwd() / path
    if not path.is_file():
        raise FileNotFoundError(f"optical evaluation image was not found at {path}")
    return path


def machine_positions_from_params(params: JsonDict) -> JsonDict:
    return optical.machine_positions_from_params(params)


def stage_pose(machine_positions: JsonDict) -> JsonDict:
    return optical.stage_pose(machine_positions)


def stage_position(machine_positions: JsonDict, stage: str) -> float:
    return optical.stage_position(machine_positions, stage)


def require_schema(params: JsonDict) -> int:
    requested = optical.exact_integer(params.get("schema_version"), "schema_version")
    if requested != SCHEMA_VERSION:
        raise ValueError(
            f"schema_version must be {SCHEMA_VERSION}; older optical-evaluation schemas are retired"
        )
    return requested


def require_mode_id(value: Any) -> str:
    mode_id = str(value or "")
    if mode_id not in MODE_BY_ID:
        raise ValueError(f"unknown evaluation mode {mode_id!r}")
    return mode_id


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


if __name__ == "__main__":  # pragma: no cover - interactive boundary.
    if len(sys.argv) == 4 and sys.argv[1] == "--ui":
        request_path = Path(sys.argv[2])
        result_path = Path(sys.argv[3])
        request = as_dict(json.loads(request_path.read_text(encoding="utf-8")))
        result_path.write_text(json.dumps(run_ui(request), indent=2), encoding="utf-8")
    else:
        print(json.dumps(dispatch(as_dict(json.loads(sys.stdin.read() or "{}"))), indent=2))
