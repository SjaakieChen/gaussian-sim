"""Current Combined cleanroom workflow expressed as ordinary universal Python.

There are no YASE labels, JSON parsing statements, or backend conditionals in
this file.  It runs unchanged through the fixed XSEQ host and the offsite VM.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from universal_yase.protocol import Machine

from .cleanroom_spec import (
    BALL_1_PARK_DELTA_Z_UM,
    BALL_RADIUS_UM,
    CAMERA_POSE,
    CAPTURE_ORDER,
    CAPTURE_SETTLE_MS,
    CAPTURE_VIEW,
    COARSE_TARGET_SIDE_Y_DOWN_UM,
    ENTRY_CLEARANCE_UM,
    FINAL_INSPECTION_CAMERA_POSE_UM,
    FINAL_INSPECTION_SETTINGS,
    FINAL_TARGETS_UM,
    LASER_CLEARANCE_UM,
    LIGHTING,
    RISE_TARGET_SIDE_Y_DOWN_UM,
    RISE_X_TARGET_UM,
    ROLE_SPECS,
    SOURCE_PROVENANCE,
    STORED_POSITIONS,
)

CAMERA_VELOCITY_UM_S = 5000.0
ALIGN_VELOCITY_UM_S = 1000.0
ZOOM_VELOCITY_UM_S = 1000.0


def stage_velocity(stage: str) -> float:
    if stage == "Zoom":
        return ZOOM_VELOCITY_UM_S
    return CAMERA_VELOCITY_UM_S if stage.startswith("Camera_") else ALIGN_VELOCITY_UM_S


def move_absolute(machine: Machine, stage: str, target_um: float, *, key: str, intent: str) -> float:
    return machine.move_stage(
        stage,
        target_um,
        velocity_um_s=stage_velocity(stage),
        mode="absolute",
        key=key,
        intent=intent,
    )


def configure_lighting(machine: Machine, capture_id: str, view: str) -> dict[str, float]:
    exposure, coax, illu_1, illu_2 = LIGHTING[view]
    # Ball fine-top has its own active preset even though the R/B pair shares
    # Camera X/Z and Zoom.
    if capture_id.endswith("B") and view == "fine_top_ball":
        exposure, coax, illu_1, illu_2 = LIGHTING["fine_top_ball"]
    values = {
        "cam_12_ExpTime": exposure,
        "Illu_Coax": coax,
        "Illu_1": illu_1,
        "Illu_2": illu_2,
    }
    for line, value in values.items():
        machine.write_analog(line, value, key=f"{capture_id}:setting:{line}")
    machine.wait(CAPTURE_SETTLE_MS, key=f"{capture_id}:settings-settle")
    return values


def setup_r_camera(machine: Machine, capture_id: str, view: str) -> None:
    pose = CAMERA_POSE[view]
    machine.publish(
        phase="camera_setup",
        title=f"{capture_id} rectangle camera setup",
        detail="R owns view setup; paired B preserves Camera X/Z and Zoom.",
        capture_id=capture_id,
    )
    for stage in ("Camera_X", "Camera_Z", "Zoom", "Camera_Y"):
        if stage in pose:
            move_absolute(
                machine,
                stage,
                float(pose[stage]),
                key=f"{capture_id}:camera:{stage}",
                intent=f"active {view} camera pose",
            )


def capture_target(
    machine: Machine,
    capture_id: str,
    *,
    output_dir: Path,
    autofocus_offsets_um: list[float],
    focus_bias_um: float,
) -> dict[str, Any]:
    view = CAPTURE_VIEW[capture_id]
    target_kind = "visual" if not capture_id.endswith(("R", "B")) else ("rectangle" if capture_id.endswith("R") else "ball")
    if target_kind == "rectangle" or target_kind == "visual":
        setup_r_camera(machine, capture_id, view)

    configure_lighting(machine, capture_id, view)
    if target_kind == "visual":
        machine.publish(phase="visual_capture", title=f"{capture_id} visual confirmation", capture_id=capture_id)
        result = machine.grab(
            filename=str(output_dir / f"{capture_id}_visual.bmp"),
            scene={"capture_id": capture_id, "view": view, "target_kind": "visual", "phase": "visual"},
            key=f"{capture_id}:visual-grab",
        )
        return {"capture_id": capture_id, "view": view, "target_kind": "visual", "image": result}

    base_focus_y = machine.read_stage("Camera_Y", key=f"{capture_id}:focus-base-read")
    focus_target_y = base_focus_y + float(focus_bias_um)
    machine.publish(
        phase="prefocus_review",
        title=f"{capture_id} pre-focus cyan/yellow",
        detail="Visible detector output supplies the autofocus object; this image is not accepted evidence.",
        capture_id=capture_id,
        target_kind=target_kind,
    )
    pre = machine.grab(
        filename=str(output_dir / f"{capture_id}_prefocus.bmp"),
        scene={
            "capture_id": capture_id,
            "view": view,
            "target_kind": target_kind,
            "phase": "unfocused",
            "focus_target_y_um": focus_target_y,
        },
        key=f"{capture_id}:prefocus-grab",
    )
    pre_review = machine.review(
        image_path=pre["image_path"],
        title=f"{capture_id} pre-focus",
        target_kind=target_kind,
        capture_id=capture_id,
        phase="prefocus",
        key=f"{capture_id}:prefocus-review",
    )

    scores: list[tuple[float, float]] = []
    machine.publish(
        phase="autofocus",
        title=f"{capture_id} Camera-Y autofocus",
        detail="Scan values come from job configuration; they are simulation settings, not claimed machine calibration.",
        capture_id=capture_id,
    )
    for index, offset in enumerate(autofocus_offsets_um):
        candidate_y = base_focus_y + float(offset)
        move_absolute(
            machine,
            "Camera_Y",
            candidate_y,
            key=f"{capture_id}:focus-move:{index}",
            intent=f"autofocus sample offset {offset:+.3f} um",
        )
        machine.wait(50, key=f"{capture_id}:focus-settle:{index}")
        frame = machine.grab(
            # Match the real camera bridge's reusable working-image pattern:
            # focus samples are scored immediately and overwrite one buffer;
            # only pre/post-review evidence is retained per capture.
            filename=str(output_dir / "_autofocus_sample.bmp"),
            scene={
                "capture_id": capture_id,
                "view": view,
                "target_kind": target_kind,
                "phase": "focus_scan",
                "focus_target_y_um": focus_target_y,
            },
            key=f"{capture_id}:focus-grab:{index}",
        )
        scores.append((float(frame["focus_score"]), candidate_y))
    best_score, best_y = max(scores, key=lambda item: item[0])
    move_absolute(
        machine,
        "Camera_Y",
        best_y,
        key=f"{capture_id}:focus-best",
        intent="best Camera-Y autofocus sample",
    )

    machine.publish(
        phase="recognition_review",
        title=f"{capture_id} focused cyan/yellow",
        detail="Fresh segmentation and fitted geometry; this is the accepted recognition image.",
        capture_id=capture_id,
        target_kind=target_kind,
        autofocus_best_score=best_score,
    )
    focused = machine.grab(
        filename=str(output_dir / f"{capture_id}_focused.bmp"),
        scene={
            "capture_id": capture_id,
            "view": view,
            "target_kind": target_kind,
            "phase": "post_focus",
            "focus_target_y_um": focus_target_y,
        },
        key=f"{capture_id}:focused-grab",
    )
    accepted = machine.review(
        image_path=focused["image_path"],
        title=f"{capture_id} recognition",
        target_kind=target_kind,
        capture_id=capture_id,
        phase="accepted",
        key=f"{capture_id}:focused-review",
    )
    return {
        "capture_id": capture_id,
        "view": view,
        "target_kind": target_kind,
        "required_roles": ROLE_SPECS[capture_id],
        "prefocus": {"image": pre, "review": pre_review},
        "autofocus": {"sample_count": len(scores), "best_camera_y_um": best_y, "best_score": best_score},
        "accepted": {"image": focused, "review": accepted},
    }


def calibrate(machine: Machine, target: str) -> dict[str, float]:
    number = 1 if target == "ball_1" else 2
    stored = STORED_POSITIONS[f"{target}_calibration"]
    result: dict[str, float] = {}
    machine.publish(phase="calibration", title=f"Read {target} pickup calibration")
    for axis, stage in (("machine_x_um", f"Align_X{number}"), ("machine_y_um", f"Align_Y{number}"), ("machine_z_um", f"Align_Z{number}")):
        live = machine.read_stage(stage, key=f"calibration:{target}:{stage}")
        result[axis] = live - float(stored[stage])
    return result


def enter_chip(machine: Machine, target: str, offset: dict[str, float]) -> None:
    number = 1 if target == "ball_1" else 2
    stored = STORED_POSITIONS[f"{target}_entry"]
    targets = {
        f"Align_X{number}": stored[f"Align_X{number}"] + offset["machine_x_um"],
        f"Align_Y{number}": stored[f"Align_Y{number}"] + offset["machine_y_um"],
        f"Align_Z{number}": stored[f"Align_Z{number}"] + offset["machine_z_um"],
    }
    y_stage = f"Align_Y{number}"
    machine.publish(phase="entry", title=f"{target} entry", detail="Clearance Y, X, Z, then final Y.")
    move_absolute(machine, y_stage, targets[y_stage] + ENTRY_CLEARANCE_UM, key=f"entry:{target}:clear-y", intent="existing entry clearance")
    move_absolute(machine, f"Align_X{number}", targets[f"Align_X{number}"], key=f"entry:{target}:x", intent="daily-offset entry X")
    move_absolute(machine, f"Align_Z{number}", targets[f"Align_Z{number}"], key=f"entry:{target}:z", intent="daily-offset entry Z")
    move_absolute(machine, y_stage, targets[y_stage], key=f"entry:{target}:final-y", intent="daily-offset entry Y")


def geometry_from(captures: dict[str, dict[str, Any]], capture_id: str) -> dict[str, Any]:
    return dict(captures[capture_id]["accepted"]["review"]["geometry"])


def apply_relative_transition(
    machine: Machine,
    *,
    transition_id: str,
    target: str,
    order: tuple[str, ...],
    deltas: dict[str, float],
) -> dict[str, Any]:
    number = 1 if target == "ball_1" else 2
    stage_for = {
        "machine_x_um": f"Align_X{number}",
        "machine_y_um": f"Align_Y{number}",
        "machine_z_um": f"Align_Z{number}",
    }
    applied: list[dict[str, Any]] = []
    machine.publish(phase="transition", title=f"{transition_id} {target}", detail=f"axis order: {', '.join(order)}")
    for axis in order:
        stage = stage_for[axis]
        before = machine.read_stage(stage, key=f"{transition_id}:{stage}:before")
        after = move_absolute(
            machine,
            stage,
            before + float(deltas[axis]),
            key=f"{transition_id}:{stage}:move",
            intent="vision-derived target anchored at transition start",
        )
        applied.append({"stage": stage, "before_um": before, "requested_delta_um": deltas[axis], "after_um": after})
    return {"transition_id": transition_id, "target": target, "axis_order": list(order), "deltas_um": deltas, "applied_moves": applied}


def coarse_transition(machine: Machine, target: str, captures: dict[str, dict[str, Any]]) -> dict[str, Any]:
    prefix = "2" if target == "ball_1" else "6"
    top_rect = geometry_from(captures, f"{prefix}.1.1R")
    top_ball = geometry_from(captures, f"{prefix}.1.1B")
    side_ball = geometry_from(captures, f"{prefix}.1.2B")
    wall = float(top_rect["wall_left_x_um"] if target == "ball_1" else top_rect["wall_right_x_um"])
    target_x = wall + (BALL_RADIUS_UM + 150.0) * (1.0 if target == "ball_1" else -1.0)
    target_z = float(top_rect["laser_bottom_z_um"])
    current_x = float(top_ball["machine_x_relative_to_laser_um"])
    current_z = float(top_ball["machine_z_relative_to_laser_um"])
    current_y = float(side_ball["side_y_down_um"])
    transition_id = "2.2.0" if target == "ball_1" else "6.2.0"
    return apply_relative_transition(
        machine,
        transition_id=transition_id,
        target=target,
        order=("machine_x_um", "machine_z_um", "machine_y_um"),
        deltas={
            "machine_x_um": target_x - current_x,
            "machine_z_um": target_z - current_z,
            "machine_y_um": current_y - COARSE_TARGET_SIDE_Y_DOWN_UM,
        },
    )


def rise_transition(machine: Machine, target: str, captures: dict[str, dict[str, Any]]) -> dict[str, Any]:
    prefix = "3" if target == "ball_1" else "7"
    coarse_prefix = "2" if target == "ball_1" else "6"
    side_ball = geometry_from(captures, f"{prefix}.1.2B")
    top_rect = geometry_from(captures, f"{coarse_prefix}.1.1R")
    top_ball = geometry_from(captures, f"{coarse_prefix}.1.1B")
    target_z = (
        float(top_rect["laser_top_z_um"]) + LASER_CLEARANCE_UM + BALL_RADIUS_UM
        if target == "ball_1"
        else float(top_rect["laser_bottom_z_um"]) - LASER_CLEARANCE_UM - BALL_RADIUS_UM
    )
    transition_id = "4.1.0" if target == "ball_1" else "8.1.0"
    return apply_relative_transition(
        machine,
        transition_id=transition_id,
        target=target,
        order=("machine_y_um", "machine_x_um", "machine_z_um"),
        deltas={
            "machine_y_um": float(side_ball["side_y_down_um"]) - RISE_TARGET_SIDE_Y_DOWN_UM,
            "machine_x_um": RISE_X_TARGET_UM - float(top_ball["machine_x_relative_to_laser_um"]),
            "machine_z_um": target_z - float(top_ball["machine_z_relative_to_laser_um"]),
        },
    )


def final_transition(machine: Machine, target: str, captures: dict[str, dict[str, Any]]) -> dict[str, Any]:
    side_id = "3.1.2B" if target == "ball_1" else "7.1.2B"
    top_id = "4.1.4B" if target == "ball_1" else "8.1.4B"
    side = geometry_from(captures, side_id)
    top = geometry_from(captures, top_id)
    desired = FINAL_TARGETS_UM[target]
    transition_id = "9.2.0" if target == "ball_1" else "9.1.0"
    return apply_relative_transition(
        machine,
        transition_id=transition_id,
        target=target,
        order=("machine_x_um", "machine_z_um", "machine_y_um"),
        deltas={
            "machine_x_um": desired["machine_x_um"] - float(top["machine_x_relative_to_laser_um"]),
            "machine_z_um": desired["machine_z_um"] - float(top["machine_z_relative_to_laser_um"]),
            "machine_y_um": float(side["side_y_down_um"]) - desired["machine_y_um"],
        },
    )


def run_target(
    machine: Machine,
    target: str,
    *,
    captures: dict[str, dict[str, Any]],
    transitions: dict[str, dict[str, Any]],
    output_dir: Path,
    autofocus_offsets_um: list[float],
    focus_bias_by_kind_um: dict[str, float],
) -> None:
    ids = CAPTURE_ORDER[target]
    for capture_id in ids[:4]:
        kind = "rectangle" if capture_id.endswith("R") else "ball"
        captures[capture_id] = capture_target(
            machine,
            capture_id,
            output_dir=output_dir,
            autofocus_offsets_um=autofocus_offsets_um,
            focus_bias_um=float(focus_bias_by_kind_um[kind]),
        )
        machine.remember("accepted_capture_ids", list(captures))
    coarse = coarse_transition(machine, target, captures)
    transitions[coarse["transition_id"]] = coarse
    captures[ids[4]] = capture_target(
        machine,
        ids[4],
        output_dir=output_dir,
        autofocus_offsets_um=autofocus_offsets_um,
        focus_bias_um=0.0,
    )
    for capture_id in ids[5:9]:
        kind = "rectangle" if capture_id.endswith("R") else "ball"
        captures[capture_id] = capture_target(
            machine,
            capture_id,
            output_dir=output_dir,
            autofocus_offsets_um=autofocus_offsets_um,
            focus_bias_um=float(focus_bias_by_kind_um[kind]),
        )
        machine.remember("accepted_capture_ids", list(captures))
    rise = rise_transition(machine, target, captures)
    transitions[rise["transition_id"]] = rise
    for capture_id in ids[9:]:
        kind = "rectangle" if capture_id.endswith("R") else "ball"
        captures[capture_id] = capture_target(
            machine,
            capture_id,
            output_dir=output_dir,
            autofocus_offsets_um=autofocus_offsets_um,
            focus_bias_um=float(focus_bias_by_kind_um[kind]),
        )
        machine.remember("accepted_capture_ids", list(captures))


def run(machine: Machine, program_input: dict[str, Any]) -> None:
    machine.require_capabilities(
        "read_stage", "move_stage", "write_analog", "wait", "grab",
        "display", "review", "done", "abort",
    )
    output_dir = Path(str(program_input.get("image_output_dir") or "universal_yase_vm/output/frames"))
    autofocus_offsets_um = [float(value) for value in program_input.get("autofocus_offsets_um", [-30.0, 0.0, 30.0])]
    focus_bias_by_kind_um = {
        "rectangle": float(program_input.get("rectangle_focus_bias_um", 20.0)),
        "ball": float(program_input.get("ball_focus_bias_um", -15.0)),
    }
    machine.publish(
        phase="start_run",
        title="Combined R/B cleanroom workflow",
        detail="Universal Python workflow running through a replay journal.",
    )
    machine.remember("source_provenance", SOURCE_PROVENANCE)
    machine.remember("autofocus_configuration", {
        "offsets_um": autofocus_offsets_um,
        "focus_bias_by_kind_um": focus_bias_by_kind_um,
        "provenance": "simulation-only job configuration, not physical calibration",
    })
    machine.display("Start Run -> Calibrate Ball 1 -> Calibrate Ball 2 -> Combined Workflow", key="start-run")

    calibrations = {
        "ball_1": calibrate(machine, "ball_1"),
        "ball_2": calibrate(machine, "ball_2"),
    }
    machine.remember("calibrations", calibrations)
    captures: dict[str, dict[str, Any]] = {}
    transitions: dict[str, dict[str, Any]] = {}

    enter_chip(machine, "ball_1", calibrations["ball_1"])
    run_target(
        machine,
        "ball_1",
        captures=captures,
        transitions=transitions,
        output_dir=output_dir,
        autofocus_offsets_um=autofocus_offsets_um,
        focus_bias_by_kind_um=focus_bias_by_kind_um,
    )
    machine.publish(phase="park", title="4.2.0 park Ball 1", detail="Exactly one Align_Z1 +500 um relative move; no X/Y park.")
    park_after = machine.move_stage(
        "Align_Z1",
        BALL_1_PARK_DELTA_Z_UM,
        velocity_um_s=ALIGN_VELOCITY_UM_S,
        mode="relative",
        key="4.2.0:Align_Z1:+500",
        intent="Ball 1 park after 4.1.4B",
    )
    transitions["4.2.0"] = {
        "transition_id": "4.2.0",
        "target": "ball_1",
        "stage": "Align_Z1",
        "relative_delta_um": BALL_1_PARK_DELTA_Z_UM,
        "observed_after_um": park_after,
        "ball_1_x_y_park_motion": False,
    }
    machine.remember("ball_1_park", transitions["4.2.0"])
    machine.remember("workflow_ready", {"ball_1": True, "ball_2": False})

    enter_chip(machine, "ball_2", calibrations["ball_2"])
    run_target(
        machine,
        "ball_2",
        captures=captures,
        transitions=transitions,
        output_dir=output_dir,
        autofocus_offsets_um=autofocus_offsets_um,
        focus_bias_by_kind_um=focus_bias_by_kind_um,
    )
    machine.remember("workflow_ready", {"ball_1": True, "ball_2": True})

    # Preserve the active final order: Ball 2 first, then the parked Ball 1.
    transitions["9.1.0"] = final_transition(machine, "ball_2", captures)
    transitions["9.2.0"] = final_transition(machine, "ball_1", captures)
    machine.remember("transitions", transitions)

    machine.publish(phase="final_inspection", title="Final placement inspection", detail="Fresh full-machine view after Ball 2 -> Ball 1 placement.")
    for stage in ("Camera_X", "Camera_Z", "Zoom", "Camera_Y"):
        move_absolute(
            machine,
            stage,
            FINAL_INSPECTION_CAMERA_POSE_UM[stage],
            key=f"final-inspection:{stage}",
            intent="active final inspection pose",
        )
    for line, value in FINAL_INSPECTION_SETTINGS.items():
        machine.write_analog(line, value, key=f"final-inspection:{line}")
    machine.wait(CAPTURE_SETTLE_MS, key="final-inspection:settle")
    final_image = machine.grab(
        filename=str(output_dir / "9.3.0_final_inspection.bmp"),
        scene={"capture_id": "9.3.0", "view": "final_top", "target_kind": "visual", "phase": "final"},
        key="final-inspection:grab",
    )
    final_review = machine.review(
        image_path=final_image["image_path"],
        title="Final placement",
        target_kind="visual",
        capture_id="9.3.0",
        phase="accepted",
        key="final-inspection:review",
    )
    machine.remember("final_inspection", {"image": final_image, "review": final_review})
    machine.remember("accepted_capture_ids", list(captures))
    machine.done(
        {
            "workflow": "combined_cleanroom",
            "capture_count": len(captures),
            "capture_ids": list(captures),
            "transition_order": ["2.2.0", "4.1.0", "4.2.0", "6.2.0", "8.1.0", "9.1.0", "9.2.0"],
            "ball_1_park_relative_z_um": BALL_1_PARK_DELTA_Z_UM,
            "final_order": ["ball_2", "ball_1"],
            "final_inspection_image": final_image["image_path"],
        }
    )
