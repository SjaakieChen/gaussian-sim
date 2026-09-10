"""Unified post-placement optical optimizer for TMPython/YASE.

The generated YASE sequence owns every stage command, wait, fresh readback,
and camera grab.  This module owns one versioned session, one shared UI, the
measured grating-light score, and a registry of serializable optimization
strategies.  Machine X is fixed; strategies operate only on ``Z1/Y1/Z2/Y2``.

This remains an experimental, separately invoked commissioning tool.  Local
tests and simulations are not physical machine commissioning evidence.
"""

from __future__ import annotations

import base64
import copy
import csv
import hashlib
import json
import math
import os
import shutil
import statistics
import subprocess
import sys
from standard_cleanroom_run_storage import temporary_directory
import traceback
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import cleanroom_optical_strategies as strategies

try:  # pragma: no cover - available only in the machine TMPython environment.
    from tmpython.statement import TMPythonStatementJ
except ModuleNotFoundError:  # pragma: no cover - repository-test fallback.

    class TMPythonStatementJ:  # type: ignore[no-redef]
        pass


JsonDict = dict[str, Any]

SCHEMA_VERSION = 12
PROCEDURE_TYPE = "optical_optimization"
CAMERA_ID = "CAM_12"
PRE_POSITION_FILENAME = "optical_optimization_pre_position.json"
BEST_POSITION_FILENAME = "optical_optimization_best_position.json"
ACTUAL_START_POSITION_FILENAME = "actual_start_position.json"
FINAL_ENDPOINT_SCORE_FILENAME = "final_endpoint_score.json"
PRE_POSITION_RECORD_TYPE = "cleanroom_optical_optimization_pre_position"
BEST_POSITION_RECORD_TYPE = "cleanroom_optical_optimization_best_position"
ACTUAL_START_POSITION_RECORD_TYPE = "cleanroom_optical_optimization_actual_start_position"
FINAL_ENDPOINT_SCORE_RECORD_TYPE = "cleanroom_optical_optimization_final_endpoint_score"
START_CHOICE_CURRENT = "current"
START_CHOICE_SAVED = "saved"
ROI_SOURCE_OPERATOR = "operator_drawn"
ROI_SOURCE_SAVED_DEFAULT = "saved_run_default"
SCORE_DEFINITION_VERSION = 3
PRIMARY_SCORE_ID = "roi_integrated_signal_counts_per_exposure"
FRAMES_PER_SAMPLE = strategies.FRAMES_PER_SAMPLE
FINAL_ENDPOINT_FRAME_COUNT = FRAMES_PER_SAMPLE
FINALIST_MAX_POSES = 3
FINALIST_REPEATS_PER_POSE = 2
FINALIST_TIE_FAMILYWISE_ALPHA = 0.05
FINALIST_TIE_PAIR_COUNT = FINALIST_MAX_POSES * (FINALIST_MAX_POSES - 1) // 2
FINALIST_TIE_Z = statistics.NormalDist().inv_cdf(
    1.0 - FINALIST_TIE_FAMILYWISE_ALPHA / (2.0 * FINALIST_TIE_PAIR_COUNT)
)
LOW_FLUX_CENSOR_SIGMA = 3.0
MIN_POSITIVE_SCORE = math.nextafter(0.0, math.inf)
SETTING_READBACK_POLICY = (
    "fresh_finite_get_analog_out_before_each_grab_values_and_change_times_"
    "recorded_differences_are_diagnostic_only"
)
EXPOSURE_NORMALIZATION_POLICY = (
    "integrated_signal_divided_by_fresh_measured_exposure_equivalent_to_"
    "scaling_each_frame_to_the_initial_exposure"
)
SATURATION_RECOVERY_POLICY = (
    "halve_fresh_measured_exposure_on_saturated_roi_then_retry_same_pending_frame"
)
SATURATION_EXPOSURE_REDUCTION_FACTOR = 0.5
# Below this commissioned camera exposure the response becomes non-monotonic,
# so saturation recovery must stop reducing exposure at this floor.
MIN_OPTIMIZER_EXPOSURE = 50.0
MAX_SATURATION_EXPOSURE_REDUCTIONS = 16
SATURATION_EXPOSURE_SETTLE_MS = 50
ABORT_COUNTDOWN_MS = 3000
ROBUST_MAD_SCALE = 1.4826
OPTIMIZER_INITIAL_STEP_UM = strategies.STEP_SCHEDULE_UM[0]
OPTIMIZER_MIN_STEP_UM = strategies.STEP_SCHEDULE_UM[-1]
CURRENT_PANEL_HALF_SPAN_STEPS = 1.5
CURRENT_CELL_HALF_SPAN_STEPS = 0.5
HISTORY_BALL1_CENTER_LIMIT_UM = 1.0
HISTORY_PANEL_HALF_SPAN_UM = 1.5
HISTORY_OUTER_SCALE = 3.0
HISTORY_MAJOR_TICK_UM = 0.5
HISTORY_OUTLIER_OFFSET_UM = 0.22
HISTORY_MARKER_HALF_STEP_FACTOR = 0.5
BALL1_CENTER_CELL_BORDER_COLOR = "#ff5fd7"
BALL1_CENTER_CELL_BORDER_MIN_WIDTH_PX = 2.0
BALL1_CENTER_CELL_BORDER_MAX_WIDTH_PX = 7.0
BALL1_CENTER_CELL_BORDER_PX_PER_UM = 2.0
HISTORY_PANEL_SIZE_PX = 270.0
HISTORY_PLOT_MARGIN_X_PX = 70.0
HISTORY_PLOT_MARGIN_Y_PX = 60.0
HISTORY_CONTENT_MIN_WIDTH_PX = 1400.0
HISTORY_CONTENT_MIN_HEIGHT_PX = 1050.0
OPTIMIZER_AXIS_ORDER = (
    "Align_Z1",
    "Align_Y1",
    "Align_Z2",
    "Align_Y2",
)
# Commissioned from the operator's 2026-09-07 machine tolerance. Readbacks
# inside this per-axis band are the same physical endpoint for optimizer
# restore/recovery purposes; sub-resolution correction moves reduce
# repeatability instead of improving it.
OPTICAL_POSITION_TOLERANCE_UM = 0.2
POSITION_TOLERANCE_ARITHMETIC_EPSILON_UM = 1e-9
FINAL_RESTORE_NUMERIC_TOLERANCE_UM = OPTICAL_POSITION_TOLERANCE_UM
ALLOWED_ALIGNMENT_STAGES = frozenset(OPTIMIZER_AXIS_ORDER)
START_RESTORE_STAGE_ORDER = (
    "Camera_X",
    "Camera_Z",
    "Align_X1",
    "Align_Z1",
    "Align_X2",
    "Align_Z2",
    "Zoom",
    "Camera_Y",
    "Align_Y1",
    "Align_Y2",
)
ALLOWED_MACHINE_STAGES = frozenset(START_RESTORE_STAGE_ORDER)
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
ATOMIC_REPLACE_ATTEMPTS = 20
ATOMIC_REPLACE_RETRY_SECONDS = 0.05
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
LEGACY_OPTIMIZER_COMMANDED_SETTINGS = {
    **FIXED_OPTIMIZER_COMMANDED_SETTINGS,
    "camera_exposure": 1000.0,
}
# The universal template host owns the canonical durable copy of an active
# session in SQLite.  These private adapter keys let it pass that JSON document
# directly between otherwise unchanged TMPython calls while retaining the
# active file/evidence writes as compatibility projections.
STANDARD_PASSED_STATE_BRIDGE = True
PASSED_STATE_DOCUMENT_KEY = "_standard_cleanroom_state_document"
PASSED_STATE_BRIDGE_KEY = "_standard_cleanroom_state_bridge"


class CleanroomOpticalAlignmentStep(TMPythonStatementJ):
    """Single TMPython entry point shared by all optical strategies."""

    def run(self, params_in: JsonDict) -> JsonDict:
        try:
            return dispatch(params_in)
        except Exception as exc:  # noqa: BLE001 - machine boundary must return JSON.
            result = {
                "schema_version": SCHEMA_VERSION,
                "ok": False,
                "action": "error",
                "status": f"CleanroomOpticalAlignmentStep failed: {exc}",
                "move_count": 0,
                "traceback": traceback.format_exc(),
            }
            try:
                archive_failure(params_in, result)
            except Exception:  # noqa: BLE001,S110 - preserve the original error.
                pass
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
    archive_response(params, result)
    write_json_atomic(result, params.get("output_path"))
    return result


def start_session(params: JsonDict) -> JsonDict:
    image_path = resolved_image_path(params)
    machine_positions = validated_machine_positions_snapshot(
        machine_positions_from_params(params),
        "start machine positions",
    )
    live_start_readbacks = analog_readbacks_from_params(params)
    image = read_gray(image_path)
    run_id, run_root = run_context_from_params(params)
    saved_pre_position = load_run_pre_position(run_root, run_id, image.shape)
    saved_default_rois = saved_comparison_rois(saved_pre_position, image.shape)
    default_comparison_rois = saved_default_rois
    default_comparison_roi_source = (
        ROI_SOURCE_SAVED_DEFAULT
        if saved_default_rois is not None
        else ROI_SOURCE_OPERATOR
    )
    setup_result = as_dict(params.get("setup_result")) or open_setup_ui(
        image_path=str(image_path),
        run_id=run_id,
        current_start_pose=stage_pose(machine_positions),
        current_live_readbacks=live_start_readbacks,
        saved_pre_position=saved_pre_position,
        default_comparison_rois=default_comparison_rois,
        default_comparison_roi_source=default_comparison_roi_source,
    )
    if bool(setup_result.get("cancelled")):
        return response("cancelled", "operator cancelled before optical motion")

    algorithm_id = strategies.require_algorithm_id(setup_result.get("algorithm_id"))
    rois = validate_rois(as_dict(setup_result.get("rois")), image.shape)
    roi_source = comparison_roi_source(
        rois,
        default_comparison_rois,
        default_comparison_roi_source,
    )
    start_choice = require_start_choice(setup_result, saved_pre_position)
    commanded_settings = validated_commanded_settings(params)
    session_id = (
        datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
        + "_"
        + uuid.uuid4().hex[:8]
    )
    evidence_dir = run_root / "procedures" / PROCEDURE_TYPE / session_id
    for child in ("frames", "images", "tables"):
        (evidence_dir / child).mkdir(parents=True, exist_ok=False)
    strategy_seed = uuid.uuid4().hex
    pre_position_path = run_pre_position_path(run_root)
    if start_choice == START_CHOICE_CURRENT:
        selected_start_machine_positions = machine_positions
        selected_pre_position = None
    else:
        selected_pre_position = as_dict(saved_pre_position)
        selected_start_machine_positions = validated_machine_positions_snapshot(
            as_dict(selected_pre_position.get("machine_positions_um")),
            "selected optimization pre-position machine positions",
        )
    selected_start_pose = validated_optimizer_pose(
        stage_pose(selected_start_machine_positions),
        "selected optimization start",
    )
    start_record = {
        "schema_version": SCHEMA_VERSION,
        "record_type": "cleanroom_optical_optimization_session_start",
        "run_id": run_id,
        "procedure_id": session_id,
        "recorded_at_utc": utc_now_text(),
        "choice": start_choice,
        "pre_position_path": str(pre_position_path),
        "selected_start_pose_um": selected_start_pose,
        "selected_start_machine_positions_um": selected_start_machine_positions,
        "selected_pre_position": selected_pre_position,
        "invocation_machine_positions_um": machine_positions,
        "invocation_live_analog_readbacks": live_start_readbacks,
        "fixed_optimizer_commanded_settings": commanded_settings,
        "setup_image_sha256": sha256_file(image_path),
        "comparison_roi": {
            "source": roi_source,
            "matches_saved_run_default": roi_source == ROI_SOURCE_SAVED_DEFAULT,
            "saved_run_default_available": saved_default_rois is not None,
            "sha256": roi_sha256(rois),
            "rois": rois,
        },
        "restore_required": start_choice == START_CHOICE_SAVED
        and machine_snapshots_differ(
            selected_start_machine_positions,
            machine_positions,
        ),
    }
    start_record_path = evidence_dir / "optimization_start.json"
    start_record["session_record_path"] = str(start_record_path)
    write_json_atomic(start_record, start_record_path)
    state: JsonDict = {
        "schema_version": SCHEMA_VERSION,
        "record_type": "cleanroom_optical_optimization_session",
        "session_id": session_id,
        "procedure_id": session_id,
        "procedure_type": PROCEDURE_TYPE,
        "run_id": run_id,
        "run_evidence_dir": str(run_root),
        "started_at_utc": utc_now_text(),
        "completed_at_utc": None,
        "duration_seconds": None,
        "status": "running",
        "phase": "commit_start_position",
        "selection": {
            "algorithm_id": algorithm_id,
            "algorithm_implementation_version": strategies.IMPLEMENTATION_VERSION,
        },
        "configuration": {
            "axis_order": list(OPTIMIZER_AXIS_ORDER),
            "step_schedule_um": list(strategies.STEP_SCHEDULE_UM),
            "frames_per_sample": FRAMES_PER_SAMPLE,
            "maximum_samples": strategies.MAX_SAMPLES,
            "score_definition_version": SCORE_DEFINITION_VERSION,
            "primary_score_id": PRIMARY_SCORE_ID,
            "low_flux_censor_sigma": LOW_FLUX_CENSOR_SIGMA,
            "low_flux_sample_policy": (
                "nonpositive_two_frame_median_is_left_censored_and_never_improvement_eligible"
            ),
            "camera_id": str(params.get("camera_id") or CAMERA_ID),
            "commanded_camera_settings": commanded_settings,
            "setting_readback_policy": SETTING_READBACK_POLICY,
            "score_exposure_normalization_policy": EXPOSURE_NORMALIZATION_POLICY,
            "saturation_recovery_policy": SATURATION_RECOVERY_POLICY,
        },
        "software_provenance": software_provenance(),
        "image_width": int(image.shape[1]),
        "image_height": int(image.shape[0]),
        "rois": rois,
        "comparison_roi": start_record["comparison_roi"],
        "invocation_machine_positions_um": machine_positions,
        "invocation_live_analog_readbacks": live_start_readbacks,
        "optimization_start": start_record,
        "pre_position_committed": False,
        "pre_position": None,
        "original_machine_positions_um": selected_start_machine_positions,
        "last_machine_positions_um": machine_positions,
        "optimizer_origin_pose": selected_start_pose,
        "accepted_center_pose": selected_start_pose,
        "accepted_center_score": None,
        "best_observed_pose": selected_start_pose,
        "best_observed_score": None,
        "best_observed_image_path": None,
        "best_confirmed_pose": selected_start_pose,
        "best_confirmed_score": None,
        "strategy_state": strategies.new_strategy_state(algorithm_id, strategy_seed),
        "active_block": None,
        "pending_recommendation": None,
        "queue": [],
        "pending_operation": None,
        "samples": [],
        "decision_history": [],
        "review_history": [],
        "machine_readbacks": [
            {
                "record_type": "initial_machine_readback",
                "recorded_at_utc": utc_now_text(),
                "machine_positions_um": machine_positions,
            }
        ],
        "frame_counter": 0,
        "exposure_control": default_exposure_control(),
        "image_retention": {
            "policy": "metadata_for_every_frame_plus_initial_and_final_snapshots",
            "maximum_retained_images": 2,
            "initial": None,
            "final": None,
        },
        "evidence_dir": str(evidence_dir),
        "terminal_history_ui_policy": (
            "open_once_after_final_pose_verification_for_complete_or_cancelled"
        ),
        "terminal_history_ui_status": "pending",
        "terminal_reason": None,
        "final_pose_verification": None,
        "finalist_tournament": None,
        "final_endpoint_score": None,
    }
    if start_choice == START_CHOICE_SAVED and bool(start_record["restore_required"]):
        schedule_machine_snapshot_restore(
            state,
            selected_start_machine_positions,
            purpose="restore_saved_optimization_start",
        )
    persist_state(state, params)
    append_event(
        state,
        {
            "record_type": "session_started",
            "recorded_at_utc": utc_now_text(),
            "session_id": session_id,
            "algorithm_id": algorithm_id,
            "configuration": state["configuration"],
            "optimization_start": start_record,
            "original_pose": selected_start_pose,
        },
    )
    if start_choice == START_CHOICE_CURRENT:
        start_status = (
            f"{algorithm_display_name(algorithm_id)} selected; the first fresh "
            "loop readback will become this run's pre-position"
        )
    elif bool(start_record["restore_required"]):
        start_status = (
            f"{algorithm_display_name(algorithm_id)} selected; restore the saved "
            "pre-position before committing a fresh actual start"
        )
    else:
        start_status = (
            f"{algorithm_display_name(algorithm_id)} selected; already at this "
            "run's saved pre-position; the next fresh readback will recommit it"
        )
    return response(
        "loop",
        start_status,
        session_id=session_id,
        run_id=run_id,
        algorithm_id=algorithm_id,
        rois=rois,
        comparison_roi=start_record["comparison_roi"],
        start_choice=start_choice,
        selected_start_pose_um=selected_start_pose,
        selected_start_machine_positions_um=selected_start_machine_positions,
        pre_position_path=str(pre_position_path),
        restore_required=bool(start_record["restore_required"]),
    )


def next_operation(params: JsonDict) -> JsonDict:
    state = load_state(params)
    state["last_machine_positions_um"] = machine_positions_from_params(params)
    if state.get("pending_operation"):
        raise ValueError("the previous optical operation has not been recorded")

    while True:
        review = as_dict(state.get("review"))
        if review:
            state["review"] = None
            handle_review(state, params, review)

        queue = state_queue(state)
        if queue:
            operation = as_dict(queue.pop(0))
            state["pending_operation"] = operation
            persist_state(state, params)
            if operation.get("kind") == "move":
                return response(
                    "move",
                    str(operation.get("status") or "apply optical alignment move"),
                    move_count=1,
                    stage1=operation["stage"],
                    target1_um=float(operation["target_um"]),
                    purpose=operation.get("purpose"),
                    **response_context(state),
                )
            if operation.get("kind") == "sample":
                return response(
                    "capture",
                    f"capture optical frame {int(operation.get('frame_count') or 0) + 1}/{FRAMES_PER_SAMPLE}",
                    purpose=operation.get("purpose"),
                    **response_context(state),
                )
            raise ValueError(f"unsupported queued operation {operation.get('kind')!r}")

        phase = str(state.get("phase") or "")
        if phase == "commit_start_position":
            commit_actual_start_position(state)
            persist_state(state, params)
            continue
        if phase == "optimizer":
            drive_optimizer(state)
            persist_state(state, params)
            continue
        if phase == "block_review":
            state["review"] = {"kind": "abort_countdown"}
            persist_state(state, params)
            continue
        if phase == "finalist_tournament":
            drive_finalist_tournament(state)
            persist_state(state, params)
            continue
        if phase == "final_pose_readback":
            handle_final_pose_readback(state)
            persist_state(state, params)
            continue
        if phase in {"complete", "cancelled"}:
            state["status"] = phase
            if not state.get("terminal_reason"):
                state["terminal_reason"] = (
                    "finished at the best confirmed pose"
                    if phase == "complete"
                    else "operator cancelled and the original pose was restored"
                )
            if state.get("duration_seconds") is None:
                finalize_session_timing(state)
            show_terminal_history_once(state, params)
            persist_state(state, params)
            if phase == "complete":
                return response(
                    "complete",
                    "optical optimization finished at the best confirmed pose",
                    session_id=state["session_id"],
                    best_score=state.get("best_confirmed_score"),
                    best_pose=state.get("best_confirmed_pose"),
                    evidence_dir=state["evidence_dir"],
                    **response_context(state),
                )
            return response(
                "cancelled",
                "optical optimization cancelled and restored to the original pose",
                session_id=state["session_id"],
                evidence_dir=state["evidence_dir"],
                **response_context(state),
            )
        raise ValueError(f"optical state has no operation for phase {phase!r}")


def drive_optimizer(state: JsonDict) -> None:
    if state.get("pre_position_committed") is not True:
        raise ValueError("optimizer cannot probe before the actual pre-position is committed")
    strategy_state = as_dict(state["strategy_state"])
    strategies.validate_strategy_state(strategy_state)
    block = as_dict(state.get("active_block"))
    if not block:
        remaining = strategies.MAX_SAMPLES - len(state_samples(state))
        if remaining < strategies.max_block_samples(strategy_state):
            recommendation = strategies.budget_stop_recommendation(
                strategy_state, remaining
            )
            # This is a reviewable stop recommendation, not a partially
            # started measurement block.  In particular, do not advance the
            # persisted strategy block counter when the complete block cannot
            # fit inside the ceiling.
            block = {
                "algorithm_id": strategy_state["algorithm_id"],
                "implementation_version": strategies.IMPLEMENTATION_VERSION,
                "serial": int(strategy_state.get("block_serial") or 0),
                "kind": "budget_guard",
                "step_um": strategies.current_step_um(strategy_state),
                "center_pose": dict(as_dict(state["accepted_center_pose"])),
                "observations": [],
                "recommendation": recommendation,
            }
            state["active_block"] = block
            state["pending_recommendation"] = recommendation
            state["phase"] = "block_review"
            return
        block = strategies.new_block(strategy_state)
        block["center_pose"] = dict(as_dict(state["accepted_center_pose"]))
        state["active_block"] = block

    instruction = strategies.next_instruction(strategy_state, block)
    if instruction["kind"] == "recommendation":
        recommendation = as_dict(instruction["recommendation"])
        state["pending_recommendation"] = recommendation
        state["phase"] = "block_review"
        return
    if instruction["kind"] != "measure":
        raise ValueError("strategy returned an unsupported instruction")

    request = as_dict(instruction["request"])
    target = target_pose_for_request(block, request)
    meta = {
        "measurement_request": request,
        "algorithm_id": strategy_state["algorithm_id"],
        "block_serial": int(block["serial"]),
        "block_kind": str(block["kind"]),
        "step_um": float(block["step_um"]),
        "block_center_pose": dict(as_dict(block["center_pose"])),
        "requested_target_pose": dict(target),
    }
    schedule_pose_moves(
        state,
        target,
        purpose=f"optimizer_{request['role']}",
        sample_after=True,
        sample_purpose="optimizer_measurement",
        sample_meta=meta,
        phase_after="optimizer",
    )


def commit_actual_start_position(state: JsonDict) -> None:
    """Commit the first fresh post-setup/post-restore readback as ``pre``.

    The per-session file is immutable evidence.  The run-level file is the
    latest-pre pointer used by the next optimizer invocation.  Writing both
    before changing phase prevents the first probe from being scheduled until
    the actual start has durable evidence.
    """

    if state.get("pre_position_committed") is True:
        state["phase"] = "optimizer"
        return
    if state_queue(state) or state.get("pending_operation"):
        raise ValueError("actual pre-position cannot be committed while restoration is pending")
    machine_positions = validated_machine_positions_snapshot(
        as_dict(state.get("last_machine_positions_um")),
        "actual optimizer start machine positions",
    )
    pose = stage_pose(machine_positions)
    evidence_dir = Path(str(state["evidence_dir"]))
    session_path = evidence_dir / ACTUAL_START_POSITION_FILENAME
    existing = load_json_object_if_present(session_path)
    if existing:
        record = validate_pre_position_record(
            existing,
            required_text(state, "run_id"),
            image_shape=(
                exact_integer(state.get("image_height"), "state.image_height"),
                exact_integer(state.get("image_width"), "state.image_width"),
            ),
            expected_record_type=ACTUAL_START_POSITION_RECORD_TYPE,
        )
        if record["source_session_id"] != state.get("session_id"):
            raise ValueError("immutable actual-start record belongs to another optimizer session")
        if machine_snapshots_differ(record["machine_positions_um"], machine_positions):
            raise ValueError("immutable actual-start record disagrees with the fresh readback")
        # The immutable record is the idempotency anchor. A retry readback may
        # differ by ordinary machine resolution while still describing the same
        # physical endpoint, so retain the already-committed canonical values.
        machine_positions = record["machine_positions_um"]
        pose = stage_pose(machine_positions)
    else:
        optimization_start = as_dict(state.get("optimization_start"))
        record = build_pre_position_record(
            state,
            machine_positions,
            record_type=ACTUAL_START_POSITION_RECORD_TYPE,
            recorded_at_utc=utc_now_text(),
            selected_start_choice=str(optimization_start.get("choice") or ""),
        )
        write_json_immutable(record, session_path)
    run_record = dict(record)
    run_record["record_type"] = PRE_POSITION_RECORD_TYPE
    run_record["session_record_path"] = str(session_path)
    write_json_atomic(run_record, run_pre_position_path(Path(str(state["run_evidence_dir"]))))

    state["pre_position"] = run_record
    state["pre_position_committed"] = True
    state["original_machine_positions_um"] = machine_positions
    state["optimizer_origin_pose"] = pose
    state["accepted_center_pose"] = pose
    state["accepted_center_score"] = None
    state["best_observed_pose"] = pose
    state["best_observed_score"] = None
    state["best_observed_image_path"] = None
    state["best_confirmed_pose"] = pose
    state["best_confirmed_score"] = None
    state["phase"] = "optimizer"
    append_event(
        state,
        {
            "record_type": "actual_start_position_committed",
            "recorded_at_utc": utc_now_text(),
            "pre_position": run_record,
        },
    )


def target_pose_for_request(block: JsonDict, request: JsonDict) -> JsonDict:
    center = as_dict(block.get("center_pose"))
    offset = list(request.get("offset") or [])
    if len(offset) != len(OPTIMIZER_AXIS_ORDER):
        raise ValueError("strategy measurement request has the wrong dimension")
    step = finite_float(block.get("step_um"), "block.step_um")
    return {
        stage: finite_float(center.get(stage), f"block.center_pose.{stage}")
        + step * finite_float(value, f"request.offset.{stage}")
        for stage, value in zip(OPTIMIZER_AXIS_ORDER, offset)
    }


def record_move(params: JsonDict) -> JsonDict:
    state = load_state(params)
    pending = as_dict(state.get("pending_operation"))
    if pending.get("kind") != "move":
        raise ValueError("record_move requires a pending move operation")
    stage = str(pending.get("stage") or "")
    if stage not in ALLOWED_MACHINE_STAGES:
        raise ValueError("pending move uses a stage outside the optimizer machine-stage allowlist")
    if (
        stage not in ALLOWED_ALIGNMENT_STAGES
        and str(pending.get("purpose") or "") != "restore_saved_optimization_start"
    ):
        raise ValueError("non-optical startup stage move has an invalid purpose")
    previous_positions = as_dict(state.get("last_machine_positions_um"))
    actual_positions = machine_positions_from_params(params)
    requested_target = finite_float(pending.get("target_um"), "pending target_um")
    previous_position = stage_position(previous_positions, stage)
    actual_position = stage_position(actual_positions, stage)
    state["last_machine_positions_um"] = actual_positions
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
        "target_match_policy": (
            "diagnostic_only_optimizer_scoring_uses_actual_readback_"
            "terminal_pose_tolerance_0.2_um"
        ),
        "machine_positions_um": actual_positions,
    }
    append_event(state, event)
    state.setdefault("machine_readbacks", []).append(event)
    state["pending_operation"] = None
    if bool(pending.get("sample_after")):
        state_queue(state).insert(
            0,
            sample_operation(
                str(pending.get("sample_purpose") or pending.get("purpose") or "sample"),
                meta=as_dict(pending.get("sample_meta")),
            ),
        )
    if pending.get("phase_after"):
        state["phase"] = str(pending["phase_after"])
    persist_state(state, params)
    return response(
        "move_recorded",
        "fresh stage readback recorded after optical move; target error is diagnostic only",
        **response_context(state),
    )


def record_frame(params: JsonDict) -> JsonDict:
    state = load_state(params)
    pending = as_dict(state.get("pending_operation"))
    if pending.get("kind") != "sample":
        raise ValueError("record_frame requires a pending sample operation")
    recovered_endpoint_sample = recover_interrupted_final_endpoint(
        state, params, pending
    )
    if recovered_endpoint_sample is not None:
        persist_state(state, params)
        return response(
            "sample_recorded",
            "recovered the immutable final endpoint after an interrupted state persist",
            grating_score=recovered_endpoint_sample["grating_score"],
            grating_score_mad=recovered_endpoint_sample["grating_score_mad"],
            score_standard_error=recovered_endpoint_sample["score_standard_error"],
            camera_exposure_min=recovered_endpoint_sample["camera_exposure_min"],
            camera_exposure_median=recovered_endpoint_sample["camera_exposure_median"],
            camera_exposure_max=recovered_endpoint_sample["camera_exposure_max"],
            exposure_normalization_factor_min=recovered_endpoint_sample[
                "exposure_normalization_factor_min"
            ],
            exposure_normalization_factor_median=recovered_endpoint_sample[
                "exposure_normalization_factor_median"
            ],
            exposure_normalization_factor_max=recovered_endpoint_sample[
                "exposure_normalization_factor_max"
            ],
            positive_residual_mean_counts=recovered_endpoint_sample[
                "positive_residual_mean_counts"
            ],
            positive_residual_mean_counts_mad=recovered_endpoint_sample[
                "positive_residual_mean_counts_mad"
            ],
            best_observed_score=state.get("best_observed_score"),
            best_confirmed_score=state.get("best_confirmed_score"),
            recovery_source=FINAL_ENDPOINT_SCORE_FILENAME,
            **response_context(state),
        )
    image_path = resolved_image_path(params)
    actual_positions = machine_positions_from_params(params)
    analog = analog_readbacks_from_params(params)
    analysis = analyze_optical_frame(
        read_gray(image_path),
        as_dict(state["rois"]),
        analog["camera_exposure"],
    )
    setting_evidence = optimizer_analog_setting_evidence(state, pending, analog)
    invalid_reasons = [
        str(value) for value in list(analysis.get("invalid_reasons") or [])
    ]
    if analysis.get("measurement_valid") is not True:
        return record_rejected_optical_frame(
            state,
            params,
            pending,
            image_path=image_path,
            actual_positions=actual_positions,
            analog=analog,
            analysis=analysis,
            invalid_reasons=sorted(set(invalid_reasons)),
            setting_evidence=setting_evidence,
        )
    frame_index = int(state.get("frame_counter") or 0) + 1
    state["frame_counter"] = frame_index
    source_hash = sha256_file(image_path)
    recorded_at = utc_now_text()
    retained_role = retain_bounded_frame_snapshots(
        state,
        image_path,
        source_hash=source_hash,
        frame_index=frame_index,
        recorded_at_utc=recorded_at,
    )
    frame_record = {
        "record_type": "optical_frame",
        "recorded_at_utc": recorded_at,
        "purpose": pending.get("purpose"),
        "camera_id": as_dict(state.get("configuration")).get("camera_id"),
        "meta": as_dict(pending.get("meta")),
        "source_image_sha256": source_hash,
        "saved_image_path": None,
        "saved_image_sha256": None,
        "retained_image_role": retained_role,
        "image_retention": "metadata_only" if retained_role is None else "retained_snapshot",
        "machine_positions_um": actual_positions,
        "analysis": analysis,
        "analog_readbacks": analog,
        "analog_setting_evidence": setting_evidence,
    }
    pending.setdefault("frames", []).append(frame_record)
    pending["frame_count"] = int(pending.get("frame_count") or 0) + 1
    state["last_machine_positions_um"] = actual_positions

    if int(pending["frame_count"]) < FRAMES_PER_SAMPLE:
        state["pending_operation"] = None
        state_queue(state).insert(0, pending)
        persist_state(state, params)
        return response(
            "frame_recorded",
            f"optical frame {pending['frame_count']}/{FRAMES_PER_SAMPLE} recorded",
            grating_score=float(analysis["grating_score"]),
            score_standard_error=float(analysis["score_standard_error"]),
            camera_exposure=float(analog["camera_exposure"]),
            exposure_normalization_factor=(
                float(FIXED_OPTIMIZER_COMMANDED_SETTINGS["camera_exposure"])
                / float(analog["camera_exposure"])
            ),
            low_flux_censored=bool(analysis.get("low_flux_censored")),
            score_upper_bound_3sigma=analysis.get("score_upper_bound_3sigma"),
            positive_residual_mean_counts=float(
                analysis["positive_residual_mean_counts"]
            ),
            sample_frame=int(pending["frame_count"]),
            sample_frame_count=FRAMES_PER_SAMPLE,
            **response_context(state),
        )

    summary = summarize_sample(pending)
    state_samples(state).append(summary)
    append_event(state, summary)
    state["pending_operation"] = None
    handle_completed_sample(state, summary)
    persist_state(state, params)
    return response(
        "sample_recorded",
        f"{FRAMES_PER_SAMPLE}-frame exposure-normalized light score {float(summary['grating_score']):.6f}",
        grating_score=summary["grating_score"],
        grating_score_mad=summary["grating_score_mad"],
        score_standard_error=summary["score_standard_error"],
        camera_exposure_min=summary["camera_exposure_min"],
        camera_exposure_median=summary["camera_exposure_median"],
        camera_exposure_max=summary["camera_exposure_max"],
        exposure_normalization_factor_min=summary[
            "exposure_normalization_factor_min"
        ],
        exposure_normalization_factor_median=summary[
            "exposure_normalization_factor_median"
        ],
        exposure_normalization_factor_max=summary[
            "exposure_normalization_factor_max"
        ],
        low_flux_censored=summary["low_flux_censored"],
        score_upper_bound_3sigma=summary.get("score_upper_bound_3sigma"),
        positive_residual_mean_counts=summary["positive_residual_mean_counts"],
        positive_residual_mean_counts_mad=summary[
            "positive_residual_mean_counts_mad"
        ],
        best_observed_score=state.get("best_observed_score"),
        best_confirmed_score=state.get("best_confirmed_score"),
        **response_context(state),
    )


def optimizer_analog_setting_evidence(
    state: JsonDict,
    pending: JsonDict,
    observed: JsonDict,
) -> JsonDict:
    """Compare a capture with its current command and first accepted frame."""

    exposure_control = as_dict(state.get("exposure_control"))
    commanded_values = dict(FIXED_OPTIMIZER_COMMANDED_SETTINGS)
    if exposure_control:
        commanded_values["camera_exposure"] = finite_float(
            exposure_control.get("current_commanded_exposure"),
            "exposure_control.current_commanded_exposure",
        )
    commanded_mismatches = [
        value_key
        for value_key, _time_key in ANALOG_FIELDS
        if finite_float(observed.get(value_key), f"observed.{value_key}")
        != float(commanded_values[value_key])
    ]
    reference: JsonDict | None = None
    for sample in state_samples(state):
        for frame_value in list(as_dict(sample).get("frames") or []):
            frame = as_dict(frame_value)
            frame_analog = as_dict(frame.get("analog_readbacks"))
            if frame_analog:
                reference = validated_analog_readbacks(
                    frame_analog, "optimizer reference analog readbacks"
                )
                break
        if reference is not None:
            break
    if reference is None:
        for frame_value in list(pending.get("frames") or []):
            frame_analog = as_dict(as_dict(frame_value).get("analog_readbacks"))
            if frame_analog:
                reference = validated_analog_readbacks(
                    frame_analog, "optimizer reference analog readbacks"
                )
                break
    reference_mismatches: list[str] = []
    if reference is not None:
        for value_key, _time_key in ANALOG_FIELDS:
            if finite_float(reference.get(value_key), f"reference.{value_key}") != finite_float(
                observed.get(value_key), f"observed.{value_key}"
            ):
                reference_mismatches.append(value_key)
    timestamp_change_fields = []
    if reference is not None:
        timestamp_change_fields = [
            time_key
            for _value_key, time_key in ANALOG_FIELDS
            if finite_float(reference.get(time_key), f"reference.{time_key}")
            != finite_float(observed.get(time_key), f"observed.{time_key}")
        ]
    return {
        "policy": SETTING_READBACK_POLICY,
        "commanded_values": commanded_values,
        "initial_commanded_values": dict(FIXED_OPTIMIZER_COMMANDED_SETTINGS),
        "run_reference": reference,
        "observed": dict(observed),
        "commanded_value_mismatch_fields": commanded_mismatches,
        "run_reference_mismatch_fields": reference_mismatches,
        "timestamp_change_fields": timestamp_change_fields,
        "blocking_mismatch_fields": [],
        "enforcement": "diagnostic_only_finite_readbacks_are_authoritative",
        "intentional_adaptive_change_fields": (
            ["camera_exposure"]
            if int(exposure_control.get("reduction_count") or 0) > 0
            else []
        ),
        "score_exposure_normalization_policy": EXPOSURE_NORMALIZATION_POLICY,
        "mismatch_fields": sorted(
            set(commanded_mismatches + reference_mismatches)
        ),
    }


def record_rejected_optical_frame(
    state: JsonDict,
    params: JsonDict,
    pending: JsonDict,
    *,
    image_path: Path,
    actual_positions: JsonDict,
    analog: JsonDict,
    analysis: JsonDict,
    invalid_reasons: list[str],
    setting_evidence: JsonDict,
) -> JsonDict:
    """Retain an unusable capture and recover saturation or cancel safely."""

    frame_index = int(state.get("frame_counter") or 0) + 1
    state["frame_counter"] = frame_index
    source_hash = sha256_file(image_path)
    recorded_at = utc_now_text()
    retained_role = retain_bounded_frame_snapshots(
        state,
        image_path,
        source_hash=source_hash,
        frame_index=frame_index,
        recorded_at_utc=recorded_at,
    )
    rejected_frame = {
        "record_type": "rejected_optical_frame",
        "recorded_at_utc": recorded_at,
        "purpose": pending.get("purpose"),
        "camera_id": as_dict(state.get("configuration")).get("camera_id"),
        "meta": as_dict(pending.get("meta")),
        "source_image_sha256": source_hash,
        "retained_image_role": retained_role,
        "image_retention": (
            "metadata_only" if retained_role is None else "retained_snapshot"
        ),
        "machine_positions_um": actual_positions,
        "analysis": analysis,
        "measurement_valid": False,
        "invalid_reasons": invalid_reasons,
        "analog_readbacks": analog,
        "analog_setting_evidence": setting_evidence,
        "best_position_publication_allowed": False,
    }
    append_event(state, rejected_frame)
    state["last_machine_positions_um"] = actual_positions
    if invalid_reasons == ["saturated_roi_pixels"]:
        target_exposure = schedule_saturation_exposure_retry(
            state,
            pending,
            observed_exposure=analog["camera_exposure"],
            rejected_frame_index=frame_index,
            saturated_pixel_count=int(analysis.get("saturated_pixel_count") or 0),
        )
        if target_exposure is not None:
            finish_at_best = stop_optimizer_search_at_exposure_floor(
                state,
                pending,
                target_exposure=target_exposure,
                trigger="reduction_reached_floor",
                rejected_frame_index=frame_index,
            )
            persist_state(state, params)
            normalization_factor = (
                float(FIXED_OPTIMIZER_COMMANDED_SETTINGS["camera_exposure"])
                / target_exposure
            )
            return response(
                "set_exposure",
                (
                    f"saturated ROI rejected; exposure floor {target_exposure:.6g} "
                    "reached; stopping the search and finalizing at the best "
                    "measured position"
                    if finish_at_best
                    else (
                        "saturated ROI rejected; halving exposure to "
                        f"{target_exposure:.6g} and retrying frame "
                        f"{int(pending.get('frame_count') or 0) + 1}/{FRAMES_PER_SAMPLE}"
                    )
                ),
                measurement_valid=False,
                invalid_reasons=invalid_reasons,
                setting_mismatches=setting_evidence["mismatch_fields"],
                target_exposure=target_exposure,
                exposure_normalization_factor=normalization_factor,
                settle_ms=SATURATION_EXPOSURE_SETTLE_MS,
                retry_sample_frame=(
                    None
                    if finish_at_best
                    else int(pending.get("frame_count") or 0) + 1
                ),
                sample_frame_count=FRAMES_PER_SAMPLE,
                finish_at_best_requested=finish_at_best,
                best_position_publication_allowed=False,
                **response_context(state),
            )
        if stop_optimizer_search_at_exposure_floor(
            state,
            pending,
            target_exposure=analog["camera_exposure"],
            trigger="saturated_while_at_floor",
            rejected_frame_index=frame_index,
        ):
            persist_state(state, params)
            return response(
                "frame_recorded",
                (
                    f"saturated ROI rejected at the exposure floor "
                    f"{MIN_OPTIMIZER_EXPOSURE:.6g}; stopping the search and "
                    "finalizing at the best measured position"
                ),
                measurement_valid=False,
                invalid_reasons=invalid_reasons,
                setting_mismatches=setting_evidence["mismatch_fields"],
                finish_at_best_requested=True,
                best_position_publication_allowed=False,
                **response_context(state),
            )
    state["pending_operation"] = None
    reason = (
        "an optimizer camera frame was rejected because its image score was invalid"
    )
    schedule_controlled_cancellation(
        state,
        reason=reason,
        source="rejected_optical_frame",
        record_type="measurement_quality_controlled_cancellation",
    )
    persist_state(state, params)
    return response(
        "frame_recorded",
        f"{reason}; restoring the committed pre-position",
        measurement_valid=False,
        invalid_reasons=invalid_reasons,
        setting_mismatches=setting_evidence["mismatch_fields"],
        best_position_publication_allowed=False,
        **response_context(state),
    )


def default_exposure_control() -> JsonDict:
    initial_exposure = float(FIXED_OPTIMIZER_COMMANDED_SETTINGS["camera_exposure"])
    return {
        "policy": SATURATION_RECOVERY_POLICY,
        "reduction_factor": SATURATION_EXPOSURE_REDUCTION_FACTOR,
        "minimum_exposure": MIN_OPTIMIZER_EXPOSURE,
        "maximum_reductions": MAX_SATURATION_EXPOSURE_REDUCTIONS,
        "reduction_count": 0,
        "initial_commanded_exposure": initial_exposure,
        "current_commanded_exposure": initial_exposure,
        "score_normalization_policy": EXPOSURE_NORMALIZATION_POLICY,
        "history": [],
    }


def schedule_saturation_exposure_retry(
    state: JsonDict,
    pending: JsonDict,
    *,
    observed_exposure: Any,
    rejected_frame_index: int,
    saturated_pixel_count: int,
) -> float | None:
    """Request one bounded exposure reduction without discarding valid frames."""

    control_value = state.get("exposure_control")
    if control_value is None:
        # Additive schema-12 compatibility for sessions created before adaptive
        # exposure recovery was deployed.
        control = default_exposure_control()
        state["exposure_control"] = control
    else:
        control = as_dict(control_value)
    exposure = finite_float(observed_exposure, "saturated frame camera_exposure")
    reduction_count = exact_integer(
        control.get("reduction_count"), "exposure_control.reduction_count"
    )
    maximum_reductions = exact_integer(
        control.get("maximum_reductions"), "exposure_control.maximum_reductions"
    )
    minimum_exposure = finite_float(
        control.get("minimum_exposure"), "exposure_control.minimum_exposure"
    )
    reduction_factor = finite_float(
        control.get("reduction_factor"), "exposure_control.reduction_factor"
    )
    current_commanded = finite_float(
        control.get("current_commanded_exposure"),
        "exposure_control.current_commanded_exposure",
    )
    reduction_base = min(exposure, current_commanded)
    if reduction_base <= minimum_exposure or reduction_count >= maximum_reductions:
        return None
    target = max(minimum_exposure, reduction_base * reduction_factor)
    if target >= current_commanded:
        return None

    reduction = {
        "record_type": "optical_exposure_reduction_requested",
        "recorded_at_utc": utc_now_text(),
        "rejected_frame_index": rejected_frame_index,
        "retry_sample_frame": int(pending.get("frame_count") or 0) + 1,
        "preserved_valid_frame_count": int(pending.get("frame_count") or 0),
        "observed_exposure": exposure,
        "previous_commanded_exposure": current_commanded,
        "reduction_base_exposure": reduction_base,
        "target_exposure": target,
        "reduction_factor": reduction_factor,
        "reduction_number": reduction_count + 1,
        "saturated_pixel_count": saturated_pixel_count,
        "score_normalization_policy": EXPOSURE_NORMALIZATION_POLICY,
        "initial_exposure_equivalent_multiplier": (
            float(control["initial_commanded_exposure"]) / target
        ),
    }
    history = control.setdefault("history", [])
    if not isinstance(history, list):
        raise ValueError("exposure-control history is malformed")
    history.append(reduction)
    control["reduction_count"] = reduction_count + 1
    control["current_commanded_exposure"] = target
    pending["saturation_retry_count"] = int(pending.get("saturation_retry_count") or 0) + 1
    pending["last_saturation_recovery"] = reduction
    state["pending_operation"] = None
    state_queue(state).insert(0, pending)
    append_event(state, reduction)
    return target


def stop_optimizer_search_at_exposure_floor(
    state: JsonDict,
    pending: JsonDict,
    *,
    target_exposure: Any,
    trigger: str,
    rejected_frame_index: int,
) -> bool:
    """Stop Compass probing when saturation recovery reaches its safe floor."""

    if str(pending.get("purpose") or "") != "optimizer_measurement":
        return False
    exposure = finite_float(target_exposure, "exposure-floor stop target")
    if exposure > MIN_OPTIMIZER_EXPOSURE:
        return False

    queue = state_queue(state)
    if queue and queue[0] is pending:
        queue.pop(0)
    elif queue and queue[0] == pending:
        queue.pop(0)
    elif state.get("pending_operation") is not pending:
        raise ValueError("exposure-floor stop cannot identify its pending sample")

    control = as_dict(state.get("exposure_control"))
    recorded_at = utc_now_text()
    control["floor_stop_triggered"] = True
    control["floor_stop_triggered_at_utc"] = recorded_at
    control["floor_stop_trigger"] = trigger
    event = {
        "record_type": "optical_exposure_floor_stop_requested",
        "recorded_at_utc": recorded_at,
        "trigger": trigger,
        "minimum_exposure": MIN_OPTIMIZER_EXPOSURE,
        "target_or_observed_exposure": exposure,
        "rejected_frame_index": rejected_frame_index,
        "discarded_valid_frame_count": int(pending.get("frame_count") or 0),
        "termination_policy": "stop_search_then_finalize_at_best_measured_position",
    }
    append_event(state, event)
    state["pending_operation"] = None
    clear_pending_decision(state)
    begin_finalist_tournament(state)
    return True


def summarize_sample(operation: JsonDict) -> JsonDict:
    frames = [as_dict(value) for value in list(operation.get("frames") or [])]
    if len(frames) != FRAMES_PER_SAMPLE:
        raise ValueError(f"an optical sample requires exactly {FRAMES_PER_SAMPLE} fresh frames")
    if any(as_dict(frame.get("analysis")).get("measurement_valid") is not True for frame in frames):
        raise ValueError("an optical sample contains an invalid score frame")
    scores = [float(as_dict(frame["analysis"])["grating_score"]) for frame in frames]
    median_score = float(statistics.median(scores))
    raw_mad = float(statistics.median(abs(score - median_score) for score in scores))
    mad = ROBUST_MAD_SCALE * raw_mad
    temporal_standard_error = mad / math.sqrt(len(scores))
    frame_standard_errors = [
        max(
            0.0,
            finite_float(
                as_dict(frame["analysis"]).get("score_standard_error"),
                "frame.analysis.score_standard_error",
            ),
        )
        for frame in frames
    ]
    # The per-frame term propagates the independently estimated sensor/background
    # uncertainty.  The 1.2533 factor is the normal-noise efficiency correction
    # for a median; the temporal MAD term separately captures frame-to-frame drift.
    frame_noise_standard_error = (
        1.2533
        * math.sqrt(sum(value * value for value in frame_standard_errors))
        / len(frame_standard_errors)
    )
    standard_error = math.sqrt(
        temporal_standard_error * temporal_standard_error
        + frame_noise_standard_error * frame_noise_standard_error
    )
    low_flux_censored = median_score <= 0.0
    censoring_reasons = (
        ["nonpositive_two_frame_median_background_subtracted_signal"]
        if low_flux_censored
        else []
    )
    score_upper_bound_3sigma = (
        max(
            MIN_POSITIVE_SCORE,
            median_score + LOW_FLUX_CENSOR_SIGMA * standard_error,
        )
        if low_flux_censored
        else None
    )
    positive_residual_values = [
        float(as_dict(frame["analysis"])["positive_residual_mean_counts"])
        for frame in frames
    ]
    positive_residual_median = float(statistics.median(positive_residual_values))
    positive_residual_mad = float(
        statistics.median(
            abs(value - positive_residual_median)
            for value in positive_residual_values
        )
    )
    representative = min(
        frames,
        key=lambda frame: abs(
            float(as_dict(frame["analysis"])["grating_score"]) - median_score
        ),
    )
    measured_poses = [
        stage_pose(as_dict(frame["machine_positions_um"])) for frame in frames
    ]
    measured_pose = {
        stage: float(
            statistics.median(float(value[stage]) for value in measured_poses)
        )
        for stage in OPTIMIZER_AXIS_ORDER
    }
    exposures = [
        finite_float(
            as_dict(frame.get("analog_readbacks")).get("camera_exposure"),
            "frame.analog_readbacks.camera_exposure",
        )
        for frame in frames
    ]
    initial_exposure = float(FIXED_OPTIMIZER_COMMANDED_SETTINGS["camera_exposure"])
    exposure_normalization_factors = [initial_exposure / value for value in exposures]
    return {
        "record_type": "optical_sample",
        "recorded_at_utc": utc_now_text(),
        "purpose": operation.get("purpose"),
        "meta": as_dict(operation.get("meta")),
        "frame_count": len(frames),
        "measurement_valid": True,
        "low_flux_censored": low_flux_censored,
        "censoring_reasons": censoring_reasons,
        "grating_score": median_score,
        "score_upper_bound_3sigma": score_upper_bound_3sigma,
        "grating_score_mad": mad,
        "grating_score_raw_mad": raw_mad,
        "score_standard_error": standard_error,
        "score_exposure_normalization_policy": EXPOSURE_NORMALIZATION_POLICY,
        "camera_exposure_min": min(exposures),
        "camera_exposure_median": float(statistics.median(exposures)),
        "camera_exposure_max": max(exposures),
        "exposure_normalization_reference": initial_exposure,
        "exposure_normalization_factor_min": min(exposure_normalization_factors),
        "exposure_normalization_factor_median": float(
            statistics.median(exposure_normalization_factors)
        ),
        "exposure_normalization_factor_max": max(exposure_normalization_factors),
        "temporal_score_standard_error": temporal_standard_error,
        "frame_noise_score_standard_error": frame_noise_standard_error,
        "positive_residual_mean_counts": positive_residual_median,
        "positive_residual_mean_counts_mad": positive_residual_mad,
        "representative_image_path": representative.get("saved_image_path"),
        "representative_image_sha256": representative.get("saved_image_sha256"),
        "machine_positions_um": representative.get("machine_positions_um"),
        "measured_pose": measured_pose,
        "frames": frames,
    }


def handle_completed_sample(state: JsonDict, sample: JsonDict) -> None:
    purpose = str(sample.get("purpose") or "")
    if purpose == "finalist_measurement":
        record_finalist_sample(state, sample)
        return
    if purpose == "final_endpoint_measurement":
        record_final_endpoint_sample(state, sample)
        return
    if purpose != "optimizer_measurement":
        raise ValueError("unified optimizer received an unknown sample purpose")
    block = as_dict(state.get("active_block"))
    if not block:
        raise ValueError("optimizer measurement has no active strategy block")
    request = as_dict(as_dict(sample.get("meta")).get("measurement_request"))
    pose = {
        stage: finite_float(
            as_dict(sample.get("measured_pose")).get(stage),
            f"sample.measured_pose.{stage}",
        )
        for stage in OPTIMIZER_AXIS_ORDER
    }
    center = as_dict(block.get("center_pose"))
    step_um = finite_float(block.get("step_um"), "active_block.step_um")
    observation = {
        "request_id": request.get("request_id"),
        "role": request.get("role"),
        "requested_offset": list(request.get("offset") or []),
        "actual_offset": [
            (finite_float(pose.get(stage), f"sample_pose.{stage}")
             - finite_float(center.get(stage), f"block.center_pose.{stage}"))
            / step_um
            for stage in OPTIMIZER_AXIS_ORDER
        ],
        "score": float(sample["grating_score"]),
        "mad": float(sample.get("grating_score_mad") or 0.0),
        "standard_error": float(sample.get("score_standard_error") or 0.0),
        "low_flux_censored": bool(sample.get("low_flux_censored")),
        "score_upper_bound_3sigma": sample.get("score_upper_bound_3sigma"),
        "pose": pose,
        "sample_sequence": len(state_samples(state)),
        "representative_image_path": sample.get("representative_image_path"),
    }
    strategies.add_observation(block, observation)
    request_offset = [float(value) for value in list(request.get("offset") or [])]
    if sample.get("low_flux_censored") is True and all(
        abs(value) <= 1e-12 for value in request_offset
    ):
        schedule_low_flux_cancellation(
            state,
            reason="the optimizer block centre fell below the camera detection limit",
            source="censored_block_center",
        )
        return
    if sample.get("low_flux_censored") is not True:
        update_best_observed(state, sample)
    if (
        state.get("best_confirmed_score") is None
        and str(request.get("role")) == "center_before"
        and sample.get("low_flux_censored") is not True
    ):
        score = float(sample["grating_score"])
        state["accepted_center_pose"] = pose
        state["accepted_center_score"] = score
        state["best_confirmed_pose"] = pose
        state["best_confirmed_score"] = score
    state["phase"] = "optimizer"


def schedule_low_flux_cancellation(
    state: JsonDict,
    *,
    reason: str,
    source: str,
) -> None:
    """Cancel through a fresh serial restore when usable flux disappears."""

    schedule_controlled_cancellation(
        state,
        reason=reason,
        source=source,
        record_type="low_flux_controlled_cancellation",
    )


def schedule_controlled_cancellation(
    state: JsonDict,
    *,
    reason: str,
    source: str,
    record_type: str,
) -> None:
    """Discard pending work and cancel through a fresh serial pre restore."""

    append_event(
        state,
        {
            "record_type": record_type,
            "recorded_at_utc": utc_now_text(),
            "source": source,
            "reason": reason,
            "best_position_publication_allowed": False,
        },
    )
    state["review"] = None
    state["pending_recommendation"] = None
    state["pending_operation"] = None
    state_queue(state).clear()
    schedule_final_pose_verification(
        state,
        stage_pose(as_dict(state["original_machine_positions_um"])),
        purpose=f"{source}_restore_committed_pre_position",
        outcome="cancelled",
    )
    state["terminal_reason"] = reason


def finalist_candidates(state: JsonDict) -> list[JsonDict]:
    pre = as_dict(state.get("pre_position"))
    if state.get("pre_position_committed") is not True or not pre:
        raise ValueError("finalist selection requires a committed pre-position")
    pre_pose = validated_optimizer_pose(
        as_dict(pre.get("optimizer_axis_pose_um")),
        "committed pre-position",
    )
    candidates: list[JsonDict] = [
        {
            "candidate_id": "pre",
            "source": "committed_pre_position",
            "target_pose": pre_pose,
            "historical_score": None,
            "historical_sample_sequence": None,
            "fresh_samples": [],
        }
    ]
    seen = {pose_key(pre_pose)}
    confirmed_score = state.get("best_confirmed_score")
    accepted_pose = (
        as_dict(state.get("best_confirmed_pose"))
        if confirmed_score is not None
        else as_dict(state.get("accepted_center_pose"))
    )
    accepted_score = (
        confirmed_score
        if confirmed_score is not None
        else state.get("accepted_center_score")
    )
    proposed = (
        (
            "strategy_confirmed",
            "strategy_confirmed_or_accepted_pose",
            accepted_pose,
            accepted_score,
        ),
        (
            "best_observed",
            "highest_observed_pose",
            as_dict(state.get("best_observed_pose")),
            state.get("best_observed_score"),
        ),
    )
    for candidate_id, source, pose_value, score_value in proposed:
        if not pose_value:
            continue
        pose = validated_optimizer_pose(pose_value, f"{candidate_id} finalist pose")
        key = pose_key(pose)
        if key in seen:
            continue
        seen.add(key)
        candidates.append(
            {
                "candidate_id": candidate_id,
                "source": source,
                "target_pose": pose,
                "historical_score": (
                    None
                    if score_value is None
                    else finite_float(score_value, f"{candidate_id} historical score")
                ),
                "fresh_samples": [],
            }
        )
        if len(candidates) >= FINALIST_MAX_POSES:
            break
    return candidates


def pose_key(pose: JsonDict) -> tuple[float, ...]:
    """Use exact measured coordinates; no uncommissioned distance tolerance."""

    return tuple(
        finite_float(pose.get(stage), f"pose_key.{stage}")
        for stage in OPTIMIZER_AXIS_ORDER
    )


def begin_finalist_tournament(state: JsonDict) -> None:
    if state.get("finalist_tournament"):
        raise ValueError("finalist tournament has already started")
    candidates = finalist_candidates(state)
    forward = [str(value["candidate_id"]) for value in candidates]
    visit_order = [
        *(
            {"candidate_id": candidate_id, "pass_index": 1}
            for candidate_id in forward
        ),
        *(
            {"candidate_id": candidate_id, "pass_index": 2}
            for candidate_id in reversed(forward)
        ),
    ]
    state["finalist_tournament"] = {
        "record_type": "cleanroom_optical_finalist_tournament",
        "started_at_utc": utc_now_text(),
        "maximum_candidates": FINALIST_MAX_POSES,
        "repeats_per_candidate": FINALIST_REPEATS_PER_POSE,
        "order_policy": "forward_then_reverse_counterbalanced",
        "tie_policy": (
            "nominal_95_percent_familywise_all_pair_normal_intervals_then_"
            "minimum_total_absolute_motion_from_pre"
        ),
        "tie_familywise_alpha": FINALIST_TIE_FAMILYWISE_ALPHA,
        "tie_pair_count": FINALIST_TIE_PAIR_COUNT,
        "tie_z": FINALIST_TIE_Z,
        "candidates": candidates,
        "visit_order": visit_order,
        "next_visit_index": 0,
        "winner": None,
    }
    state["phase"] = "finalist_tournament"
    append_event(
        state,
        {
            "record_type": "finalist_tournament_started",
            "recorded_at_utc": utc_now_text(),
            "candidate_ids": forward,
            "visit_order": visit_order,
        },
    )


def tournament_candidate(tournament: JsonDict, candidate_id: str) -> JsonDict:
    for value in list(tournament.get("candidates") or []):
        candidate = as_dict(value)
        if str(candidate.get("candidate_id") or "") == candidate_id:
            return candidate
    raise ValueError(f"unknown finalist candidate {candidate_id!r}")


def drive_finalist_tournament(state: JsonDict) -> None:
    tournament = as_dict(state.get("finalist_tournament"))
    if not tournament:
        raise ValueError("finalist tournament state is missing")
    order = [as_dict(value) for value in list(tournament.get("visit_order") or [])]
    index = exact_integer(tournament.get("next_visit_index"), "finalist next_visit_index")
    if index < len(order):
        visit = order[index]
        candidate_id = required_text(visit, "candidate_id")
        candidate = tournament_candidate(tournament, candidate_id)
        tournament["next_visit_index"] = index + 1
        schedule_pose_moves(
            state,
            as_dict(candidate["target_pose"]),
            purpose="finalist_tournament_move",
            sample_after=True,
            sample_purpose="finalist_measurement",
            sample_meta={
                "candidate_id": candidate_id,
                "pass_index": exact_integer(visit.get("pass_index"), "finalist pass_index"),
                "counterbalanced_visit_index": index + 1,
            },
            phase_after="finalist_tournament",
        )
        return

    if not any(
        finalist_candidate_is_detectable(as_dict(value))
        for value in list(tournament.get("candidates") or [])
    ):
        tournament["winner"] = None
        tournament["completed_at_utc"] = utc_now_text()
        tournament["outcome"] = "no_detectable_finalist"
        schedule_low_flux_cancellation(
            state,
            reason="every finalist fell below the camera detection limit",
            source="no_detectable_finalist",
        )
        return
    winner = select_finalist_winner(state)
    tournament["winner"] = winner
    tournament["completed_at_utc"] = utc_now_text()
    state["phase"] = "final_endpoint_measurement"
    schedule_pose_moves(
        state,
        as_dict(winner["target_pose"]),
        purpose="finalist_winner_endpoint_move",
        sample_after=True,
        sample_purpose="final_endpoint_measurement",
        sample_meta={
            "candidate_id": winner["candidate_id"],
            "tournament_selection": winner,
        },
        phase_after="final_endpoint_measurement",
    )
    append_event(
        state,
        {
            "record_type": "finalist_tournament_winner_selected",
            "recorded_at_utc": utc_now_text(),
            "winner": winner,
        },
    )


def record_finalist_sample(state: JsonDict, sample: JsonDict) -> None:
    tournament = as_dict(state.get("finalist_tournament"))
    meta = as_dict(sample.get("meta"))
    candidate_id = required_text(meta, "candidate_id")
    pass_index = exact_integer(meta.get("pass_index"), "finalist pass_index")
    if pass_index not in {1, 2}:
        raise ValueError("finalist pass index must be 1 or 2")
    candidate = tournament_candidate(tournament, candidate_id)
    fresh = [as_dict(value) for value in list(candidate.get("fresh_samples") or [])]
    if any(exact_integer(value.get("pass_index"), "stored finalist pass_index") == pass_index for value in fresh):
        raise ValueError("duplicate finalist pass was recorded")
    record = {
        "pass_index": pass_index,
        "sample_sequence": len(state_samples(state)),
        "recorded_at_utc": sample.get("recorded_at_utc"),
        "measured_pose": sample.get("measured_pose"),
        "score": finite_float(sample.get("grating_score"), "finalist score"),
        "scaled_mad": finite_float(sample.get("grating_score_mad"), "finalist scaled MAD"),
        "standard_error": finite_float(sample.get("score_standard_error"), "finalist standard error"),
        "low_flux_censored": bool(sample.get("low_flux_censored")),
        "score_upper_bound_3sigma": sample.get("score_upper_bound_3sigma"),
    }
    fresh.append(record)
    candidate["fresh_samples"] = fresh
    update_best_observed(state, sample)
    state["phase"] = "finalist_tournament"
    append_event(
        state,
        {
            "record_type": "finalist_sample_recorded",
            "recorded_at_utc": utc_now_text(),
            "candidate_id": candidate_id,
            "sample": record,
        },
    )


def finalist_candidate_is_detectable(candidate: JsonDict) -> bool:
    fresh = [as_dict(value) for value in list(candidate.get("fresh_samples") or [])]
    if len(fresh) != FINALIST_REPEATS_PER_POSE:
        return False
    return all(value.get("low_flux_censored") is not True for value in fresh)


def select_finalist_winner(state: JsonDict) -> JsonDict:
    tournament = as_dict(state.get("finalist_tournament"))
    pre_pose = validated_optimizer_pose(
        as_dict(as_dict(state.get("pre_position")).get("optimizer_axis_pose_um")),
        "finalist pre-position",
    )
    summaries: list[JsonDict] = []
    excluded_censored_candidate_ids: list[str] = []
    for candidate_value in list(tournament.get("candidates") or []):
        candidate = as_dict(candidate_value)
        fresh = sorted(
            (as_dict(value) for value in list(candidate.get("fresh_samples") or [])),
            key=lambda value: exact_integer(value.get("pass_index"), "finalist pass index"),
        )
        if len(fresh) != FINALIST_REPEATS_PER_POSE:
            raise ValueError("every finalist requires two fresh counterbalanced samples")
        if not finalist_candidate_is_detectable(candidate):
            excluded_censored_candidate_ids.append(str(candidate["candidate_id"]))
            continue
        scores = [finite_float(value.get("score"), "finalist score") for value in fresh]
        standard_errors = [
            max(0.0, finite_float(value.get("standard_error"), "finalist standard error"))
            for value in fresh
        ]
        estimate = float(statistics.median(scores))
        within_standard_error = math.sqrt(sum(value * value for value in standard_errors)) / len(scores)
        between_standard_error = abs(scores[1] - scores[0]) / 2.0
        combined_standard_error = math.sqrt(
            within_standard_error * within_standard_error
            + between_standard_error * between_standard_error
        )
        pose = validated_optimizer_pose(as_dict(candidate.get("target_pose")), "finalist target")
        total_motion = sum(abs(float(pose[stage]) - float(pre_pose[stage])) for stage in OPTIMIZER_AXIS_ORDER)
        summaries.append(
            {
                "candidate_id": candidate["candidate_id"],
                "target_pose": pose,
                "score_estimate": estimate,
                "combined_standard_error": combined_standard_error,
                "total_absolute_motion_from_pre_um": total_motion,
                "fresh_samples": fresh,
            }
        )
    if not summaries:
        raise ValueError("finalist tournament has no detectable candidate")
    top = max(summaries, key=lambda value: float(value["score_estimate"]))
    tied: list[JsonDict] = []
    for summary in summaries:
        joint_standard_error = math.sqrt(
            float(top["combined_standard_error"]) ** 2
            + float(summary["combined_standard_error"]) ** 2
        )
        margin = FINALIST_TIE_Z * joint_standard_error
        summary["difference_from_top"] = float(top["score_estimate"]) - float(summary["score_estimate"])
        summary["tie_margin"] = margin
        summary["statistically_tied_with_top"] = summary["difference_from_top"] <= margin
        if summary["statistically_tied_with_top"]:
            tied.append(summary)
    winner = min(
        tied,
        key=lambda value: (
            float(value["total_absolute_motion_from_pre_um"]),
            -float(value["score_estimate"]),
            str(value["candidate_id"]),
        ),
    )
    return {
        **winner,
        "top_candidate_id": top["candidate_id"],
        "statistically_tied_candidate_ids": [value["candidate_id"] for value in tied],
        "excluded_censored_candidate_ids": excluded_censored_candidate_ids,
        "tie_familywise_alpha": FINALIST_TIE_FAMILYWISE_ALPHA,
        "tie_pair_count": FINALIST_TIE_PAIR_COUNT,
        "tie_z": FINALIST_TIE_Z,
        "selection_policy": (
            "nominal_95_percent_familywise_all_pair_tie_then_minimum_"
            "total_absolute_motion_from_pre"
        ),
    }


def record_final_endpoint_sample(state: JsonDict, sample: JsonDict) -> None:
    if exact_integer(sample.get("frame_count"), "final endpoint frame_count") != FINAL_ENDPOINT_FRAME_COUNT:
        raise ValueError("final endpoint requires exactly two fresh frames")
    if sample.get("measurement_valid") is not True:
        raise ValueError("final endpoint score is invalid")
    if sample.get("low_flux_censored") is True:
        schedule_low_flux_cancellation(
            state,
            reason="the selected finalist endpoint fell below the camera detection limit",
            source="censored_final_endpoint",
        )
        return
    tournament = as_dict(state.get("finalist_tournament"))
    winner = as_dict(tournament.get("winner"))
    if not winner:
        raise ValueError("final endpoint has no finalist winner")
    meta = as_dict(sample.get("meta"))
    if str(meta.get("candidate_id") or "") != str(winner.get("candidate_id") or ""):
        raise ValueError("final endpoint sample does not match the selected finalist")
    sampled_pose_median = validated_optimizer_pose(
        as_dict(sample.get("measured_pose")),
        "final endpoint median sampled pose",
    )
    requested_pose = validated_optimizer_pose(
        as_dict(winner.get("target_pose")),
        "final endpoint requested pose",
    )
    frames = [as_dict(value) for value in list(sample.get("frames") or [])]
    if len(frames) != FINAL_ENDPOINT_FRAME_COUNT:
        raise ValueError("final endpoint evidence does not contain two fresh frames")
    final_machine_positions = validated_machine_positions_snapshot(
        as_dict(frames[-1].get("machine_positions_um")),
        "final endpoint last-frame machine positions",
    )
    observed_pose = validated_optimizer_pose(
        stage_pose(final_machine_positions),
        "final endpoint last-frame pose",
    )
    current_machine_positions = validated_machine_positions_snapshot(
        as_dict(state.get("last_machine_positions_um")),
        "final endpoint current machine positions",
    )
    if current_machine_positions != final_machine_positions:
        raise ValueError("final endpoint state does not end at its last scored readback")
    verification = {
        "requested_at_utc": tournament.get("completed_at_utc"),
        "purpose": "freshly_score_selected_finalist_endpoint",
        "requested_pose": requested_pose,
        "intended_outcome": "complete",
        "readback_recorded": True,
        "readback_recorded_at_utc": sample.get("recorded_at_utc"),
        "observed_pose": observed_pose,
        "sampled_pose_median": sampled_pose_median,
        "error_um": {
            stage: float(observed_pose[stage]) - float(requested_pose[stage])
            for stage in OPTIMIZER_AXIS_ORDER
        },
        "verification_policy": "fresh_two_frame_endpoint_score_and_readback_no_invented_numeric_motion_tolerance",
    }
    endpoint_record = {
        "schema_version": SCHEMA_VERSION,
        "record_type": FINAL_ENDPOINT_SCORE_RECORD_TYPE,
        "run_id": state.get("run_id"),
        "source_session_id": state.get("session_id"),
        "recorded_at_utc": sample.get("recorded_at_utc"),
        "candidate_id": winner.get("candidate_id"),
        "requested_pose_um": requested_pose,
        "machine_positions_um": final_machine_positions,
        "optimizer_axis_pose_um": observed_pose,
        "score": finite_float(sample.get("grating_score"), "final endpoint score"),
        "scaled_mad": finite_float(sample.get("grating_score_mad"), "final endpoint scaled MAD"),
        "standard_error": finite_float(sample.get("score_standard_error"), "final endpoint standard error"),
        "camera_exposure_min": sample.get("camera_exposure_min"),
        "camera_exposure_median": sample.get("camera_exposure_median"),
        "camera_exposure_max": sample.get("camera_exposure_max"),
        "exposure_normalization_factor_min": sample.get(
            "exposure_normalization_factor_min"
        ),
        "exposure_normalization_factor_median": sample.get(
            "exposure_normalization_factor_median"
        ),
        "exposure_normalization_factor_max": sample.get(
            "exposure_normalization_factor_max"
        ),
        "frame_count": FINAL_ENDPOINT_FRAME_COUNT,
        "frames": frames,
        "comparison_roi": state.get("comparison_roi"),
        "score_definition_version": SCORE_DEFINITION_VERSION,
        "primary_score_id": PRIMARY_SCORE_ID,
        "score_exposure_normalization_policy": EXPOSURE_NORMALIZATION_POLICY,
        "exposure_control": state.get("exposure_control"),
        "commanded_camera_settings": as_dict(state.get("configuration")).get(
            "commanded_camera_settings"
        ),
        "tournament_winner": winner,
        "final_pose_verification": verification,
    }
    session_path = Path(str(state["evidence_dir"])) / FINAL_ENDPOINT_SCORE_FILENAME
    write_json_immutable(endpoint_record, session_path)
    endpoint_record["session_record_path"] = str(session_path)
    state["final_endpoint_score"] = endpoint_record
    state["final_pose_verification"] = verification
    state["accepted_center_pose"] = observed_pose
    state["accepted_center_score"] = endpoint_record["score"]
    state["best_confirmed_pose"] = observed_pose
    state["best_confirmed_score"] = endpoint_record["score"]
    state["best_confirmed_standard_error"] = endpoint_record["standard_error"]
    update_best_observed(state, sample)
    state["terminal_reason"] = "finished at the freshly scored finalist endpoint"
    state["phase"] = "complete"
    append_event(
        state,
        {
            "record_type": "final_endpoint_score_recorded",
            "recorded_at_utc": utc_now_text(),
            "final_endpoint_score": endpoint_record,
        },
    )


def recover_interrupted_final_endpoint(
    state: JsonDict,
    params: JsonDict,
    pending: JsonDict,
) -> JsonDict | None:
    """Resume the one crash window after immutable endpoint publication.

    The endpoint file is created only after the second frame has been fully
    analysed, but the mutable session state is persisted afterwards.  If the
    process stops between those two writes, the durable state still requests
    frame two.  A retry must not replace the already-published frame with a
    newly grabbed image.  Instead, prove that the immutable record extends the
    exact persisted one-frame prefix and reconstruct the completed state from
    those original two frames.
    """

    if str(pending.get("purpose") or "") != "final_endpoint_measurement":
        return None
    endpoint_path = Path(str(state["evidence_dir"])) / FINAL_ENDPOINT_SCORE_FILENAME
    stored_value = load_json_object_if_present(endpoint_path)
    if stored_value is None:
        return None
    stored = as_dict(stored_value)

    prefix = [as_dict(value) for value in list(pending.get("frames") or [])]
    prefix_count = exact_integer(
        pending.get("frame_count"), "pending final endpoint frame_count"
    )
    if prefix_count != len(prefix) or prefix_count != FINAL_ENDPOINT_FRAME_COUNT - 1:
        raise ValueError(
            "immutable final endpoint recovery requires the exact persisted one-frame prefix"
        )
    frames = [as_dict(value) for value in list(stored.get("frames") or [])]
    if len(frames) != FINAL_ENDPOINT_FRAME_COUNT:
        raise ValueError("immutable final endpoint does not contain exactly two frames")
    if frames[:prefix_count] != prefix:
        raise ValueError(
            "immutable final endpoint does not extend the persisted pending-frame prefix"
        )
    if any(
        as_dict(frame.get("analysis")).get("measurement_valid") is not True
        for frame in frames
    ):
        raise ValueError("immutable final endpoint contains an invalid frame")
    if any(
        str(frame.get("camera_id") or "") != CAMERA_ID for frame in frames
    ):
        raise ValueError("immutable final endpoint contains the wrong camera ID")

    if exact_integer(stored.get("schema_version"), "endpoint.schema_version") != SCHEMA_VERSION:
        raise ValueError("immutable final endpoint uses an incompatible schema")
    if str(stored.get("record_type") or "") != FINAL_ENDPOINT_SCORE_RECORD_TYPE:
        raise ValueError("immutable final endpoint has the wrong record type")
    if required_text(stored, "run_id") != required_text(state, "run_id"):
        raise ValueError("immutable final endpoint belongs to another run")
    if required_text(stored, "source_session_id") != required_text(
        state, "session_id"
    ):
        raise ValueError("immutable final endpoint belongs to another session")
    if exact_integer(stored.get("frame_count"), "endpoint.frame_count") != FINAL_ENDPOINT_FRAME_COUNT:
        raise ValueError("immutable final endpoint frame count is incompatible")
    if exact_integer(
        stored.get("score_definition_version"), "endpoint.score_definition_version"
    ) != SCORE_DEFINITION_VERSION:
        raise ValueError("immutable final endpoint score definition is incompatible")
    if str(stored.get("primary_score_id") or "") != PRIMARY_SCORE_ID:
        raise ValueError("immutable final endpoint primary score is incompatible")
    if as_dict(stored.get("comparison_roi")) != as_dict(state.get("comparison_roi")):
        raise ValueError("immutable final endpoint comparison ROI differs from the session")
    if as_dict(stored.get("commanded_camera_settings")) != as_dict(
        as_dict(state.get("configuration")).get("commanded_camera_settings")
    ):
        raise ValueError("immutable final endpoint camera settings differ from the session")

    tournament = as_dict(state.get("finalist_tournament"))
    winner = as_dict(tournament.get("winner"))
    if not winner:
        raise ValueError("immutable final endpoint recovery has no finalist winner")
    candidate_id = required_text(winner, "candidate_id")
    meta = as_dict(pending.get("meta"))
    if required_text(meta, "candidate_id") != candidate_id:
        raise ValueError("pending final endpoint does not identify the finalist winner")
    if required_text(stored, "candidate_id") != candidate_id:
        raise ValueError("immutable final endpoint does not identify the finalist winner")
    requested_pose = validated_optimizer_pose(
        as_dict(winner.get("target_pose")), "finalist winner target"
    )
    if validated_optimizer_pose(
        as_dict(stored.get("requested_pose_um")), "endpoint requested pose"
    ) != requested_pose:
        raise ValueError("immutable final endpoint requested pose differs from the winner")

    completed_operation = copy.deepcopy(pending)
    completed_operation["frames"] = copy.deepcopy(frames)
    completed_operation["frame_count"] = FINAL_ENDPOINT_FRAME_COUNT
    sample = summarize_sample(completed_operation)
    sample["recorded_at_utc"] = required_text(stored, "recorded_at_utc")
    for stored_key, sample_key in (
        ("score", "grating_score"),
        ("scaled_mad", "grating_score_mad"),
        ("standard_error", "score_standard_error"),
    ):
        if finite_float(stored.get(stored_key), f"endpoint.{stored_key}") != finite_float(
            sample.get(sample_key), f"recovered_sample.{sample_key}"
        ):
            raise ValueError(
                f"immutable final endpoint {stored_key} differs from its frame evidence"
            )

    final_machine_positions = validated_machine_positions_snapshot(
        as_dict(frames[-1].get("machine_positions_um")),
        "immutable endpoint last-frame machine positions",
    )
    if validated_machine_positions_snapshot(
        as_dict(stored.get("machine_positions_um")),
        "immutable endpoint machine positions",
    ) != final_machine_positions:
        raise ValueError("immutable final endpoint differs from its last-frame readback")
    observed_pose = stage_pose(final_machine_positions)
    if validated_optimizer_pose(
        as_dict(stored.get("optimizer_axis_pose_um")), "endpoint optimizer pose"
    ) != observed_pose:
        raise ValueError("immutable final endpoint pose differs from its last frame")
    current_machine_positions = validated_machine_positions_snapshot(
        machine_positions_from_params(params),
        "final endpoint recovery machine positions",
    )
    if optimizer_machine_snapshots_differ(
        current_machine_positions, final_machine_positions
    ):
        raise ValueError(
            "cannot recover the immutable endpoint because the current machine readback "
            "moved beyond the 0.2 um per-axis tolerance"
        )
    retry_image_path = resolved_image_path(params)
    retry_image_sha256 = sha256_file(retry_image_path)
    retry_analog_readbacks = analog_readbacks_from_params(params)

    verification = as_dict(stored.get("final_pose_verification"))
    sampled_pose = validated_optimizer_pose(
        as_dict(sample.get("measured_pose")), "recovered endpoint sampled pose"
    )
    if verification.get("readback_recorded") is not True:
        raise ValueError("immutable final endpoint lacks a completed readback")
    if str(verification.get("intended_outcome") or "") != "complete":
        raise ValueError("immutable final endpoint has the wrong intended outcome")
    if validated_optimizer_pose(
        as_dict(verification.get("requested_pose")), "endpoint verification requested pose"
    ) != requested_pose:
        raise ValueError("immutable final endpoint verification requested the wrong pose")
    if validated_optimizer_pose(
        as_dict(verification.get("observed_pose")), "endpoint verification observed pose"
    ) != observed_pose:
        raise ValueError("immutable final endpoint verification observed the wrong pose")
    if validated_optimizer_pose(
        as_dict(verification.get("sampled_pose_median")),
        "endpoint verification sampled median",
    ) != sampled_pose:
        raise ValueError("immutable final endpoint sampled median differs from its frames")
    expected_error = {
        stage: float(observed_pose[stage]) - float(requested_pose[stage])
        for stage in OPTIMIZER_AXIS_ORDER
    }
    if as_dict(verification.get("error_um")) != expected_error:
        raise ValueError("immutable final endpoint verification error is inconsistent")

    previous_frame_counter = exact_integer(
        state.get("frame_counter"), "state.frame_counter"
    )
    state["frame_counter"] = previous_frame_counter + (
        FINAL_ENDPOINT_FRAME_COUNT - prefix_count
    )
    state_samples(state).append(sample)
    state["pending_operation"] = None
    state["last_machine_positions_um"] = current_machine_positions

    final_frame = frames[-1]
    final_hash = required_text(final_frame, "source_image_sha256")
    final_image_path = retained_image_path(state, "final")
    if not final_image_path.is_file() or sha256_file(final_image_path) != final_hash:
        raise ValueError(
            "immutable final endpoint recovery cannot verify the retained final image"
        )
    retention = as_dict(state.get("image_retention"))
    retention["final"] = {
        "role": "final",
        "frame_index": state["frame_counter"],
        "recorded_at_utc": final_frame.get("recorded_at_utc"),
        "path": str(final_image_path),
        "sha256": final_hash,
        "source_image_sha256": final_hash,
    }
    state["image_retention"] = retention

    endpoint_record = copy.deepcopy(stored)
    endpoint_record["session_record_path"] = str(endpoint_path)
    state["final_endpoint_score"] = endpoint_record
    state["final_pose_verification"] = copy.deepcopy(verification)
    state["accepted_center_pose"] = observed_pose
    state["accepted_center_score"] = endpoint_record["score"]
    state["best_confirmed_pose"] = observed_pose
    state["best_confirmed_score"] = endpoint_record["score"]
    state["best_confirmed_standard_error"] = endpoint_record["standard_error"]
    update_best_observed(state, sample)
    state["terminal_reason"] = "finished at the freshly scored finalist endpoint"
    state["phase"] = "complete"
    append_event(
        state,
        {
            "record_type": "final_endpoint_state_recovered",
            "recorded_at_utc": utc_now_text(),
            "source_record_path": str(endpoint_path),
            "source_endpoint_recorded_at_utc": stored.get("recorded_at_utc"),
            "ignored_due_to_existing_immutable_endpoint": True,
            "retry_capture": {
                "recorded_at_utc": utc_now_text(),
                "source_image_path": str(retry_image_path),
                "source_image_sha256": retry_image_sha256,
                "machine_positions_um": current_machine_positions,
                "analog_readbacks": retry_analog_readbacks,
                "retained_image": False,
            },
        },
    )
    return sample


def handle_review(state: JsonDict, params: JsonDict, review: JsonDict) -> None:
    kind = str(review.get("kind") or "")
    if kind != "abort_countdown":
        raise ValueError(f"unsupported optical review kind {kind!r}")

    if "review_result" in params:
        result = as_dict(params.pop("review_result"))
        if not result:
            raise ValueError("operator-abort popup returned no result")
    else:
        result = run_ui_subprocess(
            {
                "mode": "abort_countdown",
                "timeout_ms": ABORT_COUNTDOWN_MS,
                "state_summary": review_state_summary(state),
                "visualization": visualization_data(state),
            }
        )
    result = validate_abort_countdown_result(result)
    action = str(result["action"])
    review_record = {
        "record_type": "optimizer_orderly_abort_countdown",
        "recorded_at_utc": utc_now_text(),
        "algorithm_id": selected_algorithm_id(state),
        "block_serial": as_dict(state.get("active_block")).get("serial"),
        "operator_action": action,
        "resolution": result["resolution"],
        "timeout_ms": ABORT_COUNTDOWN_MS,
        "not_an_emergency_stop": True,
        "recommendation": as_dict(state.get("pending_recommendation")),
    }
    state.setdefault("review_history", []).append(review_record)
    append_event(state, review_record)
    if action == "continue":
        apply_recommendation(state, approval_source="three_second_countdown_timeout")
        return
    clear_pending_decision(state)
    schedule_final_pose_verification(
        state,
        stage_pose(as_dict(state["original_machine_positions_um"])),
        purpose="orderly_abort_restore_committed_pre_position",
        outcome="cancelled",
    )


def validate_abort_countdown_result(value: JsonDict) -> JsonDict:
    action = str(value.get("action") or "")
    resolution = str(value.get("resolution") or "")
    if action == "continue" and resolution == "timeout":
        if exact_integer(value.get("timeout_ms"), "abort countdown timeout_ms") != ABORT_COUNTDOWN_MS:
            raise ValueError("operator-abort popup returned the wrong timeout")
        return {
            "action": action,
            "resolution": resolution,
            "timeout_ms": ABORT_COUNTDOWN_MS,
        }
    if action == "abort" and resolution in {"operator", "window_close", "escape"}:
        return {"action": action, "resolution": resolution}
    raise ValueError("operator-abort popup returned a malformed result")


def show_terminal_history_once(state: JsonDict, params: JsonDict) -> None:
    """Show accumulated history once after the final pose is safely verified."""

    status = str(state.get("terminal_history_ui_status") or "pending")
    if status in {"shown", "error"}:
        return
    state["terminal_history_ui_policy"] = (
        "open_once_after_final_pose_verification_for_complete_or_cancelled"
    )
    record: JsonDict = {
        "record_type": "optimizer_terminal_history_review",
        "recorded_at_utc": utc_now_text(),
        "terminal_status": state.get("status"),
        "terminal_reason": state.get("terminal_reason"),
    }
    try:
        if "terminal_history_result" in params:
            result = as_dict(params.pop("terminal_history_result"))
        else:
            result = run_ui_subprocess(
                {
                    "mode": "review",
                    "kind": "final_history",
                    "state_summary": review_state_summary(state),
                    "visualization": visualization_data(state),
                }
            )
        if str(result.get("action") or "") != "close":
            raise ValueError("final optical history UI returned a malformed result")
        state["terminal_history_ui_status"] = "shown"
        record["ui_status"] = "shown"
        record["operator_action"] = "close"
    except Exception as exc:  # The evidence UI must not invalidate a safe terminal pose.
        state["terminal_history_ui_status"] = "error"
        record["ui_status"] = "error"
        record["error"] = f"{type(exc).__name__}: {exc}"
    state.setdefault("review_history", []).append(record)
    append_event(state, record)


def apply_recommendation(
    state: JsonDict, *, approval_source: str = "operator_review"
) -> None:
    recommendation = as_dict(state.get("pending_recommendation"))
    block = as_dict(state.get("active_block"))
    if not recommendation or not block:
        raise ValueError("there is no strategy recommendation to approve")
    action = str(recommendation.get("action") or "")
    decision_record = {
        "record_type": "optimizer_decision_approved",
        "recorded_at_utc": utc_now_text(),
        "algorithm_id": selected_algorithm_id(state),
        "block_serial": int(block.get("serial") or 0),
        "block_kind": block.get("kind"),
        "approval_source": approval_source,
        "recommendation": recommendation,
        "observation_count": len(block.get("observations") or []),
    }
    state.setdefault("decision_history", []).append(decision_record)
    append_event(state, decision_record)
    strategies.commit_recommendation(as_dict(state["strategy_state"]), recommendation)

    if action == "move":
        offset = list(recommendation.get("candidate_offset") or [])
        target = observed_candidate_pose(block, offset)
        score = finite_float(recommendation.get("candidate_score"), "candidate_score")
        state["accepted_center_pose"] = target
        state["accepted_center_score"] = score
        if state.get("best_confirmed_score") is None or score > float(
            state["best_confirmed_score"]
        ):
            state["best_confirmed_pose"] = target
            state["best_confirmed_score"] = score
        clear_pending_decision(state)
        schedule_pose_moves(
            state,
            target,
            purpose="approve_confirmed_optimizer_move",
            phase_after="optimizer",
        )
        return
    if action in {"refine", "repeat"}:
        clear_pending_decision(state)
        schedule_pose_moves(
            state,
            as_dict(state["accepted_center_pose"]),
            purpose=f"approve_optimizer_{action}_return_to_center",
            phase_after="optimizer",
        )
        return
    if action == "stop":
        clear_pending_decision(state)
        begin_finalist_tournament(state)
        return
    raise ValueError(f"unsupported approved recommendation {action!r}")


def observed_candidate_pose(block: JsonDict, candidate_offset: list[Any]) -> JsonDict:
    """Return the latest actual readback at the confirmed conceptual candidate.

    No sub-micron target/readback tolerance has been commissioned for these
    optical axes. A reviewed move therefore becomes confirmed at the pose that
    was actually measured, never at an assumed commanded coordinate.
    """

    expected = [finite_float(value, "candidate_offset") for value in candidate_offset]
    if len(expected) != len(OPTIMIZER_AXIS_ORDER):
        raise ValueError("move recommendation has an invalid candidate offset")
    matches = [
        as_dict(value)
        for value in list(block.get("observations") or [])
        if [float(item) for item in as_dict(value).get("requested_offset", [])]
        == expected
    ]
    if not matches:
        raise ValueError("move recommendation has no measured candidate pose")
    pose = as_dict(matches[-1].get("pose"))
    if set(pose) != set(OPTIMIZER_AXIS_ORDER):
        raise ValueError("measured candidate pose has the wrong optical axes")
    return {
        stage: finite_float(pose.get(stage), f"measured_candidate_pose.{stage}")
        for stage in OPTIMIZER_AXIS_ORDER
    }


def clear_pending_decision(state: JsonDict) -> None:
    state["pending_recommendation"] = None
    state["active_block"] = None
    state["review"] = None


def schedule_pose_moves(
    state: JsonDict,
    target_pose: JsonDict,
    *,
    purpose: str,
    sample_after: bool = False,
    sample_purpose: str | None = None,
    sample_meta: JsonDict | None = None,
    phase_after: str | None = None,
) -> None:
    current = stage_pose(as_dict(state["last_machine_positions_um"]))
    moves: list[JsonDict] = []
    for stage in OPTIMIZER_AXIS_ORDER:
        target = finite_float(target_pose.get(stage), f"target_pose.{stage}")
        if position_is_within_tolerance(target, float(current[stage])):
            continue
        moves.append(move_operation(stage, target, purpose))
        current[stage] = target
    if not moves:
        if sample_after:
            state_queue(state).append(
                sample_operation(sample_purpose or purpose, meta=sample_meta)
            )
        if phase_after:
            state["phase"] = phase_after
        return
    final = moves[-1]
    if sample_after:
        final["sample_after"] = True
        final["sample_purpose"] = sample_purpose or purpose
        final["sample_meta"] = sample_meta or {}
    if phase_after:
        final["phase_after"] = phase_after
    state_queue(state).extend(moves)


def schedule_machine_snapshot_restore(
    state: JsonDict,
    target_machine_positions: JsonDict,
    *,
    purpose: str,
) -> None:
    """Restore one saved ten-stage pose in the commissioned serial order."""

    if purpose != "restore_saved_optimization_start":
        raise ValueError("complete machine-pose restores are allowed only at optimizer startup")
    current_snapshot = validated_machine_positions_snapshot(
        as_dict(state["last_machine_positions_um"]),
        "current machine positions",
    )
    target_snapshot = validated_machine_positions_snapshot(
        target_machine_positions,
        "saved optimizer start machine positions",
    )
    moves: list[JsonDict] = []
    for stage in START_RESTORE_STAGE_ORDER:
        target = stage_position(target_snapshot, stage)
        if position_is_within_tolerance(
            target, stage_position(current_snapshot, stage)
        ):
            continue
        moves.append(move_operation(stage, target, purpose))
        group, field = STAGE_TO_POSITION_FIELD[stage]
        as_dict(current_snapshot[group])[field] = target
    state_queue(state).extend(moves)


def schedule_final_pose_verification(
    state: JsonDict,
    target_pose: JsonDict,
    *,
    purpose: str,
    outcome: str,
) -> None:
    """Move to a final pose, then record a fresh readback without another popup."""

    if outcome not in {"complete", "cancelled"}:
        raise ValueError("final pose outcome must be complete or cancelled")
    requested = {
        stage: finite_float(target_pose.get(stage), f"final_pose.{stage}")
        for stage in OPTIMIZER_AXIS_ORDER
    }
    state["final_pose_verification"] = {
        "requested_at_utc": utc_now_text(),
        "purpose": purpose,
        "requested_pose": requested,
        "intended_outcome": outcome,
        "readback_recorded": False,
        "verification_policy": (
            "fresh_readback_record_no_operator_gate_per_axis_numeric_tolerance_0.2_um"
        ),
    }
    state["terminal_reason"] = (
        "finished at the freshly scored finalist endpoint"
        if outcome == "complete"
        else "orderly abort restored the committed pre-position"
    )
    schedule_pose_moves(
        state,
        requested,
        purpose=purpose,
        phase_after="final_pose_readback",
    )


def record_final_pose_readback(state: JsonDict) -> JsonDict:
    verification = as_dict(state.get("final_pose_verification"))
    if not verification:
        raise ValueError("final pose readback has no verification record")
    observed = stage_pose(as_dict(state["last_machine_positions_um"]))
    requested = as_dict(verification.get("requested_pose"))
    verification["readback_recorded_at_utc"] = utc_now_text()
    verification["observed_pose"] = observed
    verification["error_um"] = {
        stage: float(observed[stage]) - finite_float(
            requested.get(stage), f"final_pose.requested_pose.{stage}"
        )
        for stage in OPTIMIZER_AXIS_ORDER
    }
    return verification


def handle_final_pose_readback(state: JsonDict) -> None:
    verification = record_final_pose_readback(state)
    verification["readback_recorded"] = True
    append_event(
        state,
        {
            "record_type": "final_pose_readback_recorded",
            "recorded_at_utc": utc_now_text(),
            "verification": verification,
        },
    )
    state["phase"] = str(verification["intended_outcome"])


def sample_operation(purpose: str, *, meta: JsonDict | None = None) -> JsonDict:
    return {
        "kind": "sample",
        "purpose": purpose,
        "meta": meta or {},
        "frame_count": 0,
        "frames": [],
    }


def move_operation(stage: str, target_um: float, purpose: str) -> JsonDict:
    if stage not in ALLOWED_MACHINE_STAGES:
        raise ValueError(f"stage {stage!r} is outside the optimizer machine-stage allowlist")
    if (
        stage not in ALLOWED_ALIGNMENT_STAGES
        and purpose != "restore_saved_optimization_start"
    ):
        raise ValueError(
            f"stage {stage!r} is allowed only while restoring a saved optimization start"
        )
    target = finite_float(target_um, "target_um")
    return {
        "kind": "move",
        "stage": stage,
        "target_um": target,
        "purpose": purpose,
        "sample_after": False,
        "status": f"{purpose}: {stage} -> {target:.3f} um",
    }


def analyze_optical_frame(
    gray: Any,
    rois: JsonDict,
    camera_exposure: Any,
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
    initial_exposure = float(FIXED_OPTIMIZER_COMMANDED_SETTINGS["camera_exposure"])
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


def update_best_observed(state: JsonDict, sample: JsonDict) -> None:
    if sample.get("low_flux_censored") is True:
        return
    score = float(sample.get("grating_score") or 0.0)
    if state.get("best_observed_score") is None or score > float(
        state["best_observed_score"]
    ):
        state["best_observed_score"] = score
        state["best_observed_pose"] = {
            stage: finite_float(
                as_dict(sample.get("measured_pose")).get(stage),
                f"sample.measured_pose.{stage}",
            )
            for stage in OPTIMIZER_AXIS_ORDER
        }
        state["best_observed_image_path"] = sample.get(
            "representative_image_path"
        )


def visualization_data(state: JsonDict) -> JsonDict:
    origin = as_dict(state.get("optimizer_origin_pose"))
    visits: list[JsonDict] = []
    for sequence, sample_value in enumerate(state_samples(state), start=1):
        sample = as_dict(sample_value)
        pose = as_dict(sample.get("measured_pose"))
        if not pose:
            continue
        meta = as_dict(sample.get("meta"))
        request = as_dict(meta.get("measurement_request"))
        raw_request_offset = request.get("offset")
        if raw_request_offset is None and str(sample.get("purpose") or "") in {
            "finalist_measurement",
            "final_endpoint_measurement",
        }:
            # Tournament and endpoint samples are absolute-pose measurements,
            # not strategy requests. Include them in terminal history at their
            # measured pose without pretending they had a relative command.
            request_offset = [0.0] * len(OPTIMIZER_AXIS_ORDER)
        else:
            request_offset = [float(value) for value in list(raw_request_offset or [])]
            if len(request_offset) != len(OPTIMIZER_AXIS_ORDER):
                raise ValueError("visualization request offset has the wrong dimension")
        step_um = float(meta.get("step_um") or OPTIMIZER_MIN_STEP_UM)
        offsets = {
            "z1_um": float(pose["Align_Z1"]) - float(origin["Align_Z1"]),
            "y1_um": float(pose["Align_Y1"]) - float(origin["Align_Y1"]),
            "z2_um": float(pose["Align_Z2"]) - float(origin["Align_Z2"]),
            "y2_um": float(pose["Align_Y2"]) - float(origin["Align_Y2"]),
        }
        request_coordinates = {
            "request_z1": request_offset[0],
            "request_y1": request_offset[1],
            "request_z2": request_offset[2],
            "request_y2": request_offset[3],
            "request_z1_um": request_offset[0] * step_um,
            "request_y1_um": request_offset[1] * step_um,
            "request_z2_um": request_offset[2] * step_um,
            "request_y2_um": request_offset[3] * step_um,
        }
        requested_target_pose = as_dict(meta.get("requested_target_pose"))
        block_center_pose = as_dict(meta.get("block_center_pose"))
        requested_targets = {
            "target_z1_um": float(requested_target_pose.get("Align_Z1", pose["Align_Z1"]))
            - float(origin["Align_Z1"]),
            "target_y1_um": float(requested_target_pose.get("Align_Y1", pose["Align_Y1"]))
            - float(origin["Align_Y1"]),
            "target_z2_um": float(requested_target_pose.get("Align_Z2", pose["Align_Z2"]))
            - float(origin["Align_Z2"]),
            "target_y2_um": float(requested_target_pose.get("Align_Y2", pose["Align_Y2"]))
            - float(origin["Align_Y2"]),
        }
        visits.append(
            {
                "sequence": sequence,
                "score": float(sample.get("grating_score") or 0.0),
                "mad": float(sample.get("grating_score_mad") or 0.0),
                "camera_exposure_min": sample.get("camera_exposure_min"),
                "camera_exposure_median": sample.get("camera_exposure_median"),
                "camera_exposure_max": sample.get("camera_exposure_max"),
                "exposure_normalization_factor_min": sample.get(
                    "exposure_normalization_factor_min"
                ),
                "exposure_normalization_factor_median": sample.get(
                    "exposure_normalization_factor_median"
                ),
                "exposure_normalization_factor_max": sample.get(
                    "exposure_normalization_factor_max"
                ),
                "role": str(request.get("role") or sample.get("purpose") or "sample"),
                "movement_class": str(
                    request.get("movement_class")
                    or strategies.classify_offset(list(request.get("offset") or [0, 0, 0, 0]))
                ),
                "block_serial": int(meta.get("block_serial") or 0),
                "block_kind": str(meta.get("block_kind") or ""),
                "step_um": step_um,
                "projected_x_um": 3.0 * offsets["z2_um"] + offsets["z1_um"],
                "projected_y_um": 3.0 * offsets["y2_um"] + offsets["y1_um"],
                "block_center_z1_um": float(
                    block_center_pose.get(
                        "Align_Z1",
                        float(pose["Align_Z1"])
                        - request_coordinates["request_z1_um"],
                    )
                )
                - float(origin["Align_Z1"]),
                "block_center_y1_um": float(
                    block_center_pose.get(
                        "Align_Y1",
                        float(pose["Align_Y1"])
                        - request_coordinates["request_y1_um"],
                    )
                )
                - float(origin["Align_Y1"]),
                "block_center_z2_um": float(
                    block_center_pose.get(
                        "Align_Z2",
                        float(pose["Align_Z2"])
                        - request_coordinates["request_z2_um"],
                    )
                )
                - float(origin["Align_Z2"]),
                "block_center_y2_um": float(
                    block_center_pose.get(
                        "Align_Y2",
                        float(pose["Align_Y2"])
                        - request_coordinates["request_y2_um"],
                    )
                )
                - float(origin["Align_Y2"]),
                **request_coordinates,
                **requested_targets,
                **offsets,
            }
        )
    active = as_dict(state.get("active_block"))
    current_serial = int(active.get("serial") or 0)
    if not current_serial and visits:
        current_serial = max(int(value["block_serial"]) for value in visits)
    current = [value for value in visits if int(value["block_serial"]) == current_serial]
    draw_cells = sorted(
        visits,
        key=lambda value: (-float(value["step_um"]), int(value["sequence"])),
    )
    counts: dict[str, int] = {}
    for visit in current:
        key = str(visit["movement_class"])
        counts[key] = counts.get(key, 0) + 1
    scores = [float(value["score"]) for value in visits]
    current_layout_values = current
    current_steps = {float(value["step_um"]) for value in current}
    if len(current_steps) > 1:
        latest_step = float(max(current, key=lambda value: int(value["sequence"]))["step_um"])
        current_layout_values = [
            value for value in current if abs(float(value["step_um"]) - latest_step) <= 1e-9
        ]
    current_layout = current_block_heatmap_layout(current_layout_values)
    history_layout = history_overlay_layout(draw_cells)
    confirmed_pose = as_dict(state.get("best_confirmed_pose"))
    confirmed_offsets: JsonDict | None = None
    if origin and all(
        stage in origin and stage in confirmed_pose for stage in OPTIMIZER_AXIS_ORDER
    ):
        confirmed_offsets = {
            "z1_um": float(confirmed_pose["Align_Z1"]) - float(origin["Align_Z1"]),
            "y1_um": float(confirmed_pose["Align_Y1"]) - float(origin["Align_Y1"]),
            "z2_um": float(confirmed_pose["Align_Z2"]) - float(origin["Align_Z2"]),
            "y2_um": float(confirmed_pose["Align_Y2"]) - float(origin["Align_Y2"]),
        }
    history_layout["accepted_trace"] = accepted_history_trace(
        draw_cells, confirmed_offsets
    )
    return {
        "coordinate_system": "machine_offsets_from_optical_start_um",
        "score_normalization": {
            "primary_score_id": PRIMARY_SCORE_ID,
            "policy": EXPOSURE_NORMALIZATION_POLICY,
            "reference_exposure": float(
                FIXED_OPTIMIZER_COMMANDED_SETTINGS["camera_exposure"]
            ),
            "interpretation": (
                "scores use each frame's fresh measured exposure; a half-exposure "
                "frame therefore receives an approximately 2x raw-signal normalization"
            ),
        },
        "exposure_control": as_dict(state.get("exposure_control")),
        "projection": {
            "horizontal": "3*Z2 + Z1",
            "vertical": "3*Y2 + Y1",
        },
        "heatmap_matrix": {
            "outer_horizontal": "Ball 2 Z2 requested offset from block center (um)",
            "outer_vertical": "Ball 2 Y2 requested offset from block center (um)",
            "panel_horizontal": "Ball 1 Z1 requested offset from block center (um)",
            "panel_vertical": "Ball 1 Y1 requested offset from block center (um)",
            "cell_color": PRIMARY_SCORE_ID,
            "interpretation": (
                "Ball 1 Z/Y heatmaps positioned on the continuous Ball 2 Z/Y plane; "
                "nearby Ball 2 positions are merged within half a block step"
            ),
        },
        "history_heatmap_matrix": {
            "outer_horizontal": "Ball 2 requested Z2 offset from optical start (um)",
            "outer_vertical": "Ball 2 requested Y2 offset from optical start (um)",
            "panel_horizontal": "Ball 1 commanded Z1 offset from block center (um)",
            "panel_vertical": "Ball 1 commanded Y1 offset from block center (um)",
            "panel_half_span_um": HISTORY_PANEL_HALF_SPAN_UM,
            "panel_identity_policy": "commanded_ball2_target_nearest_step_slot",
            "cell_color": PRIMARY_SCORE_ID,
        },
        "visits": visits,
        "current_visits": current,
        "draw_cells": draw_cells,
        "current_layout": current_layout,
        "history_layout": history_layout,
        "movement_class_counts": counts,
        "score_low": min(scores) if scores else 0.0,
        "score_high": max(scores) if scores else 0.0,
        "recommendation": as_dict(state.get("pending_recommendation")),
        "algorithm_id": selected_algorithm_id(state),
        "algorithm_name": algorithm_display_name(selected_algorithm_id(state)),
        "current_step_um": visualization_current_step_um(state),
        "sample_count": len(visits),
        "maximum_samples": strategies.MAX_SAMPLES,
    }


def visualization_current_step_um(state: JsonDict) -> float:
    """Read a display step without requiring the active strategy implementation.

    Terminal UI replay is read-only and must remain able to render completed
    evidence from an earlier strategy implementation.
    """

    strategy_state = as_dict(state.get("strategy_state"))
    step_index = exact_integer(strategy_state.get("step_index"), "strategy step_index")
    configured = list(as_dict(state.get("configuration")).get("step_schedule_um") or [])
    schedule = [
        finite_float(value, "configured strategy step") for value in configured
    ] or list(strategies.STEP_SCHEDULE_UM)
    if not 0 <= step_index < len(schedule):
        raise ValueError("strategy step_index is outside its configured display schedule")
    step_um = float(schedule[step_index])
    if step_um <= 0.0:
        raise ValueError("configured strategy display step must be positive")
    return step_um


def nearest_optimizer_step_slot(coordinate_um: float, step_um: float) -> float:
    """Return the shared commanded grid slot for one optimizer step size."""

    coordinate = finite_float(coordinate_um, "optimizer slot coordinate")
    step = finite_float(step_um, "optimizer slot step")
    if step <= 0.0:
        raise ValueError("optimizer slot step must be positive")
    return round(step * round(coordinate / step), 12)


def accepted_history_trace(
    values: list[Any], confirmed_offsets: JsonDict | None = None
) -> list[JsonDict]:
    """Return the distinct accepted block centres that led to the final pose.

    Every probe remains available in the measured history.  This trace is the
    shorter optimizer route: one centre per block, with refinement/stop blocks
    at the same physical centre collapsed.  A repeated centre keeps its latest
    (and normally finest) panel representation.
    """

    first_by_block: dict[int, JsonDict] = {}
    for value in sorted(
        [as_dict(item) for item in values],
        key=lambda item: int(item.get("sequence") or 0),
    ):
        block_serial = int(value.get("block_serial") or 0)
        if block_serial > 0 and block_serial not in first_by_block:
            first_by_block[block_serial] = value

    def make_node(value: JsonDict) -> JsonDict:
        step_um = finite_float(value.get("step_um"), "accepted trace step_um")
        if step_um <= 0.0:
            raise ValueError("accepted trace step must be positive")
        z1_um = finite_float(
            value.get("block_center_z1_um"), "accepted trace centre Z1"
        )
        y1_um = finite_float(
            value.get("block_center_y1_um"), "accepted trace centre Y1"
        )
        z2_um = finite_float(
            value.get("block_center_z2_um"), "accepted trace centre Z2"
        )
        y2_um = finite_float(
            value.get("block_center_y2_um"), "accepted trace centre Y2"
        )
        return {
            "block_serial": int(value.get("block_serial") or 0),
            "sequence": int(value.get("sequence") or 0),
            "step_um": step_um,
            "z1_um": z1_um,
            "y1_um": y1_um,
            "z2_um": z2_um,
            "y2_um": y2_um,
            "display_x_um": HISTORY_OUTER_SCALE
            * nearest_optimizer_step_slot(z2_um, step_um),
            "display_y_um": HISTORY_OUTER_SCALE
            * nearest_optimizer_step_slot(y2_um, step_um),
            "is_final": False,
        }

    def same_centre(first: JsonDict, second: JsonDict) -> bool:
        return all(
            abs(float(first[key]) - float(second[key])) <= 1e-9
            for key in ("z1_um", "y1_um", "z2_um", "y2_um")
        )

    trace: list[JsonDict] = []
    for block_serial in sorted(first_by_block):
        node = make_node(first_by_block[block_serial])
        if trace and same_centre(trace[-1], node):
            trace[-1] = node
        else:
            trace.append(node)

    if confirmed_offsets:
        final_node = make_node(
            {
                "block_serial": int(trace[-1]["block_serial"]) if trace else 0,
                "sequence": int(trace[-1]["sequence"]) if trace else 0,
                "step_um": float(trace[-1]["step_um"])
                if trace
                else OPTIMIZER_MIN_STEP_UM,
                "block_center_z1_um": confirmed_offsets.get("z1_um"),
                "block_center_y1_um": confirmed_offsets.get("y1_um"),
                "block_center_z2_um": confirmed_offsets.get("z2_um"),
                "block_center_y2_um": confirmed_offsets.get("y2_um"),
            }
        )
        final_node["is_final"] = True
        if trace and same_centre(trace[-1], final_node):
            trace[-1]["is_final"] = True
        else:
            trace.append(final_node)

    for index, node in enumerate(trace, start=1):
        node["path_index"] = index
    return trace


def ball1_center_offsets_from_optical_start(values: list[JsonDict]) -> list[JsonDict]:
    """Return unique scan-block Ball-1 centres relative to the session origin."""

    offsets: list[JsonDict] = []
    seen: set[tuple[int, float, float]] = set()
    for value in sorted(values, key=lambda item: int(item.get("sequence") or 0)):
        block_serial = int(value.get("block_serial") or 0)
        z1_um = finite_float(
            value.get("block_center_z1_um"), "Ball 1 block-center Z1 offset"
        )
        y1_um = finite_float(
            value.get("block_center_y1_um"), "Ball 1 block-center Y1 offset"
        )
        key = (block_serial, round(z1_um, 12), round(y1_um, 12))
        if key in seen:
            continue
        seen.add(key)
        offsets.append(
            {
                "block_serial": block_serial,
                "z1_um": z1_um,
                "y1_um": y1_um,
            }
        )
    return offsets


def current_block_heatmap_layout(values: list[Any]) -> JsonDict:
    """Return a measured-only heatmap-of-heatmaps layout for one optimizer block."""

    visits = [as_dict(value) for value in values]
    if not visits:
        return {
            "coordinate_system": "requested_offsets_from_block_center_um",
            "ball1_center_cell_border_color": BALL1_CENTER_CELL_BORDER_COLOR,
            "ball1_center_cell_border_scale": "2_to_7_px_at_2_px_per_um",
            "ball1_center_cell_rule": "contains_exact_zero_ball1_request_from_block_center",
            "merge_fraction": 0.5,
            "step_um": 0.0,
            "z2_axis": [],
            "y2_axis": [],
            "panels": [],
            "score_low": 0.0,
            "score_high": 0.0,
        }
    steps = [finite_float(value.get("step_um"), "visualization step_um") for value in visits]
    step_um = steps[0]
    if step_um <= 0.0 or any(abs(value - step_um) > 1e-9 for value in steps[1:]):
        raise ValueError("a current-block heatmap requires one positive step size")
    merge_limit_um = 0.5 * step_um

    position_visits: dict[tuple[float, float], list[JsonDict]] = {}
    for visit in visits:
        key = (
            round(finite_float(visit.get("request_z2_um"), "request_z2_um"), 12),
            round(finite_float(visit.get("request_y2_um"), "request_y2_um"), 12),
        )
        position_visits.setdefault(key, []).append(visit)

    clusters: list[JsonDict] = []
    for (z2_um, y2_um), members in sorted(
        position_visits.items(), key=lambda item: (-item[0][1], item[0][0])
    ):
        candidates: list[tuple[float, int]] = []
        for index, cluster in enumerate(clusters):
            positions = list(cluster["positions"])
            z_values = [float(value["z2_um"]) for value in positions] + [z2_um]
            y_values = [float(value["y2_um"]) for value in positions] + [y2_um]
            if (
                max(z_values) - min(z_values) <= merge_limit_um + 1e-12
                and max(y_values) - min(y_values) <= merge_limit_um + 1e-12
            ):
                center_z = statistics.mean(float(value["z2_um"]) for value in positions)
                center_y = statistics.mean(float(value["y2_um"]) for value in positions)
                candidates.append((math.hypot(z2_um - center_z, y2_um - center_y), index))
        if candidates:
            _distance, selected = min(candidates)
            cluster = clusters[selected]
        else:
            cluster = {"positions": [], "visits": []}
            clusters.append(cluster)
        cluster["positions"].append({"z2_um": z2_um, "y2_um": y2_um})
        cluster["visits"].extend(members)

    panels: list[JsonDict] = []
    for cluster in clusters:
        positions = [as_dict(value) for value in list(cluster["positions"])]
        panel_visits = [as_dict(value) for value in list(cluster["visits"])]
        mean_z2_um = statistics.mean(float(value["z2_um"]) for value in positions)
        mean_y2_um = statistics.mean(float(value["y2_um"]) for value in positions)
        center_z2_um = nearest_optimizer_step_slot(mean_z2_um, step_um)
        center_y2_um = nearest_optimizer_step_slot(mean_y2_um, step_um)
        placement_rule = "nearest_ball2_step_slot"
        stacks: dict[tuple[float, float], list[JsonDict]] = {}
        for visit in panel_visits:
            z1_um = finite_float(visit.get("request_z1_um"), "request_z1_um")
            y1_um = finite_float(visit.get("request_y1_um"), "request_y1_um")
            key = (
                nearest_optimizer_step_slot(z1_um, step_um),
                nearest_optimizer_step_slot(y1_um, step_um),
            )
            stacks.setdefault(key, []).append(visit)
        points: list[JsonDict] = []
        for (z1_slot_um, y1_slot_um), stack_values in sorted(
            stacks.items(), key=lambda item: (item[0][1], item[0][0])
        ):
            stack = sorted(
                [as_dict(value) for value in stack_values],
                key=lambda value: int(value.get("sequence") or 0),
            )
            latest = dict(stack[-1])
            center_members = [
                value
                for value in stack
                if abs(float(value.get("request_z1_um") or 0.0)) <= 1e-12
                and abs(float(value.get("request_y1_um") or 0.0)) <= 1e-12
            ]
            center_offsets = ball1_center_offsets_from_optical_start(center_members)
            points.append(
                {
                    **latest,
                    "panel_z1_um": z1_slot_um,
                    "panel_y1_um": y1_slot_um,
                    "display_x_um": 3.0 * center_z2_um + z1_slot_um,
                    "display_y_um": 3.0 * center_y2_um + y1_slot_um,
                    "z1_low_um": min(float(value["request_z1_um"]) for value in stack),
                    "z1_high_um": max(float(value["request_z1_um"]) for value in stack),
                    "y1_low_um": min(float(value["request_y1_um"]) for value in stack),
                    "y1_high_um": max(float(value["request_y1_um"]) for value in stack),
                    "stack_count": len(stack),
                    "stack": stack,
                    "is_ball1_block_center_cell": bool(center_members),
                    "ball1_center_block_serials": [
                        int(value["block_serial"]) for value in center_offsets
                    ],
                    "ball1_center_offsets_from_optical_start": center_offsets,
                    "ball1_center_distance_from_optical_start_um": (
                        math.hypot(
                            float(center_offsets[-1]["z1_um"]),
                            float(center_offsets[-1]["y1_um"]),
                        )
                        if center_offsets
                        else None
                    ),
                }
            )
        panels.append(
            {
                "center_z2_um": center_z2_um,
                "center_y2_um": center_y2_um,
                "mean_z2_um": mean_z2_um,
                "mean_y2_um": mean_y2_um,
                "placement_rule": placement_rule,
                "cell_placement_rule": "nearest_ball1_step_slot",
                "z2_low_um": min(float(value["z2_um"]) for value in positions),
                "z2_high_um": max(float(value["z2_um"]) for value in positions),
                "y2_low_um": min(float(value["y2_um"]) for value in positions),
                "y2_high_um": max(float(value["y2_um"]) for value in positions),
                "ball2_position_count": len(positions),
                "positions": positions,
                "points": points,
            }
        )
    panels.sort(key=lambda value: (-float(value["center_y2_um"]), float(value["center_z2_um"])))
    for panel in panels:
        panel_half_span_um = CURRENT_PANEL_HALF_SPAN_STEPS * step_um
        panel["display_left_um"] = 3.0 * float(panel["center_z2_um"]) - panel_half_span_um
        panel["display_right_um"] = 3.0 * float(panel["center_z2_um"]) + panel_half_span_um
        panel["display_bottom_um"] = 3.0 * float(panel["center_y2_um"]) - panel_half_span_um
        panel["display_top_um"] = 3.0 * float(panel["center_y2_um"]) + panel_half_span_um

    scores = [float(value.get("score") or 0.0) for value in visits]
    z2_slots = sorted({float(panel["center_z2_um"]) for panel in panels})
    y2_slots = sorted({float(panel["center_y2_um"]) for panel in panels})
    return {
        "coordinate_system": "requested_offsets_from_block_center_um",
        "ball1_center_cell_border_color": BALL1_CENTER_CELL_BORDER_COLOR,
        "ball1_center_cell_border_scale": "2_to_7_px_at_2_px_per_um",
        "ball1_center_cell_rule": "contains_exact_zero_ball1_request_from_block_center",
        "outer_horizontal": "Ball 2 Z2",
        "outer_vertical": "Ball 2 Y2",
        "panel_horizontal": "Ball 1 Z1",
        "panel_vertical": "Ball 1 Y1",
        "outer_scale": 3.0,
        "panel_half_span_um": CURRENT_PANEL_HALF_SPAN_STEPS * step_um,
        "cell_half_span_um": CURRENT_CELL_HALF_SPAN_STEPS * step_um,
        "z2_axis": [
            {"coordinate_um": value, "display_center_um": 3.0 * value}
            for value in z2_slots
        ],
        "y2_axis": [
            {"coordinate_um": value, "display_center_um": 3.0 * value}
            for value in y2_slots
        ],
        "merge_fraction": 0.5,
        "merge_limit_um": merge_limit_um,
        "step_um": step_um,
        "panels": panels,
        "score_low": min(scores),
        "score_high": max(scores),
    }


def history_overlay_layout(values: list[Any]) -> JsonDict:
    """Return persistent Ball-2 panels containing accumulated Ball-1 history."""

    visits = sorted(
        [as_dict(value) for value in values],
        key=lambda value: (-float(value.get("step_um") or 0.0), int(value.get("sequence") or 0)),
    )
    if not visits:
        return {
            "coordinate_system": "machine_offsets_from_optical_start_um",
            "ball1_center_cell_border_color": BALL1_CENTER_CELL_BORDER_COLOR,
            "ball1_center_cell_border_scale": "2_to_7_px_at_2_px_per_um",
            "ball1_center_cell_rule": "contains_exact_zero_ball1_request_from_block_center",
            "outer_horizontal": "Ball 2 Z2 requested offset from optical start",
            "outer_vertical": "Ball 2 Y2 requested offset from optical start",
            "panel_horizontal": "Ball 1 Z1 commanded offset from block center",
            "panel_vertical": "Ball 1 Y1 commanded offset from block center",
            "ball1_center_limit_um": HISTORY_BALL1_CENTER_LIMIT_UM,
            "panel_half_span_um": HISTORY_PANEL_HALF_SPAN_UM,
            "panel_size_policy": "three_by_three_cells_at_each_panel_step",
            "panel_identity_policy": "commanded_ball2_target_nearest_step_slot",
            "marker_half_step_factor": HISTORY_MARKER_HALF_STEP_FACTOR,
            "marker_size_policy": "half_step_coarse_first_fine_last",
            "score_scale": "robust_p10_p90_clipped",
            "score_data_low": 0.0,
            "score_data_high": 0.0,
            "z2_axis": [],
            "y2_axis": [],
            "z2_major_ticks": [],
            "y2_major_ticks": [],
            "panels": [],
            "points": [],
            "score_low": 0.0,
            "score_high": 0.0,
        }

    prepared: list[JsonDict] = []
    for visit in visits:
        step_um = finite_float(visit.get("step_um"), "history step_um")
        if step_um <= 0.0:
            raise ValueError("history visualization step must be positive")
        prepared.append(
            {
                **visit,
                "target_z1_um": finite_float(
                    visit.get("target_z1_um", float(visit.get("block_center_z1_um") or 0.0) + float(visit.get("request_z1_um") or 0.0)),
                    "history target_z1_um",
                ),
                "target_y1_um": finite_float(
                    visit.get("target_y1_um", float(visit.get("block_center_y1_um") or 0.0) + float(visit.get("request_y1_um") or 0.0)),
                    "history target_y1_um",
                ),
                "target_z2_um": finite_float(
                    visit.get("target_z2_um", float(visit.get("block_center_z2_um") or 0.0) + float(visit.get("request_z2_um") or 0.0)),
                    "history target_z2_um",
                ),
                "target_y2_um": finite_float(
                    visit.get("target_y2_um", float(visit.get("block_center_y2_um") or 0.0) + float(visit.get("request_y2_um") or 0.0)),
                    "history target_y2_um",
                ),
                "marker_half_um": HISTORY_MARKER_HALF_STEP_FACTOR * step_um,
            }
        )

    # Panel identity comes only from the commanded Ball-2 target and the pass
    # step.  Readback noise, adaptive exact coordinates, and block serials
    # remain evidence inside the shared slot; none of them can split a panel.
    panel_groups: dict[tuple[float, float, float], list[JsonDict]] = {}
    for visit in prepared:
        panel_step_um = float(visit["step_um"])
        key = (
            round(panel_step_um, 12),
            nearest_optimizer_step_slot(
                float(visit["target_z2_um"]), panel_step_um
            ),
            nearest_optimizer_step_slot(
                float(visit["target_y2_um"]), panel_step_um
            ),
        )
        panel_groups.setdefault(key, []).append(visit)

    z2_values = sorted({key[1] for key in panel_groups})
    y2_values = sorted({key[2] for key in panel_groups})
    # A one-step commanded Ball-2 move shifts a panel by one panel width.
    # Same-step panels therefore tile without overlap, while smaller-step
    # panels deliberately overlay the retained coarser history.
    z2_display = {value: HISTORY_OUTER_SCALE * value for value in z2_values}
    y2_display = {value: HISTORY_OUTER_SCALE * value for value in y2_values}

    panels: list[JsonDict] = []
    points: list[JsonDict] = []
    for (
        panel_step_um,
        ball2_slot_z2_um,
        ball2_slot_y2_um,
    ), panel_visits in panel_groups.items():
        panel_half_span_um = CURRENT_PANEL_HALF_SPAN_STEPS * panel_step_um
        center_limit_um = CURRENT_CELL_HALF_SPAN_STEPS * 2.0 * panel_step_um
        panel_id = (
            f"step={panel_step_um:.9f}:z2={ball2_slot_z2_um:+.9f}:"
            f"y2={ball2_slot_y2_um:+.9f}"
        )
        center_x = z2_display[ball2_slot_z2_um]
        center_y = y2_display[ball2_slot_y2_um]
        stacks: dict[tuple[float, float], list[JsonDict]] = {}
        for visit in panel_visits:
            request_z1_um = finite_float(
                visit.get(
                    "request_z1_um",
                    float(visit["target_z1_um"])
                    - float(visit.get("block_center_z1_um") or 0.0),
                ),
                "history commanded Ball 1 Z1 offset",
            )
            request_y1_um = finite_float(
                visit.get(
                    "request_y1_um",
                    float(visit["target_y1_um"])
                    - float(visit.get("block_center_y1_um") or 0.0),
                ),
                "history commanded Ball 1 Y1 offset",
            )
            key = (
                nearest_optimizer_step_slot(request_z1_um, panel_step_um),
                nearest_optimizer_step_slot(request_y1_um, panel_step_um),
            )
            stacks.setdefault(key, []).append(visit)

        panel_points: list[JsonDict] = []
        for (ball1_slot_z1_um, ball1_slot_y1_um), stack_values in sorted(
            stacks.items(), key=lambda item: (item[0][1], item[0][0])
        ):
            stack = sorted(
                [as_dict(value) for value in stack_values],
                key=lambda value: int(value.get("sequence") or 0),
            )
            latest = dict(stack[-1])
            center_members = [
                value
                for value in stack
                if abs(float(value.get("request_z1_um") or 0.0)) <= 1e-12
                and abs(float(value.get("request_y1_um") or 0.0)) <= 1e-12
            ]
            center_offsets = ball1_center_offsets_from_optical_start(center_members)
            relative_z1_um = ball1_slot_z1_um
            relative_y1_um = ball1_slot_y1_um
            outlier = (
                abs(relative_z1_um) > center_limit_um + 1e-12
                or abs(relative_y1_um) > center_limit_um + 1e-12
            )
            marker_relative_z1_um = (
                math.copysign(
                    panel_half_span_um
                    + HISTORY_OUTLIER_OFFSET_UM * panel_step_um,
                    relative_z1_um,
                )
                if abs(relative_z1_um) > center_limit_um + 1e-12
                else relative_z1_um
            )
            marker_relative_y1_um = (
                math.copysign(
                    panel_half_span_um
                    + HISTORY_OUTLIER_OFFSET_UM * panel_step_um,
                    relative_y1_um,
                )
                if abs(relative_y1_um) > center_limit_um + 1e-12
                else relative_y1_um
            )
            edge_relative_z1_um = (
                math.copysign(panel_half_span_um, relative_z1_um)
                if abs(relative_z1_um) > center_limit_um + 1e-12
                else relative_z1_um
            )
            edge_relative_y1_um = (
                math.copysign(panel_half_span_um, relative_y1_um)
                if abs(relative_y1_um) > center_limit_um + 1e-12
                else relative_y1_um
            )
            point = {
                **latest,
                "panel_id": panel_id,
                "panel_z1_um": ball1_slot_z1_um,
                "panel_y1_um": ball1_slot_y1_um,
                "display_x_um": center_x + marker_relative_z1_um,
                "display_y_um": center_y + marker_relative_y1_um,
                "edge_x_um": center_x + edge_relative_z1_um,
                "edge_y_um": center_y + edge_relative_y1_um,
                "outlier": outlier,
                "stack_count": len(stack),
                "stack": stack,
                "is_ball1_block_center_cell": bool(center_members),
                "ball1_center_block_serials": [
                    int(value["block_serial"]) for value in center_offsets
                ],
                "ball1_center_offsets_from_optical_start": center_offsets,
                "ball1_center_distance_from_optical_start_um": (
                    math.hypot(
                        float(center_offsets[-1]["z1_um"]),
                        float(center_offsets[-1]["y1_um"]),
                    )
                    if center_offsets
                    else None
                ),
            }
            panel_points.append(point)
            points.append(point)

        panel_points.sort(
            key=lambda value: (
                -float(value.get("step_um") or 0.0),
                int(value.get("sequence") or 0),
            )
        )

        panels.append(
            {
                "panel_id": panel_id,
                "target_z2_um": ball2_slot_z2_um,
                "target_y2_um": ball2_slot_y2_um,
                "ball2_slot_z2_um": ball2_slot_z2_um,
                "ball2_slot_y2_um": ball2_slot_y2_um,
                "placement_rule": "nearest_commanded_ball2_step_slot",
                "cell_placement_rule": "nearest_commanded_ball1_step_slot",
                "step_um": panel_step_um,
                "panel_half_span_um": panel_half_span_um,
                "display_center_x_um": center_x,
                "display_center_y_um": center_y,
                "display_left_um": center_x - panel_half_span_um,
                "display_right_um": center_x + panel_half_span_um,
                "display_bottom_um": center_y - panel_half_span_um,
                "display_top_um": center_y + panel_half_span_um,
                "measured_z2_low_um": min(float(value["z2_um"]) for value in panel_visits),
                "measured_z2_high_um": max(float(value["z2_um"]) for value in panel_visits),
                "measured_y2_low_um": min(float(value["y2_um"]) for value in panel_visits),
                "measured_y2_high_um": max(float(value["y2_um"]) for value in panel_visits),
                "commanded_z2_low_um": min(
                    float(value["target_z2_um"]) for value in panel_visits
                ),
                "commanded_z2_high_um": max(
                    float(value["target_z2_um"]) for value in panel_visits
                ),
                "commanded_y2_low_um": min(
                    float(value["target_y2_um"]) for value in panel_visits
                ),
                "commanded_y2_high_um": max(
                    float(value["target_y2_um"]) for value in panel_visits
                ),
                "block_serials": sorted(
                    {int(value.get("block_serial") or 0) for value in panel_visits}
                ),
                "ball2_position_count": len(
                    {
                        (
                            round(float(value["target_z2_um"]), 9),
                            round(float(value["target_y2_um"]), 9),
                        )
                        for value in panel_visits
                    }
                ),
                "coarsest_step_um": panel_step_um,
                "visit_count": len(panel_visits),
                "points": panel_points,
            }
        )

    panels.sort(
        key=lambda value: (
            -float(value["target_y2_um"]),
            float(value["target_z2_um"]),
            -float(value["step_um"]),
        )
    )

    x_values = [
        value
        for panel in panels
        for value in (float(panel["display_left_um"]), float(panel["display_right_um"]))
    ] + [
        float(point["display_x_um"]) + direction * float(point["marker_half_um"])
        for point in points
        for direction in (-1.0, 1.0)
    ]
    y_values = [
        value
        for panel in panels
        for value in (float(panel["display_bottom_um"]), float(panel["display_top_um"]))
    ] + [
        float(point["display_y_um"]) + direction * float(point["marker_half_um"])
        for point in points
        for direction in (-1.0, 1.0)
    ]
    scores = [float(value.get("score") or 0.0) for value in prepared]
    contrast_low, contrast_high = robust_score_contrast(scores)
    return {
        "coordinate_system": "machine_offsets_from_optical_start_um",
        "ball1_center_cell_border_color": BALL1_CENTER_CELL_BORDER_COLOR,
        "ball1_center_cell_border_scale": "2_to_7_px_at_2_px_per_um",
        "ball1_center_cell_rule": "contains_exact_zero_ball1_request_from_block_center",
        "outer_horizontal": "Ball 2 Z2 requested offset from optical start",
        "outer_vertical": "Ball 2 Y2 requested offset from optical start",
        "panel_horizontal": "Ball 1 Z1 commanded offset from block center",
        "panel_vertical": "Ball 1 Y1 commanded offset from block center",
        "outer_layout": "shared_nearest_commanded_ball2_step_slots",
        "outer_scale": HISTORY_OUTER_SCALE,
        "ball1_center_limit_um": HISTORY_BALL1_CENTER_LIMIT_UM,
        "panel_half_span_um": HISTORY_PANEL_HALF_SPAN_UM,
        "panel_size_policy": "three_by_three_cells_at_each_panel_step",
        "panel_identity_policy": "commanded_ball2_target_nearest_step_slot",
        "outlier_offset_um": HISTORY_OUTLIER_OFFSET_UM,
        "marker_half_step_factor": HISTORY_MARKER_HALF_STEP_FACTOR,
        "marker_size_policy": "half_step_coarse_first_fine_last",
        "score_scale": "robust_p10_p90_clipped",
        "score_data_low": min(scores),
        "score_data_high": max(scores),
        "z2_axis": [
            {"coordinate_um": value, "display_center_um": z2_display[value]}
            for value in z2_values
        ],
        "y2_axis": [
            {"coordinate_um": value, "display_center_um": y2_display[value]}
            for value in y2_values
        ],
        "z2_major_ticks": history_major_ticks(z2_values),
        "y2_major_ticks": history_major_ticks(y2_values),
        "panels": panels,
        "points": points,
        "x_low_um": min(x_values),
        "x_high_um": max(x_values),
        "y_low_um": min(y_values),
        "y_high_um": max(y_values),
        "score_low": contrast_low,
        "score_high": contrast_high,
    }


def history_major_ticks(values: list[float]) -> list[JsonDict]:
    """Return uncluttered 0.5 um Ball-2 ticks around the measured extent."""

    if not values:
        return []
    first = math.floor(min(values) / HISTORY_MAJOR_TICK_UM)
    last = math.ceil(max(values) / HISTORY_MAJOR_TICK_UM)
    return [
        {
            "coordinate_um": index * HISTORY_MAJOR_TICK_UM,
            "display_center_um": HISTORY_OUTER_SCALE
            * index
            * HISTORY_MAJOR_TICK_UM,
        }
        for index in range(first, last + 1)
    ]


def history_zoom_tick_step(zoom_level: float) -> float:
    """Choose finer physical Ball-2 ticks as the coordinate scale expands."""

    if zoom_level >= 3.5:
        return 0.1
    if zoom_level >= 1.75:
        return 0.25
    return HISTORY_MAJOR_TICK_UM


def history_viewport_translation(
    geometry_bounds: tuple[float, float, float, float],
    viewport_bounds: tuple[float, float, float, float],
) -> tuple[float, float]:
    """Clamp panning so history cannot be dragged out of its fixed frame."""

    left, top, right, bottom = (
        finite_float(value, "history geometry bound") for value in geometry_bounds
    )
    view_left, view_top, view_right, view_bottom = (
        finite_float(value, "history viewport bound") for value in viewport_bounds
    )
    if right < left or bottom < top:
        raise ValueError("history geometry bounds are inverted")
    if view_right <= view_left or view_bottom <= view_top:
        raise ValueError("history viewport bounds must have positive area")

    def axis_translation(
        low: float, high: float, view_low: float, view_high: float
    ) -> float:
        if high - low <= view_high - view_low + 1e-9:
            return 0.5 * (view_low + view_high - low - high)
        if low > view_low:
            return view_low - low
        if high < view_high:
            return view_high - high
        return 0.0

    return (
        axis_translation(left, right, view_left, view_right),
        axis_translation(top, bottom, view_top, view_bottom),
    )


def history_panel_layer_key(panel_value: Any) -> tuple[float, int, str]:
    """Order old/coarse panels behind new/fine panels."""

    panel = as_dict(panel_value)
    step_um = finite_float(panel.get("step_um"), "history panel step_um")
    sequences = [
        int(as_dict(point).get("sequence") or 0)
        for point in list(panel.get("points") or [])
    ]
    return (-step_um, max(sequences, default=0), str(panel.get("panel_id") or ""))


def robust_score_contrast(scores: list[float]) -> tuple[float, float]:
    """Use the central 80 percent so small typical score changes stay visible."""

    ordered = sorted(float(value) for value in scores)
    if not ordered:
        return 0.0, 0.0
    if len(ordered) < 5:
        return ordered[0], ordered[-1]

    def quantile(fraction: float) -> float:
        position = fraction * (len(ordered) - 1)
        lower = int(math.floor(position))
        upper = int(math.ceil(position))
        if lower == upper:
            return ordered[lower]
        mix = position - lower
        return ordered[lower] + mix * (ordered[upper] - ordered[lower])

    low = quantile(0.10)
    high = quantile(0.90)
    if high - low <= 1e-12:
        return ordered[0], ordered[-1]
    return low, high


def history_overlay_plot_data(state: JsonDict) -> JsonDict:
    data = visualization_data(state)
    return {
        "coordinate_system": data["coordinate_system"],
        "score_normalization": data["score_normalization"],
        "exposure_control": data["exposure_control"],
        "projection": data["projection"],
        "draw_cells": data["draw_cells"],
        "measured_cell_count": len(data["draw_cells"]),
        "score_low": data["score_low"],
        "score_high": data["score_high"],
    }


def full_history_plot_data(state: JsonDict) -> JsonDict:
    data = visualization_data(state)
    return {
        "coordinate_system": data["coordinate_system"],
        "score_normalization": data["score_normalization"],
        "exposure_control": data["exposure_control"],
        "visits": data["visits"],
        "visit_count": len(data["visits"]),
    }


def gradient_plot_data(state: JsonDict) -> JsonDict:
    """Compatibility name for callers that request the shared visual payload."""

    return visualization_data(state)


def review_state_summary(state: JsonDict) -> JsonDict:
    recommendation = as_dict(state.get("pending_recommendation"))
    block = as_dict(state.get("active_block"))
    return {
        "session_id": state.get("session_id"),
        "algorithm_id": selected_algorithm_id(state),
        "algorithm_name": algorithm_display_name(selected_algorithm_id(state)),
        "block_serial": block.get("serial"),
        "block_kind": block.get("kind"),
        "step_um": block.get("step_um"),
        "recommendation": recommendation,
        "best_observed_score": state.get("best_observed_score"),
        "best_confirmed_score": state.get("best_confirmed_score"),
        "sample_count": len(state_samples(state)),
        "maximum_samples": strategies.MAX_SAMPLES,
        "exposure_control": as_dict(state.get("exposure_control")),
        "score_exposure_normalization_policy": EXPOSURE_NORMALIZATION_POLICY,
        "elapsed_seconds": session_elapsed_seconds(state),
        "terminal_status": state.get("status"),
        "terminal_reason": state.get("terminal_reason"),
        "duration_seconds": state.get("duration_seconds"),
    }


def open_setup_ui(
    *,
    image_path: str,
    run_id: str,
    current_start_pose: JsonDict,
    current_live_readbacks: JsonDict,
    saved_pre_position: JsonDict | None,
    default_comparison_rois: JsonDict | None,
    default_comparison_roi_source: str,
) -> JsonDict:
    return run_ui_subprocess(
        {
            "mode": "setup",
            "image_path": image_path,
            "run_id": run_id,
            "current_start_pose_um": current_start_pose,
            "current_live_analog_readbacks": current_live_readbacks,
            "saved_pre_position": saved_pre_position,
            "default_comparison_rois": default_comparison_rois,
            "default_comparison_roi_source": default_comparison_roi_source,
            "algorithm_specs": list(strategies.algorithm_specs()),
            "step_schedule_um": list(strategies.STEP_SCHEDULE_UM),
            "frames_per_sample": FRAMES_PER_SAMPLE,
            "maximum_samples": strategies.MAX_SAMPLES,
            "primary_score_id": PRIMARY_SCORE_ID,
        }
    )


def run_ui_subprocess(request: JsonDict) -> JsonDict:
    with temporary_directory(prefix="cleanroom_optical_ui_") as temp_dir:
        request_path = Path(temp_dir) / "request.json"
        result_path = Path(temp_dir) / "result.json"
        request_path.write_text(json.dumps(request, indent=2), encoding="utf-8")
        subprocess.run(
            [
                sys.executable,
                str(Path(__file__)),
                "--ui",
                str(request_path),
                str(result_path),
            ],
            check=True,
        )
        if not result_path.is_file():
            raise ValueError("optical-alignment UI exited without a result")
        return as_dict(json.loads(result_path.read_text(encoding="utf-8")))


def run_ui(request: JsonDict) -> JsonDict:
    mode = str(request.get("mode") or "")
    if mode == "setup":
        return run_setup_ui(request)
    if mode == "review":
        return run_review_ui(request)
    if mode == "abort_countdown":
        return run_abort_countdown_ui(request)
    raise ValueError("unsupported optical-alignment UI mode")


def run_setup_ui(request: JsonDict) -> JsonDict:
    import tkinter as tk
    from tkinter import messagebox, ttk

    gray = read_gray(Path(required_text(request, "image_path")))
    root = tk.Tk()
    root.title("Unified Cleanroom optical optimizer")
    root.geometry("1240x860")
    root.lift()
    root.attributes("-topmost", True)
    root.after(200, lambda: root.attributes("-topmost", False))
    result: JsonDict = {"cancelled": True}

    display_width = min(880, int(gray.shape[1]))
    scale = display_width / float(gray.shape[1])
    display_height = max(1, round(gray.shape[0] * scale))
    import cv2

    display = cv2.resize(gray, (display_width, display_height), interpolation=cv2.INTER_AREA)
    ok, encoded = cv2.imencode(".png", display)
    if not ok:
        raise ValueError("could not encode the optical setup preview")
    photo = tk.PhotoImage(data=base64.b64encode(encoded.tobytes()))

    outer = ttk.Frame(root, padding=10)
    outer.pack(fill="both", expand=True)
    canvas = tk.Canvas(
        outer,
        width=display_width,
        height=display_height,
        bg="#11151d",
        highlightthickness=1,
    )
    canvas.grid(row=0, column=0, sticky="nsew")
    canvas.create_image(0, 0, image=photo, anchor="nw")
    panel = ttk.Frame(outer, padding=(12, 0, 0, 0))
    panel.grid(row=0, column=1, sticky="nsew")
    outer.columnconfigure(0, weight=1)
    outer.rowconfigure(0, weight=1)

    ttk.Label(panel, text="1. Choose an optimization algorithm", font=("TkDefaultFont", 11, "bold")).pack(anchor="w")
    specs = [as_dict(value) for value in list(request.get("algorithm_specs") or [])]
    display_to_id = {
        f"{spec['display_name']}{'  [recommended]' if spec.get('recommended') else ''}": str(spec["id"])
        for spec in specs
    }
    recommended_labels = [
        label
        for label, algorithm_id in display_to_id.items()
        if next(
            (
                bool(spec.get("recommended"))
                for spec in specs
                if str(spec.get("id") or "") == algorithm_id
            ),
            False,
        )
    ]
    if len(recommended_labels) != 1:
        raise ValueError("optimizer setup requires exactly one recommended algorithm")
    selected_label = tk.StringVar(value=recommended_labels[0])
    chooser = ttk.Combobox(
        panel,
        state="readonly",
        width=42,
        textvariable=selected_label,
        values=list(display_to_id),
    )
    chooser.pack(fill="x", pady=(4, 6))
    description = ttk.Label(panel, text="No algorithm selected.", justify="left", wraplength=310)
    description.pack(anchor="w", pady=(0, 10))
    ttk.Label(panel, text="2. Choose the optimization start", font=("TkDefaultFont", 11, "bold")).pack(anchor="w")
    saved_pre_position = as_dict(request.get("saved_pre_position"))
    current_start_pose = validated_optimizer_pose(
        as_dict(request.get("current_start_pose_um")),
        "current setup start",
    )
    current_live_readbacks = validated_analog_readbacks(
        as_dict(request.get("current_live_analog_readbacks")),
        "current setup analog readbacks",
    )
    start_choice = tk.StringVar(
        value=START_CHOICE_CURRENT if not saved_pre_position else ""
    )

    def compact_pose(pose: JsonDict) -> str:
        return "  ".join(
            f"{stage.removeprefix('Align_')} {float(pose[stage]):.3f}"
            for stage in OPTIMIZER_AXIS_ORDER
        )

    def compact_settings(settings: JsonDict) -> str:
        return (
            f"Exp {float(settings['camera_exposure']):g}  "
            f"Coax {float(settings['illu_coax']):g}  "
            f"I1 {float(settings['illu_1']):g}  I2 {float(settings['illu_2']):g}"
        )

    current_text = "Use current manual light-in position"
    if saved_pre_position:
        current_text += " and replace this run's pre-position after the first fresh readback"
    ttk.Radiobutton(
        panel,
        text=current_text,
        variable=start_choice,
        value=START_CHOICE_CURRENT,
    ).pack(anchor="w", pady=(4, 0))
    ttk.Label(
        panel,
        text=f"Current: {compact_pose(current_start_pose)}\n{compact_settings(current_live_readbacks)}",
        justify="left",
        wraplength=310,
        foreground="#555555",
    ).pack(anchor="w", padx=(20, 0), pady=(0, 4))

    if saved_pre_position:
        saved_pose = validated_optimizer_pose(
            as_dict(saved_pre_position.get("optimizer_axis_pose_um")),
            "saved setup pre-position",
        )
        ttk.Radiobutton(
            panel,
            text="Restore this run's saved pre-position before optimizing",
            variable=start_choice,
            value=START_CHOICE_SAVED,
        ).pack(anchor="w", pady=(2, 0))
        ttk.Label(
            panel,
            text=(
                f"Committed {saved_pre_position.get('recorded_at_utc')}: "
                f"{compact_pose(saved_pose)}"
            ),
            justify="left",
            wraplength=310,
            foreground="#555555",
        ).pack(anchor="w", padx=(20, 0), pady=(0, 8))
    else:
        ttk.Label(
            panel,
            text="This run has no optimizer pre-position yet; the first fresh loop readback will become it.",
            justify="left",
            wraplength=310,
            foreground="#555555",
        ).pack(anchor="w", padx=(20, 0), pady=(0, 8))

    ttk.Label(panel, text="3. Reuse or redraw the comparison ROI", font=("TkDefaultFont", 11, "bold")).pack(anchor="w")
    ttk.Label(
        panel,
        text=(
            f"Fixed schedule: {', '.join(f'{value:g}' for value in request.get('step_schedule_um') or [])} um\n"
            f"{int(request.get('frames_per_sample') or 0)} fresh frames/sample; "
            f"{int(request.get('maximum_samples') or 0)} sample ceiling\n"
            f"Motion objective: {request.get('primary_score_id')}\n"
            f"{ROI_BACKGROUND_GUIDANCE}\n"
            "Also recorded: raw ROI sum, dynamic background, saturation, and noise uncertainty\n"
            "Machine X stays fixed. Multi-axis candidates are executed one allowed stage at a time."
        ),
        justify="left",
        wraplength=310,
        foreground="#555555",
    ).pack(anchor="w", pady=(4, 10))

    default_rois = as_dict(request.get("default_comparison_rois"))
    default_roi = as_dict(default_rois.get("grating_spot_roi"))
    default_box: tuple[float, float, float, float] | None = None
    if default_roi:
        default_box = tuple(
            float(default_roi[key]) for key in ("x1", "y1", "x2", "y2")
        )
    boxes: list[tuple[float, float, float, float]] = (
        [default_box] if default_box is not None else []
    )
    requested_default_source = str(request.get("default_comparison_roi_source") or "")
    roi_source = (
        requested_default_source
        if default_box is not None
        and requested_default_source == ROI_SOURCE_SAVED_DEFAULT
        else ROI_SOURCE_OPERATOR
    )
    drag_start: tuple[float, float] | None = None
    active_rectangle: int | None = None
    start_button: Any = None
    roi_status = tk.StringVar()

    def roi_text() -> str:
        if not boxes:
            return "No ROI selected. Draw one around the grating light."
        x1, y1, x2, y2 = boxes[0]
        prefix = (
            "Saved pre-position ROI loaded"
            if roi_source == ROI_SOURCE_SAVED_DEFAULT
            else "Operator-drawn ROI"
        )
        return f"{prefix}: x {x1:.0f}-{x2:.0f}, y {y1:.0f}-{y2:.0f}"

    def draw_box(box: tuple[float, float, float, float], *, fixed: bool) -> None:
        canvas.delete("roi")
        x1, y1, x2, y2 = box
        canvas.create_rectangle(
            x1 * scale,
            y1 * scale,
            x2 * scale,
            y2 * scale,
            outline="#ffd400" if fixed else "#00ffff",
            width=2,
            tags="roi",
        )

    if default_box is not None:
        draw_box(default_box, fixed=True)
    roi_status.set(roi_text())
    ttk.Label(
        panel,
        textvariable=roi_status,
        justify="left",
        wraplength=310,
        foreground="#555555",
    ).pack(anchor="w", pady=(0, 4))

    def selected_algorithm() -> str:
        return display_to_id.get(selected_label.get(), "")

    def update_start_state(*_args: Any) -> None:
        roi_status.set(roi_text())
        if start_button is not None:
            choice = start_choice.get()
            start_button.configure(
                state=(
                    "normal"
                    if selected_algorithm()
                    and len(boxes) == 1
                    and choice in {START_CHOICE_CURRENT, START_CHOICE_SAVED}
                    else "disabled"
                ),
                text=(
                    "Restore saved pre-position and optimize"
                    if choice == START_CHOICE_SAVED
                    else "Use current position and optimize"
                ),
            )

    def selection_changed(*_args: Any) -> None:
        algorithm_id = selected_algorithm()
        spec = next((value for value in specs if value.get("id") == algorithm_id), {})
        description.configure(
            text=(
                f"{spec.get('summary', '')}\n\nProbes: {spec.get('probe_summary', '')}\n"
                f"Decision: {spec.get('decision_summary', '')}"
            )
            if spec
            else "No algorithm selected."
        )
        update_start_state()

    def press(event: Any) -> None:
        nonlocal drag_start, active_rectangle, roi_source
        boxes.clear()
        canvas.delete("roi")
        roi_source = ROI_SOURCE_OPERATOR
        drag_start = (float(event.x), float(event.y))
        active_rectangle = canvas.create_rectangle(
            event.x,
            event.y,
            event.x,
            event.y,
            outline="#00ffff",
            width=2,
            tags="roi",
        )
        update_start_state()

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
        if (x2 - x1) / scale >= MIN_ROI_SIZE_PX and (y2 - y1) / scale >= MIN_ROI_SIZE_PX:
            boxes[:] = [(x1 / scale, y1 / scale, x2 / scale, y2 / scale)]
        else:
            canvas.delete("roi")
        update_start_state()

    def reset() -> None:
        boxes.clear()
        canvas.delete("roi")
        update_start_state()

    def restore_default_roi() -> None:
        nonlocal roi_source
        if default_box is None:
            return
        boxes[:] = [default_box]
        roi_source = requested_default_source
        draw_box(default_box, fixed=True)
        update_start_state()

    def submit() -> None:
        if (
            not selected_algorithm()
            or len(boxes) != 1
            or start_choice.get() not in {START_CHOICE_CURRENT, START_CHOICE_SAVED}
        ):
            messagebox.showerror(
                "Selection required",
                "Choose an algorithm, choose the optimization start, and draw one valid grating ROI.",
            )
            return
        result.clear()
        result.update(
            {
                "cancelled": False,
                "algorithm_id": selected_algorithm(),
                "start_choice": start_choice.get(),
                "roi_source": roi_source,
                "rois": {
                    "grating_spot_roi": dict(zip(("x1", "y1", "x2", "y2"), boxes[0]))
                },
            }
        )
        root.destroy()

    chooser.bind("<<ComboboxSelected>>", selection_changed)
    start_choice.trace_add("write", update_start_state)
    canvas.bind("<ButtonPress-1>", press)
    canvas.bind("<B1-Motion>", drag)
    canvas.bind("<ButtonRelease-1>", release)
    if default_box is not None:
        ttk.Button(
            panel,
            text="Reuse saved pre-position ROI",
            command=restore_default_roi,
        ).pack(fill="x", pady=4)
    ttk.Button(panel, text="Clear ROI", command=reset).pack(fill="x", pady=4)
    start_button = ttk.Button(panel, text="Use current position and optimize", command=submit, state="disabled")
    start_button.pack(fill="x", pady=(12, 4))
    ttk.Button(panel, text="Cancel", command=root.destroy).pack(fill="x", pady=4)
    root.protocol("WM_DELETE_WINDOW", root.destroy)
    selection_changed()
    root.mainloop()
    return result


def run_abort_countdown_ui(request: JsonDict) -> JsonDict:
    """Offer an orderly software abort at a motion-free block boundary."""

    import tkinter as tk
    from tkinter import ttk

    timeout_ms = exact_integer(request.get("timeout_ms"), "abort countdown timeout_ms")
    if timeout_ms != ABORT_COUNTDOWN_MS:
        raise ValueError("operator-abort popup timeout must be exactly three seconds")
    summary = as_dict(request.get("state_summary"))
    visual = as_dict(request.get("visualization"))
    recommendation = as_dict(summary.get("recommendation"))
    root = tk.Tk()
    root.title("Optical optimizer - orderly abort window")
    root.geometry("1280x900")
    try:
        root.state("zoomed")
    except tk.TclError:
        pass
    root.lift()
    root.attributes("-topmost", True)
    result: JsonDict = {"action": "abort", "resolution": "window_close"}
    resolved = False
    countdown = tk.StringVar(value="Continuing automatically in 3.0 s")

    def finish(action: str, resolution: str) -> None:
        nonlocal resolved
        if resolved:
            return
        resolved = True
        result.clear()
        result.update({"action": action, "resolution": resolution})
        if action == "continue":
            result["timeout_ms"] = ABORT_COUNTDOWN_MS
        root.destroy()

    def update_countdown(remaining_ms: int) -> None:
        if resolved:
            return
        countdown.set(f"Continuing automatically in {remaining_ms / 1000.0:.1f} s")
        if remaining_ms <= 0:
            finish("continue", "timeout")
            return
        root.after(min(100, remaining_ms), lambda: update_countdown(max(0, remaining_ms - 100)))

    panel = ttk.Frame(root, padding=8)
    panel.pack(fill="both", expand=True)
    ttk.Label(
        panel,
        text="Orderly optimizer abort window",
        font=("TkDefaultFont", 14, "bold"),
    ).pack(anchor="w")
    ttk.Label(
        panel,
        text=(
            f"Block {int(summary.get('block_serial') or 0)}: "
            f"{str(recommendation.get('action') or '').upper()}\n"
            "Abort restores the committed pre-position through the normal serial YASE path. "
            "This is not an emergency stop."
        ),
        justify="left",
        wraplength=1200,
    ).pack(anchor="w", pady=(4, 4))
    ttk.Label(panel, textvariable=countdown).pack(anchor="w", pady=(0, 4))
    nested_frame = ttk.LabelFrame(
        panel,
        text="Current nested 4D block - measured alignment scores",
        padding=2,
    )
    nested_frame.pack(fill="both", expand=True, pady=(0, 6))
    current_layout = as_dict(visual.get("current_layout")) or current_block_heatmap_layout(
        list(visual.get("current_visits") or [])
    )
    draw_current_heatmap_matrix(nested_frame, current_layout)
    ttk.Button(
        panel,
        text="ABORT - restore pre-position",
        command=lambda: finish("abort", "operator"),
    ).pack(fill="x")
    root.protocol("WM_DELETE_WINDOW", lambda: finish("abort", "window_close"))
    root.bind("<Escape>", lambda _event: finish("abort", "escape"))
    root.after(0, lambda: update_countdown(ABORT_COUNTDOWN_MS))
    root.mainloop()
    return result


def run_review_ui(request: JsonDict) -> JsonDict:
    import tkinter as tk
    from tkinter import ttk

    summary = as_dict(request.get("state_summary"))
    visual = as_dict(request.get("visualization"))
    exposure_control = as_dict(summary.get("exposure_control"))
    exposure_status = (
        f"exposure {float(exposure_control.get('current_commanded_exposure') or FIXED_OPTIMIZER_COMMANDED_SETTINGS['camera_exposure']):.6g}"
        f" ({int(exposure_control.get('reduction_count') or 0)} reduction(s))"
    )
    final = str(request.get("kind") or "") == "final_history"
    root = tk.Tk()
    root.title("Optical optimizer - final history" if final else "Optical optimizer - block review")
    root.geometry("1280x900")
    try:
        root.state("zoomed")
    except tk.TclError:
        pass
    root.lift()
    root.attributes("-topmost", True)
    root.after(200, lambda: root.attributes("-topmost", False))
    result: JsonDict = {"action": "close" if final else "cancel"}

    panel = ttk.Frame(root, padding=4)
    panel.pack(fill="both", expand=True)
    algorithm_name = str(summary.get("algorithm_name") or "Optical optimizer")
    recommendation = as_dict(summary.get("recommendation"))
    if final:
        status_text = (
            f"{algorithm_name}  |  {str(summary.get('terminal_status') or 'complete').upper()}  |  "
            f"{summary.get('terminal_reason') or ''}  |  normalized score "
            f"{format_optional(summary.get('best_confirmed_score'))}  |  "
            f"{int(summary.get('sample_count') or 0)}/"
            f"{int(summary.get('maximum_samples') or 0)} samples  |  "
            f"duration {format_duration_seconds(summary.get('duration_seconds'))}  |  "
            f"{exposure_status}"
        )
        ttk.Label(
            panel,
            text=status_text,
            font=("TkDefaultFont", 10, "bold"),
        ).pack(anchor="w", pady=(0, 4))
    else:
        ttk.Label(
            panel,
            text=algorithm_name,
            font=("TkDefaultFont", 13, "bold"),
        ).pack(anchor="w")
        status_text = (
            f"Block {int(summary.get('block_serial') or 0)} ({summary.get('block_kind')}) at "
            f"{float(summary.get('step_um') or 0):g} um\n"
            f"Recommendation: {str(recommendation.get('action') or '').upper()} - "
            f"{recommendation.get('reason') or ''}\n"
            f"Gain {float(recommendation.get('gain') or 0):.6g}; threshold "
            f"{float(recommendation.get('threshold') or 0):.6g}; confirmed best "
            f"{format_optional(summary.get('best_confirmed_score'))}\n"
            f"Elapsed {format_duration_seconds(summary.get('elapsed_seconds'))}  |  "
            f"{exposure_status}; scores are normalized by fresh measured exposure"
        )
        ttk.Label(panel, text=status_text, justify="left", wraplength=1200).pack(
            anchor="w", pady=(4, 8)
        )

    notebook = ttk.Notebook(panel)
    notebook.pack(fill="both", expand=True)
    current_tab = ttk.Frame(notebook)
    history_tab = ttk.Frame(notebook)
    slices_tab = ttk.Frame(notebook)
    score_tab = ttk.Frame(notebook)
    notebook.add(current_tab, text="Current nested 4D block")
    notebook.add(history_tab, text="Compact physical history")
    notebook.add(slices_tab, text="Measured Z/Y slices")
    notebook.add(score_tab, text="Score and four stages")

    current_layout = as_dict(visual.get("current_layout")) or current_block_heatmap_layout(
        list(visual.get("current_visits") or [])
    )
    history_layout = as_dict(visual.get("history_layout")) or history_overlay_layout(
        list(visual.get("draw_cells") or [])
    )
    draw_current_heatmap_matrix(current_tab, current_layout)
    draw_history_overlay(history_tab, history_layout)
    draw_slices(slices_tab, list(visual.get("visits") or []))
    draw_score_history(score_tab, list(visual.get("visits") or []))
    if final:
        notebook.select(history_tab)

    buttons = ttk.Frame(panel)
    buttons.pack(fill="x", pady=(8, 0))

    def choose(action: str) -> None:
        result["action"] = action
        root.destroy()

    if final:
        ttk.Button(buttons, text="Close final history", command=lambda: choose("close")).pack(side="right")
        root.protocol("WM_DELETE_WINDOW", lambda: choose("close"))
    else:
        label = str(recommendation.get("action") or "recommendation").replace("_", " ").title()
        ttk.Button(buttons, text=f"Approve: {label}", command=lambda: choose("approve")).pack(side="left", padx=4)
        ttk.Button(buttons, text="Finish at confirmed best", command=lambda: choose("finish")).pack(side="left", padx=4)
        ttk.Button(buttons, text="Cancel and restore original", command=lambda: choose("cancel")).pack(side="right", padx=4)
        root.protocol("WM_DELETE_WINDOW", lambda: choose("cancel"))
    root.mainloop()
    return result


def draw_current_heatmap_matrix(parent: Any, layout_value: Any) -> None:
    import tkinter as tk

    layout = as_dict(layout_value)
    panels = [as_dict(value) for value in list(layout.get("panels") or [])]
    z2_axis = [as_dict(value) for value in list(layout.get("z2_axis") or [])]
    y2_axis = [as_dict(value) for value in list(layout.get("y2_axis") or [])]
    canvas = tk.Canvas(
        parent, width=1000, height=680, bg="#10141c", highlightthickness=0
    )
    canvas.pack(fill="both", expand=True, padx=5, pady=5)
    canvas.create_text(
        14,
        12,
        text="CURRENT NESTED 4D SCALAR FIELD",
        fill="#f3f6fb",
        anchor="nw",
        font=("TkDefaultFont", 10, "bold"),
        tags=("history_static",),
    )
    canvas.create_text(
        14,
        34,
        text=(
            "Outer plane: Ball 2 Z2/Y2. Each outlined panel is a Ball 1 Z1/Y1 "
            "heatmap. Color is exposure-normalized score; blank space is unmeasured."
        ),
        fill="#c6d0dd",
        anchor="nw",
        tags=("history_static",),
    )
    canvas.create_text(
        14,
        53,
        text=(
            "Panels and cells use nearest Ball 2/Ball 1 step slots; exact adaptive "
            "coordinates remain in hover. Filled squares occupy complete grid cells."
        ),
        fill="#8f9bad",
        anchor="nw",
        tags=("history_static",),
    )
    if not panels:
        canvas.create_text(500, 340, text="No measured points", fill="#aaaaaa")
        return

    plot_box = (110.0, 135.0, 970.0, 560.0)
    cell_half_span_um = float(layout.get("cell_half_span_um") or 0.0)
    x_values = [
        value
        for panel in panels
        for value in (
            float(panel["display_left_um"]),
            float(panel["display_right_um"]),
        )
    ] + [
        float(point["display_x_um"]) + direction * cell_half_span_um
        for panel in panels
        for point in list(panel.get("points") or [])
        for direction in (-1.0, 1.0)
    ]
    y_values = [
        value
        for panel in panels
        for value in (
            float(panel["display_bottom_um"]),
            float(panel["display_top_um"]),
        )
    ] + [
        float(point["display_y_um"]) + direction * cell_half_span_um
        for panel in panels
        for point in list(panel.get("points") or [])
        for direction in (-1.0, 1.0)
    ]
    transform, pixels_per_um = fitted_canvas_transform(
        min(x_values),
        max(x_values),
        min(y_values),
        max(y_values),
        plot_box,
        padding_factor=1.0,
    )
    plot_left, plot_top, plot_right, plot_bottom = plot_box
    canvas.create_rectangle(
        plot_left, plot_top, plot_right, plot_bottom, outline="#526070"
    )
    canvas.create_text(
        (plot_left + plot_right) / 2,
        82,
        text="Ball 2 Z2 offset from block center (um)  ->",
        fill="#ef5350",
        font=("TkDefaultFont", 9, "bold"),
    )
    for value in z2_axis:
        x, _unused = transform(
            float(value["display_center_um"]), max(y_values)
        )
        canvas.create_text(
            x,
            plot_top - 4,
            text=f"{float(value['coordinate_um']):+.3f}",
            fill="#ef9a9a",
            anchor="sw",
            angle=90,
            font=("TkDefaultFont", 7),
        )
    for value in y2_axis:
        _unused, y = transform(
            min(x_values), float(value["display_center_um"])
        )
        canvas.create_text(
            plot_left - 5,
            y,
            text=f"{float(value['coordinate_um']):+.3f}",
            fill="#ce93d8",
            anchor="e",
            font=("TkDefaultFont", 7),
        )
    canvas.create_text(
        24,
        (plot_top + plot_bottom) / 2,
        text="Ball 2 Y2 offset from block center (um)  ->",
        fill="#ab47bc",
        angle=90,
        font=("TkDefaultFont", 9, "bold"),
    )

    step_um = float(layout.get("step_um") or 0.0)
    low = float(layout.get("score_low") or 0.0)
    high = float(layout.get("score_high") or 0.0)
    hit_regions: list[JsonDict] = []
    for panel in panels:
        left, top = transform(
            float(panel["display_left_um"]), float(panel["display_top_um"])
        )
        right, bottom = transform(
            float(panel["display_right_um"]), float(panel["display_bottom_um"])
        )
        canvas.create_rectangle(
            left,
            top,
            right,
            bottom,
            fill="#151c25",
            outline="",
            width=0,
        )
        center_x_um = 3.0 * float(panel["center_z2_um"])
        center_y_um = 3.0 * float(panel["center_y2_um"])
        if right - left >= 62 and bottom - top >= 62:
            canvas.create_text(
                (left + right) / 2,
                bottom - 8,
                text="Z1 ->",
                fill="#ff8c42",
                font=("TkDefaultFont", 7),
            )
            canvas.create_text(
                left + 8,
                (top + bottom) / 2,
                text="Y1",
                fill="#42a5f5",
                angle=90,
                font=("TkDefaultFont", 7),
            )
        for point_value in list(panel.get("points") or []):
            point = as_dict(point_value)
            x, y = transform(
                float(point["display_x_um"]), float(point["display_y_um"])
            )
            size = (
                float(layout.get("cell_half_span_um") or 0.0)
                * pixels_per_um
            )
            color = heatmap_score_color(
                float(point.get("score") or 0.0), low, high
            )
            canvas.create_rectangle(
                x - size,
                y - size,
                x + size,
                y + size,
                fill=color,
                outline=color,
                width=0,
            )
            center_cell = bool(point.get("is_ball1_block_center_cell"))
            if center_cell:
                draw_ball1_center_scaled_border(
                    canvas, x - size, y - size, x + size, y + size, point
                )
            stack_count = int(point.get("stack_count") or 1)
            if stack_count > 1:
                canvas.create_text(
                    x + size - 2,
                    y - size + 2,
                    text=str(stack_count),
                    fill="#ffffff",
                    anchor="ne",
                    font=("TkDefaultFont", 7, "bold"),
                )
            hit_regions.append(
                (
                    (x - size, y - size, x + size, y + size),
                    current_stack_detail(panel, point),
                )
            )
        for fraction in (-0.5, 0.5):
            x, _unused = transform(
                center_x_um + fraction * step_um, center_y_um
            )
            canvas.create_line(x, top, x, bottom, fill="#34404e")
            _unused, y = transform(
                center_x_um, center_y_um + fraction * step_um
            )
            canvas.create_line(left, y, right, y, fill="#34404e")
        canvas.create_rectangle(
            left,
            top,
            right,
            bottom,
            outline="#8795a8",
            width=2,
        )

    draw_score_legend(canvas, 810.0, 8.0, low, high)
    draw_ball1_center_cell_legend(canvas, 14.0, 78.0)

    hover_text = (
        "Hover a measured cell for its complete measured stack and exact "
        "four-axis values."
    )
    hover = canvas.create_text(
        14,
        608,
        text=hover_text,
        fill="#c6d0dd",
        anchor="nw",
        width=960,
    )

    def on_motion(event: Any) -> None:
        text = hover_text
        for (x1, y1, x2, y2), detail in reversed(hit_regions):
            if x1 <= event.x <= x2 and y1 <= event.y <= y2:
                text = detail
                break
        canvas.itemconfigure(hover, text=text)

    canvas.bind("<Motion>", on_motion)


def history_canvas_geometry(layout_value: Any) -> JsonDict:
    """Return the enlarged fixed history frame and its physical scale."""

    layout = as_dict(layout_value)
    x_low = finite_float(layout.get("x_low_um"), "history x_low_um")
    x_high = finite_float(layout.get("x_high_um"), "history x_high_um")
    y_low = finite_float(layout.get("y_low_um"), "history y_low_um")
    y_high = finite_float(layout.get("y_high_um"), "history y_high_um")
    x_span = max(x_high - x_low, 0.2)
    y_span = max(y_high - y_low, 0.2)
    pixels_per_um = HISTORY_PANEL_SIZE_PX / (2.0 * HISTORY_PANEL_HALF_SPAN_UM)
    plot_width = x_span * pixels_per_um
    plot_height = y_span * pixels_per_um
    content_width = max(
        HISTORY_CONTENT_MIN_WIDTH_PX,
        plot_width + 2.0 * HISTORY_PLOT_MARGIN_X_PX,
    )
    content_height = max(
        HISTORY_CONTENT_MIN_HEIGHT_PX,
        plot_height + 2.0 * HISTORY_PLOT_MARGIN_Y_PX,
    )
    plot_left = 0.5 * (content_width - plot_width)
    plot_top = 0.5 * (content_height - plot_height)
    return {
        "pixels_per_um": pixels_per_um,
        "content_width": content_width,
        "content_height": content_height,
        "plot_box": (
            plot_left,
            plot_top,
            plot_left + plot_width,
            plot_top + plot_height,
        ),
    }


def draw_history_overlay(parent: Any, layout_value: Any) -> None:
    import tkinter as tk
    from tkinter import ttk

    layout = as_dict(layout_value)
    panels = [as_dict(value) for value in list(layout.get("panels") or [])]
    accepted_trace = [
        as_dict(value) for value in list(layout.get("accepted_trace") or [])
    ]
    z2_axis = [as_dict(value) for value in list(layout.get("z2_axis") or [])]
    y2_axis = [as_dict(value) for value in list(layout.get("y2_axis") or [])]
    z2_major_ticks = [
        as_dict(value)
        for value in list(layout.get("z2_major_ticks") or z2_axis)
    ]
    y2_major_ticks = [
        as_dict(value)
        for value in list(layout.get("y2_major_ticks") or y2_axis)
    ]
    body = ttk.Frame(parent)
    body.pack(fill="both", expand=True)
    canvas = tk.Canvas(
        body, width=1400, height=1050, bg="#10141c", highlightthickness=0
    )
    canvas.pack(fill="both", expand=True, padx=2, pady=2)
    if not panels:
        canvas.create_text(700, 525, text="No measured history", fill="#aaaaaa")
        return

    x_low = float(layout["x_low_um"])
    x_high = float(layout["x_high_um"])
    y_low = float(layout["y_low_um"])
    y_high = float(layout["y_high_um"])
    geometry = history_canvas_geometry(layout)
    pixels_per_um = float(geometry["pixels_per_um"])
    content_width = float(geometry["content_width"])
    content_height = float(geometry["content_height"])
    plot_left, plot_top, plot_right, plot_bottom = tuple(geometry["plot_box"])

    def transform(x_um: float, y_um: float) -> tuple[float, float]:
        return (
            plot_left + (float(x_um) - x_low) * pixels_per_um,
            plot_top + (y_high - float(y_um)) * pixels_per_um,
        )

    canvas.configure(
        scrollregion=(0.0, 0.0, content_width, content_height), cursor="fleur"
    )
    canvas.create_rectangle(
        plot_left,
        plot_top,
        plot_right,
        plot_bottom,
        outline="#526070",
        tags=("history_static",),
    )
    canvas.create_text(
        (plot_left + plot_right) / 2,
        14,
        text="Ball 2 Z2 (um)",
        fill="#ef5350",
        font=("TkDefaultFont", 9, "bold"),
        tags=("history_static",),
    )
    zoom_level = 1.0
    zoom_offset_x = 0.0
    zoom_offset_y = 0.0
    z2_coordinates = [float(value["coordinate_um"]) for value in z2_axis]
    y2_coordinates = [float(value["coordinate_um"]) for value in y2_axis]

    def zoom_tick_step() -> float:
        return history_zoom_tick_step(zoom_level)

    def tick_values(values: list[float], step: float) -> list[float]:
        if not values:
            return []
        first = math.ceil((min(values) - 1e-12) / step)
        last = math.floor((max(values) + 1e-12) / step)
        return [index * step for index in range(first, last + 1)]

    def redraw_axis_ticks() -> None:
        canvas.delete("history_axis_tick")
        step = zoom_tick_step()
        for coordinate_um in tick_values(z2_coordinates, step):
            base_x, _unused = transform(
                HISTORY_OUTER_SCALE * coordinate_um, float(layout["y_high_um"])
            )
            tick_x = base_x * zoom_level + zoom_offset_x
            if tick_x < plot_left - 1e-9 or tick_x > plot_right + 1e-9:
                continue
            canvas.create_text(
                tick_x,
                plot_top - 4,
                text=f"{coordinate_um:+.3f}",
                fill="#ef9a9a",
                anchor="sw",
                angle=90,
                font=("TkDefaultFont", 7),
                tags=("history_axis_tick",),
            )
        for coordinate_um in tick_values(y2_coordinates, step):
            _unused, base_y = transform(
                float(layout["x_low_um"]), HISTORY_OUTER_SCALE * coordinate_um
            )
            tick_y = base_y * zoom_level + zoom_offset_y
            if tick_y < plot_top - 1e-9 or tick_y > plot_bottom + 1e-9:
                continue
            canvas.create_text(
                plot_left - 5,
                tick_y,
                text=f"{coordinate_um:+.3f}",
                fill="#ce93d8",
                anchor="e",
                font=("TkDefaultFont", 7),
                tags=("history_axis_tick",),
            )

    redraw_axis_ticks()
    canvas.create_text(
        14,
        (plot_top + plot_bottom) / 2,
        text="Ball 2 Y2 (um)",
        fill="#ab47bc",
        angle=90,
        font=("TkDefaultFont", 9, "bold"),
        tags=("history_static",),
    )
    low = float(layout.get("score_low") or 0.0)
    high = float(layout.get("score_high") or 0.0)
    hit_regions: list[tuple[tuple[float, float, float, float], str]] = []
    # Draw complete panel groups from back to front.  Coarse/old panels are
    # painted first; fine/new panels and their outlines remain on top.
    for panel in sorted(panels, key=history_panel_layer_key):
        coarse_panel = (
            float(panel.get("coarsest_step_um") or 0.0)
            >= OPTIMIZER_INITIAL_STEP_UM - 1e-12
        )
        for point in sorted(
            [as_dict(value) for value in list(panel.get("points") or [])],
            key=lambda value: int(value.get("sequence") or 0),
        ):
            x, y = transform(
                float(point["display_x_um"]), float(point["display_y_um"])
            )
            if bool(point.get("outlier")):
                edge_x, edge_y = transform(
                    float(point["edge_x_um"]), float(point["edge_y_um"])
                )
                canvas.create_line(
                    edge_x,
                    edge_y,
                    x,
                    y,
                    fill="#a9b6c7",
                    width=1,
                    dash=(2, 3),
                    tags=("history_zoom", "history_geometry"),
                )
            size = float(point.get("marker_half_um") or 0.0) * pixels_per_um
            color = heatmap_score_color(float(point.get("score") or 0.0), low, high)
            canvas.create_rectangle(
                x - size,
                y - size,
                x + size,
                y + size,
                fill=color,
                outline=color,
                width=0,
                tags=("history_zoom", "history_geometry"),
            )
            center_cell = bool(point.get("is_ball1_block_center_cell"))
            if center_cell:
                draw_ball1_center_scaled_border(
                    canvas,
                    x - size,
                    y - size,
                    x + size,
                    y + size,
                    point,
                    tags=("history_zoom", "history_geometry"),
                )
            stack_count = int(point.get("stack_count") or 1)
            if stack_count > 1:
                canvas.create_text(
                    x + size - 2,
                    y - size + 2,
                    text=str(stack_count),
                    fill="#ffffff",
                    anchor="ne",
                    font=("TkDefaultFont", 7, "bold"),
                    tags=("history_zoom", "history_geometry"),
                )
            detail = history_stack_detail(panel, point)
            hit_regions.append(
                {
                    "bounds": (x - size, y - size, x + size, y + size),
                    "detail": detail,
                    "panel": panel,
                    "point": point,
                }
            )

        left, top = transform(
            float(panel["display_left_um"]), float(panel["display_top_um"])
        )
        right, bottom = transform(
            float(panel["display_right_um"]), float(panel["display_bottom_um"])
        )
        canvas.create_rectangle(
            left,
            top,
            right,
            bottom,
            fill="",
            outline="#3f4a58" if coarse_panel else "#29313b",
            width=1,
            dash=() if coarse_panel else (2, 5),
            tags=("history_zoom", "history_geometry", "history_panel"),
        )

    # Draw only the accepted optimiser centres, after every panel group, so the
    # concise route to the confirmed pose stays legible above measured cells.
    trace_points = [
        transform(float(node["display_x_um"]), float(node["display_y_um"]))
        for node in accepted_trace
    ]
    for (start_x, start_y), (end_x, end_y) in zip(
        trace_points, trace_points[1:]
    ):
        canvas.create_line(
            start_x,
            start_y,
            end_x,
            end_y,
            fill="#ff8a65",
            width=3,
            arrow=tk.LAST,
            arrowshape=(10, 12, 4),
            tags=("history_zoom", "history_trace"),
        )
    for (x, y), node in zip(trace_points, accepted_trace):
        radius = 4.0
        canvas.create_oval(
            x - radius,
            y - radius,
            x + radius,
            y + radius,
            fill="#ff8a65",
            outline="#10141c",
            width=1,
            tags=("history_zoom", "history_trace"),
        )
        if bool(node.get("is_final")):
            ring_radius = 8.0
            canvas.create_oval(
                x - ring_radius,
                y - ring_radius,
                x + ring_radius,
                y + ring_radius,
                fill="",
                outline="#ffffff",
                width=2,
                tags=("history_zoom", "history_trace"),
            )

    # Canvas items are not natively clipped by a rectangle.  Opaque masks keep
    # zoomed/panned history inside the fixed plot frame; static titles, frame,
    # and ticks are raised above the masks below.
    mask_extent = 10000.0
    for mask_box in (
        (-mask_extent, -mask_extent, mask_extent, plot_top - 1.0),
        (-mask_extent, plot_bottom + 1.0, mask_extent, mask_extent),
        (-mask_extent, plot_top, plot_left - 1.0, plot_bottom),
        (plot_right + 1.0, plot_top, mask_extent, plot_bottom),
    ):
        canvas.create_rectangle(
            *mask_box,
            fill="#10141c",
            outline="#10141c",
            width=0,
            tags=("history_viewport_mask",),
        )

    draw_score_legend(
        canvas,
        content_width - 350.0,
        8.0,
        low,
        high,
        title="EXPOSURE-NORMALIZED SCORE (P10-P90)",
    )
    draw_ball1_center_cell_legend(
        canvas,
        14.0,
        14.0,
        tags=("history_static",),
    )
    hover_text = ""
    hover = canvas.create_text(
        plot_left + 8.0,
        plot_bottom - 8.0,
        text=hover_text,
        fill="#f3f6fb",
        anchor="sw",
        width=max(100.0, plot_right - plot_left - 16.0),
        tags=("history_static",),
    )

    canvas.tag_raise("history_static")
    redraw_axis_ticks()

    pinned = {"signature": (), "index": 0}

    def hit_regions_at(
        event_x: float, event_y: float
    ) -> list[JsonDict]:
        return [
            region
            for region in reversed(hit_regions)
            if tuple(region["bounds"])[0] <= event_x <= tuple(region["bounds"])[2]
            and tuple(region["bounds"])[1]
            <= event_y
            <= tuple(region["bounds"])[3]
        ]

    def clear_history_popup() -> None:
        canvas.delete("history_popup")

    def render_square_popup(
        region: JsonDict, event_x: float, event_y: float
    ) -> None:
        clear_history_popup()
        point = as_dict(region.get("point"))
        popup_width = 236.0
        popup_height = 70.0
        popup_x = min(
            max(event_x + 12.0, plot_left + 8.0),
            plot_right - popup_width - 8.0,
        )
        popup_y = event_y + 16.0
        if popup_y + popup_height > plot_bottom - 8.0:
            popup_y = event_y - popup_height - 16.0
        popup_y = min(
            max(popup_y, plot_top + 8.0),
            plot_bottom - popup_height - 8.0,
        )
        canvas.create_rectangle(
            popup_x,
            popup_y,
            popup_x + popup_width,
            popup_y + popup_height,
            fill="#151a22",
            outline="#90a4ae",
            width=1,
            tags=("history_popup",),
        )
        canvas.create_text(
            popup_x + 10.0,
            popup_y + 9.0,
            text=f"NORMALIZED SCORE  {float(point.get('score') or 0):.5f}",
            fill="#ffd740",
            anchor="nw",
            font=("TkFixedFont", 10, "bold"),
            tags=("history_popup",),
        )
        canvas.create_text(
            popup_x + 10.0,
            popup_y + 33.0,
            text=(
                f"Z1 {float(point.get('z1_um') or 0):+.4f}   "
                f"Y1 {float(point.get('y1_um') or 0):+.4f}\n"
                f"Z2 {float(point.get('z2_um') or 0):+.4f}   "
                f"Y2 {float(point.get('y2_um') or 0):+.4f}"
            ),
            fill="#d7f3ff",
            anchor="nw",
            font=("TkFixedFont", 9, "bold"),
            tags=("history_popup",),
        )

    def on_motion(event: Any) -> None:
        text = hover_text
        event_x = float(canvas.canvasx(event.x))
        event_y = float(canvas.canvasy(event.y))
        matches = hit_regions_at(event_x, event_y)
        if matches:
            point = as_dict(matches[0].get("point"))
            stack_count = int(point.get("stack_count") or 1)
            text = (
                f"Click to inspect | {stack_count} measured "
                f"value{'s' if stack_count != 1 else ''}"
            )
        canvas.itemconfigure(hover, text=text)

    pan_anchor = {
        "x": 0.0,
        "y": 0.0,
        "start_x": 0.0,
        "start_y": 0.0,
        "travel": 0.0,
        "active": False,
    }

    def pan_start(event: Any) -> None:
        event_x = float(canvas.canvasx(event.x))
        event_y = float(canvas.canvasy(event.y))
        pan_anchor["active"] = (
            plot_left <= event_x <= plot_right and plot_top <= event_y <= plot_bottom
        )
        pan_anchor["x"] = float(event.x)
        pan_anchor["y"] = float(event.y)
        pan_anchor["start_x"] = float(event.x)
        pan_anchor["start_y"] = float(event.y)
        pan_anchor["travel"] = 0.0

    def pan_move(event: Any) -> None:
        nonlocal zoom_offset_x, zoom_offset_y
        if not pan_anchor["active"]:
            return
        move_x = float(event.x) - float(pan_anchor["x"])
        move_y = float(event.y) - float(pan_anchor["y"])
        if abs(move_x) <= 1e-12 and abs(move_y) <= 1e-12:
            return
        pan_anchor["travel"] = float(pan_anchor["travel"]) + math.hypot(
            move_x, move_y
        )
        clear_history_popup()
        canvas.move("history_zoom", move_x, move_y)
        zoom_offset_x += move_x
        zoom_offset_y += move_y
        translate_hit_regions(move_x, move_y)
        constrain_history_to_viewport()
        pan_anchor["x"] = float(event.x)
        pan_anchor["y"] = float(event.y)
        redraw_axis_ticks()

    def pan_stop(event: Any) -> None:
        was_active = bool(pan_anchor["active"])
        pan_anchor["active"] = False
        if not was_active or float(pan_anchor["travel"]) > 4.0:
            return
        event_x = float(canvas.canvasx(event.x))
        event_y = float(canvas.canvasy(event.y))
        matches = hit_regions_at(event_x, event_y)
        if not matches:
            pinned.update({"signature": (), "index": 0})
            canvas.itemconfigure(hover, text="")
            clear_history_popup()
            return
        signature = tuple(str(region.get("detail") or "") for region in matches)
        if signature == pinned["signature"]:
            selected_index = (int(pinned["index"]) + 1) % len(matches)
        else:
            selected_index = 0
        pinned.update(
            {
                "signature": signature,
                "index": selected_index,
            }
        )
        canvas.itemconfigure(hover, text="")
        render_square_popup(matches[selected_index], event_x, event_y)

    initial_geometry_bbox = canvas.bbox("history_geometry")

    def scale_hit_regions(focus_x: float, focus_y: float, factor: float) -> None:
        for region in hit_regions:
            x1, y1, x2, y2 = tuple(region["bounds"])
            region["bounds"] = (
                focus_x + (x1 - focus_x) * factor,
                focus_y + (y1 - focus_y) * factor,
                focus_x + (x2 - focus_x) * factor,
                focus_y + (y2 - focus_y) * factor,
            )

    def translate_hit_regions(move_x: float, move_y: float) -> None:
        for region in hit_regions:
            x1, y1, x2, y2 = tuple(region["bounds"])
            region["bounds"] = (
                x1 + move_x,
                y1 + move_y,
                x2 + move_x,
                y2 + move_y,
            )

    def constrain_history_to_viewport() -> None:
        nonlocal zoom_offset_x, zoom_offset_y
        bounds = canvas.bbox("history_geometry")
        if bounds is None:
            return
        correction_x, correction_y = history_viewport_translation(
            tuple(float(value) for value in bounds),
            (plot_left, plot_top, plot_right, plot_bottom),
        )
        if abs(correction_x) <= 1e-12 and abs(correction_y) <= 1e-12:
            return
        canvas.move("history_zoom", correction_x, correction_y)
        translate_hit_regions(correction_x, correction_y)
        zoom_offset_x += correction_x
        zoom_offset_y += correction_y

    def apply_zoom(multiplier: float, focus: tuple[float, float] | None = None) -> None:
        nonlocal zoom_level, zoom_offset_x, zoom_offset_y
        clear_history_popup()
        requested = min(4.0, max(0.65, zoom_level * float(multiplier)))
        factor = requested / zoom_level
        if abs(factor - 1.0) <= 1e-12:
            return
        bounds = canvas.bbox("history_geometry")
        if bounds is None:
            return
        if focus is None:
            focus_x = 0.5 * (float(bounds[0]) + float(bounds[2]))
            focus_y = 0.5 * (float(bounds[1]) + float(bounds[3]))
        else:
            focus_x, focus_y = focus
        canvas.scale("history_zoom", focus_x, focus_y, factor, factor)
        scale_hit_regions(focus_x, focus_y, factor)
        zoom_offset_x = focus_x + (zoom_offset_x - focus_x) * factor
        zoom_offset_y = focus_y + (zoom_offset_y - focus_y) * factor
        zoom_level = requested
        constrain_history_to_viewport()
        redraw_axis_ticks()
        zoom_status.configure(text=f"{zoom_level:.0%}")

    def reset_zoom() -> None:
        nonlocal zoom_level, zoom_offset_x, zoom_offset_y
        clear_history_popup()
        bounds = canvas.bbox("history_geometry")
        if bounds is None or initial_geometry_bbox is None:
            return
        focus_x = 0.5 * (float(bounds[0]) + float(bounds[2]))
        focus_y = 0.5 * (float(bounds[1]) + float(bounds[3]))
        factor = 1.0 / zoom_level
        canvas.scale("history_zoom", focus_x, focus_y, factor, factor)
        scale_hit_regions(focus_x, focus_y, factor)
        zoom_level = 1.0
        restored = canvas.bbox("history_geometry")
        if restored is not None:
            target_x = 0.5 * (
                float(initial_geometry_bbox[0]) + float(initial_geometry_bbox[2])
            )
            target_y = 0.5 * (
                float(initial_geometry_bbox[1]) + float(initial_geometry_bbox[3])
            )
            restored_x = 0.5 * (float(restored[0]) + float(restored[2]))
            restored_y = 0.5 * (float(restored[1]) + float(restored[3]))
            move_x = target_x - restored_x
            move_y = target_y - restored_y
            canvas.move("history_zoom", move_x, move_y)
            translate_hit_regions(move_x, move_y)
        zoom_offset_x = 0.0
        zoom_offset_y = 0.0
        constrain_history_to_viewport()
        redraw_axis_ticks()
        zoom_status.configure(text="100%")

    def zoom_wheel(event: Any) -> str:
        multiplier = 1.2 if float(event.delta) > 0 else 1.0 / 1.2
        apply_zoom(
            multiplier,
            (
                float(canvas.canvasx(event.x)),
                float(canvas.canvasy(event.y)),
            ),
        )
        return "break"

    canvas.bind("<Motion>", on_motion)
    canvas.bind("<ButtonPress-1>", pan_start)
    canvas.bind("<B1-Motion>", pan_move)
    canvas.bind("<ButtonRelease-1>", pan_stop)
    canvas.bind("<MouseWheel>", zoom_wheel)

    toolbar = ttk.Frame(parent)
    toolbar.pack(fill="x", padx=5, pady=(5, 0), before=body)
    ttk.Label(toolbar, text="History zoom:").pack(side="left")
    ttk.Button(toolbar, text="-", width=3, command=lambda: apply_zoom(1.0 / 1.2)).pack(
        side="left", padx=(6, 2)
    )
    ttk.Button(toolbar, text="Fit", width=5, command=reset_zoom).pack(
        side="left", padx=2
    )
    ttk.Button(toolbar, text="+", width=3, command=lambda: apply_zoom(1.2)).pack(
        side="left", padx=2
    )
    zoom_status = ttk.Label(toolbar, text="100%", width=6)
    zoom_status.pack(side="left", padx=(6, 12))
    ttk.Label(
        toolbar,
        text="Wheel: zoom  |  drag: pan  |  click: score + position (repeat to cycle)",
    ).pack(side="left")


def fitted_canvas_transform(
    x_low: float,
    x_high: float,
    y_low: float,
    y_high: float,
    plot_box: tuple[float, float, float, float],
    *,
    padding_factor: float = 1.08,
) -> tuple[Any, float]:
    """Fit measured data to a canvas while preserving projected aspect ratio."""

    plot_left, plot_top, plot_right, plot_bottom = plot_box
    x_center = 0.5 * (x_low + x_high)
    y_center = 0.5 * (y_low + y_high)
    x_span = max(x_high - x_low, 0.2)
    y_span = max(y_high - y_low, 0.2)
    if padding_factor < 1.0:
        raise ValueError("canvas padding factor cannot be less than one")
    pixels_per_um = min(
        (plot_right - plot_left) / (padding_factor * x_span),
        (plot_bottom - plot_top) / (padding_factor * y_span),
    )
    canvas_center_x = 0.5 * (plot_left + plot_right)
    canvas_center_y = 0.5 * (plot_top + plot_bottom)

    def transform(x_um: float, y_um: float) -> tuple[float, float]:
        return (
            canvas_center_x + (float(x_um) - x_center) * pixels_per_um,
            canvas_center_y - (float(y_um) - y_center) * pixels_per_um,
        )

    return transform, pixels_per_um


def draw_score_legend(
    canvas: Any,
    left: float,
    top: float,
    low: float,
    high: float,
    *,
    title: str = "EXPOSURE-NORMALIZED SCORE",
) -> None:
    canvas.create_text(
        left,
        top,
        text=title,
        fill="#f3f6fb",
        anchor="nw",
        font=("TkDefaultFont", 8, "bold"),
    )
    bar_top = top + 20.0
    bar_bottom = bar_top + 22.0
    width = 17.0
    for index, color_value in enumerate(HEATMAP_SCORE_COLORS):
        color = "#" + "".join(f"{channel:02x}" for channel in color_value)
        canvas.create_rectangle(
            left + index * width,
            bar_top,
            left + (index + 1) * width,
            bar_bottom,
            fill=color,
            outline=color,
        )
    canvas.create_text(
        left,
        bar_bottom + 5,
        text=f"low {low:.5g}",
        fill="#aeb9c9",
        anchor="nw",
    )
    canvas.create_text(
        left + len(HEATMAP_SCORE_COLORS) * width,
        bar_bottom + 5,
        text=f"high {high:.5g}",
        fill="#aeb9c9",
        anchor="ne",
    )


def draw_ball1_center_cell_legend(
    canvas: Any,
    left: float,
    top: float,
    *,
    tags: tuple[str, ...] = (),
) -> None:
    """Explain the directional scaled border identifying a scan block's origin."""

    size = 16.0
    legend_point = {
        "ball1_center_distance_from_optical_start_um": math.sqrt(2.0),
        "ball1_center_offsets_from_optical_start": [
            {"block_serial": 0, "z1_um": 1.0, "y1_um": -1.0}
        ]
    }
    canvas.create_rectangle(
        left,
        top,
        left + size,
        top + size,
        fill="",
        outline="#394554",
        width=0,
        tags=tags,
    )
    draw_ball1_center_scaled_border(
        canvas,
        left,
        top,
        left + size,
        top + size,
        legend_point,
        tags=tags,
    )
    canvas.create_text(
        left + size + 8.0,
        top + size / 2.0,
        text="B1 center: thick border side faces origin; more contrast = farther",
        fill="#f3f6fb",
        anchor="w",
        font=("TkDefaultFont", 8, "bold"),
        tags=tags,
    )


def ball1_origin_canvas_direction(point: JsonDict) -> tuple[float, float] | None:
    offsets = [
        as_dict(value)
        for value in list(point.get("ball1_center_offsets_from_optical_start") or [])
    ]
    if not offsets:
        return None
    latest = offsets[-1]
    center_z1_um = float(latest.get("z1_um") or 0.0)
    center_y1_um = float(latest.get("y1_um") or 0.0)
    magnitude = math.hypot(center_z1_um, center_y1_um)
    if magnitude <= 1e-12:
        return None
    # Canvas Y grows downward. From the displaced centre, the original Ball-1
    # position therefore lies at canvas vector (-DZ1, +DY1).
    return (-center_z1_um / magnitude, center_y1_um / magnitude)


def ball1_center_border_width(point: JsonDict) -> float:
    distance_value = point.get("ball1_center_distance_from_optical_start_um")
    if distance_value is None:
        offsets = [
            as_dict(value)
            for value in list(
                point.get("ball1_center_offsets_from_optical_start") or []
            )
        ]
        latest = offsets[-1] if offsets else {}
        distance_value = math.hypot(
            float(latest.get("z1_um") or 0.0),
            float(latest.get("y1_um") or 0.0),
        )
    distance_um = float(distance_value)
    return min(
        BALL1_CENTER_CELL_BORDER_MAX_WIDTH_PX,
        BALL1_CENTER_CELL_BORDER_MIN_WIDTH_PX
        + BALL1_CENTER_CELL_BORDER_PX_PER_UM * max(0.0, distance_um),
    )


def draw_ball1_center_scaled_border(
    canvas: Any,
    left: float,
    top: float,
    right: float,
    bottom: float,
    point: JsonDict,
    *,
    tags: tuple[str, ...] = (),
) -> None:
    """Draw only a magenta border, direction- and distance-scaled to origin."""

    direction = ball1_origin_canvas_direction(point)
    maximum_width = ball1_center_border_width(point)
    if direction is None:
        canvas.create_rectangle(
            left,
            top,
            right,
            bottom,
            fill="",
            outline=BALL1_CENTER_CELL_BORDER_COLOR,
            width=maximum_width,
            tags=tags,
        )
        return

    segment_count = 10
    perimeter: list[tuple[float, float]] = []
    for index in range(segment_count):
        fraction = index / segment_count
        perimeter.append((left + (right - left) * fraction, top))
    for index in range(segment_count):
        fraction = index / segment_count
        perimeter.append((right, top + (bottom - top) * fraction))
    for index in range(segment_count):
        fraction = index / segment_count
        perimeter.append((right - (right - left) * fraction, bottom))
    for index in range(segment_count):
        fraction = index / segment_count
        perimeter.append((left, bottom - (bottom - top) * fraction))
    perimeter.append(perimeter[0])

    center_x = (left + right) / 2.0
    center_y = (top + bottom) / 2.0
    half_width = max((right - left) / 2.0, 1e-12)
    half_height = max((bottom - top) / 2.0, 1e-12)
    for start, end in zip(perimeter, perimeter[1:]):
        middle_x = ((start[0] + end[0]) / 2.0 - center_x) / half_width
        middle_y = ((start[1] + end[1]) / 2.0 - center_y) / half_height
        radius = max(math.hypot(middle_x, middle_y), 1e-12)
        alignment = (
            middle_x * direction[0] + middle_y * direction[1]
        ) / radius
        toward_origin = 0.5 * (alignment + 1.0)
        width = BALL1_CENTER_CELL_BORDER_MIN_WIDTH_PX + toward_origin * (
            maximum_width - BALL1_CENTER_CELL_BORDER_MIN_WIDTH_PX
        )
        canvas.create_line(
            *start,
            *end,
            fill=BALL1_CENTER_CELL_BORDER_COLOR,
            width=width,
            tags=tags,
        )


def format_coordinate_range(low_value: Any, high_value: Any) -> str:
    low = float(low_value or 0.0)
    high = float(high_value or 0.0)
    if abs(high - low) <= 1e-12:
        return f"{low:+.3f}"
    return f"{low:+.3f}..{high:+.3f}"


def visualization_visit_detail(visit: JsonDict) -> str:
    exposure_min = visit.get("camera_exposure_min")
    exposure_max = visit.get("camera_exposure_max")
    factor_min = visit.get("exposure_normalization_factor_min")
    factor_max = visit.get("exposure_normalization_factor_max")
    exposure_detail = ""
    if exposure_min is not None and exposure_max is not None:
        exposure_text = (
            f"{float(exposure_min):.6g}"
            if abs(float(exposure_max) - float(exposure_min)) <= 1e-12
            else f"{float(exposure_min):.6g}..{float(exposure_max):.6g}"
        )
        factor_text = ""
        if factor_min is not None and factor_max is not None:
            factor_text = (
                f" | raw-signal normalization x{float(factor_min):.4g}"
                if abs(float(factor_max) - float(factor_min)) <= 1e-12
                else (
                    " | raw-signal normalization "
                    f"x{float(factor_min):.4g}..x{float(factor_max):.4g}"
                )
            )
        exposure_detail = f" | exposure {exposure_text}{factor_text}"
    return (
        f"#{int(visit.get('sequence') or 0)} block "
        f"{int(visit.get('block_serial') or 0)} at "
        f"{float(visit.get('step_um') or 0):g} um | {visit.get('role')} | "
        f"exposure-normalized score {float(visit.get('score') or 0):.6g}"
        f"{exposure_detail}\n"
        f"Measured from optical start: Z1 {float(visit.get('z1_um') or 0):+.3f}, "
        f"Y1 {float(visit.get('y1_um') or 0):+.3f}, "
        f"Z2 {float(visit.get('z2_um') or 0):+.3f}, "
        f"Y2 {float(visit.get('y2_um') or 0):+.3f} um"
    )


def ball1_center_offset_detail(point: JsonDict) -> str:
    offsets = [
        as_dict(value)
        for value in list(point.get("ball1_center_offsets_from_optical_start") or [])
    ]
    if not offsets:
        return ""
    details = ["Ball 1 scan center offset(s) from original optical start:"]
    details.extend(
        f"block {int(value.get('block_serial') or 0)}: ΔZ1 "
        f"{float(value.get('z1_um') or 0):+.3f} um, ΔY1 "
        f"{float(value.get('y1_um') or 0):+.3f} um"
        for value in offsets
    )
    return "\n".join(details)


def current_stack_detail(panel: JsonDict, point: JsonDict) -> str:
    stack = [as_dict(value) for value in list(point.get("stack") or [])]
    center_note = ""
    if bool(point.get("is_ball1_block_center_cell")):
        serials = ", ".join(
            str(value) for value in list(point.get("ball1_center_block_serials") or [])
        )
        center_note = f" BALL 1 BLOCK-CENTER CELL (block {serials});"
    header = (
        f"Ball 2 Z2 {format_coordinate_range(panel.get('z2_low_um'), panel.get('z2_high_um'))} um, "
        f"Y2 {format_coordinate_range(panel.get('y2_low_um'), panel.get('y2_high_um'))} um; "
        f"Ball 1 display cell Z1 {float(point.get('panel_z1_um') or 0):+.3f}, Y1 "
        f"{float(point.get('panel_y1_um') or 0):+.3f} um; exact requested Z1 "
        f"{format_coordinate_range(point.get('z1_low_um'), point.get('z1_high_um'))}, Y1 "
        f"{format_coordinate_range(point.get('y1_low_um'), point.get('y1_high_um'))} um;"
        f"{center_note} "
        f"{len(stack)} measured value{'s' if len(stack) != 1 else ''}."
    )
    details = [
        visualization_visit_detail(value).replace("\n", " | ") for value in stack
    ]
    center_detail = ball1_center_offset_detail(point)
    return "\n".join([header, *([center_detail] if center_detail else []), *details])


def history_stack_detail(panel: JsonDict, point: JsonDict) -> str:
    stack = [as_dict(value) for value in list(point.get("stack") or [])]
    center_note = ""
    if bool(point.get("is_ball1_block_center_cell")):
        serials = ", ".join(
            str(value) for value in list(point.get("ball1_center_block_serials") or [])
        )
        center_note = f" BALL 1 BLOCK-CENTER CELL (block {serials});"
    header = (
        f"Commanded Ball 2 slot Z2 {float(panel.get('target_z2_um') or 0):+.3f}, Y2 "
        f"{float(panel.get('target_y2_um') or 0):+.3f} um; commanded Ball 1 slot Z1 "
        f"{float(point.get('panel_z1_um') or 0):+.3f}, Y1 "
        f"{float(point.get('panel_y1_um') or 0):+.3f} um from block center;"
        f"{center_note} "
        f"{len(stack)} measured "
        f"value{'s' if len(stack) != 1 else ''}."
    )
    details = [
        visualization_visit_detail(value).replace("\n", " | ") for value in stack
    ]
    center_detail = ball1_center_offset_detail(point)
    return "\n".join([header, *([center_detail] if center_detail else []), *details])


def _draw_projected_map_legacy(parent: Any, values: list[Any], title: str) -> None:
    import tkinter as tk

    visits = [as_dict(value) for value in values]
    canvas = tk.Canvas(parent, width=1000, height=680, bg="#10141c", highlightthickness=0)
    canvas.pack(fill="both", expand=True, padx=5, pady=5)
    canvas.create_text(14, 12, text=title, fill="#f3f6fb", anchor="nw", font=("TkDefaultFont", 10, "bold"))
    canvas.create_text(
        14,
        34,
        text=(
            "4D scalar field: matrix columns/rows are Ball 2 (Z2/Y2); position inside "
            "each heatmap is Ball 1 (Z1/Y1); color is exposure-normalized grating score."
        ),
        fill="#c6d0dd",
        anchor="nw",
    )
    canvas.create_text(
        14,
        53,
        text=(
            "Rough overlay uses x = 3*Z2 + Z1 and y = 3*Y2 + Y1. "
            "Fine-step blocks overlay coarse blocks; blank space is unmeasured."
        ),
        fill="#8f9bad",
        anchor="nw",
    )
    if not visits:
        canvas.create_text(500, 340, text="No measured points", fill="#aaaaaa")
        return
    xs = [float(value.get("projected_x_um") or 0.0) for value in visits]
    ys = [float(value.get("projected_y_um") or 0.0) for value in visits]
    scores = [float(value.get("score") or 0.0) for value in visits]
    z1s = [float(value.get("z1_um") or 0.0) for value in visits]
    y1s = [float(value.get("y1_um") or 0.0) for value in visits]
    z2s = [float(value.get("z2_um") or 0.0) for value in visits]
    y2s = [float(value.get("y2_um") or 0.0) for value in visits]
    span_x = max(max(xs) - min(xs), 0.2)
    span_y = max(max(ys) - min(ys), 0.2)
    low, high = min(scores), max(scores)
    plot_left, plot_top, plot_right, plot_bottom = 105.0, 120.0, 825.0, 555.0
    canvas.create_rectangle(
        plot_left,
        plot_top,
        plot_right,
        plot_bottom,
        outline="#526070",
        width=1,
    )
    canvas.create_text(
        (plot_left + plot_right) / 2,
        83,
        text=(
            "MATRIX COLUMNS  →  Ball 2 Z2 offset (um)  "
            f"[{min(z2s):+.3f}, {max(z2s):+.3f}]"
        ),
        fill="#ef5350",
        font=("TkDefaultFont", 9, "bold"),
    )
    canvas.create_text(
        24,
        (plot_top + plot_bottom) / 2,
        text=(
            "MATRIX ROWS  →  Ball 2 Y2 offset (um)  "
            f"[{min(y2s):+.3f}, {max(y2s):+.3f}]"
        ),
        fill="#ab47bc",
        angle=90,
        font=("TkDefaultFont", 9, "bold"),
    )
    canvas.create_text(
        (plot_left + plot_right) / 2,
        582,
        text=(
            "WITHIN EACH HEATMAP  →  Ball 1 Z1 offset (um)  "
            f"[{min(z1s):+.3f}, {max(z1s):+.3f}]"
        ),
        fill="#ff8c42",
        font=("TkDefaultFont", 9, "bold"),
    )
    canvas.create_text(
        852,
        (plot_top + plot_bottom) / 2,
        text=(
            "WITHIN EACH HEATMAP  →  Ball 1 Y1 offset (um)  "
            f"[{min(y1s):+.3f}, {max(y1s):+.3f}]"
        ),
        fill="#42a5f5",
        angle=90,
        font=("TkDefaultFont", 9, "bold"),
    )
    legend_left, legend_right = 880.0, 970.0
    legend_top, legend_bottom = 120.0, 145.0
    legend_width = (legend_right - legend_left) / len(HEATMAP_SCORE_COLORS)
    for index, color_value in enumerate(HEATMAP_SCORE_COLORS):
        color = "#" + "".join(f"{channel:02x}" for channel in color_value)
        canvas.create_rectangle(
            legend_left + index * legend_width,
            legend_top,
            legend_left + (index + 1) * legend_width,
            legend_bottom,
            fill=color,
            outline=color,
        )
    canvas.create_text(legend_left, 103, text="EXPOSURE-NORMALIZED SCORE", fill="#f3f6fb", anchor="nw", font=("TkDefaultFont", 8, "bold"))
    canvas.create_text(legend_left, 151, text=f"low {low:.4g}", fill="#aeb9c9", anchor="nw")
    canvas.create_text(legend_right, 151, text=f"high {high:.4g}", fill="#aeb9c9", anchor="ne")
    hit_regions: list[tuple[tuple[float, float, float, float], str]] = []
    for draw_index, visit in enumerate(visits, start=1):
        x = plot_left + (plot_right - plot_left) * (float(visit.get("projected_x_um") or 0.0) - min(xs)) / span_x
        y = plot_bottom - (plot_bottom - plot_top) * (float(visit.get("projected_y_um") or 0.0) - min(ys)) / span_y
        step = max(0.1, float(visit.get("step_um") or 0.1))
        size = max(4.0, min(22.0, 5.0 + 5.0 * math.log2(step / 0.1 + 1.0)))
        color = heatmap_score_color(float(visit.get("score") or 0.0), low, high)
        canvas.create_rectangle(x - size, y - size, x + size, y + size, fill=color, outline="#111111", width=1)
        detail = visualization_visit_detail(visit)
        hit_regions.append(((x - size, y - size, x + size, y + size), detail))
    hover = canvas.create_text(
        14,
        615,
        text="Hover a measured point for exact positions, exposure, normalization, and score.",
        fill="#c6d0dd",
        anchor="nw",
        width=960,
    )

    def on_motion(event: Any) -> None:
        text = "Hover a measured point for exact positions, exposure, normalization, and score."
        for (x1, y1, x2, y2), detail in reversed(hit_regions):
            if x1 <= event.x <= x2 and y1 <= event.y <= y2:
                text = detail
                break
        canvas.itemconfigure(hover, text=text)

    canvas.bind("<Motion>", on_motion)


def draw_slices(parent: Any, values: list[Any]) -> None:
    import tkinter as tk

    visits = [as_dict(value) for value in values]
    for ball in (1, 2):
        canvas = tk.Canvas(parent, width=900, height=300, bg="#151a22", highlightthickness=0)
        canvas.pack(fill="both", expand=True, padx=5, pady=5)
        canvas.create_text(12, 10, text=f"BALL {ball} MEASURED Z/Y POSITIONS", fill="#f3f6fb", anchor="nw", font=("TkDefaultFont", 9, "bold"))
        canvas.create_text(12, 29, text="Point color: exposure-normalized score", fill="#aeb9c9", anchor="nw", font=("TkDefaultFont", 8))
        if not visits:
            continue
        z_key, y_key = f"z{ball}_um", f"y{ball}_um"
        zs = [float(value.get(z_key) or 0.0) for value in visits]
        ys = [float(value.get(y_key) or 0.0) for value in visits]
        scores = [float(value.get("score") or 0.0) for value in visits]
        z_span, y_span = max(max(zs) - min(zs), 0.2), max(max(ys) - min(ys), 0.2)
        for visit in visits:
            x = 60 + 780 * (float(visit.get(z_key) or 0.0) - min(zs)) / z_span
            y = 255 - 210 * (float(visit.get(y_key) or 0.0) - min(ys)) / y_span
            color = heatmap_score_color(float(visit.get("score") or 0.0), min(scores), max(scores))
            canvas.create_oval(x - 3, y - 3, x + 3, y + 3, fill=color, outline="")
        canvas.create_text(450, 285, text=f"Machine Z{ball} offset (um)", fill="#aeb9c9")
        canvas.create_text(10, 150, text=f"Y{ball}", fill="#aeb9c9", angle=90)


def draw_score_history(parent: Any, values: list[Any]) -> None:
    import tkinter as tk

    visits = [as_dict(value) for value in values]
    canvas = tk.Canvas(parent, width=1000, height=650, bg="#10141c", highlightthickness=0)
    canvas.pack(fill="both", expand=True, padx=5, pady=5)
    canvas.create_text(12, 10, text="EXPOSURE-NORMALIZED SCORE AND FOUR STAGE OFFSETS", fill="#f3f6fb", anchor="nw", font=("TkDefaultFont", 10, "bold"))
    if not visits:
        return
    score_values = [float(value.get("score") or 0.0) for value in visits]
    low, high = min(score_values), max(score_values)
    span = max(high - low, 1e-12)
    count = max(1, len(visits) - 1)
    previous: tuple[float, float] | None = None
    for index, visit in enumerate(visits):
        x = 55 + 880 * index / count
        y = 270 - 210 * (float(visit.get("score") or 0.0) - low) / span
        if previous:
            canvas.create_line(previous[0], previous[1], x, y, fill="#70d6a3", width=2)
        previous = (x, y)
    axes = (("z1_um", "#ff8c42"), ("y1_um", "#42a5f5"), ("z2_um", "#ef5350"), ("y2_um", "#ab47bc"))
    largest = max(0.1, *(abs(float(visit.get(key) or 0.0)) for visit in visits for key, _ in axes))
    for key, color in axes:
        previous = None
        for index, visit in enumerate(visits):
            x = 55 + 880 * index / count
            y = 570 - 120 * (float(visit.get(key) or 0.0) / largest)
            if previous:
                canvas.create_line(previous[0], previous[1], x, y, fill=color, width=1)
            previous = (x, y)
    canvas.create_text(60, 305, text=f"exposure-normalized score range {low:.6g} to {high:.6g}", fill="#aeb9c9", anchor="w")
    exposure_labels = []
    for visit in visits:
        exposure = visit.get("camera_exposure_median")
        factor = visit.get("exposure_normalization_factor_median")
        if exposure is None or factor is None:
            continue
        label_value = f"{float(exposure):.6g} (x{float(factor):.4g})"
        if label_value not in exposure_labels:
            exposure_labels.append(label_value)
    if exposure_labels:
        canvas.create_text(
            60,
            326,
            text="exposure readback (raw-signal normalization): " + ", ".join(exposure_labels),
            fill="#aeb9c9",
            anchor="w",
        )
    canvas.create_text(60, 625, text="orange Z1   blue Y1   red Z2   purple Y2", fill="#aeb9c9", anchor="w")


HEATMAP_SCORE_COLORS = (
    (68, 1, 84),
    (72, 40, 120),
    (62, 74, 137),
    (49, 104, 142),
    (38, 130, 142),
    (31, 158, 137),
    (53, 183, 121),
    (109, 205, 89),
    (181, 222, 43),
    (253, 231, 37),
)


def heatmap_score_color(score: float, low: float, high: float) -> str:
    span = float(high) - float(low)
    if span <= 1e-12:
        color = HEATMAP_SCORE_COLORS[len(HEATMAP_SCORE_COLORS) // 2]
        return "#" + "".join(f"{value:02x}" for value in color)
    position = max(0.0, min(1.0, (float(score) - float(low)) / span))
    scaled = position * (len(HEATMAP_SCORE_COLORS) - 1)
    index = min(len(HEATMAP_SCORE_COLORS) - 2, int(math.floor(scaled)))
    mix = scaled - index
    color = tuple(
        round(start + (end - start) * mix)
        for start, end in zip(HEATMAP_SCORE_COLORS[index], HEATMAP_SCORE_COLORS[index + 1])
    )
    return "#" + "".join(f"{value:02x}" for value in color)


def response(action: str, status: str, *, move_count: int = 0, **values: Any) -> JsonDict:
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": action,
        "status": status,
        "move_count": move_count,
        **values,
    }


def response_context(state: JsonDict) -> JsonDict:
    strategy_state = as_dict(state.get("strategy_state"))
    block = as_dict(state.get("active_block"))
    exposure_control = as_dict(state.get("exposure_control"))
    return {
        "algorithm_id": selected_algorithm_id(state),
        "algorithm_implementation_version": strategies.IMPLEMENTATION_VERSION,
        "block_serial": int(block.get("serial") or 0),
        "current_step_um": strategies.current_step_um(strategy_state),
        "sample_count": len(state_samples(state)),
        "current_commanded_exposure": exposure_control.get(
            "current_commanded_exposure",
            FIXED_OPTIMIZER_COMMANDED_SETTINGS["camera_exposure"],
        ),
        "exposure_reduction_count": int(exposure_control.get("reduction_count") or 0),
        "score_exposure_normalization_policy": EXPOSURE_NORMALIZATION_POLICY,
        "duration_seconds": state.get("duration_seconds"),
    }


def selected_algorithm_id(state: JsonDict) -> str:
    return strategies.require_algorithm_id(as_dict(state.get("selection")).get("algorithm_id"))


def algorithm_display_name(algorithm_id: str) -> str:
    return next(
        str(spec["display_name"])
        for spec in strategies.algorithm_specs()
        if spec["id"] == algorithm_id
    )


def state_queue(state: JsonDict) -> list[JsonDict]:
    queue = state.setdefault("queue", [])
    if not isinstance(queue, list):
        raise TypeError("optical state queue is malformed")
    return queue


def state_samples(state: JsonDict) -> list[JsonDict]:
    samples = state.setdefault("samples", [])
    if not isinstance(samples, list):
        raise TypeError("optical state samples are malformed")
    return samples


def append_event(state: JsonDict, event: JsonDict) -> None:
    path = Path(str(state["evidence_dir"])) / "events.jsonl"
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(event, sort_keys=True) + "\n")


def evidence_frame_path(state: JsonDict, index: int, purpose: str) -> Path:
    safe = "".join(ch if ch.isalnum() else "_" for ch in purpose).strip("_") or "sample"
    return Path(str(state["evidence_dir"])) / "frames" / f"{index:05d}_{safe}.bmp"


def retained_image_path(state: JsonDict, role: str) -> Path:
    if role not in {"initial", "final"}:
        raise ValueError("retained image role must be initial or final")
    path = Path(str(state["evidence_dir"])) / "images" / f"{role}.bmp"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def retain_bounded_frame_snapshots(
    state: JsonDict,
    source_path: Path,
    *,
    source_hash: str,
    frame_index: int,
    recorded_at_utc: str,
) -> str | None:
    """Retain at most the first and latest frame while all frames keep metadata."""

    retention = state.setdefault(
        "image_retention",
        {
            "policy": "metadata_for_every_frame_plus_initial_and_final_snapshots",
            "maximum_retained_images": 2,
            "initial": None,
            "final": None,
        },
    )
    if not isinstance(retention, dict):
        raise ValueError("image_retention state is malformed")

    roles = ["final"]
    retained_role: str | None = None
    if not as_dict(retention.get("initial")):
        roles.insert(0, "initial")
        retained_role = "initial"
    for role in roles:
        destination = retained_image_path(state, role)
        temporary = destination.with_name(
            f".{destination.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp"
        )
        # Evidence timestamps live in JSON. Copy only image bytes so a source
        # file's Windows/OneDrive attributes cannot make the retained slot
        # read-only, then use the same bounded replace retry as JSON evidence.
        shutil.copyfile(source_path, temporary)
        try:
            for attempt in range(ATOMIC_REPLACE_ATTEMPTS):
                try:
                    os.replace(temporary, destination)
                    break
                except PermissionError:
                    if attempt + 1 >= ATOMIC_REPLACE_ATTEMPTS:
                        raise
                    import time

                    time.sleep(ATOMIC_REPLACE_RETRY_SECONDS)
        finally:
            if temporary.exists():
                temporary.unlink()
        saved_hash = sha256_file(destination)
        if saved_hash != source_hash:
            raise ValueError(f"retained {role} optical image differs from its source image")
        retention[role] = {
            "role": role,
            "frame_index": frame_index,
            "recorded_at_utc": recorded_at_utc,
            "path": str(destination),
            "sha256": saved_hash,
            "source_image_sha256": source_hash,
        }
    return retained_role


def load_state(params: JsonDict) -> JsonDict:
    passed_state = params.get(PASSED_STATE_DOCUMENT_KEY)
    if bool(params.get(PASSED_STATE_BRIDGE_KEY)) and isinstance(passed_state, dict):
        state = passed_state
        validate_session_state(state)
        return state
    path = Path(required_text(params, "state_path"))
    if not path.is_file():
        raise FileNotFoundError(f"optical alignment state was not found at {path}")
    state = as_dict(json.loads(path.read_text(encoding="utf-8")))
    validate_session_state(state)
    return state


def persist_state(state: JsonDict, params: JsonDict) -> None:
    validate_session_state(state)
    if bool(params.get(PASSED_STATE_BRIDGE_KEY)):
        params[PASSED_STATE_DOCUMENT_KEY] = state
    path = Path(required_text(params, "state_path"))
    write_json_atomic(state, path)
    write_json_atomic(state, Path(str(state["evidence_dir"])) / "session.json")
    if str(params.get("command") or "") in {"start_session", "record_frame"} or str(
        state.get("status") or ""
    ) in {"complete", "cancelled", "error"}:
        export_tabular_evidence(state)
    if str(state.get("status") or "") == "complete":
        write_best_position_score(state)
        publish_run_best_position(state)
    write_procedure_manifest(state)
    update_run_procedure_manifest(state)


def export_tabular_evidence(state: JsonDict) -> None:
    root = Path(str(state["evidence_dir"])) / "tables"
    root.mkdir(parents=True, exist_ok=True)
    samples = state_samples(state)
    frames = [
        as_dict(frame)
        for sample in samples
        for frame in list(as_dict(sample).get("frames") or [])
    ]
    for name, payload in (
        ("samples.json", samples),
        ("frames.json", frames),
        (
            "exposure_reductions.json",
            list(as_dict(state.get("exposure_control")).get("history") or []),
        ),
        ("decisions.json", list(state.get("decision_history") or [])),
        ("reviews.json", list(state.get("review_history") or [])),
        ("machine_readbacks.json", list(state.get("machine_readbacks") or [])),
    ):
        write_json_atomic(payload, root / name)

    sample_fields = [
        "sequence", "recorded_at_utc", "purpose", "algorithm_id", "block_serial",
        "block_kind", "step_um", "request_id", "role", "requested_offset",
        "Align_Z1", "Align_Y1", "Align_Z2", "Align_Y2", "grating_score",
        "grating_score_mad", "score_standard_error",
        "camera_exposure_min", "camera_exposure_median", "camera_exposure_max",
        "exposure_normalization_factor_min", "exposure_normalization_factor_median",
        "exposure_normalization_factor_max",
        "positive_residual_mean_counts", "positive_residual_mean_counts_mad",
        "representative_image_path",
        "representative_image_sha256",
    ]
    with (root / "samples.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=sample_fields)
        writer.writeheader()
        for sequence, sample_value in enumerate(samples, start=1):
            sample = as_dict(sample_value)
            meta = as_dict(sample.get("meta"))
            request = as_dict(meta.get("measurement_request"))
            pose = as_dict(sample.get("measured_pose"))
            writer.writerow(
                {
                    "sequence": sequence,
                    "recorded_at_utc": sample.get("recorded_at_utc"),
                    "purpose": sample.get("purpose"),
                    "algorithm_id": meta.get("algorithm_id"),
                    "block_serial": meta.get("block_serial"),
                    "block_kind": meta.get("block_kind"),
                    "step_um": meta.get("step_um"),
                    "request_id": request.get("request_id"),
                    "role": request.get("role"),
                    "requested_offset": json.dumps(request.get("offset") or []),
                    **{stage: pose.get(stage) for stage in OPTIMIZER_AXIS_ORDER},
                    "grating_score": sample.get("grating_score"),
                    "grating_score_mad": sample.get("grating_score_mad"),
                    "score_standard_error": sample.get("score_standard_error"),
                    "camera_exposure_min": sample.get("camera_exposure_min"),
                    "camera_exposure_median": sample.get("camera_exposure_median"),
                    "camera_exposure_max": sample.get("camera_exposure_max"),
                    "exposure_normalization_factor_min": sample.get(
                        "exposure_normalization_factor_min"
                    ),
                    "exposure_normalization_factor_median": sample.get(
                        "exposure_normalization_factor_median"
                    ),
                    "exposure_normalization_factor_max": sample.get(
                        "exposure_normalization_factor_max"
                    ),
                    "positive_residual_mean_counts": sample.get(
                        "positive_residual_mean_counts"
                    ),
                    "positive_residual_mean_counts_mad": sample.get(
                        "positive_residual_mean_counts_mad"
                    ),
                    "representative_image_path": sample.get(
                        "representative_image_path"
                    ),
                    "representative_image_sha256": sample.get(
                        "representative_image_sha256"
                    ),
                }
            )

    frame_fields = [
        "recorded_at_utc", "camera_id", "saved_image_path", "saved_image_sha256",
        "source_image_sha256", "purpose", "algorithm_id", "block_serial",
        "block_kind", "step_um", "request_id", "role", "Align_Z1", "Align_Y1",
        "Align_Z2", "Align_Y2", "grating_score", "score_standard_error",
        "positive_residual_mean_counts",
        "raw_roi_sum_counts", "background_median_counts_per_pixel",
        "signed_integrated_signal_counts", "integrated_signal_standard_error_counts",
        "initial_exposure_equivalent_integrated_signal_counts",
        "exposure_normalization_factor", "saturated_pixel_count",
        "background_border_pixel_count", "background_border_raw_mad_counts_per_pixel",
        "background_border_robust_sigma_counts_per_pixel",
        "background_median_standard_error_counts_per_pixel",
        "presence", "center_x", "center_y", "area_px", "local_background",
        "saturated_fraction", "noise", "threshold", "image_min", "image_max",
        "camera_exposure", "camera_exposure_last_change_time", "illu_coax",
        "illu_coax_last_change_time", "illu_1", "illu_1_last_change_time",
        "illu_2", "illu_2_last_change_time",
    ]
    with (root / "frames.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=frame_fields)
        writer.writeheader()
        for frame in frames:
            meta = as_dict(frame.get("meta"))
            request = as_dict(meta.get("measurement_request"))
            analysis = as_dict(frame.get("analysis"))
            detection = as_dict(analysis.get("grating_detection"))
            analog = as_dict(frame.get("analog_readbacks"))
            pose = stage_pose(as_dict(frame.get("machine_positions_um")))
            writer.writerow(
                {
                    "recorded_at_utc": frame.get("recorded_at_utc"),
                    "camera_id": frame.get("camera_id"),
                    "saved_image_path": frame.get("saved_image_path"),
                    "saved_image_sha256": frame.get("saved_image_sha256"),
                    "source_image_sha256": frame.get("source_image_sha256"),
                    "purpose": frame.get("purpose"),
                    "algorithm_id": meta.get("algorithm_id"),
                    "block_serial": meta.get("block_serial"),
                    "block_kind": meta.get("block_kind"),
                    "step_um": meta.get("step_um"),
                    "request_id": request.get("request_id"),
                    "role": request.get("role"),
                    **{stage: pose.get(stage) for stage in OPTIMIZER_AXIS_ORDER},
                    "grating_score": analysis.get("grating_score"),
                    "score_standard_error": analysis.get("score_standard_error"),
                    "positive_residual_mean_counts": analysis.get(
                        "positive_residual_mean_counts"
                    ),
                    **{
                        key: analysis.get(key)
                        for key in (
                            "raw_roi_sum_counts",
                            "background_median_counts_per_pixel",
                            "signed_integrated_signal_counts",
                            "integrated_signal_standard_error_counts",
                            "initial_exposure_equivalent_integrated_signal_counts",
                            "exposure_normalization_factor",
                            "saturated_pixel_count",
                            "background_border_pixel_count",
                            "background_border_raw_mad_counts_per_pixel",
                            "background_border_robust_sigma_counts_per_pixel",
                            "background_median_standard_error_counts_per_pixel",
                        )
                    },
                    **{key: detection.get(key) for key in (
                        "presence", "center_x", "center_y", "area_px",
                        "local_background", "saturated_fraction", "noise", "threshold",
                    )},
                    "image_min": analysis.get("image_min"),
                    "image_max": analysis.get("image_max"),
                    **{key: analog.get(key) for pair in ANALOG_FIELDS for key in pair},
                }
            )


def write_procedure_manifest(state: JsonDict) -> None:
    manifest = procedure_manifest_entry(state)
    storage_compliance = optimizer_storage_compliance(state)
    manifest.update(
        {
            "record_type": "cleanroom_optical_optimization_manifest",
            "configuration": state.get("configuration"),
            "software_provenance": state.get("software_provenance"),
            "rois": state.get("rois"),
            "optimization_start": state.get("optimization_start"),
            "pre_position": state.get("pre_position"),
            "best_observed_pose": state.get("best_observed_pose"),
            "best_observed_score": state.get("best_observed_score"),
            "best_confirmed_pose": state.get("best_confirmed_pose"),
            "best_confirmed_score": state.get("best_confirmed_score"),
            "final_pose_verification": state.get("final_pose_verification"),
            "finalist_tournament": state.get("finalist_tournament"),
            "final_endpoint_score": state.get("final_endpoint_score"),
            "exposure_control": state.get("exposure_control"),
            "image_retention": state.get("image_retention"),
            "storage_compliance": storage_compliance,
            "best_position_score": best_position_score_record(state),
            "files": {
                "session": str(Path(str(state["evidence_dir"])) / "session.json"),
                "events": str(Path(str(state["evidence_dir"])) / "events.jsonl"),
                "responses": str(Path(str(state["evidence_dir"])) / "responses.jsonl"),
                "latest_result": str(Path(str(state["evidence_dir"])) / "result.json"),
                "best_position_score": str(
                    Path(str(state["evidence_dir"])) / "best_position_score.json"
                ),
                "tables": str(Path(str(state["evidence_dir"])) / "tables"),
                "exposure_reductions": str(
                    Path(str(state["evidence_dir"]))
                    / "tables"
                    / "exposure_reductions.json"
                ),
                "images": str(Path(str(state["evidence_dir"])) / "images"),
                "optimization_start": str(
                    Path(str(state["evidence_dir"])) / "optimization_start.json"
                ),
                "run_pre_position": str(
                    run_pre_position_path(Path(str(state["run_evidence_dir"])))
                ),
                "run_best_position": str(
                    run_best_position_path(Path(str(state["run_evidence_dir"])))
                ),
                "actual_start_position": str(
                    Path(str(state["evidence_dir"])) / ACTUAL_START_POSITION_FILENAME
                ),
                "final_endpoint_score": str(
                    Path(str(state["evidence_dir"])) / FINAL_ENDPOINT_SCORE_FILENAME
                ),
            },
        }
    )
    write_json_atomic(manifest, Path(str(state["evidence_dir"])) / "manifest.json")


def optimizer_storage_compliance(state: JsonDict) -> JsonDict:
    """Enforce initial/final-only optimizer image retention."""

    image_dir = Path(str(state["evidence_dir"])) / "images"
    image_files = sorted(
        path
        for path in image_dir.glob("*")
        if path.is_file()
        and path.suffix.lower() in {".bmp", ".png", ".jpg", ".jpeg", ".tif", ".tiff"}
    )
    if len(image_files) > 2:
        raise RuntimeError(
            f"optimizer retained {len(image_files)} camera images; maximum is 2"
        )
    unexpected = [path for path in image_files if path.stem not in {"initial", "final"}]
    if unexpected:
        raise RuntimeError(
            "optimizer retained a camera image outside the initial/final slots: "
            + ", ".join(path.name for path in unexpected)
        )
    return {
        "record_type": "cleanroom_optical_optimizer_storage_compliance",
        "maximum_camera_images": 2,
        "retained_camera_image_count": len(image_files),
        "retained_camera_images": [str(path) for path in image_files],
        "all_intermediate_frames_are_metadata_only": True,
        "compliant": True,
    }


def sample_lighting_evidence(sample: JsonDict | None) -> JsonDict | None:
    if not sample:
        return None
    frames = [as_dict(value) for value in list(sample.get("frames") or [])]
    readbacks = [as_dict(value.get("analog_readbacks")) for value in frames]
    valid = [value for value in readbacks if value]
    medians: JsonDict = {}
    if valid:
        for value_key, time_key in ANALOG_FIELDS:
            medians[value_key] = float(
                statistics.median(finite_float(value.get(value_key), value_key) for value in valid)
            )
            medians[time_key] = float(
                statistics.median(finite_float(value.get(time_key), time_key) for value in valid)
            )
    return {
        "sample_sequence": sample.get("sequence"),
        "sample_recorded_at_utc": sample.get("recorded_at_utc"),
        "sample_pose_um": sample.get("measured_pose"),
        "sample_score": sample.get("grating_score"),
        "sample_score_mad": sample.get("grating_score_mad"),
        "camera_exposure_min": sample.get("camera_exposure_min"),
        "camera_exposure_median": sample.get("camera_exposure_median"),
        "camera_exposure_max": sample.get("camera_exposure_max"),
        "exposure_normalization_factor_min": sample.get(
            "exposure_normalization_factor_min"
        ),
        "exposure_normalization_factor_median": sample.get(
            "exposure_normalization_factor_median"
        ),
        "exposure_normalization_factor_max": sample.get(
            "exposure_normalization_factor_max"
        ),
        "score_exposure_normalization_policy": EXPOSURE_NORMALIZATION_POLICY,
        "median_readbacks": medians,
        "frame_readbacks": valid,
    }


def closest_sample_to_pose(state: JsonDict, pose_value: Any) -> JsonDict | None:
    pose = as_dict(pose_value)
    candidates = [as_dict(value) for value in state_samples(state)]
    if not pose or not candidates:
        return None

    def squared_distance(sample: JsonDict) -> float:
        measured = as_dict(sample.get("measured_pose"))
        return sum(
            (
                finite_float(measured.get(stage), f"sample.measured_pose.{stage}")
                - finite_float(pose.get(stage), f"best_pose.{stage}")
            )
            ** 2
            for stage in OPTIMIZER_AXIS_ORDER
        )

    return min(candidates, key=squared_distance)


def best_observed_sample(state: JsonDict) -> JsonDict | None:
    candidates = [
        as_dict(value)
        for value in state_samples(state)
        if as_dict(value).get("low_flux_censored") is not True
    ]
    if not candidates:
        return None
    target_score = state.get("best_observed_score")
    target_pose = as_dict(state.get("best_observed_pose"))
    if target_score is None:
        return max(candidates, key=lambda value: float(value.get("grating_score") or 0.0))
    return min(
        candidates,
        key=lambda value: (
            abs(float(value.get("grating_score") or 0.0) - float(target_score)),
            sum(
                (
                    float(as_dict(value.get("measured_pose")).get(stage) or 0.0)
                    - float(target_pose.get(stage) or 0.0)
                )
                ** 2
                for stage in OPTIMIZER_AXIS_ORDER
            ),
        ),
    )


def best_position_score_record(state: JsonDict) -> JsonDict:
    confirmed_pose = as_dict(state.get("best_confirmed_pose"))
    observed_sample = best_observed_sample(state)
    confirmed_sample = closest_sample_to_pose(state, confirmed_pose)
    confirmed_distance = None
    if confirmed_sample and confirmed_pose:
        measured = as_dict(confirmed_sample.get("measured_pose"))
        confirmed_distance = math.sqrt(
            sum(
                (float(measured[stage]) - float(confirmed_pose[stage])) ** 2
                for stage in OPTIMIZER_AXIS_ORDER
            )
        )
    return {
        "schema_version": SCHEMA_VERSION,
        "record_type": "cleanroom_optical_best_position_score",
        "run_id": state.get("run_id"),
        "procedure_id": state.get("procedure_id"),
        "procedure_status": state.get("status"),
        "started_at_utc": state.get("started_at_utc"),
        "completed_at_utc": state.get("completed_at_utc"),
        "duration_seconds": state.get("duration_seconds"),
        "algorithm_id": selected_algorithm_id(state),
        "score_definition_version": SCORE_DEFINITION_VERSION,
        "primary_score_id": PRIMARY_SCORE_ID,
        "score_exposure_normalization_policy": EXPOSURE_NORMALIZATION_POLICY,
        "exposure_control": state.get("exposure_control"),
        "optimization_start": state.get("optimization_start"),
        "comparison_roi": state.get("comparison_roi"),
        "commanded_camera_settings": as_dict(state.get("configuration")).get(
            "commanded_camera_settings"
        ),
        "best_confirmed": {
            "position_um": confirmed_pose,
            "score": state.get("best_confirmed_score"),
            "closest_measured_sample_distance_um": confirmed_distance,
            "lighting_evidence": sample_lighting_evidence(confirmed_sample),
        },
        "best_observed": {
            "position_um": state.get("best_observed_pose"),
            "score": state.get("best_observed_score"),
            "lighting_evidence": sample_lighting_evidence(observed_sample),
        },
        "final_pose_verification": state.get("final_pose_verification"),
        "retained_images": state.get("image_retention"),
    }


def write_best_position_score(state: JsonDict) -> None:
    write_json_atomic(
        best_position_score_record(state),
        Path(str(state["evidence_dir"])) / "best_position_score.json",
    )


def run_best_position_record(state: JsonDict) -> JsonDict:
    """Build the run pointer only from a successfully scored final endpoint."""

    if str(state.get("status") or "") != "complete":
        raise ValueError("run best position may be published only by a complete optimizer")
    if str(state.get("phase") or "") != "complete":
        raise ValueError("run best position requires the complete optimizer phase")
    endpoint = as_dict(state.get("final_endpoint_score"))
    if not endpoint:
        raise ValueError("complete optimizer has no final endpoint score")
    if str(endpoint.get("record_type") or "") != FINAL_ENDPOINT_SCORE_RECORD_TYPE:
        raise ValueError("complete optimizer endpoint has the wrong record type")
    if exact_integer(endpoint.get("schema_version"), "endpoint.schema_version") != SCHEMA_VERSION:
        raise ValueError("complete optimizer endpoint uses an incompatible schema")
    if exact_integer(endpoint.get("frame_count"), "endpoint.frame_count") != FINAL_ENDPOINT_FRAME_COUNT:
        raise ValueError("complete optimizer endpoint does not contain three fresh frames")
    if str(endpoint.get("run_id") or "") != str(state.get("run_id") or ""):
        raise ValueError("complete optimizer endpoint belongs to another run")
    if str(endpoint.get("source_session_id") or "") != str(state.get("session_id") or ""):
        raise ValueError("complete optimizer endpoint belongs to another session")
    machine_positions = validated_machine_positions_snapshot(
        as_dict(endpoint.get("machine_positions_um")),
        "final endpoint machine positions",
    )
    pose = validated_optimizer_pose(
        as_dict(endpoint.get("optimizer_axis_pose_um")),
        "final endpoint optimizer pose",
    )
    if stage_pose(machine_positions) != pose:
        raise ValueError("final endpoint machine snapshot and optimizer pose disagree")
    current_machine_positions = validated_machine_positions_snapshot(
        as_dict(state.get("last_machine_positions_um")),
        "completed optimizer machine positions",
    )
    if optimizer_machine_snapshots_differ(current_machine_positions, machine_positions):
        raise ValueError(
            "completed optimizer is beyond the 0.2 um per-axis tolerance from "
            "the scored endpoint readback"
        )
    verification = as_dict(endpoint.get("final_pose_verification"))
    if verification.get("readback_recorded") is not True:
        raise ValueError("complete optimizer endpoint lacks a fresh final readback")
    endpoint_path = Path(str(state["evidence_dir"])) / FINAL_ENDPOINT_SCORE_FILENAME
    return {
        "schema_version": SCHEMA_VERSION,
        "record_type": BEST_POSITION_RECORD_TYPE,
        "run_id": state.get("run_id"),
        "source_session_id": state.get("session_id"),
        "recorded_at_utc": endpoint.get("recorded_at_utc"),
        "completed_at_utc": state.get("completed_at_utc"),
        "algorithm_id": selected_algorithm_id(state),
        "machine_positions_um": machine_positions,
        "optimizer_axis_pose_um": pose,
        "score": {
            "value": finite_float(endpoint.get("score"), "final endpoint score"),
            "scaled_mad": finite_float(
                endpoint.get("scaled_mad"), "final endpoint scaled MAD"
            ),
            "standard_error": finite_float(
                endpoint.get("standard_error"), "final endpoint standard error"
            ),
            "frame_count": FINAL_ENDPOINT_FRAME_COUNT,
            "score_definition_version": SCORE_DEFINITION_VERSION,
            "primary_score_id": PRIMARY_SCORE_ID,
            "score_exposure_normalization_policy": EXPOSURE_NORMALIZATION_POLICY,
            "camera_exposure_min": endpoint.get("camera_exposure_min"),
            "camera_exposure_median": endpoint.get("camera_exposure_median"),
            "camera_exposure_max": endpoint.get("camera_exposure_max"),
            "exposure_normalization_factor_min": endpoint.get(
                "exposure_normalization_factor_min"
            ),
            "exposure_normalization_factor_median": endpoint.get(
                "exposure_normalization_factor_median"
            ),
            "exposure_normalization_factor_max": endpoint.get(
                "exposure_normalization_factor_max"
            ),
        },
        "exposure_control": state.get("exposure_control"),
        "comparison_roi": state.get("comparison_roi"),
        "final_pose_verification": verification,
        "source_final_endpoint_record_path": str(endpoint_path),
        "publication_policy": (
            "replace_only_after_successful_optimizer_completion_at_the_freshly_scored_endpoint"
        ),
    }


def publish_run_best_position(state: JsonDict) -> None:
    write_json_atomic(
        run_best_position_record(state),
        run_best_position_path(Path(str(state["run_evidence_dir"]))),
    )


def procedure_manifest_entry(state: JsonDict) -> JsonDict:
    optimization_start = as_dict(state.get("optimization_start"))
    return {
        "schema_version": SCHEMA_VERSION,
        "record_type": "cleanroom_run_procedure_entry",
        "run_id": state.get("run_id"),
        "procedure_type": state.get("procedure_type"),
        "procedure_id": state.get("procedure_id"),
        "status": state.get("status"),
        "phase": state.get("phase"),
        "started_at_utc": state.get("started_at_utc"),
        "completed_at_utc": state.get("completed_at_utc"),
        "duration_seconds": state.get("duration_seconds"),
        "folder": state.get("evidence_dir"),
        "session_path": str(Path(str(state["evidence_dir"])) / "session.json"),
        "manifest_path": str(Path(str(state["evidence_dir"])) / "manifest.json"),
        "sample_count": len(state_samples(state)),
        "frame_count": int(state.get("frame_counter") or 0),
        "algorithm_id": selected_algorithm_id(state),
        "score_exposure_normalization_policy": EXPOSURE_NORMALIZATION_POLICY,
        "exposure_reduction_count": int(
            as_dict(state.get("exposure_control")).get("reduction_count") or 0
        ),
        "current_commanded_exposure": as_dict(state.get("exposure_control")).get(
            "current_commanded_exposure",
            FIXED_OPTIMIZER_COMMANDED_SETTINGS["camera_exposure"],
        ),
        "optimization_start_choice": optimization_start.get("choice"),
        "optimization_start_pose_um": optimization_start.get(
            "selected_start_pose_um"
        ),
        "optimization_start_record_path": optimization_start.get(
            "session_record_path"
        ),
        "run_pre_position_path": optimization_start.get("pre_position_path"),
        "comparison_roi": state.get("comparison_roi"),
    }


def update_run_procedure_manifest(state: JsonDict) -> None:
    run_root = Path(str(state["run_evidence_dir"]))
    run_root.mkdir(parents=True, exist_ok=True)
    path = run_root / "manifest.json"
    if path.is_file():
        manifest = as_dict(json.loads(path.read_text(encoding="utf-8")))
    else:
        manifest = {
            "schema_version": 3,
            "record_type": "cleanroom_run_evidence_manifest",
            "run_id": state["run_id"],
            "captures": [],
            "latest_by_capture": {},
        }
    if str(manifest.get("run_id") or "") != str(state.get("run_id") or ""):
        raise ValueError("run evidence manifest has the wrong run_id")
    entry = procedure_manifest_entry(state)
    procedures = manifest.get("procedures")
    if not isinstance(procedures, list):
        procedures = []
    replaced = False
    for index, existing_value in enumerate(procedures):
        existing = as_dict(existing_value)
        if str(existing.get("procedure_id") or "") == str(entry["procedure_id"]):
            procedures[index] = entry
            replaced = True
            break
    if not replaced:
        procedures.append(entry)
    manifest["procedures"] = procedures
    latest = manifest.setdefault("latest_by_procedure_type", {})
    if not isinstance(latest, dict):
        latest = {}
        manifest["latest_by_procedure_type"] = latest
    latest[str(entry["procedure_type"])] = entry
    manifest["updated_at_utc"] = utc_now_text()
    write_json_atomic(manifest, path)


def archive_response(params: JsonDict, response_value: JsonDict) -> None:
    state_path = Path(str(params.get("state_path") or ""))
    if not state_path.is_file():
        return
    state = as_dict(json.loads(state_path.read_text(encoding="utf-8")))
    evidence_dir = Path(str(state.get("evidence_dir") or ""))
    if not evidence_dir.is_dir() or exact_integer(state.get("schema_version"), "state.schema_version") != SCHEMA_VERSION:
        return
    record = {
        "record_type": "procedure_response",
        "recorded_at_utc": utc_now_text(),
        "command": params.get("command"),
        "response": response_value,
    }
    with (evidence_dir / "responses.jsonl").open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, sort_keys=True) + "\n")
    write_json_atomic(response_value, evidence_dir / "result.json")


def archive_failure(params: JsonDict, result: JsonDict) -> None:
    state_path = Path(str(params.get("state_path") or ""))
    if not state_path.is_file():
        return
    state = as_dict(json.loads(state_path.read_text(encoding="utf-8")))
    if exact_integer(state.get("schema_version"), "state.schema_version") != SCHEMA_VERSION:
        return
    if str(state.get("status") or "") == "running":
        state["status"] = "error"
        state["failed_at_utc"] = utc_now_text()
        finalize_session_timing(state, completed_at_utc=state["failed_at_utc"])
        state["terminal_reason"] = str(result.get("status") or "optimizer failed")
        state["failure"] = {
            "command": params.get("command"),
            "status": result.get("status"),
            "traceback": result.get("traceback"),
        }
        append_event(
            state,
            {
                "record_type": "procedure_failed",
                "recorded_at_utc": state["failed_at_utc"],
                "failure": state["failure"],
            },
        )
        persist_state(state, params)
    archive_response(params, result)


def validate_session_state(state: JsonDict) -> None:
    """Validate the motion- and evidence-critical portion of a schema-12 session."""

    if exact_integer(state.get("schema_version"), "state.schema_version") != SCHEMA_VERSION:
        raise ValueError("optical optimizer state uses an incompatible schema")
    if str(state.get("record_type") or "") != "cleanroom_optical_optimization_session":
        raise ValueError("optical optimizer state has the wrong record type")
    if str(state.get("procedure_type") or "") != PROCEDURE_TYPE:
        raise ValueError("optical optimizer state has the wrong procedure type")
    session_id = required_text(state, "session_id")
    if required_text(state, "procedure_id") != session_id:
        raise ValueError("optical optimizer procedure and session IDs differ")
    run_id = required_text(state, "run_id")
    run_root = Path(required_text(state, "run_evidence_dir"))
    if run_root.name != run_id:
        raise ValueError("persisted optimizer run folder does not match run_id")
    evidence_dir = Path(required_text(state, "evidence_dir"))
    if evidence_dir.parent != run_root / "procedures" / PROCEDURE_TYPE:
        raise ValueError("persisted optimizer evidence folder is outside its run procedure tree")
    if evidence_dir.name != session_id:
        raise ValueError("persisted optimizer evidence folder does not match its session ID")

    status = str(state.get("status") or "")
    if status not in {"running", "complete", "cancelled", "error"}:
        raise ValueError("optical optimizer state has an invalid status")
    phase = str(state.get("phase") or "")
    if phase not in {
        "commit_start_position",
        "optimizer",
        "block_review",
        "finalist_tournament",
        "final_endpoint_measurement",
        "final_pose_readback",
        "complete",
        "cancelled",
    }:
        raise ValueError("optical optimizer state has an invalid phase")
    if status == "complete" and phase != "complete":
        raise ValueError("complete optimizer status requires the complete phase")
    if status == "cancelled" and phase != "cancelled":
        raise ValueError("cancelled optimizer status requires the cancelled phase")

    selection = as_dict(state.get("selection"))
    algorithm_id = strategies.require_algorithm_id(selection.get("algorithm_id"))
    if exact_integer(
        selection.get("algorithm_implementation_version"),
        "selection.algorithm_implementation_version",
    ) != strategies.IMPLEMENTATION_VERSION:
        raise ValueError("selected algorithm uses an incompatible implementation version")
    strategy_state = as_dict(state.get("strategy_state"))
    strategies.validate_strategy_state(strategy_state)
    if algorithm_id != str(strategy_state["algorithm_id"]):
        raise ValueError("selected algorithm does not match persisted strategy state")

    configuration = as_dict(state.get("configuration"))
    if tuple(configuration.get("axis_order") or ()) != OPTIMIZER_AXIS_ORDER:
        raise ValueError("persisted optical axis order is incompatible")
    if tuple(float(value) for value in configuration.get("step_schedule_um") or ()) != tuple(
        strategies.STEP_SCHEDULE_UM
    ):
        raise ValueError("persisted optical step schedule is incompatible")
    if exact_integer(configuration.get("frames_per_sample"), "configuration.frames_per_sample") != FRAMES_PER_SAMPLE:
        raise ValueError("persisted optical frame count is incompatible")
    if exact_integer(configuration.get("maximum_samples"), "configuration.maximum_samples") != strategies.MAX_SAMPLES:
        raise ValueError("persisted optical sample ceiling is incompatible")
    if exact_integer(
        configuration.get("score_definition_version"),
        "configuration.score_definition_version",
    ) != SCORE_DEFINITION_VERSION:
        raise ValueError("persisted optical score definition is incompatible")
    if str(configuration.get("primary_score_id") or "") != PRIMARY_SCORE_ID:
        raise ValueError("persisted primary optical score is incompatible")
    if finite_float(
        configuration.get("low_flux_censor_sigma"),
        "configuration.low_flux_censor_sigma",
    ) != LOW_FLUX_CENSOR_SIGMA:
        raise ValueError("persisted low-flux censor limit is incompatible")
    if str(configuration.get("low_flux_sample_policy") or "") != (
        "nonpositive_two_frame_median_is_left_censored_and_never_improvement_eligible"
    ):
        raise ValueError("persisted low-flux sample policy is incompatible")
    if str(configuration.get("camera_id") or "") != CAMERA_ID:
        raise ValueError("persisted optimizer camera ID is incompatible")
    commanded = {
        key: finite_float(
            as_dict(configuration.get("commanded_camera_settings")).get(key),
            f"configuration.commanded_camera_settings.{key}",
        )
        for key in FIXED_OPTIMIZER_COMMANDED_SETTINGS
    }
    if commanded != FIXED_OPTIMIZER_COMMANDED_SETTINGS:
        raise ValueError("persisted optimizer commanded settings are incompatible")
    if str(configuration.get("setting_readback_policy") or "") != SETTING_READBACK_POLICY:
        raise ValueError("persisted optimizer setting-readback policy is incompatible")
    if (
        "score_exposure_normalization_policy" in configuration
        and str(configuration.get("score_exposure_normalization_policy") or "")
        != EXPOSURE_NORMALIZATION_POLICY
    ):
        raise ValueError("persisted optimizer exposure normalization is incompatible")
    if (
        "saturation_recovery_policy" in configuration
        and str(configuration.get("saturation_recovery_policy") or "")
        != SATURATION_RECOVERY_POLICY
    ):
        raise ValueError("persisted optimizer saturation recovery is incompatible")

    exposure_control_value = state.get("exposure_control")
    if exposure_control_value is not None:
        exposure_control = as_dict(exposure_control_value)
        if str(exposure_control.get("policy") or "") != SATURATION_RECOVERY_POLICY:
            raise ValueError("persisted exposure-control policy is incompatible")
        if finite_float(
            exposure_control.get("reduction_factor"),
            "exposure_control.reduction_factor",
        ) != SATURATION_EXPOSURE_REDUCTION_FACTOR:
            raise ValueError("persisted exposure reduction factor is incompatible")
        if finite_float(
            exposure_control.get("minimum_exposure"),
            "exposure_control.minimum_exposure",
        ) != MIN_OPTIMIZER_EXPOSURE:
            raise ValueError("persisted minimum optimizer exposure is incompatible")
        if exact_integer(
            exposure_control.get("maximum_reductions"),
            "exposure_control.maximum_reductions",
        ) != MAX_SATURATION_EXPOSURE_REDUCTIONS:
            raise ValueError("persisted exposure reduction ceiling is incompatible")
        reduction_count = exact_integer(
            exposure_control.get("reduction_count"),
            "exposure_control.reduction_count",
        )
        if reduction_count not in range(MAX_SATURATION_EXPOSURE_REDUCTIONS + 1):
            raise ValueError("persisted exposure reduction count is invalid")
        initial_exposure = finite_float(
            exposure_control.get("initial_commanded_exposure"),
            "exposure_control.initial_commanded_exposure",
        )
        if initial_exposure != FIXED_OPTIMIZER_COMMANDED_SETTINGS["camera_exposure"]:
            raise ValueError("persisted initial optimizer exposure is incompatible")
        current_exposure = finite_float(
            exposure_control.get("current_commanded_exposure"),
            "exposure_control.current_commanded_exposure",
        )
        if current_exposure < MIN_OPTIMIZER_EXPOSURE:
            raise ValueError("persisted current optimizer exposure is below its floor")
        if str(exposure_control.get("score_normalization_policy") or "") != (
            EXPOSURE_NORMALIZATION_POLICY
        ):
            raise ValueError("persisted score normalization policy is incompatible")
        exposure_history = exposure_control.get("history")
        if not isinstance(exposure_history, list) or len(exposure_history) != reduction_count:
            raise ValueError("persisted exposure reduction history is inconsistent")
        previous_target = initial_exposure
        for index, reduction_value in enumerate(exposure_history, start=1):
            reduction = as_dict(reduction_value)
            if exact_integer(
                reduction.get("reduction_number"),
                "exposure reduction number",
            ) != index:
                raise ValueError("persisted exposure reduction numbering is inconsistent")
            target = finite_float(
                reduction.get("target_exposure"), "exposure reduction target"
            )
            if target < MIN_OPTIMIZER_EXPOSURE or target >= previous_target:
                raise ValueError("persisted exposure reduction target is invalid")
            previous_target = target
        if exposure_history and current_exposure != previous_target:
            raise ValueError("persisted current exposure differs from its reduction history")

    image_height = exact_integer(state.get("image_height"), "state.image_height")
    image_width = exact_integer(state.get("image_width"), "state.image_width")
    if image_height <= 0 or image_width <= 0:
        raise ValueError("persisted optimizer image dimensions are invalid")
    image_shape = (image_height, image_width)
    state_rois = validate_rois(as_dict(state.get("rois")), image_shape)
    comparison_roi = as_dict(state.get("comparison_roi"))
    if str(comparison_roi.get("source") or "") not in {
        ROI_SOURCE_OPERATOR,
        ROI_SOURCE_SAVED_DEFAULT,
    }:
        raise ValueError("persisted comparison ROI has an invalid source")
    if validate_rois(as_dict(comparison_roi.get("rois")), image_shape) != state_rois:
        raise ValueError("persisted comparison ROI differs from the scoring ROI")
    if required_text(comparison_roi, "sha256") != roi_sha256(state_rois):
        raise ValueError("persisted comparison ROI hash is inconsistent")

    invocation_positions = validated_machine_positions_snapshot(
        as_dict(state.get("invocation_machine_positions_um")),
        "state.invocation_machine_positions_um",
    )
    invocation_analog = validated_analog_readbacks(
        as_dict(state.get("invocation_live_analog_readbacks")),
        "state.invocation_live_analog_readbacks",
    )
    last_machine_positions = validated_machine_positions_snapshot(
        as_dict(state.get("last_machine_positions_um")),
        "state.last_machine_positions_um",
    )
    original_machine_positions = validated_machine_positions_snapshot(
        as_dict(state.get("original_machine_positions_um")),
        "state.original_machine_positions_um",
    )

    optimization_start = as_dict(state.get("optimization_start"))
    if exact_integer(
        optimization_start.get("schema_version"),
        "state.optimization_start.schema_version",
    ) != SCHEMA_VERSION:
        raise ValueError("persisted optimization start uses an incompatible schema")
    if str(optimization_start.get("record_type") or "") != "cleanroom_optical_optimization_session_start":
        raise ValueError("persisted optimization start has the wrong record type")
    if required_text(optimization_start, "run_id") != run_id:
        raise ValueError("persisted optimization start belongs to another run")
    if required_text(optimization_start, "procedure_id") != session_id:
        raise ValueError("persisted optimization start belongs to another procedure")
    choice = required_text(optimization_start, "choice")
    if choice not in {START_CHOICE_CURRENT, START_CHOICE_SAVED}:
        raise ValueError("persisted optimization start has an invalid choice")
    if Path(required_text(optimization_start, "pre_position_path")) != run_pre_position_path(run_root):
        raise ValueError("persisted optimization start points outside the run pre-position")
    if Path(required_text(optimization_start, "session_record_path")) != evidence_dir / "optimization_start.json":
        raise ValueError("persisted optimization start record points outside its procedure")
    digest = required_text(optimization_start, "setup_image_sha256")
    if len(digest) != 64 or any(character not in "0123456789abcdef" for character in digest):
        raise ValueError("persisted optimization start image hash is invalid")
    selected_start_machine_positions = validated_machine_positions_snapshot(
        as_dict(optimization_start.get("selected_start_machine_positions_um")),
        "state.optimization_start.selected_start_machine_positions_um",
    )
    selected_start_pose = validated_optimizer_pose(
        as_dict(optimization_start.get("selected_start_pose_um")),
        "state.optimization_start.selected_start_pose_um",
    )
    if stage_pose(selected_start_machine_positions) != selected_start_pose:
        raise ValueError("persisted selected start pose and machine snapshot disagree")
    if as_dict(optimization_start.get("invocation_machine_positions_um")) != invocation_positions:
        raise ValueError("persisted optimization start invocation pose is inconsistent")
    if as_dict(optimization_start.get("invocation_live_analog_readbacks")) != invocation_analog:
        raise ValueError("persisted optimization start analog readbacks are inconsistent")
    if as_dict(optimization_start.get("fixed_optimizer_commanded_settings")) != FIXED_OPTIMIZER_COMMANDED_SETTINGS:
        raise ValueError("persisted optimization start commanded settings are inconsistent")
    if as_dict(optimization_start.get("comparison_roi")) != comparison_roi:
        raise ValueError("persisted optimization start comparison ROI is inconsistent")
    restore_required = optimization_start.get("restore_required")
    if not isinstance(restore_required, bool):
        raise ValueError("persisted optimization start restore flag must be boolean")
    embedded_pre = as_dict(optimization_start.get("selected_pre_position"))
    if choice == START_CHOICE_CURRENT:
        if embedded_pre:
            raise ValueError("current-position start must not embed a saved pre-position")
        if selected_start_machine_positions != invocation_positions:
            raise ValueError("current-position selection differs from its invocation readback")
        if restore_required:
            raise ValueError("current-position selection must not request startup restoration")
    else:
        selected_pre = validate_pre_position_record(
            embedded_pre,
            run_id,
            image_shape=image_shape,
        )
        if selected_pre["machine_positions_um"] != selected_start_machine_positions:
            raise ValueError("saved-position selection differs from its embedded pre-position")
        if restore_required != machine_snapshots_differ(
            selected_start_machine_positions,
            invocation_positions,
        ):
            raise ValueError("saved-position restore flag disagrees with the fresh invocation pose")

    committed = state.get("pre_position_committed")
    if not isinstance(committed, bool):
        raise ValueError("persisted pre-position committed flag must be boolean")
    pre_position = as_dict(state.get("pre_position"))
    if committed:
        pre_position = validate_pre_position_record(
            pre_position,
            run_id,
            image_shape=image_shape,
        )
        if str(pre_position.get("source_session_id") or "") != session_id:
            raise ValueError("committed pre-position belongs to another optimizer session")
        if Path(required_text(pre_position, "session_record_path")) != evidence_dir / ACTUAL_START_POSITION_FILENAME:
            raise ValueError("committed pre-position points outside its optimizer session")
        if original_machine_positions != pre_position["machine_positions_um"]:
            raise ValueError("optimizer restore pose differs from its committed pre-position")
        if as_dict(state.get("optimizer_origin_pose")) != pre_position["optimizer_axis_pose_um"]:
            raise ValueError("optimizer origin differs from its committed pre-position")
    else:
        if pre_position:
            raise ValueError("uncommitted optimizer state already contains a pre-position")
        if phase != "commit_start_position" and status != "error":
            raise ValueError("optimizer cannot leave start-commit phase without a pre-position")
        if original_machine_positions != selected_start_machine_positions:
            raise ValueError("uncommitted restore pose differs from the selected start")
        if as_dict(state.get("optimizer_origin_pose")) != selected_start_pose:
            raise ValueError("uncommitted optimizer origin differs from the selected start")

    for key in (
        "optimizer_origin_pose",
        "accepted_center_pose",
        "best_observed_pose",
        "best_confirmed_pose",
    ):
        validated_optimizer_pose(as_dict(state.get(key)), f"state.{key}")

    samples = state_samples(state)
    optimizer_sample_count = sum(
        str(as_dict(value).get("purpose") or "") == "optimizer_measurement"
        for value in samples
    )
    if optimizer_sample_count > strategies.MAX_SAMPLES:
        raise ValueError("persisted optimizer measurements exceed the sample ceiling")
    stored_frame_count = 0
    for sample_value in samples:
        sample = as_dict(sample_value)
        purpose = str(sample.get("purpose") or "")
        if purpose not in {
            "optimizer_measurement",
            "finalist_measurement",
            "final_endpoint_measurement",
        }:
            raise ValueError("persisted optical sample has an invalid purpose")
        if sample.get("measurement_valid") is not True:
            raise ValueError("persisted optical sample is not valid")
        sample_score = finite_float(sample.get("grating_score"), "sample.grating_score")
        sample_censored = sample.get("low_flux_censored", False)
        if not isinstance(sample_censored, bool):
            raise ValueError("persisted sample low_flux_censored must be boolean")
        if sample_censored:
            if sample_score > 0.0:
                raise ValueError("persisted censored sample has a positive score")
            if finite_float(
                sample.get("score_upper_bound_3sigma"),
                "sample.score_upper_bound_3sigma",
            ) <= 0.0:
                raise ValueError("persisted censored sample has no positive upper bound")
        elif sample_score <= 0.0:
            raise ValueError("persisted uncensored sample has a nonpositive score")
        if finite_float(sample.get("score_standard_error"), "sample.score_standard_error") < 0.0:
            raise ValueError("persisted sample standard error is negative")
        if "camera_exposure_median" in sample:
            exposure_min = finite_float(
                sample.get("camera_exposure_min"), "sample.camera_exposure_min"
            )
            exposure_median = finite_float(
                sample.get("camera_exposure_median"), "sample.camera_exposure_median"
            )
            exposure_max = finite_float(
                sample.get("camera_exposure_max"), "sample.camera_exposure_max"
            )
            if not 0.0 < exposure_min <= exposure_median <= exposure_max:
                raise ValueError("persisted sample exposure range is invalid")
            factor_min = finite_float(
                sample.get("exposure_normalization_factor_min"),
                "sample.exposure_normalization_factor_min",
            )
            factor_median = finite_float(
                sample.get("exposure_normalization_factor_median"),
                "sample.exposure_normalization_factor_median",
            )
            factor_max = finite_float(
                sample.get("exposure_normalization_factor_max"),
                "sample.exposure_normalization_factor_max",
            )
            if not 0.0 < factor_min <= factor_median <= factor_max:
                raise ValueError("persisted sample exposure normalization range is invalid")
            if str(sample.get("score_exposure_normalization_policy") or "") != (
                EXPOSURE_NORMALIZATION_POLICY
            ):
                raise ValueError("persisted sample exposure normalization is incompatible")
        validated_optimizer_pose(as_dict(sample.get("measured_pose")), "sample.measured_pose")
        frames = [as_dict(value) for value in list(sample.get("frames") or [])]
        if exact_integer(sample.get("frame_count"), "sample.frame_count") != FRAMES_PER_SAMPLE:
            raise ValueError("persisted optical sample has the wrong frame count")
        if len(frames) != FRAMES_PER_SAMPLE:
            raise ValueError("persisted optical sample frame evidence is incomplete")
        stored_frame_count += len(frames)
        for frame in frames:
            if str(frame.get("camera_id") or "") != CAMERA_ID:
                raise ValueError("persisted optimizer frame has the wrong camera ID")
            validated_machine_positions_snapshot(
                as_dict(frame.get("machine_positions_um")),
                "frame.machine_positions_um",
            )
            frame_analog = validated_analog_readbacks(
                as_dict(frame.get("analog_readbacks")),
                "frame.analog_readbacks",
            )
            analysis = as_dict(frame.get("analysis"))
            if analysis.get("measurement_valid") is not True:
                raise ValueError("persisted optimizer frame has an invalid score")
            if exact_integer(
                analysis.get("score_definition_version"),
                "frame.analysis.score_definition_version",
            ) != SCORE_DEFINITION_VERSION:
                raise ValueError("persisted optimizer frame uses an incompatible score")
            if str(analysis.get("primary_score_id") or "") != PRIMARY_SCORE_ID:
                raise ValueError("persisted optimizer frame uses the wrong primary score")
            frame_score = finite_float(
                analysis.get("grating_score"), "frame.analysis.grating_score"
            )
            analysis_exposure = finite_float(
                analysis.get("camera_exposure"), "frame.analysis.camera_exposure"
            )
            if analysis_exposure != frame_analog["camera_exposure"]:
                raise ValueError("persisted frame score used a different exposure readback")
            if "exposure_normalization_factor" in analysis:
                factor = finite_float(
                    analysis.get("exposure_normalization_factor"),
                    "frame.analysis.exposure_normalization_factor",
                )
                expected_factor = (
                    FIXED_OPTIMIZER_COMMANDED_SETTINGS["camera_exposure"]
                    / analysis_exposure
                )
                if not math.isclose(factor, expected_factor, rel_tol=1e-12, abs_tol=1e-12):
                    raise ValueError("persisted frame exposure normalization factor is invalid")
                if str(analysis.get("score_exposure_normalization_policy") or "") != (
                    EXPOSURE_NORMALIZATION_POLICY
                ):
                    raise ValueError("persisted frame exposure normalization is incompatible")
                integrated_signal = finite_float(
                    analysis.get("signed_integrated_signal_counts"),
                    "frame.analysis.signed_integrated_signal_counts",
                )
                if not math.isclose(
                    frame_score,
                    integrated_signal / analysis_exposure,
                    rel_tol=1e-12,
                    abs_tol=1e-12,
                ):
                    raise ValueError("persisted frame score is not exposure-normalized")
            frame_censored = analysis.get("low_flux_censored", False)
            if not isinstance(frame_censored, bool):
                raise ValueError("persisted frame low_flux_censored must be boolean")
            if frame_censored:
                if frame_score > 0.0:
                    raise ValueError("persisted censored frame has a positive score")
                if finite_float(
                    analysis.get("score_upper_bound_3sigma"),
                    "frame.analysis.score_upper_bound_3sigma",
                ) <= 0.0:
                    raise ValueError("persisted censored frame has no positive upper bound")
            elif frame_score <= 0.0:
                raise ValueError("persisted uncensored frame has a nonpositive score")
            if finite_float(
                analysis.get("score_standard_error"),
                "frame.analysis.score_standard_error",
            ) < 0.0:
                raise ValueError("persisted optimizer frame standard error is negative")
    if not isinstance(state.get("machine_readbacks"), list):
        raise ValueError("persisted optical machine readbacks are malformed")
    frame_counter = exact_integer(state.get("frame_counter"), "state.frame_counter")
    if frame_counter < stored_frame_count:
        raise ValueError("persisted optical frame counter precedes stored frame evidence")

    block = as_dict(state.get("active_block"))
    if block:
        if str(block.get("algorithm_id") or "") != algorithm_id:
            raise ValueError("active block algorithm does not match the session")
        if exact_integer(
            block.get("implementation_version"),
            "active_block.implementation_version",
        ) != strategies.IMPLEMENTATION_VERSION:
            raise ValueError("active block uses an incompatible implementation version")
        finite_float(block.get("step_um"), "active_block.step_um")
        serial = exact_integer(block.get("serial"), "active_block.serial")
        if str(block.get("kind") or "") == "budget_guard":
            if serial < 0:
                raise ValueError("budget-guard block serial is invalid")
        else:
            if serial < 1:
                raise ValueError("active block serial is invalid")
            if exact_integer(block.get("request_counter"), "active_block.request_counter") < 0:
                raise ValueError("active block request counter is invalid")
        validated_optimizer_pose(as_dict(block.get("center_pose")), "active_block.center_pose")
        for observation_value in list(block.get("observations") or []):
            observation = as_dict(observation_value)
            for field in ("requested_offset", "actual_offset"):
                values = list(observation.get(field) or [])
                if len(values) != len(OPTIMIZER_AXIS_ORDER):
                    raise ValueError(f"active block observation {field} is malformed")
                for value in values:
                    finite_float(value, f"active_block.observation.{field}")

    tournament = as_dict(state.get("finalist_tournament"))
    if tournament:
        if str(tournament.get("record_type") or "") != "cleanroom_optical_finalist_tournament":
            raise ValueError("persisted finalist tournament has the wrong record type")
        candidates = [as_dict(value) for value in list(tournament.get("candidates") or [])]
        if not 1 <= len(candidates) <= FINALIST_MAX_POSES:
            raise ValueError("persisted finalist tournament has an invalid candidate count")
        candidate_ids: set[str] = set()
        for candidate in candidates:
            candidate_id = required_text(candidate, "candidate_id")
            if candidate_id in candidate_ids:
                raise ValueError("persisted finalist tournament repeats a candidate ID")
            candidate_ids.add(candidate_id)
            validated_optimizer_pose(as_dict(candidate.get("target_pose")), "finalist.target_pose")
            fresh = [as_dict(value) for value in list(candidate.get("fresh_samples") or [])]
            if len(fresh) > FINALIST_REPEATS_PER_POSE:
                raise ValueError("persisted finalist has too many fresh samples")
        order = [as_dict(value) for value in list(tournament.get("visit_order") or [])]
        if len(order) != len(candidates) * FINALIST_REPEATS_PER_POSE:
            raise ValueError("persisted finalist visit order is malformed")
        index = exact_integer(tournament.get("next_visit_index"), "finalist.next_visit_index")
        if index < 0 or index > len(order):
            raise ValueError("persisted finalist visit index is invalid")
        winner = as_dict(tournament.get("winner"))
        if winner:
            if str(winner.get("candidate_id") or "") not in candidate_ids:
                raise ValueError("persisted finalist winner is not a tournament candidate")
            validated_optimizer_pose(as_dict(winner.get("target_pose")), "finalist.winner.target_pose")

    verification = as_dict(state.get("final_pose_verification"))
    if verification:
        outcome = str(verification.get("intended_outcome") or "")
        if outcome not in {"complete", "cancelled"}:
            raise ValueError("persisted final pose outcome is invalid")
        validated_optimizer_pose(
            as_dict(verification.get("requested_pose")),
            "final_pose.requested_pose",
        )
        if verification.get("readback_recorded") is True:
            validated_optimizer_pose(
                as_dict(verification.get("observed_pose")),
                "final_pose.observed_pose",
            )

    endpoint = as_dict(state.get("final_endpoint_score"))
    if endpoint:
        if str(endpoint.get("record_type") or "") != FINAL_ENDPOINT_SCORE_RECORD_TYPE:
            raise ValueError("persisted final endpoint has the wrong record type")
        if exact_integer(endpoint.get("schema_version"), "endpoint.schema_version") != SCHEMA_VERSION:
            raise ValueError("persisted final endpoint uses an incompatible schema")
        if str(endpoint.get("run_id") or "") != run_id or str(endpoint.get("source_session_id") or "") != session_id:
            raise ValueError("persisted final endpoint belongs to another run or session")
        endpoint_machine_positions = validated_machine_positions_snapshot(
            as_dict(endpoint.get("machine_positions_um")),
            "endpoint.machine_positions_um",
        )
        endpoint_pose = validated_optimizer_pose(
            as_dict(endpoint.get("optimizer_axis_pose_um")),
            "endpoint.optimizer_axis_pose_um",
        )
        if stage_pose(endpoint_machine_positions) != endpoint_pose:
            raise ValueError("persisted final endpoint pose and machine snapshot disagree")
        if exact_integer(endpoint.get("frame_count"), "endpoint.frame_count") != FINAL_ENDPOINT_FRAME_COUNT:
            raise ValueError("persisted final endpoint does not contain two frames")
        finite_float(endpoint.get("score"), "endpoint.score")
        if finite_float(endpoint.get("standard_error"), "endpoint.standard_error") < 0.0:
            raise ValueError("persisted final endpoint standard error is negative")
    if phase == "complete" or status == "complete":
        if not endpoint:
            raise ValueError("complete optimizer has no final endpoint score")
        if optimizer_machine_snapshots_differ(
            last_machine_positions,
            as_dict(endpoint.get("machine_positions_um")),
        ):
            raise ValueError(
                "complete optimizer is beyond the 0.2 um per-axis tolerance from "
                "its final scored machine position"
            )
        if as_dict(state.get("best_confirmed_pose")) != as_dict(
            endpoint.get("optimizer_axis_pose_um")
        ):
            raise ValueError("complete optimizer best pose differs from its final endpoint")
        if finite_float(state.get("best_confirmed_score"), "state.best_confirmed_score") != finite_float(
            endpoint.get("score"), "endpoint.score"
        ):
            raise ValueError("complete optimizer best score differs from its final endpoint")
    if phase == "cancelled" or status == "cancelled":
        last_pose = stage_pose(last_machine_positions)
        original_pose = stage_pose(original_machine_positions)
        if any(
            not position_is_within_tolerance(
                float(last_pose[stage]), float(original_pose[stage])
            )
            for stage in OPTIMIZER_AXIS_ORDER
        ):
            raise ValueError(
                "cancelled optimizer did not finish within 0.2 um per axis of "
                "its committed pre-position"
            )

    review = as_dict(state.get("review"))
    if review and str(review.get("kind") or "") != "abort_countdown":
        raise ValueError("persisted optimizer review has an invalid kind")

    for operation_value in [*state_queue(state), state.get("pending_operation")]:
        operation = as_dict(operation_value)
        if not operation:
            continue
        kind = str(operation.get("kind") or "")
        if kind == "move":
            stage = str(operation.get("stage") or "")
            if stage not in ALLOWED_MACHINE_STAGES:
                raise ValueError("persisted move uses a stage outside the allowlist")
            if stage not in ALLOWED_ALIGNMENT_STAGES and str(operation.get("purpose") or "") != "restore_saved_optimization_start":
                raise ValueError("persisted non-optical move is not a saved-start restore")
            finite_float(operation.get("target_um"), "persisted move target")
        elif kind == "sample":
            frame_count = exact_integer(
                operation.get("frame_count"), "persisted sample frame_count"
            )
            if frame_count not in range(FRAMES_PER_SAMPLE):
                raise ValueError("persisted sample frame count is invalid")
            if len(list(operation.get("frames") or [])) != frame_count:
                raise ValueError("persisted incomplete sample frame evidence is inconsistent")
        else:
            raise ValueError(f"persisted operation kind {kind!r} is invalid")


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


def read_gray(path: Path | str) -> Any:
    import cv2

    image = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
    if image is None:
        raise ValueError(f"could not read grayscale optical image {path}")
    return image


def resolved_image_path(params: JsonDict) -> Path:
    path = Path(required_text(params, "image_path"))
    if not path.is_absolute():
        path = Path.cwd() / path
    if not path.is_file():
        raise FileNotFoundError(f"optical image was not found at {path}")
    return path


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def run_context_from_params(params: JsonDict) -> tuple[str, Path]:
    run_id = required_text(params, "run_id")
    safe_run_id = "".join(
        character if character.isalnum() or character in {"-", "_"} else "_"
        for character in run_id
    ).strip("_")
    if not safe_run_id or safe_run_id != run_id:
        raise ValueError("run_id is not a safe cleanroom evidence-folder component")
    run_root = Path(required_text(params, "run_evidence_dir"))
    if not run_root.is_absolute():
        run_root = Path.cwd() / run_root
    if run_root.name != run_id:
        raise ValueError("run_evidence_dir does not match run_id")
    run_root.mkdir(parents=True, exist_ok=True)
    return run_id, run_root


def run_pre_position_path(run_root: Path) -> Path:
    return run_root / PRE_POSITION_FILENAME


def run_best_position_path(run_root: Path) -> Path:
    return run_root / BEST_POSITION_FILENAME


def load_json_object_if_present(path: Path) -> JsonDict | None:
    if not path.is_file():
        return None
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"JSON record at {path} is not an object")
    return value


def write_json_immutable(payload: JsonDict, path: Path) -> None:
    """Create immutable per-session evidence, or verify an idempotent retry."""

    existing = load_json_object_if_present(path)
    if existing is not None:
        if existing != payload:
            raise ValueError(f"immutable evidence already exists with different content: {path}")
        return
    write_json_atomic(payload, path)


def validated_optimizer_pose(value: JsonDict, label: str) -> JsonDict:
    if set(value) != set(OPTIMIZER_AXIS_ORDER):
        raise ValueError(f"{label} must contain exactly Z1/Y1/Z2/Y2")
    return {
        stage: finite_float(value.get(stage), f"{label}.{stage}")
        for stage in OPTIMIZER_AXIS_ORDER
    }


def validated_machine_positions_snapshot(value: JsonDict, label: str) -> JsonDict:
    groups = {
        "camera": ("machine_x_um", "machine_y_um", "machine_z_um"),
        "tower_1": ("machine_x_um", "machine_y_um", "machine_z_um"),
        "tower_2": ("machine_x_um", "machine_y_um", "machine_z_um"),
        "zoom": ("zoom_um",),
    }
    result: JsonDict = {}
    for group, fields in groups.items():
        source = as_dict(value.get(group))
        if not source:
            raise ValueError(f"{label}.{group} is required")
        result[group] = {
            field: finite_float(source.get(field), f"{label}.{group}.{field}")
            for field in fields
        }
    return result


def machine_snapshots_differ(left: JsonDict, right: JsonDict) -> bool:
    """Return whether any commissioned stage differs by more than 0.2 um."""

    left_snapshot = validated_machine_positions_snapshot(left, "left machine snapshot")
    right_snapshot = validated_machine_positions_snapshot(right, "right machine snapshot")
    return any(
        not position_is_within_tolerance(
            stage_position(left_snapshot, stage),
            stage_position(right_snapshot, stage),
        )
        for stage in START_RESTORE_STAGE_ORDER
    )


def optimizer_machine_snapshots_differ(left: JsonDict, right: JsonDict) -> bool:
    """Compare only the four stages the optical optimizer is allowed to move."""

    left_snapshot = validated_machine_positions_snapshot(left, "left machine snapshot")
    right_snapshot = validated_machine_positions_snapshot(right, "right machine snapshot")
    return any(
        not position_is_within_tolerance(
            stage_position(left_snapshot, stage),
            stage_position(right_snapshot, stage),
        )
        for stage in OPTIMIZER_AXIS_ORDER
    )


def position_is_within_tolerance(left_um: float, right_um: float) -> bool:
    """Inclusive 0.2 um comparison, insulated from binary rounding noise."""

    return abs(float(left_um) - float(right_um)) <= (
        OPTICAL_POSITION_TOLERANCE_UM + POSITION_TOLERANCE_ARITHMETIC_EPSILON_UM
    )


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


def validate_pre_position_record(
    value: JsonDict,
    run_id: str,
    *,
    image_shape: tuple[int, ...],
    expected_record_type: str = PRE_POSITION_RECORD_TYPE,
) -> JsonDict:
    label = "optimizer pre-position"
    if exact_integer(value.get("schema_version"), f"{label}.schema_version") != SCHEMA_VERSION:
        raise ValueError("saved optimizer pre-position uses an incompatible schema")
    if expected_record_type not in {
        PRE_POSITION_RECORD_TYPE,
        ACTUAL_START_POSITION_RECORD_TYPE,
    }:
        raise ValueError("unsupported optimizer pre-position record type")
    if str(value.get("record_type") or "") != expected_record_type:
        raise ValueError("saved optimizer pre-position has the wrong record type")
    if required_text(value, "run_id") != run_id:
        raise ValueError("saved optimizer pre-position belongs to a different run")
    if required_text(value, "camera_id") != CAMERA_ID:
        raise ValueError("saved optimizer pre-position has the wrong camera ID")
    required_text(value, "source_session_id")
    parsed_utc_datetime(value.get("recorded_at_utc"), "pre-position.recorded_at_utc")
    choice = required_text(value, "selected_start_choice")
    if choice not in {START_CHOICE_CURRENT, START_CHOICE_SAVED}:
        raise ValueError("saved optimizer pre-position has an invalid start choice")
    digest = required_text(value, "setup_image_sha256")
    if len(digest) != 64 or any(character not in "0123456789abcdef" for character in digest):
        raise ValueError("saved optimizer pre-position has an invalid setup image hash")

    result = dict(value)
    machine_positions = validated_machine_positions_snapshot(
        as_dict(value.get("machine_positions_um")),
        "pre-position.machine_positions_um",
    )
    pose = validated_optimizer_pose(
        as_dict(value.get("optimizer_axis_pose_um")),
        "pre-position.optimizer_axis_pose_um",
    )
    if stage_pose(machine_positions) != pose:
        raise ValueError("saved optimizer pre-position pose disagrees with its machine snapshot")
    result["machine_positions_um"] = machine_positions
    result["optimizer_axis_pose_um"] = pose
    result["invocation_live_analog_readbacks"] = validated_analog_readbacks(
        as_dict(value.get("invocation_live_analog_readbacks")),
        "pre-position.invocation_live_analog_readbacks",
    )
    fixed = as_dict(value.get("fixed_optimizer_commanded_settings"))
    if tuple(sorted(fixed.items())) not in {
        tuple(sorted(FIXED_OPTIMIZER_COMMANDED_SETTINGS.items())),
        tuple(sorted(LEGACY_OPTIMIZER_COMMANDED_SETTINGS.items())),
    }:
        raise ValueError("saved optimizer pre-position has incompatible commanded settings")
    result["fixed_optimizer_commanded_settings"] = fixed
    scoring_contract = as_dict(value.get("scoring_contract"))
    expected_scoring_contract = {
        "score_definition_version": SCORE_DEFINITION_VERSION,
        "primary_score_id": PRIMARY_SCORE_ID,
    }
    if scoring_contract != expected_scoring_contract:
        raise ValueError("saved optimizer pre-position has an incompatible scoring contract")
    result["scoring_contract"] = expected_scoring_contract
    rois = validate_rois(as_dict(value.get("rois_at_save")), image_shape)
    result["rois_at_save"] = rois
    comparison_roi = as_dict(value.get("comparison_roi"))
    source = str(comparison_roi.get("source") or "")
    if source not in {ROI_SOURCE_OPERATOR, ROI_SOURCE_SAVED_DEFAULT}:
        raise ValueError("saved optimizer pre-position has an invalid ROI source")
    if validate_rois(as_dict(comparison_roi.get("rois")), image_shape) != rois:
        raise ValueError("saved optimizer pre-position ROI evidence disagrees")
    if required_text(comparison_roi, "sha256") != roi_sha256(rois):
        raise ValueError("saved optimizer pre-position ROI hash is inconsistent")
    result["comparison_roi"] = {
        **comparison_roi,
        "source": source,
        "sha256": roi_sha256(rois),
        "rois": rois,
    }
    if value.get("session_record_path") is not None:
        required_text(value, "session_record_path")
    return result


def load_run_pre_position(
    run_root: Path,
    run_id: str,
    image_shape: tuple[int, ...],
) -> JsonDict | None:
    value = load_json_object_if_present(run_pre_position_path(run_root))
    if value is None:
        return None
    return validate_pre_position_record(value, run_id, image_shape=image_shape)


def build_pre_position_record(
    state: JsonDict,
    machine_positions: JsonDict,
    *,
    record_type: str,
    recorded_at_utc: str,
    selected_start_choice: str,
) -> JsonDict:
    machine_snapshot = validated_machine_positions_snapshot(
        machine_positions,
        "actual optimizer start machine positions",
    )
    optimization_start = as_dict(state.get("optimization_start"))
    record = {
        "schema_version": SCHEMA_VERSION,
        "record_type": record_type,
        "run_id": required_text(state, "run_id"),
        "source_session_id": required_text(state, "session_id"),
        "recorded_at_utc": recorded_at_utc,
        "selected_start_choice": selected_start_choice,
        "camera_id": CAMERA_ID,
        "machine_positions_um": machine_snapshot,
        "optimizer_axis_pose_um": stage_pose(machine_snapshot),
        "invocation_live_analog_readbacks": validated_analog_readbacks(
            as_dict(state.get("invocation_live_analog_readbacks")),
            "optimizer invocation live analog readbacks",
        ),
        "fixed_optimizer_commanded_settings": dict(
            FIXED_OPTIMIZER_COMMANDED_SETTINGS
        ),
        "scoring_contract": {
            "score_definition_version": SCORE_DEFINITION_VERSION,
            "primary_score_id": PRIMARY_SCORE_ID,
        },
        "rois_at_save": as_dict(state.get("rois")),
        "comparison_roi": as_dict(state.get("comparison_roi")),
        "setup_image_sha256": required_text(
            optimization_start, "setup_image_sha256"
        ),
        "reuse_motion_policy": (
            "explicit_operator_choice_then_complete_ten_stage_serial_absolute_restore_"
            "with_wait_and_fresh_readback_after_every_move"
        ),
        "commit_policy": (
            "first_fresh_operation_loop_machine_readback_after_optional_saved_restore"
        ),
    }
    return validate_pre_position_record(
        record,
        required_text(state, "run_id"),
        image_shape=(
            exact_integer(state.get("image_height"), "state.image_height"),
            exact_integer(state.get("image_width"), "state.image_width"),
        ),
        expected_record_type=record_type,
    )


def require_start_choice(
    setup_result: JsonDict,
    saved_pre_position: JsonDict | None,
) -> str:
    choice = required_text(setup_result, "start_choice")
    if choice not in {START_CHOICE_CURRENT, START_CHOICE_SAVED}:
        raise ValueError("start_choice must be current or saved")
    if choice == START_CHOICE_SAVED and not saved_pre_position:
        raise ValueError("saved optimization start was selected but this run has no saved start")
    return choice


def validated_commanded_settings(params: JsonDict) -> JsonDict:
    settings = as_dict(params.get("commanded_camera_settings"))
    key_map = {
        "camera_exposure": "exposure",
        "illu_coax": "Illu_Coax",
        "illu_1": "Illu_1",
        "illu_2": "Illu_2",
    }
    if set(settings) != set(key_map.values()):
        raise ValueError("commanded_camera_settings must contain exposure and all three illumination channels")
    result = {
        output_key: finite_float(settings[input_key], f"commanded_camera_settings.{input_key}")
        for output_key, input_key in key_map.items()
    }
    if result != FIXED_OPTIMIZER_COMMANDED_SETTINGS:
        raise ValueError(
            "commanded_camera_settings must match the fixed optimizer exposure/light preset"
        )
    return result


def analog_readbacks_from_params(params: JsonDict) -> JsonDict:
    result: JsonDict = {}
    for value_key, time_key in ANALOG_FIELDS:
        result[value_key] = finite_float(params.get(value_key), value_key)
        result[time_key] = finite_float(params.get(time_key), time_key)
    return validated_analog_readbacks(result, "analog readbacks")


def software_provenance() -> JsonDict:
    module_path = Path(__file__).resolve()
    strategy_path = Path(strategies.__file__).resolve()
    return {
        "python_module": module_path.name,
        "python_module_sha256": sha256_file(module_path),
        "strategy_module": strategy_path.name,
        "strategy_module_sha256": sha256_file(strategy_path),
        "strategy_implementation_version": strategies.IMPLEMENTATION_VERSION,
        "python_version": sys.version,
    }


def machine_positions_from_params(params: JsonDict) -> JsonDict:
    nested = as_dict(params.get("machine_positions_um"))
    if nested:
        return nested
    required = {
        "camera": ("camera_machine_x_um", "camera_machine_y_um", "camera_machine_z_um"),
        "tower_1": ("tower_1_machine_x_um", "tower_1_machine_y_um", "tower_1_machine_z_um"),
        "tower_2": ("tower_2_machine_x_um", "tower_2_machine_y_um", "tower_2_machine_z_um"),
    }
    result: JsonDict = {}
    for group, keys in required.items():
        if not all(params.get(key) is not None for key in keys):
            raise ValueError(f"fresh {group} machine-position readbacks are required")
        result[group] = {
            "machine_x_um": finite_float(params[keys[0]], keys[0]),
            "machine_y_um": finite_float(params[keys[1]], keys[1]),
            "machine_z_um": finite_float(params[keys[2]], keys[2]),
        }
    if params.get("zoom_um") is None:
        raise ValueError("fresh zoom readback is required")
    result["zoom"] = {"zoom_um": finite_float(params["zoom_um"], "zoom_um")}
    return result


def stage_pose(machine_positions: JsonDict) -> JsonDict:
    return {
        stage: finite_float(as_dict(machine_positions[group]).get(field), f"{group}.{field}")
        for stage in OPTIMIZER_AXIS_ORDER
        for group, field in (STAGE_TO_POSITION_FIELD[stage],)
    }


def stage_position(machine_positions: JsonDict, stage: str) -> float:
    group, field = STAGE_TO_POSITION_FIELD[stage]
    return finite_float(as_dict(machine_positions[group]).get(field), f"{group}.{field}")


def saved_comparison_rois(
    saved_pre_position: JsonDict | None,
    image_shape: tuple[int, ...],
) -> JsonDict | None:
    """Return the run's saved ROI normalized against the current camera frame."""

    if not saved_pre_position:
        return None
    return validate_rois(
        as_dict(saved_pre_position.get("rois_at_save")),
        image_shape,
    )


def comparison_roi_source(
    rois: JsonDict,
    saved_default_rois: JsonDict | None,
    default_source: str,
) -> str:
    if saved_default_rois is not None and rois == saved_default_rois:
        if default_source == ROI_SOURCE_SAVED_DEFAULT:
            return default_source
    return ROI_SOURCE_OPERATOR


def roi_sha256(rois: JsonDict) -> str:
    canonical = json.dumps(rois, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def validate_rois(rois: JsonDict, image_shape: tuple[int, ...]) -> JsonDict:
    roi = as_dict(rois.get("grating_spot_roi"))
    if not roi:
        raise ValueError("grating_spot_roi is required")
    x1, y1, x2, y2 = integer_roi(roi, image_shape)
    if x2 - x1 < MIN_ROI_SIZE_PX or y2 - y1 < MIN_ROI_SIZE_PX:
        raise ValueError(
            f"grating_spot_roi must be at least {MIN_ROI_SIZE_PX:.0f} pixels wide and high"
        )
    return {
        "grating_spot_roi": {
            "x1": float(x1),
            "y1": float(y1),
            "x2": float(x2),
            "y2": float(y2),
        }
    }


def integer_roi(roi: JsonDict, image_shape: tuple[int, ...]) -> tuple[int, int, int, int]:
    height, width = int(image_shape[0]), int(image_shape[1])
    x1 = max(0, min(width - 1, math.floor(finite_float(roi.get("x1"), "roi.x1"))))
    y1 = max(0, min(height - 1, math.floor(finite_float(roi.get("y1"), "roi.y1"))))
    x2 = max(x1 + 1, min(width, math.ceil(finite_float(roi.get("x2"), "roi.x2"))))
    y2 = max(y1 + 1, min(height, math.ceil(finite_float(roi.get("y2"), "roi.y2"))))
    return x1, y1, x2, y2


def require_schema(params: JsonDict) -> int:
    requested = exact_integer(params.get("schema_version"), "schema_version")
    if requested != SCHEMA_VERSION:
        raise ValueError(
            f"schema_version must be {SCHEMA_VERSION}; legacy optical schemas are retired"
        )
    return requested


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


def finalize_session_timing(
    state: JsonDict,
    *,
    completed_at_utc: str | None = None,
) -> None:
    completed = str(state.get("completed_at_utc") or completed_at_utc or utc_now_text())
    state["completed_at_utc"] = completed
    state["duration_seconds"] = round(
        session_elapsed_seconds(state, ended_at_utc=completed),
        6,
    )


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


if __name__ == "__main__":  # pragma: no cover - interactive boundary.
    if len(sys.argv) == 4 and sys.argv[1] == "--ui":
        request_path = Path(sys.argv[2])
        result_path = Path(sys.argv[3])
        request = as_dict(json.loads(request_path.read_text(encoding="utf-8")))
        result_path.write_text(json.dumps(run_ui(request), indent=2), encoding="utf-8")
    else:
        print(json.dumps(dispatch(as_dict(json.loads(sys.stdin.read() or "{}"))), indent=2))
