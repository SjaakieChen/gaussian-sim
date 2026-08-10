"""Generate cleanroom YASE entry-point files.

The generated sequences are deliberately small and direct.  They use TMPython
only for calculation/review/memory, while YASE owns stage queries, camera
grabs, image writing, moves, waits, and operator-visible status.
"""

from __future__ import annotations

import json
import shutil
import sys
from html import escape
from pathlib import Path
from typing import Any


MIGRATION_ROOT = Path(__file__).resolve().parents[1]
PYTHON_ENV_LOCAL = MIGRATION_ROOT / "python_env"
sys.path.insert(0, str(PYTHON_ENV_LOCAL))

from cleanroom_workflow import (  # noqa: E402
    CAPTURE_ORDER_BY_TARGET,
    CAPTURE_SPECS,
    DEFAULT_CLEANROOM_DATA,
    ROLE_SPECS,
    SCHEMA_VERSION,
    TARGET_TOWER,
    TRANSITION_SPECS,
    export_default_data,
    export_measurement_plan,
)


WORKFLOW_DIR = MIGRATION_ROOT / "SUB_cleanroom_vision_workflow"
DATA_PATH_LOCAL = PYTHON_ENV_LOCAL / "cleanroom_data.json"
MEASUREMENT_PLAN_PATH_LOCAL = MIGRATION_ROOT / "measurement_plan.json"
STANDARD_IMAGE_DIR = MIGRATION_ROOT / "data" / "standard_images"
# Bundled locally under migration_v11/reference_data/ so this package does not
# depend on migrations/migration_v9/ (or anything else outside this folder) at
# generation time -- see migration_v11/README.md's Regeneration section.
REFERENCE_DATA_DIR = MIGRATION_ROOT / "reference_data"
ROLE_DEFAULTS_SOURCE = REFERENCE_DATA_DIR / "vision_role_defaults.json"
ROLE_DEFAULTS_SOURCE_LABEL = "migration_v11/reference_data/vision_role_defaults.json"

PYTHON_ENV = "D:/TestMasterData/Process/Python_Automation/python_env"
LOG_DIR = f"{PYTHON_ENV}/log"
DATA_DIR = "D:/TestMasterData/data/Python_Automation"
MEMORY_PATH = f"{LOG_DIR}/cleanroom_vision_memory.json"
CLEANROOM_DATA_PATH = f"{PYTHON_ENV}/cleanroom_data.json"
IMAGE_PATH = f"{DATA_DIR}/python_vision_input.bmp"
INTERPRETER = "Python_310_PYTHON_AUTOMATION_INTERPRETER"
MODULE = "cleanroom_workflow"

QUERY_STAGES = [
    ("Camera_X", "CameraXUm", "camera_machine_x_um"),
    ("Camera_Y", "CameraYUm", "camera_machine_y_um"),
    ("Camera_Z", "CameraZUm", "camera_machine_z_um"),
    ("Align_X1", "Tower1XUm", "tower_1_machine_x_um"),
    ("Align_Y1", "Tower1YUm", "tower_1_machine_y_um"),
    ("Align_Z1", "Tower1ZUm", "tower_1_machine_z_um"),
    ("Align_X2", "Tower2XUm", "tower_2_machine_x_um"),
    ("Align_Y2", "Tower2YUm", "tower_2_machine_y_um"),
    ("Align_Z2", "Tower2ZUm", "tower_2_machine_z_um"),
    ("Zoom", "ZoomUm", "zoom_um"),
]

ENTRY_POINT_FILES = [
    "SUB_CleanroomCalibrateBall1_At_1.1_ReadOnly.xseq",
    "SUB_CleanroomCalibrateBall2_At_3.1_ReadOnly.xseq",
    "SUB_CleanroomCameraOnly_To_1.1.xseq",
    "SUB_CleanroomCameraOnly_To_2.1.xseq",
    "SUB_CleanroomCameraOnly_To_3.1.xseq",
    "SUB_CleanroomCameraOnly_To_4.1.xseq",
    "SUB_CleanroomBall1Workflow_Guarded.xseq",
    "SUB_CleanroomBall2Workflow_Guarded.xseq",
    "SUB_CleanroomFinalPlacement_BothBalls_Guarded.xseq",
]

BAD_GENERATED_TERMS = (
    "mirror_roi",
    "mirror region",
    "mirror_point_transform",
    "MaxSingleMoveUm",
    "max_step_um",
    "max_total_residual_um",
    "L_Error_Duration",
    "PredictedMoveSeconds",
)


def main() -> None:
    WORKFLOW_DIR.mkdir(parents=True, exist_ok=True)
    PYTHON_ENV_LOCAL.mkdir(parents=True, exist_ok=True)
    write_cleanroom_data()
    copy_standard_images()
    export_measurement_plan(MEASUREMENT_PLAN_PATH_LOCAL)
    generated = {
        "SUB_CleanroomCalibrateBall1_At_1.1_ReadOnly.xseq": calibration_sequence("ball_1"),
        "SUB_CleanroomCalibrateBall2_At_3.1_ReadOnly.xseq": calibration_sequence("ball_2"),
        "SUB_CleanroomCameraOnly_To_1.1.xseq": camera_only_sequence("1.1"),
        "SUB_CleanroomCameraOnly_To_2.1.xseq": camera_only_sequence("2.1"),
        "SUB_CleanroomCameraOnly_To_3.1.xseq": camera_only_sequence("3.1"),
        "SUB_CleanroomCameraOnly_To_4.1.xseq": camera_only_sequence("4.1"),
        "SUB_CleanroomBall1Workflow_Guarded.xseq": ball_workflow_sequence("ball_1"),
        "SUB_CleanroomBall2Workflow_Guarded.xseq": ball_workflow_sequence("ball_2"),
        "SUB_CleanroomFinalPlacement_BothBalls_Guarded.xseq": final_placement_sequence(),
    }
    for filename in ENTRY_POINT_FILES:
        (WORKFLOW_DIR / filename).write_text(generated[filename], encoding="utf-8")
    validate_generated_files()


def write_cleanroom_data() -> None:
    data = json.loads(json.dumps(DEFAULT_CLEANROOM_DATA))
    if ROLE_DEFAULTS_SOURCE.is_file():
        defaults = json.loads(ROLE_DEFAULTS_SOURCE.read_text(encoding="utf-8"))
        data["role_defaults"] = defaults
        data["role_default_source"] = ROLE_DEFAULTS_SOURCE_LABEL
    export_default_data(DATA_PATH_LOCAL)
    DATA_PATH_LOCAL.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")


def copy_standard_images() -> None:
    source = REFERENCE_DATA_DIR / "newhead"
    target = STANDARD_IMAGE_DIR / "newhead"
    if not source.is_dir():
        return
    target.mkdir(parents=True, exist_ok=True)
    for capture_id in CAPTURE_SPECS:
        image = source / f"{capture_id}.PNG"
        if image.is_file():
            shutil.copy2(image, target / image.name)


def calibration_sequence(target: str) -> str:
    tower = TARGET_TOWER[target]
    pickup = "1.1" if target == "ball_1" else "3.1"
    sequence_name = f"SUB_CleanroomCalibrate{'Ball1' if target == 'ball_1' else 'Ball2'}_At_{pickup}_ReadOnly"
    payload = base_payload("record_calibration", target=target, tower=tower, calibration_position_id=pickup)
    statements = start(sequence_name)
    statements.extend(stage_check("L_Error_Fiducial"))
    statements.extend(query_stage("Current"))
    statements.extend(build_json(payload, numeric_fields(flat_fields("Current")), "s_PythonInputJson"))
    statements.append(write_file(f"{LOG_DIR}/cleanroom_calibration_{target}_input.json", "s_PythonInputJson", "b_InputWritten"))
    statements.append(tmpython("CleanroomWorkflowStep"))
    statements.append(display("s_PythonResultJson"))
    statements.append(write_file(f"{LOG_DIR}/cleanroom_calibration_{target}_result.json", "s_PythonResultJson", "b_ResultWritten"))
    statements.extend(parse_ok("L_Error_Python"))
    statements.extend(success(sequence_name, f"{target} calibration recorded. No stage move was requested."))
    statements.extend(error_label("L_Error_Fiducial", "31.0", "Stages are not fiducialed. Calibration aborted before Python."))
    statements.extend(error_label("L_Error_Python", "41.0", "Python calibration failed."))
    statements.extend(end())
    return document(sequence_name, statements, f"Read-only cleanroom calibration for {target} at {pickup}.")


def camera_move_statements(position_id: str, settings: dict[str, Any]) -> list[str]:
    # Shared with capture_block(): the camera/zoom target coordinates always
    # come from the position's own stored_positions entry, never from a
    # per-capture settings override (only exposure/illumination/zoom-value
    # vary per capture - see settings_for_capture()).
    position = DEFAULT_CLEANROOM_DATA["stored_positions"][position_id]
    camera = position.get("machine_positions_um", {}).get("camera", {})
    statements: list[str] = []
    for stage, target_um, velocity in (
        ("Camera_X", camera.get("machine_x_um"), "d_Vel_Camera_Medium"),
        ("Camera_Z", camera.get("machine_z_um"), "d_Vel_Camera_Medium"),
        ("Zoom", settings.get("zoom_um"), "d_Vel_Zoom"),
        ("Camera_Y", camera.get("machine_y_um"), "d_Vel_Camera_Medium"),
    ):
        if target_um is not None:
            statements.extend(move_stage(stage, float(target_um), velocity))
    statements.extend(setting_statements(settings))
    return statements


def camera_only_sequence(position_id: str) -> str:
    sequence_name = f"SUB_CleanroomCameraOnly_To_{position_id}"
    data = DEFAULT_CLEANROOM_DATA
    position = data["stored_positions"][position_id]
    settings = position.get("camera_settings", {})
    statements = start(sequence_name)
    statements.extend(stage_check("L_Error_Fiducial"))
    statements.extend(get_velocities())
    statements.extend(display_literal(f"Camera-only cleanroom move to {position_id}; tower axes are not moved.", "s_StatusText"))
    statements.extend(camera_move_statements(position_id, settings))
    statements.extend(success(sequence_name, f"{position_id} camera-only setup complete."))
    statements.extend(error_label("L_Error_Fiducial", "31.0", "Stages are not fiducialed. Camera-only move aborted."))
    statements.extend(error_label("L_Error_Timeout", "51.0", "Stage wait timed out after a camera-only move."))
    statements.extend(error_label("L_Error_Velocity", "61.0", "Velocity variable was not positive."))
    statements.extend(end())
    return document(sequence_name, statements, f"Move only camera, zoom, exposure, and lights to cleanroom position {position_id}.")


def ball_workflow_sequence(target: str) -> str:
    is_ball_1 = target == "ball_1"
    sequence_name = "SUB_CleanroomBall1Workflow_Guarded" if is_ball_1 else "SUB_CleanroomBall2Workflow_Guarded"
    entry_transition = "entry_ball_1" if is_ball_1 else "entry_ball_2"
    captures = CAPTURE_ORDER_BY_TARGET[target]
    transitions = ["2.1_to_2.2", "2.2_to_2.3"] if is_ball_1 else ["4.1_to_4.2", "4.2_to_4.3"]
    statements = start(sequence_name)
    statements.extend(stage_check("L_Error_Fiducial"))
    statements.extend(get_velocities())
    statements.extend(call_python_no_move(base_payload("require_calibration", target=target), "CleanroomWorkflowStep", "L_Error_Python"))
    statements.extend(query_stage("Current"))
    statements.extend(call_python_for_moves(
        base_payload("next_entry_move", target=target),
        "CleanroomWorkflowStep",
        "L_Error_Python",
        "L_AfterEntry",
        "Current",
        "L_Entry_ContinueWithMoves",
    ))
    statements.extend(apply_returned_moves("entry", entry_transition))
    statements.append(label("L_AfterEntry"))
    statements.extend(capture_block(captures[0]))
    statements.extend(transition_block(transitions[0]))
    statements.extend(capture_block(captures[1]))
    statements.extend(capture_block(captures[2]))
    statements.extend(transition_block(transitions[1]))
    for capture_id in captures[3:]:
        statements.extend(capture_block(capture_id))
    statements.extend(call_python_no_move(base_payload("mark_workflow_ready", target=target), "CleanroomWorkflowStep", "L_Error_Python"))
    statements.extend(success(sequence_name, f"{target} workflow reached X.5.1 and is ready for final placement."))
    statements.extend(common_errors())
    statements.extend(end())
    return document(sequence_name, statements, f"Cleanroom guarded {target} workflow through fine top capture.")


def final_placement_sequence() -> str:
    sequence_name = "SUB_CleanroomFinalPlacement_BothBalls_Guarded"
    statements = start(sequence_name)
    statements.extend(stage_check("L_Error_Fiducial"))
    statements.extend(get_velocities())
    statements.extend(transition_block("ball_1_final"))
    statements.extend(transition_block("ball_2_final"))
    statements.extend(query_stage("Current"))
    statements.extend(call_python_no_move(
        base_payload("final_ball_to_laser"), "CleanroomWorkflowStep", "L_Error_Python", position_prefix="Current"
    ))
    statements.append(write_file(f"{LOG_DIR}/cleanroom_final_ball_to_laser.json", "s_PythonResultJson", "b_FinalResultWritten"))
    statements.extend(success(sequence_name, "Final placement complete: ball 1 first, then ball 2."))
    statements.extend(common_errors())
    statements.extend(end())
    return document(sequence_name, statements, "Final cleanroom placement onto the laser optical axis, ball 1 then ball 2.")


def capture_block(capture_id: str) -> list[str]:
    settings = settings_for_capture(capture_id)
    safe = safe_id(capture_id)
    position_id = str(CAPTURE_SPECS[capture_id]["position_id"])
    payload = base_payload(
        "record_capture",
        capture_id=capture_id,
        image_path=IMAGE_PATH,
        roi_output_path=f"{LOG_DIR}/cleanroom_{safe}_reviewed_roles.json",
        review_session_output_path=f"{LOG_DIR}/cleanroom_{safe}_review_session.json",
        result_output_path=f"{LOG_DIR}/cleanroom_{safe}_record_capture_result.json",
        camera_settings=settings,
    )
    statements = [label(f"L_Capture_{safe}_Start")]
    # Move the camera (and zoom/exposure/illumination) to this capture's
    # stored position before grabbing - the main workflow previously only
    # moved tower axes and left the camera wherever an earlier step left it.
    statements.extend(camera_move_statements(position_id, settings))
    statements.extend(display_literal(f"Capture {capture_id}. Retake loops through fresh QueryStage and fresh image grab.", f"s_Capture{safe}Status"))
    statements.extend(query_stage("Before"))
    statements.append(grab())
    statements.extend(query_stage("After"))
    statements.append(imaq_write())
    statements.extend(build_json(payload, numeric_fields(flat_fields("Before") + flat_fields("After")), "s_PythonInputJson"))
    statements.append(write_file(f"{LOG_DIR}/cleanroom_{safe}_capture_input.json", "s_PythonInputJson", f"b_Capture{safe}InputWritten"))
    statements.append(tmpython("CleanroomVisionReviewStep"))
    statements.append(display("s_PythonResultJson"))
    statements.append(write_file(f"{LOG_DIR}/cleanroom_{safe}_capture_result.json", "s_PythonResultJson", f"b_Capture{safe}ResultWritten"))
    statements.extend(parse_ok_allow_retake("L_Error_Python", f"L_Capture_{safe}_Start"))
    return statements


def transition_block(transition_id: str) -> list[str]:
    safe = safe_id(transition_id)
    statements = [label(f"L_Transition_{safe}_Start")]
    statements.extend(query_stage("Current"))
    statements.extend(call_python_for_moves(
        base_payload("next_transition_move", transition_id=transition_id),
        "CleanroomWorkflowStep",
        "L_Error_Python",
        f"L_Transition_{safe}_Done",
        "Current",
        f"L_Transition_{safe}_ContinueWithMoves",
    ))
    statements.extend(apply_returned_moves("transition", transition_id))
    statements.append(goto(f"L_Transition_{safe}_Start"))
    statements.append(label(f"L_Transition_{safe}_Done"))
    return statements


def apply_returned_moves(context: str, transition_id: str) -> list[str]:
    statements: list[str] = []
    for index in range(1, 5):
        next_label = f"L_{context}_{safe_id(transition_id)}_MaybeMove{index + 1}" if index < 4 else f"L_{context}_{safe_id(transition_id)}_AppliedAll"
        parse_label = f"L_{context}_{safe_id(transition_id)}_ParseMove{index}"
        statements.append(ifnum("d_MoveCount", ">=", f"{index}.0", label=f"L_{context}_{safe_id(transition_id)}_MaybeMove{index}"))
        statements.append(goto(parse_label))
        statements.append(goto(next_label))
        statements.append(json_get("String", f"stage{index}", f"s_MoveStage{index}", label=parse_label, source_var="s_MovesResponseJson"))
        statements.append(json_get("Numeric", f"target{index}_um", f"d_Target{index}Um", source_var="s_MovesResponseJson"))
        statements.append(json_get("String", f"confirm_text{index}", f"s_ConfirmText{index}", source_var="s_MovesResponseJson"))
        statements.append(display(f"s_ConfirmText{index}"))
        statements.extend(move_stage_variable(f"s_MoveStage{index}", f"d_Target{index}Um", "d_Vel_Align_Medium"))
        statements.extend(query_stage("AfterMove"))
        payload = base_payload("record_applied_move", transition_id=transition_id)
        payload["stage"] = f"__STAGE_VAR_{index}__"
        fields = flat_fields("AfterMove")
        statements.extend(build_json_with_string_vars(payload, [(f"stage", f"s_MoveStage{index}")], numeric_fields(fields), "s_PythonInputJson"))
        statements.append(tmpython("CleanroomWorkflowStep"))
        statements.append(display("s_PythonResultJson"))
        statements.extend(parse_ok("L_Error_Python"))
        statements.append(goto(next_label))
    statements.append(label(f"L_{context}_{safe_id(transition_id)}_AppliedAll"))
    return statements


def call_python_no_move(payload: dict[str, Any], class_name: str, error_label: str, position_prefix: str | None = None) -> list[str]:
    statements: list[str] = []
    fields = numeric_fields(flat_fields(position_prefix)) if position_prefix else []
    statements.extend(build_json(payload, fields, "s_PythonInputJson"))
    statements.append(tmpython(class_name))
    statements.append(display("s_PythonResultJson"))
    statements.extend(parse_ok(error_label))
    return statements


def call_python_for_moves(
    payload: dict[str, Any],
    class_name: str,
    error_label: str,
    done_label: str,
    position_prefix: str,
    continue_label: str,
) -> list[str]:
    statements: list[str] = []
    statements.extend(build_json(payload, numeric_fields(flat_fields(position_prefix)), "s_PythonInputJson"))
    statements.append(tmpython(class_name))
    statements.append(display("s_PythonResultJson"))
    # apply_returned_moves() below issues its own per-move TMPython calls
    # (record_applied_move), which overwrite s_PythonResultJson. Snapshot this
    # moves-list response into its own variable now, so stageN/targetN_um/
    # confirm_textN can still be read correctly for move 2+ after move 1's
    # record_applied_move call has already clobbered s_PythonResultJson - see
    # COMMON_MISTAKES.md #22.
    statements.append(set_string("s_PythonResultJson", out="s_MovesResponseJson"))
    statements.extend(parse_ok(error_label))
    statements.append(json_get("String", "action", "s_NextAction"))
    statements.append(json_get("Numeric", "move_count", "d_MoveCount"))
    statements.append(ifstring("s_NextAction", "=", "transition_complete"))
    statements.append(goto(done_label))
    statements.append(ifstring("s_NextAction", "=", "entry_move_requested"))
    statements.append(goto(continue_label))
    statements.append(ifstring("s_NextAction", "=", "move_requested"))
    statements.append(goto(continue_label))
    statements.append(goto(error_label))
    statements.append(label(continue_label))
    return statements


def settings_for_capture(capture_id: str) -> dict[str, Any]:
    data = DEFAULT_CLEANROOM_DATA
    override = data.get("capture_settings_overrides", {}).get(capture_id)
    if override:
        return dict(override)
    position_id = CAPTURE_SPECS[capture_id]["position_id"]
    return dict(data["stored_positions"][position_id]["camera_settings"])


def base_payload(command: str, **values: Any) -> dict[str, Any]:
    payload = {
        "schema_version": SCHEMA_VERSION,
        "command": command,
        "memory_path": MEMORY_PATH,
        "memory_output_path": MEMORY_PATH,
        "output_path": MEMORY_PATH,
        "data_path": CLEANROOM_DATA_PATH,
    }
    payload.update(values)
    return payload


def flat_fields(prefix: str) -> list[tuple[str, str]]:
    # JSON-key prefix and YASE-variable prefix are deliberately different things.
    # cleanroom_workflow.py's required_machine_positions_payload() is always called
    # with no prefix (expects bare "camera_machine_x_um" etc.) except inside
    # capture_pose_pair(), which explicitly matches "before_"/"after_" for the
    # record_capture grab-timing pair. Every other call site (Current, AfterMove)
    # must send unprefixed JSON keys, even though the local YASE variable keeps
    # its distinguishing prefix (d_CurrentCameraXUm, d_AfterMoveCameraXUm, ...).
    lower = prefix[:1].lower() + prefix[1:]
    json_prefix = f"{lower}_" if lower in ("before", "after") else ""
    return [(f"{json_prefix}{field}", f"d_{prefix}{suffix}") for _stage, suffix, field in QUERY_STAGES]


def numeric_fields(fields: list[tuple[str, str]]) -> list[tuple[str, str]]:
    return fields


def start(sequence_name: str) -> list[str]:
    return [
        statement("****", "XSEQFlowControl", label="L_Start", params=[param("Comment", "String", "Input", string="")]),
        set_string_const(sequence_name, "s_SequenceName"),
        display("s_SequenceName"),
        set_num("d_ErrorType", "0.0"),
        set_string_const("", "s_ErrorMessage"),
    ]


def success(sequence_name: str, message: str) -> list[str]:
    return [
        set_num("d_ErrorType", "0.0", label="L_Success"),
        set_string_const(message, "s_ErrorMessage"),
        goto("L_End"),
    ]


def common_errors() -> list[str]:
    return [
        *error_label("L_Error_Fiducial", "31.0", "Stages are not fiducialed. Aborted before cleanroom motion."),
        *error_label("L_Error_Python", "41.0", "Python returned ok=false or an unsupported cleanroom action."),
        *error_label("L_Error_Timeout", "51.0", "Stage wait timed out after MoveStage."),
        *error_label("L_Error_Velocity", "61.0", "Velocity variable was not positive."),
    ]


def error_label(label_name: str, code: str, message: str) -> list[str]:
    return [
        set_num("d_ErrorType", code, label=label_name),
        set_string_const(message, "s_ErrorMessage"),
        goto("L_End"),
    ]


def end() -> list[str]:
    return [
        statement("DisplayStatus", "Standard", label="L_End", params=[
            param("Status text", "String", "Input", variable="s_ErrorMessage"),
        ]),
        statement("ReturnNumParam", "XSEQDefinition", params=[
            param("Name", "String", "Input", string="ErrorType"),
            param("Value", "DBL", "Input", variable="d_ErrorType"),
        ]),
        statement("ReturnStrParam", "XSEQDefinition", params=[
            param("Name", "String", "Input", string="ErrorMessage"),
            param("Value", "String", "Input", variable="s_ErrorMessage"),
        ]),
        statement("EndSeq", "Standard"),
    ]


def label(label_name: str) -> str:
    return statement("****", "XSEQFlowControl", label=label_name, params=[param("Comment", "String", "Input", string="")])


def stage_check(error_label_name: str) -> list[str]:
    return [
        statement("StageCheckAllFiducialed", "Stage", params=[param("Fiducialed?", "Boolean", "Output", variable="b_StagesFiducialed")]),
        ifnum("b_StagesFiducialed", "=", "0.0"),
        goto(error_label_name),
    ]


def get_velocities() -> list[str]:
    return [
        get_num_var("VelocityCameraMedium", "d_Vel_Camera_Medium"),
        positive_velocity("d_Vel_Camera_Medium"),
        get_num_var("VelocityAlignMedium", "d_Vel_Align_Medium"),
        positive_velocity("d_Vel_Align_Medium"),
        get_num_var("VelocityZoom", "d_Vel_Zoom"),
        positive_velocity("d_Vel_Zoom"),
    ]


def positive_velocity(variable: str) -> str:
    return "\n".join([ifnum(variable, "<=", "0.0"), goto("L_Error_Velocity")])


def get_num_var(name: str, variable: str) -> str:
    return statement("GetNumVar", "VariableIO", params=[
        param("from", "Enum Word", "Input", string="System"),
        param("Path", "String", "Input", string=""),
        param("Section", "String", "Input", string="MainVelocity"),
        param("Name", "String", "Input", string=name),
        param("VarValueOut", "DBL", "Output", variable=variable),
    ])


def setting_statements(settings: dict[str, Any]) -> list[str]:
    result = []
    if settings.get("exposure") is not None:
        result.append(set_analog("cam_12_ExpTime", float(settings["exposure"])))
    for line in ("Illu_Coax", "Illu_1", "Illu_2"):
        if settings.get(line) is not None:
            result.append(set_analog(line, float(settings[line])))
    return result


def set_analog(line: str, value: float) -> str:
    return statement("SetAnalogOut", "Analog", params=[
        param("Analog Line", "String", "Input", string=line),
        param("Value", "DBL", "Input", string=float_string(value), numeric=float_string(value)),
    ])


def query_stage(prefix: str) -> list[str]:
    result = []
    for stage, suffix, _field in QUERY_STAGES:
        result.append(statement("QueryStage", "Stage", params=[
            param("Stage", "String", "Input", string=stage),
            param("Query", "Enum Word", "Input", string="Absolute"),
            param("Position [um]", "DBL", "Output", variable=f"d_{prefix}{suffix}"),
            param("Message", "String", "Output", variable="s_QueryStageMessage"),
        ]))
    return result


def move_stage(stage: str, target_um: float, velocity_var: str) -> list[str]:
    return [
        statement("MoveStage", "Stage", params=[
            param("Stage", "String", "Input", string=stage),
            param("Velocity [um/s]", "DBL", "Input", variable=velocity_var),
            param("Distance [um]", "DBL", "Input", string=float_string(target_um), numeric=float_string(target_um)),
            param("Sync", "Enum Word", "Input", string="No sync"),
            param("rel/abs", "Enum Word", "Input", string="Absolute"),
        ]),
        statement("SEQ::SUB_SYS_AxisWaitFinishList", "system..", params=[param("AxisList [CSV Format]", "String", "Input", string=stage)]),
        ifnum("Timeout", "=", "1.0"),
        goto("L_Error_Timeout"),
    ]


def move_stage_variable(stage_var: str, target_var: str, velocity_var: str) -> list[str]:
    return [
        statement("MoveStage", "Stage", params=[
            param("Stage", "String", "Input", variable=stage_var),
            param("Velocity [um/s]", "DBL", "Input", variable=velocity_var),
            param("Distance [um]", "DBL", "Input", variable=target_var),
            param("Sync", "Enum Word", "Input", string="No sync"),
            param("rel/abs", "Enum Word", "Input", string="Absolute"),
        ]),
        statement("SEQ::SUB_SYS_AxisWaitFinishList", "system..", params=[param("AxisList [CSV Format]", "String", "Input", variable=stage_var)]),
        ifnum("Timeout", "=", "1.0"),
        goto("L_Error_Timeout"),
    ]


def grab() -> str:
    return statement("Grab", "AdvancedIMAQ", params=[
        param("Camera", "String", "Input", string="CAM_12"),
        param("Image Out", "String", "Output", variable="r_Image_Ref"),
    ])


def imaq_write() -> str:
    return statement("IMAQWriteFile", "AdvancedIMAQ", params=[
        param("Image In", "String", "Input", variable="r_Image_Ref"),
        param("FileName", "String", "Input", string="python_vision_input.bmp"),
        param("FileType", "Enum Word", "Input", string="BMP"),
    ])


def tmpython(class_name: str) -> str:
    return statement("TMPython_ExecuteScript", "", params=[
        param("Interpreter", "String", "Input", string=INTERPRETER),
        param("Module", "String", "Input", string=MODULE),
        param("Class", "String", "Input", string=class_name),
        param("ParamIn", "String", "Input", variable="s_PythonInputJson"),
        param("ParamOut", "String", "Output", variable="s_PythonResultJson"),
    ])


def build_json(payload: dict[str, Any], numeric_fields: list[tuple[str, str]], output_var: str) -> list[str]:
    return build_json_with_string_vars(payload, [], numeric_fields, output_var)


def build_json_with_string_vars(
    payload: dict[str, Any],
    string_fields: list[tuple[str, str]],
    numeric_fields: list[tuple[str, str]],
    output_var: str,
) -> list[str]:
    clean_payload = {key: value for key, value in payload.items() if not (isinstance(value, str) and value.startswith("__STAGE_VAR_"))}
    parts: list[tuple[str, str, str]] = []
    for key, variable in string_fields:
        parts.append(("string", key, variable))
    for key, variable in numeric_fields:
        parts.append(("numeric", key, variable))
    if not parts:
        return [set_string_const(json.dumps(clean_payload, separators=(",", ":")), output_var)]
    statements: list[str] = []
    prefix = json.dumps(clean_payload, separators=(",", ":"))[:-1]
    statements.append(set_string_const(prefix, "s_Json00"))
    previous = "s_Json00"
    counter = 1
    for kind, key, variable in parts:
        after_key = f"s_Json{counter:02d}"
        statements.append(set_string(previous, f',"{key}":', after_key))
        previous = after_key
        counter += 1
        after_value = f"s_Json{counter:02d}"
        if kind == "string":
            statements.append(set_string(previous, '"', after_value))
            previous = after_value
            counter += 1
            after_variable = f"s_Json{counter:02d}"
            statements.append(set_string(previous, variable_2=variable, out=after_variable))
            previous = after_variable
            counter += 1
            after_quote = f"s_Json{counter:02d}"
            statements.append(set_string(previous, '"', after_quote))
            previous = after_quote
        else:
            statements.append(set_str_num(previous, variable, after_value, precision="6"))
            previous = after_value
        counter += 1
    statements.append(set_string(previous, "}", output_var))
    return statements


def parse_ok(error_label_name: str) -> list[str]:
    return [
        json_get("Boolean", "ok", "b_PythonOk"),
        ifnum("b_PythonOk", "=", "0.0"),
        goto(error_label_name),
        json_get("Numeric", "schema_version", "d_SchemaVersion"),
        ifnum("d_SchemaVersion", "<>", f"{SCHEMA_VERSION}.0"),
        goto(error_label_name),
    ]


def parse_ok_allow_retake(error_label_name: str, retake_label: str) -> list[str]:
    return [
        json_get("Boolean", "ok", "b_PythonOk"),
        json_get("String", "action", "s_NextAction"),
        ifstring("s_NextAction", "=", "retake_requested"),
        goto(retake_label),
        ifnum("b_PythonOk", "=", "0.0"),
        goto(error_label_name),
        json_get("Numeric", "schema_version", "d_SchemaVersion"),
        ifnum("d_SchemaVersion", "<>", f"{SCHEMA_VERSION}.0"),
        goto(error_label_name),
        ifstring("s_NextAction", "<>", "capture_recorded"),
        goto(error_label_name),
    ]


def json_get(kind: str, path: str, out_var: str, *, label: str = "", source_var: str = "s_PythonResultJson") -> str:
    type_name = {"Boolean": "Boolean", "Numeric": "DBL", "String": "String"}[kind]
    return statement(f"JSON_GetFieldValue{kind}", "JSON", label=label, params=[
        param("JSONString in", "String", "Input", variable=source_var),
        param("Path", "String", "Input", string=path),
        param("Value", type_name, "Output", variable=out_var),
        param("JSONString out", "String", "Output", variable="s_PythonResultJsonParsed"),
    ])


def write_file(path: str, data_var: str, success_var: str) -> str:
    return statement("WriteToFile", "FileIO", params=[
        param("File Path", "String", "Input", string=path.replace("/", "\\")),
        param("Mode", "Enum Word", "Input", string="New file"),
        param("Data", "String", "Input", variable=data_var),
        param("success", "Boolean", "Output", variable=success_var),
    ])


def display(var_name: str) -> str:
    return statement("DisplayStatus", "Standard", params=[param("Status text", "String", "Input", variable=var_name)])


def display_literal(text: str, variable: str) -> list[str]:
    return [set_string_const(text, variable), display(variable)]


def set_num(variable: str, value: str, *, label: str = "") -> str:
    return statement("set", "Standard", label=label, params=[
        param("Value", "DBL", "Input", string=value, numeric=value),
        param("Number out", "DBL", "Output", variable=variable),
    ])


def set_string_const(value: str, out: str, *, label: str = "") -> str:
    return statement("SetString", "Standard", label=label, params=[
        param("String 1", "String", "Input", string=value),
        param("String 2", "String", "Input", string=""),
        param("String out", "String", "Output", variable=out),
    ])


def set_string(variable_1: str, string_2: str | None = None, out: str | None = None, *, variable_2: str | None = None) -> str:
    return statement("SetString", "Standard", params=[
        param("String 1", "String", "Input", variable=variable_1),
        param("String 2", "String", "Input", variable=variable_2) if variable_2 else param("String 2", "String", "Input", string=string_2 or ""),
        param("String out", "String", "Output", variable=out or "s_StringOut"),
    ])


def set_str_num(string_var: str, number_var: str, out: str, *, precision: str) -> str:
    return statement("SetStrNum", "Standard", params=[
        param("String", "String", "Input", variable=string_var),
        param("Number", "DBL", "Input", variable=number_var),
        param("Precision", "I32", "Input", string=precision, numeric=precision),
        param("String out", "String", "Output", variable=out),
    ])


def ifnum(variable: str, comp: str, value: str, *, label: str = "") -> str:
    return statement("ifnum", "Standard", label=label, params=[
        param("Num1", "DBL", "Input", variable=variable),
        param("Comp", "Enum Word", "Input", string=comp),
        param("Num2", "DBL", "Input", string=value, numeric=value),
    ])


def ifstring(variable: str, comp: str, value: str) -> str:
    return statement("ifstring", "Standard", params=[
        param("String1", "String", "Input", variable=variable),
        param("Comp", "Enum Word", "Input", string=comp),
        param("String2", "String", "Input", string=value),
    ])


def goto(label_name: str) -> str:
    return statement("Goto", "XSEQFlowControl", params=[param("Label", "String", "Input", string=label_name)])


def statement(name: str, library: str, *, label: str = "", params: list[str] | None = None) -> str:
    params = params or []
    inner = "\n".join(f"      {item}" for item in params)
    if inner:
        return f'   <Statement Label="{xml(label)}" Editable="FALSE" Name="{xml(name)}" Library="{xml(library)}">\n{inner}\n   </Statement>'
    return f'   <Statement Label="{xml(label)}" Editable="FALSE" Name="{xml(name)}" Library="{xml(library)}">\n   </Statement>'


def param(
    name: str,
    type_: str,
    direction: str,
    *,
    string: str | None = None,
    numeric: str | None = None,
    variable: str | None = None,
) -> str:
    attrs = [
        f'Name="{xml(name)}"',
        'Description=""',
        f'Type="{xml(type_)}"',
        f'Direction="{xml(direction)}"',
    ]
    if variable is None:
        attrs.append('ValueType="Constant"')
        attrs.append(f'NumericValue="{xml(numeric or "0.0")}"')
        attrs.append(f'StringValue="{xml(string or "")}"')
    else:
        attrs.append('ValueType="Variable"')
        attrs.append(f'VariableName="{xml(variable)}"')
    return f"<Parameter {' '.join(attrs)} />"


def document(sequence_name: str, statements: list[str], description: str) -> str:
    comments = [
        f"   <Comment>{xml(sequence_name)}</Comment>",
        f"   <Comment>{xml(description)}</Comment>",
        "   <Comment>Cleanroom implementation. Review MACHINE_CONFIGURATION.md and COMMON_MISTAKES.md before machine use.</Comment>",
    ]
    history = f"""   <SequenceProperties>
   </SequenceProperties>
   <SequenceTags>
      <Tag>cleanroom_entry_point</Tag>
   </SequenceTags>
   <History>
      <Sequence-Description>{xml(description)}</Sequence-Description>
      <Entry>2026-07-31 Generated migration_v11 cleanroom YASE workflow</Entry>
   </History>"""
    return "<?xml version=\"1.0\" encoding=\"ISO-8859-1\"?>\n<Sequence>\n" + "\n".join(comments + statements + [history]) + "\n</Sequence>\n"


def xml(value: Any) -> str:
    return escape(str(value), quote=True)


def float_string(value: float) -> str:
    return f"{float(value):.12g}"


def safe_id(value: str) -> str:
    return "".join(ch if ch.isalnum() else "_" for ch in value)


def validate_generated_files() -> None:
    for path in WORKFLOW_DIR.glob("*.xseq"):
        text = path.read_text(encoding="utf-8")
        for term in BAD_GENERATED_TERMS:
            if term in text:
                raise RuntimeError(f"{path.name} contains forbidden term {term}")
        if "@L_" in text:
            raise RuntimeError(f"{path.name} contains an @L_ label")
        if "Python_37" in text or "Python_310_ALIGNMENT_TEST" in text:
            raise RuntimeError(f"{path.name} uses an invalid TMPython interpreter")
        if "Input JSON" in text or "Result JSON" in text:
            raise RuntimeError(f"{path.name} uses wrong TMPython parameter names")
        labels = []
        for line in text.splitlines():
            marker = '<Statement Label="'
            if marker not in line:
                continue
            label_value = line.split(marker, 1)[1].split('"', 1)[0]
            if label_value:
                labels.append(label_value)
        duplicates = sorted({label for label in labels if labels.count(label) > 1})
        if duplicates:
            raise RuntimeError(f"{path.name} contains duplicate labels: {duplicates}")


if __name__ == "__main__":
    main()
