"""Reusable image-review operations over the existing Program command/receipt API.

These helpers add no host fields or database tables. Persist their dictionaries
inside Program.memory; never persist a Python stack, Tk object or callable.
"""
from __future__ import annotations

from cleanroom.domain.step_size import StepSize, positive_number

from copy import deepcopy
import math
from pathlib import Path

from cleanroom.runtime.program import command
from cleanroom.operations.camera import advance_capture, camera_pose, snapshot_camera
from cleanroom.operations.autofocus import start_autofocus, advance_autofocus
from cleanroom.services.ui.geometry_review import review_geometry


def relative_move(axis, delta_um, *, start_um, speed_um_s):
    """An ordinary recoverable relative move from a freshly read position."""
    if axis not in {"Camera_X", "Camera_Y", "Camera_Z"}:
        raise ValueError("Choose a camera translation axis")
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v)
           for v in (delta_um, start_um)):
        raise ValueError("Relative move coordinates must be finite")
    return command("move_stage", stage=axis, mode="relative", delta_um=delta_um,
                   start_position_um=start_um, target_position_um=start_um+delta_um,
                   velocity_um_s=positive_number(speed_um_s, "speed_um_s"),
                   wait_timeout_ms=0, intent="Operator-directed step experiment")


def _pose_changed(first, second, tolerance):
    return any(abs(first[axis]-second[axis]) > tolerance for axis in first)


def _invalidate_focus(state, reason):
    result = state.get("autofocus_result")
    if result is not None:
        # Keep the measured samples while making their changed conditions explicit.
        result.setdefault("measurement_status", result.get("status"))
        result.update(status="uncertain", reason=reason)


def advance_review(state, receipt_result=None, *, archive_directory, review_directory,
                   geometry="rectangle", detector=None, title="Draw a feature",
                   autofocus_half_range_um=None, max_reviews=12, tolerance_um=2.0,
                   ui=review_geometry):
    """Capture -> optional proposal -> native review -> fresh axes/settings.

    The host must validate success of the outer receipt before this call.
    detector(image_path) may return geometry/a proposal or None. It never
    supplies motion coordinates or replaces operator acceptance. UI and detector
    callables are ordinary dependencies, never serialized operation state.
    A changed pose/settings after Accept forces a fresh review at the new pose.
    Cancel also reads both axes and settings and never restores an old position.
    """
    if geometry not in {"rectangle", "line"}:
        raise ValueError("Geometry must be rectangle or line")
    if type(max_reviews) is not int or not 1 <= max_reviews <= 1000:
        raise ValueError("max_reviews must be an integer from 1 to 1000")
    if autofocus_half_range_um is not None:
        positive_number(autofocus_half_range_um, "autofocus_half_range_um")
    positive_number(tolerance_um, "tolerance_um")
    policy = {"geometry": geometry, "max_reviews": max_reviews,
              "autofocus_half_range_um": autofocus_half_range_um, "tolerance_um": tolerance_um}
    if state.setdefault("policy", policy) != policy:
        raise ValueError("Review policy changed while the operation was running")
    result = receipt_result or {}
    phase = state.get("phase", "start")

    def send(action, next_phase):
        state["phase"] = next_phase
        return {"command": action}

    def finish(status):
        state["phase"] = "done"
        state["result"] = {"status": status, "frame": deepcopy(state["frame"]),
                           "review": deepcopy(state["answer"]),
                           "pose": deepcopy(state["after_ui_pose"]),
                           "settings": deepcopy(state["after_ui_settings"]),
                           "reviews": deepcopy(state.get("reviews", [])),
                           "autofocus": deepcopy(state.get("autofocus_result"))}
        return {"result": deepcopy(state["result"])}

    if phase == "done":
        return {"result": deepcopy(state["result"])}
    if phase == "start":
        if state.get("review_count", 0) >= max_reviews:
            raise ValueError("Image review exhausted its configured review budget")
        return send(command("snapshot_settings"), "capture_settings")
    if phase == "capture_settings":
        state["frame_settings"] = deepcopy(result)
        state["capture"] = {}
        phase = "capturing"
        result = {}  # The settings receipt does not belong to the capture operation.
    if phase == "capturing":
        update = advance_capture(state["capture"], result, label="draw_feature",
                                 archive_directory=archive_directory, tolerance_um=tolerance_um)
        if update.get("command"):
            return send(update["command"], "capturing")
        state["frame"] = deepcopy(update["result"])
        return send(command("snapshot_settings"), "captured_settings")
    if phase == "captured_settings":
        if result != state["frame_settings"]:
            raise ValueError("Exposure or illumination changed during capture; restart with stable settings")
        if state.get("after_focus_pose") and (
                _pose_changed(state["after_focus_pose"], state["frame"]["pose"], tolerance_um)
                or state.get("after_focus_settings") != state["frame_settings"]):
            _invalidate_focus(state, "Position, zoom or settings changed after the focus measurement")
        number = state.get("review_count", 0)
        proposal = detector(state["frame"]["image_path"]) if detector is not None else None
        state["answer"] = ui(state["frame"]["image_path"], proposal, work_dir=review_directory,
            geometry=geometry, title=title, request_id=f"r{number:04d}",
            allow_autofocus=autofocus_half_range_um is not None,
            notice=state.get("review_notice", ""))
        state["review_count"] = number + 1
        return send(snapshot_camera(), "after_ui_pose")
    if phase == "after_ui_pose":
        state["after_ui_pose"] = camera_pose(result)
        return send(command("snapshot_settings"), "after_ui_settings")
    if phase == "after_ui_settings":
        state["after_ui_settings"] = deepcopy(result)
        pose_changed = _pose_changed(state["frame"]["pose"], state["after_ui_pose"], tolerance_um)
        settings_changed = state["frame_settings"] != result
        if pose_changed or settings_changed:
            _invalidate_focus(state, "Position, zoom or settings changed during image review")
        state.setdefault("reviews", []).append({"answer": deepcopy(state["answer"]),
            "image_sha256": state["frame"]["image_sha256"],
            "pose_changed": pose_changed, "settings_changed": settings_changed,
            "pose": deepcopy(state["after_ui_pose"]), "settings": deepcopy(result)})
        action = state["answer"]["action"]
        if action == "cancel":
            return finish("cancelled")
        if action == "autofocus":
            if autofocus_half_range_um is None:
                raise ValueError("Autofocus was not configured")
            half = float(autofocus_half_range_um)
            state["focus_start_pose"] = deepcopy(state["after_ui_pose"])
            state["focus_settings"] = deepcopy(result)
            state["focus"] = start_autofocus(state["after_ui_pose"]["Camera_Y"],
                half_range_um=half, coarse_step_um=half/2, fine_step_um=half/8,
                archive_directory=Path(archive_directory) / f"focus{state['review_count']:03d}")
            phase, result = "focusing", {}
        elif action == "retake" or pose_changed or settings_changed:
            state["review_notice"] = ("Camera moved. Review the fresh image." if pose_changed else
                "Camera settings changed. Review the fresh image." if settings_changed else
                "Retaken at the current pose.")
            state["phase"] = "start"
            return advance_review(state, archive_directory=archive_directory,
                review_directory=review_directory, geometry=geometry, detector=detector, title=title,
                autofocus_half_range_um=autofocus_half_range_um, max_reviews=max_reviews,
                tolerance_um=tolerance_um, ui=ui)
        elif action == "accept":
            return finish("accepted")
        else:
            raise ValueError("Unknown review action")
    if phase == "focusing":
        update = advance_autofocus(state["focus"], result)
        if update.get("command"):
            return send(update["command"], "focusing")
        state["autofocus_result"] = deepcopy(update["result"])
        return send(snapshot_camera(), "after_focus_pose")
    if phase == "after_focus_pose":
        state["after_focus_pose"] = camera_pose(result)
        return send(command("snapshot_settings"), "after_focus_settings")
    if phase == "after_focus_settings":
        state["after_focus_settings"] = deepcopy(result)
        unchanged = all(abs(state["focus_start_pose"][a]-state["after_focus_pose"][a]) <= tolerance_um
                        for a in ("Camera_X", "Camera_Z", "Zoom"))
        focus_result = state["autofocus_result"]
        verified_y = focus_result.get("verified_y_um")
        verified_focus = (focus_result.get("status") != "focused" or
            (verified_y is not None and abs(state["after_focus_pose"]["Camera_Y"]-verified_y) <= tolerance_um))
        if result != state["focus_settings"] or not unchanged or not verified_focus:
            state["autofocus_result"].update(status="uncertain", reason="Position, zoom or settings changed during focus")
        state["review_notice"] = ("Fresh image after autofocus." if state["autofocus_result"].get("status") == "focused"
                                  else "Focus is uncertain. Review the fresh image.")
        state["phase"] = "start"
        return advance_review(state, archive_directory=archive_directory,
            review_directory=review_directory, geometry=geometry, detector=detector, title=title,
            autofocus_half_range_um=autofocus_half_range_um, max_reviews=max_reviews,
            tolerance_um=tolerance_um, ui=ui)
    raise ValueError(f"Unknown review phase: {phase}")
