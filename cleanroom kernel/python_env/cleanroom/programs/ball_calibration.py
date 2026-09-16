"""Record Ball 1 at 1.1 or Ball 2 at 5.1 from fresh machine readbacks.

The operator positions the machine beforehand. This program requests no moves.
Existing calibration validation, record formats and shared memory are retained.
"""
import json

from cleanroom.programs.ball_alignment import CleanroomWorkflowStep
from cleanroom.runtime import workflow
from cleanroom.runtime.workflow import Workflow, measurement_arguments, pose_fields
from cleanroom.services import workflow_calls


def step(context):
    ball = "ball_1" if context.entry_id == "SUB_CleanroomCalibrateBall1_At_1.1_ReadOnly" else "ball_2"
    if context.entry_id not in {"SUB_CleanroomCalibrateBall1_At_1.1_ReadOnly", "SUB_CleanroomCalibrateBall2_At_5.1_ReadOnly"}:
        raise ValueError("Unknown ball calibration entry")
    program_id = "calibrate_" + ball
    with Workflow(context, program_id, sources=(__file__, workflow.__file__, workflow_calls.__file__)) as run:
        phase = run.phase
        if phase == "start":
            return run.send("snapshot_pose", {"profile": "fiducial_status"}, "check_reference", context.entry_id)
        if phase == "check_reference":
            if not run.result.get("fiducialed", run.result.get("all_fiducialed")):
                return run.finish(31, "Stages are not fiducialed. Calibration aborted before Python.")
            return run.send("snapshot_pose", {"profile": "stage_list", "stages": "all_10"}, "save_calibration")
        if phase == "save_calibration":
            arguments = measurement_arguments("record_calibration")
            arguments.update(target=ball, tower="tower_1" if ball == "ball_1" else "tower_2",
                             calibration_position_id="1.1" if ball == "ball_1" else "5.1")
            arguments.update(pose_fields(run.result))
            run.write_record(f"cleanroom_calibration_{ball}_input.json", json.dumps(arguments, separators=(",", ":")))
            result = run.call(CleanroomWorkflowStep, arguments)
            run.write_record(f"cleanroom_calibration_{ball}_result.json", json.dumps(result, sort_keys=True, separators=(",", ":")))
            if not result["ok"] or float(result["schema_version"]) != 4.0:
                return run.finish(41, str(result["status"]))
            return run.finish(0, f"{ball} calibration recorded. No stage move was requested.")
        raise ValueError(f"Unknown ball calibration phase: {phase}")


step.uses_compatibility_memory = True
