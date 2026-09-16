"""The existing five-sample autofocus dialogue, resumed through kernel actions.

This operation sequences CleanroomAutofocusStep. It does not choose a scan,
score an image, change a budget, or substitute the separate bounded autofocus.
"""
import json

from cleanroom.programs.autofocus import CleanroomAutofocusStep
from cleanroom.services import workflow_calls as services
from cleanroom.operations.movement import (
    advance_direct_moves, measured, position, require_move_count,
)


def autofocus_arguments(command):
    root = services.PYTHON_ROOT.as_posix()
    arguments = {"schema_version": 6, "command": command,
            "state_path": root + "/log/cleanroom_autofocus_state.json",
            "output_path": root + "/log/cleanroom_autofocus_result.json"}
    if command in {"autofocus_start", "autofocus_record_step", "autofocus_window_review"}:
        arguments["image_path"] = services.MACHINE_IMAGE_PATHS[0]
    return arguments


def autofocus_call(run, command, **values):
    arguments = autofocus_arguments(command)
    arguments.update(values)
    result = run.call(CleanroomAutofocusStep, arguments)
    run.state["ui_text"] = json.dumps(result, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return result


def _valid(result):
    return result["ok"] and float(result["schema_version"]) == 6


def advance_review_autofocus(run, state, *, capture_id, roi, phase):
    """Return a kernel decision, or None when the caller must retake its frame."""
    def call(command, **values):
        result = autofocus_call(run, command, **values)
        state["result"] = result
        return result

    while True:
        step = state.get("step", "start")
        if step == "skip":
            result = call("autofocus_skip_current", capture_id=capture_id,
                run_id=run.state["run_id"], run_evidence_dir=run.state["run_evidence_dir"])
            if not _valid(result):
                return None
            require_move_count(result, 0)
            if result["action"] != "snapshot_current":
                return None
            state["step"] = "accept_current_pose"
            return run.send("snapshot_pose", {"profile": "stage_list", "stages": "all_10"}, phase)
        elif step == "start":
            state["step"] = "start_focus"
            return run.send("snapshot_pose", {"profile": "single_stage", "stage": "Camera_Y"}, phase)
        if step == "start_focus":
            state["current_y"] = measured(position(run.result, "Camera_Y"))
            values = {key: measured(roi[key]) for key in (
                "roi_x1", "roi_y1", "roi_x2", "roi_y2", "roi_center_x", "roi_center_y", "roi_radius")}
            result = call("autofocus_start", capture_id=capture_id,
                run_id=run.state["run_id"], run_evidence_dir=run.state["run_evidence_dir"],
                roi_kind=roi["roi_kind"], current_camera_y_um=state["current_y"], **values)
            if not _valid(result):
                return None
            require_move_count(result, 0)
            if result["action"] == "snapshot_current":
                state["step"] = "accept_current_pose"
                return run.send("snapshot_pose", {"profile": "stage_list", "stages": "all_10"}, phase)
            if result["action"] != "loop":
                return None
            state["step"] = "next_target"
        elif step == "next_target":
            result = call("autofocus_next_target")
            if not _valid(result) or result["action"] != "move":
                return None
            require_move_count(result, 1)
            state.update(target=float(result["target_camera_y_um"]), motion={},
                         after_move="sample_pose", step="moving")
        elif step == "moving":
            decision = advance_direct_moves(run, state["motion"],
                [("Camera_Y", state["target"])], phase=phase)
            if decision is not None:
                return decision
            state["step"] = "settled"
            return run.send("delay", {"milliseconds": 50}, phase)
        elif step == "settled":
            state["step"] = state["after_move"]
            return run.send("snapshot_pose", {"profile": "single_stage", "stage": "Camera_Y"}, phase)
        elif step == "sample_pose":
            state["current_y"] = measured(position(run.result, "Camera_Y"))
            state["step"] = "record_sample"
            return run.send("capture_frame", {}, phase)
        elif step == "record_sample":
            result = call("autofocus_record_step", current_camera_y_um=state["current_y"],
                           commanded_camera_y_um=measured(state["target"]))
            if not _valid(result):
                return None
            require_move_count(result, 0)
            if result["action"] == "continue_batch":
                state["step"] = "next_target"
            elif result["action"] == "batch_ready":
                state["step"] = "analyze"
            else:
                return None
        elif step == "analyze":
            result = call("autofocus_batch_review")
            if not _valid(result):
                return None
            if result["action"] == "move_to_best":
                require_move_count(result, 1)
                state.update(target=float(result["target_camera_y_um"]), motion={},
                             after_move="review_pose", step="moving")
            elif result["action"] == "review_without_move":
                require_move_count(result, 0)
                state["step"] = "review"
            else:
                return None
        elif step == "review_pose":
            state["current_y"] = measured(position(run.result, "Camera_Y"))
            state["step"] = "review"
        elif step == "review":
            result = call("autofocus_window_review", current_camera_y_um=state["current_y"])
            if not _valid(result):
                return None
            require_move_count(result, 0)
            if result["action"] == "continue":
                state["step"] = "next_target"
            elif result["action"] == "snapshot_current":
                state["step"] = "accept_current_pose"
                return run.send("snapshot_pose", {"profile": "stage_list", "stages": "all_10"}, phase)
            else:
                state["completed"] = result["action"] == "session_complete"
                return None
        elif step == "accept_current_pose":
            state.update(accepted_current_pose=run.result, step="accept_current_settings")
            return run.send("snapshot_settings", {"profile": "bundle"}, phase)
        elif step == "accept_current_settings":
            result = call("autofocus_accept_current", current_pose=state["accepted_current_pose"],
                          current_settings=run.result)
            require_move_count(result, 0)
            state["completed"] = _valid(result) and result["action"] == "session_complete"
            return None
        else:
            raise ValueError(f"Unknown reviewed autofocus step: {step}")
