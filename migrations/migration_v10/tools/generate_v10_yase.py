"""Generate migration v10 YASE sequence files.

The generated files intentionally keep the same plain XML style as the
checked-in v4/v5 sequences so they can be statically reviewed and copied into
the Python_Automation process folders.
"""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from html import escape
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[3]
MIGRATION = ROOT / "migrations" / "migration_v10"
STANDARD_POSITIONS_JSON = MIGRATION / "standard_positions.json"
STANDARD_POSITION_DIR = MIGRATION / "SUB_v10_standard_positions"
WORKFLOW_DIR = MIGRATION / "SUB_v10_vision_workflow"

PYTHON_ENV = "D:/TestMasterData/Process/Python_Automation/python_env"
LOG_DIR = f"{PYTHON_ENV}/log"
DATA_DIR = "D:/TestMasterData/data/Python_Automation"
MEMORY_PATH = f"{LOG_DIR}/v10_vision_memory.json"
RECORD_ROOT = f"{LOG_DIR}/v10_recorded_evidence"
SAVE_POSITION_ARCHIVE_ROOT = f"{LOG_DIR}/v10_saved_position_images"
STANDARD_POSITIONS_MACHINE_PATH = f"{PYTHON_ENV}/standard_positions_v10/standard_positions.json"
STANDARD_BASELINE_MACHINE_DIR = f"{PYTHON_ENV}/standard_positions_v10/vision_baselines"
SAVED_POSITION_REFERENCES_MACHINE_PATH = f"{PYTHON_ENV}/standard_positions_v10/saved_position_references.json"
IMAGE_PATH = f"{DATA_DIR}/python_vision_input.bmp"
INTERPRETER = "Python_310_PYTHON_AUTOMATION_INTERPRETER"
MODULE = "python_vision_geometry.v10_offset_workflow"
SCHEMA_VERSION = 2
AXIS_WAIT_TIMEOUT_SECONDS = 45.0
AXIS_WAIT_MARGIN_SECONDS = 5.0
MAX_PREDICTED_MOVE_SECONDS = AXIS_WAIT_TIMEOUT_SECONDS - AXIS_WAIT_MARGIN_SECONDS

STAGE_ORDER = [
    "Camera_X",
    "Camera_Z",
    "Zoom",
    "Camera_Y",
    "Align_X1",
    "Align_Z1",
    "Align_Y1",
    "Align_X2",
    "Align_Z2",
    "Align_Y2",
]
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
QUERY_STAGE_SUFFIX_BY_STAGE = {stage: variable_suffix for stage, variable_suffix, _field in QUERY_STAGES}
CAPTURE_IDS = [
    "2.1.1", "2.2.1", "2.2.2", "2.3.1", "2.4.1", "2.5.1",
    "4.1.1", "4.2.1", "4.2.2", "4.3.1", "4.4.1", "4.5.1",
]
OFFSET_CAPTURE_IDS = ["2.1.1", "2.5.1", "4.1.1", "4.5.1"]
TRANSITIONS = [
    "2.1_to_2.2", "2.2_to_2.3", "2.3_to_2.4", "2.4_to_2.5", "2.5_to_final",
    "4.1_to_4.2", "4.2_to_4.3", "4.3_to_4.4", "4.4_to_4.5", "4.5_to_final",
]
# Ball 1 and ball 2 are separate guarded workflows (each tower can hold and place
# its own ball independently) so either can be run on its own, in either order,
# after the once-per-day SUB_V10EntryDailyCalibration_Guarded.xseq subprocess.
BALL_WORKFLOW_TOWER = {"ball_1": "tower_1", "ball_2": "tower_2"}
BALL_WORKFLOW_LABEL = {"ball_1": "Ball1", "ball_2": "Ball2"}
BALL_WORKFLOW_CHAIN_PREFIX = {"ball_1": "2", "ball_2": "4"}
CAPTURE_ANALOG_OVERRIDES = {
    "2.2.2": {
        "cam_12_ExpTime": 11000.0,
        "Illu_Coax": 0.9,
        "Illu_1": 0.9,
        "Illu_2": 0.9,
    },
    "4.2.2": {
        "cam_12_ExpTime": 200000.0,
        "Illu_Coax": 0.9,
        "Illu_1": 0.9,
        "Illu_2": 0.9,
    },
}
CAPTURE_SETTINGS_SOURCE_LABEL = {
    "2.2.2": "V10 refined side settings",
    "4.2.2": "V10 refined side settings",
}
SAVE_POSITION_ANALOG_READBACKS = [
    ("cam_12_ExpTime", "CameraExposure", "camera_exposure", "camera_exposure_last_change_time"),
    ("Illu_Coax", "IlluCoax", "illu_coax", "illu_coax_last_change_time"),
    ("Illu_1", "Illu1", "illu_1", "illu_1_last_change_time"),
    ("Illu_2", "Illu2", "illu_2", "illu_2_last_change_time"),
]
EDITOR_SAVED_FILES = {
    "SUB_V10ApplyApproachMove_Guarded.xseq",
    "SUB_V10ApplyOffsetCorrectionMove_Guarded.xseq",
    "SUB_V10EntrySavePosition_ReadOnly.xseq",
    "SUB_V10EntryDailyCalibration_Guarded.xseq",
    "SUB_V10EntryBall1Workflow_Guarded.xseq",
    "SUB_V10EntryBall2Workflow_Guarded.xseq",
    "SUB_V10SavedEntryReferenceMove_tower_1_Guarded.xseq",
    "SUB_V10SavedEntryReferenceMove_tower_2_Guarded.xseq",
    "SUB_V10SequenceMemoryInit_ReadOnly.xseq",
}


def main() -> None:
    STANDARD_POSITION_DIR.mkdir(parents=True, exist_ok=True)
    WORKFLOW_DIR.mkdir(parents=True, exist_ok=True)
    payload = json.loads(STANDARD_POSITIONS_JSON.read_text(encoding="utf-8"))
    positions = payload["positions"]
    clearance_y_by_tower = tower_clearance_y_by_tower(positions)
    remove_stale_generated_files(positions)
    for position in positions:
        write_text(standard_position_path(position), generate_standard_position_sequence(position, clearance_y_by_tower))
    write_text(WORKFLOW_DIR / "SUB_V10SequenceMemoryInit_ReadOnly.xseq", generate_init_sequence())
    write_text(WORKFLOW_DIR / "SUB_V10ApplyApproachMove_Guarded.xseq", generate_apply_move_sequence("approach"))
    write_text(WORKFLOW_DIR / "SUB_V10ApplyOffsetCorrectionMove_Guarded.xseq", generate_apply_move_sequence("offset"))
    write_text(entry_save_position_sequence_path(), generate_entry_save_position_sequence())
    for tower in ("tower_1", "tower_2"):
        write_text(arm_calibration_sequence_path(tower), generate_arm_calibration_sequence(tower, positions))
        write_text(saved_entry_reference_sequence_path(tower), generate_saved_entry_reference_sequence(tower))
    for capture_id in CAPTURE_IDS:
        write_text(capture_sequence_path(capture_id), generate_capture_sequence(capture_id, positions))
    for capture_id in OFFSET_CAPTURE_IDS:
        write_text(offset_sequence_path(capture_id), generate_offset_sequence(capture_id))
    for transition_id in TRANSITIONS:
        write_text(transition_sequence_path(transition_id), generate_transition_sequence(transition_id, positions))
    write_text(final_verification_sequence_path(), generate_final_verification_sequence())
    write_text(daily_calibration_workflow_path(), generate_daily_calibration_workflow())
    for ball in ("ball_1", "ball_2"):
        write_text(ball_workflow_path(ball), generate_ball_workflow(ball, positions))
    write_text(final_placement_workflow_path(), generate_final_placement_workflow())


def remove_stale_generated_files(positions: list[dict[str, Any]]) -> None:
    """Delete previously-generated files for capture/offset/transition ids that
    no longer exist, so a superseded chain never lingers alongside the current one."""

    expected = {standard_position_path(position).name for position in positions}
    expected.add("SUB_V10SequenceMemoryInit_ReadOnly.xseq")
    expected.add("SUB_V10ApplyApproachMove_Guarded.xseq")
    expected.add("SUB_V10ApplyOffsetCorrectionMove_Guarded.xseq")
    expected.add(entry_save_position_sequence_path().name)
    expected.add(final_verification_sequence_path().name)
    expected.add(daily_calibration_workflow_path().name)
    expected.add(final_placement_workflow_path().name)
    for ball in ("ball_1", "ball_2"):
        expected.add(ball_workflow_path(ball).name)
    for tower in ("tower_1", "tower_2"):
        expected.add(arm_calibration_sequence_path(tower).name)
        expected.add(saved_entry_reference_sequence_path(tower).name)
    for capture_id in CAPTURE_IDS:
        expected.add(capture_sequence_path(capture_id).name)
    for capture_id in OFFSET_CAPTURE_IDS:
        expected.add(offset_sequence_path(capture_id).name)
    for transition_id in TRANSITIONS:
        expected.add(transition_sequence_path(transition_id).name)
    for directory in (STANDARD_POSITION_DIR, WORKFLOW_DIR):
        if not directory.is_dir():
            continue
        for path in directory.glob("*.xseq"):
            if path.name not in expected:
                path.unlink()


def generate_standard_position_sequence(position: dict[str, Any], clearance_y_by_tower: dict[str, float]) -> str:
    sequence_name = standard_position_path(position).stem
    moves = position_moves(position, clearance_y_by_tower)
    analogs = position_analogs(position)
    confirm = (
        f"V10 standard position {position['id']} ({position['label']}). "
        f"Move to hardcoded machine targets and set exposure/lights. "
        f"All moving towers raise before camera or tower X/Z motion; tower Z precedes X, "
        f"then towers lower to final Y. "
        f"Uses medium speeds for approach. Confirm chip, trench, both balls, tower, "
        f"and camera clearance."
    )
    statements = common_sequence_start(sequence_name)
    if not moves and not analogs:
        statements.extend(error_and_end_statements("52.0", "No known v10 targets or settings for this position."))
        return sequence_document(sequence_name, statements, "V10 standard position with no hardware action.")
    statements.extend(stage_check_statements("L_Error_Fiducial"))
    statements.extend(get_standard_position_velocities())
    statements.extend(display_status_literal(confirm, "s_ConfirmText"))
    for stage, target in moves:
        statements.extend(move_stage_and_wait(stage, target, velocity_var_for_standard_stage(stage)))
    for line, value in analogs:
        statements.append(set_analog_statement(line, value))
    statements.extend(success_and_error_end(sequence_name, success_text=f"{sequence_name} complete."))
    return sequence_document(sequence_name, statements, f"V10 hardcoded standard position {position['id']}.")


def generate_apply_move_sequence(kind: str) -> str:
    if kind == "approach":
        sequence_name = "SUB_V10ApplyApproachMove_Guarded"
        allowed = STAGE_ORDER
        velocity_statements = get_apply_approach_velocities()
        select_velocity = select_approach_velocity_statements()
        description = "Apply one operator-confirmed medium-speed v10 transition move."
    else:
        sequence_name = "SUB_V10ApplyOffsetCorrectionMove_Guarded"
        allowed = ["Align_X1", "Align_Y1", "Align_Z1", "Align_X2", "Align_Y2", "Align_Z2"]
        velocity_statements = get_apply_offset_velocities()
        select_velocity = select_offset_velocity_statements()
        description = "Apply one operator-confirmed slow v10 offset-correction move."
    statements = common_sequence_start(sequence_name)
    statements.extend(declare_move_params(default_max=None if kind == "approach" else "350.0"))
    statements.extend(stage_check_statements("L_Error_Fiducial"))
    statements.extend(validate_stage_statements(allowed))
    statements.extend(validate_delta_statements(enforce_max=kind == "offset"))
    statements.extend(velocity_statements)
    statements.extend(select_velocity)
    statements.extend(validate_move_duration_statements())
    statements.extend(move_popup_statements())
    statements.append(display_status_variable("s_MovePopupText"))
    statements.append(
        statement(
            "MoveStage",
            "Stage",
            label="L_MoveAbsolute",
            params=[
                param("Stage", "String", "Input", variable="s_MoveStage"),
                param("Velocity [um/s]", "DBL", "Input", variable="d_MoveVelocity"),
                param("Distance [um]", "DBL", "Input", variable="d_TargetUm"),
                param("Sync", "Enum Word", "Input", string="No sync"),
                param("rel/abs", "Enum Word", "Input", string="Absolute"),
            ],
        )
    )
    statements.append(
        statement(
            "SEQ::SUB_SYS_AxisWaitFinishList",
            "system..",
            params=[param("AxisList [CSV Format]", "String", "Input", variable="s_MoveStage")],
        )
    )
    statements.append(ifnum_statement("Timeout", "=", "1.0"))
    statements.append(goto_statement("L_Error_Timeout"))
    statements.extend(
        success_and_error_end(
            sequence_name,
            success_text=f"{sequence_name} complete.",
            include_delta_error=kind == "offset",
        )
    )
    return sequence_document(sequence_name, statements, description)


def generate_init_sequence() -> str:
    sequence_name = "SUB_V10SequenceMemoryInit_ReadOnly"
    payload = {
        "schema_version": SCHEMA_VERSION,
        "command": "init",
        "memory_path": MEMORY_PATH,
        "standard_positions_path": STANDARD_POSITIONS_MACHINE_PATH,
        "standard_baseline_dir": STANDARD_BASELINE_MACHINE_DIR,
        "output_path": MEMORY_PATH,
    }
    statements = common_sequence_start(sequence_name)
    statements.extend(json_builder_statements(payload, [], "s_PythonInputJson"))
    statements.append(write_file_statement(r"D:\TestMasterData\Process\Python_Automation\python_env\log\v10_init_input.json", "s_PythonInputJson", "b_V10InitInputWritten"))
    statements.append(tmpython_statement("V10VisionWorkflowStep"))
    statements.append(display_status_variable("s_PythonResultJson"))
    statements.append(write_file_statement(r"D:\TestMasterData\Process\Python_Automation\python_env\log\v10_init_result_from_yase.json", "s_PythonResultJson", "b_V10InitResultWritten"))
    statements.extend(return_success_end(sequence_name))
    statements.extend(final_return_end())
    return sequence_document(sequence_name, statements, "Initialize v10 vision workflow memory.")


def entry_save_position_sequence_path() -> Path:
    return WORKFLOW_DIR / "SUB_V10EntrySavePosition_ReadOnly.xseq"


def generate_entry_save_position_sequence() -> str:
    sequence_name = entry_save_position_sequence_path().stem
    payload = {
        "schema_version": SCHEMA_VERSION,
        "command": "save_position_image_archive",
        "image_path": IMAGE_PATH,
        "archive_root": SAVE_POSITION_ARCHIVE_ROOT,
        "standard_positions_path": STANDARD_POSITIONS_MACHINE_PATH,
        "output_path": f"{LOG_DIR}/v10_entry_save_position_result.json",
        "camera_settings": {
            "source": "live_get_analog_out_before_save_position_archive",
        },
    }
    numeric_fields = [
        (field_name, f"d_Current{variable_suffix}")
        for _stage, variable_suffix, field_name in QUERY_STAGES
    ]
    for _line, suffix, value_field, time_field in SAVE_POSITION_ANALOG_READBACKS:
        numeric_fields.append((value_field, f"d_{suffix}Value"))
        numeric_fields.append((time_field, f"d_{suffix}LastChangeTime"))

    statements = common_sequence_start(sequence_name)
    statements.extend(stage_check_statements("L_Error_Fiducial"))
    statements.extend(
        display_status_literal(
            (
                "V10 save position/image archive: querying current stages and light/exposure, "
                "then taking one CAM_12 picture before opening the Python save UI."
            ),
            "s_SaveArchiveStatusText",
        )
    )
    statements.extend(query_stage_statements("Current"))
    for line, suffix, _value_field, _time_field in SAVE_POSITION_ANALOG_READBACKS:
        statements.append(get_analog_out_statement(line, f"d_{suffix}Value", f"d_{suffix}LastChangeTime"))
    statements.append(grab_statement())
    statements.append(imaq_write_statement())
    statements.extend(json_builder_statements(payload, numeric_fields, "s_PythonInputJson"))
    statements.append(
        write_file_statement(
            r"D:\TestMasterData\Process\Python_Automation\python_env\log\v10_entry_save_position_input.json",
            "s_PythonInputJson",
            "b_V10SavePositionArchiveInputWritten",
        )
    )
    statements.append(tmpython_statement("V10EntrySavePositionStep"))
    statements.append(display_status_variable("s_PythonResultJson"))
    statements.append(
        write_file_statement(
            r"D:\TestMasterData\Process\Python_Automation\python_env\log\v10_entry_save_position_result_from_yase.json",
            "s_PythonResultJson",
            "b_V10SavePositionArchiveResultWritten",
        )
    )
    statements.extend(parse_python_ok_or_error("L_Error_Python", parse_schema=True))
    statements.extend(return_success_end(sequence_name))
    statements.extend(simple_error_label("L_Error_Fiducial", "31.0", "Stages are not fiducialed. Aborted before v10 save-position archive."))
    statements.extend(simple_error_label("L_Error_Python", "41.0", "Python save-position archive returned ok=false or unsupported schema."))
    statements.extend(final_return_end())
    return sequence_document(
        sequence_name,
        statements,
        "Read-only V10 position/image archive with operator-selected V10 save label.",
    )


ARM_CALIBRATION_POSITION_BY_TOWER = {"tower_1": "1.1", "tower_2": "3.1"}
ARM_CALIBRATION_STAGES = {
    "tower_1": ("Align_X1", "Align_Y1", "Align_Z1"),
    "tower_2": ("Align_X2", "Align_Y2", "Align_Z2"),
}
def arm_calibration_sequence_path(tower: str) -> Path:
    return WORKFLOW_DIR / f"SUB_V10ArmCalibration_{tower}_ReadOnly.xseq"


def generate_arm_calibration_sequence(tower: str, positions: list[dict[str, Any]]) -> str:
    """TRANSITION_LOGIC.md's Step 1/Step 3: record today's tower X/Y/Z offset at the
    manually-engaged vacuum pose, against the stored 1.1/3.1 default. Independently
    runnable after manual positioning, like every other v10 subsequence - no popup,
    and the picture is taken first (for the operator's own record), though the
    offset itself comes from QueryStage, not the image."""

    sequence_name = arm_calibration_sequence_path(tower).stem
    position_id = ARM_CALIBRATION_POSITION_BY_TOWER[tower]
    position = position_by_id(positions, position_id)
    x_stage, y_stage, z_stage = ARM_CALIBRATION_STAGES[tower]
    payload = {
        "schema_version": SCHEMA_VERSION,
        "command": "record_arm_calibration",
        "tower": tower,
        "memory_path": MEMORY_PATH,
        "memory_output_path": MEMORY_PATH,
        "standard_positions_path": STANDARD_POSITIONS_MACHINE_PATH,
        "image_path": IMAGE_PATH,
        "record_folder_root": RECORD_ROOT,
        "output_path": f"{LOG_DIR}/v10_arm_calibration_{tower}_result.json",
        "camera_settings": {
            "exposure": setting_value(position, "exposure"),
            "Illu_Coax": 0.9,
            "Illu_1": 0.9,
            "Illu_2": 0.9,
            "source": "reapplied_arm_calibration_position_before_picture",
        },
    }
    numeric_fields = [
        ("machine_x_um", f"d_Current{QUERY_STAGE_SUFFIX_BY_STAGE[x_stage]}"),
        ("machine_y_um", f"d_Current{QUERY_STAGE_SUFFIX_BY_STAGE[y_stage]}"),
        ("machine_z_um", f"d_Current{QUERY_STAGE_SUFFIX_BY_STAGE[z_stage]}"),
        *[
            (field_name, f"d_Current{variable_suffix}")
            for _stage, variable_suffix, field_name in QUERY_STAGES
        ],
    ]
    statements = common_sequence_start(sequence_name)
    statements.extend(stage_check_statements("L_Error_Fiducial"))
    statements.extend(setting_statements(position))
    statements.extend(
        display_status_literal(
            (
                f"V10 arm calibration ({tower} at {position_id}): confirm the vacuum is "
                "manually engaged and no stage is moving, then take the picture and record."
            ),
            "s_CalibrationStatusText",
        )
    )
    statements.append(grab_statement())
    statements.append(imaq_write_statement())
    statements.extend(query_stage_statements("Current"))
    statements.extend(json_builder_statements(payload, numeric_fields, "s_PythonInputJson"))
    statements.append(write_file_statement(rf"D:\TestMasterData\Process\Python_Automation\python_env\log\v10_arm_calibration_{tower}_input.json", "s_PythonInputJson", f"b_V10ArmCalibration{tower}InputWritten"))
    statements.append(tmpython_statement("V10VisionWorkflowStep"))
    statements.append(display_status_variable("s_PythonResultJson"))
    statements.append(write_file_statement(rf"D:\TestMasterData\Process\Python_Automation\python_env\log\v10_arm_calibration_{tower}_result_from_yase.json", "s_PythonResultJson", f"b_V10ArmCalibration{tower}ResultWritten"))
    statements.extend(parse_python_ok_or_error("L_Error_Python", parse_schema=True))
    statements.extend(return_success_end(sequence_name))
    statements.extend(simple_error_label("L_Error_Fiducial", "31.0", "Stages are not fiducialed. Aborted before v10 arm calibration."))
    statements.extend(simple_error_label("L_Error_Python", "41.0", "Python arm calibration returned ok=false or unsupported schema."))
    statements.extend(final_return_end())
    return sequence_document(
        sequence_name,
        statements,
        f"Record today's {tower} arm-calibration offset against the {position_id} default.",
    )


def generate_capture_sequence(capture_id: str, positions: list[dict[str, Any]]) -> str:
    sequence_name = capture_sequence_path(capture_id).stem
    position_id = capture_id.rsplit(".", 1)[0]
    position = position_by_id(positions, position_id)
    settings_source = CAPTURE_SETTINGS_SOURCE_LABEL.get(capture_id, "the standard position")
    exposure = capture_exposure_value(capture_id, position)
    payload = {
        "schema_version": SCHEMA_VERSION,
        "command": "record_capture",
        "capture_id": capture_id,
        "memory_path": MEMORY_PATH,
        "memory_output_path": MEMORY_PATH,
        "standard_positions_path": STANDARD_POSITIONS_MACHINE_PATH,
        "standard_baseline_dir": STANDARD_BASELINE_MACHINE_DIR,
        "image_path": IMAGE_PATH,
        "record_folder_root": RECORD_ROOT,
        "roi_output_path": f"{LOG_DIR}/v10_{capture_id}_reviewed_rois.json",
        "review_session_output_path": f"{LOG_DIR}/v10_{capture_id}_reviewed_session.json",
        "result_output_path": f"{LOG_DIR}/v10_{capture_id}_capture_record_result.json",
        "capture_stability_tolerance_um": 1.0,
        "camera_settings": {
            "exposure": exposure,
            "Illu_Coax": 0.9,
            "Illu_1": 0.9,
            "Illu_2": 0.9,
            "source": settings_source,
        },
    }
    before_fields = [
        (f"before_{field_name}", f"d_Before{variable_suffix}")
        for _stage, variable_suffix, field_name in QUERY_STAGES
    ]
    after_fields = [
        (f"after_{field_name}", f"d_After{variable_suffix}")
        for _stage, variable_suffix, field_name in QUERY_STAGES
    ]
    statements = common_sequence_start(sequence_name)
    statements.extend(stage_check_statements("L_Error_Fiducial"))
    statements.extend(
        display_status_literal(
            (
                f"V10 capture {capture_id}: exposure and lights are set "
                f"(from {settings_source}); "
                "taking the picture now. The Python review UI can request a retake "
                "after manual repositioning; this sequence then grabs a fresh CAM_12 image."
            ),
            "s_CaptureStatusText",
        )
    )
    statements.extend(setting_statements(position, label="L_StartCapture", capture_id=capture_id))
    statements.extend(query_stage_statements("Before"))
    statements.append(grab_statement())
    statements.extend(query_stage_statements("After"))
    statements.append(imaq_write_statement())
    statements.extend(json_builder_statements(payload, before_fields + after_fields, "s_PythonInputJson"))
    safe_capture_id = safe_id(capture_id)
    statements.append(write_file_statement(rf"D:\TestMasterData\Process\Python_Automation\python_env\log\v10_{safe_capture_id}_capture_input.json", "s_PythonInputJson", f"b_V10Capture{safe_capture_id}InputWritten"))
    statements.append(tmpython_statement("V10VisionReviewRecordStep"))
    statements.append(display_status_variable("s_PythonResultJson"))
    statements.append(write_file_statement(rf"D:\TestMasterData\Process\Python_Automation\python_env\log\v10_{safe_capture_id}_capture_result_from_yase.json", "s_PythonResultJson", f"b_V10Capture{safe_capture_id}ResultWritten"))
    statements.extend(parse_python_ok_or_error("L_Error_Python", parse_schema=True))
    statements.append(json_get("String", "action", "s_NextAction"))
    statements.append(ifstring_statement("s_NextAction", "=", "vision_review_retake_requested"))
    statements.append(goto_statement("L_StartCapture"))
    statements.extend(return_success_end(sequence_name))
    statements.extend(simple_error_label("L_Error_Fiducial", "31.0", "Stages are not fiducialed. Aborted before v10 capture review."))
    statements.extend(simple_error_label("L_Error_Python", "41.0", "Python capture/review returned ok=false or unsupported schema."))
    statements.extend(final_return_end())
    return sequence_document(sequence_name, statements, f"Capture CAM_12 and record reviewed v10 capture {capture_id}.")


def generate_offset_sequence(capture_id: str) -> str:
    sequence_name = offset_sequence_path(capture_id).stem
    payload = {
        "schema_version": SCHEMA_VERSION,
        "command": "next_offset_correction",
        "capture_id": capture_id,
        "memory_path": MEMORY_PATH,
        "standard_positions_path": STANDARD_POSITIONS_MACHINE_PATH,
        "standard_baseline_dir": STANDARD_BASELINE_MACHINE_DIR,
        "output_path": f"{LOG_DIR}/v10_{capture_id}_offset_result.json",
    }
    acceptance_payload = {
        "schema_version": SCHEMA_VERSION,
        "command": "accept_offset_correction",
        "capture_id": capture_id,
        "memory_path": MEMORY_PATH,
        "memory_output_path": MEMORY_PATH,
        "output_path": f"{LOG_DIR}/v10_{capture_id}_offset_acceptance_result.json",
    }
    numeric_fields = [
        (field_name, f"d_Current{variable_suffix}")
        for _stage, variable_suffix, field_name in QUERY_STAGES
    ]
    after_move_fields = [
        (field_name, f"d_AfterMove{variable_suffix}")
        for _stage, variable_suffix, field_name in QUERY_STAGES
    ]
    statements = common_sequence_start(sequence_name)
    statements.append(set_num("d_OffsetAccepted", "0.0"))
    statements.extend(stage_check_statements("L_Error_Fiducial"))
    statements.extend(query_stage_statements("Current"))
    statements.extend(json_builder_statements(payload, numeric_fields, "s_PythonInputJson"))
    safe_capture_id = safe_id(capture_id)
    statements.append(write_file_statement(rf"D:\TestMasterData\Process\Python_Automation\python_env\log\v10_{safe_capture_id}_offset_input.json", "s_PythonInputJson", f"b_V10Offset{safe_capture_id}InputWritten"))
    statements.append(tmpython_statement("V10VisionWorkflowStep"))
    statements.append(display_status_variable("s_PythonResultJson"))
    statements.append(write_file_statement(rf"D:\TestMasterData\Process\Python_Automation\python_env\log\v10_{safe_capture_id}_offset_result_from_yase.json", "s_PythonResultJson", f"b_V10Offset{safe_capture_id}ResultWritten"))
    statements.extend(parse_python_ok_or_error("L_Error_Python", parse_schema=True))
    statements.extend(parse_action_and_move_count())
    statements.append(ifstring_statement("s_NextAction", "=", "offset_correction_move"))
    statements.append(goto_statement("L_MaybeMove1"))
    statements.append(ifstring_statement("s_NextAction", "=", "no_offset_correction_required"))
    statements.append(goto_statement("L_SetOffsetAccepted"))
    statements.append(goto_statement("L_Error_Action"))
    for index in (1, 2, 3):
        statements.extend(offset_apply_block(index, done_label="L_AcceptCorrection"))
    statements.extend(query_stage_statements("AfterMove", label="L_AcceptCorrection"))
    statements.extend(json_builder_statements(acceptance_payload, after_move_fields, "s_PythonAcceptanceInputJson", label="L_BuildPythonAcceptanceInput"))
    statements.append(write_file_statement(rf"D:\TestMasterData\Process\Python_Automation\python_env\log\v10_{safe_capture_id}_offset_acceptance_input.json", "s_PythonAcceptanceInputJson", f"b_V10Offset{safe_capture_id}AcceptanceInputWritten"))
    statements.append(tmpython_statement("V10VisionWorkflowStep", input_var="s_PythonAcceptanceInputJson", label="L_CallPythonAcceptance"))
    statements.append(display_status_variable("s_PythonResultJson"))
    statements.append(write_file_statement(rf"D:\TestMasterData\Process\Python_Automation\python_env\log\v10_{safe_capture_id}_offset_acceptance_result_from_yase.json", "s_PythonResultJson", f"b_V10Offset{safe_capture_id}AcceptanceResultWritten"))
    statements.extend(parse_python_ok_or_error("L_Error_Acceptance", parse_schema=True))
    statements.append(goto_statement("L_SetOffsetAccepted"))
    statements.append(set_num("d_OffsetAccepted", "1.0", label="L_SetOffsetAccepted"))
    statements.extend(return_success_end(sequence_name))
    statements.extend(simple_error_label("L_Error_Fiducial", "31.0", "Stages are not fiducialed. Aborted before v10 offset correction."))
    statements.extend(simple_error_label("L_Error_Python", "41.0", "Python offset correction returned ok=false or unsupported schema. No move was applied."))
    statements.extend(simple_error_label("L_Error_Action", "42.0", "Python returned an unsupported v10 offset action. No move was applied."))
    statements.extend(simple_error_label("L_Error_Acceptance", "44.0", "Python did not accept the completed one-pass offset correction. Downstream workflow remains blocked."))
    statements.extend(final_return_end(extra_returns=[("OffsetAccepted", "DBL", "d_OffsetAccepted")]))
    return sequence_document(sequence_name, statements, f"Capture-derived one-pass v10 offset correction for {capture_id}.")


def generate_transition_sequence(transition_id: str, positions: list[dict[str, Any]]) -> str:
    sequence_name = transition_sequence_path(transition_id).stem
    transition = {
        "schema_version": SCHEMA_VERSION,
        "command": "next_transition_move",
        "transition_id": transition_id,
        "memory_path": MEMORY_PATH,
        "standard_positions_path": STANDARD_POSITIONS_MACHINE_PATH,
        "standard_baseline_dir": STANDARD_BASELINE_MACHINE_DIR,
        "output_path": f"{LOG_DIR}/v10_{transition_id}_transition_result.json",
        "move_tolerance_um": 1.0,
    }
    from_position_id, to_position_id = transition_id.split("_to_", 1)
    if to_position_id == "final":
        # X.5_to_final settles Y only, at the same physical position as X.5 -
        # camera settings are unchanged, there is no distinct "final" position.
        to_position_id = from_position_id
    to_position = next(position for position in positions if position["id"] == to_position_id)
    numeric_fields = [
        (field_name, f"d_Current{variable_suffix}")
        for _stage, variable_suffix, field_name in QUERY_STAGES
    ]
    statements = common_sequence_start(sequence_name)
    statements.extend(stage_check_statements("L_Error_Fiducial"))
    statements.extend(query_stage_statements("Current"))
    statements.extend(json_builder_statements(transition, numeric_fields, "s_PythonInputJson"))
    safe_transition_id = safe_id(transition_id)
    statements.append(write_file_statement(rf"D:\TestMasterData\Process\Python_Automation\python_env\log\v10_{safe_transition_id}_transition_input.json", "s_PythonInputJson", f"b_V10Transition{safe_transition_id}InputWritten"))
    statements.append(tmpython_statement("V10VisionWorkflowStep"))
    statements.append(display_status_variable("s_PythonResultJson"))
    statements.append(write_file_statement(rf"D:\TestMasterData\Process\Python_Automation\python_env\log\v10_{safe_transition_id}_transition_result_from_yase.json", "s_PythonResultJson", f"b_V10Transition{safe_transition_id}ResultWritten"))
    statements.extend(parse_python_ok_or_error("L_Error_Python", parse_schema=True))
    statements.append(json_get("String", "action", "s_NextAction"))
    statements.append(ifstring_statement("s_NextAction", "=", "transition_move"))
    statements.append(goto_statement("L_ParseMove"))
    statements.append(ifstring_statement("s_NextAction", "=", "transition_complete"))
    statements.append(goto_statement("L_SetSettings"))
    statements.append(goto_statement("L_Error_Action"))
    statements.extend(
        parse_one_move_block(
            "L_ParseMove",
            1,
            "SUB_V10ApplyApproachMove_Guarded",
            "process\\SUB_v10_vision_workflow",
        )
    )
    statements.append(goto_statement("L_Start"))
    statements.extend(setting_statements(to_position, label="L_SetSettings"))
    statements.extend(return_success_end(sequence_name))
    statements.extend(simple_error_label("L_Error_Fiducial", "31.0", "Stages are not fiducialed. Aborted before v10 transition."))
    statements.extend(simple_error_label("L_Error_Python", "41.0", "Python transition planner returned ok=false or unsupported schema."))
    statements.extend(simple_error_label("L_Error_Action", "42.0", "Python returned an unsupported v10 transition action."))
    statements.extend(final_return_end())
    return sequence_document(sequence_name, statements, f"Rebased v10 transition {transition_id}.")


def generate_final_verification_sequence() -> str:
    sequence_name = final_verification_sequence_path().stem
    payload = {
        "schema_version": SCHEMA_VERSION,
        "command": "verify_final_geometry",
        "memory_path": MEMORY_PATH,
        "standard_positions_path": STANDARD_POSITIONS_MACHINE_PATH,
        "standard_baseline_dir": STANDARD_BASELINE_MACHINE_DIR,
        "output_path": f"{LOG_DIR}/v10_final_geometry_verification.json",
        "final_tolerance_um": 1.0,
        "spacing_tolerance_um": 1.0,
    }
    statements = common_sequence_start(sequence_name)
    statements.extend(json_builder_statements(payload, [], "s_PythonInputJson"))
    statements.append(tmpython_statement("V10VisionWorkflowStep"))
    statements.append(display_status_variable("s_PythonResultJson"))
    statements.extend(parse_python_ok_or_error("L_Error_Python", parse_schema=True))
    statements.append(json_get("String", "action", "s_NextAction"))
    statements.append(ifstring_statement("s_NextAction", "=", "final_geometry_verified"))
    statements.append(goto_statement("L_Success"))
    statements.append(goto_statement("L_Error_Tolerance"))
    statements.extend(return_success_end(sequence_name, success_text="V10 final 289/989/700 geometry verified."))
    statements.extend(
        simple_error_label(
            "L_Error_Python",
            "41.0",
            "Python final geometry verification failed or returned an unsupported schema.",
        )
    )
    statements.extend(
        simple_error_label(
            "L_Error_Tolerance",
            "44.0",
            "Final reviewed centers or 700 um spacing are outside tolerance. No move was requested.",
        )
    )
    statements.extend(final_return_end())
    return sequence_document(
        sequence_name,
        statements,
        "Read-only verification of ball centers (289,0,0), (989,0,0), and 700 um center spacing.",
    )


def daily_calibration_workflow_path() -> Path:
    return WORKFLOW_DIR / "SUB_V10EntryDailyCalibration_Guarded.xseq"


def ball_workflow_path(ball: str) -> Path:
    return WORKFLOW_DIR / f"SUB_V10Entry{BALL_WORKFLOW_LABEL[ball]}Workflow_Guarded.xseq"


def generate_daily_calibration_workflow() -> str:
    """Once-per-day subprocess: (re)initialize v10 memory, then TRANSITION_LOGIC.md's
    Step 1/Step 3 arm calibration for both towers.

    Deliberately does NOT drive either tower to the 1.1/3.1 pickup position
    itself. The whole point of calibration is to measure how far today's real,
    manually-engaged vacuum position has drifted from the stored default - an
    automatic MoveStage to that same stored default before measuring would
    make the reading trivially ~0 every time and defeat the calibration
    entirely. The operator must manually jog/position each tower and physically
    engage the vacuum on its ball BEFORE running this sequence (optionally
    using SUB_V10MoveToPosition_1.0/1.1/3.0/3.1_...xseq individually for a rough
    approach, then fine-adjusting by hand - never as an automatic step in a
    guarded sequence, which cannot pause mid-sequence for manual jogging: a
    modal popup would block the manual controls it's asking the operator to
    use, and a non-blocking status line does not pause execution at all).
    SUB_V10ArmCalibration_tower_{1,2}_ReadOnly.xseq itself never moves anything
    either - it only grabs a picture and queries the current, already
    manually-achieved position.

    Run this exactly once at the start of each day's session, before either
    SUB_V10EntryBall1Workflow_Guarded.xseq or SUB_V10EntryBall2Workflow_Guarded.xseq, with
    both towers' vacuums already manually engaged. Memory init clears all
    capture/offset-acceptance/transition history, so rerunning this mid-day would
    discard progress already made on either ball. If a single tower's
    calibration needs refreshing later the same day (for example after a
    dropped ball), manually re-position and re-engage that tower, then rerun
    only SUB_V10ArmCalibration_tower_1/2_ReadOnly.xseq directly instead of this
    whole sequence - that updates just the offset without touching the rest
    of memory, and without requiring the other tower to also be re-engaged.
    """

    sequence_name = "SUB_V10EntryDailyCalibration_Guarded"
    calls = [
        ("SUB_V10SequenceMemoryInit_ReadOnly", "process\\SUB_v10_vision_workflow"),
        (arm_calibration_sequence_path("tower_1").stem, "process\\SUB_v10_vision_workflow"),
        (arm_calibration_sequence_path("tower_2").stem, "process\\SUB_v10_vision_workflow"),
    ]
    statements = common_sequence_start(sequence_name)
    for call_name, library in calls:
        statements.append(subsequence_call(call_name, library))
        statements.append(ifnum_statement("d_ErrorType", "<>", "0.0"))
        statements.append(goto_statement("L_End"))
    statements.extend(
        success_and_error_end(
            sequence_name,
            success_text=(
                "SUB_V10EntryDailyCalibration_Guarded complete for today. Run "
                "SUB_V10EntryBall1Workflow_Guarded and SUB_V10EntryBall2Workflow_Guarded next, "
                "in either order; do not rerun this subsequence again today."
            ),
        )
    )
    return sequence_document(
        sequence_name,
        statements,
        (
            "Once-per-day v10 memory init plus tower_1/tower_2 arm calibration "
            "(TRANSITION_LOGIC.md Step 1/Step 3). Run only after manually "
            "positioning and engaging both towers' vacuums - this sequence "
            "never moves either tower itself."
        ),
    )


def saved_entry_reference_sequence_path(tower: str) -> Path:
    return WORKFLOW_DIR / f"SUB_V10SavedEntryReferenceMove_{tower}_Guarded.xseq"


def generate_saved_entry_reference_sequence(tower: str) -> str:
    """Move from today's recorded pickup pose to the migration-back saved first
    capture pose, while leaving camera/zoom calibration out of the tower math."""

    position_id = "2.1" if tower == "tower_1" else "4.1"
    capture_id = "2.1.1" if tower == "tower_1" else "4.1.1"
    sequence_name = saved_entry_reference_sequence_path(tower).stem
    payload = {
        "schema_version": SCHEMA_VERSION,
        "command": "next_saved_entry_reference_move",
        "tower": tower,
        "memory_path": MEMORY_PATH,
        "memory_output_path": MEMORY_PATH,
        "standard_positions_path": STANDARD_POSITIONS_MACHINE_PATH,
        "saved_position_references_path": SAVED_POSITION_REFERENCES_MACHINE_PATH,
        "output_path": f"{LOG_DIR}/v10_saved_entry_reference_{tower}_result.json",
        "move_tolerance_um": 1.0,
    }
    numeric_fields = [
        (field_name, f"d_Current{variable_suffix}")
        for _stage, variable_suffix, field_name in QUERY_STAGES
    ]

    statements = common_sequence_start(sequence_name)
    statements.extend(stage_check_statements("L_Error_Fiducial"))
    statements.extend(query_stage_statements("Current"))
    statements.extend(json_builder_statements(payload, numeric_fields, "s_PythonInputJson"))
    statements.append(
        write_file_statement(
            rf"D:\TestMasterData\Process\Python_Automation\python_env\log\v10_saved_entry_reference_{tower}_input.json",
            "s_PythonInputJson",
            f"b_V10SavedEntryReference{tower}InputWritten",
        )
    )
    statements.append(tmpython_statement("V10VisionWorkflowStep"))
    statements.append(display_status_variable("s_PythonResultJson"))
    statements.extend(parse_python_ok_or_error("L_Error_Python", parse_schema=True))
    statements.extend(parse_action_and_move_count())
    statements.append(ifstring_statement("s_NextAction", "=", "saved_entry_reference_move"))
    statements.append(goto_statement("L_MaybeMove1"))
    statements.append(ifstring_statement("s_NextAction", "=", "saved_entry_reference_move_complete"))
    statements.append(goto_statement("L_Success"))
    statements.append(goto_statement("L_Error_Action"))
    for index in range(1, 9):
        next_label = f"L_MaybeMove{index + 1}" if index < 8 else "L_Success"
        statements.append(ifnum_statement("d_MoveCount", ">=", f"{index}.0", label=f"L_MaybeMove{index}"))
        statements.append(goto_statement(f"L_ParseMove{index}"))
        statements.append(goto_statement("L_Success"))
        statements.extend(
            parse_one_move_block(
                f"L_ParseMove{index}",
                index,
                "SUB_V10ApplyApproachMove_Guarded",
                "process\\SUB_v10_vision_workflow",
            )
        )
        statements.append(goto_statement(next_label))
    statements.extend(
        return_success_end(
            sequence_name,
            success_text=(
                f"SUB_V10SavedEntryReferenceMove_{tower}_Guarded complete. "
                f"{tower} and camera/zoom are ready for capture {capture_id} at position {position_id}."
            ),
        )
    )
    statements.extend(simple_error_label("L_Error_Fiducial", "31.0", "Stages are not fiducialed. Aborted before V10 saved entry reference move."))
    statements.extend(simple_error_label("L_Error_Python", "41.0", "Python saved-entry reference move returned ok=false or unsupported schema."))
    statements.extend(simple_error_label("L_Error_Action", "42.0", "Python returned an unsupported saved-entry reference action."))
    statements.extend(final_return_end())
    return sequence_document(
        sequence_name,
        statements,
        (
            f"V10 first post-pickup move for {tower}: camera/zoom use standard {position_id}, "
            f"tower target uses migration-back saved delta to {capture_id}."
        ),
    )


def generate_calibration_gate_statements(tower: str) -> list[str]:
    """Fail closed unless today's arm calibration for this tower is already
    recorded (see require_fresh_arm_calibration in v10_offset_workflow.py).
    Calibration itself lives in the separate once-per-day
    SUB_V10EntryDailyCalibration_Guarded.xseq subprocess, not inside every ball run."""

    payload = {
        "schema_version": SCHEMA_VERSION,
        "command": "require_fresh_arm_calibration",
        "tower": tower,
        "memory_path": MEMORY_PATH,
    }
    statements = json_builder_statements(payload, [], "s_PythonInputJson")
    statements.append(
        write_file_statement(
            rf"D:\TestMasterData\Process\Python_Automation\python_env\log\v10_{safe_id(tower)}_calibration_gate_input.json",
            "s_PythonInputJson",
            f"b_V10CalibrationGate{safe_id(tower)}InputWritten",
        )
    )
    statements.append(tmpython_statement("V10VisionWorkflowStep"))
    statements.append(display_status_variable("s_PythonResultJson"))
    statements.extend(parse_python_ok_or_error("L_Error_Calibration", parse_schema=True))
    return statements


def generate_ball_workflow(ball: str, positions: list[dict[str, Any]]) -> str:
    """Independent guarded workflow for one ball's chip-placement chain.

    Ball 1 and ball 2 are picked up by different towers (tower_1/tower_2) and
    placed through mirrored but independent position/capture/transition chains
    (2.x for ball 1, 4.x for ball 2), so either can be run on its own, in
    either order, once SUB_V10EntryDailyCalibration_Guarded.xseq has recorded that
    tower's calibration for today.

    Stops at the X.5.1 fine one-pass offset correction - deliberately short of the final Y
    descent (X.5_to_final), which settles the ball from ~100 um above its
    resting height down to 0. That last step is not called from here: it
    moves via SUB_V10EntryFinalPlacement_Guarded.xseq once both balls have reached
    this point, so neither ball is ever seated at its exact final height
    while the other ball's workflow might still be doing gross motion nearby.
    """

    tower = BALL_WORKFLOW_TOWER[ball]
    label = BALL_WORKFLOW_LABEL[ball]
    prefix = BALL_WORKFLOW_CHAIN_PREFIX[ball]
    sequence_name = f"SUB_V10Entry{label}Workflow_Guarded"
    calls = [
        (saved_entry_reference_sequence_path(tower).stem, "process\\SUB_v10_vision_workflow"),
        (capture_sequence_path(f"{prefix}.1.1").stem, "process\\SUB_v10_vision_workflow"),
        (offset_sequence_path(f"{prefix}.1.1").stem, "process\\SUB_v10_vision_workflow"),
        (transition_sequence_path(f"{prefix}.1_to_{prefix}.2").stem, "process\\SUB_v10_vision_workflow"),
        (capture_sequence_path(f"{prefix}.2.1").stem, "process\\SUB_v10_vision_workflow"),
        (capture_sequence_path(f"{prefix}.2.2").stem, "process\\SUB_v10_vision_workflow"),
        (transition_sequence_path(f"{prefix}.2_to_{prefix}.3").stem, "process\\SUB_v10_vision_workflow"),
        (capture_sequence_path(f"{prefix}.3.1").stem, "process\\SUB_v10_vision_workflow"),
        (transition_sequence_path(f"{prefix}.3_to_{prefix}.4").stem, "process\\SUB_v10_vision_workflow"),
        (capture_sequence_path(f"{prefix}.4.1").stem, "process\\SUB_v10_vision_workflow"),
        (transition_sequence_path(f"{prefix}.4_to_{prefix}.5").stem, "process\\SUB_v10_vision_workflow"),
        (capture_sequence_path(f"{prefix}.5.1").stem, "process\\SUB_v10_vision_workflow"),
        (offset_sequence_path(f"{prefix}.5.1").stem, "process\\SUB_v10_vision_workflow"),
    ]
    statements = common_sequence_start(sequence_name)
    statements.extend(generate_calibration_gate_statements(tower))
    for call_name, library in calls:
        statements.append(subsequence_call(call_name, library))
        statements.append(ifnum_statement("d_ErrorType", "<>", "0.0"))
        statements.append(goto_statement("L_End"))
    statements.extend(
        return_success_end(
            sequence_name,
            success_text=(
                f"{sequence_name} complete ({ball} holding ~100 um above final height). "
                "Run SUB_V10EntryFinalPlacement_Guarded.xseq once both ball workflows have "
                "reached this point."
            ),
        )
    )
    statements.extend(
        simple_error_label(
            "L_Error_Calibration",
            "38.0",
            (
                f"{tower} arm calibration is missing or was not recorded today. "
                "Run SUB_V10EntryDailyCalibration_Guarded.xseq once before either ball "
                "workflow, then retry."
            ),
        )
    )
    statements.extend(final_return_end())
    return sequence_document(
        sequence_name,
        statements,
        (
            f"V10 guarded {ball} workflow ({prefix}.x chain up to fine one-pass correction, "
            f"not the final descent). Requires "
            f"SUB_V10EntryDailyCalibration_Guarded.xseq to have already recorded today's "
            f"{tower} arm calibration."
        ),
    )


def final_placement_workflow_path() -> Path:
    return WORKFLOW_DIR / "SUB_V10EntryFinalPlacement_Guarded.xseq"


def generate_final_placement_workflow() -> str:
    """The last motion step for both balls: settle each one from its X.5.1
    holding height (~100 um above final) down to its exact final Y, via the
    existing X.5_to_final transitions - now called from here instead of from
    each ball's own workflow, so neither ball is ever seated at its exact
    final height while the other ball's workflow might still be doing gross
    motion nearby. Run once both SUB_V10EntryBall1Workflow_Guarded.xseq and
    SUB_V10EntryBall2Workflow_Guarded.xseq have completed, in either order. Run
    SUB_V10EntryFinalVerification_ReadOnly.xseq afterward to confirm the result."""

    sequence_name = "SUB_V10EntryFinalPlacement_Guarded"
    calls = [
        (transition_sequence_path("2.5_to_final").stem, "process\\SUB_v10_vision_workflow"),
        (transition_sequence_path("4.5_to_final").stem, "process\\SUB_v10_vision_workflow"),
    ]
    statements = common_sequence_start(sequence_name)
    for call_name, library in calls:
        statements.append(subsequence_call(call_name, library))
        statements.append(ifnum_statement("d_ErrorType", "<>", "0.0"))
        statements.append(goto_statement("L_End"))
    statements.extend(
        return_success_end(
            sequence_name,
            success_text=(
                "SUB_V10EntryFinalPlacement_Guarded complete - both balls settled to final "
                "height. Run SUB_V10EntryFinalVerification_ReadOnly.xseq to confirm."
            ),
        )
    )
    statements.extend(final_return_end())
    return sequence_document(
        sequence_name,
        statements,
        (
            "Final Y descent for both balls together (2.5_to_final then 4.5_to_final). "
            "Requires both SUB_V10EntryBall1Workflow_Guarded.xseq and "
            "SUB_V10EntryBall2Workflow_Guarded.xseq to have already reached their X.5.1 "
            "one-pass correction."
        ),
    )


def common_sequence_start(sequence_name: str) -> list[str]:
    return [
        statement("****", "XSEQFlowControl", label="L_Start", params=[param("Comment", "String", "Input", string="")]),
        statement("SetString", "Standard", params=[
            param("String 1", "String", "Input", string=sequence_name),
            param("String 2", "String", "Input", string=""),
            param("String out", "String", "Output", variable="s_SequenceName"),
        ]),
        display_status_variable("s_SequenceName"),
        statement("set", "Standard", params=[
            param("Value", "DBL", "Input", string="0.0", numeric="0.0"),
            param("Number out", "DBL", "Output", variable="d_ErrorType"),
        ]),
        statement("SetString", "Standard", params=[
            param("String 1", "String", "Input", string=""),
            param("String 2", "String", "Input", string=""),
            param("String out", "String", "Output", variable="s_ErrorMessage"),
        ]),
    ]


def stage_check_statements(error_label: str) -> list[str]:
    return [
        statement("StageCheckAllFiducialed", "Stage", params=[param("Fiducialed?", "Boolean", "Output", variable="b_StagesFiducialed")]),
        ifnum_statement("b_StagesFiducialed", "=", "0.0"),
        goto_statement(error_label),
    ]


def get_standard_position_velocities() -> list[str]:
    return [
        get_num_var("VelocityCameraMedium", "d_Vel_Camera_Medium"),
        velocity_positive_check("d_Vel_Camera_Medium"),
        get_num_var("VelocityAlignMedium", "d_Vel_Align_Medium"),
        velocity_positive_check("d_Vel_Align_Medium"),
        get_num_var("VelocityZoom", "d_Vel_Zoom"),
        velocity_positive_check("d_Vel_Zoom"),
    ]


def get_apply_approach_velocities() -> list[str]:
    return get_standard_position_velocities()


def get_apply_offset_velocities() -> list[str]:
    return [
        get_num_var("VelocityAlignXSlow", "d_Vel_Align_XSlow"),
        velocity_positive_check("d_Vel_Align_XSlow"),
        get_num_var("VelocityAlignSlow", "d_Vel_Align_Slow"),
        velocity_positive_check("d_Vel_Align_Slow"),
    ]


def get_num_var(name: str, variable: str) -> str:
    return statement(
        "GetNumVar",
        "VariableIO",
        params=[
            param("from", "Enum Word", "Input", string="System"),
            param("Path", "String", "Input", string=""),
            param("Section", "String", "Input", string="MainVelocity"),
            param("Name", "String", "Input", string=name),
            param("VarValueOut", "DBL", "Output", variable=variable),
        ],
    )


def velocity_positive_check(variable: str) -> str:
    return "\n".join([ifnum_statement(variable, "<=", "0.0"), goto_statement("L_Error_Velocity")])


def select_approach_velocity_statements() -> list[str]:
    statements = [set_num("d_MoveVelocity", "0.0")]
    for stage in ("Camera_X", "Camera_Y", "Camera_Z"):
        statements.extend(select_velocity_for_stage(stage, "d_Vel_Camera_Medium"))
    for stage in ("Align_X1", "Align_Y1", "Align_Z1", "Align_X2", "Align_Y2", "Align_Z2"):
        statements.extend(select_velocity_for_stage(stage, "d_Vel_Align_Medium"))
    statements.extend(select_velocity_for_stage("Zoom", "d_Vel_Zoom"))
    statements.append(ifnum_statement("d_MoveVelocity", "<=", "0.0"))
    statements.append(goto_statement("L_Error_Velocity"))
    return statements


def select_offset_velocity_statements() -> list[str]:
    statements = [set_num("d_MoveVelocity", "0.0")]
    for stage in ("Align_X1", "Align_X2"):
        statements.extend(select_velocity_for_stage(stage, "d_Vel_Align_XSlow"))
    for stage in ("Align_Y1", "Align_Z1", "Align_Y2", "Align_Z2"):
        statements.extend(select_velocity_for_stage(stage, "d_Vel_Align_Slow"))
    statements.append(ifnum_statement("d_MoveVelocity", "<=", "0.0"))
    statements.append(goto_statement("L_Error_Velocity"))
    return statements


def select_velocity_for_stage(stage: str, velocity_var: str) -> list[str]:
    return [ifstring_statement("s_MoveStage", "=", stage), set_num("d_MoveVelocity", variable=velocity_var)]


def declare_move_params(default_max: str | None) -> list[str]:
    params = [
        declare_str("Stage", "s_MoveStage"),
        declare_num("TargetUm", "d_TargetUm", "0.0"),
        declare_str("ConfirmText", "s_ConfirmText", "Confirm v10 move."),
    ]
    if default_max is not None:
        params.insert(2, declare_num("MaxOffsetCorrectionUm", "d_MaxOffsetCorrectionUm", default_max))
    return params


def validate_stage_statements(allowed: list[str]) -> list[str]:
    statements = [set_num("b_StageAllowed", "0.0")]
    for stage in allowed:
        statements.append(ifstring_statement("s_MoveStage", "=", stage))
        statements.append(set_num("b_StageAllowed", "1.0"))
    statements.append(ifnum_statement("b_StageAllowed", "=", "0.0"))
    statements.append(goto_statement("L_Error_Stage"))
    return statements


def validate_delta_statements(*, enforce_max: bool) -> list[str]:
    statements = [
        statement("QueryStage", "Stage", label="L_ValidateDelta", params=[
            param("Stage", "String", "Input", variable="s_MoveStage"),
            param("Query", "Enum Word", "Input", string="Absolute"),
            param("Position [um]", "DBL", "Output", variable="d_CurrentUm"),
            param("Message", "String", "Output", variable="s_QueryStageMessage"),
        ]),
        statement("calc", "Standard", params=[
            param("Number 1 in", "DBL", "Input", variable="d_TargetUm"),
            param("Operation", "Enum Word", "Input", string="--"),
            param("Number 2 in", "DBL", "Input", variable="d_CurrentUm"),
            param("Number out", "DBL", "Output", variable="d_DeltaUm"),
        ]),
        statement("Math_Absolute", "product_modules\\Functions\\Math\\", params=[
            param("InputValue", "DBL", "Input", variable="d_DeltaUm"),
            param("AbsoluteValue", "DBL", "Output", variable="d_DeltaAbsUm"),
        ]),
    ]
    if enforce_max:
        statements.extend([
            statement("InRange", "Standard", params=[
                param("Value", "DBL", "Input", variable="d_DeltaAbsUm"),
                param("Min", "DBL", "Input", string="0.0", numeric="0.0"),
                param("Max", "DBL", "Input", variable="d_MaxOffsetCorrectionUm"),
                param("In range?", "Boolean", "Output", variable="b_DeltaInRange"),
            ]),
            ifnum_statement("b_DeltaInRange", "=", "0.0"),
            goto_statement("L_Error_Delta"),
        ])
    return statements


def validate_move_duration_statements(
    *,
    delta_abs_variable: str = "d_DeltaAbsUm",
    velocity_variable: str = "d_MoveVelocity",
) -> list[str]:
    max_seconds = float_string(MAX_PREDICTED_MOVE_SECONDS)
    return [
        statement(
            "calc",
            "Standard",
            params=[
                param("Number 1 in", "DBL", "Input", variable=delta_abs_variable),
                param("Operation", "Enum Word", "Input", string="/"),
                param("Number 2 in", "DBL", "Input", variable=velocity_variable),
                param("Number out", "DBL", "Output", variable="d_PredictedMoveSeconds"),
            ],
        ),
        statement(
            "InRange",
            "Standard",
            params=[
                param("Value", "DBL", "Input", variable="d_PredictedMoveSeconds"),
                param("Min", "DBL", "Input", string="0.0", numeric="0.0"),
                param("Max", "DBL", "Input", string=max_seconds, numeric=max_seconds),
                param("In range?", "Boolean", "Output", variable="b_MoveDurationInRange"),
            ],
        ),
        ifnum_statement("b_MoveDurationInRange", "=", "0.0"),
        goto_statement("L_Error_Duration"),
    ]


def move_popup_statements() -> list[str]:
    return [
        set_string("s_ConfirmText", " | Stage to move: ", "s_MovePopupText1"),
        set_string("s_MovePopupText1", variable_2="s_MoveStage", out="s_MovePopupText2"),
        set_string("s_MovePopupText2", " | Absolute target [um]: ", "s_MovePopupText3"),
        set_str_num("s_MovePopupText3", "d_TargetUm", "s_MovePopupText4", precision="3"),
        set_string("s_MovePopupText4", " | Current [um]: ", "s_MovePopupText5"),
        set_str_num("s_MovePopupText5", "d_CurrentUm", "s_MovePopupText6", precision="3"),
        set_string("s_MovePopupText6", " | Delta [um]: ", "s_MovePopupText7"),
        set_str_num("s_MovePopupText7", "d_DeltaUm", "s_MovePopupText8", precision="3"),
        set_string(
            "s_MovePopupText8",
            " | Predicted constant-speed time [s]: ",
            "s_MovePopupText9",
        ),
        set_str_num(
            "s_MovePopupText9",
            "d_PredictedMoveSeconds",
            "s_MovePopupText",
            precision="3",
        ),
    ]


def query_stage_statements(variable_prefix: str, *, label: str | None = None) -> list[str]:
    statements = []
    for index, (stage, variable_suffix, _field) in enumerate(QUERY_STAGES):
        statements.append(
            statement(
                "QueryStage",
                "Stage",
                label=(label or "") if index == 0 else "",
                params=[
                    param("Stage", "String", "Input", string=stage),
                    param("Query", "Enum Word", "Input", string="Absolute"),
                    param("Position [um]", "DBL", "Output", variable=f"d_{variable_prefix}{variable_suffix}"),
                    param("Message", "String", "Output", variable="s_QueryStageMessage"),
                ],
            )
        )
    return statements


def json_builder_statements(
    payload: dict[str, Any],
    numeric_fields: list[tuple[str, str]],
    output_var: str,
    *,
    label: str = "L_BuildPythonInput",
) -> list[str]:
    statements = []
    if not numeric_fields:
        statements.append(
            statement(
                "SetString",
                "Standard",
                params=[
                    param("String 1", "String", "Input", string=json.dumps(payload, separators=(",", ":"))),
                    param("String 2", "String", "Input", string=""),
                    param("String out", "String", "Output", variable=output_var),
                ],
            )
        )
        return statements
    prefix = json.dumps(payload, separators=(",", ":"))[:-1] + f',"{numeric_fields[0][0]}":'
    statements.append(
        statement(
            "SetString",
            "Standard",
            label=label,
            params=[
                param("String 1", "String", "Input", string=prefix),
                param("String 2", "String", "Input", string=""),
                param("String out", "String", "Output", variable="s_Json00"),
            ],
        )
    )
    previous = "s_Json00"
    counter = 1
    for index, (field_name, variable_name) in enumerate(numeric_fields, start=1):
        after_number = f"s_Json{counter:02d}"
        statements.append(set_str_num(previous, variable_name, after_number, precision="6"))
        previous = after_number
        counter += 1
        if index < len(numeric_fields):
            after_key = f"s_Json{counter:02d}"
            next_field = numeric_fields[index][0]
            statements.append(set_string(previous, f',"{next_field}":', after_key))
            previous = after_key
            counter += 1
    statements.append(set_string(previous, "}", output_var))
    return statements


def parse_python_ok_or_error(error_label: str, *, parse_schema: bool) -> list[str]:
    statements = [
        json_get("Boolean", "ok", "b_PythonOk"),
        ifnum_statement("b_PythonOk", "=", "0.0"),
        goto_statement(error_label),
    ]
    if parse_schema:
        statements.extend([
            json_get("Numeric", "schema_version", "d_SchemaVersion"),
            ifnum_statement("d_SchemaVersion", "<>", f"{SCHEMA_VERSION}.0"),
            goto_statement(error_label),
        ])
    return statements


def parse_action_and_move_count() -> list[str]:
    return [json_get("String", "action", "s_NextAction"), json_get("Numeric", "move_count", "d_MoveCount")]


def offset_apply_block(index: int, *, done_label: str) -> list[str]:
    label = f"L_MaybeMove{index}"
    next_label = f"L_MaybeMove{index + 1}" if index < 3 else done_label
    statements = [
        ifnum_statement("d_MoveCount", ">=", f"{index}.0", label=label),
        goto_statement(f"L_ParseMove{index}"),
        goto_statement(done_label),
    ]
    statements.extend(
        parse_one_move_block(
            f"L_ParseMove{index}",
            index,
            "SUB_V10ApplyOffsetCorrectionMove_Guarded",
            "process\\SUB_v10_vision_workflow",
            max_offset_correction_um="350.0",
        )
    )
    statements.append(goto_statement(next_label))
    return statements


def parse_one_move_block(
    label: str,
    index: int,
    sequence_name: str,
    library: str,
    *,
    max_offset_correction_um: str | None = None,
) -> list[str]:
    suffix = str(index)
    call_params = [
        param("Stage", "String", "Input", variable=f"s_MoveStage{suffix}"),
        param("TargetUm", "DBL", "Input", variable=f"d_Target{suffix}Um"),
        param("ConfirmText", "String", "Input", variable=f"s_ConfirmText{suffix}"),
        param("ErrorType", "DBL", "Output", variable="d_ErrorType"),
        param("ErrorMessage", "String", "Output", variable="s_ErrorMessage"),
    ]
    if max_offset_correction_um is not None:
        call_params.insert(
            2,
            param(
                "MaxOffsetCorrectionUm",
                "DBL",
                "Input",
                string=max_offset_correction_um,
                numeric=max_offset_correction_um,
            ),
        )
    return [
        json_get("String", f"stage{suffix}", f"s_MoveStage{suffix}", label=label),
        json_get("Numeric", f"target{suffix}_um", f"d_Target{suffix}Um"),
        json_get("String", f"confirm_text{suffix}", f"s_ConfirmText{suffix}"),
        statement(
            f"SEQ::{sequence_name}",
            library,
            params=call_params,
        ),
        ifnum_statement("d_ErrorType", "<>", "0.0"),
        goto_statement("L_End"),
    ]


def setting_statements(
    position: dict[str, Any],
    *,
    label: str | None = None,
    capture_id: str | None = None,
) -> list[str]:
    statements = []
    for index, (line, value) in enumerate(position_analogs(position, capture_id=capture_id)):
        statements.append(set_analog_statement(line, value, label=label if index == 0 else ""))
    return statements


def success_and_error_end(
    sequence_name: str,
    *,
    success_text: str,
    include_delta_error: bool = False,
) -> list[str]:
    errors = [
        *simple_error_label("L_Error_Fiducial", "31.0", "Stages are not fiducialed. Aborted before v10 motion."),
        *simple_error_label("L_Error_Stage", "32.0", "Parsed stage is not allowed for this v10 move sequence."),
        *simple_error_label("L_Error_Velocity", "34.0", "A required MainVelocity value is missing or not greater than zero."),
        *simple_error_label("L_Error_Timeout", "36.0", "Axis wait timed out. Confirm physical motion has stopped before continuing."),
        *simple_error_label(
            "L_Error_Duration",
            "37.0",
            (
                f"Predicted constant-speed move time exceeds "
                f"{MAX_PREDICTED_MOVE_SECONDS:.0f} s for the "
                f"{AXIS_WAIT_TIMEOUT_SECONDS:.0f} s wait timeout. No new move was issued. "
                "Confirm the correct reviewed velocity or split the move before continuing."
            ),
        ),
        *final_return_end(),
    ]
    if include_delta_error:
        errors[4:4] = simple_error_label(
            "L_Error_Delta",
            "33.0",
            "Offset correction exceeds the guarded 350 um one-pass correction bound.",
        )
    return return_success_end(sequence_name, success_text=success_text) + errors


def return_success_end(sequence_name: str, *, success_text: str | None = None) -> list[str]:
    return [
        statement("SetString", "Standard", label="L_Success", params=[
            param("String 1", "String", "Input", string=success_text or f"{sequence_name} complete."),
            param("String 2", "String", "Input", string=""),
            param("String out", "String", "Output", variable="s_ErrorMessage"),
        ]),
        goto_statement("L_End"),
    ]


def final_return_end(extra_returns: list[tuple[str, str, str]] | None = None) -> list[str]:
    statements = [
        display_status_variable("s_ErrorMessage", label="L_End"),
        statement("ReturnNumParam", "XSEQDefinition", params=[
            param("Name", "String", "Input", string="ErrorType"),
            param("Value", "DBL", "Input", variable="d_ErrorType"),
        ]),
        statement("ReturnStrParam", "XSEQDefinition", params=[
            param("Name", "String", "Input", string="ErrorMessage"),
            param("Value", "String", "Input", variable="s_ErrorMessage"),
        ]),
    ]
    for name, type_name, variable in extra_returns or []:
        statement_name = "ReturnStrParam" if type_name == "String" else "ReturnNumParam"
        statements.append(
            statement(
                statement_name,
                "XSEQDefinition",
                params=[
                    param("Name", "String", "Input", string=name),
                    param("Value", type_name, "Input", variable=variable),
                ],
            )
        )
    statements.append(statement("EndSeq", "XSEQFlowControl"))
    return statements


def error_and_end_statements(error_type: str, message: str) -> list[str]:
    return simple_error_label("L_Error_NoTargets", error_type, message) + final_return_end()


def simple_error_label(label: str, error_type: str, message: str) -> list[str]:
    return [
        set_num("d_ErrorType", error_type, label=label),
        statement("SetString", "Standard", params=[
            param("String 1", "String", "Input", string=message),
            param("String 2", "String", "Input", string=""),
            param("String out", "String", "Output", variable="s_ErrorMessage"),
        ]),
        goto_statement("L_End"),
    ]


def position_moves(position: dict[str, Any], clearance_y_by_tower: dict[str, float]) -> list[tuple[str, str]]:
    machine = position.get("machine_positions_um") or {}
    raises: list[tuple[str, str]] = []
    camera_moves: list[tuple[str, str]] = []
    lateral_moves: list[tuple[str, str]] = []
    lowers: list[tuple[str, str]] = []

    tower_targets = []
    for tower, stage_map in (
        ("tower_1", {"x": "Align_X1", "y": "Align_Y1", "z": "Align_Z1"}),
        ("tower_2", {"x": "Align_X2", "y": "Align_Y2", "z": "Align_Z2"}),
    ):
        values = machine.get(tower) or {}
        target_x = values.get("x")
        target_y = values.get("y")
        target_z = values.get("z")
        has_lateral_target = target_x is not None or target_z is not None
        if has_lateral_target and target_y is None:
            raise ValueError(
                f"position {position.get('id')} has a lateral target for {tower} "
                "without a machine Y clearance target"
            )
        clearance = None
        if has_lateral_target:
            clearance = max(float(clearance_y_by_tower[tower]), float(target_y))
            raises.append((stage_map["y"], float_string(clearance)))
        tower_targets.append(
            (stage_map, target_x, target_y, target_z, has_lateral_target, clearance)
        )

    camera = machine.get("camera") or {}
    for axis, stage in (("x", "Camera_X"), ("z", "Camera_Z"), ("y", "Camera_Y")):
        if camera.get(axis) is not None:
            camera_moves.append((stage, float_string(camera[axis])))
    zoom = setting_value(position, "zoom")
    if zoom is not None:
        camera_moves.append(("Zoom", float_string(zoom)))
    camera_moves.sort(key=lambda item: STAGE_ORDER.index(item[0]))

    for stage_map, target_x, target_y, target_z, has_lateral_target, clearance in tower_targets:
        if target_z is not None:
            lateral_moves.append((stage_map["z"], float_string(target_z)))
        if target_x is not None:
            lateral_moves.append((stage_map["x"], float_string(target_x)))
        if target_y is not None and (not has_lateral_target or float(target_y) != clearance):
            lowers.append((stage_map["y"], float_string(target_y)))

    return raises + camera_moves + lateral_moves + lowers


def tower_clearance_y_by_tower(positions: list[dict[str, Any]]) -> dict[str, float]:
    result: dict[str, float] = {}
    for tower in ("tower_1", "tower_2"):
        values = []
        for position in positions:
            value = ((position.get("machine_positions_um") or {}).get(tower) or {}).get("y")
            if value is not None:
                values.append(float(value))
        if values:
            result[tower] = max(values)
    return result


def position_analogs(position: dict[str, Any], *, capture_id: str | None = None) -> list[tuple[str, str]]:
    if capture_id in CAPTURE_ANALOG_OVERRIDES:
        overrides = CAPTURE_ANALOG_OVERRIDES[str(capture_id)]
        return [
            ("cam_12_ExpTime", float_string(overrides["cam_12_ExpTime"])),
            ("Illu_Coax", float_string(overrides["Illu_Coax"])),
            ("Illu_1", float_string(overrides["Illu_1"])),
            ("Illu_2", float_string(overrides["Illu_2"])),
        ]
    analogs = []
    exposure = setting_value(position, "exposure")
    if exposure is not None:
        analogs.append(("cam_12_ExpTime", float_string(exposure)))
    for line in ("Illu_Coax", "Illu_1", "Illu_2"):
        analogs.append((line, "0.9"))
    return analogs


def capture_exposure_value(capture_id: str, position: dict[str, Any]) -> float | None:
    if capture_id in CAPTURE_ANALOG_OVERRIDES:
        return float(CAPTURE_ANALOG_OVERRIDES[capture_id]["cam_12_ExpTime"])
    return setting_value(position, "exposure")


def setting_value(position: dict[str, Any], name: str) -> float | None:
    raw = (position.get("camera_settings") or {}).get(name)
    if isinstance(raw, dict):
        raw = raw.get("value")
    if raw is None:
        return None
    return float(raw)


def velocity_var_for_standard_stage(stage: str) -> str:
    if stage.startswith("Camera_"):
        return "d_Vel_Camera_Medium"
    if stage.startswith("Align_"):
        return "d_Vel_Align_Medium"
    if stage == "Zoom":
        return "d_Vel_Zoom"
    raise ValueError(stage)


def move_stage_and_wait(stage: str, target: str, velocity_var: str) -> list[str]:
    return [
        statement(
            "QueryStage",
            "Stage",
            params=[
                param("Stage", "String", "Input", string=stage),
                param("Query", "Enum Word", "Input", string="Absolute"),
                param("Position [um]", "DBL", "Output", variable="d_CurrentUm"),
                param("Message", "String", "Output", variable="s_QueryStageMessage"),
            ],
        ),
        statement(
            "calc",
            "Standard",
            params=[
                param("Number 1 in", "DBL", "Input", string=target, numeric=target),
                param("Operation", "Enum Word", "Input", string="--"),
                param("Number 2 in", "DBL", "Input", variable="d_CurrentUm"),
                param("Number out", "DBL", "Output", variable="d_DeltaUm"),
            ],
        ),
        statement(
            "Math_Absolute",
            "product_modules\\Functions\\Math\\",
            params=[
                param("InputValue", "DBL", "Input", variable="d_DeltaUm"),
                param("AbsoluteValue", "DBL", "Output", variable="d_DeltaAbsUm"),
            ],
        ),
        *validate_move_duration_statements(
            delta_abs_variable="d_DeltaAbsUm",
            velocity_variable=velocity_var,
        ),
        statement("MoveStage", "Stage", params=[
            param("Stage", "String", "Input", string=stage),
            param("Velocity [um/s]", "DBL", "Input", variable=velocity_var),
            param("Distance [um]", "DBL", "Input", string=target, numeric=target),
            param("Sync", "Enum Word", "Input", string="No sync"),
            param("rel/abs", "Enum Word", "Input", string="Absolute"),
        ]),
        statement("SEQ::SUB_SYS_AxisWaitFinishList", "system..", params=[param("AxisList [CSV Format]", "String", "Input", string=stage)]),
        ifnum_statement("Timeout", "=", "1.0"),
        goto_statement("L_Error_Timeout"),
    ]


def set_analog_statement(line: str, value: str, *, label: str = "") -> str:
    return statement("SetAnalogOut", "Analog", label=label, params=[
        param("Analog Line", "String", "Input", string=line),
        param("Value", "DBL", "Input", string=value, numeric=value),
    ])


def get_analog_out_statement(line: str, value_var: str, last_change_time_var: str, *, label: str = "") -> str:
    return statement("GetAnalogOut", "IO", label=label, params=[
        param("Analog Line", "String", "Input", string=line),
        param("Value", "DBL", "Output", variable=value_var),
        param("LastChangeTime", "DBL", "Output", variable=last_change_time_var),
    ])


def write_file_statement(path: str, data_var: str, success_var: str) -> str:
    return statement("WriteToFile", "FileIO", params=[
        param("File Path", "String", "Input", string=path),
        param("Mode", "Enum Word", "Input", string="New file"),
        param("Data", "String", "Input", variable=data_var),
        param("success", "Boolean", "Output", variable=success_var),
    ])


def tmpython_statement(class_name: str, *, input_var: str = "s_PythonInputJson", label: str = "L_CallPython") -> str:
    return statement("TMPython_ExecuteScript", "", label=label, params=[
        param("Interpreter", "String", "Input", string=INTERPRETER),
        param("Module", "String", "Input", string=MODULE),
        param("Class", "String", "Input", string=class_name),
        param("ParamIn", "String", "Input", variable=input_var),
        param("ParamOut", "String", "Output", variable="s_PythonResultJson"),
    ])


def grab_statement() -> str:
    return statement("Grab", "AdvancedIMAQ", params=[
        param("Camera", "String", "Input", string="CAM_12"),
        param("Image Out", "String", "Output", variable="r_Image_Ref"),
    ])


def imaq_write_statement() -> str:
    return statement("IMAQWriteFile", "AdvancedIMAQ", params=[
        param("Image In", "String", "Input", variable="r_Image_Ref"),
        param("FileName", "String", "Input", string="python_vision_input.bmp"),
        param("FileType", "Enum Word", "Input", string="BMP"),
    ])


def subsequence_call(name: str, library: str) -> str:
    return statement(f"SEQ::{name}", library, params=[
        param("ErrorType", "DBL", "Output", variable="d_ErrorType"),
        param("ErrorMessage", "String", "Output", variable="s_ErrorMessage"),
    ])


def declare_str(name: str, variable: str, default: str = "") -> str:
    return statement("DeclareStrParam", "XSEQDefinition", params=[
        param("Name", "String", "Input", string=name),
        param("Default value", "String", "Input", string=default),
        param("Value", "String", "Output", variable=variable),
    ])


def declare_num(name: str, variable: str, default: str) -> str:
    return statement("DeclareNumParam", "XSEQDefinition", params=[
        param("Name", "String", "Input", string=name),
        param("Default value", "DBL", "Input", string=default, numeric=default),
        param("Value", "DBL", "Output", variable=variable),
    ])


def set_num(out: str, value: str | None = None, *, variable: str | None = None, label: str = "") -> str:
    value_param = param("Value", "DBL", "Input", string=value or "0.0", numeric=value or "0.0") if variable is None else param("Value", "DBL", "Input", variable=variable)
    return statement("set", "Standard", label=label, params=[value_param, param("Number out", "DBL", "Output", variable=out)])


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


def display_status_variable(variable: str, *, label: str = "") -> str:
    return statement("DisplayStatus", "Standard", label=label, params=[param("Status text", "String", "Input", variable=variable)])


def display_status_literal(text: str, variable: str, *, label: str = "") -> list[str]:
    """Show non-blocking status text: no popup, sequence keeps running."""

    return [
        statement("SetString", "Standard", label=label, params=[
            param("String 1", "String", "Input", string=text),
            param("String 2", "String", "Input", string=""),
            param("String out", "String", "Output", variable=variable),
        ]),
        display_status_variable(variable),
    ]


def json_get(kind: str, path: str, out_var: str, *, label: str = "") -> str:
    type_name = {"Boolean": "Boolean", "Numeric": "DBL", "String": "String"}[kind]
    return statement(f"JSON_GetFieldValue{kind}", "JSON", label=label, params=[
        param("JSONString in", "String", "Input", variable="s_PythonResultJson"),
        param("Path", "String", "Input", string=path),
        param("Value", type_name, "Output", variable=out_var),
        param("JSONString out", "String", "Output", variable="s_PythonResultJsonParsed"),
    ])


def ifnum_statement(variable: str, comp: str, value: str, *, label: str = "") -> str:
    return statement("ifnum", "Standard", label=label, params=[
        param("Num1", "DBL", "Input", variable=variable),
        param("Comp", "Enum Word", "Input", string=comp),
        param("Num2", "DBL", "Input", string=value, numeric=value),
    ])


def ifstring_statement(variable: str, comp: str, value: str) -> str:
    return statement("ifstring", "Standard", params=[
        param("String1", "String", "Input", variable=variable),
        param("Comp", "Enum Word", "Input", string=comp),
        param("String2", "String", "Input", string=value),
    ])


def goto_statement(label: str) -> str:
    return statement("Goto", "XSEQFlowControl", params=[param("Label", "String", "Input", string=label)])


def statement(name: str, library: str, *, label: str = "", params: list[str] | None = None) -> str:
    params = params or []
    if params:
        inner = "\n".join(f"      {item}" for item in params)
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
    if variable is not None:
        attrs.append('ValueType="Variable"')
        attrs.append(f'VariableName="{xml(variable)}"')
    else:
        attrs.append('ValueType="Constant"')
        attrs.append(f'NumericValue="{xml(numeric or "0.0")}"')
        attrs.append(f'StringValue="{xml(string or "")}"')
    return f"<Parameter {' '.join(attrs)} />"


def sequence_document(sequence_name: str, statements: list[str], description: str) -> str:
    comments = [
        f"   <Comment>{xml(sequence_name)}</Comment>",
        f"   <Comment>{xml(description)}</Comment>",
        "   <Comment>Review MACHINE_CONFIGURATION.md and COMMON_MISTAKES.md before machine use.</Comment>",
    ]
    history = f"""   <SequenceProperties>
   </SequenceProperties>
   <SequenceTags>
   </SequenceTags>
   <History>
      <Sequence-Description>{xml(description)}</Sequence-Description>
      <Entry>2026-07-22 Generated for migration v10 guarded vision workflow</Entry>
   </History>"""
    return "<?xml version=\"1.0\" encoding=\"ISO-8859-1\"?>\n<Sequence>\n" + "\n".join(comments + statements + [history]) + "\n</Sequence>\n"


def standard_position_path(position: dict[str, Any]) -> Path:
    return STANDARD_POSITION_DIR / f"SUB_V10MoveToPosition_{position['id']}_{slug(position['label'])}.xseq"


def capture_sequence_path(capture_id: str) -> Path:
    return WORKFLOW_DIR / f"SUB_V10CaptureReviewRecord_{capture_id}_ReadOnly.xseq"


def offset_sequence_path(capture_id: str) -> Path:
    return WORKFLOW_DIR / f"SUB_V10OffsetCorrection_{capture_id}_Guarded.xseq"


def final_verification_sequence_path() -> Path:
    return WORKFLOW_DIR / "SUB_V10EntryFinalVerification_ReadOnly.xseq"


def transition_sequence_path(transition_id: str) -> Path:
    return WORKFLOW_DIR / f"SUB_V10TransitionMove_{transition_id}_Guarded.xseq"


def position_by_id(positions: list[dict[str, Any]], position_id: str) -> dict[str, Any]:
    return next(position for position in positions if position["id"] == position_id)


def slug(value: str) -> str:
    clean = re.sub(r"[^A-Za-z0-9_]+", "_", value.strip())
    return re.sub(r"_+", "_", clean).strip("_") or "position"


def safe_id(value: str) -> str:
    return slug(value.replace(".", "_"))


def float_string(value: Any) -> str:
    value = float(value)
    if value.is_integer():
        return f"{int(value)}.0"
    return f"{value:.12g}"


def xml(value: str) -> str:
    return escape(str(value), quote=True)


def write_text(path: Path, text: str) -> None:
    if path.name in EDITOR_SAVED_FILES and path.is_file():
        text = preserve_editor_saved_content(path, text)
    path.write_text(text, encoding="ISO-8859-1")


def preserve_editor_saved_content(path: Path, generated: str) -> str:
    """Keep editor-populated descriptions and YASE history on four saved files."""

    existing = path.read_text(encoding="ISO-8859-1")
    root = ET.fromstring(existing)
    descriptions: dict[tuple[str, str, str, str], str] = {}
    for statement_node in root.findall("Statement"):
        statement_name = statement_node.attrib.get("Name", "")
        for parameter in statement_node.findall("Parameter"):
            description = parameter.attrib.get("Description", "")
            if not description:
                continue
            key = (
                statement_name,
                parameter.attrib.get("Name", ""),
                parameter.attrib.get("Type", ""),
                parameter.attrib.get("Direction", ""),
            )
            descriptions.setdefault(key, description)

    def enrich_statement(match: re.Match[str]) -> str:
        block = match.group(0)
        name_match = re.search(r'\bName="([^"]*)"', match.group(1))
        if not name_match:
            return block
        statement_name = name_match.group(1)

        def enrich_parameter(parameter_match: re.Match[str]) -> str:
            parameter = parameter_match.group(0)
            try:
                attributes = ET.fromstring(parameter).attrib
            except ET.ParseError:
                return parameter
            key = (
                statement_name,
                attributes.get("Name", ""),
                attributes.get("Type", ""),
                attributes.get("Direction", ""),
            )
            description = descriptions.get(key)
            if not description or 'Description=""' not in parameter:
                return parameter
            return parameter.replace('Description=""', f'Description="{xml(description)}"', 1)

        return re.sub(r"<Parameter\b[^>]*/>", enrich_parameter, block)

    generated = re.sub(
        r"<Statement\b([^>]*)>.*?</Statement>",
        enrich_statement,
        generated,
        flags=re.DOTALL,
    )
    if re.search(r'Name="EndSeq" Library="Standard"', existing):
        generated = generated.replace(
            'Name="EndSeq" Library="XSEQFlowControl"',
            'Name="EndSeq" Library="Standard"',
        )

    existing_trailer = re.search(
        r"   <SequenceProperties>.*?   </History>",
        existing,
        flags=re.DOTALL,
    )
    generated_trailer = re.search(
        r"   <SequenceProperties>.*?   </History>",
        generated,
        flags=re.DOTALL,
    )
    if existing_trailer and generated_trailer:
        trailer = existing_trailer.group(0)
        generated_description = re.search(
            r"<Sequence-Description>.*?</Sequence-Description>",
            generated_trailer.group(0),
            flags=re.DOTALL,
        )
        if generated_description:
            trailer = re.sub(
                r"<Sequence-Description>.*?</Sequence-Description>",
                generated_description.group(0),
                trailer,
                count=1,
                flags=re.DOTALL,
            )
        entry = "      <Entry>2026-07-23 Completed V10 reviewed vision alignment workflow</Entry>"
        if entry not in trailer:
            trailer = trailer.replace("   </History>", f"{entry}\n   </History>")
        generated = (
            generated[: generated_trailer.start()]
            + trailer
            + generated[generated_trailer.end() :]
        )
    return generated


if __name__ == "__main__":
    main()
