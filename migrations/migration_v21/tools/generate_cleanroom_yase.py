"""Generate cleanroom YASE entry-point files.

The generated sequences are deliberately small and direct.  They use TMPython
only for calculation/review/memory, while YASE owns stage queries, camera
grabs, image writing, moves, waits, and operator-visible status.
"""

from __future__ import annotations

import json
import shutil
import sys
from collections.abc import Sequence
from html import escape
from pathlib import Path
from typing import Any


CLEANROOM_ROOT = Path(__file__).resolve().parents[1]
PYTHON_ENV_LOCAL = CLEANROOM_ROOT / "python_env"
sys.path.insert(0, str(PYTHON_ENV_LOCAL))

from cleanroom_workflow import (  # noqa: E402
    CAMERA_CENTERING_SOURCE_BY_DESTINATION,
    CAPTURE_SETTINGS_SETTLE_DELAY_MS,
    CAPTURE_ORDER_BY_TARGET,
    CAPTURE_FOCUS_POLICY,
    CAPTURE_SPECS,
    DEFAULT_CLEANROOM_DATA,
    FINAL_PLACEMENT_TRANSITION_ORDER,
    FINAL_INSPECTION_CAMERA_POSE_UM,
    FINAL_INSPECTION_SETTINGS,
    ROLE_SPECS,
    SCHEMA_VERSION,
    TARGET_TOWER,
    TRANSITION_SPECS,
    capture_camera_pose,
    export_default_data,
    export_measurement_plan,
)
from cleanroom_autofocus import SCHEMA_VERSION as AUTOFOCUS_SCHEMA_VERSION  # noqa: E402
from cleanroom_manual_save import (  # noqa: E402
    MANUAL_SAVE_CHOICES,
    MANUAL_SAVE_CONTRACT_VERSION,
    SCHEMA_VERSION as MANUAL_SAVE_SCHEMA_VERSION,
)
from cleanroom_optical_alignment import (  # noqa: E402
    ALLOWED_ALIGNMENT_STAGES as OPTICAL_ALIGNMENT_STAGES,
    SCHEMA_VERSION as OPTICAL_ALIGNMENT_SCHEMA_VERSION,
)
from cleanroom_optical_optimization_evaluation import (  # noqa: E402
    ALLOWED_ALIGNMENT_STAGES as OPTICAL_EVALUATION_STAGES,
    SCHEMA_VERSION as OPTICAL_EVALUATION_SCHEMA_VERSION,
)
from cleanroom_rb_vision import RB_PROFILES_FILENAME  # noqa: E402


WORKFLOW_DIR = CLEANROOM_ROOT / "SUB_cleanroom_vision_workflow"
# Manual, operator-invoked utility sequences (autofocus, camera-only moves,
# manual position save, and move-to-a-saved-standard-position) live apart from
# the automatic vision workflow entry points -- see MANUAL_ENTRY_POINT_FILES.
MANUAL_DIR = CLEANROOM_ROOT / "SUB_cleanroom_manual"
DATA_PATH_LOCAL = PYTHON_ENV_LOCAL / "cleanroom_data.json"
MEASUREMENT_PLAN_PATH_LOCAL = CLEANROOM_ROOT / "measurement_plan.json"
STANDARD_IMAGE_DIR = CLEANROOM_ROOT / "data" / "standard_images"
DEMO_PLACEHOLDER_PATH = CLEANROOM_ROOT / "tools" / "demo_capture_placeholders.json"
MANUAL_LAYOUT_PATH = PYTHON_ENV_LOCAL / "log" / "manual_saved_position_images" / "layout_placeholder.json"
# Bundled locally so the root cleanroom package has no migration dependency.
REFERENCE_DATA_DIR = CLEANROOM_ROOT / "reference_data"
ROLE_DEFAULTS_SOURCE = REFERENCE_DATA_DIR / "vision_role_defaults.json"
ROLE_DEFAULTS_SOURCE_LABEL = "reference_data/vision_role_defaults.json"
RB_PROFILE_CALIBRATION_SOURCE = REFERENCE_DATA_DIR / "cleanroom_rb_step_profiles_calibration_v3.json"
RB_PROFILE_DEPLOY_PATH = PYTHON_ENV_LOCAL / RB_PROFILES_FILENAME

PYTHON_ENV = "D:/TestMasterData/Process/Python_Automation/python_env"
LOG_DIR = f"{PYTHON_ENV}/log"
DATA_DIR = "D:/TestMasterData/data/Python_Automation"
MEMORY_PATH = f"{LOG_DIR}/cleanroom_vision_memory.json"
EVIDENCE_ROOT = f"{LOG_DIR}/cleanroom_run_evidence"
CLEANROOM_DATA_PATH = f"{PYTHON_ENV}/cleanroom_data.json"
IMAGE_PATH = f"{DATA_DIR}/python_vision_input.bmp"
INTERPRETER = "Python_310_PYTHON_AUTOMATION_INTERPRETER"
MODULE = "cleanroom_workflow"
MANUAL_SAVE_MODULE = "cleanroom_manual_save"
MANUAL_SAVE_CLASS = "CleanroomManualSavePositionStep"
MANUAL_SAVE_ARCHIVE_ROOT = f"{LOG_DIR}/manual_saved_position_images"
AUTOFOCUS_MODULE = "cleanroom_autofocus"
AUTOFOCUS_CLASS = "CleanroomAutofocusStep"
AUTOFOCUS_FOCUS_STAGE = "Camera_Y"
AUTOFOCUS_STATE_PATH = f"{LOG_DIR}/cleanroom_autofocus_state.json"
AUTOFOCUS_RESULT_PATH = f"{LOG_DIR}/cleanroom_autofocus_result.json"
OPTICAL_ALIGNMENT_MODULE = "cleanroom_optical_alignment"
OPTICAL_ALIGNMENT_CLASS = "CleanroomOpticalAlignmentStep"
OPTICAL_ALIGNMENT_STATE_PATH = f"{LOG_DIR}/cleanroom_optical_alignment_state.json"
OPTICAL_ALIGNMENT_RESULT_PATH = f"{LOG_DIR}/cleanroom_optical_alignment_result.json"
OPTICAL_ALIGNMENT_EVIDENCE_ROOT = f"{LOG_DIR}/cleanroom_optical_alignment"
OPTICAL_EVALUATION_MODULE = "cleanroom_optical_optimization_evaluation"
OPTICAL_EVALUATION_CLASS = "CleanroomOpticalOptimizationEvaluationStep"
OPTICAL_EVALUATION_STATE_PATH = f"{LOG_DIR}/cleanroom_optical_optimization_evaluation_state.json"
OPTICAL_EVALUATION_RESULT_PATH = f"{LOG_DIR}/cleanroom_optical_optimization_evaluation_result.json"
OPTICAL_EVALUATION_EVIDENCE_ROOT = f"{LOG_DIR}/cleanroom_optical_optimization_evaluation"
# Settle pause between a Camera_Y move finishing and the Grab that scores it:
# the frame is still smeared immediately after motion, and a smeared frame
# scores as blurred, which is indistinguishable from being out of focus. Not
# measured on the rig -- a starting value, kept as a named constant so it is a
# one-line change after supervised timing evidence is collected. The V18
# 2026-08-13 hotfix uses the same conservative settle interval as captures.
AUTOFOCUS_SETTLE_DELAY_MS = 50
MANUAL_SAVE_ANALOG_READBACKS = (
    ("cam_12_ExpTime", "CameraExposure", "camera_exposure", "camera_exposure_last_change_time"),
    ("Illu_Coax", "IlluCoax", "illu_coax", "illu_coax_last_change_time"),
    ("Illu_1", "Illu1", "illu_1", "illu_1_last_change_time"),
    ("Illu_2", "Illu2", "illu_2", "illu_2_last_change_time"),
)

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

ILLUMINATION_LINES = ("Illu_Coax", "Illu_1", "Illu_2")
BLACK_GEOMETRY_CAPTURE_IDS = frozenset({
    "2.1.1R", "2.1.1B", "3.1.1R", "3.1.1B", "3.1.2R", "3.1.2B",
    "4.1.1R", "4.1.1B", "4.1.2R", "4.1.2B", "4.1.3R", "4.1.4B",
    "6.1.1R", "6.1.1B", "7.1.1R", "7.1.1B", "7.1.2R", "7.1.2B",
    "8.1.1R", "8.1.1B", "8.1.2R", "8.1.2B", "8.1.3R", "8.1.4B",
})
LIVE_POSE_ONLY_CAPTURE_IDS = frozenset({"2.1.2R", "6.1.2R"})
FIRST_CAPTURE_BY_TARGET = {
    target: capture_ids[0]
    for target, capture_ids in CAPTURE_ORDER_BY_TARGET.items()
}
FIRST_WORKFLOW_CAPTURE_IDS = frozenset(FIRST_CAPTURE_BY_TARGET.values())
ZOOM_VELOCITY_UM_PER_S = 1000.0
CALIBRATION_APPROACH_CLEARANCE_UM = 20000.0
CALIBRATION_FINAL_ELEVATION_UM = 5000.0


def calibration_approach_pose(position_id: str, calibration_id: str, tower: str) -> dict[str, Any]:
    """Derive X.0 from the trusted X.1 pose with a guarded 20 mm approach."""

    stored = DEFAULT_CLEANROOM_DATA["stored_positions"][calibration_id]
    positions = stored["machine_positions_um"]
    tower_pose = positions[tower]
    camera = positions["camera"]
    return {
        "position_id": position_id,
        "calibration_id": calibration_id,
        "tower": tower,
        "tower_x_um": float(tower_pose["machine_x_um"]),
        "tower_y_um": float(tower_pose["machine_y_um"]) + CALIBRATION_FINAL_ELEVATION_UM,
        "clearance_y_um": float(tower_pose["machine_y_um"]) + CALIBRATION_APPROACH_CLEARANCE_UM,
        "tower_z_um": float(tower_pose["machine_z_um"]),
        "camera_x_um": float(camera["machine_x_um"]),
        "camera_y_um": float(camera["machine_y_um"]),
        "camera_z_um": float(camera["machine_z_um"]),
        "zoom_um": float(positions["zoom"]["zoom_um"]),
        "exposure": 10000.0,
        "Illu_Coax": 0.9,
        "Illu_1": 0.9,
        "Illu_2": 0.9,
    }


HARDCODED_MOVE_TO_POSITIONS = {
    "1.0": calibration_approach_pose("1.0", "1.1", "tower_1"),
    "5.0": calibration_approach_pose("5.0", "5.1", "tower_2"),
}
TOWER_AXIS_STAGES = {
    "tower_1": {"x": "Align_X1", "y": "Align_Y1", "z": "Align_Z1"},
    "tower_2": {"x": "Align_X2", "y": "Align_Y2", "z": "Align_Z2"},
}
# Requested safe-direction travel per axis. The controller owns the real travel
# limits: an axis that clamps short of the request has still reached its safe
# extreme, so validate_safe_position_relative_move accepts that and the sequence
# continues to the next axis. X/Z need 40000 um to clear; Y needs 20000 um.
SAFE_POSITION_RELATIVE_MOVES = (
    ("Align_Y1", 20000.0),
    ("Align_X1", -40000.0),
    ("Align_Z1", 40000.0),
    ("Align_Y2", 20000.0),
    ("Align_X2", 40000.0),
    ("Align_Z2", -40000.0),
)


def safe_position_description() -> str:
    operations = "; ".join(
        f"{stage} {delta_um:+.0f} um" for stage, delta_um in SAFE_POSITION_RELATIVE_MOVES
    )
    return f"Safe position relative moves, in order: {operations}."

ENTRY_POINT_FILES = [
    "SUB_CleanroomStartRun_ReadOnly.xseq",
    "SUB_CleanroomManualSavePosition_ReadOnly.xseq",
    "SUB_CleanroomCalibrateBall1_At_1.1_ReadOnly.xseq",
    "SUB_CleanroomCalibrateBall2_At_5.1_ReadOnly.xseq",
    "SUB_CleanroomMoveToPosition_1.0.xseq",
    "SUB_CleanroomMoveToPosition_5.0.xseq",
    "SUB_CleanroomMoveBothBallsToSafePosition_Guarded.xseq",
    "SUB_CleanroomCameraOnly_To_1.1.xseq",
    "SUB_CleanroomCameraOnly_To_2.1.xseq",
    "SUB_CleanroomCameraOnly_To_5.1.xseq",
    "SUB_CleanroomCameraOnly_To_6.1.xseq",
    "SUB_CleanroomBall1Workflow_Guarded.xseq",
    "SUB_CleanroomBall2Workflow_Guarded.xseq",
    "SUB_CleanroomCombinedWorkflow_Guarded.xseq",
    "SUB_CleanroomFinalPlacement_BothBalls_Guarded.xseq",
    "SUB_CleanroomOpticalAlignment_Guarded.xseq",
    "SUB_CleanroomOpticalOptimizationEvaluation_Guarded.xseq",
    "SUB_CleanroomAutofocus_Guarded.xseq",
]

# Subset of ENTRY_POINT_FILES that gets written to MANUAL_DIR instead of
# WORKFLOW_DIR: manually-invoked utilities the operator runs directly,
# rather than sequences the automatic ball/vision workflow calls into.
MANUAL_ENTRY_POINT_FILES = frozenset({
    "SUB_CleanroomManualSavePosition_ReadOnly.xseq",
    "SUB_CleanroomMoveToPosition_1.0.xseq",
    "SUB_CleanroomMoveToPosition_5.0.xseq",
    "SUB_CleanroomMoveBothBallsToSafePosition_Guarded.xseq",
    "SUB_CleanroomCameraOnly_To_1.1.xseq",
    "SUB_CleanroomCameraOnly_To_2.1.xseq",
    "SUB_CleanroomCameraOnly_To_5.1.xseq",
    "SUB_CleanroomCameraOnly_To_6.1.xseq",
    "SUB_CleanroomAutofocus_Guarded.xseq",
    "SUB_CleanroomOpticalOptimizationEvaluation_Guarded.xseq",
})
# Hand-maintained operator utilities that share SUB_cleanroom_manual but are
# intentionally not generated by this file.  They must survive regeneration.
# Guarded Replay is the single supported saved-run operator path: the separate
# Load Run and Resume From Loaded Checkpoint sequences were retired because they
# presented redundant entry points for behaviour Replay already covers.
STATIC_MANUAL_ENTRY_POINT_FILES = frozenset({
    "SUB_CleanroomReplaySavedRun_Guarded.xseq",
})

BAD_GENERATED_TERMS = (
    "DisplayExtdSelectionDialog",
    "L_Error_Duration",
    "PredictedMoveSeconds",
    "mirror_roi",
    "mirror region",
    "mirror_point_transform",
    "MaxSingleMoveUm",
    "max_step_um",
    "max_total_residual_um",
)


def main(argv: Sequence[str] = ()) -> None:
    args = list(argv)
    WORKFLOW_DIR.mkdir(parents=True, exist_ok=True)
    MANUAL_DIR.mkdir(parents=True, exist_ok=True)
    PYTHON_ENV_LOCAL.mkdir(parents=True, exist_ok=True)
    if args == ["--final-only"]:
        final_path = WORKFLOW_DIR / "SUB_CleanroomFinalPlacement_BothBalls_Guarded.xseq"
        final_path.write_text(final_placement_sequence(), encoding="utf-8")
        validate_generated_files((final_path,))
        return
    if args == ["--optical-only"]:
        optical_path = WORKFLOW_DIR / "SUB_CleanroomOpticalAlignment_Guarded.xseq"
        optical_path.write_text(optical_alignment_sequence(), encoding="utf-8")
        validate_generated_files((optical_path,))
        return
    if args == ["--optical-evaluation-only"]:
        evaluation_path = MANUAL_DIR / "SUB_CleanroomOpticalOptimizationEvaluation_Guarded.xseq"
        evaluation_path.write_text(optical_evaluation_sequence(), encoding="utf-8")
        validate_generated_files((evaluation_path,))
        return
    if args == ["--manual-save-only"]:
        write_manual_archive_layout()
        manual_path = MANUAL_DIR / "SUB_CleanroomManualSavePosition_ReadOnly.xseq"
        manual_path.write_text(manual_save_position_sequence(), encoding="utf-8")
        validate_generated_files((manual_path,))
        return
    if args:
        raise SystemExit(
            "usage: generate_cleanroom_yase.py "
            "[--final-only|--optical-only|--optical-evaluation-only|--manual-save-only]"
        )
    write_cleanroom_data()
    write_rb_detector_profiles()
    copy_standard_images()
    write_new_name_placeholders()
    write_manual_archive_layout()
    export_measurement_plan(MEASUREMENT_PLAN_PATH_LOCAL)
    generated = {
        "SUB_CleanroomStartRun_ReadOnly.xseq": start_run_sequence(),
        "SUB_CleanroomManualSavePosition_ReadOnly.xseq": manual_save_position_sequence(),
        "SUB_CleanroomCalibrateBall1_At_1.1_ReadOnly.xseq": calibration_sequence("ball_1"),
        "SUB_CleanroomCalibrateBall2_At_5.1_ReadOnly.xseq": calibration_sequence("ball_2"),
        "SUB_CleanroomMoveToPosition_1.0.xseq": move_to_standard_position_sequence("1.0"),
        "SUB_CleanroomMoveToPosition_5.0.xseq": move_to_standard_position_sequence("5.0"),
        "SUB_CleanroomMoveBothBallsToSafePosition_Guarded.xseq": safe_position_sequence(),
        "SUB_CleanroomCameraOnly_To_1.1.xseq": camera_only_sequence("1.1"),
        "SUB_CleanroomCameraOnly_To_2.1.xseq": camera_only_sequence("2.1"),
        "SUB_CleanroomCameraOnly_To_5.1.xseq": camera_only_sequence("5.1"),
        "SUB_CleanroomCameraOnly_To_6.1.xseq": camera_only_sequence("6.1"),
        "SUB_CleanroomBall1Workflow_Guarded.xseq": ball_workflow_sequence("ball_1"),
        "SUB_CleanroomBall2Workflow_Guarded.xseq": ball_workflow_sequence("ball_2"),
        "SUB_CleanroomCombinedWorkflow_Guarded.xseq": combined_workflow_sequence(),
        "SUB_CleanroomFinalPlacement_BothBalls_Guarded.xseq": final_placement_sequence(),
        "SUB_CleanroomOpticalAlignment_Guarded.xseq": optical_alignment_sequence(),
        "SUB_CleanroomOpticalOptimizationEvaluation_Guarded.xseq": optical_evaluation_sequence(),
        "SUB_CleanroomAutofocus_Guarded.xseq": autofocus_sequence(),
    }
    for filename in ENTRY_POINT_FILES:
        target_dir = MANUAL_DIR if filename in MANUAL_ENTRY_POINT_FILES else WORKFLOW_DIR
        stale_dir = WORKFLOW_DIR if target_dir is MANUAL_DIR else MANUAL_DIR
        (target_dir / filename).write_text(generated[filename], encoding="utf-8")
        stale_path = stale_dir / filename
        if stale_path.is_file():
            stale_path.unlink()
    expected_paths = {
        (MANUAL_DIR if filename in MANUAL_ENTRY_POINT_FILES else WORKFLOW_DIR) / filename
        for filename in ENTRY_POINT_FILES
    }
    expected_paths.update(MANUAL_DIR / filename for filename in STATIC_MANUAL_ENTRY_POINT_FILES)
    for directory in (WORKFLOW_DIR, MANUAL_DIR):
        for path in directory.glob("SUB_Cleanroom*.xseq"):
            if path not in expected_paths:
                path.unlink()
    validate_generated_files(tuple(sorted(expected_paths)))


def write_cleanroom_data() -> None:
    data = json.loads(json.dumps(DEFAULT_CLEANROOM_DATA))
    if ROLE_DEFAULTS_SOURCE.is_file():
        defaults = json.loads(ROLE_DEFAULTS_SOURCE.read_text(encoding="utf-8"))
        data["role_defaults"] = canonical_role_defaults(defaults)
        data["role_default_source"] = ROLE_DEFAULTS_SOURCE_LABEL
    export_default_data(DATA_PATH_LOCAL)
    DATA_PATH_LOCAL.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")


def write_rb_detector_profiles() -> None:
    """Publish calibrated profiles under new-only operational capture IDs."""

    document = json.loads(RB_PROFILE_CALIBRATION_SOURCE.read_text(encoding="utf-8"))
    profiles = document.get("profiles")
    if not isinstance(profiles, dict):
        raise ValueError("R/B profile calibration source is missing profiles")
    expected_profile_ids = set(CAPTURE_SPECS) - {"2.2.1", "6.2.1"}
    if set(profiles) != expected_profile_ids:
        raise ValueError("R/B profile calibration keys do not match the operational capture contract")
    deployed = json.loads(json.dumps(document))
    deployed["profile_set_version"] = "cleanroom-rb-v1"
    deployed["capture_id_scheme"] = "cleanroom_r_b_capture_ids_v2"
    for task_id, profile in deployed["profiles"].items():
        profile["source_capture_id"] = task_id
    RB_PROFILE_DEPLOY_PATH.write_text(
        json.dumps(deployed, indent=2, sort_keys=True), encoding="utf-8"
    )


def canonical_role_defaults(raw: dict[str, Any]) -> dict[str, Any]:
    """Keep ROI-only defaults for canonical captures and currently used roles."""

    raw_captures = raw.get("capture_defaults")
    if not isinstance(raw_captures, dict):
        raise ValueError("vision_role_defaults.json must contain capture_defaults")
    captures: dict[str, Any] = {}
    for capture_id, required_roles in ROLE_SPECS.items():
        source_roles = raw_captures.get(capture_id)
        if not isinstance(source_roles, dict):
            captures[capture_id] = {}
            continue
        filtered: dict[str, Any] = {}
        for role in required_roles:
            entry = source_roles.get(role)
            if not isinstance(entry, dict) or not isinstance(entry.get("roi"), dict):
                continue
            canonical_entry = json.loads(json.dumps(entry))
            canonical_entry.pop("shape", None)
            canonical_entry.pop("shape_kind", None)
            canonical_entry["source_capture_id"] = capture_id
            filtered[role] = canonical_entry
        captures[capture_id] = filtered
    return {"schema_version": SCHEMA_VERSION, "capture_defaults": captures}


def copy_standard_images() -> None:
    source = REFERENCE_DATA_DIR / "newhead"
    target = STANDARD_IMAGE_DIR / "newhead"
    if not source.is_dir():
        return
    target.mkdir(parents=True, exist_ok=True)
    expected_names = {f"{capture_id}.PNG" for capture_id in CAPTURE_SPECS}
    for old_image in target.glob("*.PNG"):
        if old_image.name not in expected_names:
            old_image.unlink()
    for capture_id in CAPTURE_SPECS:
        image = source / f"{capture_id}.PNG"
        if image.is_file():
            shutil.copy2(image, target / image.name)


def write_new_name_placeholders() -> None:
    standard_folder = STANDARD_IMAGE_DIR / "newhead"
    standard_ids = {
        path.stem
        for path in standard_folder.glob("*")
        if path.is_file() and path.suffix.lower() in {".png", ".bmp"}
    }
    missing = sorted(set(CAPTURE_SPECS) - standard_ids)
    payload = {
        "schema_version": 1,
        "record_type": "cleanroom_demo_placeholder_manifest",
        "policy": (
            "No historical capture is substituted for a new R/B ID. An unavailable entry "
            "is replaced only by same-ID current-contract run evidence, manual save, or standard image."
        ),
        "placeholders": {
            capture_id: {
                "unavailable": True,
                "reason": f"no same-ID {capture_id} image has been captured under the R/B contract",
            }
            for capture_id in missing
        },
    }
    DEMO_PLACEHOLDER_PATH.write_text(
        json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8"
    )


def write_manual_archive_layout() -> None:
    payload = {
        "schema_version": SCHEMA_VERSION,
        "manual_save_contract_version": MANUAL_SAVE_CONTRACT_VERSION,
        "record_type": "cleanroom_manual_archive_layout_placeholder",
        "archive_root_relative_to_python_env": "log/manual_saved_position_images",
        "folder_template_relative_to_python_env": "log/manual_saved_position_images/<save_label>/copy_###_<timestamp>",
        "image_template_relative_to_python_env": "log/manual_saved_position_images/<save_label>/copy_###_<timestamp>/image.bmp",
        "metadata_template_relative_to_python_env": "log/manual_saved_position_images/<save_label>/copy_###_<timestamp>/metadata.json",
        "evidence": False,
        "save_labels": [str(choice["save_label"]) for choice in MANUAL_SAVE_CHOICES],
    }
    MANUAL_LAYOUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    MANUAL_LAYOUT_PATH.write_text(
        json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8"
    )


def start_run_sequence() -> str:
    sequence_name = "SUB_CleanroomStartRun_ReadOnly"
    statements = start(sequence_name)
    payload = base_payload("begin_run", evidence_root_dir=EVIDENCE_ROOT)
    statements.extend(build_json(payload, [], "s_PythonInputJson"))
    statements.append(tmpython("CleanroomWorkflowStep"))
    statements.append(display("s_PythonResultJson"))
    statements.extend(parse_ok("L_Error_Python"))
    statements.append(
        write_file(
            f"{LOG_DIR}/cleanroom_start_run_result.json",
            "s_PythonResultJson",
            "b_StartRunResultWritten",
        )
    )
    statements.append(json_get("String", "action", "s_NextAction"))
    statements.append(ifstring("s_NextAction", "=", "run_started"))
    statements.append(goto("L_RunStarted"))
    statements.append(ifstring("s_NextAction", "=", "run_start_cancelled"))
    statements.append(goto("L_RunCancelled"))
    statements.append(goto("L_Error_Python"))
    statements.append(json_get("String", "run_id", "s_ActiveRunId", label="L_RunStarted"))
    statements.append(display("s_ActiveRunId"))
    statements.extend(success(sequence_name, "New named cleanroom run started; its timestamped run ID was displayed and recorded.", label_name="L_RunStartedSuccess"))
    statements.extend(success(sequence_name, "Start Run was cancelled; existing cleanroom memory was preserved.", label_name="L_RunCancelled"))
    statements.extend(python_error_label("L_Error_Python"))
    statements.extend(end())
    return document(
        sequence_name,
        statements,
        "Prompt for an operator name and create one timestamp-and-name cleanroom run while preserving calibrations; no stage motion is requested.",
    )


def manual_save_position_sequence() -> str:
    """Port V10's independent position/image saver without its motion package."""

    sequence_name = "SUB_CleanroomManualSavePosition_ReadOnly"
    payload = {
        "schema_version": MANUAL_SAVE_SCHEMA_VERSION,
        "manual_save_contract_version": MANUAL_SAVE_CONTRACT_VERSION,
        "command": "save_position_image_archive",
        "image_path": IMAGE_PATH,
        "archive_root": MANUAL_SAVE_ARCHIVE_ROOT,
        "output_path": f"{LOG_DIR}/cleanroom_manual_save_position_result.json",
        "camera_settings": {
            "source": "live_get_analog_out_immediately_before_manual_save_grab"
        },
    }
    fields = flat_fields("Before") + flat_fields("After")
    for _line, suffix, value_field, time_field in MANUAL_SAVE_ANALOG_READBACKS:
        fields.append((value_field, f"d_{suffix}Value"))
        fields.append((time_field, f"d_{suffix}LastChangeTime"))

    statements = [
        *start(sequence_name),
        *stage_check("L_Error_Fiducial"),
        *display_literal(
            "Manual read-only save v2: query pose before and after one CAM_12 grab, record live light/exposure, then choose the current R/B or custom archive label.",
            "s_ManualSaveStatus",
        ),
    ]
    for line, suffix, _value_field, _time_field in MANUAL_SAVE_ANALOG_READBACKS:
        statements.append(
            get_analog_out(line, f"d_{suffix}Value", f"d_{suffix}LastChangeTime")
        )
    statements.extend(
        [
            *query_stage("Before"),
            grab(),
            *query_stage("After"),
            imaq_write(),
            *build_json(payload, fields, "s_PythonInputJson"),
            write_file(
                f"{LOG_DIR}/cleanroom_manual_save_position_input.json",
                "s_PythonInputJson",
                "b_ManualSaveInputWritten",
            ),
            tmpython(MANUAL_SAVE_CLASS, module=MANUAL_SAVE_MODULE),
            display("s_PythonResultJson"),
            write_file(
                f"{LOG_DIR}/cleanroom_manual_save_position_result_from_yase.json",
                "s_PythonResultJson",
                "b_ManualSaveResultWritten",
            ),
            *parse_ok("L_Error_Python", expected_schema_version=MANUAL_SAVE_SCHEMA_VERSION),
            *success(
                sequence_name,
                "Manual position and image archive completed or was cancelled by the operator.",
            ),
            *error_label(
                "L_Error_Fiducial",
                "31.0",
                "Stages are not fiducialed. Manual position archive aborted before querying coordinates.",
            ),
            *python_error_label("L_Error_Python"),
            *end(),
        ]
    )
    return document(
        sequence_name,
        statements,
        "Read-only operator-selected archive of one CAM_12 image, before/after grab pose readbacks, live settings, and the current R/B capture contract.",
    )


def calibration_sequence(target: str) -> str:
    tower = TARGET_TOWER[target]
    pickup = "1.1" if target == "ball_1" else "5.1"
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
    statements.extend(python_error_label("L_Error_Python"))
    statements.extend(end())
    return document(sequence_name, statements, f"Read-only cleanroom calibration for {target} at {pickup}.")


def camera_move_statements(
    position_id: str,
    settings: dict[str, Any],
    *,
    capture_id: str | None = None,
    include_lateral: bool = True,
    include_zoom: bool = True,
    include_settings: bool = True,
) -> list[str]:
    # Camera_Y can be stored per position or overridden for one capture.
    # Camera_X/Camera_Z normally come from stored_positions, but capture_block()
    # disables those axes for prediction-centered R captures. Paired B captures
    # do not call this helper at all: they inherit every live camera/Zoom axis
    # from R and may subsequently move only Camera_Y through autofocus.
    position = DEFAULT_CLEANROOM_DATA["stored_positions"][position_id]
    camera = (
        capture_camera_pose(DEFAULT_CLEANROOM_DATA, capture_id)
        if capture_id is not None
        else position.get("machine_positions_um", {}).get("camera", {})
    )
    statements: list[str] = []
    for stage, target_um, velocity in (
        ("Camera_X", camera.get("machine_x_um"), "d_Vel_Camera_Medium"),
        ("Camera_Z", camera.get("machine_z_um"), "d_Vel_Camera_Medium"),
        ("Zoom", settings.get("zoom_um"), "d_Vel_Zoom"),
        ("Camera_Y", camera.get("machine_y_um"), "d_Vel_Camera_Medium"),
    ):
        if stage in {"Camera_X", "Camera_Z"} and not include_lateral:
            continue
        if stage == "Zoom" and not include_zoom:
            continue
        if target_um is not None:
            statements.extend(move_stage(stage, float(target_um), velocity))
    if include_settings:
        statements.extend(setting_statements(settings))
    return statements


def camera_only_sequence(position_id: str) -> str:
    sequence_name = f"SUB_CleanroomCameraOnly_To_{position_id}"
    data = DEFAULT_CLEANROOM_DATA
    position = data["stored_positions"][position_id]
    settings = dict(position.get("camera_settings", {}))
    for line in ILLUMINATION_LINES:
        settings.pop(line, None)
    statements = start(sequence_name)
    statements.extend(stage_check("L_Error_Fiducial"))
    statements.extend(get_velocities("camera"))
    statements.append(set_zoom_velocity())
    statements.extend(display_literal(f"Camera-only cleanroom move to {position_id}; tower axes are not moved.", "s_StatusText"))
    statements.extend(camera_move_statements(position_id, settings))
    statements.extend(success(sequence_name, f"{position_id} camera-only setup complete."))
    statements.extend(error_label("L_Error_Fiducial", "31.0", "Stages are not fiducialed. Camera-only move aborted."))
    statements.extend(error_label("L_Error_Timeout", "51.0", "Stage wait timed out after a camera-only move."))
    statements.extend(error_label("L_Error_Velocity", "61.0", "Velocity variable was not positive."))
    statements.extend(python_error_label("L_Error_Python"))
    statements.extend(end())
    return document(
        sequence_name,
        statements,
        f"Move only camera and zoom and set exposure for cleanroom position {position_id}; illumination remains operator-controlled.",
    )


def move_to_standard_position_sequence(position_id: str) -> str:
    """Canonical calibration approach ending 5 mm above the saved calibration Y."""

    pose = HARDCODED_MOVE_TO_POSITIONS[position_id]
    stages = TOWER_AXIS_STAGES[str(pose["tower"])]
    final_y = float(pose["tower_y_um"])
    clearance_y = float(pose["clearance_y_um"])
    sequence_name = f"SUB_CleanroomMoveToPosition_{position_id}"
    statements = start(sequence_name)
    statements.extend(stage_check("L_Error_Fiducial"))
    statements.extend(get_velocities("camera", "align"))
    statements.append(set_zoom_velocity())
    statements.extend(
        display_literal(
            f"Canonical move to {position_id}: raise active tower to saved calibration Y plus "
            f"{CALIBRATION_APPROACH_CLEARANCE_UM:.0f} um, verify, move all lateral axes, then descend "
            f"to saved calibration Y plus {CALIBRATION_FINAL_ELEVATION_UM:.0f} um.",
            "s_StatusText",
        )
    )
    statements.extend(move_stage(stages["y"], clearance_y, "d_Vel_Align_Medium"))
    for stage, target_um, velocity in (
        ("Camera_X", float(pose["camera_x_um"]), "d_Vel_Camera_Medium"),
        ("Camera_Z", float(pose["camera_z_um"]), "d_Vel_Camera_Medium"),
        ("Zoom", float(pose["zoom_um"]), "d_Vel_Zoom"),
        ("Camera_Y", float(pose["camera_y_um"]), "d_Vel_Camera_Medium"),
    ):
        statements.extend(move_stage(stage, target_um, velocity))
    statements.extend(move_stage(stages["z"], float(pose["tower_z_um"]), "d_Vel_Align_Medium"))
    statements.extend(move_stage(stages["x"], float(pose["tower_x_um"]), "d_Vel_Align_Medium"))
    statements.extend(move_stage(stages["y"], final_y, "d_Vel_Align_Medium"))
    manual_settings = {
        "exposure": float(pose["exposure"]),
        "Illu_Coax": float(pose["Illu_Coax"]),
        "Illu_1": float(pose["Illu_1"]),
        "Illu_2": float(pose["Illu_2"]),
    }
    statements.extend(setting_statements(manual_settings))
    statements.append(delay_ms(CAPTURE_SETTINGS_SETTLE_DELAY_MS))
    statements.extend(setting_readback_validation_statements(manual_settings, "L_Error_Python"))
    statements.extend(success(sequence_name, f"{position_id} hardcoded move complete."))
    statements.extend(error_label("L_Error_Fiducial", "31.0", "Stages are not fiducialed. Move-to-position aborted."))
    statements.extend(error_label("L_Error_Timeout", "51.0", "Stage wait timed out after a move-to-position command."))
    statements.extend(error_label("L_Error_Velocity", "61.0", "Velocity variable was not positive."))
    statements.extend(python_error_label("L_Error_Python"))
    statements.extend(end())
    return document(
        sequence_name,
        statements,
        f"Canonical calibration approach {position_id}: elevate {CALIBRATION_APPROACH_CLEARANCE_UM:.0f} um "
        f"above saved {pose['calibration_id']}, move camera and tower X/Z, then finish "
        f"{CALIBRATION_FINAL_ELEVATION_UM:.0f} um above saved Y and set exposure/illumination.",
    )


def safe_position_sequence() -> str:
    """Move each ball to safety in the single reviewed axis order."""

    sequence_name = "SUB_CleanroomMoveBothBallsToSafePosition_Guarded"
    statements = [
        *start(sequence_name),
        *stage_check("L_Error_Fiducial"),
        *get_velocities("align"),
        *display_literal(
            safe_position_description(),
            "s_SafePositionStatus",
        ),
    ]
    for index, (stage, delta_um) in enumerate(SAFE_POSITION_RELATIVE_MOVES, start=1):
        before_var = f"d_SafeBefore{index}Um"
        after_var = f"d_SafeAfter{index}Um"
        statements.append(query_single_stage(stage, before_var))
        statements.extend(move_stage_relative(stage, delta_um, "d_Vel_Align_Medium"))
        statements.append(query_single_stage(stage, after_var))
        payload = base_payload(
            "validate_safe_position_relative_move",
            stage=stage,
            requested_delta_um=delta_um,
            tolerance_um=1.0,
        )
        statements.extend(
            [
                *build_json(payload, [("before_um", before_var), ("after_um", after_var)], "s_PythonInputJson"),
                tmpython("CleanroomWorkflowStep"),
                display("s_PythonResultJson"),
                *parse_ok("L_Error_Python"),
            ]
        )
    statements.extend(success(sequence_name, "Both cleanroom arms and balls reached the requested relative safe position."))
    statements.extend(common_errors())
    statements.extend(end())
    return document(
        sequence_name,
        statements,
        "Guarded manual relative safe-position move in the displayed Y1/X1/Z1/Y2/X2/Z2 order; "
        "every displacement receives a fresh readback check.",
    )


def query_single_stage(stage: str, variable: str) -> str:
    return statement("QueryStage", "Stage", params=[
        param("Stage", "String", "Input", string=stage),
        param("Query", "Enum Word", "Input", string="Absolute"),
        param("Position [um]", "DBL", "Output", variable=variable),
        param("Message", "String", "Output", variable="s_QueryStageMessage"),
    ])


def query_camera_y(variable: str) -> str:
    """Single-axis QueryStage -- same statement/params as query_stage(), one axis.

    Not the 10-axis query_stage() loop: this sequence only cares about the
    focus axis, and querying the other nine every loop iteration would just
    add time with no purpose.
    """

    return query_single_stage(AUTOFOCUS_FOCUS_STAGE, variable)


def autofocus_sequence() -> str:
    """Manual five-position autofocus entry point."""

    sequence_name = "SUB_CleanroomAutofocus_Guarded"

    start_payload = {
        "schema_version": AUTOFOCUS_SCHEMA_VERSION,
        "command": "autofocus_start",
        "state_path": AUTOFOCUS_STATE_PATH,
        "output_path": AUTOFOCUS_RESULT_PATH,
        "image_path": IMAGE_PATH,
    }
    statements = [
        *start(sequence_name),
        *stage_check("L_Error_Fiducial"),
        *get_velocities("camera"),
        *display_literal(
            "Cleanroom autofocus: draw the scoring box, then scan five Camera_Y "
            "positions per window with no prompt between samples.",
            "s_AutofocusStatus",
        ),
        query_camera_y("d_CurrentCameraYUm"),
        grab(),
        imaq_write(),
        *build_json(start_payload, [("current_camera_y_um", "d_CurrentCameraYUm")], "s_PythonInputJson"),
        tmpython(AUTOFOCUS_CLASS, module=AUTOFOCUS_MODULE),
        display("s_PythonResultJson"),
        *parse_ok("L_Error_Python", expected_schema_version=AUTOFOCUS_SCHEMA_VERSION),
        json_get("String", "action", "s_AutofocusAction"),
        json_get("Numeric", "move_count", "d_AutofocusMoveCount"),
        ifnum("d_AutofocusMoveCount", "=", "0.0"),
        goto("L_Autofocus_Manual_StartAction"),
        goto("L_Error_MoveCount"),
        label("L_Autofocus_Manual_StartAction"),
        ifstring("s_AutofocusAction", "=", "cancelled"),
        goto("L_Success"),
        ifstring("s_AutofocusAction", "<>", "loop"),
        goto("L_Error_Python"),
        *autofocus_loop_statements("Manual", done_label="L_Success", error_label="L_Error_Python"),
        *success(sequence_name, "Autofocus session complete."),
        *common_errors(),
        *end(),
    ]
    return document(
        sequence_name,
        statements,
        "Guarded five-position autofocus with measured-best repositioning and review only for genuine uncertainty.",
    )


def optical_alignment_sequence(
    *,
    sequence_name: str = "SUB_CleanroomOpticalAlignment_Guarded",
    schema_version: int = OPTICAL_ALIGNMENT_SCHEMA_VERSION,
    state_path: str = OPTICAL_ALIGNMENT_STATE_PATH,
    result_path: str = OPTICAL_ALIGNMENT_RESULT_PATH,
    evidence_root: str = OPTICAL_ALIGNMENT_EVIDENCE_ROOT,
    module: str = OPTICAL_ALIGNMENT_MODULE,
    class_name: str = OPTICAL_ALIGNMENT_CLASS,
    allowed_stages: frozenset[str] = OPTICAL_ALIGNMENT_STAGES,
    intro_text: str = (
        "Standalone post-placement optical alignment: select one of seven shared "
        "optimizers and draw the grating-light box before any optical-stage motion."
    ),
    document_text: str = (
        "Standalone post-placement, operator-gated four-dimensional Z1/Y1/Z2/Y2 "
        "grating-luminosity maximization with a shared algorithm registry and UI."
    ),
    analog_readbacks_per_frame: bool = False,
    completed_frame_action: str = "sample_recorded",
    done_message: str = "Standalone optical alignment ended at the best confirmed pose.",
    cancelled_message: str = "Standalone optical alignment cancelled; post-placement pose restored.",
) -> str:
    """Generate a guarded standalone four-axis Z/Y optical optimizer."""

    start_payload = {
        "schema_version": schema_version,
        "command": "start_session",
        "state_path": state_path,
        "output_path": result_path,
        "evidence_root_dir": evidence_root,
        "image_path": IMAGE_PATH,
    }
    next_payload = {
        "schema_version": schema_version,
        "command": "next_operation",
        "state_path": state_path,
        "output_path": result_path,
    }
    record_move_payload = {
        "schema_version": schema_version,
        "command": "record_move",
        "state_path": state_path,
        "output_path": result_path,
    }
    record_frame_payload = {
        "schema_version": schema_version,
        "command": "record_frame",
        "state_path": state_path,
        "output_path": result_path,
        "image_path": IMAGE_PATH,
    }
    loop_label = "L_Optical_Loop"
    move_label = "L_Optical_Move"
    capture_label = "L_Optical_Capture"
    after_move_label = "L_Optical_AfterMove"
    after_frame_label = "L_Optical_AfterFrame"
    done_label = "L_Optical_Done"
    cancelled_label = "L_Optical_Cancelled"
    stage_order = (
        "Align_Z1",
        "Align_Y1",
        "Align_Z2",
        "Align_Y2",
    )
    if frozenset(stage_order) != frozenset(allowed_stages):
        raise RuntimeError("generator optical stage order drifted from the Python allowlist")

    capture_readback_statements: list[str] = []
    capture_numeric_fields = numeric_fields(flat_fields("Optical"))
    if analog_readbacks_per_frame:
        for line, suffix, value_key, last_change_key in MANUAL_SAVE_ANALOG_READBACKS:
            value_variable = f"d_OpticalEvaluation{suffix}"
            last_change_variable = f"d_OpticalEvaluation{suffix}LastChangeTime"
            capture_readback_statements.append(
                get_analog_out(line, value_variable, last_change_variable)
            )
            capture_numeric_fields.extend(
                [
                    (value_key, value_variable),
                    (last_change_key, last_change_variable),
                ]
            )

    statements = [
        *start(sequence_name),
        *stage_check("L_Error_Fiducial"),
        *get_velocities("align"),
        *display_literal(
            intro_text,
            "s_OpticalStatus",
        ),
        *query_stage("Optical"),
        grab(),
        imaq_write(),
        *build_json(start_payload, numeric_fields(flat_fields("Optical")), "s_PythonInputJson"),
        tmpython(class_name, module=module),
        display("s_PythonResultJson"),
        *parse_ok("L_Error_Python", expected_schema_version=schema_version),
        json_get("String", "action", "s_OpticalAction"),
        json_get("Numeric", "move_count", "d_OpticalMoveCount"),
        ifnum("d_OpticalMoveCount", "=", "0.0"),
        goto("L_Optical_StartAction"),
        goto("L_Error_MoveCount"),
        label("L_Optical_StartAction"),
        ifstring("s_OpticalAction", "=", "loop"),
        goto(loop_label),
        ifstring("s_OpticalAction", "=", "cancelled"),
        goto(cancelled_label),
        goto("L_Error_Python"),
        label(loop_label),
        *query_stage("Optical"),
        *build_json(next_payload, numeric_fields(flat_fields("Optical")), "s_PythonInputJson"),
        tmpython(class_name, module=module),
        display("s_PythonResultJson"),
        *parse_ok("L_Error_Python", expected_schema_version=schema_version),
        json_get("String", "action", "s_OpticalAction"),
        json_get("Numeric", "move_count", "d_OpticalMoveCount"),
        ifstring("s_OpticalAction", "=", "move"),
        goto("L_Optical_ValidateMove"),
        ifstring("s_OpticalAction", "=", "capture"),
        goto("L_Optical_ValidateNoMove"),
        ifstring("s_OpticalAction", "=", "complete"),
        goto("L_Optical_ValidateDone"),
        ifstring("s_OpticalAction", "=", "cancelled"),
        goto("L_Optical_ValidateCancelled"),
        goto("L_Error_Python"),
        ifnum("d_OpticalMoveCount", "=", "1.0", label="L_Optical_ValidateMove"),
        goto(move_label),
        goto("L_Error_MoveCount"),
        ifnum("d_OpticalMoveCount", "=", "0.0", label="L_Optical_ValidateNoMove"),
        goto(capture_label),
        goto("L_Error_MoveCount"),
        ifnum("d_OpticalMoveCount", "=", "0.0", label="L_Optical_ValidateDone"),
        goto(done_label),
        goto("L_Error_MoveCount"),
        ifnum("d_OpticalMoveCount", "=", "0.0", label="L_Optical_ValidateCancelled"),
        goto(cancelled_label),
        goto("L_Error_MoveCount"),
        json_get("String", "stage1", "s_OpticalMoveStage", label=move_label),
        json_get("Numeric", "target1_um", "d_OpticalMoveTargetUm"),
    ]
    for stage in stage_order:
        statements.extend(
            [
                ifstring("s_OpticalMoveStage", "=", stage),
                goto(f"L_Optical_Move_{stage}"),
            ]
        )
    statements.append(goto("L_Error_Stage"))
    for stage in stage_order:
        statements.append(label(f"L_Optical_Move_{stage}"))
        # Keep the stage literal in MoveStage so the generated artifact and
        # preflight both independently enforce the four-axis Z/Y allowlist.
        statements.extend(
            move_stage_target_variable_wait_only(
                stage, "d_OpticalMoveTargetUm", "d_Vel_Align_Medium"
            )
        )
        statements.append(goto(after_move_label))
    statements.extend(
        [
            label(after_move_label),
            *query_stage("Optical"),
            *build_json(
                record_move_payload,
                numeric_fields(flat_fields("Optical")),
                "s_PythonInputJson",
            ),
            tmpython(class_name, module=module),
            display("s_PythonResultJson"),
            *parse_ok("L_Error_Python", expected_schema_version=schema_version),
            json_get("String", "action", "s_OpticalAction"),
            json_get("Numeric", "move_count", "d_OpticalMoveCount"),
            ifnum("d_OpticalMoveCount", "=", "0.0"),
            goto("L_Optical_ValidateMoveRecorded"),
            goto("L_Error_MoveCount"),
            ifstring("s_OpticalAction", "=", "move_recorded", label="L_Optical_ValidateMoveRecorded"),
            goto(loop_label),
            goto("L_Error_Python"),
            label(capture_label),
            *capture_readback_statements,
            grab(),
            imaq_write(),
            *query_stage("Optical"),
            *build_json(
                record_frame_payload,
                capture_numeric_fields,
                "s_PythonInputJson",
            ),
            tmpython(class_name, module=module),
            display("s_PythonResultJson"),
            *parse_ok("L_Error_Python", expected_schema_version=schema_version),
            json_get("String", "action", "s_OpticalAction"),
            json_get("Numeric", "move_count", "d_OpticalMoveCount"),
            ifnum("d_OpticalMoveCount", "=", "0.0"),
            goto(after_frame_label),
            goto("L_Error_MoveCount"),
            ifstring("s_OpticalAction", "=", "frame_recorded", label=after_frame_label),
            goto(loop_label),
            ifstring("s_OpticalAction", "=", completed_frame_action),
            goto(loop_label),
            goto("L_Error_Python"),
            *success(
                sequence_name,
                done_message,
                label_name=done_label,
            ),
            *success(
                sequence_name,
                cancelled_message,
                label_name=cancelled_label,
            ),
            *common_errors(),
            *end(),
        ]
    )
    return document(
        sequence_name,
        statements,
        document_text,
    )


def optical_evaluation_sequence() -> str:
    """Generate the separate operator-run common/differential profile scan."""

    return optical_alignment_sequence(
        sequence_name="SUB_CleanroomOpticalOptimizationEvaluation_Guarded",
        schema_version=OPTICAL_EVALUATION_SCHEMA_VERSION,
        state_path=OPTICAL_EVALUATION_STATE_PATH,
        result_path=OPTICAL_EVALUATION_RESULT_PATH,
        evidence_root=OPTICAL_EVALUATION_EVIDENCE_ROOT,
        module=OPTICAL_EVALUATION_MODULE,
        class_name=OPTICAL_EVALUATION_CLASS,
        allowed_stages=OPTICAL_EVALUATION_STAGES,
        intro_text=(
            "Standalone measured optical-profile evaluation: confirm the current good "
            "alignment, enter common/differential scan ranges, and draw the grating ROI "
            "before any optical-stage motion."
        ),
        document_text=(
            "Guarded operator-run Z/Y common and differential camera-score profile scan "
            "with three frames per placement, live setting readbacks, visual Gaussian and "
            "quadratic diagnostics, and restoration to the starting pose."
        ),
        analog_readbacks_per_frame=True,
        completed_frame_action="placement_recorded",
        done_message="Optical profile evaluation complete; original starting pose restored.",
        cancelled_message="Optical profile evaluation cancelled; original starting pose restored.",
    )


def autofocus_loop_statements(
    prefix: str,
    *,
    done_label: str,
    error_label: str,
) -> list[str]:
    """Emit a complete five-sample adaptive loop after autofocus_start succeeds."""

    safe = safe_id(prefix)
    step_label = f"L_Autofocus_{safe}_Step"
    analyze_label = f"L_Autofocus_{safe}_Analyze"
    move_best_label = f"L_Autofocus_{safe}_MoveBest"
    review_label = f"L_Autofocus_{safe}_Review"
    validate_target_label = f"L_Autofocus_{safe}_ValidateTarget"
    apply_target_label = f"L_Autofocus_{safe}_ApplyTarget"
    record_action_label = f"L_Autofocus_{safe}_RecordAction"
    validate_best_move_label = f"L_Autofocus_{safe}_ValidateBestMove"
    validate_no_best_move_label = f"L_Autofocus_{safe}_ValidateNoBestMove"
    review_action_label = f"L_Autofocus_{safe}_ReviewAction"
    next_target_payload = {
        "schema_version": AUTOFOCUS_SCHEMA_VERSION,
        "command": "autofocus_next_target",
        "state_path": AUTOFOCUS_STATE_PATH,
        "output_path": AUTOFOCUS_RESULT_PATH,
    }
    record_payload = {
        "schema_version": AUTOFOCUS_SCHEMA_VERSION,
        "command": "autofocus_record_step",
        "state_path": AUTOFOCUS_STATE_PATH,
        "output_path": AUTOFOCUS_RESULT_PATH,
        "image_path": IMAGE_PATH,
    }
    analyze_payload = {
        "schema_version": AUTOFOCUS_SCHEMA_VERSION,
        "command": "autofocus_batch_review",
        "state_path": AUTOFOCUS_STATE_PATH,
        "output_path": AUTOFOCUS_RESULT_PATH,
    }
    review_payload = {
        "schema_version": AUTOFOCUS_SCHEMA_VERSION,
        "command": "autofocus_window_review",
        "state_path": AUTOFOCUS_STATE_PATH,
        "output_path": AUTOFOCUS_RESULT_PATH,
        "image_path": IMAGE_PATH,
    }
    return [
        label(step_label),
        *build_json(next_target_payload, [], "s_PythonInputJson"),
        tmpython(AUTOFOCUS_CLASS, module=AUTOFOCUS_MODULE),
        display("s_PythonResultJson"),
        *parse_ok(error_label, expected_schema_version=AUTOFOCUS_SCHEMA_VERSION),
        json_get("String", "action", "s_AutofocusAction"),
        json_get("Numeric", "move_count", "d_AutofocusMoveCount"),
        ifstring("s_AutofocusAction", "=", "move"),
        goto(validate_target_label),
        goto(error_label),
        ifnum("d_AutofocusMoveCount", "=", "1.0", label=validate_target_label),
        goto(apply_target_label),
        goto("L_Error_MoveCount"),
        json_get("Numeric", "target_camera_y_um", "d_TargetCameraYUm", label=apply_target_label),
        *move_stage_target_variable(AUTOFOCUS_FOCUS_STAGE, "d_TargetCameraYUm", "d_Vel_Camera_Medium"),
        delay_ms(AUTOFOCUS_SETTLE_DELAY_MS),
        query_camera_y("d_CurrentCameraYUm"),
        grab(),
        imaq_write(),
        *build_json(
            record_payload,
            [
                ("current_camera_y_um", "d_CurrentCameraYUm"),
                ("commanded_camera_y_um", "d_TargetCameraYUm"),
            ],
            "s_PythonInputJson",
        ),
        tmpython(AUTOFOCUS_CLASS, module=AUTOFOCUS_MODULE),
        display("s_PythonResultJson"),
        *parse_ok(error_label, expected_schema_version=AUTOFOCUS_SCHEMA_VERSION),
        json_get("String", "action", "s_AutofocusAction"),
        json_get("Numeric", "move_count", "d_AutofocusMoveCount"),
        ifnum("d_AutofocusMoveCount", "=", "0.0"),
        goto(record_action_label),
        goto("L_Error_MoveCount"),
        label(record_action_label),
        ifstring("s_AutofocusAction", "=", "continue_batch"),
        goto(step_label),
        ifstring("s_AutofocusAction", "=", "batch_ready"),
        goto(analyze_label),
        goto(error_label),
        label(analyze_label),
        *build_json(analyze_payload, [], "s_PythonInputJson"),
        tmpython(AUTOFOCUS_CLASS, module=AUTOFOCUS_MODULE),
        display("s_PythonResultJson"),
        *parse_ok(error_label, expected_schema_version=AUTOFOCUS_SCHEMA_VERSION),
        json_get("String", "action", "s_AutofocusAction"),
        json_get("Numeric", "move_count", "d_AutofocusMoveCount"),
        ifstring("s_AutofocusAction", "=", "move_to_best"),
        goto(validate_best_move_label),
        ifstring("s_AutofocusAction", "=", "review_without_move"),
        goto(validate_no_best_move_label),
        goto(error_label),
        ifnum("d_AutofocusMoveCount", "=", "1.0", label=validate_best_move_label),
        goto(move_best_label),
        goto("L_Error_MoveCount"),
        ifnum("d_AutofocusMoveCount", "=", "0.0", label=validate_no_best_move_label),
        goto(review_label),
        goto("L_Error_MoveCount"),
        json_get("Numeric", "target_camera_y_um", "d_TargetCameraYUm", label=move_best_label),
        *move_stage_target_variable(AUTOFOCUS_FOCUS_STAGE, "d_TargetCameraYUm", "d_Vel_Camera_Medium"),
        delay_ms(AUTOFOCUS_SETTLE_DELAY_MS),
        query_camera_y("d_CurrentCameraYUm"),
        label(review_label),
        *build_json(
            review_payload,
            [("current_camera_y_um", "d_CurrentCameraYUm")],
            "s_PythonInputJson",
        ),
        tmpython(AUTOFOCUS_CLASS, module=AUTOFOCUS_MODULE),
        display("s_PythonResultJson"),
        *parse_ok(error_label, expected_schema_version=AUTOFOCUS_SCHEMA_VERSION),
        json_get("String", "action", "s_AutofocusAction"),
        json_get("Numeric", "move_count", "d_AutofocusMoveCount"),
        ifnum("d_AutofocusMoveCount", "=", "0.0"),
        goto(review_action_label),
        goto("L_Error_MoveCount"),
        label(review_action_label),
        ifstring("s_AutofocusAction", "=", "continue"),
        goto(step_label),
        ifstring("s_AutofocusAction", "=", "session_complete"),
        goto(done_label),
        ifstring("s_AutofocusAction", "=", "cancelled_after_move"),
        goto(error_label),
        goto(error_label),
    ]


def target_workflow_statements(target: str) -> list[str]:
    """Return the shared entry/capture/transition block used by all workflows."""

    is_ball_1 = target == "ball_1"
    entry_transition = "1.2.0" if is_ball_1 else "5.2.0"
    captures = CAPTURE_ORDER_BY_TARGET[target]
    coarse_transition = "2.2.0" if is_ball_1 else "6.2.0"
    rise_transition = "4.1.0" if is_ball_1 else "8.1.0"
    after_entry_label = f"L_AfterEntry_{target}"
    entry_continue_label = f"L_Entry_{target}_ContinueWithMoves"
    statements: list[str] = []
    statements.extend(query_stage("Current"))
    statements.extend(call_python_for_moves(
        base_payload("next_entry_move", target=target),
        "CleanroomWorkflowStep",
        "L_Error_Python",
        after_entry_label,
        "Current",
        entry_continue_label,
    ))
    statements.extend(apply_returned_moves(f"entry_{target}", entry_transition))
    statements.append(label(after_entry_label))
    for capture_id in captures[:4]:
        statements.extend(capture_block(capture_id))
    statements.extend(transition_block(coarse_transition))
    statements.extend(capture_block(captures[4]))
    for capture_id in captures[5:9]:
        statements.extend(capture_block(capture_id))
    statements.extend(transition_block(rise_transition))
    for capture_id in captures[9:]:
        statements.extend(capture_block(capture_id))
    if is_ball_1:
        statements.extend(transition_block("4.2.0"))
    statements.extend(call_python_no_move(base_payload("mark_workflow_ready", target=target), "CleanroomWorkflowStep", "L_Error_Python"))
    return statements


def ball_workflow_sequence(target: str) -> str:
    is_ball_1 = target == "ball_1"
    sequence_name = "SUB_CleanroomBall1Workflow_Guarded" if is_ball_1 else "SUB_CleanroomBall2Workflow_Guarded"
    statements = start(sequence_name)
    statements.extend(stage_check("L_Error_Fiducial"))
    statements.extend(get_velocities("camera", "align"))
    statements.append(set_zoom_velocity())
    statements.extend(call_python_no_move(base_payload("require_active_run"), "CleanroomWorkflowStep", "L_Error_Python"))
    statements.extend(call_python_no_move(base_payload("require_calibration", target=target), "CleanroomWorkflowStep", "L_Error_Python"))
    statements.extend(target_workflow_statements(target))
    statements.extend(success(sequence_name, f"{target} canonical fine workflow is ready for final placement."))
    statements.extend(common_errors())
    statements.extend(end())
    return document(sequence_name, statements, f"Cleanroom guarded {target} workflow through fine top capture.")


def final_placement_statements() -> list[str]:
    statements: list[str] = []
    for transition_id in FINAL_PLACEMENT_TRANSITION_ORDER:
        statements.extend(transition_block(transition_id))
    statements.extend(query_stage("Current"))
    statements.extend(call_python_no_move(
        base_payload("final_ball_to_laser"), "CleanroomWorkflowStep", "L_Error_Python", position_prefix="Current"
    ))
    statements.append(write_file(f"{LOG_DIR}/cleanroom_final_ball_to_laser.json", "s_PythonResultJson", "b_FinalResultWritten"))
    # Derive the preview text from the constant so the displayed numbers can
    # never drift away from the numbers actually commanded below.
    statements.extend(
        display_literal(
            "Final inspection camera preview: "
            f"Camera X {FINAL_INSPECTION_CAMERA_POSE_UM['machine_x_um']:.3f}, "
            f"Camera Y {FINAL_INSPECTION_CAMERA_POSE_UM['machine_y_um']:.3f}, "
            f"Camera Z {FINAL_INSPECTION_CAMERA_POSE_UM['machine_z_um']:.3f}, "
            f"Zoom {FINAL_INSPECTION_CAMERA_POSE_UM['zoom_um']:.3f} um.",
            "s_FinalInspectionPose",
        )
    )
    for stage, key, velocity in (
        ("Camera_X", "machine_x_um", "d_Vel_Camera_Medium"),
        ("Camera_Z", "machine_z_um", "d_Vel_Camera_Medium"),
        ("Zoom", "zoom_um", "d_Vel_Zoom"),
        ("Camera_Y", "machine_y_um", "d_Vel_Camera_Medium"),
    ):
        statements.extend(move_stage(stage, float(FINAL_INSPECTION_CAMERA_POSE_UM[key]), velocity))
    statements.extend(query_stage("Current"))
    # Commissioned final-inspection lighting, then fresh readbacks so the
    # accepted image carries the values actually in force at the grab. There is
    # no Retake or Autofocus loop here, so this preset is applied exactly once.
    statements.extend(setting_statements(FINAL_INSPECTION_SETTINGS))
    statements.append(delay_ms(CAPTURE_SETTINGS_SETTLE_DELAY_MS))
    statements.extend(
        [
            get_analog_out("cam_12_ExpTime", "d_ActualExposure", "d_ActualExposureLastChangeTime"),
            get_analog_out("Illu_Coax", "d_ActualIlluCoax", "d_ActualIlluCoaxLastChangeTime"),
            get_analog_out("Illu_1", "d_ActualIllu1", "d_ActualIllu1LastChangeTime"),
            get_analog_out("Illu_2", "d_ActualIllu2", "d_ActualIllu2LastChangeTime"),
        ]
    )
    statements.append(grab())
    statements.append(imaq_write())
    statements.extend(
        call_python_no_move(
            base_payload("review_final_inspection", image_path=IMAGE_PATH),
            "CleanroomWorkflowStep",
            "L_Error_Python",
            position_prefix="Current",
        )
    )
    # Re-query every stage after the modal review. Completion is allowed only
    # when this fresh pose and the image hash still match what was accepted.
    statements.extend(query_stage("Current"))
    statements.extend(call_python_no_move(
        base_payload(
            "complete_run",
            transition_id="9.3.0",
            image_path=IMAGE_PATH,
            evidence_root_dir=EVIDENCE_ROOT,
        ),
        "CleanroomWorkflowStep",
        "L_Error_Python",
        position_prefix="Current",
    ))
    statements.append(write_file(f"{LOG_DIR}/cleanroom_complete_run.json", "s_PythonResultJson", "b_CompleteRunResultWritten"))
    return statements


def final_placement_sequence() -> str:
    sequence_name = "SUB_CleanroomFinalPlacement_BothBalls_Guarded"
    statements = start(sequence_name)
    statements.extend(stage_check("L_Error_Fiducial"))
    statements.extend(get_velocities("align", "camera"))
    statements.append(set_zoom_velocity())
    statements.extend(call_python_no_move(base_payload("require_active_run"), "CleanroomWorkflowStep", "L_Error_Python"))
    statements.extend(final_placement_statements())
    statements.extend(success(sequence_name, "Final placement and camera inspection complete: ball 2 first, then ball 1."))
    statements.extend(common_errors())
    statements.extend(end())
    return document(sequence_name, statements, "Final cleanroom placement onto the laser optical axis, then the fixed final camera/Zoom inspection pose.")


def combined_workflow_sequence() -> str:
    sequence_name = "SUB_CleanroomCombinedWorkflow_Guarded"
    statements = start(sequence_name)
    statements.extend(stage_check("L_Error_Fiducial"))
    statements.extend(get_velocities("camera", "align"))
    statements.append(set_zoom_velocity())
    statements.extend(call_python_no_move(base_payload("require_active_run"), "CleanroomWorkflowStep", "L_Error_Python"))
    for target in ("ball_1", "ball_2"):
        statements.extend(call_python_no_move(base_payload("require_calibration", target=target), "CleanroomWorkflowStep", "L_Error_Python"))
    statements.extend(target_workflow_statements("ball_1"))
    statements.extend(target_workflow_statements("ball_2"))
    statements.extend(final_placement_statements())
    statements.extend(success(
        sequence_name,
        "Combined Ball 1 then Ball 2 workflow, final placement, and final inspection complete.",
    ))
    statements.extend(common_errors())
    statements.extend(end())
    return document(
        sequence_name,
        statements,
        "Primary cleanroom workflow: Ball 1 R/B, Ball 1 +500 um Z park, Ball 2 R/B, then existing Ball 2 to Ball 1 final placement and inspection.",
    )


def capture_block(
    capture_id: str,
) -> list[str]:
    contract_settings = settings_for_capture(capture_id)
    settings = settings_for_capture_command(capture_id)
    safe = safe_id(capture_id)
    position_id = str(CAPTURE_SPECS[capture_id]["position_id"])
    payload = base_payload(
        "record_capture",
        capture_id=capture_id,
        image_path=IMAGE_PATH,
        roi_output_path=f"{LOG_DIR}/cleanroom_{safe}_reviewed_roles.json",
        review_session_output_path=f"{LOG_DIR}/cleanroom_{safe}_review_session.json",
        result_output_path=f"{LOG_DIR}/cleanroom_{safe}_record_capture_result.json",
        evidence_root_dir=EVIDENCE_ROOT,
        camera_settings=contract_settings,
        commanded_setting_keys=[
            key for key in ("exposure", "Illu_Coax", "Illu_1", "Illu_2")
            if key in settings
        ],
        required_setting_readback_keys=["exposure", "Illu_Coax", "Illu_1", "Illu_2"],
    )
    payload["retake_role_seeds_path"] = f"{LOG_DIR}/cleanroom_{safe}_retake_role_seeds.json"
    settings_commanded_var = f"d_Capture{safe}SettingsCommanded"
    preset_label = f"L_Capture_{safe}_Preset"
    acquire_label = f"L_Capture_{safe}_Acquire"
    reacquire_label = f"L_Capture_{safe}_Reacquire"
    statements: list[str] = []
    # Camera/Zoom setup happens once before the preset label. The capture
    # lighting preset is applied only on the way into the first image: Retake,
    # post-autofocus recapture, and the autofocus-failure retake all re-enter at
    # the acquire label so the operator's live settings survive untouched.
    target_kind = str(CAPTURE_SPECS[capture_id].get("target_kind") or "")
    if target_kind == "ball":
        # The B review inherits the paired R capture's live Camera X/Z and
        # Zoom. Its only permitted motion is the existing Camera-Y autofocus
        # that starts from the visible review UI below.
        pass
    elif capture_id in LIVE_POSE_ONLY_CAPTURE_IDS:
        # The split coarse-side step is at the exact live top-step pose. It may
        # later run popup-confirmed Camera_Y autofocus, but introduces no setup
        # Camera_X/Z/Y, Zoom, or tower motion of its own.
        pass
    else:
        if capture_id in CAMERA_CENTERING_SOURCE_BY_DESTINATION:
            statements.extend(camera_centering_statements(capture_id))
        statements.extend(
            camera_move_statements(
                position_id,
                settings,
                capture_id=capture_id,
                include_lateral=capture_id not in CAMERA_CENTERING_SOURCE_BY_DESTINATION,
                include_settings=False,
            )
        )
    statements.append(label(preset_label))
    statements.extend(setting_statements(settings))
    statements.append(delay_ms(CAPTURE_SETTINGS_SETTLE_DELAY_MS))
    statements.append(set_num(settings_commanded_var, "1"))
    statements.append(label(acquire_label))
    statements.extend(display_literal(f"Capture {capture_id}. Retake keeps the lighting currently selected by the operator and only takes a fresh readback, QueryStage, and image grab without camera/tower motion.", f"s_Capture{safe}Status"))
    statements.extend(
        [
            get_analog_out("cam_12_ExpTime", "d_ActualExposure", "d_ActualExposureLastChangeTime"),
            get_analog_out("Illu_Coax", "d_ActualIlluCoax", "d_ActualIlluCoaxLastChangeTime"),
            get_analog_out("Illu_1", "d_ActualIllu1", "d_ActualIllu1LastChangeTime"),
            get_analog_out("Illu_2", "d_ActualIllu2", "d_ActualIllu2LastChangeTime"),
        ]
    )
    statements.extend(query_stage("Before"))
    statements.append(grab())
    statements.extend(query_stage("After"))
    statements.append(imaq_write())
    capture_fields = flat_fields("Before") + flat_fields("After") + [
        ("actual_exposure", "d_ActualExposure"),
        ("actual_Illu_Coax", "d_ActualIlluCoax"),
        ("actual_Illu_1", "d_ActualIllu1"),
        ("actual_Illu_2", "d_ActualIllu2"),
        ("settings_commanded_this_acquisition", settings_commanded_var),
    ]
    statements.extend(build_json(payload, numeric_fields(capture_fields), "s_PythonInputJson"))
    statements.append(write_file(f"{LOG_DIR}/cleanroom_{safe}_capture_input.json", "s_PythonInputJson", f"b_Capture{safe}InputWritten"))
    statements.append(tmpython("CleanroomVisionReviewStep"))
    statements.append(display("s_PythonResultJson"))
    statements.append(write_file(f"{LOG_DIR}/cleanroom_{safe}_capture_result.json", "s_PythonResultJson", f"b_Capture{safe}ResultWritten"))
    autofocus_start_label = f"L_Capture_{safe}_AutofocusStart"
    capture_done_label = f"L_Capture_{safe}_Done"
    statements.extend(
        parse_ok_allow_retake(
            "L_Error_Python",
            reacquire_label,
            autofocus_start_label if autofocus_review_capture(capture_id) else None,
        )
    )
    statements.append(json_get("String", "evidence_warning", f"s_Capture{safe}EvidenceWarning"))
    statements.append(ifstring(f"s_Capture{safe}EvidenceWarning", "=", ""))
    statements.append(goto(f"L_Capture_{safe}_EvidenceDone"))
    statements.append(display(f"s_Capture{safe}EvidenceWarning"))
    statements.append(label(f"L_Capture_{safe}_EvidenceDone"))
    statements.append(goto(capture_done_label))
    # Reached only by goto. Every repeat acquisition passes through here so the
    # evidence records that this grab commanded no lighting of its own.
    statements.append(label(reacquire_label))
    statements.append(set_num(settings_commanded_var, "0"))
    statements.append(goto(acquire_label))
    if autofocus_review_capture(capture_id):
        autofocus_failure_retake_label = f"L_Capture_{safe}_AutofocusFailureRetake"
        start_payload = {
            "schema_version": AUTOFOCUS_SCHEMA_VERSION,
            "command": "autofocus_start",
            "state_path": AUTOFOCUS_STATE_PATH,
            "output_path": AUTOFOCUS_RESULT_PATH,
            "image_path": IMAGE_PATH,
            "capture_id": capture_id,
            "evidence_root_dir": f"{EVIDENCE_ROOT}/autofocus",
        }
        # Autofocus inherits whatever lighting is live. It must not reissue the
        # capture preset, or it would discard the operator's own adjustment.
        statements.append(label(autofocus_start_label))
        statements.append(json_get("Numeric", "roi_x1", "d_AutofocusRoiX1"))
        statements.append(json_get("Numeric", "roi_y1", "d_AutofocusRoiY1"))
        statements.append(json_get("Numeric", "roi_x2", "d_AutofocusRoiX2"))
        statements.append(json_get("Numeric", "roi_y2", "d_AutofocusRoiY2"))
        statements.append(query_camera_y("d_CurrentCameraYUm"))
        statements.extend(
            build_json(
                start_payload,
                [
                    ("current_camera_y_um", "d_CurrentCameraYUm"),
                    ("roi_x1", "d_AutofocusRoiX1"),
                    ("roi_y1", "d_AutofocusRoiY1"),
                    ("roi_x2", "d_AutofocusRoiX2"),
                    ("roi_y2", "d_AutofocusRoiY2"),
                ],
                "s_PythonInputJson",
            )
        )
        statements.append(tmpython(AUTOFOCUS_CLASS, module=AUTOFOCUS_MODULE))
        statements.append(display("s_PythonResultJson"))
        statements.extend(
            parse_ok(
                autofocus_failure_retake_label,
                expected_schema_version=AUTOFOCUS_SCHEMA_VERSION,
            )
        )
        statements.append(json_get("String", "action", "s_AutofocusAction"))
        statements.append(json_get("Numeric", "move_count", "d_AutofocusMoveCount"))
        statements.append(ifnum("d_AutofocusMoveCount", "=", "0.0"))
        statements.append(goto(f"L_Capture_{safe}_AutofocusStartAction"))
        statements.append(goto("L_Error_MoveCount"))
        statements.append(label(f"L_Capture_{safe}_AutofocusStartAction"))
        statements.append(ifstring("s_AutofocusAction", "=", "loop"))
        statements.append(goto(f"L_Autofocus_Capture_{safe}_Step"))
        statements.append(goto(autofocus_failure_retake_label))
        statements.extend(
            autofocus_loop_statements(
                f"Capture_{safe}",
                done_label=reacquire_label,
                error_label=autofocus_failure_retake_label,
            )
        )
        statements.append(label(autofocus_failure_retake_label))
        statements.extend(
            display_literal(
                f"Autofocus for {capture_id} did not complete normally after Camera_Y motion; "
                "discarding the stale frame and forcing a fresh same-ID retake.",
                f"s_Autofocus{safe}FailureStatus",
            )
        )
        statements.append(goto(reacquire_label))
    statements.append(label(capture_done_label))
    return statements


def autofocus_review_capture(capture_id: str) -> bool:
    """Return whether this R or B review offers the autofocus-and-retake path."""

    return bool(CAPTURE_FOCUS_POLICY[capture_id]["enabled"])


def camera_centering_statements(capture_id: str) -> list[str]:
    """Load one remembered absolute Camera_X/Z target before zoom setup."""

    safe = safe_id(capture_id)
    validate_count_label = f"L_CameraCenter_{safe}_ValidateCount"
    apply_label = f"L_CameraCenter_{safe}_Apply"
    payload = base_payload("next_camera_center_move", capture_id=capture_id)
    statements: list[str] = []
    statements.extend(query_stage("Current"))
    statements.extend(build_json(payload, numeric_fields(flat_fields("Current")), "s_PythonInputJson"))
    statements.append(tmpython("CleanroomWorkflowStep"))
    statements.append(display("s_PythonResultJson"))
    statements.append(
        write_file(
            f"{LOG_DIR}/cleanroom_{safe}_camera_center_result.json",
            "s_PythonResultJson",
            f"b_CameraCenter{safe}ResultWritten",
        )
    )
    statements.extend(parse_ok("L_Error_Python"))
    statements.append(json_get("String", "action", "s_CameraCenterAction"))
    statements.append(ifstring("s_CameraCenterAction", "=", "camera_center_move_requested"))
    statements.append(goto(validate_count_label))
    statements.append(goto("L_Error_Python"))
    statements.append(json_get("Numeric", "move_count", "d_CameraCenterMoveCount", label=validate_count_label))
    statements.append(ifnum("d_CameraCenterMoveCount", "=", "2.0"))
    statements.append(goto(apply_label))
    statements.append(goto("L_Error_MoveCount"))
    statements.append(json_get("Numeric", "target_camera_x_um", "d_CameraCenterXUm", label=apply_label))
    statements.append(json_get("Numeric", "target_camera_z_um", "d_CameraCenterZUm"))
    statements.extend(move_stage_target_variable("Camera_X", "d_CameraCenterXUm", "d_Vel_Camera_Medium"))
    statements.extend(move_stage_target_variable("Camera_Z", "d_CameraCenterZUm", "d_Vel_Camera_Medium"))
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
    allowed_stages = returned_move_stage_allowlist(transition_id)
    for index in range(1, 5):
        next_label = f"L_{context}_{safe_id(transition_id)}_MaybeMove{index + 1}" if index < 4 else f"L_{context}_{safe_id(transition_id)}_AppliedAll"
        parse_label = f"L_{context}_{safe_id(transition_id)}_ParseMove{index}"
        approved_stage_label = f"L_{context}_{safe_id(transition_id)}_Move{index}StageApproved"
        statements.append(ifnum("d_MoveCount", ">=", f"{index}.0", label=f"L_{context}_{safe_id(transition_id)}_MaybeMove{index}"))
        statements.append(goto(parse_label))
        statements.append(goto(next_label))
        statements.append(json_get("String", f"stage{index}", f"s_MoveStage{index}", label=parse_label, source_var="s_MovesResponseJson"))
        statements.append(json_get("Numeric", f"target{index}_um", f"d_Target{index}Um", source_var="s_MovesResponseJson"))
        # Python proposes; YASE independently rejects stages outside the active
        # tower. The operator deliberately started this guarded sequence, so
        # validated moves execute without a YASE modal.
        for stage in allowed_stages:
            statements.append(ifstring(f"s_MoveStage{index}", "=", stage))
            statements.append(goto(approved_stage_label))
        statements.append(goto("L_Error_Stage"))
        statements.append(label(approved_stage_label))
        statements.extend(move_stage_variable(f"s_MoveStage{index}", f"d_Target{index}Um", "d_Vel_Align_Medium"))
        statements.extend(query_stage("AfterMove"))
        payload = base_payload("record_applied_move", transition_id=transition_id)
        payload["stage"] = f"__STAGE_VAR_{index}__"
        fields = flat_fields("AfterMove")
        statements.extend(build_json_with_string_vars(payload, [("stage", f"s_MoveStage{index}")], numeric_fields(fields), "s_PythonInputJson"))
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
    statements.append(json_get("String", "action", "s_NextAction", source_var="s_MovesResponseJson"))
    statements.append(json_get("Numeric", "move_count", "d_MoveCount", source_var="s_MovesResponseJson"))
    validate_complete_label = f"{continue_label}_ValidateComplete"
    validate_entry_label = f"{continue_label}_ValidateEntry"
    validate_move_label = f"{continue_label}_ValidateMove"
    statements.append(ifstring("s_NextAction", "=", "transition_complete"))
    statements.append(goto(validate_complete_label))
    statements.append(ifstring("s_NextAction", "=", "entry_move_requested"))
    statements.append(goto(validate_entry_label))
    statements.append(ifstring("s_NextAction", "=", "move_requested"))
    statements.append(goto(validate_move_label))
    statements.append(goto(error_label))
    statements.append(ifnum("d_MoveCount", "=", "0.0", label=validate_complete_label))
    statements.append(goto(done_label))
    statements.append(goto("L_Error_MoveCount"))
    statements.append(ifnum("d_MoveCount", "=", "4.0", label=validate_entry_label))
    statements.append(goto(continue_label))
    statements.append(goto("L_Error_MoveCount"))
    statements.append(ifnum("d_MoveCount", "=", "1.0", label=validate_move_label))
    statements.append(goto(continue_label))
    statements.append(goto("L_Error_MoveCount"))
    statements.append(label(continue_label))
    return statements


def returned_move_stage_allowlist(transition_id: str) -> tuple[str, str, str]:
    if transition_id == "1.2.0":
        target = "ball_1"
    elif transition_id == "5.2.0":
        target = "ball_2"
    else:
        target = str(TRANSITION_SPECS[transition_id]["target"])
    tower = TARGET_TOWER[target]
    stages = TOWER_AXIS_STAGES[tower]
    return stages["x"], stages["y"], stages["z"]


def settings_for_capture(capture_id: str) -> dict[str, Any]:
    data = DEFAULT_CLEANROOM_DATA
    override = data.get("capture_settings_overrides", {}).get(capture_id)
    if override:
        return dict(override)
    position_id = CAPTURE_SPECS[capture_id]["position_id"]
    return dict(data["stored_positions"][position_id]["camera_settings"])


def settings_for_capture_command(capture_id: str) -> dict[str, Any]:
    """Return the explicit deterministic setting set for one capture."""
    return settings_for_capture(capture_id)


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
        set_string_const(
            "Python returned malformed output or an unsupported cleanroom action.",
            "s_PythonStatus",
        ),
    ]


def success(sequence_name: str, message: str, *, label_name: str = "L_Success") -> list[str]:
    return [
        set_num("d_ErrorType", "0.0", label=label_name),
        set_string_const(message, "s_ErrorMessage"),
        goto("L_End"),
    ]


def common_errors() -> list[str]:
    return [
        *error_label("L_Error_Fiducial", "31.0", "Stages are not fiducialed. Aborted before cleanroom motion."),
        *python_error_label("L_Error_Python"),
        *error_label("L_Error_Timeout", "51.0", "Stage wait timed out after MoveStage."),
        *error_label("L_Error_Velocity", "61.0", "Velocity variable was not positive."),
        *error_label("L_Error_Stage", "71.0", "Python proposed a stage outside the active tower allowlist."),
        *error_label("L_Error_MoveCount", "91.0", "Python action and move_count did not match the YASE contract."),
    ]


def error_label(label_name: str, code: str, message: str) -> list[str]:
    return [
        set_num("d_ErrorType", code, label=label_name),
        set_string_const(message, "s_ErrorMessage"),
        goto("L_End"),
    ]


def python_error_label(label_name: str) -> list[str]:
    """Return Python's concise actionable status without weakening fail-closed flow."""

    return [
        set_num("d_ErrorType", "41.0", label=label_name),
        set_string("s_PythonStatus", out="s_ErrorMessage"),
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


def delay_ms(wait_time_ms: int) -> str:
    value = str(int(wait_time_ms))
    return statement(
        "Delay",
        "XSEQFlowControl",
        params=[param("Wait time [ms]", "U32", "Input", string=value, numeric=value)],
    )


def stage_check(error_label_name: str) -> list[str]:
    return [
        statement("StageCheckAllFiducialed", "Stage", params=[param("Fiducialed?", "Boolean", "Output", variable="b_StagesFiducialed")]),
        ifnum("b_StagesFiducialed", "=", "0.0"),
        goto(error_label_name),
    ]


def get_velocities(*used_groups: str) -> list[str]:
    """Read and validate only the configured velocities used by one sequence."""

    specs = {
        "camera": ("VelocityCameraMedium", "d_Vel_Camera_Medium"),
        "align": ("VelocityAlignMedium", "d_Vel_Align_Medium"),
        # Confirmed real (SEQ::SUB_SysReadVelocities' own parameter list), but
        # currently unused by any generated cleanroom sequence. The autofocus
        # sweep deliberately uses "camera" (medium) instead: COMMON_MISTAKES.md
        # #11's "slow for image-derived corrections" is about lateral
        # corrections close to the chip, whereas this is a sweep along the
        # camera's own focus axis away from the part, and the batch scan issues
        # 5 moves per operator prompt so slow speed costs real time with no
        # safety benefit.
        "camera_slow": ("VelocityCameraSlow", "d_Vel_Camera_Slow"),
    }
    statements: list[str] = []
    for group in used_groups:
        try:
            configured_name, yase_variable = specs[group]
        except KeyError as exc:
            raise ValueError(f"unsupported velocity group {group}") from exc
        statements.append(get_num_var(configured_name, yase_variable))
        statements.append(positive_velocity(yase_variable))
    return statements


def set_zoom_velocity() -> str:
    """Set the per-sequence Zoom move velocity without changing MainVelocity."""

    return set_num("d_Vel_Zoom", float_string(ZOOM_VELOCITY_UM_PER_S))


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
    for line in ILLUMINATION_LINES:
        if settings.get(line) is not None:
            result.append(set_analog(line, float(settings[line])))
    return result


def setting_readback_validation_statements(
    settings: dict[str, Any],
    error_label_name: str,
) -> list[str]:
    payload = base_payload(
        "validate_setting_readbacks",
        **{
            f"setpoint_{key}": float(settings[key])
            for key in ("exposure", "Illu_Coax", "Illu_1", "Illu_2")
            if settings.get(key) is not None
        },
    )
    statements = [
        get_analog_out("cam_12_ExpTime", "d_ActualExposure", "d_ActualExposureLastChangeTime"),
        get_analog_out("Illu_Coax", "d_ActualIlluCoax", "d_ActualIlluCoaxLastChangeTime"),
        get_analog_out("Illu_1", "d_ActualIllu1", "d_ActualIllu1LastChangeTime"),
        get_analog_out("Illu_2", "d_ActualIllu2", "d_ActualIllu2LastChangeTime"),
    ]
    statements.extend(
        build_json(
            payload,
            [
                ("actual_exposure", "d_ActualExposure"),
                ("actual_Illu_Coax", "d_ActualIlluCoax"),
                ("actual_Illu_1", "d_ActualIllu1"),
                ("actual_Illu_2", "d_ActualIllu2"),
            ],
            "s_PythonInputJson",
        )
    )
    statements.append(tmpython("CleanroomWorkflowStep"))
    statements.append(display("s_PythonResultJson"))
    statements.extend(parse_ok(error_label_name))
    return statements


def set_analog(line: str, value: float) -> str:
    return statement("SetAnalogOut", "IO", params=[
        param("Analog Line", "String", "Input", string=line),
        param("Value", "DBL", "Input", string=float_string(value), numeric=float_string(value)),
        param("LastChangeTime", "DBL", "Output", variable="d_SetAnalogLastChangeTime"),
    ])


def set_analog_variable(line: str, value_variable: str) -> str:
    return statement("SetAnalogOut", "IO", params=[
        param("Analog Line", "String", "Input", string=line),
        param("Value", "DBL", "Input", variable=value_variable),
        param("LastChangeTime", "DBL", "Output", variable="d_SetAnalogLastChangeTime"),
    ])


def get_analog_out(line: str, value_var: str, last_change_time_var: str) -> str:
    return statement("GetAnalogOut", "IO", params=[
        param("Analog Line", "String", "Input", string=line),
        param("Value", "DBL", "Output", variable=value_var),
        param("LastChangeTime", "DBL", "Output", variable=last_change_time_var),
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
    statements = [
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
    statements.extend(validate_direct_stage_readback(stage, literal_target_um=target_um))
    return statements


def move_stage_relative(stage: str, delta_um: float, velocity_var: str) -> list[str]:
    """Emit one literal relative move; the caller owns before/after validation."""

    value = float_string(delta_um)
    return [
        statement("MoveStage", "Stage", params=[
            param("Stage", "String", "Input", string=stage),
            param("Velocity [um/s]", "DBL", "Input", variable=velocity_var),
            param("Distance [um]", "DBL", "Input", string=value, numeric=value),
            param("Sync", "Enum Word", "Input", string="No sync"),
            param("rel/abs", "Enum Word", "Input", string="Relative"),
        ]),
        statement(
            "SEQ::SUB_SYS_AxisWaitFinishList",
            "system..",
            params=[param("AxisList [CSV Format]", "String", "Input", string=stage)],
        ),
        ifnum("Timeout", "=", "1.0"),
        goto("L_Error_Timeout"),
    ]


def move_stage_target_variable(stage: str, target_var: str, velocity_var: str) -> list[str]:
    statements = [
        statement("MoveStage", "Stage", params=[
            param("Stage", "String", "Input", string=stage),
            param("Velocity [um/s]", "DBL", "Input", variable=velocity_var),
            param("Distance [um]", "DBL", "Input", variable=target_var),
            param("Sync", "Enum Word", "Input", string="No sync"),
            param("rel/abs", "Enum Word", "Input", string="Absolute"),
        ]),
        statement(
            "SEQ::SUB_SYS_AxisWaitFinishList",
            "system..",
            params=[param("AxisList [CSV Format]", "String", "Input", string=stage)],
        ),
        ifnum("Timeout", "=", "1.0"),
        goto("L_Error_Timeout"),
    ]
    statements.extend(validate_direct_stage_readback(stage, target_var=target_var))
    return statements


def move_stage_target_variable_wait_only(
    stage: str, target_var: str, velocity_var: str
) -> list[str]:
    """Move one literal stage and wait without inventing a position tolerance.

    The unified optical optimizer follows this immediately with fresh readbacks
    passed to ``record_move``. Until a sub-micron acceptance tolerance is
    commissioned on the real machine, target error is evidence, not a gate.
    """

    return [
        statement("MoveStage", "Stage", params=[
            param("Stage", "String", "Input", string=stage),
            param("Velocity [um/s]", "DBL", "Input", variable=velocity_var),
            param("Distance [um]", "DBL", "Input", variable=target_var),
            param("Sync", "Enum Word", "Input", string="No sync"),
            param("rel/abs", "Enum Word", "Input", string="Absolute"),
        ]),
        statement(
            "SEQ::SUB_SYS_AxisWaitFinishList",
            "system..",
            params=[param("AxisList [CSV Format]", "String", "Input", string=stage)],
        ),
        ifnum("Timeout", "=", "1.0"),
        goto("L_Error_Timeout"),
    ]


def validate_direct_stage_readback(
    stage: str,
    *,
    literal_target_um: float | None = None,
    target_var: str | None = None,
) -> list[str]:
    if (literal_target_um is None) == (target_var is None):
        raise ValueError("provide exactly one direct-move target source")
    payload = base_payload(
        "validate_stage_readback",
        stage=stage,
        tolerance_um=1.0,
    )
    fields = [("readback_um", "d_DirectMoveReadbackUm")]
    if target_var is None:
        payload["expected_target_um"] = float(literal_target_um)
    else:
        fields.append(("expected_target_um", target_var))
    return [
        statement("QueryStage", "Stage", params=[
            param("Stage", "String", "Input", string=stage),
            param("Query", "Enum Word", "Input", string="Absolute"),
            param("Position [um]", "DBL", "Output", variable="d_DirectMoveReadbackUm"),
            param("Message", "String", "Output", variable="s_QueryStageMessage"),
        ]),
        *build_json(payload, fields, "s_PythonInputJson"),
        tmpython("CleanroomWorkflowStep"),
        display("s_PythonResultJson"),
        *parse_ok("L_Error_Python"),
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


def tmpython(class_name: str, *, module: str = MODULE) -> str:
    return statement("TMPython_ExecuteScript", "", params=[
        param("Interpreter", "String", "Input", string=INTERPRETER),
        param("Module", "String", "Input", string=module),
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


def parse_ok(
    error_label_name: str,
    *,
    expected_schema_version: int = SCHEMA_VERSION,
) -> list[str]:
    return [
        json_get("String", "status", "s_PythonStatus"),
        json_get("Boolean", "ok", "b_PythonOk"),
        ifnum("b_PythonOk", "=", "0.0"),
        goto(error_label_name),
        json_get("Numeric", "schema_version", "d_SchemaVersion"),
        ifnum("d_SchemaVersion", "<>", f"{expected_schema_version}.0"),
        goto(error_label_name),
    ]


def parse_ok_allow_retake(
    error_label_name: str,
    retake_label: str,
    autofocus_label: str | None = None,
) -> list[str]:
    result = [
        json_get("String", "status", "s_PythonStatus"),
        json_get("Boolean", "ok", "b_PythonOk"),
        json_get("String", "action", "s_NextAction"),
        ifstring("s_NextAction", "=", "retake_requested"),
        goto(retake_label),
    ]
    if autofocus_label:
        result.extend(
            [
                ifstring("s_NextAction", "=", "autofocus_requested"),
                goto(autofocus_label),
            ]
        )
    result.extend([
        ifnum("b_PythonOk", "=", "0.0"),
        goto(error_label_name),
        json_get("Numeric", "schema_version", "d_SchemaVersion"),
        ifnum("d_SchemaVersion", "<>", f"{SCHEMA_VERSION}.0"),
        goto(error_label_name),
        ifstring("s_NextAction", "<>", "capture_recorded"),
        goto(error_label_name),
    ])
    return result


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


def ifstring(variable: str, comp: str, value: str, *, label: str = "") -> str:
    return statement("ifstring", "Standard", label=label, params=[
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
      <Entry>Generated root cleanroom YASE workflow</Entry>
   </History>"""
    return "<?xml version=\"1.0\" encoding=\"ISO-8859-1\"?>\n<Sequence>\n" + "\n".join(comments + statements + [history]) + "\n</Sequence>\n"


def xml(value: Any) -> str:
    return escape(str(value), quote=True)


def float_string(value: float) -> str:
    return f"{float(value):.12g}"


def safe_id(value: str) -> str:
    return "".join(ch if ch.isalnum() else "_" for ch in value)


def validate_generated_files(paths: tuple[Path, ...] | None = None) -> None:
    generated_paths = tuple(
        (MANUAL_DIR if filename in MANUAL_ENTRY_POINT_FILES else WORKFLOW_DIR) / filename
        for filename in ENTRY_POINT_FILES
    )
    for path in generated_paths if paths is None else paths:
        text = path.read_text(encoding="utf-8")
        for term in BAD_GENERATED_TERMS:
            if path.name in STATIC_MANUAL_ENTRY_POINT_FILES and term == "DisplayExtdSelectionDialog":
                continue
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
    main(sys.argv[1:])
