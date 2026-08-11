"""Validate Migration V16 as a self-contained repository-audited package."""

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


V16_ROOT = Path(__file__).resolve().parents[1]
PYTHON_ENV = V16_ROOT / "python_env"
WORKFLOW_DIR = V16_ROOT / "SUB_cleanroom_vision_workflow"
MANUAL_DIR = V16_ROOT / "SUB_cleanroom_manual"
PROTOTYPES_PATH = V16_ROOT / "provenance/deployed_statement_prototypes_2026-08-04.xml"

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
    "validate_migration_v16.py",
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


def run_checked(command: Sequence[str], *, cwd: Path) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(command, cwd=cwd, text=True, capture_output=True)
    if result.returncode:
        raise RuntimeError(
            f"command failed ({result.returncode}): {' '.join(command)}\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )
    return result


def xseq_paths(root: Path = V16_ROOT) -> list[Path]:
    return sorted((root / "SUB_cleanroom_vision_workflow").glob("*.xseq")) + sorted(
        (root / "SUB_cleanroom_manual").glob("*.xseq")
    )


def check_file_layout() -> None:
    require(V16_ROOT.name == "migration_v16", f"unexpected package folder: {V16_ROOT}")
    runtime_files = {path.name for path in PYTHON_ENV.iterdir() if path.is_file()}
    require(runtime_files == EXPECTED_RUNTIME_FILES, f"runtime file mismatch: {sorted(runtime_files ^ EXPECTED_RUNTIME_FILES)}")
    workflow_xseq = {path.name for path in WORKFLOW_DIR.glob("*.xseq")}
    require(workflow_xseq == EXPECTED_WORKFLOW_XSEQ, f"workflow XSEQ mismatch: {sorted(workflow_xseq ^ EXPECTED_WORKFLOW_XSEQ)}")
    manual_xseq = {path.name for path in MANUAL_DIR.glob("*.xseq")}
    require(manual_xseq == EXPECTED_MANUAL_XSEQ, f"manual XSEQ mismatch: {sorted(manual_xseq ^ EXPECTED_MANUAL_XSEQ)}")
    tool_files = {path.name for path in (V16_ROOT / "tools").iterdir() if path.is_file()}
    require(tool_files == EXPECTED_TOOL_FILES, f"tool file mismatch: {sorted(tool_files ^ EXPECTED_TOOL_FILES)}")
    standard = {path.name for path in (V16_ROOT / "data/standard_images/newhead").glob("*.PNG")}
    reference = {path.name for path in (V16_ROOT / "reference_data/newhead").glob("*.PNG")}
    require(standard == EXPECTED_STANDARD_IMAGES, f"standard-image mismatch: {sorted(standard ^ EXPECTED_STANDARD_IMAGES)}")
    require(reference == EXPECTED_REFERENCE_IMAGES, f"reference-image mismatch: {sorted(reference ^ EXPECTED_REFERENCE_IMAGES)}")
    log_files = {
        path.relative_to(PYTHON_ENV / "log").as_posix()
        for path in (PYTHON_ENV / "log").rglob("*")
        if path.is_file()
    }
    require(log_files == EXPECTED_LOG_FILES, f"log skeleton contains missing/operational files: {sorted(log_files ^ EXPECTED_LOG_FILES)}")
    metadata = list((V16_ROOT / "provenance/v13_manual_saved_entry_positions").glob("*/metadata.json"))
    require(len(metadata) == 4, "expected exactly four trusted V13 manual metadata files")
    reviewed_coarse = {path.name for path in (V16_ROOT / "provenance/reviewed_coarse_source_images").glob("*.bmp")}
    require(reviewed_coarse == {"2.1.1.bmp", "6.1.1.bmp"}, "reviewed coarse source-image inventory changed")


def check_data_contracts() -> None:
    data = json.loads((PYTHON_ENV / "cleanroom_data.json").read_text(encoding="utf-8"))
    defaults = json.loads((V16_ROOT / "reference_data/vision_role_defaults.json").read_text(encoding="utf-8"))
    measurement = json.loads((V16_ROOT / "measurement_plan.json").read_text(encoding="utf-8"))
    manifest = json.loads((V16_ROOT / "package_manifest.json").read_text(encoding="utf-8"))
    require(data.get("schema_version") == 3, "cleanroom_data schema must be 3")
    data_defaults = data.get("role_defaults")
    require(isinstance(data_defaults, dict), "cleanroom_data role defaults are missing")
    require(data_defaults.get("schema_version") == 3, "generated role-default schema must be 3")
    generated_capture_defaults = data_defaults.get("capture_defaults")
    require(isinstance(generated_capture_defaults, dict), "generated capture-role maps are missing")
    require(len(generated_capture_defaults) == 18, "generated role defaults must cover all 18 captures")
    require(all(not roles for roles in generated_capture_defaults.values()), "generated V16 role maps must start empty")
    require(data.get("role_default_source") == "reference_data/vision_role_defaults.json", "wrong role-default source")
    require(measurement.get("schema_version") == 3, "measurement plan schema must be 3")
    require(defaults.get("schema_version") == 2, "role-default schema must be 2")
    capture_defaults = defaults.get("capture_defaults")
    require(capture_defaults == {}, "V16 source role defaults must start empty")
    require("V16" in str(data.get("description")), "active data is not labelled V16")
    require(manifest.get("migration") == "v16", "package manifest is not V16")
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
        "package manifest expected counts do not match V16 layout",
    )
    require(measurement["physical_constants_um"]["entry_clearance_above_entry_target_um"] == 20000.0, "measurement plan lost 20000 um entry clearance")
    require(measurement["physical_constants_um"]["trench_raised_top_clearance_um"] == 700.0, "measurement plan lost 700 um raised clearance")
    require(measurement["physical_constants_um"]["default_overhang_um"] == 50.0, "measurement plan lost 50 um overhang default")
    require(measurement["motion_ordering_policy"]["entry_axis_order"] == ["machine_y_um", "machine_z_um", "machine_x_um", "machine_y_um"], "wrong entry axis order")
    require(measurement["motion_ordering_policy"]["final_ball_order"] == ["ball_2", "ball_1"], "wrong final ball order")


def check_file_hash_manifest() -> None:
    manifest_path = V16_ROOT / "file_manifest_sha256.json"
    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    require(payload.get("algorithm") == "sha256", "file manifest must use sha256")
    expected = payload.get("files")
    require(isinstance(expected, dict), "file manifest has no files object")
    actual_paths = {
        path.relative_to(V16_ROOT).as_posix()
        for path in V16_ROOT.rglob("*")
        if path.is_file() and path != manifest_path
    }
    require(set(expected) == actual_paths, f"file-manifest path mismatch: {sorted(set(expected) ^ actual_paths)}")
    for relative, expected_hash in expected.items():
        require(sha256_path(V16_ROOT / relative) == expected_hash, f"SHA-256 mismatch: {relative}")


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
        path = V16_ROOT / "provenance/v13_manual_saved_entry_positions" / legacy_folder / "metadata.json"
        require(sha256_path(path) == expected_hash, f"trusted V13 hash changed for active {active_id}")
        metadata = json.loads(path.read_text(encoding="utf-8"))
        stored = data["stored_positions"][active_id]
        for group in (tower, "camera", "zoom"):
            require(stored["machine_positions_um"][group] == metadata["machine_positions_um"][group], f"active {active_id} {group} differs from trusted legacy {metadata['position_id']}")
        for setting in settings:
            require(stored["camera_settings"][setting] == metadata["camera_settings"][setting], f"active {active_id} {setting} differs from trusted metadata")
    require(data["stored_positions"]["5.1"]["machine_positions_um"]["tower_2"] == json.loads((V16_ROOT / "provenance/v13_manual_saved_entry_positions/3.1/metadata.json").read_text(encoding="utf-8"))["machine_positions_um"]["tower_2"], "legacy 3.1 was not mapped to active 5.1")
    require(data["stored_positions"]["6.1"]["machine_positions_um"]["tower_2"] == json.loads((V16_ROOT / "provenance/v13_manual_saved_entry_positions/4.1.1/metadata.json").read_text(encoding="utf-8"))["machine_positions_um"]["tower_2"], "legacy 4.1 was not mapped to active 6.1")
    archived = {
        "2.1.1.bmp": "6125f4c4c0255b9d07e4b4ef74d1af0d81e40fa26e4735673a7a776e5aed04eb",
        "6.1.1.bmp": "2bf06060057524419b06a120ba100676793520fa4c1c3cc669a78b2710a4ef4f",
    }
    for name, expected_hash in archived.items():
        image_path = V16_ROOT / "provenance/reviewed_coarse_source_images" / name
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
        *(path for path in (V16_ROOT / "tools").glob("*.py") if path.resolve() != Path(__file__).resolve()),
    ]
    for path in sources:
        text = path.read_text(encoding="utf-8")
        for forbidden in FORBIDDEN_EXTERNAL_SOURCE_TEXT:
            require(forbidden not in text, f"{path.relative_to(V16_ROOT)} contains external source reference {forbidden!r}")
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
from pathlib import Path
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
assert cw.DEFAULT_BALL_RADIUS_UM == 250.0
assert cw.TRENCH_SIDE_SURFACE_GAP_UM == 150.0
assert cw.DEFAULT_BALL_RADIUS_UM + cw.TRENCH_SIDE_SURFACE_GAP_UM == 400.0
assert cw.TRENCH_RAISED_TOP_CLEARANCE_UM == 700.0
assert -(cw.TRENCH_RAISED_TOP_CLEARANCE_UM + cw.DEFAULT_BALL_RADIUS_UM) == -950.0
assert cw.ENTRY_CLEARANCE_ABOVE_ENTRY_TARGET_UM == 20000.0
assert cw.LOADED_POSITION_CLEARANCE_UM == 20000.0
assert cw.CAPTURE_SETTINGS_SETTLE_DELAY_MS == 500
assert cw.LASER_RECTANGLE_SIDEVIEW_SHORT_EDGE_UM == 150.0
assert cw.DEFAULT_OVERHANG_UM == 50.0
assert cw.BALL_2_FINE_SIDE_SURFACE_GAP_UM + cw.DEFAULT_BALL_RADIUS_UM == 400.0
assert cw.FINAL_TARGETS_UM["ball_1"]["machine_x_um"] == 289.0
assert cw.FINAL_TARGETS_UM["ball_2"]["machine_x_um"] == 989.0
assert cw.FINAL_CENTER_SPACING_UM == 700.0
assert cw.FINAL_PLACEMENT_TRANSITION_ORDER == ("9.1.0", "9.2.0")
assert tuple(cw.TRANSITION_SPECS[item]["target"] for item in cw.FINAL_PLACEMENT_TRANSITION_ORDER) == ("ball_2", "ball_1")
for capture_id, ball_role in (("3.1.2", "ball_1_side_ball"), ("7.1.2", "ball_2_side_ball")):
    assert set(cw.ROLE_SPECS[capture_id]) == {{
        "laser_lasing_edge_sideview", "laser_air_edge_sideview", "laser_short_edge_sideview",
        "trench_left_edge_sideview", ball_role,
    }}
    assert len(cw.ROLE_SPECS[capture_id]) == 5

data = cw.DEFAULT_CLEANROOM_DATA
for approach_id, calibration_id, tower in (("1.0", "1.1", "tower_1"), ("5.0", "5.1", "tower_2")):
    approach = generate_cleanroom_yase.HARDCODED_MOVE_TO_POSITIONS[approach_id]
    stored = data["stored_positions"][calibration_id]
    tower_pose = stored["machine_positions_um"][tower]
    camera = stored["machine_positions_um"]["camera"]
    assert approach["tower_x_um"] == tower_pose["machine_x_um"]
    assert approach["tower_y_um"] == tower_pose["machine_y_um"]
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

with tempfile.TemporaryDirectory(prefix="v16_entry_") as temporary:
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
assert interior.peak_state == "interior" and interior.next_center_um == 100.0 and interior.next_step_um == 5.0
outside = peak_scan.analyze_batch(
    [peak_scan.BatchPoint(z, score) for z, score in zip((70, 80, 90, 100, 110, 120, 130), (1, 2, 3, 4, 5, 6, 7))],
    step_um=400.0, center_um=100.0,
)
assert not outside.peak_found and outside.next_mode == "directional" and outside.next_step_um == 500.0
multiple = peak_scan.analyze_batch(
    [peak_scan.BatchPoint(float(index), score) for index, score in enumerate((1, 5, 1, 4, 2, 8, 1))],
    step_um=1.0, center_um=3.0,
)
assert multiple.peak_state == "focused" and multiple.peak_found and multiple.peak_z_um == 5.0
assert cleanroom_autofocus.INITIAL_STEP_UM == 400.0
assert cleanroom_autofocus.MAX_STEP_UM == 500.0
shape = cleanroom_focus_metrics.CircleShape(center_x=300.0, center_y=300.0, radius=198.0)
assert cleanroom_autofocus.validated_annulus_half_width(45.0, shape) == 45.0

ui_source = (python_env / "cleanroom_review_ui.py").read_text(encoding="utf-8")
assert 'text="Preview"' in ui_source
assert 'text="Execute"' in ui_source
assert 'text="Autofocus + Retake"' in ui_source
assert 'self.submit_button.configure(text="Execute", state="normal")' in ui_source
assert 'self.submit_button.configure(text="Execute", state="disabled")' in ui_source
workflow_source = (python_env / "cleanroom_workflow.py").read_text(encoding="utf-8")
assert "40.0 * scale_z" in workflow_source
assert "no legacy import or converter is supported" in workflow_source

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
    result = run_checked([sys.executable, "-B", "-c", script], cwd=root)
    require('"loaded_run_ui": "guarded"' in result.stdout, "isolated package smoke produced no result")


def check_imports_geometry_and_detection() -> None:
    run_imports_geometry_and_detection(V16_ROOT)


def check_tools_and_preflight() -> None:
    run_checked([sys.executable, "-B", str(V16_ROOT / "tools/cleanroom_role_setter.py"), "--list"], cwd=V16_ROOT)
    demo = run_checked([sys.executable, "-B", str(V16_ROOT / "tools/demo_cleanroom_review_ui.py"), "--list"], cwd=V16_ROOT)
    require("placeholder" in demo.stdout and "bundled_standard" in demo.stdout, "demo source list did not distinguish placeholders")
    preflight = run_checked([sys.executable, "-B", str(PYTHON_ENV / "cleanroom_preflight_check.py")], cwd=V16_ROOT)
    require("all expected cleanroom entry points are present" in preflight.stdout, "preflight did not validate expected entry points")


def check_isolated_regeneration() -> None:
    def comparable(relative: str, root: Path) -> object:
        path = root / relative
        if relative == "measurement_plan.json":
            payload = json.loads(path.read_text(encoding="utf-8"))
            payload.pop("generated_at_utc", None)
            return payload
        return path.read_bytes()

    before = {relative: comparable(relative, V16_ROOT) for relative in GENERATED_RELATIVE_PATHS}
    with tempfile.TemporaryDirectory(prefix="migration_v16_validate_") as temporary:
        isolated_root = Path(temporary) / "Python_Automation"
        shutil.copytree(V16_ROOT, isolated_root)
        run_imports_geometry_and_detection(isolated_root)
        run_checked([sys.executable, "-B", str(isolated_root / "tools/generate_cleanroom_yase.py")], cwd=isolated_root)
        run_checked([sys.executable, "-B", str(isolated_root / "python_env/cleanroom_preflight_check.py")], cwd=isolated_root)
        for relative, expected in before.items():
            require(comparable(relative, isolated_root) == expected, f"isolated regeneration changed {relative}")


def main() -> int:
    checks = (
        ("file_layout", check_file_layout),
        ("data_contracts", check_data_contracts),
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
    print("Migration V16 is self-contained and repository-audited for staged deployment.")
    print("Physical machine commissioning is still required.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
