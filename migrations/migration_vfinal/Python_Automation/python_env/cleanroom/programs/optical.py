"""Run the existing optical optimizer through the unchanged YASE kernel.

Python selects the next operation. CleanroomOpticalAlignmentStep retains all
search, scoring, exposure, evidence, restore and cancellation decisions.
"""
import copy

from cleanroom.programs.optical_alignment import (
    CleanroomOpticalAlignmentStep, OPTIMIZER_AXIS_ORDER, START_RESTORE_STAGE_ORDER,
    START_RESTORE_ALIGNMENT_STAGE_ORDER,
    allowed_move_stages,
    start_alignment_pose, validated_start_alignment_pose,
    position_is_within_tolerance,
    machine_positions_from_params, validated_machine_positions_snapshot,
    validated_optimizer_pose, utc_now_text,
)
from cleanroom.runtime import workflow
from cleanroom.runtime.workflow import Workflow, ProgramRejected, pose_fields
from cleanroom.services import workflow_calls as services
from cleanroom.operations import movement, workflow_capture
from cleanroom.operations.movement import workflow_call, require_move_count
from cleanroom.operations.workflow_capture import settings_fields, optics_payload
from standard_cleanroom_kernel_config import ALL_10_STAGES


SETUP_LIGHTS = {"Illu_Coax": 0.0, "Illu_1": 0.0, "Illu_2": 0.0}
MOVE_STAGES = frozenset(("Align_Z1", "Align_Y1", "Align_Z2", "Align_Y2"))
SAVED_START_STAGES = frozenset(START_RESTORE_STAGE_ORDER)


def optical_call(run, command, **values):
    root = services.PYTHON_ROOT.as_posix()
    arguments = {"schema_version": 12, "command": command,
        "state_path": root + "/log/cleanroom_optical_alignment_state.json",
        "output_path": root + "/log/cleanroom_optical_alignment_result.json", **values}
    result = run.call(CleanroomOpticalAlignmentStep, arguments)
    run.state["ui_text"] = services._canonical(result)
    if not result["ok"] or float(result["schema_version"]) != 12:
        raise ProgramRejected(41, str(result["status"]))
    return result


def _finish(run, action):
    return run.finish(0, "Standalone optical alignment ended at the best confirmed pose."
        if action == "complete" else "Standalone optical alignment cancelled; post-placement pose restored.")


def _best_move_pose(result):
    return validated_machine_positions_snapshot(
        machine_positions_from_params(pose_fields(result)), "move-only fresh machine positions"
    )


def _send_optimizer_move(run, result):
    stage = result["stage1"]
    allowed = allowed_move_stages(result.get("purpose"))
    if stage not in allowed:
        raise ProgramRejected(71, "Python proposed a stage outside the active optical move allowlist.")
    if stage.startswith("Camera_"):
        velocity_key, variable = "camera_velocity", "VelocityCameraMedium"
    elif stage == "Zoom":
        velocity_key, variable = "zoom_velocity", "VelocityZoom"
    else:
        velocity_key, variable = "align_velocity", "VelocityAlignMedium"
    if velocity_key not in run.state:
        # Only saved-start restoration needs these additional velocity readbacks.
        # Keep the already-selected backend move durable while obtaining one.
        run.state["pending_optical_move"] = dict(result)
        run.state["pending_optical_velocity_key"] = velocity_key
        return run.send("snapshot_pose", {"profile": "kernel_numeric", "variable": variable}, "move_velocity")
    return run.send("move_stage", {"stage": stage, "target_um": float(result["target1_um"]),
        "mode": "Absolute", "velocity_um_s": run.state[velocity_key], "wait_timeout_ms": 0}, "move_readback")


def _best_move_target(record):
    target = record["target_pose_um"]
    # Persisted move-only invocations retain the four-axis target they selected.
    if set(target) == set(OPTIMIZER_AXIS_ORDER):
        return validated_optimizer_pose(target, "move-only target")
    return validated_start_alignment_pose(target, "move-only target")


def _continue_best_move(run, machine):
    """Choose one allowed absolute move; finish only on a verified fresh pose."""
    record = run.state["best_move_only"]
    target = _best_move_target(record)
    observed = start_alignment_pose(machine)
    record["last_machine_positions_um"] = machine
    completed = record["completed_stages"]
    for stage in START_RESTORE_ALIGNMENT_STAGE_ORDER:
        if stage not in target:
            continue
        if stage in completed:
            continue
        if position_is_within_tolerance(observed[stage], target[stage]):
            completed.append(stage)
            continue
        record["pending_stage"] = stage
        record["status"] = "moving"
        return run.send("move_stage", {"stage": stage, "target_um": target[stage],
            "mode": "Absolute", "velocity_um_s": run.state["align_velocity"],
            "wait_timeout_ms": 0}, "best_move_readback",
            f"Move to best position only: {stage} -> {target[stage]:.3f} um.")
    mismatches = [stage for stage in target
                  if not position_is_within_tolerance(observed[stage], target[stage])]
    record.update(status="error" if mismatches else "complete", pending_stage=None,
                  final_pose_verified=not mismatches, completed_at_utc=utc_now_text())
    if mismatches:
        return run.finish(71, "Best-position final readback missed the target on " + ", ".join(mismatches))
    return run.finish(0, "Moved to the verified best position. No optimization was started.")


def _advance(run):
    state, phase = run.state, run.phase
    if phase == "start":
        result = workflow_call(run, "require_current_run",
            evidence_root_dir=services.PYTHON_ROOT.as_posix() + "/log/cleanroom_run_evidence")
        state.update(run_id=result["run_id"], run_evidence_dir=result["run_evidence_dir"])
        return run.send("snapshot_pose", {"profile": "fiducial_status"}, "check_reference")
    if phase == "check_reference":
        if not run.result.get("fiducialed", run.result.get("all_fiducialed", False)):
            raise ProgramRejected(31, "Stages are not fiducialed. Aborted before cleanroom motion.")
        return run.send("snapshot_pose", {"profile": "kernel_numeric", "variable": "VelocityAlignMedium"}, "velocity")
    if phase == "velocity":
        state["align_velocity"] = float(run.result["value"])
        if state["align_velocity"] <= 0:
            raise ProgramRejected(61, "Velocity variable was not positive.")
        return run.send("snapshot_pose", {"profile": "stage_list", "stages": "all_10"}, "setup_pose",
            "Choose optimization with a light-spot ROI, or move to the last successful run's best position only.")
    if phase == "setup_pose":
        state["setup_pose"] = pose_fields(run.result)
        return run.send("snapshot_settings", {"profile": "bundle"}, "setup_settings")
    if phase == "setup_settings":
        state["setup_settings"] = settings_fields(run.result)
        return run.send("capture_frame", {}, "setup")
    if phase == "setup":
        exposure = state["setup_settings"]["camera_exposure"]
        result = optical_call(run, "start_session", image_path=services.MACHINE_IMAGE_PATHS[0],
            camera_id="CAM_12", commanded_camera_settings={"exposure": exposure, **SETUP_LIGHTS},
            run_id=state["run_id"], run_evidence_dir=state["run_evidence_dir"],
            **state["setup_pose"], **state["setup_settings"])
        require_move_count(result, 0)
        if result["action"] == "cancelled":
            return _finish(run, "cancelled")
        if result["action"] == "move_best_only":
            best = copy.deepcopy(result["best_position"])
            if best.get("run_id") != state["run_id"]:
                raise ProgramRejected(41, "The selected best position belongs to another run.")
            state["best_move_only"] = {
                "operator_action": "move_best_only", "selected_at_utc": utc_now_text(),
                "best_position": best,
                "target_pose_um": start_alignment_pose(best["machine_positions_um"]),
                "status": "awaiting_fresh_pose", "completed_stages": [],
                "pending_stage": None, "final_pose_verified": False,
            }
            return run.send("snapshot_pose", {"profile": "stage_list", "stages": "all_10"},
                            "best_move_begin", "Read current positions before moving to the saved best only.")
        if result["action"] != "loop":
            raise ProgramRejected(41, str(result["status"]))
        payload = optics_payload((exposure, 0.0, 0.0, 0.0, 0.0), settle_ms=50)
        payload["set_exposure"] = False
        return run.send("set_optics", payload, "next_operation")
    if phase == "best_move_begin":
        machine = _best_move_pose(run.result)
        state["best_move_only"]["initial_machine_positions_um"] = copy.deepcopy(machine)
        return _continue_best_move(run, machine)
    if phase == "best_move_readback":
        return run.send("snapshot_pose", {"profile": "stage_list", "stages": "all_10"}, "best_move_verify")
    if phase == "best_move_verify":
        record = state["best_move_only"]
        stage = record["pending_stage"]
        target = _best_move_target(record)
        if stage not in target or stage in record["completed_stages"]:
            raise ProgramRejected(71, "Move-only readback has no matching pending alignment stage.")
        machine = _best_move_pose(run.result)
        record["last_machine_positions_um"] = machine
        if not position_is_within_tolerance(start_alignment_pose(machine)[stage], target[stage]):
            record.update(status="error", final_pose_verified=False)
            return run.finish(71, f"Best-position move readback missed the target on {stage}; no further move was issued.")
        record["completed_stages"].append(stage)
        record["pending_stage"] = None
        return _continue_best_move(run, machine)
    if phase == "next_operation":
        return run.send("snapshot_pose", {"profile": "stage_list", "stages": "all_10"}, "choose_operation")
    if phase == "choose_operation":
        result = optical_call(run, "next_operation", **pose_fields(run.result))
        action = result["action"]
        if action not in {"move", "capture", "complete", "cancelled"}:
            raise ProgramRejected(41, str(result["status"]))
        require_move_count(result, 1 if action == "move" else 0)
        if action in {"complete", "cancelled"}:
            return _finish(run, action)
        if action == "move":
            return _send_optimizer_move(run, result)
        # Preserve the existing fixed recipe: settings-before, grab/write,
        # then all ten readbacks. Its schema-1 name does not add pose-before.
        return run.send("capture_frame", {"camera": "CAM_12", "filename": "python_vision_input.bmp",
            "capture_id": "compiled_capture", "bracket_pose": True, "pose_stages": list(ALL_10_STAGES),
            "setting_lines": ["cam_12_ExpTime", "Illu_Coax", "Illu_1", "Illu_2"]}, "record_frame")
    if phase == "move_velocity":
        state[state.pop("pending_optical_velocity_key")] = float(run.result["value"])
        return _send_optimizer_move(run, state.pop("pending_optical_move"))
    if phase == "move_readback":
        return run.send("snapshot_pose", {"profile": "stage_list", "stages": "all_10"}, "record_move")
    if phase == "record_move":
        result = optical_call(run, "record_move", **pose_fields(run.result))
        require_move_count(result, 0)
        if result["action"] != "move_recorded":
            raise ProgramRejected(41, str(result["status"]))
        return run.send("snapshot_pose", {"profile": "stage_list", "stages": "all_10"}, "choose_operation")
    if phase == "record_frame":
        result = optical_call(run, "record_frame", image_path=services.MACHINE_IMAGE_PATHS[0],
            **pose_fields(run.result.get("after_pose", run.result)),
            **settings_fields({"values": run.result.get("settings", run.result),
                               "last_change_times": run.result.get("last_change_times", run.result)}))
        require_move_count(result, 0)
        if result["action"] in {"frame_recorded", "sample_recorded"}:
            return run.send("snapshot_pose", {"profile": "stage_list", "stages": "all_10"}, "choose_operation")
        if result["action"] == "set_exposure":
            exposure = float(result["target_exposure"])
            if exposure > 0:
                payload = optics_payload((exposure, 0.0, 0.0, 0.0, 0.0), settle_ms=50)
                payload.update(set_illu_coax=False, set_illu_1=False, set_illu_2=False)
                return run.send("set_optics", payload, "next_operation")
        raise ProgramRejected(41, str(result["status"]))
    raise ValueError(f"Unknown optical phase: {phase}")


def step(context):
    with Workflow(context, "optical_alignment", sources=(__file__, workflow.__file__, services.__file__,
                  movement.__file__, workflow_capture.__file__)) as run:
        try:
            return _advance(run)
        except ProgramRejected as rejection:
            return run.finish(rejection.code, str(rejection))


step.uses_compatibility_memory = True
