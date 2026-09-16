"""Approach saved calibration positions 1.0 and 5.0 using their fixed defaults.

Raise the active tower first, position lateral axes, descend, then set and
verify the existing camera/illumination settings. Defaults match prior source.
"""
from cleanroom.runtime import workflow
from cleanroom.runtime.workflow import Workflow
from cleanroom.services import workflow_calls
from cleanroom.operations import movement

POSITIONS = {'1.0': {'moves': [('Align_Y1', 31199.999301),
                   ('Camera_X', -74996.25),
                   ('Camera_Z', -60395.25),
                   ('Zoom', 0.0),
                   ('Camera_Y', -44001.0),
                   ('Align_Z1', 50397.838237),
                   ('Align_X1', -26622.991842),
                   ('Align_Y1', 16199.999301)],
         'settings': {'cam_12_ExpTime': 10000.0,
                      'Illu_Coax': 0.9,
                      'Illu_1': 0.9,
                      'Illu_2': 0.9},
         'settle_ms': 100,
         'text': 'Canonical move to 1.0: raise active tower to saved '
                 'calibration Y plus 20000 um, verify, move all lateral axes, '
                 'then descend to saved calibration Y plus 5000 um.'},
 '5.0': {'moves': [('Align_Y2', 31599.981292),
                   ('Camera_X', -3500.25),
                   ('Camera_Z', -119193.75),
                   ('Zoom', 0.0),
                   ('Camera_Y', -45996.75),
                   ('Align_Z2', -34100.009371),
                   ('Align_X2', 35300.00183),
                   ('Align_Y2', 16599.981292)],
         'settings': {'cam_12_ExpTime': 10000.0,
                      'Illu_Coax': 0.9,
                      'Illu_1': 0.9,
                      'Illu_2': 0.9},
         'settle_ms': 100,
         'text': 'Canonical move to 5.0: raise active tower to saved '
                 'calibration Y plus 20000 um, verify, move all lateral axes, '
                 'then descend to saved calibration Y plus 5000 um.'}}


def step(context):
    prefix = "SUB_CleanroomMoveToPosition_"
    view = context.entry_id.removeprefix(prefix)
    if not context.entry_id.startswith(prefix) or view not in POSITIONS:
        raise ValueError("Unknown saved approach")
    defaults = POSITIONS[view]
    with Workflow(context, "move_to_" + view.replace(".", "_"), sources=(
            __file__, workflow.__file__, workflow_calls.__file__, movement.__file__)) as run:
        state, phase = run.state, run.phase
        if phase == "start":
            return run.send("snapshot_pose", {"profile": "fiducial_status"}, "check_reference", context.entry_id)
        if phase == "check_reference":
            if not run.result.get("fiducialed", run.result.get("all_fiducialed")):
                return run.finish(31, "Stages are not fiducialed. Move-to-position aborted.")
            return run.send("snapshot_pose", {"profile": "kernel_numeric", "variable": "VelocityCameraMedium"}, "check_camera_speed")
        if phase == "check_camera_speed":
            state["camera_speed"] = float(run.result.get("value", 0.0))
            if state["camera_speed"] <= 0.0:
                return run.finish(61, "Velocity variable was not positive.")
            return run.send("snapshot_pose", {"profile": "kernel_numeric", "variable": "VelocityAlignMedium"}, "check_tower_speed")
        if phase == "check_tower_speed":
            state["tower_speed"] = float(run.result.get("value", 0.0))
            if state["tower_speed"] <= 0.0:
                return run.finish(61, "Velocity variable was not positive.")
            state.update(move_index=0, ui_text=defaults["text"])
            phase = "move_axis"
        if phase == "read_position":
            stage, _ = defaults["moves"][state["move_index"]]
            return run.send("snapshot_pose", {"profile": "single_stage", "stage": stage}, "validate_position")
        if phase == "validate_position":
            stage, target = defaults["moves"][state["move_index"]]
            failure = movement.validate(run, "validate_stage_readback", stage=stage,
                tolerance_um=1.0, expected_target_um=target,
                readback_um=movement.measured(movement.position(run.result, stage)))
            if failure:
                return failure
            state["move_index"] += 1
            phase = "move_axis"
        if phase == "move_axis":
            if state["move_index"] == len(defaults["moves"]):
                settings = defaults["settings"]
                return run.send("set_optics", {"set_exposure": True, "set_illu_coax": True,
                    "set_illu_1": True, "set_illu_2": True, "exposure": settings["cam_12_ExpTime"],
                    "illu_coax": settings["Illu_Coax"], "illu_1": settings["Illu_1"], "illu_2": settings["Illu_2"],
                    "settle_ms": defaults["settle_ms"], "readback": True}, "read_settings")
            stage, target = defaults["moves"][state["move_index"]]
            speed = 1000.0 if stage == "Zoom" else state["camera_speed"] if stage.startswith("Camera_") else state["tower_speed"]
            return run.send("move_stage", {"stage": stage, "target_um": target, "mode": "Absolute",
                "velocity_um_s": speed, "wait_timeout_ms": 0}, "read_position")
        if phase == "read_settings":
            return run.send("snapshot_settings", {"profile": "bundle"}, "validate_settings")
        if phase == "validate_settings":
            settings = defaults["settings"]
            values = run.result.get("values", run.result)
            arguments = {}
            for line, wire, field in (("cam_12_ExpTime", "exposure", "camera_exposure"),
                                     ("Illu_Coax", "Illu_Coax", "illu_coax"),
                                     ("Illu_1", "Illu_1", "illu_1"), ("Illu_2", "Illu_2", "illu_2")):
                arguments["setpoint_" + wire] = settings[line]
                arguments["actual_" + wire] = movement.measured(values.get(line, values.get(field, values.get("value", 0.0))))
            failure = movement.validate(run, "validate_setting_readbacks", **arguments)
            if failure:
                return failure
            return run.finish(0, f"{view} hardcoded move complete.")
        raise ValueError(f"Unknown approach phase: {phase}")


step.uses_compatibility_memory = True
