"""Move both towers through the existing relative safe-position sequence.

Each move retains the measured before position, a separate fresh start
readback for the kernel, and the measured after position used for validation.
"""
from cleanroom.operations import movement
from cleanroom.runtime import workflow
from cleanroom.runtime.workflow import Workflow
from cleanroom.services import workflow_calls

MOVES = (("Align_Y1", 30000.0), ("Align_X1", -50000.0), ("Align_Z1", 50000.0),
         ("Align_Y2", 30000.0), ("Align_X2", 50000.0), ("Align_Z2", -50000.0))
STATUS = ("Safe position relative moves, in order: Align_Y1 +30000 um; Align_X1 -50000 um; "
          "Align_Z1 +50000 um; Align_Y2 +30000 um; Align_X2 +50000 um; Align_Z2 -50000 um.")


def step(context):
    with Workflow(context, "safe_position", sources=(__file__, movement.__file__,
                  workflow.__file__, workflow_calls.__file__)) as run:
        state, phase = run.state, run.phase
        if phase == "start":
            return run.send("snapshot_pose", {"profile": "fiducial_status"}, "check_reference", context.entry_id)
        if phase == "check_reference":
            if not run.result.get("fiducialed", run.result.get("all_fiducialed")):
                return run.finish(31, "Stages are not fiducialed. Aborted before cleanroom motion.")
            return run.send("snapshot_pose", {"profile": "kernel_numeric", "variable": "VelocityAlignMedium"}, "check_speed")
        if phase == "check_speed":
            state["speed"] = float(run.result.get("value", 0.0))
            if state["speed"] <= 0.0:
                return run.finish(61, "Velocity variable was not positive.")
            state.update(move_index=0, ui_text=STATUS)
            phase = "measure_before"
        if phase == "measure_before":
            stage, _ = MOVES[state["move_index"]]
            return run.send("snapshot_pose", {"profile": "single_stage", "stage": stage}, "measure_start")
        if phase == "measure_start":
            stage, _ = MOVES[state["move_index"]]
            state["before_um"] = movement.position(run.result, stage)
            return run.send("snapshot_pose", {"profile": "single_stage", "stage": stage}, "move_axis")
        if phase == "move_axis":
            stage, delta = MOVES[state["move_index"]]
            return run.send("move_stage", {"stage": stage, "target_um": delta, "mode": "Relative",
                "velocity_um_s": state["speed"], "wait_timeout_ms": 0,
                "start_position_um": movement.position(run.result, stage)}, "measure_after")
        if phase == "measure_after":
            stage, _ = MOVES[state["move_index"]]
            return run.send("snapshot_pose", {"profile": "single_stage", "stage": stage}, "validate_move")
        if phase == "validate_move":
            stage, delta = MOVES[state["move_index"]]
            failure = movement.validate(run, "validate_safe_position_relative_move", stage=stage,
                requested_delta_um=delta, tolerance_um=1.0,
                before_um=movement.measured(state["before_um"]),
                after_um=movement.measured(movement.position(run.result, stage)))
            if failure:
                return failure
            state["move_index"] += 1
            if state["move_index"] == len(MOVES):
                return run.finish(0, "Both cleanroom arms and balls reached the requested relative safe position.")
            stage, _ = MOVES[state["move_index"]]
            return run.send("snapshot_pose", {"profile": "single_stage", "stage": stage}, "measure_start")
        raise ValueError(f"Unknown safe positioning phase: {phase}")


step.uses_compatibility_memory = True
