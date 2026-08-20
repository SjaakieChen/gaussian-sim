"""Validate Migration V19 as a self-contained repository-audited package."""

from __future__ import annotations

import hashlib
import inspect
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from typing import Any, Sequence
import xml.etree.ElementTree as ET


V19_ROOT = Path(__file__).resolve().parents[1]
PYTHON_ENV = V19_ROOT / "python_env"
WORKFLOW_DIR = V19_ROOT / "SUB_cleanroom_vision_workflow"
MANUAL_DIR = V19_ROOT / "SUB_cleanroom_manual"
PROTOTYPES_PATH = V19_ROOT / "provenance/deployed_statement_prototypes_2026-08-04.xml"

EXPECTED_WORKFLOW_XSEQ = {
    "SUB_CleanroomStartRun_ReadOnly.xseq",
    "SUB_CleanroomCalibrateBall1_At_1.1_ReadOnly.xseq",
    "SUB_CleanroomCalibrateBall2_At_5.1_ReadOnly.xseq",
    "SUB_CleanroomBall1Workflow_Guarded.xseq",
    "SUB_CleanroomBall2Workflow_Guarded.xseq",
    "SUB_CleanroomFinalPlacement_BothBalls_Guarded.xseq",
}
EXPECTED_MANUAL_XSEQ = {
    "SUB_CleanroomManualSavePosition_ReadOnly.xseq",
    "SUB_CleanroomAutofocus_Guarded.xseq",
    "SUB_CleanroomMoveToPosition_1.0.xseq",
    "SUB_CleanroomMoveToPosition_5.0.xseq",
    "SUB_CleanroomCameraOnly_To_1.1.xseq",
    "SUB_CleanroomCameraOnly_To_2.1.xseq",
    "SUB_CleanroomCameraOnly_To_5.1.xseq",
    "SUB_CleanroomCameraOnly_To_6.1.xseq",
    "SUB_CleanroomReplaySavedRun_Guarded.xseq",
    "SUB_CleanroomMoveBothBallsToSafePosition_Guarded.xseq",
}
EXPECTED_RUNTIME_FILES = {
    "_cleanroom_autofocus_subprocess_runner.py",
    "_cleanroom_manual_save_subprocess_runner.py",
    "_cleanroom_replay_selector_subprocess_runner.py",
    "cleanroom_autofocus.py",
    "cleanroom_data.json",
    "cleanroom_detection_support.py",
    "cleanroom_focus_metrics.py",
    "CLEANROOM_LIGHTING_REGIME.md",
    "cleanroom_manual_save.py",
    "cleanroom_preflight_check.py",
    "cleanroom_review_ui.py",
    "cleanroom_run_replay.py",
    "cleanroom_workflow.py",
    "hill_climb.py",
    "patch_tmpython_stdout.py",
    "peak_scan.py",
    "requirements.txt",
    "vision_recognition_lab.py",
}
EXPECTED_TOOL_FILES = {
    "cleanroom_demo_launcher.py",
    "cleanroom_role_setter.py",
    "demo_capture_placeholders.json",
    "demo_cleanroom_review_ui.py",
    "generate_cleanroom_yase.py",
    "validate_active_cleanroom_changes.py",
    "validate_migration_v19.py",
}
EXPECTED_ROOT_FILES = {
    ".gitattributes",
    "CLEANROOM_MOVEMENT_LOGIC.md",
    "CLEANROOM_WORKFLOW.md",
    "COMMON_MISTAKES.md",
    "file_manifest_sha256.json",
    "MACHINE_CONFIGURATION.md",
    "measurement_plan.json",
    "OPEN_CLEANROOM_DEMOS.cmd",
    "package_manifest.json",
    "README.md",
    "V19_CHANGES.md",
}
EXPECTED_STANDARD_IMAGES = {
    "2.1.1.PNG", "2.2.1.PNG", "3.1.1.PNG", "4.1.1.PNG", "4.1.3.PNG", "4.1.4.PNG",
    "6.1.1.PNG", "6.2.1.PNG", "7.1.1.PNG", "8.1.1.PNG", "8.1.3.PNG", "8.1.4.PNG",
}
EXPECTED_REFERENCE_IMAGES = EXPECTED_STANDARD_IMAGES | {"1.1.1.PNG"}
EXPECTED_LOG_FILES = {
    "README.md",
    "cleanroom_run_evidence/README.md",
    "manual_saved_position_images/README.md",
    "manual_saved_position_images/layout_placeholder.json",
}
EXPECTED_RECOGNIZERS = {
    "skimage_hough_sized",
    "blur_tolerant_hough",
    "large_transition_hough",
    "first_edge_rake_spoke",
}
EXPECTED_LIGHTING = {
    "2.1.1": (200000.0, 0.05, 0.0, 0.0),
    "2.1.2": (200000.0, 0.05, 0.0, 0.0),
    "2.2.1": (10990.0, 0.9, 0.9, 0.9),
    "3.1.1": (100000.0, 0.2, 0.0, 0.0),
    "3.1.2": (200000.0, 0.2, 0.0, 0.0),
    "4.1.1": (100000.0, 0.2, 0.0, 0.0),
    "4.1.2": (100000.0, 0.2, 0.0, 0.0),
    "4.1.3": (200000.0, 0.2, 0.0, 0.0),
    "4.1.4": (75005.0, 0.9, 0.0, 0.0),
    "6.1.1": (200000.0, 0.05, 0.0, 0.0),
    "6.1.2": (200000.0, 0.05, 0.0, 0.0),
    "6.2.1": (10990.0, 0.9, 0.9, 0.9),
    "7.1.1": (100000.0, 0.2, 0.0, 0.0),
    "7.1.2": (200000.0, 0.2, 0.0, 0.0),
    "8.1.1": (100000.0, 0.2, 0.0, 0.0),
    "8.1.2": (100000.0, 0.2, 0.0, 0.0),
    "8.1.3": (200000.0, 0.2, 0.9, 0.9),
    "8.1.4": (75005.0, 0.9, 0.0, 0.0),
}
GENERATED_RELATIVE_PATHS = {
    "measurement_plan.json",
    "python_env/cleanroom_data.json",
    *(f"SUB_cleanroom_vision_workflow/{name}" for name in EXPECTED_WORKFLOW_XSEQ),
    *(f"SUB_cleanroom_manual/{name}" for name in EXPECTED_MANUAL_XSEQ),
    *(f"data/standard_images/newhead/{name}" for name in EXPECTED_STANDARD_IMAGES),
}
PROTOTYPES_SHA256 = "7b48f06fa4b2fe2476a4ca7542dd0acbe221d5d53d279c0c201f377e5c2d5eab"


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def sha256_path(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run_checked(command: Sequence[str], *, cwd: Path) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(command, cwd=cwd, text=True, capture_output=True)
    if result.returncode:
        raise RuntimeError(
            f"command failed ({result.returncode}): {' '.join(command)}\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )
    return result


def parameter_value(statement: ET.Element, name: str) -> str:
    for parameter in statement.findall("Parameter"):
        if parameter.attrib.get("Name") == name:
            return (
                parameter.attrib.get("StringValue")
                or parameter.attrib.get("NumericValue")
                or parameter.attrib.get("VariableName")
                or ""
            )
    raise RuntimeError(f"{statement.attrib.get('Name')} has no {name} parameter")


def check_file_layout() -> None:
    require(V19_ROOT.name == "migration_v19", f"unexpected package folder: {V19_ROOT}")
    root_files = {path.name for path in V19_ROOT.iterdir() if path.is_file()}
    require(root_files == EXPECTED_ROOT_FILES, f"root file mismatch: {sorted(root_files ^ EXPECTED_ROOT_FILES)}")
    runtime_files = {path.name for path in PYTHON_ENV.iterdir() if path.is_file()}
    require(runtime_files == EXPECTED_RUNTIME_FILES, f"runtime file mismatch: {sorted(runtime_files ^ EXPECTED_RUNTIME_FILES)}")
    workflow_files = {path.name for path in WORKFLOW_DIR.glob("*.xseq")}
    manual_files = {path.name for path in MANUAL_DIR.glob("*.xseq")}
    require(workflow_files == EXPECTED_WORKFLOW_XSEQ, f"workflow XSEQ mismatch: {sorted(workflow_files ^ EXPECTED_WORKFLOW_XSEQ)}")
    require(manual_files == EXPECTED_MANUAL_XSEQ, f"manual XSEQ mismatch: {sorted(manual_files ^ EXPECTED_MANUAL_XSEQ)}")
    tool_files = {path.name for path in (V19_ROOT / "tools").iterdir() if path.is_file()}
    require(tool_files == EXPECTED_TOOL_FILES, f"tool mismatch: {sorted(tool_files ^ EXPECTED_TOOL_FILES)}")
    standard = {path.name for path in (V19_ROOT / "data/standard_images/newhead").glob("*.PNG")}
    reference = {path.name for path in (V19_ROOT / "reference_data/newhead").glob("*.PNG")}
    require(standard == EXPECTED_STANDARD_IMAGES, f"standard-image mismatch: {sorted(standard ^ EXPECTED_STANDARD_IMAGES)}")
    require(reference == EXPECTED_REFERENCE_IMAGES, f"reference-image mismatch: {sorted(reference ^ EXPECTED_REFERENCE_IMAGES)}")
    require(not (V19_ROOT / "reference_data/role_default_backups").exists(), "role-default backup dirt was packaged")
    require(not (V19_ROOT / "tools/role_setter_result.json").exists(), "role-setter result dirt was packaged")
    log_files = {
        path.relative_to(PYTHON_ENV / "log").as_posix()
        for path in (PYTHON_ENV / "log").rglob("*")
        if path.is_file()
    }
    require(log_files == EXPECTED_LOG_FILES, f"log skeleton contains operational files: {sorted(log_files ^ EXPECTED_LOG_FILES)}")
    require(len(list((V19_ROOT / "provenance/v13_manual_saved_entry_positions").glob("*/metadata.json"))) == 4, "trusted pose provenance count changed")


def check_package_manifest() -> None:
    manifest = json.loads((V19_ROOT / "package_manifest.json").read_text(encoding="utf-8"))
    require(manifest.get("migration") == "v19", "package manifest is not V19")
    require(manifest.get("source_git_head") == "7f3667c5754983ced21d88e744895812c89e97e7", "source Git head changed")
    counts = manifest.get("expected_counts")
    require(counts.get("xseq") == 16 and counts.get("manual_xseq") == 10, "manifest XSEQ counts changed")
    require(counts.get("python_env_root_files") == 18, "manifest runtime count changed")
    require(counts.get("promoted_role_defaults") == 55, "manifest ROI-default count changed")
    contract = manifest.get("v19_behavior_contract")
    require(contract.get("ball_2_entry_machine_y_bias_um") == 400.0, "manifest lost Ball 2 entry bias")
    require(contract.get("capture_settings_settle_delay_ms") == 200, "manifest lost capture delay")


def check_file_hash_manifest() -> None:
    manifest_path = V19_ROOT / "file_manifest_sha256.json"
    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    require(payload.get("algorithm") == "sha256", "file manifest must use sha256")
    expected = payload.get("files")
    require(isinstance(expected, dict), "file manifest has no files object")
    actual_paths = {
        path.relative_to(V19_ROOT).as_posix()
        for path in V19_ROOT.rglob("*")
        if path.is_file()
        and path != manifest_path
        and "__pycache__" not in path.relative_to(V19_ROOT).parts
        and path.suffix.lower() != ".pyc"
    }
    require(set(expected) == actual_paths, f"file-manifest path mismatch: {sorted(set(expected) ^ actual_paths)}")
    for relative, expected_hash in expected.items():
        require(sha256_path(V19_ROOT / relative) == expected_hash, f"SHA-256 mismatch: {relative}")


def import_package_modules(root: Path = V19_ROOT) -> tuple[Any, Any, Any]:
    python_env = root / "python_env"
    tools_dir = root / "tools"
    sys.path.insert(0, str(tools_dir))
    sys.path.insert(0, str(python_env))
    for name in ("cleanroom_workflow", "vision_recognition_lab", "cleanroom_run_replay"):
        sys.modules.pop(name, None)
    import cleanroom_workflow as workflow
    import vision_recognition_lab as vision_lab
    import cleanroom_run_replay as replay
    return workflow, vision_lab, replay


def check_data_and_behavior_contracts() -> None:
    workflow, vision_lab, _replay = import_package_modules()
    data = json.loads((PYTHON_ENV / "cleanroom_data.json").read_text(encoding="utf-8"))
    defaults = json.loads((V19_ROOT / "reference_data/vision_role_defaults.json").read_text(encoding="utf-8"))
    measurement = json.loads((V19_ROOT / "measurement_plan.json").read_text(encoding="utf-8"))
    require(workflow.SCHEMA_VERSION == 3, "workflow schema changed")
    require(data.get("schema_version") == 3 and "Migration V19" in data.get("description", ""), "cleanroom data is not V19 schema 3")
    require(defaults.get("schema_version") == 3 and "V19" in defaults.get("description", ""), "ROI defaults are not V19 schema 3")
    require(measurement.get("schema_version") == 3, "measurement plan schema changed")

    source_captures = defaults.get("capture_defaults")
    require(isinstance(source_captures, dict) and len(source_captures) == 16, "source ROI capture inventory changed")
    kind_counts: dict[str, int] = {}
    source_ids: set[str] = set()
    role_count = 0
    for capture_id, roles in source_captures.items():
        require(isinstance(roles, dict), f"ROI roles are invalid for {capture_id}")
        for role, entry in roles.items():
            require(role in workflow.ROLE_SPECS[capture_id], f"obsolete ROI role {capture_id}/{role}")
            roi = entry.get("roi")
            require(isinstance(roi, dict), f"missing ROI for {capture_id}/{role}")
            kind = str(roi.get("kind"))
            require(kind in {"edges", "circle"}, f"unsupported ROI kind {kind}")
            kind_counts[kind] = kind_counts.get(kind, 0) + 1
            source_ids.add(str(entry.get("source_run_id")))
            require("expected_radius" not in json.dumps(entry).lower(), f"hardcoded expected radius in {capture_id}/{role}")
            role_count += 1
    require(role_count == 55 and kind_counts == {"edges": 43, "circle": 12}, "ROI-default counts changed")
    require(source_ids == {"20260813T104310_local_p0200_86329307"}, "ROI-default source run changed")
    generated = data["role_defaults"]["capture_defaults"]
    require(len(generated) == 18 and sum(len(roles) for roles in generated.values()) == 55, "generated ROI defaults changed")

    require(workflow.DEFAULT_BALL_DIAMETER_UM == 500.0, "ball diameter changed")
    require(workflow.LASER_RECTANGLE_SHORT_EDGE_UM == 500.0, "top scale changed")
    require(workflow.LASER_RECTANGLE_SIDEVIEW_SHORT_EDGE_UM == 150.0, "side scale changed")
    require(workflow.BALL_2_ENTRY_MACHINE_Y_BIAS_UM == 400.0, "Ball 2 entry bias changed")
    require(workflow.CAPTURE_SETTINGS_SETTLE_DELAY_MS == 200, "capture delay changed")
    require(workflow.FINAL_TARGETS_UM == {
        "ball_1": {"machine_x_um": 339.0, "machine_y_um": 0.0, "machine_z_um": 0.0},
        "ball_2": {"machine_x_um": 989.0, "machine_y_um": 0.0, "machine_z_um": 0.0},
    }, "final targets changed")
    require(workflow.FINAL_PLACEMENT_TRANSITION_ORDER == ("9.1.0", "9.2.0"), "final placement order changed")
    require(workflow.TRANSITION_SPECS["9.1.0"]["target"] == "ball_2", "Ball 2 is no longer first")
    require(workflow.TRANSITION_SPECS["9.2.0"]["target"] == "ball_1", "Ball 1 is no longer second")
    require(workflow.SIDE_Y_CONVENTION == "p_lasing_short_origin_air_to_lasing_signed_axis_v3", "side-Y convention changed")
    require(workflow.FINE_XZ_ANCHOR_CONVENTION == "fine_top_rectangle_and_ball_machine_xz_with_camera_compensation_v2", "fine X/Z convention changed")
    require(workflow.TOP_X_COORDINATE_CONVENTION == "trench_left_x0__z_bottom_to_top__x_clockwise_from_z__align_x_positive_v1", "top-X convention changed")

    require(workflow.CAPTURE_LIGHTING_PRESETS == EXPECTED_LIGHTING, "capture lighting contract changed")
    for capture_id in ("4.1.1", "4.1.2", "4.1.3", "8.1.1", "8.1.2", "8.1.3"):
        require(workflow.CAPTURE_FOCUS_POLICY[capture_id]["enabled"] is True, f"autofocus disabled at {capture_id}")
    require("ball_2_top_ball" in workflow.ROLE_SPECS["8.1.1"], "8.1.1 lost Ball 2 top role")
    require("ball_2_top_ball" in workflow.ROLE_SPECS["8.1.2"], "8.1.2 lost Ball 2 top role")
    require("trench_left_edge_sideview" not in workflow.ROLE_SPECS["3.1.2"], "obsolete Ball 1 side role returned")
    require("trench_left_edge_sideview" not in workflow.ROLE_SPECS["7.1.2"], "obsolete Ball 2 side role returned")
    source = (PYTHON_ENV / "cleanroom_workflow.py").read_text(encoding="utf-8")
    require("40.0 * scale_z" not in source, "V17 40-pixel Ball 2 correction returned")
    require("require_completed_final_transitions" in source and "save_final_placement_evidence" in source, "final evidence binding is missing")
    setting_source = inspect.getsource(workflow.validate_setting_readbacks).lower()
    require("retry" not in setting_source and "math.isclose" not in setting_source and "abs(" not in setting_source, "lighting readbacks became a blocker")

    recognizers = {recognizer.name for recognizer in vision_lab.RECOGNIZERS}
    require(recognizers == EXPECTED_RECOGNIZERS, f"recognizer inventory changed: {sorted(recognizers ^ EXPECTED_RECOGNIZERS)}")
    require(vision_lab.DEFAULT_GEOMETRY_RECOGNIZER_NAME == "skimage_hough_sized", "production edge recognizer changed")
    require(vision_lab.DEFAULT_CIRCLE_RECOGNIZER_NAME == "blur_tolerant_hough", "production circle recognizer changed")
    vision_source = (PYTHON_ENV / "vision_recognition_lab.py").read_text(encoding="utf-8")
    require('text="Load saved run..."' in vision_source and "def _choose_saved_run" in vision_source, "saved-run vision loader is missing")


def check_safe_position_sequence() -> None:
    path = MANUAL_DIR / "SUB_CleanroomMoveBothBallsToSafePosition_Guarded.xseq"
    statements = ET.parse(path).getroot().findall("Statement")
    moves = []
    for statement in statements:
        if statement.attrib.get("Name") != "MoveStage":
            continue
        moves.append((
            parameter_value(statement, "Stage"),
            float(parameter_value(statement, "Distance [um]")),
            parameter_value(statement, "rel/abs"),
        ))
    require(moves == [
        ("Align_Y1", 20000.0, "Relative"),
        ("Align_Y2", 20000.0, "Relative"),
        ("Align_X1", -40000.0, "Relative"),
        ("Align_Z1", 40000.0, "Relative"),
        ("Align_X2", 40000.0, "Relative"),
        ("Align_Z2", -40000.0, "Relative"),
    ], f"safe-position move contract changed: {moves}")
    text = path.read_text(encoding="utf-8")
    require(text.count("validate_safe_position_relative_move") == 6, "safe-position readback validation count changed")


def check_v19_complaint_fixes() -> None:
    """Assert the eight recorded V18 complaints stay fixed, and the saved camera pose."""

    workflow, _vision_lab, _replay = import_package_modules()
    ball_1 = (WORKFLOW_DIR / "SUB_CleanroomBall1Workflow_Guarded.xseq").read_text(encoding="utf-8")
    ball_2 = (WORKFLOW_DIR / "SUB_CleanroomBall2Workflow_Guarded.xseq").read_text(encoding="utf-8")
    final = (WORKFLOW_DIR / "SUB_CleanroomFinalPlacement_BothBalls_Guarded.xseq").read_text(encoding="utf-8")
    review_source = (PYTHON_ENV / "cleanroom_review_ui.py").read_text(encoding="utf-8")

    # 1: a clamped safe-position axis is accepted, not an error.
    import inspect
    safe_source = inspect.getsource(workflow.validate_safe_position_relative_move)
    require("clamped_by_controller_limit" in safe_source, "safe-position clamp evidence is missing")
    require(safe_source.count("raise ValueError") == 1, "safe-position move regained a fail-closed guard")

    # 2: exactly one lighting preset per capture; Retake/Autofocus re-enter after it.
    for name, text in (("ball 1", ball_1), ("ball 2", ball_2)):
        require(text.count("SetAnalogOut") == 36, f"{name} lighting is not commanded exactly once per capture")
        require("_Acquire" in text and "_Reacquire" in text, f"{name} lost the acquire re-entry label")
        require('StringValue="L_Capture_3_1_1_Preset"' not in text and
                'StringValue="L_Capture_7_1_1_Preset"' not in text,
                f"{name} jumps back into the preset block")

    # 3: the ball is never presented as an image scale. Check the rendered
    # indicator, not the prose: a comment may legitimately mention the ball.
    require("FIXED scale: ball" not in review_source, "ball is drawn as a scale indicator again")
    marker = "def measurement_scale_indicators("
    require(marker in review_source, "measurement_scale_indicators is missing")
    body_start = review_source.index(marker)
    body_end = review_source.index(chr(10) + "def ", body_start + len(marker))
    body = review_source[body_start:body_end]
    require("DEFAULT_BALL_DIAMETER_UM" not in body and "ball.radius" not in body,
            "ball geometry feeds the scale indicators again")

    # 4 and 5 are covered by EXPECTED_LIGHTING in check_data_and_behavior_contracts.

    # 6: final placement Y=0 is the lasing edge; the earlier routes keep their motion.
    require(workflow.TRENCH_TOP_SIDE_Y_DOWN_UM == -150.0, "trench-top offset changed")
    require(workflow.COARSE_TRENCH_TARGET_SIDE_Y_DOWN_UM == -200.0, "coarse-to-trench target changed")
    require(workflow.RISE_AND_CLEAR_TARGET_SIDE_Y_DOWN_UM == -1100.0, "rise-and-clear target changed")
    workflow_source = (PYTHON_ENV / "cleanroom_workflow.py").read_text(encoding="utf-8")
    require('air = as_dict(geometry["P_air_px"])' not in workflow_source, "air-edge origin returned")
    require("air_y_px" not in workflow_source, "retired air-origin field returned")

    # 7 and the operator's saved pose: both taken from the 2026-08-18 manual save.
    require(workflow.FINAL_INSPECTION_CAMERA_POSE_UM == {
        "machine_x_um": -36967.500,
        "machine_y_um": -45371.250,
        "machine_z_um": -96066.750,
        "zoom_um": 5000.000,
    }, "final inspection camera pose changed")
    require(workflow.FINAL_INSPECTION_SETTINGS == {
        "exposure": 24955.0, "Illu_Coax": 0.3, "Illu_1": 0.9, "Illu_2": 0.9,
    }, "final inspection lighting changed")
    require(workflow.FINAL_INSPECTION_POSE_PROVENANCE.get("saved_at_utc") == "2026-08-18T10:04:55Z",
            "final inspection pose lost its manual-save provenance")
    for value in ("-36967.5", "-45371.25", "-96066.75", "5000", "24955"):
        require(value in final, f"final placement XSEQ lost {value}")
    for retired in ("-37467.75", "-44196.75", "-97566.75"):
        require(retired not in final, f"retired final pose value {retired} returned")
    require(final.count("SetAnalogOut") == 4, "final inspection preset is not commanded exactly once")

    # 8: one saved-run operator path. This validator names the retired
    # sequences on purpose, so it is not part of the scanned set.
    scanned = [
        path
        for path in [*PYTHON_ENV.glob("*.py"), *(V19_ROOT / "tools").glob("*.py")]
        if path.resolve() != Path(__file__).resolve()
    ]
    require(scanned, "no package sources were scanned for retired saved-run paths")
    for retired in ("CleanroomLoadRun", "ResumeFromLoadedCheckpoint", "cleanroom_loaded_run_ui"):
        for path in scanned:
            require(retired not in path.read_text(encoding="utf-8"),
                    f"retired saved-run path {retired} referenced in {path.name}")


def check_trusted_provenance() -> None:
    require(sha256_path(PROTOTYPES_PATH) == PROTOTYPES_SHA256, "deployed statement prototype snapshot changed")
    expected = {
        "1.1": "5549dc3ccd6ac51ab0c7181c226d6a769c58bff7e865b28389521c8d4d09b709",
        "2.1.1": "122f049dc554a5ff8d635abbb4b011068813775f8c95f540b2e74c4cc1be29cb",
        "3.1": "0bb80f037f044e3b386bed2b2175d5a20d70e0d0c40ded12fbabdb48c086792d",
        "4.1.1": "cc5db65f8f2b56f008993bf1c85fcfa5fa9b66391c799ff5cd8757e2d4579949",
    }
    for folder, digest in expected.items():
        path = V19_ROOT / "provenance/v13_manual_saved_entry_positions" / folder / "metadata.json"
        require(sha256_path(path) == digest, f"trusted pose metadata changed: {folder}")


def check_no_external_source_dependencies() -> None:
    paths = [*PYTHON_ENV.glob("*.py"), *(V19_ROOT / "tools").glob("*.py")]
    forbidden = (
        "from " + "migrations",
        "import " + "migrations",
        "cleanroom " + "code/",
        "cleanroom " + "code\\",
        "C:\\Users\\" + "chenj",
    )
    for path in paths:
        text = path.read_text(encoding="utf-8")
        for term in forbidden:
            require(term not in text, f"external source dependency {term!r} in {path.relative_to(V19_ROOT)}")


def check_tools_and_preflight() -> None:
    active = run_checked([sys.executable, "-B", str(V19_ROOT / "tools/validate_active_cleanroom_changes.py")], cwd=V19_ROOT)
    require("validation passed" in active.stdout, "active behavior validator produced no success result")
    preflight = run_checked([sys.executable, "-B", str(PYTHON_ENV / "cleanroom_preflight_check.py")], cwd=V19_ROOT)
    require("all expected cleanroom entry points are present" in preflight.stdout, "preflight did not validate V18 entry points")
    role_setter = run_checked([sys.executable, "-B", str(V19_ROOT / "tools/cleanroom_role_setter.py"), "--list"], cwd=V19_ROOT)
    require(role_setter.stdout.strip(), "role setter produced no package-local inventory result")
    demo = run_checked([sys.executable, "-B", str(V19_ROOT / "tools/demo_cleanroom_review_ui.py"), "--list"], cwd=V19_ROOT)
    require("placeholder" in demo.stdout and "bundled_standard" in demo.stdout, "demo source list is incomplete")


def check_isolated_regeneration() -> None:
    def comparable(relative: str, root: Path) -> object:
        path = root / relative
        if relative == "measurement_plan.json":
            payload = json.loads(path.read_text(encoding="utf-8"))
            payload.pop("generated_at_utc", None)
            return payload
        return path.read_bytes()

    before = {relative: comparable(relative, V19_ROOT) for relative in GENERATED_RELATIVE_PATHS}
    with tempfile.TemporaryDirectory(prefix="migration_v19_validate_") as temporary:
        isolated_root = Path(temporary) / "migration_v19"
        shutil.copytree(
            V19_ROOT,
            isolated_root,
            ignore=shutil.ignore_patterns(".venv", "__pycache__", ".pytest_cache", "*.pyc"),
        )
        run_checked([sys.executable, "-B", str(isolated_root / "tools/generate_cleanroom_yase.py")], cwd=isolated_root)
        run_checked([sys.executable, "-B", str(isolated_root / "python_env/cleanroom_preflight_check.py")], cwd=isolated_root)
        for relative, expected in before.items():
            require(comparable(relative, isolated_root) == expected, f"isolated regeneration changed {relative}")


def main() -> int:
    checks = (
        ("file_layout", check_file_layout),
        ("package_manifest", check_package_manifest),
        ("file_hash_manifest", check_file_hash_manifest),
        ("data_and_behavior_contracts", check_data_and_behavior_contracts),
        ("safe_position_sequence", check_safe_position_sequence),
        ("v19_complaint_fixes", check_v19_complaint_fixes),
        ("trusted_provenance", check_trusted_provenance),
        ("external_dependency_scan", check_no_external_source_dependencies),
        ("tools_and_preflight", check_tools_and_preflight),
        ("isolated_regeneration", check_isolated_regeneration),
    )
    for name, check in checks:
        check()
        print(f"[ok] {name}")
    print("Migration V19 is self-contained and repository-audited for staged deployment.")
    print("Physical machine commissioning is still required.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
