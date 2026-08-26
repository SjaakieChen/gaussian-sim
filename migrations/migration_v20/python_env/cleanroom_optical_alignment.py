"""Standalone post-placement optical alignment for TMPython/YASE.

This module deliberately does not participate in the cleanroom run contract.
The operator starts ``SUB_CleanroomOpticalAlignment_Guarded.xseq`` after final
placement as a separate commissioning tool.  Python analyzes images, persists
the session, and proposes one absolute stage target at a time.  YASE owns every
stage move, wait, readback, and camera grab.

Two operator-drawn boxes are the only image-location priors:

* ``trench_target_roi`` marks the desired trench-edge/waveguide intersection.
  The corresponding trench search strip uses the same X extent and the full
  image height so a light point can be found before it reaches the target box.
* ``grating_spot_roi`` marks the expected coupled-light output.

The top-view machine/image convention is explicit: positive ``Align_X`` moves
the light point right (positive image X), while positive ``Align_Z`` moves it
up (negative image Y). When a trench spot is visible, the Z step therefore
uses the opposite sign of target-pixel-Y minus spot-pixel-Y. If the spot is
lost, the current cycle returns to its operator-visible setup instead of
inventing a blind Z search direction.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import traceback
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:  # pragma: no cover - only available in the machine TMPython environment.
    from tmpython.statement import TMPythonStatementJ
except ModuleNotFoundError:  # pragma: no cover - repository-test fallback.
    class TMPythonStatementJ:  # type: ignore[no-redef]
        pass


JsonDict = dict[str, Any]

SCHEMA_VERSION = 1
FRAMES_PER_SAMPLE = 3
Y_SCAN_HALF_RANGE_UM = 5.0
Y_SCAN_STEP_UM = 1.0
Z_SEARCH_STEP_UM = 1.0
OPTIMIZER_INITIAL_STEP_UM = 1.0
OPTIMIZER_MIN_STEP_UM = 0.1
POSITIVE_ALIGN_X_TO_IMAGE_RIGHT = True
POSITIVE_ALIGN_Z_TO_IMAGE_UP = True

OPTIMIZER_AXIS_ORDER = (
    "Align_X2",
    "Align_Z2",
    "Align_Y2",
    "Align_X1",
    "Align_Z1",
    "Align_Y1",
)
ALLOWED_ALIGNMENT_STAGES = frozenset(OPTIMIZER_AXIS_ORDER)
STAGE_TO_POSITION_FIELD = {
    "Align_X1": ("tower_1", "machine_x_um"),
    "Align_Y1": ("tower_1", "machine_y_um"),
    "Align_Z1": ("tower_1", "machine_z_um"),
    "Align_X2": ("tower_2", "machine_x_um"),
    "Align_Y2": ("tower_2", "machine_y_um"),
    "Align_Z2": ("tower_2", "machine_z_um"),
}

ATOMIC_REPLACE_ATTEMPTS = 20
ATOMIC_REPLACE_RETRY_SECONDS = 0.05
MIN_ROI_SIZE_PX = 8.0


class CleanroomOpticalAlignmentStep(TMPythonStatementJ):
    """TMPython entry point for the standalone optical-alignment loop."""

    def run(self, params_in: JsonDict) -> JsonDict:
        try:
            return dispatch(params_in)
        except Exception as exc:  # noqa: BLE001  # pragma: no cover - machine boundary.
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
            except Exception:  # noqa: BLE001,S110 - preserve the original TMPython error.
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
    write_json_atomic(result, params.get("output_path"))
    return result


def start_session(params: JsonDict) -> JsonDict:
    image_path = resolved_image_path(params)
    machine_positions = machine_positions_from_params(params)
    image = read_gray(image_path)
    setup_result = as_dict(params.get("setup_result")) or open_setup_ui(
        image_path=str(image_path),
        seed_rois=None,
        title="Post-placement optical alignment",
        message=(
            "Draw the trench target box first, then the expected grating-light box. "
            "The trench box center is the desired waveguide intersection."
        ),
    )
    if bool(setup_result.get("cancelled")):
        return response("cancelled", "operator cancelled before optical motion")

    rois = validate_rois(as_dict(setup_result.get("rois")), image.shape)
    session_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S") + "_" + uuid.uuid4().hex[:8]
    evidence_root = Path(str(params.get("evidence_root_dir") or image_path.parent / "cleanroom_optical_alignment"))
    evidence_dir = evidence_root / session_id
    (evidence_dir / "frames").mkdir(parents=True, exist_ok=False)

    state: JsonDict = {
        "schema_version": SCHEMA_VERSION,
        "record_type": "cleanroom_optical_alignment_session",
        "session_id": session_id,
        "started_at_utc": utc_now_text(),
        "status": "running",
        "phase": "initial_trench",
        "image_width": int(image.shape[1]),
        "image_height": int(image.shape[0]),
        "rois": rois,
        "top_view_axis_convention": {
            "image_right": "+Align_X",
            "image_up": "+Align_Z",
            "pixel_y_rule": "increasing Align_Z decreases image pixel Y",
        },
        "original_machine_positions_um": machine_positions,
        "last_machine_positions_um": machine_positions,
        "evidence_dir": str(evidence_dir),
        "queue": [sample_operation("initial_trench")],
        "pending_operation": None,
        "samples": [],
        "frame_counter": 0,
        "y_scan_samples": [],
        "z_search_samples": [],
        "gradient_history": [],
        "best_score": None,
        "best_pose": None,
        "current_step_um": OPTIMIZER_INITIAL_STEP_UM,
        "optimizer_origin_pose": None,
        "review": None,
        "cancel_after_restore": False,
        "complete_after_restore": False,
    }
    persist_state(state, params)
    return response(
        "loop",
        "two optical ROIs recorded; acquire three fresh frames at the current pose",
        session_id=session_id,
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
            # Consume the current review before handling it.  The handler may
            # deliberately enqueue a different review (for example an
            # operator-confirmed ambiguous grating detection still proceeds
            # to the explicit first-grating confirmation screen).
            state["review"] = None
            handle_review(state, params, review)

        queue = state_queue(state)
        if queue:
            operation = as_dict(queue.pop(0))
            state["pending_operation"] = operation
            persist_state(state, params)
            if operation["kind"] == "move":
                return response(
                    "move",
                    str(operation.get("status") or "apply optical alignment move"),
                    move_count=1,
                    stage1=operation["stage"],
                    target1_um=float(operation["target_um"]),
                    purpose=operation.get("purpose"),
                )
            if operation["kind"] == "sample":
                return response(
                    "capture",
                    f"capture optical frame {int(operation.get('frame_count', 0)) + 1}/{FRAMES_PER_SAMPLE}",
                    purpose=operation.get("purpose"),
                )
            raise ValueError(f"unsupported queued operation {operation.get('kind')!r}")

        phase = str(state.get("phase") or "")
        if phase == "gradient_prepare":
            prepare_gradient_iteration(state)
            continue
        if phase == "gradient_compute":
            compute_gradient_proposal(state)
            continue
        if phase == "review_iteration":
            state["review"] = {"kind": "iteration"}
            continue
        if phase == "retry_setup":
            state["review"] = {"kind": "retry_setup"}
            continue
        if phase == "complete":
            state["status"] = "complete"
            state["completed_at_utc"] = utc_now_text()
            persist_state(state, params)
            return response(
                "complete",
                "optical alignment finished at the best measured pose",
                session_id=state["session_id"],
                best_score=state.get("best_score"),
                evidence_dir=state["evidence_dir"],
            )
        if phase == "cancelled":
            state["status"] = "cancelled"
            state["completed_at_utc"] = utc_now_text()
            persist_state(state, params)
            return response(
                "cancelled",
                "optical alignment cancelled and restored to the original post-placement pose",
                session_id=state["session_id"],
                evidence_dir=state["evidence_dir"],
            )
        raise ValueError(f"optical state has no operation for phase {phase!r}")


def record_move(params: JsonDict) -> JsonDict:
    state = load_state(params)
    pending = as_dict(state.get("pending_operation"))
    if pending.get("kind") != "move":
        raise ValueError("record_move requires a pending move operation")
    actual_positions = machine_positions_from_params(params)
    state["last_machine_positions_um"] = actual_positions
    event = {
        "record_type": "move_readback",
        "recorded_at_utc": utc_now_text(),
        "purpose": pending.get("purpose"),
        "stage": pending.get("stage"),
        "requested_target_um": pending.get("target_um"),
        "actual_target_um": stage_position(actual_positions, str(pending.get("stage"))),
        "machine_positions_um": actual_positions,
    }
    append_event(state, event)
    state["pending_operation"] = None
    if bool(pending.get("sample_after")):
        state_queue(state).insert(
            0,
            sample_operation(
                str(pending.get("sample_purpose") or pending.get("purpose") or "sample"),
                meta=as_dict(pending.get("sample_meta")),
            ),
        )
    if bool(pending.get("review_after")):
        state["phase"] = str(pending.get("review_phase") or "review_iteration")
    if bool(pending.get("complete_after")):
        state["phase"] = "complete"
    if bool(pending.get("cancel_after")):
        state["phase"] = "cancelled"
    persist_state(state, params)
    return response("move_recorded", "fresh stage readback recorded after optical move")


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
    saved_path = evidence_frame_path(state, frame_index, str(pending.get("purpose") or "sample"))
    shutil.copy2(image_path, saved_path)
    frame_record = {
        "record_type": "optical_frame",
        "recorded_at_utc": utc_now_text(),
        "purpose": pending.get("purpose"),
        "meta": as_dict(pending.get("meta")),
        "source_image_sha256": sha256_file(image_path),
        "saved_image_path": str(saved_path),
        "saved_image_sha256": sha256_file(saved_path),
        "machine_positions_um": actual_positions,
        "analysis": analysis,
    }
    pending.setdefault("frames", []).append(frame_record)
    pending["frame_count"] = int(pending.get("frame_count", 0)) + 1
    state["last_machine_positions_um"] = actual_positions

    if int(pending["frame_count"]) < FRAMES_PER_SAMPLE:
        state["pending_operation"] = None
        state_queue(state).insert(0, pending)
        persist_state(state, params)
        return response(
            "frame_recorded",
            f"optical frame {pending['frame_count']}/{FRAMES_PER_SAMPLE} recorded",
        )

    summary = summarize_sample(pending)
    state_samples(state).append(summary)
    append_event(state, summary)
    state["pending_operation"] = None
    handle_completed_sample(state, summary)
    persist_state(state, params)
    return response(
        "sample_recorded",
        f"three-frame median recorded for {summary['purpose']}",
        trench_score=summary["trench_score"],
        grating_score=summary["grating_score"],
        trench_presence=summary["trench_presence"],
        grating_presence=summary["grating_presence"],
    )


def handle_completed_sample(state: JsonDict, sample: JsonDict) -> None:
    purpose = str(sample.get("purpose") or "")
    if purpose == "gradient_base":
        begin_gradient_probes(state, sample)
        return

    best_score_before_sample = state.get("best_score")
    update_global_best(state, sample)
    if purpose == "initial_trench":
        presence = sample["trench_presence"]
        if presence == "present":
            begin_z_alignment(state, sample)
        elif presence == "absent":
            schedule_y_scan(state)
        else:
            state["review"] = {"kind": "presence", "target": "trench", "sample": sample}
        return
    if purpose == "y_scan":
        state.setdefault("y_scan_samples", []).append(sample)
        if not any(
            op.get("purpose") == "y_scan" for op in state_queue(state)
        ):
            finish_y_scan(state)
        return
    if purpose == "z_check":
        state.setdefault("z_search_samples", []).append(sample)
        advance_z_alignment(state, sample)
        return
    if purpose == "grating_check":
        decide_grating_check(state, sample)
        return
    if purpose == "gradient_probe":
        state.setdefault("gradient_probe_samples", []).append(sample)
        if not any(op.get("purpose") == "gradient_probe" for op in state_queue(state)):
            state["phase"] = "gradient_compute"
        return
    if purpose == "gradient_proposal":
        base_score = float(state.get("gradient_base_score") or 0.0)
        comparison_score = (
            float(best_score_before_sample)
            if best_score_before_sample is not None
            else base_score
        )
        proposal_score = float(sample["grating_score"])
        # Probe samples are eligible to become the iteration winner.  The
        # combined proposal must beat that newest winner, not merely the stale
        # centre score recorded before the probes.
        improved = proposal_score > comparison_score
        step = float(state.get("current_step_um") or OPTIMIZER_INITIAL_STEP_UM)
        state.setdefault("gradient_history", []).append(
            {
                "iteration": len(state.get("gradient_history") or []) + 1,
                "step_um": step,
                "base_score": base_score,
                "best_probe_or_base_score": comparison_score,
                "proposal_score": proposal_score,
                "improved": improved,
                "proposal_pose": stage_pose(as_dict(sample["machine_positions_um"])),
                "gradient": state.get("last_gradient"),
            }
        )
        if improved:
            state["phase"] = "review_iteration"
        else:
            state["current_step_um"] = max(OPTIMIZER_MIN_STEP_UM, step / 2.0)
            schedule_pose_moves(
                state,
                as_dict(state["best_pose"]),
                purpose="restore_best_after_nonimproving_gradient",
                review_after=True,
            )
        return
    raise ValueError(f"unsupported completed sample purpose {purpose!r}")


def schedule_y_scan(state: JsonDict) -> None:
    state["phase"] = "y_scan"
    origin = stage_position(as_dict(state["original_machine_positions_um"]), "Align_Y2")
    state["y_scan_origin_um"] = origin
    # The current position (offset zero) was already sampled. Ten additional
    # 1 um levels span the requested centered 10 um range without a direction
    # or image-location bias.
    half_range = int(Y_SCAN_HALF_RANGE_UM)
    offsets = [float(value) for value in range(-half_range, 0)] + [
        float(value) for value in range(1, half_range + 1)
    ]
    for offset in offsets:
        state_queue(state).append(
            move_operation(
                "Align_Y2",
                origin + offset * Y_SCAN_STEP_UM,
                "y_scan",
                sample_after=True,
                sample_purpose="y_scan",
                sample_meta={"offset_um": offset},
            )
        )


def finish_y_scan(state: JsonDict) -> None:
    initial = next(
        sample for sample in state_samples(state) if sample.get("purpose") == "initial_trench"
    )
    candidates = [initial, *list(state.get("y_scan_samples") or [])]
    present = [item for item in candidates if item.get("trench_presence") == "present"]
    if not present:
        strongest = max(candidates, key=lambda item: float(item.get("trench_score") or 0.0))
        state["review"] = {
            "kind": "presence",
            "target": "y_scan_best",
            "sample": strongest,
        }
        return
    best = max(present, key=lambda item: float(item.get("trench_score") or 0.0))
    schedule_selected_y_for_z_alignment(state, best)


def schedule_selected_y_for_z_alignment(state: JsonDict, sample: JsonDict) -> None:
    """Return to the Y level represented by *sample* before following in Z."""

    state["selected_y_sample"] = sample
    pose = stage_pose(as_dict(sample["machine_positions_um"]))
    state_queue(state).append(
        move_operation(
            "Align_Y2",
            pose["Align_Y2"],
            "move_to_best_y",
            sample_after=True,
            sample_purpose="z_check",
        )
    )
    state["phase"] = "z_align"


def begin_z_alignment(state: JsonDict, sample: JsonDict) -> None:
    state["selected_y_sample"] = sample
    state["phase"] = "z_align"
    advance_z_alignment(state, sample)


def advance_z_alignment(state: JsonDict, sample: JsonDict) -> None:
    trench = as_dict(sample.get("trench_detection"))
    target = as_dict(as_dict(state["rois"])["trench_target_roi"])
    center_y = trench.get("center_y")
    current_z = stage_position(as_dict(sample["machine_positions_um"]), "Align_Z2")

    if center_y is not None:
        center_y = float(center_y)
        if float(target["y1"]) <= center_y <= float(target["y2"]):
            state_queue(state).append(sample_operation("grating_check"))
            state["phase"] = "grating_check"
            return
        image_error = ((float(target["y1"]) + float(target["y2"])) / 2.0) - center_y
        # Top-view mapping: +Z is image-up, i.e. decreasing pixel Y.
        direction = -1.0 if image_error > 0 else 1.0
        next_z = current_z + direction * Z_SEARCH_STEP_UM
        state_queue(state).append(
            move_operation(
                "Align_Z2",
                next_z,
                "z_follow_visible_spot",
                sample_after=True,
                sample_purpose="z_check",
            )
        )
        return

    schedule_restore_and_retry(
        state,
        "the trench light point was lost during Z alignment; restart from the trench search",
    )


def decide_grating_check(state: JsonDict, sample: JsonDict) -> None:
    presence = str(sample.get("grating_presence") or "ambiguous")
    if presence == "present":
        state["review"] = {"kind": "first_grating", "sample": sample}
    elif presence == "absent":
        schedule_restore_and_retry(state, "no grating light was detected after trench alignment")
    else:
        state["review"] = {"kind": "presence", "target": "grating", "sample": sample}


def start_optimizer(state: JsonDict, sample: JsonDict) -> None:
    pose = stage_pose(as_dict(sample["machine_positions_um"]))
    state["optimizer_origin_pose"] = pose
    state["best_pose"] = pose
    state["best_score"] = float(sample["grating_score"])
    state["best_image_path"] = sample.get("representative_image_path")
    state["current_step_um"] = OPTIMIZER_INITIAL_STEP_UM
    state["phase"] = "gradient_prepare"


def prepare_gradient_iteration(state: JsonDict) -> None:
    # Every iteration begins from the current winning pose and remeasures its
    # centre score.  This avoids taking derivatives from an inferior proposal
    # and avoids comparing fresh images with a stale pre-drift baseline.
    state["phase"] = "gradient_base"
    schedule_pose_moves(
        state,
        as_dict(state["best_pose"]),
        purpose="move_to_gradient_base",
        sample_after=True,
        sample_purpose="gradient_base",
    )


def begin_gradient_probes(state: JsonDict, sample: JsonDict) -> None:
    base_pose = stage_pose(as_dict(sample["machine_positions_um"]))
    step = float(state.get("current_step_um") or OPTIMIZER_INITIAL_STEP_UM)
    state["gradient_base_pose"] = base_pose
    state["gradient_base_score"] = float(sample["grating_score"])
    # Scores from older iterations are not directly comparable after lighting
    # drift.  Rebase the current winner to the freshly measured centre, then
    # allow this iteration's probes and proposal to replace it.
    state["best_pose"] = base_pose
    state["best_score"] = float(sample["grating_score"])
    state["best_image_path"] = sample.get("representative_image_path")
    state["gradient_probe_samples"] = []
    for stage in OPTIMIZER_AXIS_ORDER:
        plus = float(base_pose[stage]) + step
        minus = float(base_pose[stage]) - step
        state_queue(state).append(
            move_operation(
                stage,
                plus,
                "gradient_probe_plus",
                sample_after=True,
                sample_purpose="gradient_probe",
                sample_meta={"axis": stage, "sign": 1, "base_um": base_pose[stage]},
            )
        )
        state_queue(state).append(
            move_operation(
                stage,
                minus,
                "gradient_probe_minus",
                sample_after=True,
                sample_purpose="gradient_probe",
                sample_meta={"axis": stage, "sign": -1, "base_um": base_pose[stage]},
            )
        )
        state_queue(state).append(
            move_operation(stage, float(base_pose[stage]), "gradient_probe_restore")
        )
    state["phase"] = "gradient_probes"


def compute_gradient_proposal(state: JsonDict) -> None:
    base_pose = as_dict(state["gradient_base_pose"])
    base_score = float(state.get("gradient_base_score") or 0.0)
    samples = list(state.get("gradient_probe_samples") or [])
    gradient: JsonDict = {}
    unresolved: list[str] = []
    for stage in OPTIMIZER_AXIS_ORDER:
        axis_samples = [item for item in samples if as_dict(item.get("meta")).get("axis") == stage]
        points = [(float(base_pose[stage]), base_score)]
        points.extend(
            (
                stage_position(as_dict(item["machine_positions_um"]), stage),
                float(item["grating_score"]),
            )
            for item in axis_samples
        )
        points = sorted({round(position, 12): score for position, score in points}.items())
        if len(points) < 2 or abs(points[-1][0] - points[0][0]) <= 1e-12:
            gradient[stage] = 0.0
            unresolved.append(stage)
            continue
        gradient[stage] = (points[-1][1] - points[0][1]) / (points[-1][0] - points[0][0])

    max_abs = max((abs(float(value)) for value in gradient.values()), default=0.0)
    step = float(state.get("current_step_um") or OPTIMIZER_INITIAL_STEP_UM)
    proposal = dict(base_pose)
    if max_abs > 0:
        for stage in OPTIMIZER_AXIS_ORDER:
            proposal[stage] = (
                float(base_pose[stage])
                + step * float(gradient[stage]) / max_abs
            )
    state["last_gradient"] = gradient
    state["unresolved_gradient_axes"] = unresolved
    schedule_pose_moves(
        state,
        proposal,
        purpose="gradient_proposal",
        sample_after=True,
        sample_purpose="gradient_proposal",
    )
    state["phase"] = "gradient_proposal"


def schedule_pose_moves(
    state: JsonDict,
    target_pose: JsonDict,
    *,
    purpose: str,
    sample_after: bool = False,
    sample_purpose: str | None = None,
    review_after: bool = False,
    complete_after: bool = False,
    cancel_after: bool = False,
) -> None:
    current = stage_pose(as_dict(state["last_machine_positions_um"]))
    moves: list[JsonDict] = []
    for stage in OPTIMIZER_AXIS_ORDER:
        target = float(target_pose[stage])
        if abs(target - float(current[stage])) <= 1e-12:
            continue
        moves.append(move_operation(stage, target, purpose))
        current[stage] = target
    if not moves:
        if sample_after:
            state_queue(state).append(sample_operation(sample_purpose or purpose))
        elif review_after:
            state["phase"] = "review_iteration"
        elif complete_after:
            state["phase"] = "complete"
        elif cancel_after:
            state["phase"] = "cancelled"
        return
    final = moves[-1]
    if sample_after:
        final["sample_after"] = True
        final["sample_purpose"] = sample_purpose or purpose
    if review_after:
        final["review_after"] = True
        final["review_phase"] = "review_iteration"
    if complete_after:
        final["complete_after"] = True
    if cancel_after:
        final["cancel_after"] = True
    state_queue(state).extend(moves)


def schedule_restore_and_retry(state: JsonDict, reason: str) -> None:
    state["retry_reason"] = reason
    state["phase"] = "retry_setup"
    schedule_pose_moves(
        state,
        stage_pose(as_dict(state["original_machine_positions_um"])),
        purpose="restore_before_retry",
    )


def handle_review(state: JsonDict, params: JsonDict, review: JsonDict) -> None:
    injected = as_dict(params.get("review_result"))
    if injected:
        # Test/replay injection represents one operator response, not every
        # review that may follow during the same next_operation call.
        params["review_result"] = None
    kind = str(review.get("kind") or "")
    if kind == "retry_setup":
        sample = state_samples(state)[-1] if state_samples(state) else {}
        result = injected or open_setup_ui(
            image_path=str(sample.get("representative_image_path") or ""),
            seed_rois=as_dict(state["rois"]),
            title="Optical alignment retry",
            message=str(state.get("retry_reason") or "No coupled grating light was found."),
        )
        if bool(result.get("cancelled")):
            state["phase"] = "cancelled"
            return
        image = read_gray(Path(str(sample.get("representative_image_path") or "")))
        state["rois"] = validate_rois(as_dict(result.get("rois")), image.shape)
        reset_cycle_state(state)
        state_queue(state).append(sample_operation("initial_trench"))
        state["phase"] = "initial_trench"
        return

    sample = as_dict(review.get("sample"))
    result = injected or open_review_ui(kind=kind, state=state, sample=sample)
    action = str(result.get("action") or "cancel")
    if kind == "presence":
        target = str(review.get("target") or "")
        if action == "present":
            if target == "trench":
                begin_z_alignment(state, sample)
            elif target == "y_scan_best":
                # The scan has finished at its final Y level.  A manually
                # accepted strongest frame may belong to any earlier level,
                # so return to that exact Y and reacquire before Z motion.
                schedule_selected_y_for_z_alignment(state, sample)
            elif target == "grating":
                state["review"] = {"kind": "first_grating", "sample": sample}
            else:
                raise ValueError(f"unsupported presence-review target {target!r}")
        elif action == "absent":
            if target == "trench":
                schedule_y_scan(state)
            else:
                schedule_restore_and_retry(state, f"operator rejected {target} light detection")
        else:
            schedule_cancel_restore(state)
        return
    if kind == "first_grating":
        if action == "confirm":
            start_optimizer(state, sample)
        elif action == "retry":
            schedule_restore_and_retry(state, "operator requested a fresh optical-alignment cycle")
        else:
            schedule_cancel_restore(state)
        return
    if kind == "iteration":
        if action == "continue":
            state["phase"] = "gradient_prepare"
        elif action == "finish":
            schedule_pose_moves(
                state,
                as_dict(state["best_pose"]),
                purpose="finish_at_best",
                complete_after=True,
            )
        else:
            schedule_cancel_restore(state)
        return
    raise ValueError(f"unsupported review kind {kind!r}")


def schedule_cancel_restore(state: JsonDict) -> None:
    schedule_pose_moves(
        state,
        stage_pose(as_dict(state["original_machine_positions_um"])),
        purpose="cancel_restore_post_placement",
        cancel_after=True,
    )


def reset_cycle_state(state: JsonDict) -> None:
    state["y_scan_samples"] = []
    state["z_search_samples"] = []
    state["selected_y_sample"] = None
    state["retry_reason"] = None


def update_global_best(state: JsonDict, sample: JsonDict) -> None:
    if state.get("optimizer_origin_pose") is None:
        return
    score = float(sample.get("grating_score") or 0.0)
    if state.get("best_score") is None or score > float(state["best_score"]):
        state["best_score"] = score
        state["best_pose"] = stage_pose(as_dict(sample["machine_positions_um"]))
        state["best_image_path"] = sample.get("representative_image_path")


def analyze_optical_frame(gray: Any, rois: JsonDict) -> JsonDict:
    import numpy as np

    trench_target = as_dict(rois["trench_target_roi"])
    grating_roi = as_dict(rois["grating_spot_roi"])
    trench_search = {
        "x1": trench_target["x1"],
        "x2": trench_target["x2"],
        "y1": 0.0,
        "y2": float(gray.shape[0]),
    }
    trench = detect_bright_blob(gray, trench_search)
    grating = detect_bright_blob(gray, grating_roi)
    return {
        "trench_search_roi": trench_search,
        "trench_detection": trench,
        "grating_detection": grating,
        "trench_score": float(trench["luminosity_score"]),
        "grating_score": float(grating["luminosity_score"]),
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
    background_image = cv2.GaussianBlur(crop, (0, 0), sigmaX=sigma, sigmaY=sigma)
    residual = crop - background_image
    residual_median = float(np.median(residual))
    noise = max(1.0, 1.4826 * float(np.median(np.abs(residual - residual_median))))
    threshold = residual_median + 4.0 * noise
    binary = (residual > threshold).astype(np.uint8)
    count, labels, stats, centroids = cv2.connectedComponentsWithStats(binary, 8)

    best: JsonDict | None = None
    for label in range(1, count):
        area = int(stats[label, cv2.CC_STAT_AREA])
        width = int(stats[label, cv2.CC_STAT_WIDTH])
        height = int(stats[label, cv2.CC_STAT_HEIGHT])
        if area <= 0:
            continue
        component = labels == label
        integrated = float(np.sum(np.maximum(residual[component] - threshold, 0.0)))
        fill = area / max(1.0, float(width * height))
        compactness = min(width, height) / max(1.0, float(max(width, height)))
        rank = integrated * (0.5 + 0.5 * fill) * (0.5 + 0.5 * compactness)
        candidate = {
            "center_x": float(x1 + centroids[label][0]),
            "center_y": float(y1 + centroids[label][1]),
            "area_px": area,
            "width_px": width,
            "height_px": height,
            "integrated_excess": integrated,
            "rank": rank,
        }
        if best is None or rank > float(best["rank"]):
            best = candidate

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
    positive_excess = np.maximum(crop - local_background, 0.0)
    # Preserve the physical bright-excess energy in grayscale units.  Dividing
    # by the remaining headroom (255-background) would make an identical light
    # increment score artificially higher under a brighter ambient field.
    luminosity = float(np.mean(positive_excess))
    peak_sigma = float((float(np.max(residual)) - residual_median) / noise)
    if best is not None and peak_sigma >= 8.0:
        presence = "present"
    elif best is None or peak_sigma < 4.0:
        presence = "absent"
    else:
        presence = "ambiguous"
    return {
        "presence": presence,
        "luminosity_score": luminosity,
        "peak_sigma": peak_sigma,
        "noise": noise,
        "local_background": local_background,
        "saturated_fraction": float(np.mean(crop >= 255.0)),
        **(best or {"center_x": None, "center_y": None, "area_px": 0, "rank": 0.0}),
    }


def summarize_sample(operation: JsonDict) -> JsonDict:
    import numpy as np

    frames = list(operation.get("frames") or [])
    if len(frames) != FRAMES_PER_SAMPLE:
        raise ValueError("an optical sample requires exactly three frames")
    trench_scores = [float(as_dict(frame["analysis"])["trench_score"]) for frame in frames]
    grating_scores = [float(as_dict(frame["analysis"])["grating_score"]) for frame in frames]
    representative_index = sorted(range(len(frames)), key=lambda i: grating_scores[i])[len(frames) // 2]
    representative = frames[representative_index]
    trench_detection = median_detection(frames, "trench_detection")
    grating_detection = median_detection(frames, "grating_detection")
    return {
        "record_type": "optical_sample",
        "recorded_at_utc": utc_now_text(),
        "purpose": operation.get("purpose"),
        "meta": as_dict(operation.get("meta")),
        "frame_count": len(frames),
        "frames": frames,
        "machine_positions_um": representative["machine_positions_um"],
        "representative_image_path": representative["saved_image_path"],
        "trench_score": float(np.median(trench_scores)),
        "grating_score": float(np.median(grating_scores)),
        "trench_presence": median_presence(frames, "trench_detection"),
        "grating_presence": median_presence(frames, "grating_detection"),
        "trench_detection": trench_detection,
        "grating_detection": grating_detection,
    }


def median_detection(frames: list[JsonDict], key: str) -> JsonDict:
    ordered = sorted(
        (as_dict(as_dict(frame["analysis"])[key]) for frame in frames),
        key=lambda value: float(value.get("luminosity_score") or 0.0),
    )
    return json.loads(json.dumps(ordered[len(ordered) // 2]))


def median_presence(frames: list[JsonDict], key: str) -> str:
    values = [str(as_dict(as_dict(frame["analysis"])[key]).get("presence") or "ambiguous") for frame in frames]
    if values.count("present") >= 2:
        return "present"
    if values.count("absent") >= 2:
        return "absent"
    return "ambiguous"


def sample_operation(purpose: str, *, meta: JsonDict | None = None) -> JsonDict:
    return {"kind": "sample", "purpose": purpose, "meta": meta or {}, "frame_count": 0, "frames": []}


def move_operation(
    stage: str,
    target_um: float,
    purpose: str,
    *,
    sample_after: bool = False,
    sample_purpose: str | None = None,
    sample_meta: JsonDict | None = None,
) -> JsonDict:
    if stage not in ALLOWED_ALIGNMENT_STAGES:
        raise ValueError(f"stage {stage!r} is outside the optical-alignment allowlist")
    return {
        "kind": "move",
        "stage": stage,
        "target_um": float(target_um),
        "purpose": purpose,
        "sample_after": sample_after,
        "sample_purpose": sample_purpose,
        "sample_meta": sample_meta or {},
        "status": f"{purpose}: {stage} -> {float(target_um):.3f} um",
    }


def response(action: str, status: str, *, move_count: int = 0, **values: Any) -> JsonDict:
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": action,
        "status": status,
        "move_count": move_count,
        **values,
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
        stage: finite_float(as_dict(machine_positions[group])[field], f"{group}.{field}")
        for stage, (group, field) in STAGE_TO_POSITION_FIELD.items()
    }


def stage_position(machine_positions: JsonDict, stage: str) -> float:
    group, field = STAGE_TO_POSITION_FIELD[stage]
    return finite_float(as_dict(machine_positions[group])[field], f"{group}.{field}")


def validate_rois(rois: JsonDict, image_shape: tuple[int, ...]) -> JsonDict:
    result: JsonDict = {}
    for key in ("trench_target_roi", "grating_spot_roi"):
        roi = as_dict(rois.get(key))
        if not roi:
            raise ValueError(f"{key} must be drawn")
        x1, y1, x2, y2 = integer_roi(roi, image_shape)
        if x2 - x1 < MIN_ROI_SIZE_PX or y2 - y1 < MIN_ROI_SIZE_PX:
            raise ValueError(f"{key} must be at least {MIN_ROI_SIZE_PX:.0f} pixels wide and high")
        result[key] = {"x1": float(x1), "y1": float(y1), "x2": float(x2), "y2": float(y2)}
    return result


def integer_roi(roi: JsonDict, image_shape: tuple[int, ...]) -> tuple[int, int, int, int]:
    height, width = int(image_shape[0]), int(image_shape[1])
    x1 = max(0, min(width - 1, math.floor(finite_float(roi.get("x1"), "roi.x1"))))
    y1 = max(0, min(height - 1, math.floor(finite_float(roi.get("y1"), "roi.y1"))))
    x2 = max(x1 + 1, min(width, math.ceil(finite_float(roi.get("x2"), "roi.x2"))))
    y2 = max(y1 + 1, min(height, math.ceil(finite_float(roi.get("y2"), "roi.y2"))))
    return x1, y1, x2, y2


def open_setup_ui(
    *, image_path: str, seed_rois: JsonDict | None, title: str, message: str
) -> JsonDict:
    return run_ui_subprocess(
        {
            "mode": "setup",
            "image_path": image_path,
            "seed_rois": seed_rois or {},
            "title": title,
            "message": message,
        }
    )


def open_review_ui(*, kind: str, state: JsonDict, sample: JsonDict) -> JsonDict:
    if not sample and state_samples(state):
        sample = state_samples(state)[-1]
    return run_ui_subprocess(
        {
            "mode": "review",
            "kind": kind,
            "image_path": sample.get("representative_image_path") or state.get("best_image_path"),
            "best_image_path": state.get("best_image_path"),
            "rois": state.get("rois"),
            "sample": sample,
            "best_score": state.get("best_score"),
            "current_step_um": state.get("current_step_um"),
            "gradient_history": state.get("gradient_history"),
            "unresolved_gradient_axes": state.get("unresolved_gradient_axes"),
        }
    )


def run_ui_subprocess(request: JsonDict) -> JsonDict:
    with tempfile.TemporaryDirectory(prefix="cleanroom_optical_ui_") as temp_dir:
        request_path = Path(temp_dir) / "request.json"
        result_path = Path(temp_dir) / "result.json"
        request_path.write_text(json.dumps(request, indent=2), encoding="utf-8")
        subprocess.run(
            [sys.executable, str(Path(__file__)), "--ui", str(request_path), str(result_path)],
            check=True,
        )
        if not result_path.is_file():
            raise ValueError("optical-alignment UI exited without a result")
        return as_dict(json.loads(result_path.read_text(encoding="utf-8")))


def run_ui(request: JsonDict) -> JsonDict:
    if request.get("mode") == "setup":
        return run_setup_ui(request)
    if request.get("mode") == "review":
        return run_review_ui(request)
    raise ValueError("unsupported optical-alignment UI mode")


def run_setup_ui(request: JsonDict) -> JsonDict:
    import tkinter as tk
    from tkinter import messagebox, ttk

    import cv2

    image_path = Path(required_text(request, "image_path"))
    gray = read_gray(image_path)
    root = tk.Tk()
    root.title(str(request.get("title") or "Optical alignment setup"))
    root.geometry("1180x820")
    root.lift()
    root.attributes("-topmost", True)
    root.after(200, lambda: root.attributes("-topmost", False))
    result: JsonDict = {"cancelled": True}

    display_width = min(900, int(gray.shape[1]))
    scale = display_width / float(gray.shape[1])
    display_height = max(1, round(gray.shape[0] * scale))
    resized = cv2.resize(gray, (display_width, display_height), interpolation=cv2.INTER_AREA)
    with tempfile.TemporaryDirectory(prefix="cleanroom_optical_pgm_") as temp_dir:
        pgm = Path(temp_dir) / "preview.pgm"
        pgm.write_bytes(f"P5\n{display_width} {display_height}\n255\n".encode("ascii") + resized.tobytes())
        photo = tk.PhotoImage(file=str(pgm))
        canvas = tk.Canvas(root, width=display_width, height=display_height, bg="black")
        canvas.pack(side="left", padx=10, pady=10)
        canvas.create_image(0, 0, image=photo, anchor="nw")
        panel = ttk.Frame(root, padding=12)
        panel.pack(side="right", fill="both", expand=True)
        ttk.Label(panel, text=str(request.get("message") or ""), wraplength=240).pack(anchor="w", pady=(0, 12))
        status = tk.StringVar(value="Draw trench target box (cyan).")
        ttk.Label(panel, textvariable=status, wraplength=240).pack(anchor="w", pady=(0, 12))

        boxes: list[tuple[float, float, float, float]] = []
        seed = as_dict(request.get("seed_rois"))
        for key in ("trench_target_roi", "grating_spot_roi"):
            roi = as_dict(seed.get(key))
            if roi:
                boxes.append((float(roi["x1"]), float(roi["y1"]), float(roi["x2"]), float(roi["y2"])))
        drag_start: list[float] = []

        def redraw() -> None:
            canvas.delete("roi")
            colors = ("#00ffff", "#7CFC00")
            labels = ("TRENCH TARGET", "GRATING SPOT")
            for index, box in enumerate(boxes[:2]):
                x1, y1, x2, y2 = [value * scale for value in box]
                canvas.create_rectangle(x1, y1, x2, y2, outline=colors[index], width=3, tags="roi")
                canvas.create_text(x1 + 4, y1 + 4, text=labels[index], fill=colors[index], anchor="nw", tags="roi")
            if len(boxes) == 0:
                status.set("Draw trench target box (cyan).")
            elif len(boxes) == 1:
                status.set("Draw expected grating-light box (green).")
            else:
                status.set("Both boxes are ready. Adjust with Reset if needed, then Start.")

        def press(event: Any) -> None:
            if len(boxes) >= 2:
                return
            drag_start[:] = [event.x / scale, event.y / scale]

        def release(event: Any) -> None:
            if len(drag_start) != 2 or len(boxes) >= 2:
                return
            x1, y1 = drag_start
            x2, y2 = event.x / scale, event.y / scale
            drag_start.clear()
            box = (min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2))
            if box[2] - box[0] < MIN_ROI_SIZE_PX or box[3] - box[1] < MIN_ROI_SIZE_PX:
                messagebox.showerror("Box too small", "Each box must be at least 8 image pixels wide and high.")
                return
            boxes.append(box)
            redraw()

        def reset() -> None:
            boxes.clear()
            redraw()

        def submit() -> None:
            if len(boxes) != 2:
                messagebox.showerror("Two boxes required", "Draw the trench target box and the grating-light box.")
                return
            result.clear()
            result.update(
                {
                    "cancelled": False,
                    "rois": {
                        "trench_target_roi": dict(zip(("x1", "y1", "x2", "y2"), boxes[0])),
                        "grating_spot_roi": dict(zip(("x1", "y1", "x2", "y2"), boxes[1])),
                    },
                }
            )
            root.destroy()

        canvas.bind("<ButtonPress-1>", press)
        canvas.bind("<ButtonRelease-1>", release)
        ttk.Button(panel, text="Reset boxes", command=reset).pack(fill="x", pady=4)
        ttk.Button(panel, text="Start optical alignment", command=submit).pack(fill="x", pady=4)
        ttk.Button(panel, text="Cancel", command=root.destroy).pack(fill="x", pady=4)
        root.protocol("WM_DELETE_WINDOW", root.destroy)
        redraw()
        root.mainloop()
    return result


def run_review_ui(request: JsonDict) -> JsonDict:
    import tkinter as tk
    from tkinter import ttk

    import cv2

    root = tk.Tk()
    kind = str(request.get("kind") or "review")
    root.title(f"Optical alignment - {kind.replace('_', ' ')}")
    root.geometry("1180x780")
    root.lift()
    root.attributes("-topmost", True)
    root.after(200, lambda: root.attributes("-topmost", False))
    result: JsonDict = {"action": "cancel"}
    image_path = Path(str(request.get("image_path") or request.get("best_image_path") or ""))
    gray = read_gray(image_path)
    display_width = min(850, int(gray.shape[1]))
    scale = display_width / float(gray.shape[1])
    display_height = max(1, round(gray.shape[0] * scale))
    resized = cv2.resize(gray, (display_width, display_height), interpolation=cv2.INTER_AREA)
    with tempfile.TemporaryDirectory(prefix="cleanroom_optical_review_") as temp_dir:
        pgm = Path(temp_dir) / "review.pgm"
        pgm.write_bytes(f"P5\n{display_width} {display_height}\n255\n".encode("ascii") + resized.tobytes())
        photo = tk.PhotoImage(file=str(pgm))
        canvas = tk.Canvas(root, width=display_width, height=display_height, bg="black")
        canvas.pack(side="left", padx=10, pady=10)
        canvas.create_image(0, 0, image=photo, anchor="nw")
        rois = as_dict(request.get("rois"))
        for key, color, label in (
            ("trench_target_roi", "#00ffff", "TRENCH TARGET"),
            ("grating_spot_roi", "#7CFC00", "GRATING SPOT"),
        ):
            roi = as_dict(rois.get(key))
            if roi:
                coords = [float(roi[name]) * scale for name in ("x1", "y1", "x2", "y2")]
                canvas.create_rectangle(*coords, outline=color, width=3)
                canvas.create_text(coords[0] + 4, coords[1] + 4, text=label, fill=color, anchor="nw")
        sample = as_dict(request.get("sample"))
        for key, color in (("trench_detection", "#00ffff"), ("grating_detection", "#ffff00")):
            detection = as_dict(sample.get(key))
            if detection.get("center_x") is not None:
                x = float(detection["center_x"]) * scale
                y = float(detection["center_y"]) * scale
                canvas.create_oval(x - 7, y - 7, x + 7, y + 7, outline=color, width=3)
        panel = ttk.Frame(root, padding=12)
        panel.pack(side="right", fill="both", expand=True)
        text = (
            f"Trench: {sample.get('trench_presence', 'n/a')}  score={float(sample.get('trench_score') or 0):.6f}\n"
            f"Grating: {sample.get('grating_presence', 'n/a')}  score={float(sample.get('grating_score') or 0):.6f}\n"
            f"Best grating score: {float(request.get('best_score') or 0):.6f}\n"
            f"Gradient step: {float(request.get('current_step_um') or 0):.3f} um"
        )
        ttk.Label(panel, text=text, justify="left").pack(anchor="w", pady=(0, 12))

        def choose(action: str) -> None:
            result["action"] = action
            root.destroy()

        if kind == "first_grating":
            ttk.Button(panel, text="Confirm grating spot and optimize", command=lambda: choose("confirm")).pack(fill="x", pady=4)
            ttk.Button(panel, text="Not present - edit boxes and retry", command=lambda: choose("retry")).pack(fill="x", pady=4)
        elif kind == "iteration":
            ttk.Button(panel, text="Continue gradient ascent", command=lambda: choose("continue")).pack(fill="x", pady=4)
            ttk.Button(panel, text="Finish at best measured pose", command=lambda: choose("finish")).pack(fill="x", pady=4)
        else:
            ttk.Button(panel, text="Treat as present", command=lambda: choose("present")).pack(fill="x", pady=4)
            ttk.Button(panel, text="Treat as absent / retry", command=lambda: choose("absent")).pack(fill="x", pady=4)
        ttk.Button(panel, text="Cancel and restore post-placement pose", command=lambda: choose("cancel")).pack(fill="x", pady=4)
        root.protocol("WM_DELETE_WINDOW", lambda: choose("cancel"))
        root.mainloop()
    return result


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


def state_path(params: JsonDict) -> Path:
    return Path(required_text(params, "state_path"))


def load_state(params: JsonDict) -> JsonDict:
    path = state_path(params)
    if not path.is_file():
        raise FileNotFoundError(f"optical alignment state was not found at {path}")
    state = as_dict(json.loads(path.read_text(encoding="utf-8")))
    if int(state.get("schema_version") or 0) != SCHEMA_VERSION:
        raise ValueError("optical alignment state uses an incompatible schema")
    return state


def persist_state(state: JsonDict, params: JsonDict) -> None:
    write_json_atomic(state, state_path(params))
    evidence_dir = state.get("evidence_dir")
    if evidence_dir:
        write_json_atomic(state, Path(str(evidence_dir)) / "session.json")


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


def require_schema(params: JsonDict) -> None:
    if int(params.get("schema_version") or 0) != SCHEMA_VERSION:
        raise ValueError(f"schema_version must be {SCHEMA_VERSION}")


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


if __name__ == "__main__":  # pragma: no cover - interactive and manual boundaries.
    if len(sys.argv) == 4 and sys.argv[1] == "--ui":
        request_path = Path(sys.argv[2])
        result_path = Path(sys.argv[3])
        request = as_dict(json.loads(request_path.read_text(encoding="utf-8")))
        result_path.write_text(json.dumps(run_ui(request), indent=2), encoding="utf-8")
    else:
        print(json.dumps(dispatch(as_dict(json.loads(sys.stdin.read() or "{}"))), indent=2))
