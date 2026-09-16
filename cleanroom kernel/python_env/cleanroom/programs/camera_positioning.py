"""Position the camera at an existing cleanroom view, then restore its exposure.

Only camera X, Z, Zoom and Y move, in that order. Program defaults below are
copied exactly from the previous source; tower axes are never moved.
"""
import json

from cleanroom.programs.ball_alignment import CleanroomWorkflowStep
from cleanroom.runtime import workflow
from cleanroom.runtime.workflow import Workflow, measurement_arguments
from cleanroom.services import workflow_calls

CAMERA_VIEWS = {'1.1': {'positions': [('Camera_X', -74996.25),
                       ('Camera_Z', -60395.25),
                       ('Zoom', 0.0),
                       ('Camera_Y', -44001.0)],
         'exposure': 10990.0},
 '2.1': {'positions': [('Camera_X', -38997.0),
                       ('Camera_Z', -97694.25),
                       ('Zoom', 0.0),
                       ('Camera_Y', -45495.75)],
         'exposure': 10990.0},
 '5.1': {'positions': [('Camera_X', -3500.25),
                       ('Camera_Z', -119193.75),
                       ('Zoom', 0.0),
                       ('Camera_Y', -45996.75)],
         'exposure': 10990.0},
 '6.1': {'positions': [('Camera_X', -38997.0),
                       ('Camera_Z', -97694.25),
                       ('Zoom', 0.0),
                       ('Camera_Y', -45996.75)],
         'exposure': 10990.0}}


def step(context):
    prefix = "SUB_CleanroomCameraOnly_To_"
    view = context.entry_id.removeprefix(prefix)
    if not context.entry_id.startswith(prefix) or view not in CAMERA_VIEWS:
        raise ValueError("Unknown camera view")
    defaults = CAMERA_VIEWS[view]
    with Workflow(context, "camera_only_" + view.replace(".", "_"),
                  sources=(__file__, workflow.__file__, workflow_calls.__file__)) as run:
        state, phase = run.state, run.phase
        if phase == "start":
            return run.send("snapshot_pose", {"profile": "fiducial_status"}, "check_reference", context.entry_id)
        if phase == "check_reference":
            if not run.result.get("fiducialed", run.result.get("all_fiducialed")):
                return run.finish(31, "Stages are not fiducialed. Camera-only move aborted.")
            return run.send("snapshot_pose", {"profile": "kernel_numeric", "variable": "VelocityCameraMedium"}, "check_speed")
        if phase == "check_speed":
            speed = float(run.result.get("value", 0.0))
            if speed <= 0.0:
                return run.finish(61, "Velocity variable was not positive.")
            state.update(camera_speed=speed, move_index=0,
                         ui_text=f"Camera-only cleanroom move to {view}; tower axes are not moved.")
            phase = "move_camera"
        if phase == "read_position":
            stage, target = defaults["positions"][state["move_index"]]
            return run.send("snapshot_pose", {"profile": "single_stage", "stage": stage}, "validate_position")
        if phase == "validate_position":
            stage, target = defaults["positions"][state["move_index"]]
            positions = run.result.get("positions", run.result)
            from standard_cleanroom_kernel_config import STAGE_RESULT_FIELDS
            readback = positions.get(stage, positions.get(STAGE_RESULT_FIELDS[stage],
                        run.result.get("position_um", run.result.get("readback_um"))))
            arguments = measurement_arguments("validate_stage_readback")
            arguments.update(stage=stage, tolerance_um=1.0, expected_target_um=target,
                             readback_um=float(f"{float(readback):.6f}"))
            result = run.call(CleanroomWorkflowStep, arguments)
            state["ui_text"] = json.dumps(result, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
            if not result["ok"] or float(result["schema_version"]) != 4.0:
                return run.finish(41, str(result["status"]))
            state["move_index"] += 1
            phase = "move_camera"
        if phase == "move_camera":
            if state["move_index"] == len(defaults["positions"]):
                return run.send("set_optics", {"set_exposure": True, "set_illu_coax": False,
                    "set_illu_1": False, "set_illu_2": False, "exposure": defaults["exposure"],
                    "illu_coax": 0.0, "illu_1": 0.0, "illu_2": 0.0,
                    "settle_ms": 0, "readback": True}, "complete")
            stage, target = defaults["positions"][state["move_index"]]
            return run.send("move_stage", {"stage": stage, "target_um": target, "mode": "Absolute",
                "velocity_um_s": 1000.0 if stage == "Zoom" else state["camera_speed"],
                "wait_timeout_ms": 0}, "read_position")
        if phase == "complete":
            return run.finish(0, f"{view} camera-only setup complete.")
        raise ValueError(f"Unknown camera positioning phase: {phase}")


step.uses_compatibility_memory = True
