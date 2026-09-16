"""Combined Ball 1/2 alignment, entered through its unchanged YASE wrapper.

Python owns the sequence below. The existing workflow classes own geometry,
calibration, review decisions and memory. Every machine action uses run.send.
"""
from cleanroom.runtime import workflow
from cleanroom.runtime.workflow import Workflow, ProgramRejected, pose_fields
from cleanroom.services import workflow_calls as services
from cleanroom.operations import movement, workflow_capture, review_autofocus
from cleanroom.operations.movement import (
    advance_direct_moves, advance_planned_moves, workflow_call, require_move_count,
)
from cleanroom.operations.workflow_capture import advance_capture_review, optics_payload
from cleanroom.programs import combined_views as views


# These transitions precede the corresponding camera view. The 4.2.0 plan
# parks Ball 1 using the existing Y-then-Z calculation before Ball 2 begins.
TRANSITION_BEFORE_CAPTURE = {
    "2.2.1": "2.2.0", "4.1.1R": "4.1.0", "6.1.1R": "4.2.0",
    "6.2.1": "6.2.0", "8.1.1R": "8.1.0",
}

RUN_START_PARAMETER_KEYS = (
    "run_name", "top_view_laser_short_edge_um", "side_view_lasing_to_air_height_um",
    "focal_length_ball_lens_um", "laser_overhead_um", "ball_diameter_um",
    "ball_refractive_index",
)


def _advance(run):
    state = run.state
    while True:
        phase = state["phase"]
        if phase == "start":
            return run.send("snapshot_pose", {"profile": "fiducial_status"}, "begin_run",
                            "SUB_CleanroomCombinedWorkflow_Guarded")
        if phase == "begin_run":
            if not run.result.get("fiducialed", run.result.get("all_fiducialed", False)):
                raise ProgramRejected(31, "Stages are not fiducialed. Aborted before cleanroom motion.")
            workflow_call(run, "require_calibration", target="ball_1")
            workflow_call(run, "require_calibration", target="ball_2")
            parameters = state.get("entry_input", {})
            result = workflow_call(run, "begin_run",
                evidence_root_dir=services.PYTHON_ROOT.as_posix() + "/log/cleanroom_run_evidence",
                **{key: parameters[key] for key in RUN_START_PARAMETER_KEYS if key in parameters})
            run.write_record("cleanroom_start_run_result.json", services._canonical(result))
            if result["action"] == "run_start_cancelled":
                return run.finish(0, "Combined Start Run was cancelled; existing cleanroom memory "
                                  "was preserved and no motion was requested.")
            if result["action"] != "run_started":
                raise ProgramRejected(41, str(result["status"]))
            state.update(run_id=result["run_id"], run_evidence_dir=result["run_evidence_dir"])
            return run.send("snapshot_pose", {"profile": "kernel_numeric", "variable": "VelocityCameraMedium"},
                            "camera_velocity", result["run_id"])
        if phase == "camera_velocity":
            state["camera_velocity"] = float(run.result["value"])
            if state["camera_velocity"] <= 0:
                raise ProgramRejected(61, "Velocity variable was not positive.")
            return run.send("snapshot_pose", {"profile": "kernel_numeric", "variable": "VelocityAlignMedium"},
                            "align_velocity")
        if phase == "align_velocity":
            state["align_velocity"] = float(run.result["value"])
            if state["align_velocity"] <= 0:
                raise ProgramRejected(61, "Velocity variable was not positive.")
            state.update(phase="entry_ball_1", motion={})
        elif phase in {"entry_ball_1", "entry_ball_2"}:
            target = "ball_1" if phase == "entry_ball_1" else "ball_2"
            decision = advance_planned_moves(run, state["motion"],
                transition_id="1.2.0" if target == "ball_1" else "5.2.0",
                target=target, entry=True, phase=phase)
            if decision is not None:
                return decision
            state.update(motion={}, phase="entry_ball_2" if target == "ball_1" else "next_capture",
                         capture_index=0)
        elif phase == "next_capture":
            if state["capture_index"] == len(views.CAPTURE_ORDER):
                workflow_call(run, "mark_workflow_ready", target="ball_2")
                state.update(phase="final_ball_2", motion={})
                continue
            capture_id = views.CAPTURE_ORDER[state["capture_index"]]
            state.update(capture_id=capture_id, motion={}, capture={})
            state["phase"] = "transition_to_view" if capture_id in TRANSITION_BEFORE_CAPTURE else "camera_setup"
        elif phase == "transition_to_view":
            transition = TRANSITION_BEFORE_CAPTURE[state["capture_id"]]
            decision = advance_planned_moves(run, state["motion"], transition_id=transition,
                target="ball_1" if transition.startswith(("2", "4")) else "ball_2", phase=phase)
            if decision is not None:
                return decision
            if transition == "4.2.0":
                workflow_call(run, "mark_workflow_ready", target="ball_1")
            state.update(phase="camera_setup", motion={})
        elif phase == "camera_setup":
            capture_id = state["capture_id"]
            state["camera_moves"] = list(views.CAMERA_POSES.get(capture_id, ()))
            if capture_id in views.CENTERED_VIEWS:
                return run.send("snapshot_pose", {"profile": "stage_list", "stages": "all_10"}, "camera_center")
            state["phase"] = "camera_moves"
        elif phase == "camera_center":
            result = workflow_call(run, "next_camera_center_move", capture_id=state["capture_id"],
                                   **pose_fields(run.result))
            run.write_record("cleanroom_" + state["capture_id"].replace(".", "_") + "_camera_center_result.json",
                             services._canonical(result))
            if result["action"] != "camera_center_move_requested":
                raise ProgramRejected(41, str(result["status"]))
            require_move_count(result, 2)
            state["camera_moves"] = [("Camera_X", float(result["target_camera_x_um"])),
                                     ("Camera_Z", float(result["target_camera_z_um"])), *state["camera_moves"]]
            state["phase"] = "camera_moves"
        elif phase == "camera_moves":
            decision = advance_direct_moves(run, state["motion"], state["camera_moves"], phase=phase)
            if decision is not None:
                return decision
            state["phase"] = "capture_review"
        elif phase == "capture_review":
            capture_id = state["capture_id"]
            decision = advance_capture_review(run, state["capture"], capture_id=capture_id,
                settings=views.CAPTURE_SETTINGS[capture_id], focus_required=capture_id in views.FOCUS_REQUIRED,
                phase=phase)
            if decision is not None:
                return decision
            state["capture_index"] += 1
            state["phase"] = "next_capture"
        elif phase in {"final_ball_1", "final_ball_2"}:
            target = "ball_1" if phase == "final_ball_1" else "ball_2"
            decision = advance_planned_moves(run, state["motion"],
                transition_id="9.1.0" if target == "ball_2" else "9.2.0", target=target, phase=phase)
            if decision is not None:
                return decision
            if target == "ball_2":
                state.update(phase="final_ball_1", motion={})
            else:
                return run.send("snapshot_pose", {"profile": "stage_list", "stages": "all_10"}, "final_measurement")
        elif phase == "final_measurement":
            result = workflow_call(run, "final_ball_to_laser", **pose_fields(run.result))
            run.write_record("cleanroom_final_ball_to_laser.json", services._canonical(result))
            state.update(phase="inspection_camera", motion={})
            state["ui_text"] = ("Final placement location - inspection camera pose: Camera X -36967.500, "
                                "Camera Y -45371.250, Camera Z -96066.750, Zoom 6000.000 um.")
        elif phase == "inspection_camera":
            decision = advance_direct_moves(run, state["motion"], views.FINAL_INSPECTION_POSE, phase=phase)
            if decision is not None:
                return decision
            return run.send("snapshot_pose", {"profile": "stage_list", "stages": "all_10"}, "inspection_pose")
        elif phase == "inspection_pose":
            state["inspection_pose"] = pose_fields(run.result)
            return run.send("set_optics", optics_payload(views.FINAL_INSPECTION_SETTINGS, settle_ms=50),
                            "inspection_settings")
        elif phase == "inspection_settings":
            return run.send("snapshot_settings", {"profile": "bundle"}, "inspection_capture")
        elif phase == "inspection_capture":
            return run.send("capture_frame", {}, "inspection_review")
        elif phase == "inspection_review":
            workflow_call(run, "review_final_inspection", image_path=services.MACHINE_IMAGE_PATHS[0],
                          **state["inspection_pose"])
            return run.send("snapshot_pose", {"profile": "stage_list", "stages": "all_10"}, "complete_run")
        elif phase == "complete_run":
            result = workflow_call(run, "complete_run", transition_id="9.3.0",
                image_path=services.MACHINE_IMAGE_PATHS[0], **pose_fields(run.result),
                evidence_root_dir=services.PYTHON_ROOT.as_posix() + "/log/cleanroom_run_evidence")
            run.write_record("cleanroom_complete_run.json", services._canonical(result))
            return run.finish(0, "Combined Ball 1 then Ball 2 workflow, final placement, and final inspection complete.")
        else:
            raise ValueError(f"Unknown Combined phase: {phase}")


def step(context):
    """One durable host turn, using the same command/receipt interface."""
    with Workflow(context, "combined_workflow", sources=(__file__, views.__file__, workflow.__file__,
                  movement.__file__, workflow_capture.__file__, review_autofocus.__file__, services.__file__)) as run:
        try:
            return _advance(run)
        except ProgramRejected as rejection:
            return run.finish(rejection.code, str(rejection))


step.uses_compatibility_memory = True
