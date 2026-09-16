"""Unified post-placement optical optimizer for TMPython/YASE.

The generated YASE sequence owns every stage command, wait, fresh readback,
and camera grab.  This module owns one versioned session, one shared UI, the
measured grating-light score, and a registry of serializable optimization
strategies.  Machine X is fixed; strategies operate only on ``Z1/Y1/Z2/Y2``.

This remains an experimental, separately invoked commissioning tool.  Local
tests and simulations are not physical machine commissioning evidence.
"""

from __future__ import annotations

from cleanroom.services.paths import python_root

from cleanroom.services.ui.optical_dialogs import (
    visualization_data,
    visualization_current_step_um,
    nearest_optimizer_step_slot,
    accepted_history_trace,
    ball1_center_offsets_from_optical_start,
    current_block_heatmap_layout,
    history_overlay_layout,
    history_major_ticks,
    history_zoom_tick_step,
    history_panel_layer_key,
    robust_score_contrast,
    history_overlay_plot_data,
    full_history_plot_data,
    gradient_plot_data,
    review_state_summary,
    run_ui,
    run_setup_ui,
    run_abort_countdown_ui,
    run_review_ui,
    draw_current_heatmap_matrix,
    history_canvas_geometry,
    draw_history_overlay,
    fitted_canvas_transform,
    draw_score_legend,
    draw_ball1_center_cell_legend,
    ball1_origin_canvas_direction,
    ball1_center_border_width,
    draw_ball1_center_scaled_border,
    format_coordinate_range,
    visualization_visit_detail,
    ball1_center_offset_detail,
    current_stack_detail,
    history_stack_detail,
    _draw_projected_map_legacy,
    draw_slices,
    draw_score_history,
    heatmap_score_color,
    BALL1_CENTER_CELL_BORDER_COLOR,
    BALL1_CENTER_CELL_BORDER_MAX_WIDTH_PX,
    BALL1_CENTER_CELL_BORDER_MIN_WIDTH_PX,
    BALL1_CENTER_CELL_BORDER_PX_PER_UM,
    CURRENT_CELL_HALF_SPAN_STEPS,
    CURRENT_PANEL_HALF_SPAN_STEPS,
    HEATMAP_SCORE_COLORS,
    HISTORY_BALL1_CENTER_LIMIT_UM,
    HISTORY_MAJOR_TICK_UM,
    HISTORY_MARKER_HALF_STEP_FACTOR,
    HISTORY_OUTER_SCALE,
    HISTORY_OUTLIER_OFFSET_UM,
    HISTORY_PANEL_HALF_SPAN_UM,
)

from cleanroom.services.artifacts import read_gray

from cleanroom.domain.optical_scoring import analyze_optical_frame, detect_bright_blob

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
    START_CHOICE_BEST,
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

from cleanroom.domain import optical_contracts, optical_scoring
from cleanroom.domain import optical_strategies as strategies
from cleanroom.services import artifacts, paths
from cleanroom.services.ui import optical_dialogs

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
FRAMES_PER_SAMPLE = strategies.FRAMES_PER_SAMPLE
FINAL_ENDPOINT_FRAME_COUNT = FRAMES_PER_SAMPLE
FINALIST_MAX_POSES = 3
FINALIST_REPEATS_PER_POSE = 2
FINALIST_TIE_FAMILYWISE_ALPHA = 0.05
FINALIST_TIE_PAIR_COUNT = FINALIST_MAX_POSES * (FINALIST_MAX_POSES - 1) // 2
FINALIST_TIE_Z = statistics.NormalDist().inv_cdf(
    1.0 - FINALIST_TIE_FAMILYWISE_ALPHA / (2.0 * FINALIST_TIE_PAIR_COUNT)
)
SETTING_READBACK_POLICY = (
    "fresh_finite_get_analog_out_before_each_grab_values_and_change_times_"
    "recorded_differences_are_diagnostic_only"
)
SATURATION_RECOVERY_POLICY = (
    "halve_fresh_measured_exposure_on_saturated_roi_then_retry_same_pending_frame"
)
COMPASS_DOUBLE_SATURATION_POLICY = (
    "noncenter_compass_probe_saturated_twice_at_same_readback_becomes_new_center_"
    "then_fresh_center_capture_uses_normal_exposure_recovery"
)
COMPASS_SATURATIONS_TO_REBASE = 2
OPTIMIZER_ABORT_TURN_THRESHOLD = 100
OPTIMIZER_TURN_DEFINITION = (
    "one_completed_two_frame_optimizer_measurement_excluding_finalist_and_endpoint_samples"
)
SATURATION_EXPOSURE_REDUCTION_FACTOR = 0.5
# Below this commissioned camera exposure the response becomes non-monotonic,
# so saturation recovery must stop reducing exposure at this floor.
MIN_OPTIMIZER_EXPOSURE = 50.0
MAX_SATURATION_EXPOSURE_REDUCTIONS = 16
SATURATION_EXPOSURE_SETTLE_MS = 50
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
# Setup moves place both balls laterally before either tower changes height.
# Keep the optimizer's vector/probe order separate from startup travel order.
START_RESTORE_ALIGNMENT_STAGE_ORDER = tuple(
    stage for stage in START_RESTORE_STAGE_ORDER if stage.startswith("Align_")
)
ALLOWED_START_ALIGNMENT_STAGES = frozenset(START_RESTORE_ALIGNMENT_STAGE_ORDER)
ALLOWED_MACHINE_STAGES = frozenset(START_RESTORE_STAGE_ORDER)
ATOMIC_REPLACE_ATTEMPTS = 20
ATOMIC_REPLACE_RETRY_SECONDS = 0.05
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
    params["_started_optimizer_session_id"] = None
    image_path = resolved_image_path(params)
    machine_positions = validated_machine_positions_snapshot(
        machine_positions_from_params(params),
        "start machine positions",
    )
    live_start_readbacks = analog_readbacks_from_params(params)
    image = read_gray(image_path)
    run_id, run_root = run_context_from_params(params)
    saved_pre_position = None
    pre_position_unavailable_reason = (
        "No starting position from a previous optimizer run is saved for this placement run."
    )
    try:
        saved_pre_position = load_run_pre_position(run_root, run_id, image.shape)
    except (OSError, ValueError, TypeError) as exc:
        # An unusable historical start disables that choice, not a fresh start.
        pre_position_unavailable_reason = f"Last run's starting position is unavailable: {exc}"
    saved_best_position = None
    best_position_unavailable_reason = "No successful optimizer run has saved a best position for this placement run yet."
    try:
        saved_best_position = load_run_best_position(run_root, run_id)
    except (OSError, ValueError, TypeError) as exc:
        best_position_unavailable_reason = f"Last successful run's best position is unavailable: {exc}"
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
        pre_position_unavailable_reason=pre_position_unavailable_reason if saved_pre_position is None else "",
        saved_best_position=saved_best_position,
        best_position_unavailable_reason=best_position_unavailable_reason,
        default_comparison_rois=default_comparison_rois,
        default_comparison_roi_source=default_comparison_roi_source,
    )
    if bool(setup_result.get("cancelled")):
        return response("cancelled", "operator cancelled before optical motion")
    if setup_result.get("action") == "move_best_only":
        if not saved_best_position:
            raise ValueError(best_position_unavailable_reason)
        if load_run_best_position(run_root, run_id) != saved_best_position:
            raise ValueError("saved best position changed during setup; reopen setup before moving")
        return response(
            "move_best_only", "Move to the last successful run's best position without optimizing.",
            run_id=run_id, best_position=copy.deepcopy(saved_best_position),
        )
    if setup_result.get("start_choice") == START_CHOICE_SAVED and saved_pre_position is None:
        raise ValueError(pre_position_unavailable_reason)
    if setup_result.get("start_choice") == START_CHOICE_BEST and saved_best_position is None:
        raise ValueError(best_position_unavailable_reason)

    algorithm_id = strategies.require_algorithm_id(setup_result.get("algorithm_id"))
    rois = validate_rois(as_dict(setup_result.get("rois")), image.shape)
    roi_source = comparison_roi_source(
        rois,
        default_comparison_rois,
        default_comparison_roi_source,
    )
    start_choice = require_start_choice(setup_result, saved_pre_position, saved_best_position)
    if start_choice == START_CHOICE_BEST:
        # Bind the operator's choice to exactly the endpoint shown in this dialog.
        # A concurrent publication or changed evidence must require a fresh choice.
        if load_run_best_position(run_root, run_id) != saved_best_position:
            raise ValueError("saved best position changed during setup; reopen setup before moving")
    commanded_settings = validated_commanded_settings(params)
    # A historical caller may still supply the old exposure preset. The fresh
    # invocation readback, already shown with the setup frame, owns initialization.
    commanded_settings["camera_exposure"] = live_start_readbacks["camera_exposure"]
    validate_optimizer_settings(commanded_settings)
    session_id = (
        datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
        + "_"
        + uuid.uuid4().hex[:8]
    )
    params["_started_optimizer_session_id"] = session_id
    evidence_dir = run_root / "procedures" / PROCEDURE_TYPE / session_id
    for child in ("frames", "images", "tables"):
        (evidence_dir / child).mkdir(parents=True, exist_ok=False)
    strategy_seed = uuid.uuid4().hex
    pre_position_path = run_pre_position_path(run_root)
    selected_best_position = None
    if start_choice == START_CHOICE_CURRENT:
        selected_start_machine_positions = machine_positions
        selected_pre_position = None
    elif start_choice == START_CHOICE_SAVED:
        selected_pre_position = as_dict(saved_pre_position)
        selected_start_machine_positions = validated_machine_positions_snapshot(
            as_dict(selected_pre_position.get("machine_positions_um")),
            "selected optimization pre-position machine positions",
        )
    else:
        selected_pre_position = None
        selected_best_position = copy.deepcopy(saved_best_position)
        selected_start_machine_positions = best_start_machine_positions(
            machine_positions, as_dict(selected_best_position)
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
        "selected_best_position": selected_best_position,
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
        "restore_required": start_choice in {START_CHOICE_SAVED, START_CHOICE_BEST}
        and machine_snapshots_differ(
            selected_start_machine_positions,
            machine_positions,
        ),
    }
    if start_choice == START_CHOICE_BEST:
        start_record["restore_tower_x"] = True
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
            "algorithm_implementation_version": strategies.implementation_version(algorithm_id),
        },
        "configuration": {
            "axis_order": list(OPTIMIZER_AXIS_ORDER),
            "step_schedule_um": list(strategies.STEP_SCHEDULE_UM),
            "frames_per_sample": FRAMES_PER_SAMPLE,
            "maximum_samples": strategies.max_samples(algorithm_id),
            "score_definition_version": SCORE_DEFINITION_VERSION,
            "primary_score_id": PRIMARY_SCORE_ID,
            "low_flux_censor_sigma": LOW_FLUX_CENSOR_SIGMA,
            "low_flux_sample_policy": (
                "nonpositive_two_frame_median_is_left_censored_and_never_improvement_eligible"
            ),
            "camera_id": str(params.get("camera_id") or CAMERA_ID),
            "commanded_camera_settings": commanded_settings,
            "exposure_initialization": "fresh_invocation_camera_readback",
            "setting_readback_policy": SETTING_READBACK_POLICY,
            "score_exposure_normalization_policy": EXPOSURE_NORMALIZATION_POLICY,
            "saturation_recovery_policy": SATURATION_RECOVERY_POLICY,
            "compass_double_saturation_policy": COMPASS_DOUBLE_SATURATION_POLICY,
            "optimizer_abort_turn_threshold": OPTIMIZER_ABORT_TURN_THRESHOLD,
            "optimizer_turn_definition": OPTIMIZER_TURN_DEFINITION,
        },
        "software_provenance": software_provenance(algorithm_id),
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
        "compass_saturation_rebases": [],
        "compass_saturation_rebase_pending_confirmation": None,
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
        "exposure_control": default_exposure_control(commanded_settings["camera_exposure"]),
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
    elif start_choice == START_CHOICE_BEST and bool(start_record["restore_required"]):
        schedule_pose_moves(
            state,
            start_alignment_pose(selected_start_machine_positions),
            purpose="restore_saved_best_optimization_start",
            stage_order=START_RESTORE_ALIGNMENT_STAGE_ORDER,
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
            "loop readback will become the new optimization run's starting position"
        )
    elif start_choice == START_CHOICE_BEST:
        start_status = (
            f"{algorithm_display_name(algorithm_id)} selected; use the last successful run's "
            "best position: X1/Z1, X2/Z2, then Y1/Y2; commit a fresh actual start"
        )
    elif bool(start_record["restore_required"]):
        start_status = (
            f"{algorithm_display_name(algorithm_id)} selected; restore the last run's "
            "starting position before committing a fresh actual start"
        )
    else:
        start_status = (
            f"{algorithm_display_name(algorithm_id)} selected; already at the last "
            "run's starting position; the next fresh readback will recommit it"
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

        if schedule_optimizer_turn_abort_checkpoint(state):
            persist_state(state, params)
            continue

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
            state["review"] = {
                "kind": "abort_countdown",
                "trigger": "block_recommendation",
            }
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
        remaining = strategies.max_samples(str(strategy_state["algorithm_id"])) - len(state_samples(state))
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
                "implementation_version": strategies.implementation_version(str(strategy_state["algorithm_id"])),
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
    if stage not in allowed_move_stages(str(pending.get("purpose") or "")):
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
        initial_exposure=initial_optimizer_exposure(state),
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
                initial_optimizer_exposure(state)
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

    summary = summarize_sample(pending, initial_optimizer_exposure(state))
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
    commanded_values = initial_optimizer_settings(state)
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
        "initial_commanded_values": initial_optimizer_settings(state),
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
        same_position_saturation_count = register_compass_probe_saturation(
            state,
            pending,
            actual_positions=actual_positions,
        )
        if same_position_saturation_count >= COMPASS_SATURATIONS_TO_REBASE:
            rebase = rebase_compass_from_double_saturation(
                state,
                pending,
                actual_positions=actual_positions,
                observed_exposure=analog["camera_exposure"],
                rejected_frame_index=frame_index,
                saturated_pixel_count=int(analysis.get("saturated_pixel_count") or 0),
                saturation_count=same_position_saturation_count,
            )
            persist_state(state, params)
            return response(
                "frame_recorded",
                (
                    "Compass probe saturated twice at the same position; its actual "
                    "readback is now the center and a fresh center image will be taken"
                ),
                measurement_valid=False,
                invalid_reasons=invalid_reasons,
                setting_mismatches=setting_evidence["mismatch_fields"],
                compass_saturation_rebased=True,
                compass_saturation_count=same_position_saturation_count,
                new_center_pose=rebase["new_center_pose_um"],
                next_step="fresh_center_capture_with_normal_exposure_recovery",
                best_position_publication_allowed=False,
                **response_context(state),
            )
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
                initial_optimizer_exposure(state)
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


def register_compass_probe_saturation(
    state: JsonDict,
    pending: JsonDict,
    *,
    actual_positions: JsonDict,
) -> int:
    """Count same-position saturation only for non-centre Compass probes."""

    if str(pending.get("purpose") or "") != "optimizer_measurement":
        return 0
    algorithm_id = selected_algorithm_id(state)
    if algorithm_id in strategies.ROBUST_ALGORITHM_IDS:
        return 0
    request = as_dict(as_dict(pending.get("meta")).get("measurement_request"))
    offset = [finite_float(value, "Compass saturation request offset")
              for value in list(request.get("offset") or [])]
    if len(offset) != len(OPTIMIZER_AXIS_ORDER):
        raise ValueError("Compass saturation request has a malformed offset")
    # A re-taken centre must remain in the ordinary exposure-recovery loop.
    # Otherwise a bright centre could continuously rebase to itself.
    if all(abs(value) <= 1e-12 for value in offset):
        return 0

    pose = validated_optimizer_pose(
        stage_pose(actual_positions),
        "Compass saturated probe readback",
    )
    previous_pose = as_dict(pending.get("last_compass_saturation_pose_um"))
    previous_count = exact_integer(
        pending.get("same_position_compass_saturation_count", 0),
        "same-position Compass saturation count",
    )
    same_position = bool(previous_pose) and all(
        position_is_within_tolerance(
            float(pose[stage]),
            finite_float(previous_pose.get(stage), f"previous Compass saturation {stage}"),
        )
        for stage in OPTIMIZER_AXIS_ORDER
    )
    count = previous_count + 1 if same_position else 1
    pending["last_compass_saturation_pose_um"] = pose
    pending["same_position_compass_saturation_count"] = count
    return count


def rebase_compass_from_double_saturation(
    state: JsonDict,
    pending: JsonDict,
    *,
    actual_positions: JsonDict,
    observed_exposure: Any,
    rejected_frame_index: int,
    saturated_pixel_count: int,
    saturation_count: int,
) -> JsonDict:
    """Make a twice-saturated non-centre probe the next Compass centre."""

    algorithm_id = selected_algorithm_id(state)
    if algorithm_id in strategies.ROBUST_ALGORITHM_IDS:
        raise ValueError("double-saturation rebasing is limited to Compass algorithms")
    if saturation_count < COMPASS_SATURATIONS_TO_REBASE:
        raise ValueError("Compass saturation rebase requires two same-position captures")
    block = as_dict(state.get("active_block"))
    request = as_dict(as_dict(pending.get("meta")).get("measurement_request"))
    strategy_pending = as_dict(block.get("pending_request"))
    if not block or not request or not strategy_pending:
        raise ValueError("Compass saturation rebase has no active strategy request")
    if str(request.get("request_id") or "") != str(strategy_pending.get("request_id") or ""):
        raise ValueError("Compass saturation rebase does not match the active request")
    offset = [finite_float(value, "Compass saturation request offset")
              for value in list(request.get("offset") or [])]
    if len(offset) != len(OPTIMIZER_AXIS_ORDER) or all(
        abs(value) <= 1e-12 for value in offset
    ):
        raise ValueError("Compass saturation rebase requires a non-centre probe")

    new_center = validated_optimizer_pose(
        stage_pose(actual_positions),
        "Compass saturation rebase center",
    )
    rebase = {
        "record_type": "compass_double_saturation_rebase",
        "recorded_at_utc": utc_now_text(),
        "policy": COMPASS_DOUBLE_SATURATION_POLICY,
        "algorithm_id": algorithm_id,
        "source_block_serial": int(block.get("serial") or 0),
        "source_request_id": request.get("request_id"),
        "source_request_role": request.get("role"),
        "source_requested_offset": offset,
        "new_center_pose_um": new_center,
        "same_position_tolerance_um": OPTICAL_POSITION_TOLERANCE_UM,
        "same_position_saturation_count": int(saturation_count),
        "rejected_frame_index": int(rejected_frame_index),
        "saturated_pixel_count": int(saturated_pixel_count),
        "observed_exposure": finite_float(
            observed_exposure, "Compass saturation rebase exposure"
        ),
        "discarded_incomplete_sample_valid_frame_count": int(
            pending.get("frame_count") or 0
        ),
        "previous_accepted_center_pose_um": dict(as_dict(state["accepted_center_pose"])),
        "previous_accepted_center_score": state.get("accepted_center_score"),
        "center_score": None,
        "center_confirmation_status": "pending_fresh_center_capture",
        "score_interpretation": (
            "categorical_high_flux_rebase_only_no_numeric_score_invented"
        ),
    }
    history = state.setdefault("compass_saturation_rebases", [])
    if not isinstance(history, list):
        raise ValueError("Compass saturation rebase history is malformed")
    history.append(rebase)
    state["compass_saturation_rebase_pending_confirmation"] = rebase
    state["accepted_center_pose"] = new_center
    state["accepted_center_score"] = None
    strategies.commit_recommendation(
        as_dict(state["strategy_state"]),
        {"action": "move"},
    )
    state["pending_operation"] = None
    state_queue(state).clear()
    state["active_block"] = None
    state["pending_recommendation"] = None
    state["review"] = None
    state["phase"] = "optimizer"
    append_event(state, rebase)
    return rebase


def initial_optimizer_settings(state: JsonDict) -> JsonDict:
    """Use this invocation's initial readback; old partial records keep their reference."""
    configured = as_dict(as_dict(state.get("configuration")).get("commanded_camera_settings"))
    return validate_optimizer_settings(configured or FIXED_OPTIMIZER_COMMANDED_SETTINGS)


def initial_optimizer_exposure(state: JsonDict) -> float:
    return float(initial_optimizer_settings(state)["camera_exposure"])


def default_exposure_control(initial_exposure: Any = None) -> JsonDict:
    initial_exposure = finite_float(
        FIXED_OPTIMIZER_COMMANDED_SETTINGS["camera_exposure"] if initial_exposure is None else initial_exposure,
        "initial optimizer exposure",
    )
    if initial_exposure <= 0:
        raise ValueError("initial optimizer exposure must be positive")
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
        control = default_exposure_control(initial_optimizer_exposure(state))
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


def summarize_sample(operation: JsonDict, initial_exposure: Any = None) -> JsonDict:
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
    initial_exposure = finite_float(
        FIXED_OPTIMIZER_COMMANDED_SETTINGS["camera_exposure"] if initial_exposure is None else initial_exposure,
        "sample initial exposure",
    )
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
    if (
        str(request.get("role") or "") == "center_before"
        and as_dict(state.get("compass_saturation_rebase_pending_confirmation"))
    ):
        confirm_compass_saturation_rebase(state, sample, pose)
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


def confirm_compass_saturation_rebase(
    state: JsonDict,
    sample: JsonDict,
    measured_pose: JsonDict,
) -> None:
    """Attach the first ordinary two-frame centre score after a rebase."""

    pending = as_dict(state.get("compass_saturation_rebase_pending_confirmation"))
    if not pending:
        return
    expected_pose = validated_optimizer_pose(
        as_dict(pending.get("new_center_pose_um")),
        "pending Compass saturation center",
    )
    pose = validated_optimizer_pose(measured_pose, "confirmed Compass saturation center")
    if any(
        not position_is_within_tolerance(
            float(pose[stage]), float(expected_pose[stage])
        )
        for stage in OPTIMIZER_AXIS_ORDER
    ):
        raise ValueError(
            "fresh Compass center capture is outside the 0.2 um rebase tolerance"
        )
    score = finite_float(sample.get("grating_score"), "confirmed Compass center score")
    if score <= 0.0 or sample.get("low_flux_censored") is True:
        raise ValueError("fresh Compass center confirmation has no positive score")
    confirmed_at = utc_now_text()
    confirmation = {
        "record_type": "compass_double_saturation_center_confirmed",
        "recorded_at_utc": confirmed_at,
        "algorithm_id": selected_algorithm_id(state),
        "source_block_serial": pending.get("source_block_serial"),
        "source_request_id": pending.get("source_request_id"),
        "center_pose_um": pose,
        "center_score": score,
        "sample_sequence": len(state_samples(state)),
        "frame_count": int(sample.get("frame_count") or 0),
    }
    state["accepted_center_pose"] = pose
    state["accepted_center_score"] = score
    if state.get("best_confirmed_score") is None or score > float(
        state["best_confirmed_score"]
    ):
        state["best_confirmed_pose"] = pose
        state["best_confirmed_score"] = score

    pending["center_confirmation_status"] = "confirmed"
    pending["center_confirmed_at_utc"] = confirmed_at
    pending["confirmed_center_pose_um"] = pose
    pending["center_score"] = score
    history = state.setdefault("compass_saturation_rebases", [])
    if not isinstance(history, list):
        raise ValueError("Compass saturation rebase history is malformed")
    for item in reversed(history):
        record = as_dict(item)
        if (
            str(record.get("source_request_id") or "")
            == str(pending.get("source_request_id") or "")
            and str(record.get("center_confirmation_status") or "")
            == "pending_fresh_center_capture"
        ):
            record.update(
                {
                    "center_confirmation_status": "confirmed",
                    "center_confirmed_at_utc": confirmed_at,
                    "confirmed_center_pose_um": pose,
                    "center_score": score,
                }
            )
            break
    state["compass_saturation_rebase_pending_confirmation"] = None
    append_event(state, confirmation)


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
    sample = summarize_sample(completed_operation, initial_optimizer_exposure(state))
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


def optimizer_turn_count(state: JsonDict) -> int:
    """Count completed optimizer placements identically for every strategy."""

    return sum(
        str(as_dict(sample).get("purpose") or "") == "optimizer_measurement"
        for sample in state_samples(state)
    )


def optimizer_abort_turn_checkpoint_completed(state: JsonDict) -> bool:
    return any(
        as_dict(record).get("optimizer_turn_checkpoint_satisfied") is True
        for record in list(state.get("review_history") or [])
    )


def schedule_optimizer_turn_abort_checkpoint(state: JsonDict) -> bool:
    """Queue the shared abort popup once after 100 completed optimizer turns."""

    if str(state.get("status") or "") != "running":
        return False
    if str(state.get("phase") or "") not in {"optimizer", "block_review"}:
        return False
    if optimizer_abort_turn_checkpoint_completed(state):
        return False
    turn_count = optimizer_turn_count(state)
    if turn_count < OPTIMIZER_ABORT_TURN_THRESHOLD:
        return False
    state["review"] = {
        "kind": "abort_countdown",
        "trigger": "optimizer_turn_checkpoint",
        "turn_threshold": OPTIMIZER_ABORT_TURN_THRESHOLD,
        "turn_count": turn_count,
        "turn_definition": OPTIMIZER_TURN_DEFINITION,
        "resume_phase": str(state.get("phase") or ""),
    }
    return True


def handle_review(state: JsonDict, params: JsonDict, review: JsonDict) -> None:
    kind = str(review.get("kind") or "")
    if kind != "abort_countdown":
        raise ValueError(f"unsupported optical review kind {kind!r}")
    trigger = str(review.get("trigger") or "block_recommendation")
    if trigger not in {"block_recommendation", "optimizer_turn_checkpoint"}:
        raise ValueError(f"unsupported abort-countdown trigger {trigger!r}")

    if "review_result" in params:
        result = as_dict(params.pop("review_result"))
        if not result:
            raise ValueError("operator-abort popup returned no result")
    else:
        result = run_ui_subprocess(
            {
                "mode": "abort_countdown",
                "timeout_ms": ABORT_COUNTDOWN_MS,
                "review_context": dict(review),
                "state_summary": review_state_summary(state),
                "visualization": visualization_data(state),
            }
        )
    result = validate_abort_countdown_result(result)
    action = str(result["action"])
    turn_count = optimizer_turn_count(state)
    checkpoint_satisfied = (
        not optimizer_abort_turn_checkpoint_completed(state)
        and turn_count >= OPTIMIZER_ABORT_TURN_THRESHOLD
    )
    review_record = {
        "record_type": "optimizer_orderly_abort_countdown",
        "recorded_at_utc": utc_now_text(),
        "algorithm_id": selected_algorithm_id(state),
        "trigger": trigger,
        "block_serial": as_dict(state.get("active_block")).get("serial"),
        "optimizer_turn_count": turn_count,
        "optimizer_turn_definition": OPTIMIZER_TURN_DEFINITION,
        "optimizer_turn_checkpoint_threshold": (
            OPTIMIZER_ABORT_TURN_THRESHOLD if checkpoint_satisfied else None
        ),
        "optimizer_turn_checkpoint_satisfied": checkpoint_satisfied,
        "operator_action": action,
        "resolution": result["resolution"],
        "timeout_ms": ABORT_COUNTDOWN_MS,
        "not_an_emergency_stop": True,
        "recommendation": as_dict(state.get("pending_recommendation")),
    }
    state.setdefault("review_history", []).append(review_record)
    append_event(state, review_record)
    if action == "continue":
        if as_dict(state.get("pending_recommendation")):
            apply_recommendation(
                state,
                approval_source=(
                    "100_turn_checkpoint_countdown_timeout"
                    if trigger == "optimizer_turn_checkpoint"
                    else "three_second_countdown_timeout"
                ),
            )
        elif trigger != "optimizer_turn_checkpoint":
            raise ValueError("block-recommendation review has no pending recommendation")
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
    stage_order: tuple[str, ...] = OPTIMIZER_AXIS_ORDER,
) -> None:
    current = {
        stage: stage_position(as_dict(state["last_machine_positions_um"]), stage)
        for stage in stage_order
    }
    moves: list[JsonDict] = []
    for stage in stage_order:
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
    """Restore the saved pose with both balls' X/Z moves before Y moves."""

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


def allowed_move_stages(purpose: str) -> frozenset[str]:
    if purpose == "restore_saved_optimization_start":
        return ALLOWED_MACHINE_STAGES
    if purpose == "restore_saved_best_optimization_start":
        return ALLOWED_START_ALIGNMENT_STAGES
    return ALLOWED_ALIGNMENT_STAGES


def move_operation(stage: str, target_um: float, purpose: str) -> JsonDict:
    if stage not in ALLOWED_MACHINE_STAGES:
        raise ValueError(f"stage {stage!r} is outside the optimizer machine-stage allowlist")
    if stage not in allowed_move_stages(purpose):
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


def open_setup_ui(
    *,
    image_path: str,
    run_id: str,
    current_start_pose: JsonDict,
    current_live_readbacks: JsonDict,
    saved_pre_position: JsonDict | None,
    default_comparison_rois: JsonDict | None,
    default_comparison_roi_source: str,
    saved_best_position: JsonDict | None = None,
    best_position_unavailable_reason: str = "",
    pre_position_unavailable_reason: str = "",
) -> JsonDict:
    return run_ui_subprocess(
        {
            "mode": "setup",
            "image_path": image_path,
            "run_id": run_id,
            "current_start_pose_um": current_start_pose,
            "current_live_analog_readbacks": current_live_readbacks,
            "saved_pre_position": saved_pre_position,
            "pre_position_unavailable_reason": pre_position_unavailable_reason,
            "saved_best_position": saved_best_position,
            "best_position_unavailable_reason": best_position_unavailable_reason,
            "default_comparison_rois": default_comparison_rois,
            "default_comparison_roi_source": default_comparison_roi_source,
            "algorithm_specs": list(strategies.algorithm_specs()),
            "step_schedule_um": list(strategies.STEP_SCHEDULE_UM),
            "frames_per_sample": FRAMES_PER_SAMPLE,
            "maximum_samples": next(int(spec["maximum_samples"]) for spec in strategies.algorithm_specs()
                                    if spec.get("recommended")),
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
                str(python_root() / "cleanroom_optical_alignment.py"),
                "--ui",
                str(request_path),
                str(result_path),
            ],
            check=True,
        )
        if not result_path.is_file():
            raise ValueError("optical-alignment UI exited without a result")
        return as_dict(json.loads(result_path.read_text(encoding="utf-8")))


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
        "algorithm_implementation_version": strategies.implementation_version(selected_algorithm_id(state)),
        "block_serial": int(block.get("serial") or 0),
        "current_step_um": strategies.current_step_um(strategy_state),
        "sample_count": len(state_samples(state)),
        "optimizer_turn_count": optimizer_turn_count(state),
        "optimizer_abort_turn_threshold": OPTIMIZER_ABORT_TURN_THRESHOLD,
        "optimizer_abort_turn_checkpoint_completed": (
            optimizer_abort_turn_checkpoint_completed(state)
        ),
        "current_commanded_exposure": exposure_control.get(
            "current_commanded_exposure",
            initial_optimizer_exposure(state),
        ),
        "exposure_reduction_count": int(exposure_control.get("reduction_count") or 0),
        "score_exposure_normalization_policy": EXPOSURE_NORMALIZATION_POLICY,
        "duration_seconds": state.get("duration_seconds"),
    }


def state_queue(state: JsonDict) -> list[JsonDict]:
    queue = state.setdefault("queue", [])
    if not isinstance(queue, list):
        raise TypeError("optical state queue is malformed")
    return queue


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
        (
            "compass_saturation_rebases.json",
            list(state.get("compass_saturation_rebases") or []),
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
        raise ValueError("complete optimizer endpoint does not contain two fresh frames")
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
            initial_optimizer_exposure(state),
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
    if params.get("command") == "start_session" and not params.get("_started_optimizer_session_id"):
        return
    state_path = Path(str(params.get("state_path") or ""))
    if not state_path.is_file():
        return
    state = as_dict(json.loads(state_path.read_text(encoding="utf-8")))
    if params.get("command") == "start_session" and params.get("_started_optimizer_session_id") != state.get("session_id"):
        # Move-only, cancellation and failed setup must not append to an older
        # optimizer whose state_path happens to be reused by a direct caller.
        return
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
    if params.get("command") == "start_session" and not params.get("_started_optimizer_session_id"):
        return
    state_path = Path(str(params.get("state_path") or ""))
    if not state_path.is_file():
        return
    state = as_dict(json.loads(state_path.read_text(encoding="utf-8")))
    if params.get("command") == "start_session" and params.get("_started_optimizer_session_id") != state.get("session_id"):
        return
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
    ) != strategies.implementation_version(algorithm_id):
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
    if exact_integer(configuration.get("maximum_samples"), "configuration.maximum_samples") != strategies.max_samples(algorithm_id):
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
    validate_optimizer_settings(commanded)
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
    if (
        "compass_double_saturation_policy" in configuration
        and str(configuration.get("compass_double_saturation_policy") or "")
        != COMPASS_DOUBLE_SATURATION_POLICY
    ):
        raise ValueError(
            "persisted Compass double-saturation policy is incompatible"
        )
    if (
        "optimizer_abort_turn_threshold" in configuration
        and exact_integer(
            configuration.get("optimizer_abort_turn_threshold"),
            "configuration.optimizer_abort_turn_threshold",
        )
        != OPTIMIZER_ABORT_TURN_THRESHOLD
    ):
        raise ValueError("persisted optimizer abort-turn threshold is incompatible")
    if (
        "optimizer_turn_definition" in configuration
        and str(configuration.get("optimizer_turn_definition") or "")
        != OPTIMIZER_TURN_DEFINITION
    ):
        raise ValueError("persisted optimizer turn definition is incompatible")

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
        if initial_exposure != commanded["camera_exposure"]:
            raise ValueError("persisted initial optimizer exposure is incompatible")
        current_exposure = finite_float(
            exposure_control.get("current_commanded_exposure"),
            "exposure_control.current_commanded_exposure",
        )
        if current_exposure <= 0 or (current_exposure < MIN_OPTIMIZER_EXPOSURE and current_exposure != initial_exposure):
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
    if choice not in {START_CHOICE_CURRENT, START_CHOICE_SAVED, START_CHOICE_BEST}:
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
    if as_dict(optimization_start.get("fixed_optimizer_commanded_settings")) != commanded:
        raise ValueError("persisted optimization start commanded settings are inconsistent")
    if as_dict(optimization_start.get("comparison_roi")) != comparison_roi:
        raise ValueError("persisted optimization start comparison ROI is inconsistent")
    restore_required = optimization_start.get("restore_required")
    if not isinstance(restore_required, bool):
        raise ValueError("persisted optimization start restore flag must be boolean")
    embedded_pre = as_dict(optimization_start.get("selected_pre_position"))
    embedded_best = as_dict(optimization_start.get("selected_best_position"))
    if choice != START_CHOICE_BEST and embedded_best:
        raise ValueError("non-best start must not embed a saved best position")
    if choice == START_CHOICE_CURRENT:
        if embedded_pre:
            raise ValueError("current-position start must not embed a saved pre-position")
        if selected_start_machine_positions != invocation_positions:
            raise ValueError("current-position selection differs from its invocation readback")
        if restore_required:
            raise ValueError("current-position selection must not request startup restoration")
    elif choice == START_CHOICE_SAVED:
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
    else:
        if embedded_pre:
            raise ValueError("best-position start must not embed a saved pre-position")
        selected_best = validate_best_position_record(embedded_best, run_root, run_id)
        restore_tower_x = optimization_start.get("restore_tower_x", False)
        if not isinstance(restore_tower_x, bool):
            raise ValueError("persisted best-start X restoration policy must be boolean")
        if selected_start_machine_positions != best_start_machine_positions(
            invocation_positions, selected_best, restore_tower_x=restore_tower_x
        ):
            raise ValueError("best-position selection differs from its recorded endpoint or changes a fixed stage")
        if restore_required != machine_snapshots_differ(
            selected_start_machine_positions, invocation_positions
        ):
            raise ValueError("best-position restore flag disagrees with the fresh invocation pose")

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

    rebase_history = state.get("compass_saturation_rebases", [])
    if not isinstance(rebase_history, list):
        raise ValueError("persisted Compass saturation rebase history is malformed")
    if rebase_history and algorithm_id in strategies.ROBUST_ALGORITHM_IDS:
        raise ValueError("a robust optimizer cannot contain Compass saturation rebases")
    for index, value in enumerate(rebase_history):
        rebase = as_dict(value)
        if str(rebase.get("record_type") or "") != "compass_double_saturation_rebase":
            raise ValueError("persisted Compass saturation rebase has the wrong type")
        if str(rebase.get("policy") or "") != COMPASS_DOUBLE_SATURATION_POLICY:
            raise ValueError("persisted Compass saturation rebase has the wrong policy")
        if str(rebase.get("algorithm_id") or "") != algorithm_id:
            raise ValueError("persisted Compass saturation rebase algorithm differs")
        validated_optimizer_pose(
            as_dict(rebase.get("new_center_pose_um")),
            f"Compass saturation rebase {index} center",
        )
        if exact_integer(
            rebase.get("same_position_saturation_count"),
            f"Compass saturation rebase {index} count",
        ) < COMPASS_SATURATIONS_TO_REBASE:
            raise ValueError("persisted Compass saturation rebase count is too small")
        status_value = str(rebase.get("center_confirmation_status") or "")
        if status_value not in {"pending_fresh_center_capture", "confirmed"}:
            raise ValueError("persisted Compass saturation rebase status is invalid")
        if status_value == "confirmed":
            validated_optimizer_pose(
                as_dict(rebase.get("confirmed_center_pose_um")),
                f"Compass saturation rebase {index} confirmed center",
            )
            if finite_float(
                rebase.get("center_score"),
                f"Compass saturation rebase {index} center score",
            ) <= 0.0:
                raise ValueError(
                    "persisted Compass saturation rebase center score is nonpositive"
                )
    pending_rebase = as_dict(
        state.get("compass_saturation_rebase_pending_confirmation")
    )
    if pending_rebase:
        if not rebase_history:
            raise ValueError("pending Compass saturation rebase has no history")
        if str(pending_rebase.get("center_confirmation_status") or "") != (
            "pending_fresh_center_capture"
        ):
            raise ValueError("pending Compass saturation rebase has invalid status")
        if str(pending_rebase.get("source_request_id") or "") != str(
            as_dict(rebase_history[-1]).get("source_request_id") or ""
        ):
            raise ValueError("pending Compass saturation rebase is not the latest rebase")

    samples = state_samples(state)
    optimizer_sample_count = sum(
        str(as_dict(value).get("purpose") or "") == "optimizer_measurement"
        for value in samples
    )
    if optimizer_sample_count > strategies.max_samples(algorithm_id):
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
                    commanded["camera_exposure"]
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
        ) != strategies.implementation_version(algorithm_id):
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
    if review:
        review_trigger = str(review.get("trigger") or "block_recommendation")
        if review_trigger not in {
            "block_recommendation",
            "optimizer_turn_checkpoint",
        }:
            raise ValueError("persisted optimizer review has an invalid trigger")
        if review_trigger == "optimizer_turn_checkpoint":
            if exact_integer(
                review.get("turn_threshold"),
                "persisted optimizer review turn threshold",
            ) != OPTIMIZER_ABORT_TURN_THRESHOLD:
                raise ValueError("persisted optimizer review has the wrong threshold")
            if exact_integer(
                review.get("turn_count"),
                "persisted optimizer review turn count",
            ) < OPTIMIZER_ABORT_TURN_THRESHOLD:
                raise ValueError("persisted optimizer review was scheduled too early")
            if str(review.get("turn_definition") or "") != OPTIMIZER_TURN_DEFINITION:
                raise ValueError("persisted optimizer review uses the wrong turn definition")

    checkpoint_records = [
        as_dict(value)
        for value in list(state.get("review_history") or [])
        if as_dict(value).get("optimizer_turn_checkpoint_satisfied") is True
    ]
    if len(checkpoint_records) > 1:
        raise ValueError("optimizer 100-turn abort checkpoint was recorded more than once")
    for record in checkpoint_records:
        if exact_integer(
            record.get("optimizer_turn_checkpoint_threshold"),
            "optimizer review checkpoint threshold",
        ) != OPTIMIZER_ABORT_TURN_THRESHOLD:
            raise ValueError("optimizer review history has the wrong checkpoint threshold")
        if exact_integer(
            record.get("optimizer_turn_count"),
            "optimizer review checkpoint turn count",
        ) < OPTIMIZER_ABORT_TURN_THRESHOLD:
            raise ValueError("optimizer review history satisfied the checkpoint too early")
        if str(record.get("optimizer_turn_definition") or "") != OPTIMIZER_TURN_DEFINITION:
            raise ValueError("optimizer review history uses the wrong turn definition")

    for operation_value in [*state_queue(state), state.get("pending_operation")]:
        operation = as_dict(operation_value)
        if not operation:
            continue
        kind = str(operation.get("kind") or "")
        if kind == "move":
            stage = str(operation.get("stage") or "")
            if stage not in ALLOWED_MACHINE_STAGES:
                raise ValueError("persisted move uses a stage outside the allowlist")
            if stage not in allowed_move_stages(str(operation.get("purpose") or "")):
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
    if choice not in {START_CHOICE_CURRENT, START_CHOICE_SAVED, START_CHOICE_BEST}:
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
    validate_optimizer_settings(fixed)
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


def validate_best_position_record(value: JsonDict, run_root: Path, run_id: str) -> JsonDict:
    """Validate a published endpoint, including its immutable source evidence.

    The pointer is published only after the finalist winner has been measured
    again and its final pose read back. Raw highest observed samples are never
    startup targets. Keep a copy in the new attempt so later publications cannot
    silently change an already chosen target.
    """
    if exact_integer(value.get("schema_version"), "best.schema_version") != SCHEMA_VERSION:
        raise ValueError("saved best position uses an incompatible schema")
    if value.get("record_type") != BEST_POSITION_RECORD_TYPE:
        raise ValueError("saved best position has the wrong record type")
    if required_text(value, "run_id") != run_id:
        raise ValueError("saved best position belongs to another run")
    session_id = required_text(value, "source_session_id")
    if Path(session_id).name != session_id or session_id in {".", ".."}:
        raise ValueError("saved best position has an invalid source session")
    parsed_utc_datetime(value.get("recorded_at_utc"), "best.recorded_at_utc")
    parsed_utc_datetime(value.get("completed_at_utc"), "best.completed_at_utc")
    strategies.require_algorithm_id(value.get("algorithm_id"))
    machine = validated_machine_positions_snapshot(
        as_dict(value.get("machine_positions_um")), "best.machine_positions_um"
    )
    pose = validated_optimizer_pose(as_dict(value.get("optimizer_axis_pose_um")), "best.pose")
    if stage_pose(machine) != pose:
        raise ValueError("saved best position pose disagrees with its machine snapshot")
    score = as_dict(value.get("score"))
    if finite_float(score.get("value"), "best.score") <= 0:
        raise ValueError("saved best position must have a positive measured score")
    for field in ("scaled_mad", "standard_error"):
        if finite_float(score.get(field), f"best.{field}") < 0:
            raise ValueError("saved best position has negative uncertainty")
    endpoint_path = run_root / "procedures" / PROCEDURE_TYPE / session_id / FINAL_ENDPOINT_SCORE_FILENAME
    if not endpoint_path.resolve().is_relative_to(run_root.resolve()):
        raise ValueError("saved best position source lies outside its run")
    if Path(required_text(value, "source_final_endpoint_record_path")).resolve() != endpoint_path.resolve():
        raise ValueError("saved best position source lies outside its run procedure")
    endpoint = load_json_object_if_present(endpoint_path)
    if not endpoint:
        raise ValueError("saved best position source endpoint is missing")
    if (endpoint.get("score_definition_version") != SCORE_DEFINITION_VERSION
            or endpoint.get("primary_score_id") != PRIMARY_SCORE_ID
            or endpoint.get("score_exposure_normalization_policy") != EXPOSURE_NORMALIZATION_POLICY):
        raise ValueError("saved best position source has an incompatible scoring contract")
    frames = [as_dict(frame) for frame in list(endpoint.get("frames") or [])]
    if len(frames) != FINAL_ENDPOINT_FRAME_COUNT or any(
        as_dict(frame.get("analysis")).get("measurement_valid") is not True for frame in frames
    ):
        raise ValueError("saved best position source lacks valid endpoint frames")
    if as_dict(frames[-1].get("machine_positions_um")) != machine:
        raise ValueError("saved best position differs from its last measured frame")
    verification = as_dict(endpoint.get("final_pose_verification"))
    if verification.get("intended_outcome") != "complete":
        raise ValueError("saved best position source is not a completed endpoint")
    if validated_optimizer_pose(as_dict(verification.get("observed_pose")), "best.final_readback") != pose:
        raise ValueError("saved best position differs from its final pose readback")
    requested = validated_optimizer_pose(as_dict(verification.get("requested_pose")), "best.final_target")
    if any(not position_is_within_tolerance(pose[stage], requested[stage]) for stage in OPTIMIZER_AXIS_ORDER):
        raise ValueError("saved best position source missed its final target")
    expected = run_best_position_record({
        "status": "complete", "phase": "complete", "run_id": run_id,
        "session_id": session_id, "completed_at_utc": value["completed_at_utc"],
        "selection": {"algorithm_id": value["algorithm_id"]},
        "final_endpoint_score": endpoint, "last_machine_positions_um": machine,
        "evidence_dir": str(endpoint_path.parent),
        "exposure_control": endpoint.get("exposure_control"),
        "comparison_roi": endpoint.get("comparison_roi"),
    })
    if value != expected:
        raise ValueError("saved best position disagrees with its final endpoint evidence")
    return copy.deepcopy(expected)


def load_run_best_position(run_root: Path, run_id: str) -> JsonDict | None:
    value = load_json_object_if_present(run_best_position_path(run_root))
    return None if value is None else validate_best_position_record(value, run_root, run_id)


def start_alignment_pose(machine_positions: JsonDict) -> JsonDict:
    """Tower X/Z first, then both Y targets, using the saved machine coordinates."""
    return {
        stage: stage_position(machine_positions, stage)
        for stage in START_RESTORE_ALIGNMENT_STAGE_ORDER
    }


def validated_start_alignment_pose(value: JsonDict, label: str) -> JsonDict:
    if set(value) != ALLOWED_START_ALIGNMENT_STAGES:
        raise ValueError(f"{label} has the wrong startup tower axes")
    return {
        stage: finite_float(value.get(stage), f"{label}.{stage}")
        for stage in START_RESTORE_ALIGNMENT_STAGE_ORDER
    }


def best_start_machine_positions(
    invocation: JsonDict, best: JsonDict, *, restore_tower_x: bool = True
) -> JsonDict:
    """Restore saved tower XYZ while preserving the current camera and zoom.

    Existing session records without the X-restoration policy retain their
    originally selected four-axis target when reloaded.
    """
    result = copy.deepcopy(invocation)
    pose = (
        start_alignment_pose(as_dict(best.get("machine_positions_um")))
        if restore_tower_x
        else validated_optimizer_pose(as_dict(best.get("optimizer_axis_pose_um")), "best start")
    )
    for stage, target in pose.items():
        group, field = STAGE_TO_POSITION_FIELD[stage]
        result[group][field] = target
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
        "fixed_optimizer_commanded_settings": initial_optimizer_settings(state),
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
    saved_best_position: JsonDict | None = None,
) -> str:
    choice = required_text(setup_result, "start_choice")
    if choice not in {START_CHOICE_CURRENT, START_CHOICE_SAVED, START_CHOICE_BEST}:
        raise ValueError("start_choice must be current, saved, or best")
    if choice == START_CHOICE_BEST and not saved_best_position:
        raise ValueError("no valid best position from a successful previous optimizer run is available")
    if choice == START_CHOICE_SAVED and not saved_pre_position:
        raise ValueError("last run's starting position was selected but no valid saved start is available")
    return choice


def validate_optimizer_settings(settings: JsonDict) -> JsonDict:
    if set(settings) != set(FIXED_OPTIMIZER_COMMANDED_SETTINGS):
        raise ValueError("optimizer settings must contain exposure and all three illumination channels")
    values = {key: finite_float(value, f"optimizer settings.{key}") for key, value in settings.items()}
    if values["camera_exposure"] <= 0 or any(values[key] != 0.0 for key in ("illu_coax", "illu_1", "illu_2")):
        raise ValueError("optimizer settings require positive exposure and illumination off")
    return values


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
    return validate_optimizer_settings(result)


def analog_readbacks_from_params(params: JsonDict) -> JsonDict:
    result: JsonDict = {}
    for value_key, time_key in ANALOG_FIELDS:
        result[value_key] = finite_float(params.get(value_key), value_key)
        result[time_key] = finite_float(params.get(time_key), time_key)
    return validated_analog_readbacks(result, "analog readbacks")


def software_provenance(algorithm_id: str | None = None) -> JsonDict:
    """Identify the deployed optical program and its extracted source components."""
    module_path = Path(__file__).resolve()
    strategy_path = Path(strategies.__file__).resolve()
    deployment_root = python_root()
    component_paths = (
        module_path,
        strategy_path,
        strategy_path.with_name("optical_robust.py"),
        *(Path(component.__file__).resolve() for component in (
            optical_contracts, optical_scoring, optical_dialogs, artifacts, paths,
        )),
    )
    return {
        "python_module": module_path.name,
        "python_module_sha256": sha256_file(module_path),
        "strategy_module": strategy_path.name,
        "strategy_module_sha256": sha256_file(strategy_path),
        "component_source_sha256": {
            path.relative_to(deployment_root).as_posix(): sha256_file(path)
            for path in sorted(component_paths)
        },
        "strategy_implementation_version": (
            strategies.implementation_version(algorithm_id)
            if algorithm_id is not None else strategies.IMPLEMENTATION_VERSION
        ),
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


def require_schema(params: JsonDict) -> int:
    requested = exact_integer(params.get("schema_version"), "schema_version")
    if requested != SCHEMA_VERSION:
        raise ValueError(
            f"schema_version must be {SCHEMA_VERSION}; legacy optical schemas are retired"
        )
    return requested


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


if __name__ == "__main__":  # pragma: no cover - interactive boundary.
    if len(sys.argv) == 4 and sys.argv[1] == "--ui":
        request_path = Path(sys.argv[2])
        result_path = Path(sys.argv[3])
        request = as_dict(json.loads(request_path.read_text(encoding="utf-8")))
        result_path.write_text(json.dumps(run_ui(request), indent=2), encoding="utf-8")
    else:
        print(json.dumps(dispatch(as_dict(json.loads(sys.stdin.read() or "{}"))), indent=2))
