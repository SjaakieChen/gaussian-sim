"""Read the current pose and camera settings, capture, then offer an archive.

The existing Manual Save class owns label selection, image validation and
archive storage. This program never requests movement or a lighting change.
"""
from cleanroom.programs.manual_save import CleanroomManualSavePositionStep
from cleanroom.runtime import workflow
from cleanroom.runtime.workflow import Workflow, pose_fields
from cleanroom.services import workflow_calls as services
from cleanroom.operations import workflow_capture
from cleanroom.operations.workflow_capture import settings_fields


def step(context):
    with Workflow(context, "manual_save", sources=(__file__, workflow.__file__,
                  services.__file__, workflow_capture.__file__)) as run:
        state, phase = run.state, run.phase
        if phase == "start":
            return run.send("snapshot_pose", {"profile": "fiducial_status"}, "check_reference", context.entry_id)
        if phase == "check_reference":
            if not run.result.get("fiducialed", run.result.get("all_fiducialed", False)):
                return run.finish(31, "Stages are not fiducialed. Manual position archive aborted before querying coordinates.")
            return run.send("snapshot_settings", {"profile": "bundle"}, "settings",
                "Manual read-only save v3: query pose before and after one CAM_12 grab, record live light/exposure, "
                "then choose a workflow, simulator-calibration, or custom archive label.")
        if phase == "settings":
            state["settings"] = settings_fields(run.result)
            return run.send("snapshot_pose", {"profile": "stage_list", "stages": "all_10"}, "before_capture")
        if phase == "before_capture":
            state["before"] = pose_fields(run.result)
            return run.send("capture_frame", {}, "after_capture")
        if phase == "after_capture":
            return run.send("snapshot_pose", {"profile": "stage_list", "stages": "all_10"}, "archive")
        if phase == "archive":
            root = services.PYTHON_ROOT.as_posix()
            arguments = {
                "schema_version": 4, "manual_save_contract_version": 3,
                "command": "save_position_image_archive", "image_path": services.MACHINE_IMAGE_PATHS[0],
                "archive_root": root + "/log/manual_saved_position_images",
                "output_path": root + "/log/cleanroom_manual_save_position_result.json",
                "camera_settings": {"source": "live_get_analog_out_immediately_before_manual_save_grab"},
                **{"before_" + key: value for key, value in state["before"].items()},
                **{"after_" + key: value for key, value in pose_fields(run.result).items()},
                **state["settings"],
            }
            run.write_record("cleanroom_manual_save_position_input.json", services._canonical(arguments))
            result = run.call(CleanroomManualSavePositionStep, arguments)
            state["ui_text"] = services._canonical(result)
            run.write_record("cleanroom_manual_save_position_result_from_yase.json", services._canonical(result))
            if not result["ok"] or float(result["schema_version"]) != 4:
                return run.finish(41, str(result["status"]))
            return run.finish(0, "Manual position and image archive completed or was cancelled by the operator.")
        raise ValueError(f"Unknown Manual Save phase: {phase}")


step.uses_compatibility_memory = True
