"""Validate Migration V14 as a self-contained, repository-audited package."""

from __future__ import annotations

import json
import hashlib
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from typing import Sequence
import xml.etree.ElementTree as ET


V14_ROOT = Path(__file__).resolve().parents[1]
PYTHON_ENV = V14_ROOT / "python_env"
WORKFLOW_DIR = V14_ROOT / "SUB_cleanroom_vision_workflow"
# Manually-invoked autofocus and read-only position-save utilities. V14 omits
# the hardcoded 1.0/3.0 movers because their coordinates are outside the
# explicitly trusted V13 provenance set.
MANUAL_DIR = V14_ROOT / "SUB_cleanroom_manual"

EXPECTED_WORKFLOW_XSEQ = {
    "SUB_CleanroomStartRun_ReadOnly.xseq",
    "SUB_CleanroomCalibrateBall1_At_1.1_ReadOnly.xseq",
    "SUB_CleanroomCalibrateBall2_At_3.1_ReadOnly.xseq",
    "SUB_CleanroomCameraOnly_To_1.1.xseq",
    "SUB_CleanroomCameraOnly_To_2.1.xseq",
    "SUB_CleanroomCameraOnly_To_3.1.xseq",
    "SUB_CleanroomCameraOnly_To_4.1.xseq",
    "SUB_CleanroomBall1Workflow_Guarded.xseq",
    "SUB_CleanroomBall2Workflow_Guarded.xseq",
    "SUB_CleanroomFinalPlacement_BothBalls_Guarded.xseq",
}
EXPECTED_MANUAL_XSEQ = {
    "SUB_CleanroomManualSavePosition_ReadOnly.xseq",
    "SUB_CleanroomAutofocus_Guarded.xseq",
}
EXPECTED_XSEQ = EXPECTED_WORKFLOW_XSEQ | EXPECTED_MANUAL_XSEQ
EXPECTED_RUNTIME_FILES = {
    "_cleanroom_manual_save_subprocess_runner.py",
    "_cleanroom_autofocus_subprocess_runner.py",
    "cleanroom_autofocus.py",
    "cleanroom_detection_support.py",
    "cleanroom_focus_metrics.py",
    "cleanroom_data.json",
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
GENERATED_RELATIVE_PATHS = {
    "measurement_plan.json",
    "python_env/cleanroom_data.json",
    *(f"SUB_cleanroom_vision_workflow/{name}" for name in EXPECTED_WORKFLOW_XSEQ),
    *(f"SUB_cleanroom_manual/{name}" for name in EXPECTED_MANUAL_XSEQ),
    *(f"data/standard_images/newhead/{capture}.PNG" for capture in (
        "2.1.1", "2.2.1", "2.2.2", "2.3.1", "2.4.1", "2.5.1",
        "4.1.1", "4.2.1", "4.2.2", "4.3.1", "4.4.1", "4.5.1",
    )),
}
FORBIDDEN_SOURCE_TEXT = (
    "from migrations",
    "import migrations",
    "cleanroom code/",
    "C:\\Users\\chenj",
)


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def run_checked(command: Sequence[str], *, cwd: Path) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(command, cwd=cwd, text=True, capture_output=True)
    if result.returncode:
        raise RuntimeError(
            f"command failed ({result.returncode}): {' '.join(command)}\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )
    return result


def check_file_layout() -> None:
    require(V14_ROOT.name == "migration_v14", f"unexpected package folder: {V14_ROOT}")
    runtime_files = {path.name for path in PYTHON_ENV.iterdir() if path.is_file()}
    require(runtime_files == EXPECTED_RUNTIME_FILES, f"runtime file mismatch: {sorted(runtime_files ^ EXPECTED_RUNTIME_FILES)}")
    workflow_xseq = {path.name for path in WORKFLOW_DIR.glob("*.xseq")}
    require(workflow_xseq == EXPECTED_WORKFLOW_XSEQ, f"workflow XSEQ file mismatch: {sorted(workflow_xseq ^ EXPECTED_WORKFLOW_XSEQ)}")
    manual_xseq = {path.name for path in MANUAL_DIR.glob("*.xseq")}
    require(manual_xseq == EXPECTED_MANUAL_XSEQ, f"manual XSEQ file mismatch: {sorted(manual_xseq ^ EXPECTED_MANUAL_XSEQ)}")
    require(len(list((V14_ROOT / "data/standard_images/newhead").glob("*.PNG"))) == 12, "expected 12 standard captures")
    require(len(list((V14_ROOT / "reference_data/newhead").glob("*.PNG"))) == 17, "expected 17 reference images")
    require((PYTHON_ENV / "log").is_dir(), "python_env/log is missing")


def check_data_contracts() -> None:
    data = json.loads((PYTHON_ENV / "cleanroom_data.json").read_text(encoding="utf-8"))
    defaults = json.loads((V14_ROOT / "reference_data/vision_role_defaults.json").read_text(encoding="utf-8"))
    measurement = json.loads((V14_ROOT / "measurement_plan.json").read_text(encoding="utf-8"))
    manifest = json.loads((V14_ROOT / "package_manifest.json").read_text(encoding="utf-8"))
    require(data.get("schema_version") == 2, "cleanroom_data schema must be 2")
    require(data.get("role_defaults") == defaults, "cleanroom_data role defaults are not synchronized")
    require(data.get("role_default_source") == "reference_data/vision_role_defaults.json", "wrong role-default provenance")
    require(measurement.get("schema_version") == 2, "measurement plan schema must be 2")
    require(manifest.get("migration") == "v14", "package manifest is not V14")
    require(
        manifest.get("expected_counts") == {
            "xseq": 12,
            "workflow_xseq": 10,
            "manual_xseq": 2,
            "runtime_python_modules_and_requirements": 14,
            "standard_capture_images": 12,
            "reference_images": 17,
            "trusted_manual_metadata_files": 4,
        },
        "package manifest expected counts do not match V14 layout",
    )
    require((V14_ROOT / "requirements.txt").read_bytes() == (PYTHON_ENV / "requirements.txt").read_bytes(), "requirements copies differ")


def check_file_hash_manifest() -> None:
    manifest_path = V14_ROOT / "file_manifest_sha256.json"
    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    require(payload.get("algorithm") == "sha256", "file manifest must use sha256")
    expected = payload.get("files")
    require(isinstance(expected, dict), "file manifest has no files object")
    actual_paths = {
        path.relative_to(V14_ROOT).as_posix()
        for path in V14_ROOT.rglob("*")
        if path.is_file() and path != manifest_path
    }
    require(set(expected) == actual_paths, f"file manifest path mismatch: {sorted(set(expected) ^ actual_paths)}")
    for relative, expected_hash in expected.items():
        actual_hash = hashlib.sha256((V14_ROOT / relative).read_bytes()).hexdigest()
        require(actual_hash == expected_hash, f"SHA-256 mismatch: {relative}")


def check_trusted_position_provenance() -> None:
    data = json.loads((PYTHON_ENV / "cleanroom_data.json").read_text(encoding="utf-8"))
    sources = {
        "1.1": {
            "capture": "1.1",
            "tower": "tower_1",
            "copy": "copy_001_2026-08-04T14_32_38Z",
            "sha256": "5549dc3ccd6ac51ab0c7181c226d6a769c58bff7e865b28389521c8d4d09b709",
        },
        "2.1": {
            "capture": "2.1.1",
            "tower": "tower_1",
            "copy": "copy_001_2026-08-04T15_44_11Z",
            "sha256": "122f049dc554a5ff8d635abbb4b011068813775f8c95f540b2e74c4cc1be29cb",
        },
        "3.1": {
            "capture": "3.1",
            "tower": "tower_2",
            "copy": "copy_001_2026-08-04T14_36_47Z",
            "sha256": "0bb80f037f044e3b386bed2b2175d5a20d70e0d0c40ded12fbabdb48c086792d",
        },
        "4.1": {
            "capture": "4.1.1",
            "tower": "tower_2",
            "copy": "copy_001_2026-08-04T14_51_58Z",
            "sha256": "cc5db65f8f2b56f008993bf1c85fcfa5fa9b66391c799ff5cd8757e2d4579949",
        },
    }
    settings = ("exposure", "Illu_Coax", "Illu_1", "Illu_2", "zoom_um")
    for position_id, spec in sources.items():
        metadata_path = (
            V14_ROOT
            / "provenance/v13_manual_saved_entry_positions"
            / spec["capture"]
            / "metadata.json"
        )
        source_bytes = metadata_path.read_bytes()
        require(hashlib.sha256(source_bytes).hexdigest() == spec["sha256"], f"trusted source hash changed for {position_id}")
        metadata = json.loads(source_bytes)
        stored = data["stored_positions"][position_id]
        for group in (spec["tower"], "camera", "zoom"):
            require(
                stored["machine_positions_um"][group] == metadata["machine_positions_um"][group],
                f"{position_id} {group} no longer matches trusted V13 manual metadata",
            )
        for name in settings:
            require(
                stored["camera_settings"][name] == metadata["camera_settings"][name],
                f"{position_id} camera setting {name} no longer matches trusted metadata",
            )
        expected_source = (
            "migrations/migration_v13/migration back/manual_saved_positions_2026-08-04/"
            f"manual_saved_position_images/{spec['capture']}/{spec['copy']}/metadata.json"
        )
        require(stored["camera_settings"]["source"] == expected_source, f"wrong provenance string for {position_id}")


def check_no_external_source_dependencies() -> None:
    sources = [
        *PYTHON_ENV.glob("*.py"),
        *(path for path in Path(V14_ROOT / "tools").glob("*.py") if path.resolve() != Path(__file__).resolve()),
    ]
    for path in sources:
        text = path.read_text(encoding="utf-8")
        for forbidden in FORBIDDEN_SOURCE_TEXT:
            require(forbidden not in text, f"{path.relative_to(V14_ROOT)} contains forbidden external reference {forbidden!r}")


def check_xseq_module_contracts() -> None:
    for path in (*WORKFLOW_DIR.glob("*.xseq"), *MANUAL_DIR.glob("*.xseq")):
        root = ET.parse(path).getroot()
        calls = [statement for statement in root.findall("Statement") if statement.attrib.get("Name") == "TMPython_ExecuteScript"]
        # CameraOnly sequences are pure-motion sequences with no Python call.
        if not path.name.startswith("SUB_CleanroomCameraOnly_To_"):
            require(calls, f"{path.name} has no TMPython call")
        for call in calls:
            values = {
                parameter.attrib.get("Name", ""): parameter.attrib.get("StringValue") or parameter.attrib.get("VariableName") or ""
                for parameter in call.findall("Parameter")
            }
            require(values.get("Interpreter") == "Python_310_PYTHON_AUTOMATION_INTERPRETER", f"{path.name} wrong interpreter")
            allowed_calls = {
                "cleanroom_workflow": {"CleanroomWorkflowStep", "CleanroomVisionReviewStep"},
                "cleanroom_manual_save": {"CleanroomManualSavePositionStep"},
                "cleanroom_autofocus": {"CleanroomAutofocusStep"},
            }
            module = values.get("Module")
            require(module in allowed_calls, f"{path.name} wrong module")
            require(values.get("Class") in allowed_calls[module], f"{path.name} wrong class")
            for name in ("ParamIn", "ParamOut"):
                parameter = call.find(f"Parameter[@Name='{name}']")
                require(parameter is not None and parameter.attrib.get("ValueType") == "Variable", f"{path.name} {name} is not a variable")
        if path.name == "SUB_CleanroomManualSavePosition_ReadOnly.xseq":
            statement_names = [statement.attrib.get("Name") for statement in root.findall("Statement")]
            require("MoveStage" not in statement_names, "manual saver must not move a stage")
            require("SetAnalogOut" not in statement_names, "manual saver must not change a setting")
            require(statement_names.count("QueryStage") == 10, "manual saver must query camera, towers, and Zoom")
            require(statement_names.count("GetAnalogOut") == 4, "manual saver must query exposure and illumination")
            require("Grab" in statement_names and "IMAQWriteFile" in statement_names, "manual saver must capture CAM_12")


def run_imports_and_detection(root: Path) -> None:
    script = f"""
import json
from pathlib import Path
import sys
import tempfile

root = Path({str(root)!r}).resolve()
python_env = root / 'python_env'
sys.path.insert(0, str(python_env))

import cleanroom_detection_support
import cleanroom_manual_save
import _cleanroom_manual_save_subprocess_runner
import cleanroom_autofocus
import _cleanroom_autofocus_subprocess_runner
import hill_climb
import peak_scan
import cleanroom_focus_metrics
import cleanroom_workflow
import vision_recognition_lab
import cleanroom_review_ui

modules = (
    cleanroom_detection_support, cleanroom_manual_save, _cleanroom_manual_save_subprocess_runner,
    cleanroom_autofocus, _cleanroom_autofocus_subprocess_runner, hill_climb, peak_scan, cleanroom_focus_metrics,
    cleanroom_workflow, vision_recognition_lab, cleanroom_review_ui,
)
for module in modules:
    assert Path(module.__file__).resolve().parent == python_env, (module.__name__, module.__file__)
assert cleanroom_review_ui.DETECTION_IMPORT_ERROR is None, cleanroom_review_ui.DETECTION_IMPORT_ERROR
assert cleanroom_workflow.SCHEMA_VERSION == 2
assert cleanroom_workflow.CleanroomWorkflowStep
assert cleanroom_workflow.CleanroomVisionReviewStep
assert cleanroom_workflow.TRENCH_SIDE_SURFACE_GAP_UM == 150.0
assert cleanroom_workflow.TRENCH_RAISED_TOP_CLEARANCE_UM == 700.0
assert cleanroom_workflow.ENTRY_CLEARANCE_ABOVE_ENTRY_TARGET_UM == 20000.0
assert cleanroom_workflow.APPLIED_MOVE_POSITION_TOLERANCE_UM == 1.0
assert cleanroom_workflow.FINAL_PLACEMENT_TRANSITION_ORDER == ('ball_2_final', 'ball_1_final')
assert cleanroom_manual_save.CleanroomManualSavePositionStep
assert len(cleanroom_manual_save.choices_payload()) == 21
assert cleanroom_autofocus.CleanroomAutofocusStep
assert cleanroom_autofocus.SCHEMA_VERSION == 2
assert cleanroom_autofocus.validated_annulus_half_width(
    cleanroom_autofocus.ANNULUS_HALF_WIDTH_PX,
    cleanroom_focus_metrics.CircleShape(center_x=300.0, center_y=300.0, radius=198.0),
) == 45.0
assert hill_climb.HillClimbController
assert peak_scan.PeakScanController
assert cleanroom_focus_metrics.CircleShape

data = cleanroom_workflow.load_cleanroom_data({{'data_path': str(python_env / 'cleanroom_data.json')}})
entry = data['role_defaults']['capture_defaults']['2.1.1']['ball_1_gross_ball']
roi_data = entry['roi']
gray = vision_recognition_lab.read_grayscale_image(root / 'data/standard_images/newhead/2.1.1.PNG')
roi = vision_recognition_lab.VisionROI(
    kind=roi_data['kind'], x1=roi_data['x1'], y1=roi_data['y1'],
    x2=roi_data['x2'], y2=roi_data['y2'], orientation=roi_data.get('orientation', 'right'),
)
result = vision_recognition_lab.recognize_coarse_top_ball(gray, (roi,), '2.1.1')
assert result.circles, result.message
circle = result.circles[0]
assert 0.0 <= circle.x < gray.shape[1] and 0.0 <= circle.y < gray.shape[0]

with tempfile.TemporaryDirectory(prefix='v14_manual_save_') as temporary:
    temporary = Path(temporary)
    payload = {{
        'schema_version': 2,
        'selected_save_label': '2.1.1',
        'image_path': str(root / 'data/standard_images/newhead/2.1.1.PNG'),
        'archive_root': str(temporary / 'archive'),
        'output_path': str(temporary / 'result.json'),
        'zoom_um': 4500.0,
        'camera_exposure': 12345.0,
        'illu_coax': 0.9,
        'illu_1': 0.9,
        'illu_2': 0.9,
    }}
    for stage in ('camera', 'tower_1', 'tower_2'):
        for axis, value in zip(('machine_x_um', 'machine_y_um', 'machine_z_um'), (1.0, 2.0, 3.0)):
            payload[f'{{stage}}_{{axis}}'] = value
    saved = cleanroom_manual_save.save_position_image_archive(payload)
    assert saved['ok'] is True and saved['move_count'] == 0
    assert saved['source_image_sha256'] == saved['saved_image_sha256']

with tempfile.TemporaryDirectory(prefix='v14_entry_') as temporary:
    temporary = Path(temporary)
    memory_path = temporary / 'memory.json'
    pickup = {{
        'camera': {{'machine_x_um': -74996.25, 'machine_y_um': -44001.0, 'machine_z_um': -60395.25}},
        'tower_1': dict(data['stored_positions']['1.1']['machine_positions_um']['tower_1']),
        'tower_2': {{'machine_x_um': 0.0, 'machine_y_um': 0.0, 'machine_z_um': 0.0}},
        'zoom': {{'zoom_um': 0.0}},
    }}
    entry_params = {{'schema_version': 2, 'target': 'ball_1', 'memory_path': str(memory_path), 'machine_positions_um': pickup}}
    cleanroom_workflow.record_calibration(entry_params)
    cleanroom_workflow.begin_run({{'schema_version': 2, 'memory_path': str(memory_path)}})
    moved_pickup = json.loads(json.dumps(pickup))
    moved_pickup['tower_1']['machine_x_um'] += 32602.5
    moved_pickup['tower_1']['machine_y_um'] += 602.3
    moved_pickup['tower_1']['machine_z_um'] -= 37573.2
    moved_entry_params = dict(entry_params)
    moved_entry_params['machine_positions_um'] = moved_pickup
    entry = cleanroom_workflow.next_entry_move(moved_entry_params)
    assert entry['entry_axis_order'] == ['machine_y_um', 'machine_z_um', 'machine_x_um', 'machine_y_um']
    assert entry['delta4_um'] == -20000.0
    assert entry['stage1'] == 'Align_Y1' and entry['delta1_um'] > 0.0
    assert entry['entry_start_delta_from_calibrated_pickup_um']['machine_x_um'] == 32602.5
    assert entry['entry_start_policy'].startswith('accept the fresh current tower pose')
    try:
        cleanroom_workflow.next_entry_move(moved_entry_params)
    except ValueError as error:
        assert 'already planned' in str(error) and 'refusing to recreate or reuse' in str(error)
    else:
        raise AssertionError('second calibrated entry request did not fail closed')
    cleanroom_workflow.begin_run({{'schema_version': 2, 'memory_path': str(memory_path)}})
    above_clearance = json.loads(json.dumps(pickup))
    above_clearance['tower_1']['machine_y_um'] = entry['clearance_machine_y_um'] + 1.1
    above_entry_params = dict(entry_params)
    above_entry_params['machine_positions_um'] = above_clearance
    try:
        cleanroom_workflow.next_entry_move(above_entry_params)
    except ValueError as error:
        assert 'already above planned clearance' in str(error)
    else:
        raise AssertionError('entry that would descend before lateral motion did not fail closed')
print(json.dumps({{'module_root': str(python_env), 'circle': [circle.x, circle.y, circle.radius], 'manual_save': saved['action']}}))
"""
    result = run_checked([sys.executable, "-B", "-c", script], cwd=root)
    require("circle" in result.stdout, "isolated detection smoke produced no result")


def check_isolated_imports_and_detection() -> None:
    run_imports_and_detection(V14_ROOT)


def check_tools_and_preflight() -> None:
    run_checked([sys.executable, "-B", str(V14_ROOT / "tools/cleanroom_role_setter.py"), "--list"], cwd=V14_ROOT)
    run_checked([sys.executable, "-B", str(V14_ROOT / "tools/demo_cleanroom_review_ui.py"), "--list"], cwd=V14_ROOT)
    run_checked([sys.executable, "-B", str(PYTHON_ENV / "cleanroom_preflight_check.py")], cwd=V14_ROOT)


def check_isolated_regeneration() -> None:
    def comparable(relative: str, root: Path) -> object:
        path = root / relative
        if relative == "measurement_plan.json":
            payload = json.loads(path.read_text(encoding="utf-8"))
            payload.pop("generated_at_utc", None)
            return payload
        return path.read_bytes()

    before = {relative: comparable(relative, V14_ROOT) for relative in GENERATED_RELATIVE_PATHS}
    with tempfile.TemporaryDirectory(prefix="migration_v14_validate_") as temporary:
        isolated_root = Path(temporary) / "Python_Automation"
        shutil.copytree(V14_ROOT, isolated_root)
        run_imports_and_detection(isolated_root)
        run_checked([sys.executable, "-B", str(isolated_root / "tools/cleanroom_role_setter.py"), "--list"], cwd=isolated_root)
        run_checked([sys.executable, "-B", str(isolated_root / "tools/demo_cleanroom_review_ui.py"), "--list"], cwd=isolated_root)
        run_checked([sys.executable, "-B", str(isolated_root / "python_env/cleanroom_preflight_check.py")], cwd=isolated_root)
        run_checked([sys.executable, "-B", str(isolated_root / "tools/generate_cleanroom_yase.py")], cwd=isolated_root)
        for relative, expected in before.items():
            actual = comparable(relative, isolated_root)
            require(actual == expected, f"isolated regeneration changed {relative}")


def main() -> int:
    checks = (
        ("file_layout", check_file_layout),
        ("data_contracts", check_data_contracts),
        ("file_hash_manifest", check_file_hash_manifest),
        ("trusted_position_provenance", check_trusted_position_provenance),
        ("external_dependency_scan", check_no_external_source_dependencies),
        ("xseq_module_contracts", check_xseq_module_contracts),
        ("isolated_imports_and_detection", check_isolated_imports_and_detection),
        ("tools_and_preflight", check_tools_and_preflight),
        ("isolated_regeneration", check_isolated_regeneration),
    )
    for name, check in checks:
        check()
        print(f"[ok] {name}")
    print("Migration V14 is self-contained and repository-audited for staged deployment.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
