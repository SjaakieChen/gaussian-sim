"""Validate that Migration V13 works without repository or older-migration imports."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from typing import Sequence
import xml.etree.ElementTree as ET


V13_ROOT = Path(__file__).resolve().parents[1]
PYTHON_ENV = V13_ROOT / "python_env"
WORKFLOW_DIR = V13_ROOT / "SUB_cleanroom_vision_workflow"
# Manually-invoked utility sequences (autofocus, manual position save,
# move-to-a-saved-standard-position) live apart from the automatic vision
# workflow entry points -- mirrors tools/generate_cleanroom_yase.py's
# WORKFLOW_DIR/MANUAL_DIR split.
MANUAL_DIR = V13_ROOT / "SUB_cleanroom_manual"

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
    "SUB_CleanroomMoveToPosition_1.0.xseq",
    "SUB_CleanroomMoveToPosition_3.0.xseq",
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
    "migrations/migration_",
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
    require(V13_ROOT.name == "migration_v13", f"unexpected package folder: {V13_ROOT}")
    runtime_files = {path.name for path in PYTHON_ENV.iterdir() if path.is_file()}
    require(runtime_files == EXPECTED_RUNTIME_FILES, f"runtime file mismatch: {sorted(runtime_files ^ EXPECTED_RUNTIME_FILES)}")
    workflow_xseq = {path.name for path in WORKFLOW_DIR.glob("*.xseq")}
    require(workflow_xseq == EXPECTED_WORKFLOW_XSEQ, f"workflow XSEQ file mismatch: {sorted(workflow_xseq ^ EXPECTED_WORKFLOW_XSEQ)}")
    manual_xseq = {path.name for path in MANUAL_DIR.glob("*.xseq")}
    require(manual_xseq == EXPECTED_MANUAL_XSEQ, f"manual XSEQ file mismatch: {sorted(manual_xseq ^ EXPECTED_MANUAL_XSEQ)}")
    require(len(list((V13_ROOT / "data/standard_images/newhead").glob("*.PNG"))) == 12, "expected 12 standard captures")
    require(len(list((V13_ROOT / "reference_data/newhead").glob("*.PNG"))) == 17, "expected 17 reference images")
    require((PYTHON_ENV / "log").is_dir(), "python_env/log is missing")


def check_data_contracts() -> None:
    data = json.loads((PYTHON_ENV / "cleanroom_data.json").read_text(encoding="utf-8"))
    defaults = json.loads((V13_ROOT / "reference_data/vision_role_defaults.json").read_text(encoding="utf-8"))
    measurement = json.loads((V13_ROOT / "measurement_plan.json").read_text(encoding="utf-8"))
    manifest = json.loads((V13_ROOT / "package_manifest.json").read_text(encoding="utf-8"))
    require(data.get("schema_version") == 2, "cleanroom_data schema must be 2")
    require(data.get("role_defaults") == defaults, "cleanroom_data role defaults are not synchronized")
    require(data.get("role_default_source") == "reference_data/vision_role_defaults.json", "wrong role-default provenance")
    require(measurement.get("schema_version") == 2, "measurement plan schema must be 2")
    require(manifest.get("migration") == "v13", "package manifest is not V13")
    require((V13_ROOT / "requirements.txt").read_bytes() == (PYTHON_ENV / "requirements.txt").read_bytes(), "requirements copies differ")


def check_no_external_source_dependencies() -> None:
    sources = [
        *PYTHON_ENV.glob("*.py"),
        *(path for path in Path(V13_ROOT / "tools").glob("*.py") if path.resolve() != Path(__file__).resolve()),
    ]
    for path in sources:
        text = path.read_text(encoding="utf-8")
        for forbidden in FORBIDDEN_SOURCE_TEXT:
            require(forbidden not in text, f"{path.relative_to(V13_ROOT)} contains forbidden external reference {forbidden!r}")


def check_xseq_module_contracts() -> None:
    for path in (*WORKFLOW_DIR.glob("*.xseq"), *MANUAL_DIR.glob("*.xseq")):
        root = ET.parse(path).getroot()
        calls = [statement for statement in root.findall("Statement") if statement.attrib.get("Name") == "TMPython_ExecuteScript"]
        # CameraOnly and MoveToPosition are pure-motion sequences with no
        # Python involvement at all.
        if not path.name.startswith("SUB_CleanroomCameraOnly_To_") and not path.name.startswith("SUB_CleanroomMoveToPosition_"):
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
assert cleanroom_manual_save.CleanroomManualSavePositionStep
assert len(cleanroom_manual_save.choices_payload()) == 17
assert cleanroom_autofocus.CleanroomAutofocusStep
assert cleanroom_autofocus.SCHEMA_VERSION == 2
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

with tempfile.TemporaryDirectory(prefix='v13_manual_save_') as temporary:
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
print(json.dumps({{'module_root': str(python_env), 'circle': [circle.x, circle.y, circle.radius], 'manual_save': saved['action']}}))
"""
    result = run_checked([sys.executable, "-B", "-c", script], cwd=root)
    require("circle" in result.stdout, "isolated detection smoke produced no result")


def check_isolated_imports_and_detection() -> None:
    run_imports_and_detection(V13_ROOT)


def check_tools_and_preflight() -> None:
    run_checked([sys.executable, "-B", str(V13_ROOT / "tools/cleanroom_role_setter.py"), "--list"], cwd=V13_ROOT)
    run_checked([sys.executable, "-B", str(V13_ROOT / "tools/demo_cleanroom_review_ui.py"), "--list"], cwd=V13_ROOT)
    run_checked([sys.executable, "-B", str(PYTHON_ENV / "cleanroom_preflight_check.py")], cwd=V13_ROOT)


def check_isolated_regeneration() -> None:
    def comparable(relative: str, root: Path) -> object:
        path = root / relative
        if relative == "measurement_plan.json":
            payload = json.loads(path.read_text(encoding="utf-8"))
            payload.pop("generated_at_utc", None)
            return payload
        return path.read_bytes()

    before = {relative: comparable(relative, V13_ROOT) for relative in GENERATED_RELATIVE_PATHS}
    with tempfile.TemporaryDirectory(prefix="migration_v13_validate_") as temporary:
        isolated_root = Path(temporary) / "Python_Automation"
        shutil.copytree(V13_ROOT, isolated_root)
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
        ("external_dependency_scan", check_no_external_source_dependencies),
        ("xseq_module_contracts", check_xseq_module_contracts),
        ("isolated_imports_and_detection", check_isolated_imports_and_detection),
        ("tools_and_preflight", check_tools_and_preflight),
        ("isolated_regeneration", check_isolated_regeneration),
    )
    for name, check in checks:
        check()
        print(f"[ok] {name}")
    print("Migration V13 is self-contained for staged deployment.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
