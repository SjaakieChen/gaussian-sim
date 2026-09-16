"""Standalone autofocus using the same five-sample operation as Combined.

The existing autofocus class owns the scoring box, samples, search decisions
and operator reviews. Machine actions continue through the fixed YASE kernel.
"""
from cleanroom.runtime import workflow
from cleanroom.runtime.workflow import Workflow, ProgramRejected
from cleanroom.services import workflow_calls as services
from cleanroom.operations import movement, review_autofocus
from cleanroom.operations.movement import workflow_call, position, measured, require_move_count
from cleanroom.operations.review_autofocus import autofocus_call, advance_review_autofocus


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
        return run.send("snapshot_pose", {"profile": "kernel_numeric", "variable": "VelocityCameraMedium"}, "camera_velocity")
    if phase == "camera_velocity":
        state["camera_velocity"] = float(run.result["value"])
        if state["camera_velocity"] <= 0:
            raise ProgramRejected(61, "Velocity variable was not positive.")
        return run.send("snapshot_pose", {"profile": "single_stage", "stage": "Camera_Y"}, "capture",
            "Cleanroom autofocus: draw the scoring box, then scan five Camera_Y positions per window with no prompt between samples.")
    if phase == "capture":
        state["current_y"] = measured(position(run.result, "Camera_Y"))
        return run.send("capture_frame", {}, "setup")
    if phase == "setup":
        result = autofocus_call(run, "autofocus_start", run_id=state["run_id"],
            run_evidence_dir=state["run_evidence_dir"], current_camera_y_um=state["current_y"])
        if not result["ok"] or float(result["schema_version"]) != 6:
            raise ProgramRejected(41, str(result["status"]))
        require_move_count(result, 0)
        if result["action"] == "cancelled":
            return run.finish(0, "Autofocus session complete.")
        if result["action"] == "snapshot_current":
            state.update(phase="autofocus", focus={"step": "accept_current_pose", "result": result})
            return run.send("snapshot_pose", {"profile": "stage_list", "stages": "all_10"}, "autofocus")
        if result["action"] != "loop":
            raise ProgramRejected(41, str(result["status"]))
        state.update(phase="autofocus", focus={"step": "next_target", "current_y": state["current_y"]})
        phase = "autofocus"
    if phase == "autofocus":
        decision = advance_review_autofocus(run, state["focus"], capture_id=None, roi=None, phase=phase)
        if decision is not None:
            return decision
        if state["focus"].get("completed"):
            message = (state["focus"]["result"]["status"] if state["focus"]["result"].get("acceptance_mode") in {"operator_current", "operator_skipped"}
                       else "Autofocus session complete.")
            return run.finish(0, message)
        raise ProgramRejected(41, str(state["focus"]["result"]["status"]))
    raise ValueError(f"Unknown autofocus phase: {phase}")


def step(context):
    with Workflow(context, "autofocus", sources=(__file__, workflow.__file__, services.__file__,
                  movement.__file__, review_autofocus.__file__)) as run:
        try:
            return _advance(run)
        except ProgramRejected as rejection:
            return run.finish(rejection.code, str(rejection))


step.uses_compatibility_memory = True
