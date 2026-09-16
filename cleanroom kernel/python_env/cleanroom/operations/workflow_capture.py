"""One reusable capture/review cycle with the established retake semantics."""
import json

from cleanroom.programs.ball_alignment import CleanroomVisionReviewStep
from cleanroom.runtime.workflow import measurement_arguments, pose_fields, ProgramRejected
from cleanroom.services import workflow_calls as services
from cleanroom.operations.movement import measured
from cleanroom.operations.review_autofocus import advance_review_autofocus


def settings_fields(result):
    """Preserve the four setting values and timestamps in measurement calls."""
    values = result.get("values", result)
    times = result.get("last_change_times", result)
    fields = {}
    for line, field in (("cam_12_ExpTime", "camera_exposure"), ("Illu_Coax", "illu_coax"),
                        ("Illu_1", "illu_1"), ("Illu_2", "illu_2")):
        timestamp = field + "_last_change_time"
        fields[field] = measured(values.get(line, values.get(field, values.get("value", 0.0))))
        fields[timestamp] = measured(times.get(line, times.get(timestamp, times.get("last_change_time", 0.0))))
    return fields


def optics_payload(settings, *, settle_ms):
    exposure, coax, illu_1, illu_2, _zoom = settings
    return {"set_exposure": True, "set_illu_coax": True, "set_illu_1": True,
            "set_illu_2": True, "exposure": exposure, "illu_coax": coax,
            "illu_1": illu_1, "illu_2": illu_2, "settle_ms": settle_ms, "readback": True}


def capture_arguments(capture_id, state, settings, *, focus_required):
    args = measurement_arguments("record_capture")
    root = services.PYTHON_ROOT.as_posix()
    stem = root + "/log/cleanroom_" + capture_id.replace(".", "_")
    keys = ["exposure", "Illu_Coax", "Illu_1", "Illu_2"]
    args.update(capture_id=capture_id, image_path=services.MACHINE_IMAGE_PATHS[0],
        roi_output_path=stem + "_reviewed_roles.json",
        review_session_output_path=stem + "_review_session.json",
        result_output_path=stem + "_record_capture_result.json",
        evidence_root_dir=root + "/log/cleanroom_run_evidence",
        camera_settings=dict(zip([*keys, "zoom_um"], settings),
                             source="explicit active cleanroom lighting regime"),
        commanded_setting_keys=keys, required_setting_readback_keys=keys,
        retake_role_seeds_path=stem + "_retake_role_seeds.json",
        settings_commanded_this_acquisition=float(state["settings_commanded"]))
    args.update({"before_" + key: value for key, value in state["before"].items()})
    args.update({"after_" + key: value for key, value in state["after"].items()})
    receipt = state["settings"]
    values = receipt.get("values", receipt)
    for line, key, field in zip(("cam_12_ExpTime", "Illu_Coax", "Illu_1", "Illu_2"),
                               keys, ("camera_exposure", "illu_coax", "illu_1", "illu_2")):
        args["actual_" + key] = measured(values.get(line, values.get(field, values.get("value", 0.0))))
    if focus_required:
        args["autofocus_completed"] = float(state.get("autofocus_completed", False))
    acceptance = state.get("autofocus_acceptance")
    if acceptance:
        args["autofocus_acceptance"] = acceptance
    return args


def advance_capture_review(run, state, *, capture_id, settings, focus_required, phase):
    """Preserve settings -> pose-before -> grab -> pose-after -> review.

    Retake and completed/failed autofocus re-enter acquisition without a
    lighting preset or camera reposition. Only record_capture accepts evidence.
    """
    while True:
        step = state.get("step", "preset")
        if step == "preset":
            state.update(settings_commanded=True, step="acquire")
            return run.send("set_optics", optics_payload(settings, settle_ms=100), phase)
        if step == "acquire":
            state["step"] = "settings"
            text = (f"Capture {capture_id}. Retake keeps the lighting currently selected by the operator "
                    "and only takes a fresh readback, QueryStage, and image grab without camera/tower motion.")
            return run.send("snapshot_settings", {"profile": "bundle"}, phase, text)
        if step == "settings":
            state.update(settings=run.result, step="before")
            return run.send("snapshot_pose", {"profile": "stage_list", "stages": "all_10"}, phase)
        if step == "before":
            state.update(before=pose_fields(run.result), step="grabbed")
            return run.send("capture_frame", {}, phase)
        if step == "grabbed":
            state["step"] = "review"
            return run.send("snapshot_pose", {"profile": "stage_list", "stages": "all_10"}, phase)
        if step == "review":
            state["after"] = pose_fields(run.result)
            args = capture_arguments(capture_id, state, settings, focus_required=focus_required)
            name = "cleanroom_" + capture_id.replace(".", "_")
            run.write_record(name + "_capture_input.json", services._canonical(args))
            result = run.call(CleanroomVisionReviewStep, args)
            run.state["ui_text"] = services._canonical(result)
            run.write_record(name + "_capture_result.json", services._canonical(result))
            action = result["action"]
            if action == "retake_requested":
                state.update(settings_commanded=False, step="acquire")
            elif action in {"autofocus_requested", "skip_autofocus"} and capture_id not in {"2.2.1", "6.2.1"}:
                state.update(roi=result, autofocus={"step": "skip"} if action == "skip_autofocus" else {}, step="autofocus")
                state.pop("autofocus_acceptance", None)
                state["autofocus_completed"] = False
            else:
                if not result["ok"] or float(result["schema_version"]) != 4 or action != "capture_recorded":
                    raise ProgramRejected(41, str(result["status"]))
                if result.get("evidence_warning"):
                    run.state["ui_text"] = str(result["evidence_warning"])
                return None
        elif step == "autofocus":
            decision = advance_review_autofocus(run, state["autofocus"],
                capture_id=capture_id, roi=state["roi"], phase=phase)
            if decision is not None:
                return decision
            if state["autofocus"].get("completed"):
                state["autofocus_completed"] = True
                accepted = state["autofocus"].get("result", {}).get("acceptance")
                if accepted:
                    state["autofocus_acceptance"] = accepted
            state.update(settings_commanded=False, step="acquire")
        elif step not in {"preset", "acquire", "settings", "before", "grabbed"}:
            raise ValueError(f"Unknown capture/review step: {step}")
