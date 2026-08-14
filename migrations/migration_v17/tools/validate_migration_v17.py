"""Validate Migration V17 as a self-contained repository-audited package."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from typing import Sequence
import xml.etree.ElementTree as ET


V17_ROOT = Path(__file__).resolve().parents[1]
PYTHON_ENV = V17_ROOT / "python_env"
WORKFLOW_DIR = V17_ROOT / "SUB_cleanroom_vision_workflow"
MANUAL_DIR = V17_ROOT / "SUB_cleanroom_manual"
PROTOTYPES_PATH = V17_ROOT / "provenance/deployed_statement_prototypes_2026-08-04.xml"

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
    "SUB_CleanroomLoadRun_MoveToPosition_Guarded.xseq",
    "SUB_CleanroomResumeFromLoadedCheckpoint_Guarded.xseq",
}
EXPECTED_XSEQ = EXPECTED_WORKFLOW_XSEQ | EXPECTED_MANUAL_XSEQ
EXPECTED_RUNTIME_FILES = {
    "_cleanroom_autofocus_subprocess_runner.py",
    "_cleanroom_manual_save_subprocess_runner.py",
    "cleanroom_autofocus.py",
    "cleanroom_data.json",
    "cleanroom_detection_support.py",
    "cleanroom_focus_metrics.py",
    "cleanroom_loaded_run_ui.py",
    "cleanroom_manual_save.py",
    "cleanroom_preflight_check.py",
    "cleanroom_review_ui.py",
    "cleanroom_workflow.py",
    "hill_climb.py",
    "patch_tmpython_stdout.py",
    "peak_scan.py",
    "requirements.txt",
    "vision_recognition_lab.py",
}
EXPECTED_TOOL_FILES = {
    "cleanroom_role_setter.py",
    "demo_capture_placeholders.json",
    "demo_cleanroom_review_ui.py",
    "generate_cleanroom_yase.py",
    "validate_migration_v17.py",
}
EXPECTED_STANDARD_IMAGES = {
    "2.1.1.PNG",
    "2.2.1.PNG",
    "3.1.1.PNG",
    "4.1.1.PNG",
    "4.1.3.PNG",
    "4.1.4.PNG",
    "6.1.1.PNG",
    "6.2.1.PNG",
    "7.1.1.PNG",
    "8.1.1.PNG",
    "8.1.3.PNG",
    "8.1.4.PNG",
}
EXPECTED_REFERENCE_IMAGES = EXPECTED_STANDARD_IMAGES | {"1.1.1.PNG"}
EXPECTED_LOG_FILES = {
    "README.md",
    "cleanroom_run_evidence/README.md",
    "manual_saved_position_images/README.md",
    "manual_saved_position_images/layout_placeholder.json",
}
GENERATED_RELATIVE_PATHS = {
    "measurement_plan.json",
    "python_env/cleanroom_data.json",
    *(f"SUB_cleanroom_vision_workflow/{name}" for name in EXPECTED_WORKFLOW_XSEQ),
    *(f"SUB_cleanroom_manual/{name}" for name in EXPECTED_MANUAL_XSEQ),
    *(f"data/standard_images/newhead/{name}" for name in EXPECTED_STANDARD_IMAGES),
}
FORBIDDEN_EXTERNAL_SOURCE_TEXT = (
    "from migrations",
    "import migrations",
    "cleanroom code/",
    "cleanroom code\\",
    "C:\\Users\\chenj",
)
FORBIDDEN_XSEQ_STATEMENTS = {
    "DisplayExtdSelectionDialog",
    "DisplaySelectionDialog",
    "DisplayMessage",
    "MessageBox",
    "MsgBox",
}
PROTOTYPES_SHA256 = "7b48f06fa4b2fe2476a4ca7542dd0acbe221d5d53d279c0c201f377e5c2d5eab"


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def sha256_path(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run_checked(
    command: Sequence[str],
    *,
    cwd: Path,
    input_text: str | None = None,
) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(command, cwd=cwd, text=True, capture_output=True, input=input_text)
    if result.returncode:
        raise RuntimeError(
            f"command failed ({result.returncode}): {' '.join(command)}\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )
    return result


def xseq_paths(root: Path = V17_ROOT) -> list[Path]:
    return sorted((root / "SUB_cleanroom_vision_workflow").glob("*.xseq")) + sorted(
        (root / "SUB_cleanroom_manual").glob("*.xseq")
    )


def check_file_layout() -> None:
    require(V17_ROOT.name == "migration_v17", f"unexpected package folder: {V17_ROOT}")
    runtime_files = {path.name for path in PYTHON_ENV.iterdir() if path.is_file()}
    require(runtime_files == EXPECTED_RUNTIME_FILES, f"runtime file mismatch: {sorted(runtime_files ^ EXPECTED_RUNTIME_FILES)}")
    workflow_xseq = {path.name for path in WORKFLOW_DIR.glob("*.xseq")}
    require(workflow_xseq == EXPECTED_WORKFLOW_XSEQ, f"workflow XSEQ mismatch: {sorted(workflow_xseq ^ EXPECTED_WORKFLOW_XSEQ)}")
    manual_xseq = {path.name for path in MANUAL_DIR.glob("*.xseq")}
    require(manual_xseq == EXPECTED_MANUAL_XSEQ, f"manual XSEQ mismatch: {sorted(manual_xseq ^ EXPECTED_MANUAL_XSEQ)}")
    tool_files = {path.name for path in (V17_ROOT / "tools").iterdir() if path.is_file()}
    require(tool_files == EXPECTED_TOOL_FILES, f"tool file mismatch: {sorted(tool_files ^ EXPECTED_TOOL_FILES)}")
    standard = {path.name for path in (V17_ROOT / "data/standard_images/newhead").glob("*.PNG")}
    reference = {path.name for path in (V17_ROOT / "reference_data/newhead").glob("*.PNG")}
    require(standard == EXPECTED_STANDARD_IMAGES, f"standard-image mismatch: {sorted(standard ^ EXPECTED_STANDARD_IMAGES)}")
    require(reference == EXPECTED_REFERENCE_IMAGES, f"reference-image mismatch: {sorted(reference ^ EXPECTED_REFERENCE_IMAGES)}")
    log_files = {
        path.relative_to(PYTHON_ENV / "log").as_posix()
        for path in (PYTHON_ENV / "log").rglob("*")
        if path.is_file()
    }
    require(log_files == EXPECTED_LOG_FILES, f"log skeleton contains missing/operational files: {sorted(log_files ^ EXPECTED_LOG_FILES)}")
    metadata = list((V17_ROOT / "provenance/v13_manual_saved_entry_positions").glob("*/metadata.json"))
    require(len(metadata) == 4, "expected exactly four trusted V13 manual metadata files")
    reviewed_coarse = {path.name for path in (V17_ROOT / "provenance/reviewed_coarse_source_images").glob("*.bmp")}
    require(reviewed_coarse == {"2.1.1.bmp", "6.1.1.bmp"}, "reviewed coarse source-image inventory changed")


def check_data_contracts() -> None:
    data = json.loads((PYTHON_ENV / "cleanroom_data.json").read_text(encoding="utf-8"))
    defaults = json.loads((V17_ROOT / "reference_data/vision_role_defaults.json").read_text(encoding="utf-8"))
    measurement = json.loads((V17_ROOT / "measurement_plan.json").read_text(encoding="utf-8"))
    manifest = json.loads((V17_ROOT / "package_manifest.json").read_text(encoding="utf-8"))
    require(data.get("schema_version") == 3, "cleanroom_data schema must be 3")
    data_defaults = data.get("role_defaults")
    require(isinstance(data_defaults, dict), "cleanroom_data role defaults are missing")
    require(data_defaults.get("schema_version") == 3, "generated role-default schema must be 3")
    generated_capture_defaults = data_defaults.get("capture_defaults")
    require(isinstance(generated_capture_defaults, dict), "generated capture-role maps are missing")
    require(len(generated_capture_defaults) == 18, "generated role defaults must cover all 18 captures")
    require(all(not roles for roles in generated_capture_defaults.values()), "generated V17 role maps must start empty")
    require(data.get("role_default_source") == "reference_data/vision_role_defaults.json", "wrong role-default source")
    require(measurement.get("schema_version") == 3, "measurement plan schema must be 3")
    require(defaults.get("schema_version") == 3, "role-default schema must be 3")
    capture_defaults = defaults.get("capture_defaults")
    require(capture_defaults == {}, "V17 source role defaults must start empty")
    require("V17" in str(data.get("description")), "active data is not labelled V17")
    require(manifest.get("migration") == "v17", "package manifest is not V17")
    require(
        manifest.get("expected_counts")
        == {
            "xseq": 16,
            "workflow_xseq": 6,
            "manual_xseq": 10,
            "runtime_python_modules_and_requirements": 15,
            "standard_capture_images": 12,
            "reference_images": 13,
            "trusted_manual_metadata_files": 4,
            "deployed_statement_prototype_snapshots": 1,
            "archived_reviewed_coarse_source_images": 2,
        },
        "package manifest expected counts do not match V17 layout",
    )
    require(measurement["physical_constants_um"]["entry_clearance_above_entry_target_um"] == 20000.0, "measurement plan lost 20000 um entry clearance")
    require(measurement["physical_constants_um"]["trench_raised_top_clearance_um"] == 700.0, "measurement plan lost 700 um raised clearance")
    require(measurement["physical_constants_um"]["default_overhang_um"] == 50.0, "measurement plan lost 50 um overhang default")
    require(measurement["physical_constants_um"]["laser_clearance_um"] == 50.0, "measurement plan lost 50 um pre-fine surface clearance")
    require(measurement["final_targets_um"]["ball_1"]["machine_x_um"] == 339.0, "wrong Ball 1 final Machine-X target")
    require(measurement["final_targets_um"]["ball_2"]["machine_x_um"] == 989.0, "wrong Ball 2 final Machine-X target")
    require(measurement["final_targets_um"]["center_spacing_um"] == 650.0, "wrong final center spacing")
    require(measurement["final_surface_gaps_um"]["ball_1_to_ball_2_surface_gap_um"] == 150.0, "wrong inter-ball surface gap")
    require("side_z_stage_convention" not in measurement["position_anchor_policy"], "measurement plan still exposes side-derived Machine Z")
    require(measurement["motion_ordering_policy"]["entry_axis_order"] == ["machine_y_um", "machine_z_um", "machine_x_um", "machine_y_um"], "wrong entry axis order")
    require(measurement["motion_ordering_policy"]["final_ball_order"] == ["ball_2", "ball_1"], "wrong final ball order")


def check_complaint_fix_contracts() -> None:
    """Assert the operator-approved complaint fixes from package-local sources."""

    manifest = json.loads((V17_ROOT / "package_manifest.json").read_text(encoding="utf-8"))
    complaint_contract = manifest.get("complaint_fix_contract")
    require(isinstance(complaint_contract, dict), "package manifest has no complaint-fix contract")
    require(
        set(complaint_contract) == {
            "1_2",
            "3_30",
            "10",
            "11_12_21_26",
            "15_22",
            "17",
            "19",
            "25",
            "27",
            "29",
        },
        "package manifest complaint-fix inventory changed",
    )

    active_roots = (PYTHON_ENV, MANUAL_DIR, WORKFLOW_DIR, V17_ROOT / "reference_data")
    schema_two_markers = (
        "SCHEMA_VERSION = 2",
        '"schema_version": 2',
        "&quot;schema_version&quot;:2",
        "&quot;schema_version&quot;: 2",
    )
    offenders: list[str] = []
    for root in active_roots:
        for path in root.rglob("*"):
            if not path.is_file() or path.suffix.lower() not in {".py", ".json", ".xseq"}:
                continue
            if path.is_relative_to(PYTHON_ENV / "log"):
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
            if any(marker in text for marker in schema_two_markers):
                offenders.append(path.relative_to(V17_ROOT).as_posix())
    require(not offenders, f"active V17 schema-2 payloads remain: {offenders}")

    generator_source = (V17_ROOT / "tools/generate_cleanroom_yase.py").read_text(encoding="utf-8")
    review_source = (PYTHON_ENV / "cleanroom_review_ui.py").read_text(encoding="utf-8")
    workflow_source = (PYTHON_ENV / "cleanroom_workflow.py").read_text(encoding="utf-8")
    manual_source = (PYTHON_ENV / "cleanroom_manual_save.py").read_text(encoding="utf-8")
    autofocus_source = (PYTHON_ENV / "cleanroom_autofocus.py").read_text(encoding="utf-8")
    focus_source = (PYTHON_ENV / "cleanroom_focus_metrics.py").read_text(encoding="utf-8")

    require("CALIBRATION_FINAL_ELEVATION_UM = 5000.0" in generator_source, "1.0/5.0 5000 um elevation is missing")
    require('"source": "retake_preserved_role"' in review_source, "retake does not preserve confirmed roles")
    require("TOWER_MOVEMENT_PREVIEW_IDS" in review_source and "CAMERA_MOVEMENT_PREVIEW_IDS" in review_source, "movement-aware preview sets are missing")
    require("NEXT_ZOOM_CAPTURE_BY_SOURCE" in review_source, "zoom-only next-step indication is missing")
    require("measurement_scale_indicators" in review_source, "measurement scaling preview is missing")
    require("self.after_idle(self.open_role_dropdown)" in review_source, "accepted detection does not open the next role")
    require("MIN_REFINEMENT_STEP_UM = 50.0" in autofocus_source, "autofocus 50 um refinement floor is missing")
    require("BoxShape" in focus_source and "AnnulusShape" not in focus_source, "autofocus is not box-only")
    require("chip_reference" not in workflow_source, "coarse workflow still contains a chip-edge role")
    require("ball center aligned to laser rectangle bottom line" in workflow_source, "coarse Machine-Z bottom-line rule is missing")
    require('"save_label": "9.0"' in manual_source, "manual save final position 9.0 is missing")
    require('CUSTOM_SAVE_LABEL = "custom"' in manual_source, "manual save custom-name choice is missing")

    final_xseq = (WORKFLOW_DIR / "SUB_CleanroomFinalPlacement_BothBalls_Guarded.xseq").read_text(encoding="utf-8")
    for expected in ("-37467.75", "-44196.75", "-97566.75", "1000", "review_final_inspection"):
        require(expected in final_xseq, f"final inspection XSEQ is missing {expected}")


def check_file_hash_manifest() -> None:
    manifest_path = V17_ROOT / "file_manifest_sha256.json"
    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    require(payload.get("algorithm") == "sha256", "file manifest must use sha256")
    expected = payload.get("files")
    require(isinstance(expected, dict), "file manifest has no files object")
    actual_paths = {
        path.relative_to(V17_ROOT).as_posix()
        for path in V17_ROOT.rglob("*")
        if path.is_file()
        and path != manifest_path
        and "__pycache__" not in path.relative_to(V17_ROOT).parts
        and path.suffix.lower() != ".pyc"
    }
    require(set(expected) == actual_paths, f"file-manifest path mismatch: {sorted(set(expected) ^ actual_paths)}")
    for relative, expected_hash in expected.items():
        require(sha256_path(V17_ROOT / relative) == expected_hash, f"SHA-256 mismatch: {relative}")


def check_trusted_position_provenance() -> None:
    data = json.loads((PYTHON_ENV / "cleanroom_data.json").read_text(encoding="utf-8"))
    sources = {
        "1.1": ("1.1", "tower_1", "5549dc3ccd6ac51ab0c7181c226d6a769c58bff7e865b28389521c8d4d09b709"),
        "2.1": ("2.1.1", "tower_1", "122f049dc554a5ff8d635abbb4b011068813775f8c95f540b2e74c4cc1be29cb"),
        "5.1": ("3.1", "tower_2", "0bb80f037f044e3b386bed2b2175d5a20d70e0d0c40ded12fbabdb48c086792d"),
        "6.1": ("4.1.1", "tower_2", "cc5db65f8f2b56f008993bf1c85fcfa5fa9b66391c799ff5cd8757e2d4579949"),
    }
    settings = ("exposure", "Illu_Coax", "Illu_1", "Illu_2", "zoom_um")
    require(set(sources).issubset(data["stored_positions"]), "active trusted positions are missing")
    for active_id, (legacy_folder, tower, expected_hash) in sources.items():
        path = V17_ROOT / "provenance/v13_manual_saved_entry_positions" / legacy_folder / "metadata.json"
        require(sha256_path(path) == expected_hash, f"trusted V13 hash changed for active {active_id}")
        metadata = json.loads(path.read_text(encoding="utf-8"))
        stored = data["stored_positions"][active_id]
        for group in (tower, "camera", "zoom"):
            require(stored["machine_positions_um"][group] == metadata["machine_positions_um"][group], f"active {active_id} {group} differs from trusted legacy {metadata['position_id']}")
        for setting in settings:
            require(stored["camera_settings"][setting] == metadata["camera_settings"][setting], f"active {active_id} {setting} differs from trusted metadata")
    require(data["stored_positions"]["5.1"]["machine_positions_um"]["tower_2"] == json.loads((V17_ROOT / "provenance/v13_manual_saved_entry_positions/3.1/metadata.json").read_text(encoding="utf-8"))["machine_positions_um"]["tower_2"], "legacy 3.1 was not mapped to active 5.1")
    require(data["stored_positions"]["6.1"]["machine_positions_um"]["tower_2"] == json.loads((V17_ROOT / "provenance/v13_manual_saved_entry_positions/4.1.1/metadata.json").read_text(encoding="utf-8"))["machine_positions_um"]["tower_2"], "legacy 4.1 was not mapped to active 6.1")
    archived = {
        "2.1.1.bmp": "6125f4c4c0255b9d07e4b4ef74d1af0d81e40fa26e4735673a7a776e5aed04eb",
        "6.1.1.bmp": "2bf06060057524419b06a120ba100676793520fa4c1c3cc669a78b2710a4ef4f",
    }
    for name, expected_hash in archived.items():
        image_path = V17_ROOT / "provenance/reviewed_coarse_source_images" / name
        require(sha256_path(image_path) == expected_hash, f"archived reviewed image hash changed: {name}")


def parameter_signature(statement: ET.Element) -> tuple[tuple[str, str, str], ...]:
    return tuple(
        (parameter.attrib.get("Name", ""), parameter.attrib.get("Type", ""), parameter.attrib.get("Direction", ""))
        for parameter in statement.findall("Parameter")
    )


def check_deployed_statement_contracts() -> None:
    require(sha256_path(PROTOTYPES_PATH) == PROTOTYPES_SHA256, "deployed prototypes snapshot hash changed")
    prototypes: dict[tuple[str, str], set[tuple[tuple[str, str, str], ...]]] = {}
    for statement in ET.parse(PROTOTYPES_PATH).getroot().findall("Statement"):
        key = (statement.attrib.get("Name", ""), statement.attrib.get("Library", ""))
        prototypes.setdefault(key, set()).add(parameter_signature(statement))
    used = set()
    for path in xseq_paths():
        for statement in ET.parse(path).getroot().findall("Statement"):
            key = (statement.attrib.get("Name", ""), statement.attrib.get("Library", ""))
            require(key in prototypes, f"{path.name}: invented/unregistered statement {key}")
            require(parameter_signature(statement) in prototypes[key], f"{path.name}: parameter prototype differs from deployed snapshot for {key}")
            used.add(key)
    require(len(used) >= 20, "implausibly small deployed statement coverage")


def check_xseq_python_and_modal_contracts() -> None:
    allowed_calls = {
        "cleanroom_workflow": {"CleanroomWorkflowStep", "CleanroomVisionReviewStep"},
        "cleanroom_manual_save": {"CleanroomManualSavePositionStep"},
        "cleanroom_autofocus": {"CleanroomAutofocusStep"},
    }
    for path in xseq_paths():
        statements = ET.parse(path).getroot().findall("Statement")
        names = [statement.attrib.get("Name", "") for statement in statements]
        require(not (set(names) & FORBIDDEN_XSEQ_STATEMENTS), f"{path.name}: YASE modal statement remains")
        for move_index, name in enumerate(names):
            if name != "MoveStage":
                continue
            next_move = next(
                (index for index in range(move_index + 1, len(names)) if names[index] == "MoveStage"),
                len(names),
            )
            next_query = next(
                (index for index in range(move_index + 1, next_move) if names[index] == "QueryStage"),
                None,
            )
            require(next_query is not None, f"{path.name}: MoveStage is not followed by a fresh QueryStage before the next move")
            require(
                "SEQ::SUB_SYS_AxisWaitFinishList" in names[move_index + 1:next_query],
                f"{path.name}: MoveStage readback occurs before the axis wait",
            )
        calls = [statement for statement in statements if statement.attrib.get("Name") == "TMPython_ExecuteScript"]
        require(calls, f"{path.name}: expected TMPython validation/readback call is missing")
        for call in calls:
            values = {
                parameter.attrib.get("Name", ""): parameter.attrib.get("StringValue") or parameter.attrib.get("VariableName") or ""
                for parameter in call.findall("Parameter")
            }
            require(values.get("Interpreter") == "Python_310_PYTHON_AUTOMATION_INTERPRETER", f"{path.name}: wrong interpreter")
            module = values.get("Module")
            require(module in allowed_calls, f"{path.name}: nonexistent/unapproved Python module {module!r}")
            require(values.get("Class") in allowed_calls[module], f"{path.name}: nonexistent/unapproved Python class")
            for parameter_name in ("ParamIn", "ParamOut"):
                parameter = call.find(f"Parameter[@Name='{parameter_name}']")
                require(parameter is not None and parameter.attrib.get("ValueType") == "Variable", f"{path.name}: {parameter_name} must be a variable")
        if path.name == "SUB_CleanroomManualSavePosition_ReadOnly.xseq":
            require("MoveStage" not in names and "SetAnalogOut" not in names, "manual saver must not move or set outputs")
            require(names.count("QueryStage") == 10 and names.count("GetAnalogOut") == 4, "manual saver readback inventory changed")


def check_no_external_source_dependencies() -> None:
    sources = [
        *PYTHON_ENV.glob("*.py"),
        *(path for path in (V17_ROOT / "tools").glob("*.py") if path.resolve() != Path(__file__).resolve()),
    ]
    for path in sources:
        text = path.read_text(encoding="utf-8")
        for forbidden in FORBIDDEN_EXTERNAL_SOURCE_TEXT:
            require(forbidden not in text, f"{path.relative_to(V17_ROOT)} contains external source reference {forbidden!r}")
    for path in xseq_paths():
        text = path.read_text(encoding="utf-8")
        for forbidden in (
            "Python_310_ALIGNMENT_TEST",
            "Python_37_PYTHON_AUTOMATION_INTERPRETER",
            "#SM_PROCESS#\\Python",
            'Name="Input JSON"',
            'Name="Result JSON"',
            "C:\\Users\\",
        ):
            require(forbidden not in text, f"{path.name} contains forbidden machine contract {forbidden!r}")


def run_imports_geometry_and_detection(root: Path) -> None:
    script = f'''
import json
from datetime import datetime
from pathlib import Path
import re
import sys
import tempfile

root = Path({str(root)!r}).resolve()
python_env = root / "python_env"
sys.path.insert(0, str(python_env))
sys.path.insert(0, str(root / "tools"))

import cleanroom_autofocus
import cleanroom_detection_support
import cleanroom_focus_metrics
import cleanroom_loaded_run_ui
import cleanroom_manual_save
import cleanroom_preflight_check
import cleanroom_review_ui
import cleanroom_workflow
import generate_cleanroom_yase
import hill_climb
import peak_scan
import vision_recognition_lab
import _cleanroom_autofocus_subprocess_runner
import _cleanroom_manual_save_subprocess_runner

modules = (
    cleanroom_autofocus, cleanroom_detection_support, cleanroom_focus_metrics,
    cleanroom_loaded_run_ui, cleanroom_manual_save, cleanroom_preflight_check, cleanroom_review_ui,
    cleanroom_workflow, hill_climb, peak_scan, vision_recognition_lab,
    _cleanroom_autofocus_subprocess_runner, _cleanroom_manual_save_subprocess_runner,
)
for module in modules:
    assert Path(module.__file__).resolve().parent == python_env, (module.__name__, module.__file__)
assert Path(generate_cleanroom_yase.__file__).resolve().parent == root / "tools"
assert cleanroom_review_ui.DETECTION_IMPORT_ERROR is None, cleanroom_review_ui.DETECTION_IMPORT_ERROR

cw = cleanroom_workflow
assert cw.SCHEMA_VERSION == 3
assert cleanroom_manual_save.SCHEMA_VERSION == 3
assert cw.CAPTURE_CONTRACT_VERSION == 4
assert generate_cleanroom_yase.CALIBRATION_FINAL_ELEVATION_UM == 5000.0
assert generate_cleanroom_yase.MANUAL_SAVE_SCHEMA_VERSION == 3
assert {{choice["save_label"] for choice in cleanroom_manual_save.MANUAL_SAVE_CHOICES}} >= {{"9.0"}}
assert cleanroom_manual_save.CUSTOM_SAVE_LABEL == "custom"
assert cw.FINAL_INSPECTION_CAMERA_POSE_UM == {{
    "machine_x_um": -37467.750,
    "machine_y_um": -44196.750,
    "machine_z_um": -97566.750,
    "zoom_um": 1000.000,
}}
assert "chip_reference" not in repr(cw.ROLE_SPECS)
assert cw.capture_contract_payload("2.1.1")["top_x_coordinate_convention"] == cw.TOP_X_COORDINATE_CONVENTION
assert cw.capture_contract_payload("3.1.2")["fine_xz_anchor_convention"] == cw.FINE_XZ_ANCHOR_CONVENTION
assert cw.capture_contract_payload("4.1.4")["final_x_target_convention"] == cw.FINAL_X_TARGET_CONVENTION
local_before = datetime.now().astimezone()
local_run_id = cw.new_run_id()
local_after = datetime.now().astimezone()
local_match = re.fullmatch(
    r"([0-9]{{8}}T[0-9]{{6}})_local_([pm][0-9]{{4}})_([0-9a-f]{{8}})",
    local_run_id,
)
assert local_match, local_run_id
assert local_match.group(1) in (
    local_before.strftime("%Y%m%dT%H%M%S"),
    local_after.strftime("%Y%m%dT%H%M%S"),
)
def encoded_local_offset(moment):
    raw = moment.strftime("%z")
    return ("p" if raw.startswith("+") else "m") + raw[1:]
assert local_match.group(2) in (
    encoded_local_offset(local_before), encoded_local_offset(local_after)
)
assert cw.DEFAULT_BALL_RADIUS_UM == 250.0
assert cw.TRENCH_SIDE_SURFACE_GAP_UM == 150.0
assert cw.DEFAULT_BALL_RADIUS_UM + cw.TRENCH_SIDE_SURFACE_GAP_UM == 400.0
assert cw.TRENCH_RAISED_TOP_CLEARANCE_UM == 700.0
assert -(cw.TRENCH_RAISED_TOP_CLEARANCE_UM + cw.DEFAULT_BALL_RADIUS_UM) == -950.0
assert cw.ENTRY_CLEARANCE_ABOVE_ENTRY_TARGET_UM == 20000.0
assert cw.LOADED_POSITION_CLEARANCE_UM == 20000.0
assert cw.CAPTURE_SETTINGS_SETTLE_DELAY_MS == 100
assert cw.LASER_RECTANGLE_SIDEVIEW_SHORT_EDGE_UM == 150.0
assert cw.DEFAULT_OVERHANG_UM == 50.0
assert cw.LASER_CLEARANCE_UM == 50.0
assert 250.0 + cw.LASER_CLEARANCE_UM + cw.DEFAULT_BALL_RADIUS_UM == 550.0
assert -250.0 - cw.LASER_CLEARANCE_UM - cw.DEFAULT_BALL_RADIUS_UM == -550.0
assert cw.FINAL_MACHINE_X_OFFSET_UM == 50.0
assert cw.FINAL_BASE_TARGET_X_UM == {{"ball_1": 289.0, "ball_2": 939.0}}
assert cw.FINAL_TARGETS_UM["ball_1"]["machine_x_um"] == 339.0
assert cw.FINAL_TARGETS_UM["ball_2"]["machine_x_um"] == 989.0
assert cw.FINAL_CENTER_SPACING_UM == 650.0
assert (
    cw.FINAL_TARGETS_UM["ball_2"]["machine_x_um"]
    - cw.FINAL_TARGETS_UM["ball_1"]["machine_x_um"]
) == cw.FINAL_CENTER_SPACING_UM
assert cw.FINAL_SURFACE_GAPS_UM["overhang_avoidance_shift_um"] == 50.0
assert cw.FINAL_SURFACE_GAPS_UM["effective_source_to_ball_1_surface_gap_um"] == 89.0
assert cw.FINAL_SURFACE_GAPS_UM["ball_1_to_ball_2_surface_gap_um"] == 150.0
assert cw.FINAL_SURFACE_GAPS_UM["ball_2_to_taper_surface_gap_um"] == 39.0
assert cw.FINAL_PLACEMENT_TRANSITION_ORDER == ("9.1.0", "9.2.0")
assert tuple(cw.TRANSITION_SPECS[item]["target"] for item in cw.FINAL_PLACEMENT_TRANSITION_ORDER) == ("ball_2", "ball_1")
assert cw.TOP_VIEW_LINE_ROLES == (
    "laser_top_long_edge_topview", "laser_bottom_long_edge_topview", "trench_side_left",
)
assert all("laser_left_reference_topview" not in roles for roles in cw.ROLE_SPECS.values())
assert cw.ROLE_SPECS["2.1.1"].count("trench_side_left") == 1
assert cw.ROLE_SPECS["6.1.1"].count("trench_side_left") == 1
for capture_id, ball_role in (("3.1.2", "ball_1_side_ball"), ("7.1.2", "ball_2_side_ball")):
    assert set(cw.ROLE_SPECS[capture_id]) == {{
        "laser_lasing_edge_sideview", "laser_air_edge_sideview", "laser_short_edge_sideview",
        "trench_left_edge_sideview", ball_role,
    }}
    assert len(cw.ROLE_SPECS[capture_id]) == 5

fine_side_entries = {{
    "ball_1_side_ball": {{
        "shape_kind": "circle",
        "shape": {{"x": 75.0, "y": 150.0, "radius": 20.0}},
        "source": "validator",
    }},
    "laser_lasing_edge_sideview": {{
        "shape_kind": "line",
        "shape": {{"x1": 0.0, "y1": 100.0, "x2": 100.0, "y2": 100.0}},
        "source": "validator",
    }},
    "laser_air_edge_sideview": {{
        "shape_kind": "line",
        "shape": {{"x1": 0.0, "y1": 200.0, "x2": 100.0, "y2": 200.0}},
        "source": "validator",
    }},
    "laser_short_edge_sideview": {{
        "shape_kind": "line",
        "shape": {{"x1": 100.0, "y1": 100.0, "x2": 100.0, "y2": 200.0}},
        "source": "validator",
    }},
    "trench_left_edge_sideview": {{
        "shape_kind": "line",
        "shape": {{"x1": 50.0, "y1": 50.0, "x2": 50.0, "y2": 250.0}},
        "source": "validator",
    }},
}}
fine_side_session = cleanroom_review_ui.selected_session_payload(
    "3.1.2", (400, 300), fine_side_entries, overhang_um=50.0
)
fine_side_geometry = cw.side_geometry(fine_side_session, "ball_1_side_ball")
assert fine_side_geometry["P_lasing_trench_px"] == {{"x": 50.0, "y": 100.0}}
assert fine_side_geometry["P_lasing_short_px"] == {{"x": 100.0, "y": 100.0}}
assert fine_side_geometry["P_air_short_px"] == {{"x": 100.0, "y": 200.0}}
assert fine_side_geometry["overhang_segment_px"] == 50.0
assert fine_side_geometry["height_segment_px"] == 100.0
assert fine_side_geometry["overhang_image_unit"] == {{"x": 1.0, "y": 0.0}}
assert fine_side_geometry["overhang_um_per_pixel"] == 1.0
assert fine_side_geometry["side_y_down_image_unit"] == {{"x": 0.0, "y": -1.0}}
assert fine_side_geometry["scale_provenance"]["signed_axis"] == cw.SIDE_Y_CONVENTION
assert fine_side_geometry["overhang_scale_provenance"]["signed_axis"] == "P_lasing_trench_to_P_lasing_short_inspection_only"
assert fine_side_geometry["overhang_scale_provenance"]["used_for_tower_motion"] is False
assert fine_side_geometry["overhang_scale_provenance"]["source_roles"] == [
    "laser_lasing_edge_sideview", "laser_short_edge_sideview", "trench_left_edge_sideview",
]
assert not hasattr(cw, "side_center_z_um")
assert cw.side_center_y_down_um(fine_side_session, "ball_1_side_ball")["side_y_down_um"] == 75.0
assert cw.side_y_down_um_to_image_y_px(fine_side_geometry, 150.0) == 100.0
fine_side_indicators = cleanroom_review_ui.CleanroomReviewApp.side_geometry_review_indicators(fine_side_geometry)
point_indicators = {{item["label"]: item for item in fine_side_indicators if item["kind"] == "geometry_point"}}
assert set(point_indicators) == {{"P_lasing_trench", "P_lasing_short", "P_air_short"}}
scale_indicators = {{item["scale_source"]: item for item in fine_side_indicators if item["kind"] == "geometry_line"}}
assert set(scale_indicators) == {{"user_input", "fixed_workflow_constant"}}
user_scale = scale_indicators["user_input"]
assert (user_scale["x1"], user_scale["y1"], user_scale["x2"], user_scale["y2"]) == (50.0, 100.0, 100.0, 100.0)
assert user_scale["physical_distance_um"] == 50.0
assert user_scale["label"] == "USER INPUT scale: overhang = 50 um (default 50 um)"
fixed_scale = scale_indicators["fixed_workflow_constant"]
assert (fixed_scale["x1"], fixed_scale["y1"], fixed_scale["x2"], fixed_scale["y2"]) == (100.0, 100.0, 100.0, 200.0)
assert fixed_scale["physical_distance_um"] == 150.0
assert fixed_scale["label"] == "FIXED scale: side height = 150 um"

setting_result = cw.validate_setting_readbacks({{
    "setpoint_exposure": 200000.0,
    "actual_exposure": 199990.0,
    "setpoint_Illu_Coax": 0.05,
    "actual_Illu_Coax": 0.2,
}})
assert setting_result["ok"] and setting_result["action"] == "setting_readbacks_recorded"
assert setting_result["validated_settings"]["exposure"]["difference"] == -10.0
assert setting_result["validated_settings"]["exposure"]["actual_is_authoritative"] is True
assert "tolerance" not in setting_result["validated_settings"]["exposure"]
try:
    cw.validate_stage_readback({{
        "stage": "Align_Y1", "expected_target_um": 100.0,
        "readback_um": 90.0, "tolerance_um": 1.0,
    }})
except ValueError as error:
    assert "tolerance is 1.000000 um" in str(error)
else:
    raise AssertionError("stage motion mismatch no longer fails closed")

data = cw.DEFAULT_CLEANROOM_DATA
for approach_id, calibration_id, tower in (("1.0", "1.1", "tower_1"), ("5.0", "5.1", "tower_2")):
    approach = generate_cleanroom_yase.HARDCODED_MOVE_TO_POSITIONS[approach_id]
    stored = data["stored_positions"][calibration_id]
    tower_pose = stored["machine_positions_um"][tower]
    camera = stored["machine_positions_um"]["camera"]
    assert approach["tower_x_um"] == tower_pose["machine_x_um"]
    assert approach["tower_y_um"] == tower_pose["machine_y_um"] + 5000.0
    assert approach["clearance_y_um"] == tower_pose["machine_y_um"] + 20000.0
    assert approach["tower_z_um"] == tower_pose["machine_z_um"]
    assert approach["camera_x_um"] == camera["machine_x_um"]
    assert approach["camera_y_um"] == camera["machine_y_um"]
    assert approach["camera_z_um"] == camera["machine_z_um"]
    assert approach["exposure"] == 10000.0
    assert approach["Illu_Coax"] == approach["Illu_1"] == approach["Illu_2"] == 0.9

def pose():
    return {{
        "camera": {{"machine_x_um": 0.0, "machine_y_um": 0.0, "machine_z_um": 0.0}},
        "tower_1": {{"machine_x_um": 0.0, "machine_y_um": 0.0, "machine_z_um": 0.0}},
        "tower_2": {{"machine_x_um": 0.0, "machine_y_um": 0.0, "machine_z_um": 0.0}},
        "zoom": {{"zoom_um": 0.0}},
    }}

with tempfile.TemporaryDirectory(prefix="v17_entry_") as temporary:
    temporary = Path(temporary)
    for target, pickup_id, entry_id, tower, stages in (
        ("ball_1", "1.1", "2.1", "tower_1", ["Align_Y1", "Align_Z1", "Align_X1", "Align_Y1"]),
        ("ball_2", "5.1", "6.1", "tower_2", ["Align_Y2", "Align_Z2", "Align_X2", "Align_Y2"]),
    ):
        memory_path = temporary / f"{{target}}.json"
        calibration = pose()
        stored_pickup = data["stored_positions"][pickup_id]["machine_positions_um"][tower]
        offsets = {{"machine_x_um": 11.0, "machine_y_um": 22.0, "machine_z_um": 33.0}}
        calibration[tower] = {{axis: stored_pickup[axis] + offsets[axis] for axis in offsets}}
        cw.record_calibration({{"target": target, "memory_path": str(memory_path), "machine_positions_um": calibration}})
        cw.begin_run({{"memory_path": str(memory_path)}})
        arbitrary = pose()
        arbitrary[tower] = {{"machine_x_um": 12345.0, "machine_y_um": -9876.0, "machine_z_um": 5555.0}}
        plan = cw.next_entry_move({{"target": target, "memory_path": str(memory_path), "machine_positions_um": arbitrary}})
        stored_entry = data["stored_positions"][entry_id]["machine_positions_um"][tower]
        expected = {{axis: stored_entry[axis] + offsets[axis] for axis in offsets}}
        assert plan["target_axes_um"] == expected
        assert plan["clearance_machine_y_um"] == expected["machine_y_um"] + 20000.0
        assert plan["target4_um"] == expected["machine_y_um"]
        assert plan["delta4_um"] == -20000.0
        assert [plan[f"stage{{index}}"] for index in range(1, 5)] == stages
        try:
            cw.next_entry_move({{"target": target, "memory_path": str(memory_path), "machine_positions_um": arbitrary}})
        except ValueError as error:
            assert "already planned" in str(error)
        else:
            raise AssertionError("a second entry plan did not fail closed")

assert peak_scan.WINDOW_SIZE == 7
assert peak_scan.MAX_STEP_UM == 500.0
assert peak_scan.centered_targets(100.0, 10.0) == (70.0, 80.0, 90.0, 100.0, 110.0, 120.0, 130.0)
interior = peak_scan.analyze_batch(
    [peak_scan.BatchPoint(z, score) for z, score in zip((70, 80, 90, 100, 110, 120, 130), (1, 2, 4, 9, 4, 2, 1))],
    step_um=10.0, center_um=100.0,
)
assert interior.peak_state == "interior" and interior.next_center_um == 100.0
assert interior.next_step_um == peak_scan.MIN_REFINEMENT_STEP_UM == 50.0
outside = peak_scan.analyze_batch(
    [peak_scan.BatchPoint(z, score) for z, score in zip((70, 80, 90, 100, 110, 120, 130), (1, 2, 3, 4, 5, 6, 7))],
    step_um=400.0, center_um=100.0,
)
assert not outside.peak_found and outside.next_mode == "directional" and outside.next_step_um == 500.0
multiple = peak_scan.analyze_batch(
    [peak_scan.BatchPoint(float(index), score) for index, score in enumerate((1, 5, 1, 4, 2, 8, 1))],
    step_um=1.0, center_um=3.0,
)
assert multiple.peak_state == "multiple peaks" and multiple.peak_found and multiple.peak_z_um == 5.0
assert multiple.next_step_um == peak_scan.MIN_REFINEMENT_STEP_UM
assert cleanroom_autofocus.INITIAL_STEP_UM == 400.0
assert cleanroom_autofocus.MAX_STEP_UM == 500.0
assert cleanroom_autofocus.MIN_REFINEMENT_STEP_UM == 50.0
assert cleanroom_autofocus.SCHEMA_VERSION == 3
assert generate_cleanroom_yase.AUTOFOCUS_SCHEMA_VERSION == cleanroom_autofocus.SCHEMA_VERSION
shape = cleanroom_focus_metrics.BoxShape(x1=102.0, y1=102.0, x2=498.0, y2=498.0)
assert cleanroom_focus_metrics.box_shape_to_dict(shape)["kind"] == "rectangle"

with tempfile.TemporaryDirectory(prefix="v17_autofocus_start_") as temporary:
    temporary = Path(temporary)
    autofocus_result = cleanroom_autofocus.run_autofocus_step({{
        "schema_version": cleanroom_autofocus.SCHEMA_VERSION,
        "command": "autofocus_start",
        "state_path": str(temporary / "state.json"),
        "output_path": str(temporary / "result.json"),
        "image_path": str(root / "data/standard_images/newhead/3.1.1.PNG"),
        "capture_id": "3.1.1",
        "current_camera_y_um": -47798.25,
        "roi_x1": 102.0,
        "roi_y1": 102.0,
        "roi_x2": 498.0,
        "roi_y2": 498.0,
    }})
    assert autofocus_result["ok"] and autofocus_result["action"] == "loop"
    assert autofocus_result["schema_version"] == cleanroom_autofocus.SCHEMA_VERSION

def role_entry(role, shape_kind, shape):
    return {{role: {{"shape_kind": shape_kind, "shape": shape, "source": "validator"}}}}

real_top_entries = {{}}
real_top_entries.update(role_entry("ball_1_gross_ball", "circle", {{"x": 1247.5, "y": 393.5, "radius": 59.400001525878906}}))
real_top_entries.update(role_entry("laser_top_long_edge_topview", "line", {{"x1": 1431.0, "y1": 591.0, "x2": 1032.0, "y2": 584.0}}))
real_top_entries.update(role_entry("laser_bottom_long_edge_topview", "line", {{"x1": 1468.0, "y1": 710.0, "x2": 1213.0, "y2": 706.0}}))
real_top_entries.update(role_entry("trench_side_left", "line", {{"x1": 1512.0, "y1": 589.0, "x2": 1514.0, "y2": 471.0}}))
real_top_session = cleanroom_review_ui.selected_session_payload("2.1.1", (2592, 1944), real_top_entries)
real_top_measurement = cw.top_ball_relative_to_laser_same_capture(real_top_session, "ball_1_gross_ball")
real_top_frame = real_top_measurement["top_line_frame"]
assert real_top_frame["top_x_coordinate_convention"] == cw.TOP_X_COORDINATE_CONVENTION
assert real_top_frame["endpoint_order_invariant"] is True
assert real_top_frame["machine_x_axis_image_unit"]["x"] > 0.99
assert abs(real_top_measurement["measured_machine_x_um"] - (-1132.1955028412572)) < 1e-6
assert cw.coarse_trench_target_x(real_top_session, "ball_1", real_top_frame)["target_relative_x_um"] == 400.0

# Hough line endpoints are undirected. Reversing any combination of the top,
# bottom, and reference endpoints must leave the signed machine frame unchanged.
for reversal_mask in range(8):
    reversed_session = json.loads(json.dumps(real_top_session))
    selected = reversed_session["selected_recognition"]
    for bit, role in enumerate(("laser_top_long_edge_topview", "laser_bottom_long_edge_topview", "trench_side_left")):
        if not (reversal_mask & (1 << bit)):
            continue
        item = selected[role][0] if isinstance(selected[role], list) else selected[role]
        shape = item["shape"]
        shape["x1"], shape["x2"] = shape["x2"], shape["x1"]
        shape["y1"], shape["y2"] = shape["y2"], shape["y1"]
    reversed_measurement = cw.top_ball_relative_to_laser_same_capture(
        reversed_session, "ball_1_gross_ball"
    )
    assert reversed_measurement["top_line_frame"]["machine_x_axis_image_unit"] == real_top_frame["machine_x_axis_image_unit"]
    assert abs(reversed_measurement["measured_machine_x_um"] - real_top_measurement["measured_machine_x_um"]) < 1e-9

ball_2_target_entries = {{}}
ball_2_target_entries.update(role_entry("ball_2_gross_ball", "circle", {{"x": 350.0, "y": 150.0, "radius": 50.0}}))
ball_2_target_entries.update(role_entry("laser_top_long_edge_topview", "line", {{"x1": 300.0, "y1": 100.0, "x2": 100.0, "y2": 100.0}}))
ball_2_target_entries.update(role_entry("laser_bottom_long_edge_topview", "line", {{"x1": 100.0, "y1": 200.0, "x2": 300.0, "y2": 200.0}}))
ball_2_target_entries.update(role_entry("trench_side_left", "line", {{"x1": 100.0, "y1": 250.0, "x2": 100.0, "y2": 50.0}}))
ball_2_target_entries.update(role_entry("trench_side_right", "line", {{"x1": 300.0, "y1": 50.0, "x2": 300.0, "y2": 250.0}}))
ball_2_target_session = cleanroom_review_ui.selected_session_payload("6.1.1", (400, 400), ball_2_target_entries)
ball_2_target_frame = cw.top_line_frame(ball_2_target_session)
ball_2_target = cw.coarse_trench_target_x(ball_2_target_session, "ball_2", ball_2_target_frame)
assert ball_2_target["wall_relative_x_um"] == 1000.0
assert ball_2_target["wall_to_ball_center_x_um"] == -400.0
assert ball_2_target["target_relative_x_um"] == 600.0

coarse_top_entries = {{}}
coarse_top_entries.update(role_entry("ball_1_gross_ball", "circle", {{"x": 150.0, "y": 150.0, "radius": 50.0}}))
coarse_top_entries.update(role_entry("laser_top_long_edge_topview", "line", {{"x1": 100.0, "y1": 100.0, "x2": 300.0, "y2": 100.0}}))
coarse_top_entries.update(role_entry("laser_bottom_long_edge_topview", "line", {{"x1": 100.0, "y1": 200.0, "x2": 300.0, "y2": 200.0}}))
coarse_top_entries.update(role_entry("trench_side_left", "line", {{"x1": 100.0, "y1": 50.0, "x2": 100.0, "y2": 250.0}}))
coarse_top_session = cleanroom_review_ui.selected_session_payload("2.1.1", (400, 400), coarse_top_entries)
coarse_side_entries = {{}}
coarse_side_entries.update(role_entry("ball_1_side_ball", "circle", {{"x": 160.0, "y": 300.0, "radius": 50.0}}))
coarse_side_entries.update(role_entry("laser_lasing_edge_sideview", "line", {{"x1": 100.0, "y1": 100.0, "x2": 300.0, "y2": 100.0}}))
coarse_side_entries.update(role_entry("laser_air_edge_sideview", "line", {{"x1": 100.0, "y1": 200.0, "x2": 300.0, "y2": 200.0}}))
coarse_side_entries.update(role_entry("laser_short_edge_sideview", "line", {{"x1": 300.0, "y1": 100.0, "x2": 300.0, "y2": 200.0}}))
coarse_side_session = cleanroom_review_ui.selected_session_payload("2.1.2", (400, 400), coarse_side_entries)
coarse_pose = pose()
coarse_pose["tower_1"] = {{"machine_x_um": 0.0, "machine_y_um": 1000.0, "machine_z_um": 0.0}}
coarse_run_id = "v17-side-y-direction-regression"
coarse_memory = cw.empty_memory({{}})
coarse_memory["active_run"] = {{
    "run_id": coarse_run_id,
    "status": "active",
    "side_y_convention": cw.SIDE_Y_CONVENTION,
    "fine_xz_anchor_convention": cw.FINE_XZ_ANCHOR_CONVENTION,
    "final_x_target_convention": cw.FINAL_X_TARGET_CONVENTION,
    "top_x_coordinate_convention": cw.TOP_X_COORDINATE_CONVENTION,
}}
coarse_memory["capture_records"] = {{
    "2.1.1": {{
        "run_id": coarse_run_id, "capture_id": "2.1.1", "revision": 1,
        "target": "ball_1", "session": coarse_top_session,
        "machine_positions_um": coarse_pose,
    }},
    "2.1.2": {{
        "run_id": coarse_run_id, "capture_id": "2.1.2", "revision": 1,
        "target": "ball_1", "session": coarse_side_session,
        "machine_positions_um": coarse_pose,
    }},
}}
cw.update_position_anchors_after_capture(coarse_memory, "2.1.1", coarse_memory["capture_records"]["2.1.1"])
cw.update_position_anchors_after_capture(coarse_memory, "2.1.2", coarse_memory["capture_records"]["2.1.2"])
coarse_deltas = cw.coarse_to_trench_deltas(coarse_memory, cw.TRANSITION_SPECS["2.2.0"], coarse_pose)
assert cw.side_center_y_down_um(coarse_side_session, "ball_1_side_ball")["side_y_down_um"] == -150.0
assert coarse_deltas["target_side_y_down_um"] == -50.0
assert coarse_deltas["machine_y_um"] == -100.0
assert coarse_deltas["machine_y_um"] < 0.0, "2.1.2 -> 2.2.1 must move Align_Y1 downward"
assert coarse_deltas["measurement"]["target_relative_x_um"] == 400.0
assert coarse_deltas["machine_x_um"] == 150.0
stale_memory = json.loads(json.dumps(coarse_memory))
stale_memory["active_run"].pop("side_y_convention")
try:
    cw.require_active_run(stale_memory)
except ValueError as error:
    assert "incompatible side-Y convention" in str(error)
else:
    raise AssertionError("a run created under the bad side-Y convention was not blocked")
stale_fine_xz_memory = json.loads(json.dumps(coarse_memory))
stale_fine_xz_memory["active_run"].pop("fine_xz_anchor_convention")
try:
    cw.require_active_run(stale_fine_xz_memory)
except ValueError as error:
    assert "incompatible fine top-view X/Z anchor convention" in str(error)
else:
    raise AssertionError("a run created under a side-derived or missing fine X/Z convention was not blocked")
stale_final_x_memory = json.loads(json.dumps(coarse_memory))
stale_final_x_memory["active_run"].pop("final_x_target_convention")
try:
    cw.require_active_run(stale_final_x_memory)
except ValueError as error:
    assert "incompatible final Machine-X targets" in str(error)
else:
    raise AssertionError("a run created under the old final Machine-X targets was not blocked")
stale_top_x_memory = json.loads(json.dumps(coarse_memory))
stale_top_x_memory["active_run"].pop("top_x_coordinate_convention")
try:
    cw.require_active_run(stale_top_x_memory)
except ValueError as error:
    assert "incompatible top-view Machine-X convention" in str(error)
else:
    raise AssertionError("a run created under the endpoint-directed top-X convention was not blocked")

# The pre-fine Z target is symmetric about the top-view rectangle midpoint:
# Ball 1 is 50 um above its top surface and Ball 2 is 50 um below its bottom
# surface. Moving the side-view trench line changes inspection geometry only.
ball_2_refine_entries = json.loads(json.dumps(fine_side_entries))
ball_2_refine_entries["ball_2_side_ball"] = ball_2_refine_entries.pop("ball_1_side_ball")
ball_2_refine_session = cleanroom_review_ui.selected_session_payload(
    "7.1.2", (400, 300), ball_2_refine_entries, overhang_um=50.0
)

def pre_fine_z_result(target, coarse_capture_id, coarse_session_value, refine_capture_id, refine_session_value):
    run_id = f"v17-pre-fine-top-only-z-{{target}}"
    memory = cw.empty_memory({{}})
    memory["active_run"] = {{
        "run_id": run_id,
        "status": "active",
        "side_y_convention": cw.SIDE_Y_CONVENTION,
        "fine_xz_anchor_convention": cw.FINE_XZ_ANCHOR_CONVENTION,
        "final_x_target_convention": cw.FINAL_X_TARGET_CONVENTION,
        "top_x_coordinate_convention": cw.TOP_X_COORDINATE_CONVENTION,
    }}
    current_pose = pose()
    tower = cw.TARGET_TOWER[target]
    current_pose[tower] = {{"machine_x_um": 0.0, "machine_y_um": 0.0, "machine_z_um": 0.0}}
    memory["capture_records"] = {{
        coarse_capture_id: {{
            "run_id": run_id, "capture_id": coarse_capture_id, "revision": 1,
            "target": target, "session": coarse_session_value,
            "machine_positions_um": current_pose,
        }},
        refine_capture_id: {{
            "run_id": run_id, "capture_id": refine_capture_id, "revision": 1,
            "target": target, "session": refine_session_value,
            "machine_positions_um": current_pose,
        }},
    }}
    cw.update_position_anchors_after_capture(memory, coarse_capture_id, memory["capture_records"][coarse_capture_id])
    cw.update_position_anchors_after_capture(memory, refine_capture_id, memory["capture_records"][refine_capture_id])
    transition_id = "4.1.0" if target == "ball_1" else "8.1.0"
    return cw.rise_and_clear_deltas(memory, cw.TRANSITION_SPECS[transition_id], current_pose)

ball_1_pre_fine = pre_fine_z_result("ball_1", "2.1.1", coarse_top_session, "3.1.2", fine_side_session)
assert ball_1_pre_fine["measurement"]["target_laser_clear_z_um"] == 550.0
assert ball_1_pre_fine["machine_z_um"] == 550.0
ball_2_pre_fine = pre_fine_z_result("ball_2", "6.1.1", ball_2_target_session, "7.1.2", ball_2_refine_session)
assert ball_2_pre_fine["measurement"]["target_laser_clear_z_um"] == -550.0
assert ball_2_pre_fine["machine_z_um"] == -550.0

changed_side_session = json.loads(json.dumps(ball_2_refine_session))
changed_trench = changed_side_session["selected_recognition"]["trench_left_edge_sideview"]
changed_trench = changed_trench[0] if isinstance(changed_trench, list) else changed_trench
changed_trench["shape"].update({{"x1": -200.0, "x2": -200.0}})
changed_side_pre_fine = pre_fine_z_result(
    "ball_2", "6.1.1", ball_2_target_session, "7.1.2", changed_side_session
)
assert changed_side_pre_fine["machine_z_um"] == ball_2_pre_fine["machine_z_um"]
assert changed_side_pre_fine["measurement"]["target_laser_clear_z_um"] == -550.0

# Fine Machine Z is top-view relative Z plus fresh raw Align_Z movement exactly
# once.  Side-view geometry is deliberately absent from this command path.
for target, source_raw_z, measured_top_z, current_raw_z, expected_current_z in (
    ("ball_1", 1000.0, 600.0, 1123.0, 723.0),
    ("ball_2", -1000.0, -575.0, -1200.0, -775.0),
):
    run_id = f"v17-top-only-xz-regression-{{target}}"
    fine_memory = cw.empty_memory({{}})
    fine_memory["active_run"] = {{
        "run_id": run_id,
        "status": "active",
        "side_y_convention": cw.SIDE_Y_CONVENTION,
        "fine_xz_anchor_convention": cw.FINE_XZ_ANCHOR_CONVENTION,
        "final_x_target_convention": cw.FINAL_X_TARGET_CONVENTION,
        "top_x_coordinate_convention": cw.TOP_X_COORDINATE_CONVENTION,
    }}
    zero_machine_z = source_raw_z - measured_top_z
    fine_memory["xz_position_tracking"][target] = {{
        "run_id": run_id,
        "target": target,
        "precision": "fine",
        "top_x_coordinate_convention": cw.TOP_X_COORDINATE_CONVENTION,
        "fine_xz_anchor_convention": cw.FINE_XZ_ANCHOR_CONVENTION,
        "zero_machine_x_um": 0.0,
        "zero_machine_z_um": zero_machine_z,
    }}
    fine_memory["y_position_tracking"][target] = {{
        "run_id": run_id,
        "target": target,
        "precision": "refined",
        "side_y_convention": cw.SIDE_Y_CONVENTION,
        "zero_machine_y_um": 0.0,
    }}
    current_pose = pose()
    tower = cw.TARGET_TOWER[target]
    current_pose[tower] = {{
        "machine_x_um": cw.FINAL_TARGETS_UM[target]["machine_x_um"],
        "machine_y_um": 0.0,
        "machine_z_um": current_raw_z,
    }}
    tracked_x, tracked_z = cw.current_tracked_xz_um(
        fine_memory, target, current_pose, required_precision="fine"
    )
    assert abs(tracked_x - cw.FINAL_TARGETS_UM[target]["machine_x_um"]) < 1e-9
    assert abs(tracked_z - expected_current_z) < 1e-6
    final_deltas = cw.final_place_deltas(fine_memory, {{"target": target}}, current_pose)
    assert abs(final_deltas["machine_z_um"] + expected_current_z) < 1e-6
    assert abs(current_raw_z + final_deltas["machine_z_um"] - zero_machine_z) < 1e-6
    assert final_deltas["measurement"]["fine_xz_anchor_convention"] == cw.FINE_XZ_ANCHOR_CONVENTION

stale_fine_anchor_memory = json.loads(json.dumps(fine_memory))
stale_fine_anchor_memory["xz_position_tracking"]["ball_2"].pop("fine_xz_anchor_convention")
try:
    cw.xz_position_anchor(stale_fine_anchor_memory, "ball_2", required_precision="fine")
except ValueError as error:
    assert "incompatible fine top-view X/Z convention" in str(error)
else:
    raise AssertionError("a fine anchor created under a side-derived or missing X/Z convention was not blocked")

for side_capture, top_capture, ball_role, gross_role in (
    ("2.1.2", "2.1.1", "ball_1_side_ball", "ball_1_gross_ball"),
    ("6.1.2", "6.1.1", "ball_2_side_ball", "ball_2_gross_ball"),
):
    top_entries = {{}}
    top_entries.update(role_entry(gross_role, "circle", {{"x": 120.0, "y": 120.0, "radius": 50.0}}))
    top_entries.update(role_entry("laser_top_long_edge_topview", "line", {{"x1": 100.0, "y1": 100.0, "x2": 300.0, "y2": 100.0}}))
    top_entries.update(role_entry("laser_bottom_long_edge_topview", "line", {{"x1": 100.0, "y1": 200.0, "x2": 300.0, "y2": 200.0}}))
    top_entries.update(role_entry("trench_side_left", "line", {{"x1": 300.0, "y1": 50.0, "x2": 300.0, "y2": 300.0}}))
    if side_capture == "6.1.2":
        top_entries.update(role_entry("trench_side_right", "line", {{"x1": 340.0, "y1": 50.0, "x2": 340.0, "y2": 300.0}}))
    paired_top = cleanroom_review_ui.selected_session_payload(top_capture, (400, 400), top_entries)
    side_entries = {{}}
    side_entries.update(role_entry(ball_role, "circle", {{"x": 160.0, "y": 180.0, "radius": 50.0}}))
    side_entries.update(role_entry("laser_lasing_edge_sideview", "line", {{"x1": 100.0, "y1": 100.0, "x2": 300.0, "y2": 100.0}}))
    side_entries.update(role_entry("laser_air_edge_sideview", "line", {{"x1": 100.0, "y1": 200.0, "x2": 300.0, "y2": 200.0}}))
    side_entries.update(role_entry("laser_short_edge_sideview", "line", {{"x1": 300.0, "y1": 100.0, "x2": 300.0, "y2": 200.0}}))
    side_session = cleanroom_review_ui.selected_session_payload(side_capture, (400, 400), side_entries)
    prediction = cw.camera_center_prediction(side_capture, side_session, paired_top_session=paired_top)
    assert prediction["paired_top_capture_id"] == top_capture

assert cleanroom_review_ui.roi_covers_full_image(
    {{"x1": 0.0, "y1": 0.0, "x2": 2048.0, "y2": 1088.0}}, (2048, 1088)
)
assert not cleanroom_review_ui.roi_covers_full_image(
    {{"x1": 100.0, "y1": 100.0, "x2": 500.0, "y2": 500.0}}, (2048, 1088)
)

ui_source = (python_env / "cleanroom_review_ui.py").read_text(encoding="utf-8")
assert 'text="Preview"' in ui_source
assert 'text="Execute"' in ui_source
assert 'text="Autofocus + Retake"' in ui_source
assert 'self.submit_button.configure(text="Execute", state="normal")' in ui_source
assert 'self.submit_button.configure(text="Execute", state="disabled")' in ui_source
assert '"P_lasing_trench_px", "P_lasing_trench"' in ui_source
assert '"P_lasing_short_px", "P_lasing_short"' in ui_source
assert '"P_air_short_px", "P_air_short"' in ui_source
assert "USER INPUT scale: overhang" in ui_source
assert "FIXED scale: side height" in ui_source
assert "accepted P_trench to P_air overhang segment" not in ui_source
assert 'text=label, fill=color' in ui_source
assert '"source": "retake_preserved_role"' in ui_source
assert "self.after_idle(self.open_role_dropdown)" in ui_source
assert cleanroom_review_ui.TOWER_MOVEMENT_PREVIEW_IDS >= {{"4.1.4", "8.1.4"}}
assert not (cleanroom_review_ui.TOWER_MOVEMENT_PREVIEW_IDS & {{"4.1.3", "8.1.3"}})
assert cleanroom_review_ui.CAMERA_MOVEMENT_PREVIEW_IDS >= {{"4.1.3", "8.1.3"}}
assert "auto_detect_current_role_default" not in ui_source
assert "detect_in_default_roi" not in ui_source
assert '"x1": 0.0' not in ui_source
assert "paired_top_session=paired_top_session" in ui_source
workflow_source = (python_env / "cleanroom_workflow.py").read_text(encoding="utf-8")
assert "40.0 * scale_z" in workflow_source
assert "no legacy import or converter is supported" in workflow_source
assert 'ui_params["paired_top_session"]' in workflow_source
assert 'line_intersection(lasing, trench, label="lasing/trench-left")' in workflow_source
assert 'line_intersection(air, trench, label="air/trench-left")' not in workflow_source
assert "P_trench is on the laser side of P_air" not in workflow_source
assert 'height_dx = finite_float(p_lasing["x"], "P_lasing.x") - finite_float(p_air["x"], "P_air.x")' in workflow_source
assert 'air = as_dict(geometry["P_air_px"])' in workflow_source
assert "SIDE_Y_CONVENTION" in workflow_source
assert "FINE_XZ_ANCHOR_CONVENTION" in workflow_source
assert "SIDE_Z_STAGE_CONVENTION" not in workflow_source
assert "side_center_z_um" not in workflow_source
assert "FINAL_X_TARGET_CONVENTION" in workflow_source
assert 'datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")' not in workflow_source
assert 'local_now = datetime.now().astimezone()' in workflow_source

loaded = cw.load_cleanroom_data({{"data_path": str(python_env / "cleanroom_data.json")}})
assert all(not roles for roles in loaded["role_defaults"]["capture_defaults"].values())
for capture_id in ("2.1.1", "6.1.1"):
    settings = loaded["capture_settings_overrides"][capture_id]
    assert settings["exposure"] == 200000.0
    assert settings["Illu_Coax"] == 0.05
    assert settings["Illu_1"] == settings["Illu_2"] == 0.0
assert callable(cw.inspect_loaded_run)
assert callable(cw.select_loaded_position_move)
assert callable(cw.plan_loaded_position_move)
assert callable(cw.record_loaded_position_move)
assert callable(cw.complete_loaded_position_move)
assert callable(cw.fork_loaded_run)
loaded_ui_source = (python_env / "cleanroom_loaded_run_ui.py").read_text(encoding="utf-8")
assert 'self.run_box.bind("<<ComboboxSelected>>", self.on_run_selected)' in loaded_ui_source
assert 'state="disabled"' in loaded_ui_source
assert 'default=messagebox.NO' in loaded_ui_source
assert 'self.bind("<Escape>", lambda _event: self.cancel())' in loaded_ui_source
assert "press Load Run for the currently selected run before choosing Move" in loaded_ui_source
print(json.dumps({{"module_root": str(python_env), "schema": cw.SCHEMA_VERSION, "loaded_run_ui": "guarded"}}))
'''
    # Feed the isolated smoke program through stdin so Windows command-line
    # length limits cannot truncate the growing regression contract.
    result = run_checked([sys.executable, "-B", "-"], cwd=root, input_text=script)
    require('"loaded_run_ui": "guarded"' in result.stdout, "isolated package smoke produced no result")


def check_imports_geometry_and_detection() -> None:
    run_imports_geometry_and_detection(V17_ROOT)


def check_tools_and_preflight() -> None:
    run_checked([sys.executable, "-B", str(V17_ROOT / "tools/cleanroom_role_setter.py"), "--list"], cwd=V17_ROOT)
    demo = run_checked([sys.executable, "-B", str(V17_ROOT / "tools/demo_cleanroom_review_ui.py"), "--list"], cwd=V17_ROOT)
    require("placeholder" in demo.stdout and "bundled_standard" in demo.stdout, "demo source list did not distinguish placeholders")
    preflight = run_checked([sys.executable, "-B", str(PYTHON_ENV / "cleanroom_preflight_check.py")], cwd=V17_ROOT)
    require("all expected cleanroom entry points are present" in preflight.stdout, "preflight did not validate expected entry points")


def check_isolated_regeneration(relative_paths: set[str] | None = None) -> None:
    def comparable(relative: str, root: Path) -> object:
        path = root / relative
        if relative == "measurement_plan.json":
            payload = json.loads(path.read_text(encoding="utf-8"))
            payload.pop("generated_at_utc", None)
            return payload
        return path.read_bytes()

    paths_to_compare = GENERATED_RELATIVE_PATHS if relative_paths is None else relative_paths
    before = {relative: comparable(relative, V17_ROOT) for relative in paths_to_compare}
    with tempfile.TemporaryDirectory(prefix="migration_v17_validate_") as temporary:
        isolated_root = Path(temporary) / "Python_Automation"
        shutil.copytree(
            V17_ROOT,
            isolated_root,
            ignore=shutil.ignore_patterns(
                ".git",
                ".venv",
                "__pycache__",
                ".pytest_cache",
                ".claude",
                "Migration",
                "migration_v17",
            ),
        )
        run_imports_geometry_and_detection(isolated_root)
        run_checked([sys.executable, "-B", str(isolated_root / "tools/generate_cleanroom_yase.py")], cwd=isolated_root)
        run_checked([sys.executable, "-B", str(isolated_root / "python_env/cleanroom_preflight_check.py")], cwd=isolated_root)
        for relative, expected in before.items():
            require(comparable(relative, isolated_root) == expected, f"isolated regeneration changed {relative}")


def main() -> int:
    checks = (
        ("file_layout", check_file_layout),
        ("data_contracts", check_data_contracts),
        ("complaint_fix_contracts", check_complaint_fix_contracts),
        ("file_hash_manifest", check_file_hash_manifest),
        ("trusted_position_provenance", check_trusted_position_provenance),
        ("deployed_statement_contracts", check_deployed_statement_contracts),
        ("xseq_python_and_modal_contracts", check_xseq_python_and_modal_contracts),
        ("external_dependency_scan", check_no_external_source_dependencies),
        ("imports_geometry_autofocus_and_detection", check_imports_geometry_and_detection),
        ("tools_and_preflight", check_tools_and_preflight),
        ("isolated_regeneration", check_isolated_regeneration),
    )
    for name, check in checks:
        check()
        print(f"[ok] {name}")
    print("Migration V17 is self-contained and repository-audited for staged deployment.")
    print("Physical machine commissioning is still required.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
