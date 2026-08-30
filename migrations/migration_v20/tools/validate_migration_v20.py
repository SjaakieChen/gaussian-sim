"""Validate Migration V20 as a self-contained repository-audited package.

This validator proves package layout, hashes, portable regeneration, generated
XSEQ structure, and the sealed cleanroom contracts.  It does not commission
motion, optics, autofocus, or detector performance on the physical machine.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import py_compile
import shutil
import subprocess
import sys
import tempfile
from typing import Any, Sequence
import xml.etree.ElementTree as ET


V20_ROOT = Path(__file__).resolve().parents[1]
PYTHON_ENV = V20_ROOT / "python_env"
TOOLS_DIR = V20_ROOT / "tools"
WORKFLOW_DIR = V20_ROOT / "SUB_cleanroom_vision_workflow"
MANUAL_DIR = V20_ROOT / "SUB_cleanroom_manual"
PROTOTYPES_PATH = V20_ROOT / "provenance/deployed_statement_prototypes_2026-08-04.xml"

EXPECTED_WORKFLOW_XSEQ = {
    "SUB_CleanroomStartRun_ReadOnly.xseq",
    "SUB_CleanroomCalibrateBall1_At_1.1_ReadOnly.xseq",
    "SUB_CleanroomCalibrateBall2_At_5.1_ReadOnly.xseq",
    "SUB_CleanroomBall1Workflow_Guarded.xseq",
    "SUB_CleanroomBall2Workflow_Guarded.xseq",
    "SUB_CleanroomCombinedWorkflow_Guarded.xseq",
    "SUB_CleanroomFinalPlacement_BothBalls_Guarded.xseq",
    "SUB_CleanroomOpticalAlignment_Guarded.xseq",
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
    "_cleanroom_run_name_subprocess_runner.py",
    "cleanroom_autofocus.py",
    "cleanroom_data.json",
    "cleanroom_detection_support.py",
    "cleanroom_focus_metrics.py",
    "CLEANROOM_LIGHTING_REGIME.md",
    "cleanroom_manual_save.py",
    "cleanroom_optical_alignment.py",
    "cleanroom_preflight_check.py",
    "cleanroom_rb_step_profiles_v1.json",
    "cleanroom_rb_vision.py",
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
    "validate_migration_v20.py",
}
EXPECTED_ROOT_FILES = {
    ".gitattributes",
    "CLEANROOM_MOVEMENT_LOGIC.md",
    "COMMON_MISTAKES.md",
    "file_manifest_sha256.json",
    "MACHINE_CONFIGURATION.md",
    "measurement_plan.json",
    "MOVE_BACK_TO_CURRENT_DIFFERENTIAL_AUDIT_2026-08-26.md",
    "OPEN_CLEANROOM_DEMOS.cmd",
    "package_manifest.json",
    "README.md",
    "V20_CHANGES.md",
    "VISION_SYSTEM_CURRENT_STATE.md",
}
EXPECTED_STANDARD_IMAGES = {"2.2.1.PNG", "6.2.1.PNG"}
EXPECTED_REFERENCE_IMAGES = {
    "1.1.1.PNG", "2.1.1.PNG", "2.2.1.PNG", "3.1.1.PNG", "4.1.1.PNG",
    "4.1.3.PNG", "4.1.4.PNG", "6.1.1.PNG", "6.2.1.PNG", "7.1.1.PNG",
    "8.1.1.PNG", "8.1.3.PNG", "8.1.4.PNG",
}
EXPECTED_REFERENCE_FILES = {
    "README.md",
    "cleanroom_rb_step_profiles_calibration_v3.json",
    "vision_role_defaults.json",
}
EXPECTED_LOG_FILES = {
    "README.md",
    "cleanroom_run_evidence/README.md",
    "manual_saved_position_images/README.md",
    "manual_saved_position_images/layout_placeholder.json",
}
EXPECTED_BALL_1_ORDER = [
    "2.1.1R", "2.1.1B", "2.1.2R", "2.1.2B", "2.2.1",
    "3.1.1R", "3.1.1B", "3.1.2R", "3.1.2B", "4.1.1R",
    "4.1.1B", "4.1.2R", "4.1.2B", "4.1.3R", "4.1.4B",
]
EXPECTED_BALL_2_ORDER = [
    "6.1.1R", "6.1.1B", "6.1.2R", "6.1.2B", "6.2.1",
    "7.1.1R", "7.1.1B", "7.1.2R", "7.1.2B", "8.1.1R",
    "8.1.1B", "8.1.2R", "8.1.2B", "8.1.3R", "8.1.4B",
]
GENERATED_RELATIVE_PATHS = {
    "measurement_plan.json",
    "python_env/cleanroom_data.json",
    "python_env/cleanroom_rb_step_profiles_v1.json",
    "python_env/log/manual_saved_position_images/layout_placeholder.json",
    "tools/demo_capture_placeholders.json",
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


def check_file_layout() -> None:
    require(V20_ROOT.name == "migration_v20", f"unexpected package folder: {V20_ROOT}")
    root_files = {path.name for path in V20_ROOT.iterdir() if path.is_file()}
    require(root_files == EXPECTED_ROOT_FILES, f"root file mismatch: {sorted(root_files ^ EXPECTED_ROOT_FILES)}")
    runtime_files = {path.name for path in PYTHON_ENV.iterdir() if path.is_file()}
    require(runtime_files == EXPECTED_RUNTIME_FILES, f"runtime file mismatch: {sorted(runtime_files ^ EXPECTED_RUNTIME_FILES)}")
    tool_files = {path.name for path in TOOLS_DIR.iterdir() if path.is_file()}
    require(tool_files == EXPECTED_TOOL_FILES, f"tool mismatch: {sorted(tool_files ^ EXPECTED_TOOL_FILES)}")
    workflow_files = {path.name for path in WORKFLOW_DIR.glob("*.xseq")}
    manual_files = {path.name for path in MANUAL_DIR.glob("*.xseq")}
    require(workflow_files == EXPECTED_WORKFLOW_XSEQ, f"workflow XSEQ mismatch: {sorted(workflow_files ^ EXPECTED_WORKFLOW_XSEQ)}")
    require(manual_files == EXPECTED_MANUAL_XSEQ, f"manual XSEQ mismatch: {sorted(manual_files ^ EXPECTED_MANUAL_XSEQ)}")
    standard = {path.name for path in (V20_ROOT / "data/standard_images/newhead").glob("*.PNG")}
    reference = {path.name for path in (V20_ROOT / "reference_data/newhead").glob("*.PNG")}
    reference_files = {path.name for path in (V20_ROOT / "reference_data").iterdir() if path.is_file()}
    require(standard == EXPECTED_STANDARD_IMAGES, f"standard-image mismatch: {sorted(standard ^ EXPECTED_STANDARD_IMAGES)}")
    require(reference == EXPECTED_REFERENCE_IMAGES, f"reference-image mismatch: {sorted(reference ^ EXPECTED_REFERENCE_IMAGES)}")
    require(reference_files == EXPECTED_REFERENCE_FILES, f"reference-data mismatch: {sorted(reference_files ^ EXPECTED_REFERENCE_FILES)}")
    log_files = {
        path.relative_to(PYTHON_ENV / "log").as_posix()
        for path in (PYTHON_ENV / "log").rglob("*") if path.is_file()
    }
    require(log_files == EXPECTED_LOG_FILES, f"log skeleton contains operational files: {sorted(log_files ^ EXPECTED_LOG_FILES)}")
    require(not (V20_ROOT / "reference_data/role_default_backups").exists(), "role-default backup dirt was packaged")
    require(not (TOOLS_DIR / "role_setter_result.json").exists(), "role-setter output dirt was packaged")
    require(not (V20_ROOT / "inspection_output").exists(), "inspection output was packaged")
    require(len(list((V20_ROOT / "provenance/v13_manual_saved_entry_positions").glob("*/metadata.json"))) == 4,
            "trusted pose provenance count changed")


def check_package_manifest() -> None:
    manifest = json.loads((V20_ROOT / "package_manifest.json").read_text(encoding="utf-8"))
    require(manifest.get("migration") == "v20", "package manifest is not V20")
    require(manifest.get("capture_contract_version") == 6, "capture contract changed")
    require(manifest.get("active_run_contract_version") == 3, "active-run contract changed")
    require(manifest.get("manual_save_contract_version") == 2, "manual-save contract changed")
    require(manifest.get("capture_id_scheme") == "cleanroom_r_b_capture_ids_v2", "capture-name scheme changed")
    counts = manifest.get("expected_counts", {})
    require(counts.get("xseq") == 18 and counts.get("workflow_xseq") == 8 and counts.get("manual_xseq") == 10,
            "manifest XSEQ counts changed")
    require(counts.get("python_env_root_files") == 22 and counts.get("tool_files_including_validator") == 7,
            "manifest source counts changed")
    require(counts.get("standard_capture_images") == 2 and counts.get("reference_images") == 13,
            "manifest image counts changed")
    require(counts.get("promoted_role_defaults") == 0 and counts.get("detector_step_profiles") == 27,
            "manifest detector/default counts changed")
    workflow = manifest.get("workflow_contract", {})
    require(workflow.get("primary_entry_point") == "SUB_CleanroomCombinedWorkflow_Guarded.xseq",
            "combined workflow is not primary")
    require(workflow.get("pre_fine_surface_gap_um") == 100.0, "manifest lost 100 um clearance")
    require(workflow.get("ball_1_park_align_z1_relative_um") == 500.0, "manifest lost Ball 1 park")
    require(workflow.get("ball_1_x_y_park") is False and workflow.get("ball_2_park") is False,
            "manifest introduced an unintended park")
    optical = manifest.get("optical_contract", {})
    require(optical.get("included_in_combined_workflow") is False, "optical alignment unexpectedly entered Combined")
    require(optical.get("invented_position_box") is False, "manifest permits an invented position box")
    manual = manifest.get("manual_save_contract", {})
    require(manual.get("version") == 2 and manual.get("archive_schema_version") == 3,
            "manifest manual-save version/schema changed")
    require(manual.get("analog_readbacks") == 4
            and manual.get("pose_queries_before_grab") == 10
            and manual.get("pose_queries_after_grab") == 10
            and manual.get("grab_count") == 1,
            "manifest manual-save acquisition bracket changed")
    require(manual.get("move_stage_count") == 0 and manual.get("set_analog_out_count") == 0,
            "manifest manual-save contract permits motion or lighting writes")
    require(manual.get("pose_delta_policy") == "recorded diagnostic only; no threshold or save gate",
            "manifest manual-save pose-delta policy changed")
    require(manual.get("image_copy_sha256_verified") is True,
            "manifest manual-save image hash verification changed")


def check_hash_manifest() -> None:
    manifest_path = V20_ROOT / "file_manifest_sha256.json"
    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    require(payload.get("algorithm") == "sha256", "file manifest must use sha256")
    expected = payload.get("files")
    require(isinstance(expected, dict), "file manifest has no files object")
    actual = {
        path.relative_to(V20_ROOT).as_posix()
        for path in V20_ROOT.rglob("*")
        if path.is_file() and path != manifest_path
        and "__pycache__" not in path.relative_to(V20_ROOT).parts
        and path.suffix.lower() != ".pyc"
    }
    require(set(expected) == actual, f"file-manifest path mismatch: {sorted(set(expected) ^ actual)}")
    for relative, expected_hash in expected.items():
        require(sha256_path(V20_ROOT / relative) == expected_hash, f"SHA-256 mismatch: {relative}")


def check_syntax_and_serialization() -> None:
    with tempfile.TemporaryDirectory(prefix="migration_v20_compile_") as temporary:
        for path in V20_ROOT.rglob("*.py"):
            py_compile.compile(str(path), cfile=str(Path(temporary) / f"{sha256_path(path)}.pyc"), doraise=True)
    for path in V20_ROOT.rglob("*.json"):
        json.loads(path.read_text(encoding="utf-8"))
    for path in [*WORKFLOW_DIR.glob("*.xseq"), *MANUAL_DIR.glob("*.xseq")]:
        ET.parse(path)
        source = path.read_text(encoding="utf-8")
        require("Python_310_PYTHON_AUTOMATION_INTERPRETER" in source or "TMPython" not in source,
                f"wrong TMPython interpreter contract in {path.name}")
        for forbidden in ("Python_310_ALIGNMENT_TEST", "Python_37_PYTHON_AUTOMATION_INTERPRETER", "Input JSON", "Result JSON"):
            require(forbidden not in source, f"retired machine contract {forbidden!r} in {path.name}")


def import_package_modules() -> tuple[Any, Any, Any, Any, Any]:
    sys.path.insert(0, str(TOOLS_DIR))
    sys.path.insert(0, str(PYTHON_ENV))
    for name in (
        "cleanroom_workflow",
        "cleanroom_preflight_check",
        "cleanroom_optical_alignment",
        "cleanroom_manual_save",
        "peak_scan",
    ):
        sys.modules.pop(name, None)
    import cleanroom_workflow as workflow
    import cleanroom_preflight_check as preflight
    import cleanroom_optical_alignment as optical
    import cleanroom_manual_save as manual
    import peak_scan
    return workflow, preflight, optical, manual, peak_scan


def check_data_and_behavior_contracts() -> None:
    workflow, preflight, optical, manual, peak_scan = import_package_modules()
    data = json.loads((PYTHON_ENV / "cleanroom_data.json").read_text(encoding="utf-8"))
    defaults = json.loads((V20_ROOT / "reference_data/vision_role_defaults.json").read_text(encoding="utf-8"))
    profiles = json.loads((PYTHON_ENV / "cleanroom_rb_step_profiles_v1.json").read_text(encoding="utf-8"))
    source_profiles = json.loads((V20_ROOT / "reference_data/cleanroom_rb_step_profiles_calibration_v3.json").read_text(encoding="utf-8"))
    measurement = json.loads((V20_ROOT / "measurement_plan.json").read_text(encoding="utf-8"))

    require(workflow.SCHEMA_VERSION == 3, "workflow schema changed")
    require(workflow.CAPTURE_CONTRACT_VERSION == 6, "workflow capture contract changed")
    require(workflow.ACTIVE_RUN_CONTRACT_VERSION == 3, "workflow active-run contract changed")
    require(workflow.CAPTURE_ID_SCHEME == "cleanroom_r_b_capture_ids_v2", "workflow capture-name scheme changed")
    require(workflow.CAPTURE_ORDER_BY_TARGET == {
        "ball_1": EXPECTED_BALL_1_ORDER,
        "ball_2": EXPECTED_BALL_2_ORDER,
    }, "R/B capture ordering changed")
    require(set(workflow.CAPTURE_SPECS) == set(EXPECTED_BALL_1_ORDER + EXPECTED_BALL_2_ORDER),
            "capture inventory changed")
    for capture_id, spec in workflow.CAPTURE_SPECS.items():
        roles = workflow.ROLE_SPECS[capture_id]
        if spec["target_kind"] == "rectangle":
            require(capture_id.endswith("R") and roles and all("ball" not in role for role in roles),
                    f"rectangle/ball roles mixed at {capture_id}")
        elif spec["target_kind"] == "ball":
            require(capture_id.endswith("B") and len(roles) == 1 and "ball" in roles[0],
                    f"ball roles invalid at {capture_id}")
        else:
            require(capture_id in {"2.2.1", "6.2.1"} and not roles,
                    f"visual-only capture contract changed at {capture_id}")

    require(data.get("schema_version") == 3 and "Migration V20" in data.get("description", ""),
            "cleanroom data is not V20 schema 3")
    generated_defaults = data.get("role_defaults", {}).get("capture_defaults", {})
    require(set(generated_defaults) == set(workflow.CAPTURE_SPECS), "generated role-default capture inventory changed")
    require(sum(len(roles) for roles in generated_defaults.values()) == 0, "unreviewed role defaults entered V20")
    require(defaults == {
        "capture_defaults": {},
        "capture_id_scheme": "cleanroom_r_b_capture_ids_v2",
        "description": "Migration V20 starts with no promoted R/B role defaults. Promote only explicitly reviewed same-name evidence; retired combined-name defaults are not mapped.",
        "schema_version": 3,
    }, "role-default source changed")
    require(measurement.get("schema_version") == 3, "measurement-plan schema changed")

    require(manual.SCHEMA_VERSION == 3, "manual-save archive schema changed")
    require(manual.MANUAL_SAVE_CONTRACT_VERSION == 2, "manual-save runtime contract changed")
    require(manual.MANUAL_SAVE_COMMAND == "save_position_image_archive", "manual-save command changed")
    manual_xseq_path = MANUAL_DIR / "SUB_CleanroomManualSavePosition_ReadOnly.xseq"
    manual_xseq_root = ET.parse(manual_xseq_path).getroot()
    statement_names = [statement.get("Name", "") for statement in manual_xseq_root.iter("Statement")]
    require(statement_names.count("GetAnalogOut") == 4, "manual-save analog readback count changed")
    require(statement_names.count("QueryStage") == 20, "manual-save pose query count changed")
    require(statement_names.count("Grab") == 1, "manual-save grab count changed")
    require(statement_names.count("IMAQWriteFile") == 1, "manual-save image-write count changed")
    require("MoveStage" not in statement_names and "SetAnalogOut" not in statement_names,
            "manual-save XSEQ introduced motion or lighting writes")
    grab_index = statement_names.index("Grab")
    write_index = statement_names.index("IMAQWriteFile")
    query_indices = [index for index, name in enumerate(statement_names) if name == "QueryStage"]
    require(sum(index < grab_index for index in query_indices) == 10,
            "manual-save before-grab pose bracket changed")
    require(sum(grab_index < index < write_index for index in query_indices) == 10,
            "manual-save after-grab pose bracket changed")
    manual_xseq_text = manual_xseq_path.read_text(encoding="iso-8859-1")
    for required_text in (
        "manual_save_contract_version",
        "before_camera_machine_x_um",
        "after_camera_machine_x_um",
        "d_BeforeCameraXUm",
        "d_AfterCameraXUm",
    ):
        require(required_text in manual_xseq_text, f"manual-save XSEQ lost {required_text}")
    manual_layout = json.loads(
        (PYTHON_ENV / "log/manual_saved_position_images/layout_placeholder.json").read_text(encoding="utf-8")
    )
    expected_save_labels = [str(choice["save_label"]) for choice in manual.MANUAL_SAVE_CHOICES]
    require(manual_layout.get("schema_version") == 3
            and manual_layout.get("manual_save_contract_version") == 2,
            "manual-save layout version changed")
    require(manual_layout.get("save_labels") == expected_save_labels,
            "manual-save layout choices differ from the runtime selector")

    expected_profile_ids = set(workflow.CAPTURE_SPECS) - {"2.2.1", "6.2.1", "4.1.3R"}
    for document, label in ((profiles, "deployed"), (source_profiles, "calibration")):
        require(document.get("capture_id_scheme") == workflow.CAPTURE_ID_SCHEME,
                f"{label} detector capture-name scheme changed")
        require(document.get("chip_specific_overrides_allowed") is False,
                f"{label} detector permits chip-specific overrides")
        require(set(document.get("profiles", {})) == expected_profile_ids,
                f"{label} detector profile inventory changed")
    require(len(profiles["profiles"]) == 27, "detector profile count changed")

    require(workflow.DEFAULT_BALL_DIAMETER_UM == 500.0, "ball diameter changed")
    require(workflow.LASER_RECTANGLE_SHORT_EDGE_UM == 500.0, "top laser scale changed")
    require(workflow.LASER_RECTANGLE_SIDEVIEW_SHORT_EDGE_UM == 150.0, "side laser scale changed")
    require(workflow.LASER_CLEARANCE_UM == 100.0, "pre-fine clearance changed")
    require(workflow.BALL_1_PARK_DELTA_Z_UM == 500.0, "Ball 1 park changed")
    require(workflow.FINAL_TARGETS_UM == {
        "ball_1": {"machine_x_um": 339.0, "machine_y_um": 0.0, "machine_z_um": 0.0},
        "ball_2": {"machine_x_um": 989.0, "machine_y_um": 0.0, "machine_z_um": 0.0},
    }, "final targets changed")
    require(workflow.FINAL_PLACEMENT_TRANSITION_ORDER == ("9.1.0", "9.2.0"), "final order changed")
    require(workflow.TRANSITION_SPECS["4.2.0"] == {
        "target": "ball_1", "kind": "park_ball_1", "ball_capture_id": "4.1.4B"
    }, "Ball 1 park transition changed")
    require([spec["kind"] for spec in workflow.TRANSITION_SPECS.values()].count("park_ball_1") == 1,
            "park transition count changed")
    require(workflow.CAPTURE_LIGHTING_PRESETS == preflight.EXPECTED_CAPTURE_LIGHTING_SETTINGS,
            "lighting contract differs between workflow and preflight")
    require(workflow.SIDE_Y_CONVENTION == "p_lasing_short_origin_air_to_lasing_signed_axis_v3", "side-Y convention changed")
    require(workflow.FINE_XZ_ANCHOR_CONVENTION == "fine_top_rectangle_and_ball_machine_xz_with_camera_compensation_v2",
            "fine X/Z convention changed")
    require(workflow.TOP_X_COORDINATE_CONVENTION == "trench_left_x0__z_bottom_to_top__x_clockwise_from_z__align_x_positive_v1",
            "top-X convention changed")

    require(optical.SCHEMA_VERSION == 1 and optical.FRAMES_PER_SAMPLE == 3, "optical sampling contract changed")
    require(optical.Y_SCAN_HALF_RANGE_UM == 5.0 and optical.Y_SCAN_STEP_UM == 1.0,
            "optical Ball 2 Y scan changed")
    require(optical.Z_SEARCH_STEP_UM == 1.0, "visible-spot Z step changed")
    require(optical.POSITIVE_ALIGN_X_TO_IMAGE_RIGHT is True and optical.POSITIVE_ALIGN_Z_TO_IMAGE_UP is True,
            "top-view optical axis signs changed")
    require(optical.OPTIMIZER_INITIAL_STEP_UM == 1.0 and optical.OPTIMIZER_MIN_STEP_UM == 0.1,
            "gradient step contract changed")
    require(tuple(optical.OPTIMIZER_AXIS_ORDER) == (
        "Align_X2", "Align_Z2", "Align_Y2", "Align_X1", "Align_Z1", "Align_Y1"
    ), "six-axis optimizer order changed")
    require(peak_scan.WINDOW_SIZE == 5 and peak_scan.BATCH_SIZE == 5,
            "autofocus sample window changed")
    require(peak_scan.MAX_STEP_UM == 500.0 and peak_scan.MIN_REFINEMENT_STEP_UM == 25.0,
            "autofocus bounds changed")

    scanned = "\n".join((PYTHON_ENV / name).read_text(encoding="utf-8") for name in (
        "cleanroom_workflow.py", "cleanroom_review_ui.py", "cleanroom_optical_alignment.py"
    ))
    require("rb_detection.confidence" not in scanned and "YELLOW_UNSUPPORTED" not in scanned,
            "detector output became a runtime guard")
    for retired in ("Z_SEARCH_HALF_RANGE_UM", "OPTIMIZER_HALF_RANGE_UM", "z_fallback"):
        require(retired not in scanned, f"invented optical search bound returned: {retired}")


def check_trusted_provenance() -> None:
    require(sha256_path(PROTOTYPES_PATH) == PROTOTYPES_SHA256, "deployed statement prototype snapshot changed")
    expected = {
        "1.1": "5549dc3ccd6ac51ab0c7181c226d6a769c58bff7e865b28389521c8d4d09b709",
        "2.1.1": "122f049dc554a5ff8d635abbb4b011068813775f8c95f540b2e74c4cc1be29cb",
        "3.1": "0bb80f037f044e3b386bed2b2175d5a20d70e0d0c40ded12fbabdb48c086792d",
        "4.1.1": "cc5db65f8f2b56f008993bf1c85fcfa5fa9b66391c799ff5cd8757e2d4579949",
    }
    for folder, digest in expected.items():
        path = V20_ROOT / "provenance/v13_manual_saved_entry_positions" / folder / "metadata.json"
        require(sha256_path(path) == digest, f"trusted pose metadata changed: {folder}")


def check_no_external_source_dependencies() -> None:
    paths = [*PYTHON_ENV.glob("*.py"), *TOOLS_DIR.glob("*.py")]
    paths = [path for path in paths if path.resolve() != Path(__file__).resolve()]
    forbidden = (
        "from " + "migrations",
        "import " + "migrations",
        "cleanroom " + "code/",
        "cleanroom " + "code\\",
        "C:\\Users\\" + "chenj",
    )
    for path in paths:
        source = path.read_text(encoding="utf-8")
        for term in forbidden:
            require(term not in source, f"external source dependency {term!r} in {path.relative_to(V20_ROOT)}")


def check_tools_and_preflight() -> None:
    active = run_checked([sys.executable, "-B", str(TOOLS_DIR / "validate_active_cleanroom_changes.py")], cwd=V20_ROOT)
    require("validation passed" in active.stdout, "active behavior validator produced no success result")
    preflight = run_checked([sys.executable, "-B", str(PYTHON_ENV / "cleanroom_preflight_check.py")], cwd=V20_ROOT)
    require("all expected cleanroom entry points are present" in preflight.stdout,
            "preflight did not validate V20 entry points")
    role_setter = run_checked([sys.executable, "-B", str(TOOLS_DIR / "cleanroom_role_setter.py"), "--list-missing"], cwd=V20_ROOT)
    require("missing" in role_setter.stdout, "role setter produced no package-local missing-role inventory")
    demo = run_checked([sys.executable, "-B", str(TOOLS_DIR / "demo_cleanroom_review_ui.py"), "--list"], cwd=V20_ROOT)
    require("bundled_standard" in demo.stdout, "demo source list lost bundled standard images")


def check_isolated_regeneration() -> None:
    def comparable(relative: str, root: Path) -> object:
        path = root / relative
        if relative == "measurement_plan.json":
            payload = json.loads(path.read_text(encoding="utf-8"))
            payload.pop("generated_at_utc", None)
            return payload
        return path.read_bytes()

    before = {relative: comparable(relative, V20_ROOT) for relative in GENERATED_RELATIVE_PATHS}
    with tempfile.TemporaryDirectory(prefix="migration_v20_validate_") as temporary:
        isolated_root = Path(temporary) / "migration_v20"
        shutil.copytree(
            V20_ROOT,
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
        ("file_hash_manifest", check_hash_manifest),
        ("syntax_and_serialization", check_syntax_and_serialization),
        ("data_and_behavior_contracts", check_data_and_behavior_contracts),
        ("trusted_provenance", check_trusted_provenance),
        ("external_dependency_scan", check_no_external_source_dependencies),
        ("tools_and_preflight", check_tools_and_preflight),
        ("isolated_regeneration", check_isolated_regeneration),
    )
    for name, check in checks:
        check()
        print(f"[ok] {name}")
    print("Migration V20 is self-contained and repository-audited for staged deployment.")
    print("Physical machine commissioning is still required.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
