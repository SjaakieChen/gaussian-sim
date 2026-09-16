"""Shared readback checks for resumable camera and tower positioning."""
import json

from standard_cleanroom_kernel_config import STAGE_RESULT_FIELDS
from cleanroom.programs.ball_alignment import CleanroomWorkflowStep
from cleanroom.runtime.workflow import measurement_arguments, pose_fields, ProgramRejected


def position(result, stage):
    positions = result.get("positions", result)
    return float(positions.get(stage, positions.get(STAGE_RESULT_FIELDS[stage],
                 result.get("position_um", result.get("readback_um")))))


def measured(value):
    """Match the established six-decimal measurement handoff."""
    return float(f"{float(value):.6f}")


def validate(run, command, **values):
    arguments = measurement_arguments(command)
    arguments.update(values)
    result = run.call(CleanroomWorkflowStep, arguments)
    run.state["ui_text"] = json.dumps(result, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    if not result["ok"] or float(result["schema_version"]) != 4.0:
        return run.finish(41, str(result["status"]))
    return None


def workflow_call(run, command, **values):
    """Use the existing measurement decisions and their schema-4 guard."""
    arguments = measurement_arguments(command)
    arguments.update(values)
    result = run.call(CleanroomWorkflowStep, arguments)
    run.state["ui_text"] = json.dumps(result, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    if not result["ok"] or float(result["schema_version"]) != 4:
        raise ProgramRejected(41, str(result["status"]))
    return result


def require_move_count(result, expected):
    if float(result["move_count"]) != expected:
        raise ProgramRejected(91, "Python action and move_count did not match the YASE contract.")


def advance_direct_moves(run, state, moves, *, phase):
    """Serial absolute moves, each followed by the original separate readback."""
    index = state.setdefault("index", 0)
    if index >= len(moves):
        return None
    stage, target = moves[index]
    step = state.get("step", "move")
    if step == "move":
        state["step"] = "moved"
        speed = 1000.0 if stage == "Zoom" else run.state["camera_velocity"]
        return run.send("move_stage", {"stage": stage, "target_um": target,
            "mode": "Absolute", "velocity_um_s": speed, "wait_timeout_ms": 0}, phase)
    if step == "moved":
        state["step"] = "readback"
        return run.send("snapshot_pose", {"profile": "single_stage", "stage": stage}, phase)
    if step == "readback":
        workflow_call(run, "validate_stage_readback", stage=stage, tolerance_um=1.0,
                      expected_target_um=measured(target), readback_um=measured(position(run.result, stage)))
        state.update(index=index + 1, step="move")
        return advance_direct_moves(run, state, moves, phase=phase)
    raise ValueError(f"Unknown direct move step: {step}")


def advance_planned_moves(run, state, *, transition_id, target, phase, entry=False):
    """Run a once-only entry plan or loop over an existing transition plan.

    Entry planning returns four moves once. Re-requesting entry would invalidate
    its calibration contract. Transitions return one move per request and loop
    until complete. Both retain all-ten-axis readbacks and record_applied_move.
    """
    step = state.get("step", "start")
    if step == "start":
        state["step"] = "plan"
        return run.send("snapshot_pose", {"profile": "stage_list", "stages": "all_10"}, phase)
    if step == "plan":
        args = {"target": target} if entry else {"transition_id": transition_id}
        result = workflow_call(run, "next_entry_move" if entry else "next_transition_move",
                               **args, **pose_fields(run.result))
        action = result["action"]
        if action == "transition_complete":
            require_move_count(result, 0)
            return None
        if action not in {"entry_move_requested", "move_requested"}:
            raise ProgramRejected(41, str(result["status"]))
        require_move_count(result, 4 if action == "entry_move_requested" else 1)
        state.update(moves=[(result[f"stage{i}"], float(result[f"target{i}_um"]))
                            for i in range(1, int(result["move_count"]) + 1)], index=0, step="move")
        step = "move"
    if step == "readback":
        stage, _ = state["moves"][state["index"]]
        workflow_call(run, "record_applied_move", transition_id=transition_id,
                      stage=stage, **pose_fields(run.result))
        state["index"] += 1
        state["step"] = step = "move"
    if step == "move":
        if state["index"] == len(state["moves"]):
            if entry:
                return None
            state["step"] = "start"
            return advance_planned_moves(run, state, transition_id=transition_id,
                                         target=target, phase=phase)
        stage, destination = state["moves"][state["index"]]
        tower = "1" if target == "ball_1" else "2"
        if stage not in {f"Align_{axis}{tower}" for axis in "XYZ"}:
            raise ProgramRejected(71, "Python proposed a stage outside the active tower allowlist.")
        state["step"] = "moved"
        return run.send("move_stage", {"stage": stage, "target_um": destination,
            "mode": "Absolute", "velocity_um_s": run.state["align_velocity"], "wait_timeout_ms": 0}, phase)
    if step == "moved":
        state["step"] = "readback"
        return run.send("snapshot_pose", {"profile": "stage_list", "stages": "all_10"}, phase)
    raise ValueError(f"Unknown planned move step: {step}")
