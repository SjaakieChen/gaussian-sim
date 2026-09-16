"""Capture a top view bound to unchanged settings and all ten stage readbacks."""
from __future__ import annotations

from copy import deepcopy

from PIL import Image

from cleanroom.domain.anchors import number
from cleanroom.runtime.program import command
from cleanroom.services.artifacts import archive_camera_image
from standard_cleanroom_kernel_config import ALL_10_STAGES, STAGE_RESULT_FIELDS


def all_axis_pose(result):
    """Read every configured stage without relaxing the existing exact guard."""
    return {axis: number(result[STAGE_RESULT_FIELDS[axis]], axis) for axis in ALL_10_STAGES}


def snapshot_all_axes():
    return command("snapshot_pose", profile="stage_list", stages="all_10")


def advance_top_view_capture(state, result, *, archive_directory, capture_id="frame1"):
    """Resume settings -> pose -> frame -> pose -> settings, retaining the frame."""
    phase = state.get("capture_phase", "start")

    def send(action, next_phase):
        state["capture_phase"] = next_phase
        return {"command": action}

    if phase == "start":
        return send(command("snapshot_settings"), "settings_before")
    if phase == "settings_before":
        state["settings"] = deepcopy(result)
        return send(snapshot_all_axes(), "pose_before")
    if phase == "pose_before":
        state["before"] = all_axis_pose(result)
        return send(command("capture_frame", capture_id=capture_id[:64]), "image")
    if phase == "image":
        state["frame"] = archive_camera_image(
            result["image_path"], archive_directory,
            expected_sha256=result.get("sha256") or result.get("image_sha256"),
        )
        with Image.open(state["frame"]["image_path"]) as image:
            state["frame"]["image_size"] = list(image.size)
        return send(snapshot_all_axes(), "pose_after")
    if phase == "pose_after":
        state["pose"] = all_axis_pose(result)
        if state["before"] != state["pose"]:
            raise ValueError("An axis or zoom changed during capture; capture again with stable readbacks")
        return send(command("snapshot_settings"), "settings_after")
    if phase == "settings_after":
        if state["settings"] != result:
            raise ValueError("Exposure or illumination changed during capture; capture again")
        state["frame"].update(pose=deepcopy(state["pose"]), settings=deepcopy(state["settings"]))
        state["capture_phase"] = "done"
    if state["capture_phase"] == "done":
        return {"result": deepcopy(state["frame"])}
    raise ValueError("Unknown frame capture phase")
