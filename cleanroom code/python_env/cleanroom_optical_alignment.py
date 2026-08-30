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
import hashlib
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

import cleanroom_optical_strategies as strategies

try:  # pragma: no cover - available only in the machine TMPython environment.
    from tmpython.statement import TMPythonStatementJ
except ModuleNotFoundError:  # pragma: no cover - repository-test fallback.

    class TMPythonStatementJ:  # type: ignore[no-redef]
        pass


JsonDict = dict[str, Any]

SCHEMA_VERSION = 7
SCORE_DEFINITION_VERSION = 2
PRIMARY_SCORE_ID = "positive_local_highpass_residual_fraction"
BRIGHTNESS_EXCESS_SCORE_ID = "border_median_positive_excess_mean_graylevel"
FRAMES_PER_SAMPLE = strategies.FRAMES_PER_SAMPLE
OPTIMIZER_INITIAL_STEP_UM = strategies.STEP_SCHEDULE_UM[0]
OPTIMIZER_MIN_STEP_UM = strategies.STEP_SCHEDULE_UM[-1]
OPTIMIZER_AXIS_ORDER = (
    "Align_Z1",
    "Align_Y1",
    "Align_Z2",
    "Align_Y2",
)
ALLOWED_ALIGNMENT_STAGES = frozenset(OPTIMIZER_AXIS_ORDER)
STAGE_TO_POSITION_FIELD = {
    "Align_Z1": ("tower_1", "machine_z_um"),
    "Align_Y1": ("tower_1", "machine_y_um"),
    "Align_Z2": ("tower_2", "machine_z_um"),
    "Align_Y2": ("tower_2", "machine_y_um"),
}
ATOMIC_REPLACE_ATTEMPTS = 20
ATOMIC_REPLACE_RETRY_SECONDS = 0.05
MIN_ROI_SIZE_PX = 8.0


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
    machine_positions = machine_positions_from_params(params)
    image = read_gray(image_path)
    setup_result = as_dict(params.get("setup_result")) or open_setup_ui(
        image_path=str(image_path)
    )
    if bool(setup_result.get("cancelled")):
        return response("cancelled", "operator cancelled before optical motion")

    algorithm_id = strategies.require_algorithm_id(setup_result.get("algorithm_id"))
    rois = validate_rois(as_dict(setup_result.get("rois")), image.shape)
    session_id = (
        datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
        + "_"
        + uuid.uuid4().hex[:8]
    )
    evidence_root = Path(
        str(
            params.get("evidence_root_dir")
            or image_path.parent / "cleanroom_optical_alignment"
        )
    )
    evidence_dir = evidence_root / session_id
    (evidence_dir / "frames").mkdir(parents=True, exist_ok=False)
    initial_pose = stage_pose(machine_positions)
    strategy_seed = uuid.uuid4().hex
    state: JsonDict = {
        "schema_version": SCHEMA_VERSION,
        "record_type": "cleanroom_optical_optimization_session",
        "session_id": session_id,
        "started_at_utc": utc_now_text(),
        "status": "running",
        "phase": "optimizer",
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
            "brightness_excess_score_id": BRIGHTNESS_EXCESS_SCORE_ID,
        },
        "image_width": int(image.shape[1]),
        "image_height": int(image.shape[0]),
        "rois": rois,
        "original_machine_positions_um": machine_positions,
        "last_machine_positions_um": machine_positions,
        "optimizer_origin_pose": initial_pose,
        "accepted_center_pose": initial_pose,
        "accepted_center_score": None,
        "best_observed_pose": initial_pose,
        "best_observed_score": None,
        "best_observed_image_path": None,
        "best_confirmed_pose": initial_pose,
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
        "evidence_dir": str(evidence_dir),
        "final_history_reviewed": False,
        "final_pose_verification": None,
    }
    persist_state(state, params)
    append_event(
        state,
        {
            "record_type": "session_started",
            "recorded_at_utc": utc_now_text(),
            "session_id": session_id,
            "algorithm_id": algorithm_id,
            "configuration": state["configuration"],
            "original_pose": initial_pose,
        },
    )
    return response(
        "loop",
        f"{algorithm_display_name(algorithm_id)} selected; begin the first measured block",
        session_id=session_id,
        algorithm_id=algorithm_id,
        rois=rois,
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
        if phase == "optimizer":
            drive_optimizer(state)
            persist_state(state, params)
            continue
        if phase == "block_review":
            state["review"] = {"kind": "block"}
            continue
        if phase == "final_pose_review":
            handle_final_pose_review(state, params)
            persist_state(state, params)
            continue
        if phase == "final_pose_failed":
            raise RuntimeError(
                "operator rejected the final pose readback; no recovery motion was attempted"
            )
        if phase == "complete":
            if not bool(state.get("final_history_reviewed")):
                state["review"] = {"kind": "final_history"}
                continue
            state["status"] = "complete"
            state["completed_at_utc"] = utc_now_text()
            persist_state(state, params)
            return response(
                "complete",
                "optical optimization finished at the best confirmed pose",
                session_id=state["session_id"],
                best_score=state.get("best_confirmed_score"),
                best_pose=state.get("best_confirmed_pose"),
                evidence_dir=state["evidence_dir"],
                **response_context(state),
            )
        if phase == "cancelled":
            state["status"] = "cancelled"
            state["completed_at_utc"] = utc_now_text()
            persist_state(state, params)
            return response(
                "cancelled",
                "optical optimization cancelled and restored to the original pose",
                session_id=state["session_id"],
                evidence_dir=state["evidence_dir"],
                **response_context(state),
            )
        raise ValueError(f"optical state has no operation for phase {phase!r}")


def drive_optimizer(state: JsonDict) -> None:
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
    if stage not in ALLOWED_ALIGNMENT_STAGES:
        raise ValueError("pending move uses a stage outside the optical allowlist")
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
        "target_match_policy": "diagnostic_only_until_machine_tolerance_is_commissioned",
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
    image_path = resolved_image_path(params)
    actual_positions = machine_positions_from_params(params)
    analysis = analyze_optical_frame(read_gray(image_path), as_dict(state["rois"]))
    frame_index = int(state.get("frame_counter") or 0) + 1
    state["frame_counter"] = frame_index
    saved_path = evidence_frame_path(
        state, frame_index, str(pending.get("purpose") or "sample")
    )
    shutil.copy2(image_path, saved_path)
    source_hash = sha256_file(image_path)
    saved_hash = sha256_file(saved_path)
    if source_hash != saved_hash:
        raise ValueError("saved optical evidence frame differs from its source image")
    frame_record = {
        "record_type": "optical_frame",
        "recorded_at_utc": utc_now_text(),
        "purpose": pending.get("purpose"),
        "meta": as_dict(pending.get("meta")),
        "source_image_sha256": source_hash,
        "saved_image_path": str(saved_path),
        "saved_image_sha256": saved_hash,
        "machine_positions_um": actual_positions,
        "analysis": analysis,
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
            brightness_excess_score=float(analysis["brightness_excess_score"]),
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
        f"two-frame measured light score {float(summary['grating_score']):.6f}",
        grating_score=summary["grating_score"],
        grating_score_mad=summary["grating_score_mad"],
        brightness_excess_score=summary["brightness_excess_score"],
        brightness_excess_score_mad=summary["brightness_excess_score_mad"],
        best_observed_score=state.get("best_observed_score"),
        best_confirmed_score=state.get("best_confirmed_score"),
        **response_context(state),
    )


def summarize_sample(operation: JsonDict) -> JsonDict:
    frames = [as_dict(value) for value in list(operation.get("frames") or [])]
    if len(frames) != FRAMES_PER_SAMPLE:
        raise ValueError("an optical sample requires exactly two fresh frames")
    scores = [float(as_dict(frame["analysis"])["grating_score"]) for frame in frames]
    median_score = float(statistics.median(scores))
    mad = float(statistics.median(abs(score - median_score) for score in scores))
    brightness_scores = [
        float(as_dict(frame["analysis"])["brightness_excess_score"])
        for frame in frames
    ]
    brightness_median = float(statistics.median(brightness_scores))
    brightness_mad = float(
        statistics.median(abs(score - brightness_median) for score in brightness_scores)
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
    return {
        "record_type": "optical_sample",
        "recorded_at_utc": utc_now_text(),
        "purpose": operation.get("purpose"),
        "meta": as_dict(operation.get("meta")),
        "frame_count": len(frames),
        "grating_score": median_score,
        "grating_score_mad": mad,
        "brightness_excess_score": brightness_median,
        "brightness_excess_score_mad": brightness_mad,
        "representative_image_path": representative.get("saved_image_path"),
        "representative_image_sha256": representative.get("saved_image_sha256"),
        "machine_positions_um": representative.get("machine_positions_um"),
        "measured_pose": measured_pose,
        "frames": frames,
    }


def handle_completed_sample(state: JsonDict, sample: JsonDict) -> None:
    if str(sample.get("purpose") or "") != "optimizer_measurement":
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
        "pose": pose,
        "sample_sequence": len(state_samples(state)),
        "representative_image_path": sample.get("representative_image_path"),
    }
    strategies.add_observation(block, observation)
    update_best_observed(state, sample)
    if (
        state.get("best_confirmed_score") is None
        and str(request.get("role")) in {"center_before", "model_center_before"}
    ):
        score = float(sample["grating_score"])
        state["accepted_center_pose"] = pose
        state["accepted_center_score"] = score
        state["best_confirmed_pose"] = pose
        state["best_confirmed_score"] = score
    state["phase"] = "optimizer"


def handle_review(state: JsonDict, params: JsonDict, review: JsonDict) -> None:
    kind = str(review.get("kind") or "")
    if kind == "final_history":
        injected = as_dict(params.get("review_result"))
        if injected:
            params["review_result"] = None
        else:
            run_ui_subprocess(
                {
                    "mode": "review",
                    "kind": "final_history",
                    "state_summary": review_state_summary(state),
                    "visualization": visualization_data(state),
                }
            )
        state["final_history_reviewed"] = True
        state["phase"] = "complete"
        return
    if kind != "block":
        raise ValueError(f"unsupported optical review kind {kind!r}")

    injected = as_dict(params.get("review_result"))
    if injected:
        params["review_result"] = None
        result = injected
    else:
        result = run_ui_subprocess(
            {
                "mode": "review",
                "kind": "block",
                "state_summary": review_state_summary(state),
                "visualization": visualization_data(state),
            }
        )
    action = str(result.get("action") or "cancel")
    review_record = {
        "record_type": "optimizer_block_review",
        "recorded_at_utc": utc_now_text(),
        "algorithm_id": selected_algorithm_id(state),
        "block_serial": as_dict(state.get("active_block")).get("serial"),
        "operator_action": action,
        "recommendation": as_dict(state.get("pending_recommendation")),
    }
    state.setdefault("review_history", []).append(review_record)
    append_event(state, review_record)
    if action == "approve":
        apply_recommendation(state)
        return
    if action == "finish":
        clear_pending_decision(state)
        schedule_final_pose_verification(
            state,
            as_dict(state["best_confirmed_pose"]),
            purpose="operator_finish_at_confirmed_best",
            outcome="complete",
        )
        return
    clear_pending_decision(state)
    schedule_final_pose_verification(
        state,
        stage_pose(as_dict(state["original_machine_positions_um"])),
        purpose="cancel_restore_original_post_placement_pose",
        outcome="cancelled",
    )


def apply_recommendation(state: JsonDict) -> None:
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
    if action in {"refine", "repeat", "escalate"}:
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
        schedule_final_pose_verification(
            state,
            as_dict(state["best_confirmed_pose"]),
            purpose="approve_optimizer_stop_at_confirmed_best",
            outcome="complete",
        )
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
        if abs(target - float(current[stage])) <= 1e-12:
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


def schedule_final_pose_verification(
    state: JsonDict,
    target_pose: JsonDict,
    *,
    purpose: str,
    outcome: str,
) -> None:
    """Move to a final pose, then require an explicit readback review.

    No numerical target tolerance is assumed because none has been commissioned
    for these four stages.  The review is a real completion gate: rejecting it
    enters the YASE error path with zero proposed moves.
    """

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
        "operator_confirmed": None,
    }
    schedule_pose_moves(
        state,
        requested,
        purpose=purpose,
        phase_after="final_pose_review",
    )


def record_final_pose_readback(state: JsonDict) -> JsonDict:
    verification = as_dict(state.get("final_pose_verification"))
    if not verification:
        raise ValueError("final pose review has no verification record")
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


def handle_final_pose_review(state: JsonDict, params: JsonDict) -> None:
    verification = record_final_pose_readback(state)
    injected = as_dict(params.get("review_result"))
    if injected:
        params["review_result"] = None
        result = injected
    else:
        result = run_ui_subprocess(
            {"mode": "pose_verification", "verification": verification}
        )
    action = str(result.get("action") or "reject")
    verification["reviewed_at_utc"] = utc_now_text()
    verification["operator_action"] = action
    append_event(
        state,
        {
            "record_type": "final_pose_readback_review",
            "recorded_at_utc": utc_now_text(),
            "action": action,
            "verification": verification,
        },
    )
    if action == "confirm":
        verification["operator_confirmed"] = True
        state["phase"] = str(verification["intended_outcome"])
        return
    if action == "reject":
        verification["operator_confirmed"] = False
        state["status"] = "error"
        state["phase"] = "final_pose_failed"
        return
    raise ValueError("final pose review action must be confirm or reject")


def sample_operation(purpose: str, *, meta: JsonDict | None = None) -> JsonDict:
    return {
        "kind": "sample",
        "purpose": purpose,
        "meta": meta or {},
        "frame_count": 0,
        "frames": [],
    }


def move_operation(stage: str, target_um: float, purpose: str) -> JsonDict:
    if stage not in ALLOWED_ALIGNMENT_STAGES:
        raise ValueError(f"stage {stage!r} is outside the optical-alignment allowlist")
    target = finite_float(target_um, "target_um")
    return {
        "kind": "move",
        "stage": stage,
        "target_um": target,
        "purpose": purpose,
        "sample_after": False,
        "status": f"{purpose}: {stage} -> {target:.3f} um",
    }


def analyze_optical_frame(gray: Any, rois: JsonDict) -> JsonDict:
    import numpy as np

    grating = detect_bright_blob(gray, as_dict(rois["grating_spot_roi"]))
    return {
        "grating_detection": grating,
        "grating_score": float(grating["luminosity_score"]),
        "brightness_excess_score": float(grating["brightness_excess_score"]),
        "score_definition_version": SCORE_DEFINITION_VERSION,
        "primary_score_id": PRIMARY_SCORE_ID,
        "brightness_excess_score_id": BRIGHTNESS_EXCESS_SCORE_ID,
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
    score = float(np.sum(np.maximum(residual, 0.0))) / float(roi_area * 255.0)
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
    brightness_excess_score = float(
        np.mean(np.maximum(crop - local_background, 0.0))
    )
    if best is None:
        return {
            "presence": "absent",
            "center_x": None,
            "center_y": None,
            "area_px": 0,
            "luminosity_score": score,
            "brightness_excess_score": brightness_excess_score,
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
        "luminosity_score": score,
        "brightness_excess_score": brightness_excess_score,
        "local_background": local_background,
        "saturated_fraction": float(np.mean(crop >= 255.0)),
        "noise": noise,
        "threshold": threshold,
    }


def update_best_observed(state: JsonDict, sample: JsonDict) -> None:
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
        offsets = {
            "z1_um": float(pose["Align_Z1"]) - float(origin["Align_Z1"]),
            "y1_um": float(pose["Align_Y1"]) - float(origin["Align_Y1"]),
            "z2_um": float(pose["Align_Z2"]) - float(origin["Align_Z2"]),
            "y2_um": float(pose["Align_Y2"]) - float(origin["Align_Y2"]),
        }
        visits.append(
            {
                "sequence": sequence,
                "score": float(sample.get("grating_score") or 0.0),
                "mad": float(sample.get("grating_score_mad") or 0.0),
                "role": str(request.get("role") or sample.get("purpose") or "sample"),
                "movement_class": str(
                    request.get("movement_class")
                    or strategies.classify_offset(list(request.get("offset") or [0, 0, 0, 0]))
                ),
                "block_serial": int(meta.get("block_serial") or 0),
                "block_kind": str(meta.get("block_kind") or ""),
                "step_um": float(meta.get("step_um") or OPTIMIZER_MIN_STEP_UM),
                "projected_x_um": 3.0 * offsets["z2_um"] + offsets["z1_um"],
                "projected_y_um": 3.0 * offsets["y2_um"] + offsets["y1_um"],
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
    return {
        "coordinate_system": "machine_offsets_from_optical_start_um",
        "projection": {
            "horizontal": "3*Z2 + Z1",
            "vertical": "3*Y2 + Y1",
        },
        "visits": visits,
        "current_visits": current,
        "draw_cells": draw_cells,
        "movement_class_counts": counts,
        "score_low": min(scores) if scores else 0.0,
        "score_high": max(scores) if scores else 0.0,
        "recommendation": as_dict(state.get("pending_recommendation")),
        "algorithm_id": selected_algorithm_id(state),
        "algorithm_name": algorithm_display_name(selected_algorithm_id(state)),
        "current_step_um": strategies.current_step_um(as_dict(state["strategy_state"])),
        "sample_count": len(visits),
        "maximum_samples": strategies.MAX_SAMPLES,
    }


def history_overlay_plot_data(state: JsonDict) -> JsonDict:
    data = visualization_data(state)
    return {
        "coordinate_system": data["coordinate_system"],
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
    }


def open_setup_ui(*, image_path: str) -> JsonDict:
    return run_ui_subprocess(
        {
            "mode": "setup",
            "image_path": image_path,
            "algorithm_specs": list(strategies.algorithm_specs()),
            "step_schedule_um": list(strategies.STEP_SCHEDULE_UM),
            "frames_per_sample": FRAMES_PER_SAMPLE,
            "maximum_samples": strategies.MAX_SAMPLES,
        }
    )


def run_ui_subprocess(request: JsonDict) -> JsonDict:
    with tempfile.TemporaryDirectory(prefix="cleanroom_optical_ui_") as temp_dir:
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
    if mode == "pose_verification":
        return run_pose_verification_ui(request)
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
    selected_label = tk.StringVar(value="")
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
    ttk.Label(panel, text="2. Draw one ROI around the grating light", font=("TkDefaultFont", 11, "bold")).pack(anchor="w")
    ttk.Label(
        panel,
        text=(
            f"Fixed schedule: {', '.join(f'{value:g}' for value in request.get('step_schedule_um') or [])} um\n"
            f"{int(request.get('frames_per_sample') or 0)} fresh frames/sample; "
            f"{int(request.get('maximum_samples') or 0)} sample ceiling\n"
            f"Motion objective: {request.get('primary_score_id')}\n"
            f"Also recorded: {request.get('brightness_excess_score_id')}\n"
            "Machine X stays fixed. Multi-axis candidates are executed one allowed stage at a time."
        ),
        justify="left",
        wraplength=310,
        foreground="#555555",
    ).pack(anchor="w", pady=(4, 10))

    boxes: list[tuple[float, float, float, float]] = []
    drag_start: tuple[float, float] | None = None
    active_rectangle: int | None = None
    start_button: Any = None

    def selected_algorithm() -> str:
        return display_to_id.get(selected_label.get(), "")

    def update_start_state(*_args: Any) -> None:
        if start_button is not None:
            start_button.configure(
                state="normal" if selected_algorithm() and len(boxes) == 1 else "disabled"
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
        nonlocal drag_start, active_rectangle
        boxes.clear()
        canvas.delete("roi")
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

    def submit() -> None:
        if not selected_algorithm() or len(boxes) != 1:
            messagebox.showerror("Selection required", "Choose an algorithm and draw one valid grating ROI.")
            return
        result.clear()
        result.update(
            {
                "cancelled": False,
                "algorithm_id": selected_algorithm(),
                "rois": {
                    "grating_spot_roi": dict(zip(("x1", "y1", "x2", "y2"), boxes[0]))
                },
            }
        )
        root.destroy()

    chooser.bind("<<ComboboxSelected>>", selection_changed)
    canvas.bind("<ButtonPress-1>", press)
    canvas.bind("<B1-Motion>", drag)
    canvas.bind("<ButtonRelease-1>", release)
    ttk.Button(panel, text="Reset ROI", command=reset).pack(fill="x", pady=4)
    start_button = ttk.Button(panel, text="Start selected optimizer", command=submit, state="disabled")
    start_button.pack(fill="x", pady=(12, 4))
    ttk.Button(panel, text="Cancel", command=root.destroy).pack(fill="x", pady=4)
    root.protocol("WM_DELETE_WINDOW", root.destroy)
    root.mainloop()
    return result


def run_review_ui(request: JsonDict) -> JsonDict:
    import tkinter as tk
    from tkinter import ttk

    summary = as_dict(request.get("state_summary"))
    visual = as_dict(request.get("visualization"))
    final = str(request.get("kind") or "") == "final_history"
    root = tk.Tk()
    root.title("Optical optimizer - final history" if final else "Optical optimizer - block review")
    root.geometry("1280x900")
    root.lift()
    root.attributes("-topmost", True)
    root.after(200, lambda: root.attributes("-topmost", False))
    result: JsonDict = {"action": "close" if final else "cancel"}

    panel = ttk.Frame(root, padding=10)
    panel.pack(fill="both", expand=True)
    ttk.Label(
        panel,
        text=str(summary.get("algorithm_name") or "Optical optimizer"),
        font=("TkDefaultFont", 13, "bold"),
    ).pack(anchor="w")
    recommendation = as_dict(summary.get("recommendation"))
    if final:
        status_text = (
            f"Final confirmed score: {format_optional(summary.get('best_confirmed_score'))}    "
            f"Samples: {int(summary.get('sample_count') or 0)}/{int(summary.get('maximum_samples') or 0)}"
        )
    else:
        status_text = (
            f"Block {int(summary.get('block_serial') or 0)} ({summary.get('block_kind')}) at "
            f"{float(summary.get('step_um') or 0):g} um\n"
            f"Recommendation: {str(recommendation.get('action') or '').upper()} - "
            f"{recommendation.get('reason') or ''}\n"
            f"Gain {float(recommendation.get('gain') or 0):.6g}; threshold "
            f"{float(recommendation.get('threshold') or 0):.6g}; confirmed best "
            f"{format_optional(summary.get('best_confirmed_score'))}"
        )
    ttk.Label(panel, text=status_text, justify="left", wraplength=1200).pack(anchor="w", pady=(4, 8))

    notebook = ttk.Notebook(panel)
    notebook.pack(fill="both", expand=True)
    current_tab = ttk.Frame(notebook)
    history_tab = ttk.Frame(notebook)
    slices_tab = ttk.Frame(notebook)
    score_tab = ttk.Frame(notebook)
    notebook.add(current_tab, text="Current measured 4D block")
    notebook.add(history_tab, text="Accumulated measured history")
    notebook.add(slices_tab, text="Measured Z/Y slices")
    notebook.add(score_tab, text="Score and four stages")

    draw_projected_map(current_tab, list(visual.get("current_visits") or []), "CURRENT MEASURED 4D BLOCK")
    draw_projected_map(history_tab, list(visual.get("draw_cells") or []), "ACCUMULATED MEASURED 4D HISTORY")
    draw_slices(slices_tab, list(visual.get("visits") or []))
    draw_score_history(score_tab, list(visual.get("visits") or []))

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


def run_pose_verification_ui(request: JsonDict) -> JsonDict:
    import tkinter as tk
    from tkinter import ttk

    verification = as_dict(request.get("verification"))
    requested = as_dict(verification.get("requested_pose"))
    observed = as_dict(verification.get("observed_pose"))
    errors = as_dict(verification.get("error_um"))
    root = tk.Tk()
    root.title("Optical optimizer - verify final readback")
    root.geometry("760x390")
    root.lift()
    root.attributes("-topmost", True)
    root.after(200, lambda: root.attributes("-topmost", False))
    result: JsonDict = {"action": "reject"}
    panel = ttk.Frame(root, padding=14)
    panel.pack(fill="both", expand=True)
    ttk.Label(
        panel,
        text="Final pose requires operator verification",
        font=("TkDefaultFont", 13, "bold"),
    ).pack(anchor="w")
    ttk.Label(
        panel,
        text=(
            "These are fresh machine readbacks after the final commanded move. "
            "No uncommissioned numerical tolerance is being assumed. Confirm only "
            "if these readbacks represent the intended final/restored pose."
        ),
        wraplength=720,
        justify="left",
    ).pack(anchor="w", pady=(6, 12))
    table = ttk.Treeview(
        panel,
        columns=("stage", "requested", "observed", "error"),
        show="headings",
        height=4,
    )
    for key, label, width in (
        ("stage", "Stage", 110),
        ("requested", "Requested (um)", 180),
        ("observed", "Readback (um)", 180),
        ("error", "Readback - requested (um)", 220),
    ):
        table.heading(key, text=label)
        table.column(key, anchor="e" if key != "stage" else "w", width=width)
    for stage in OPTIMIZER_AXIS_ORDER:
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
        text="Rows are ordered Align_Z1, Align_Y1, Align_Z2, Align_Y2. Machine X was not moved.",
    ).pack(anchor="w", pady=(8, 12))

    def choose(action: str) -> None:
        result["action"] = action
        root.destroy()

    buttons = ttk.Frame(panel)
    buttons.pack(fill="x")
    ttk.Button(
        buttons,
        text="Confirm final readback",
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


def draw_projected_map(parent: Any, values: list[Any], title: str) -> None:
    import tkinter as tk

    visits = [as_dict(value) for value in values]
    canvas = tk.Canvas(parent, width=900, height=650, bg="#10141c", highlightthickness=0)
    canvas.pack(fill="both", expand=True, padx=5, pady=5)
    canvas.create_text(14, 12, text=title, fill="#f3f6fb", anchor="nw", font=("TkDefaultFont", 10, "bold"))
    canvas.create_text(14, 34, text="x = 3*Z2 + Z1; y = 3*Y2 + Y1. Blank space is unmeasured.", fill="#aeb9c9", anchor="nw")
    if not visits:
        canvas.create_text(450, 320, text="No measured points", fill="#aaaaaa")
        return
    xs = [float(value.get("projected_x_um") or 0.0) for value in visits]
    ys = [float(value.get("projected_y_um") or 0.0) for value in visits]
    scores = [float(value.get("score") or 0.0) for value in visits]
    span_x = max(max(xs) - min(xs), 0.2)
    span_y = max(max(ys) - min(ys), 0.2)
    low, high = min(scores), max(scores)
    hit_regions: list[tuple[tuple[float, float, float, float], str]] = []
    for draw_index, visit in enumerate(visits, start=1):
        x = 70 + 760 * (float(visit.get("projected_x_um") or 0.0) - min(xs)) / span_x
        y = 570 - 490 * (float(visit.get("projected_y_um") or 0.0) - min(ys)) / span_y
        step = max(0.1, float(visit.get("step_um") or 0.1))
        size = max(4.0, min(22.0, 5.0 + 5.0 * math.log2(step / 0.1 + 1.0)))
        color = heatmap_score_color(float(visit.get("score") or 0.0), low, high)
        canvas.create_rectangle(x - size, y - size, x + size, y + size, fill=color, outline="#111111", width=1)
        detail = (
            f"#{int(visit.get('sequence') or draw_index)} {visit.get('role')} | "
            f"{visit.get('movement_class')} | score {float(visit.get('score') or 0):.6g}\n"
            f"Z1 {float(visit.get('z1_um') or 0):+.3f}, Y1 {float(visit.get('y1_um') or 0):+.3f}, "
            f"Z2 {float(visit.get('z2_um') or 0):+.3f}, Y2 {float(visit.get('y2_um') or 0):+.3f} um"
        )
        hit_regions.append(((x - size, y - size, x + size, y + size), detail))
    hover = canvas.create_text(14, 612, text="Hover a measured point for exact values.", fill="#c6d0dd", anchor="nw", width=850)

    def on_motion(event: Any) -> None:
        text = "Hover a measured point for exact values."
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
    canvas.create_text(12, 10, text="MEASURED SCORE AND FOUR STAGE OFFSETS", fill="#f3f6fb", anchor="nw", font=("TkDefaultFont", 10, "bold"))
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
    canvas.create_text(60, 305, text=f"score range {low:.6g} to {high:.6g}", fill="#aeb9c9", anchor="w")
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
    return {
        "algorithm_id": selected_algorithm_id(state),
        "algorithm_implementation_version": strategies.IMPLEMENTATION_VERSION,
        "block_serial": int(block.get("serial") or 0),
        "current_step_um": strategies.current_step_um(strategy_state),
        "sample_count": len(state_samples(state)),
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


def load_state(params: JsonDict) -> JsonDict:
    path = Path(required_text(params, "state_path"))
    if not path.is_file():
        raise FileNotFoundError(f"optical alignment state was not found at {path}")
    state = as_dict(json.loads(path.read_text(encoding="utf-8")))
    validate_session_state(state)
    return state


def persist_state(state: JsonDict, params: JsonDict) -> None:
    validate_session_state(state)
    path = Path(required_text(params, "state_path"))
    write_json_atomic(state, path)
    write_json_atomic(state, Path(str(state["evidence_dir"])) / "session.json")


def validate_session_state(state: JsonDict) -> None:
    """Validate the safety-relevant portion of a persisted schema-7 session."""

    if exact_integer(state.get("schema_version"), "state.schema_version") != SCHEMA_VERSION:
        raise ValueError("optical optimizer state uses an incompatible schema")
    if str(state.get("record_type")) != "cleanroom_optical_optimization_session":
        raise ValueError("optical optimizer state has the wrong record type")
    if str(state.get("status") or "") not in {
        "running",
        "complete",
        "cancelled",
        "error",
    }:
        raise ValueError("optical optimizer state has an invalid status")
    if str(state.get("phase") or "") not in {
        "optimizer",
        "block_review",
        "final_pose_review",
        "final_pose_failed",
        "complete",
        "cancelled",
    }:
        raise ValueError("optical optimizer state has an invalid phase")

    selection = as_dict(state.get("selection"))
    algorithm_id = strategies.require_algorithm_id(selection.get("algorithm_id"))
    if (
        exact_integer(
            selection.get("algorithm_implementation_version"),
            "selection.algorithm_implementation_version",
        )
        != strategies.IMPLEMENTATION_VERSION
    ):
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
    if (
        str(configuration.get("brightness_excess_score_id") or "")
        != BRIGHTNESS_EXCESS_SCORE_ID
    ):
        raise ValueError("persisted brightness-excess score is incompatible")
    if len(state_samples(state)) > strategies.MAX_SAMPLES:
        raise ValueError("persisted optical session exceeds the sample ceiling")
    for sample_value in state_samples(state):
        sample = as_dict(sample_value)
        measured_pose = as_dict(sample.get("measured_pose"))
        if set(measured_pose) != set(OPTIMIZER_AXIS_ORDER):
            raise ValueError("persisted optical sample has no current measured pose")
        for stage in OPTIMIZER_AXIS_ORDER:
            finite_float(measured_pose.get(stage), f"sample.measured_pose.{stage}")
    if not isinstance(state.get("machine_readbacks"), list):
        raise ValueError("persisted optical machine readbacks are malformed")
    if exact_integer(state.get("frame_counter"), "state.frame_counter") < 0:
        raise ValueError("persisted optical frame counter is invalid")

    stage_pose(as_dict(state.get("original_machine_positions_um")))
    stage_pose(as_dict(state.get("last_machine_positions_um")))
    for key in (
        "optimizer_origin_pose",
        "accepted_center_pose",
        "best_observed_pose",
        "best_confirmed_pose",
    ):
        pose = as_dict(state.get(key))
        if set(pose) != set(OPTIMIZER_AXIS_ORDER):
            raise ValueError(f"persisted {key} has the wrong optical axes")
        for stage in OPTIMIZER_AXIS_ORDER:
            finite_float(pose.get(stage), f"{key}.{stage}")

    block = as_dict(state.get("active_block"))
    if block:
        if str(block.get("algorithm_id") or "") != algorithm_id:
            raise ValueError("active block algorithm does not match the session")
        if (
            exact_integer(
                block.get("implementation_version"),
                "active_block.implementation_version",
            )
            != strategies.IMPLEMENTATION_VERSION
        ):
            raise ValueError("active block uses an incompatible implementation version")
        finite_float(block.get("step_um"), "active_block.step_um")
        if exact_integer(block.get("serial"), "active_block.serial") < 1:
            raise ValueError("active block serial is invalid")
        if exact_integer(block.get("request_counter"), "active_block.request_counter") < 0:
            raise ValueError("active block request counter is invalid")
        center = as_dict(block.get("center_pose"))
        if set(center) != set(OPTIMIZER_AXIS_ORDER):
            raise ValueError("active block center pose has the wrong optical axes")
        for stage in OPTIMIZER_AXIS_ORDER:
            finite_float(center.get(stage), f"active_block.center_pose.{stage}")
        for observation_value in list(block.get("observations") or []):
            observation = as_dict(observation_value)
            for field in ("requested_offset", "actual_offset"):
                values = list(observation.get(field) or [])
                if len(values) != len(OPTIMIZER_AXIS_ORDER):
                    raise ValueError(f"active block observation {field} is malformed")
                for value in values:
                    finite_float(value, f"active_block.observation.{field}")

    verification = as_dict(state.get("final_pose_verification"))
    if verification:
        outcome = str(verification.get("intended_outcome") or "")
        if outcome not in {"complete", "cancelled"}:
            raise ValueError("persisted final pose outcome is invalid")
        requested = as_dict(verification.get("requested_pose"))
        if set(requested) != set(OPTIMIZER_AXIS_ORDER):
            raise ValueError("persisted final requested pose has the wrong axes")
        for stage in OPTIMIZER_AXIS_ORDER:
            finite_float(requested.get(stage), f"final_pose.requested_pose.{stage}")

    for operation_value in [*state_queue(state), state.get("pending_operation")]:
        operation = as_dict(operation_value)
        if not operation:
            continue
        kind = str(operation.get("kind") or "")
        if kind == "move":
            if str(operation.get("stage") or "") not in ALLOWED_ALIGNMENT_STAGES:
                raise ValueError("persisted move uses a stage outside the allowlist")
            finite_float(operation.get("target_um"), "persisted move target")
        elif kind == "sample":
            if exact_integer(operation.get("frame_count"), "persisted sample frame_count") not in range(FRAMES_PER_SAMPLE):
                raise ValueError("persisted sample frame count is invalid")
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
        for stage, (group, field) in STAGE_TO_POSITION_FIELD.items()
    }


def stage_position(machine_positions: JsonDict, stage: str) -> float:
    group, field = STAGE_TO_POSITION_FIELD[stage]
    return finite_float(as_dict(machine_positions[group]).get(field), f"{group}.{field}")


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
    """Accept only a finite, mathematically integral JSON number."""

    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{label} must be an integer number")
    numeric = float(value)
    if not math.isfinite(numeric) or not numeric.is_integer():
        raise ValueError(f"{label} must be an integer number")
    return int(numeric)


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
