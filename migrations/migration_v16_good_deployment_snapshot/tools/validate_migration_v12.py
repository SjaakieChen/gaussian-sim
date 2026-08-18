"""Validate that Migration V12 works without repository or older-migration imports."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from typing import Sequence
import xml.etree.ElementTree as ET


V12_ROOT = Path(__file__).resolve().parents[1]
PYTHON_ENV = V12_ROOT / "python_env"
WORKFLOW_DIR = V12_ROOT / "SUB_cleanroom_vision_workflow"

EXPECTED_XSEQ = {
    "SUB_CleanroomStartRun_ReadOnly.xseq",
    "SUB_CleanroomManualSavePosition_ReadOnly.xseq",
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
CAPTURE_IDS_BY_XSEQ = {
    "SUB_CleanroomBall1Workflow_Guarded.xseq": (
        "2.1.1", "2.2.1", "2.2.2", "2.3.1", "2.4.1", "2.5.1",
    ),
    "SUB_CleanroomBall2Workflow_Guarded.xseq": (
        "4.1.1", "4.2.1", "4.2.2", "4.3.1", "4.4.1", "4.5.1",
    ),
}
EXPECTED_RUNTIME_FILES = {
    "_cleanroom_manual_save_subprocess_runner.py",
    "cleanroom_data.json",
    "cleanroom_detection_support.py",
    "cleanroom_manual_save.py",
    "cleanroom_preflight_check.py",
    "cleanroom_review_ui.py",
    "cleanroom_workflow.py",
    "patch_tmpython_stdout.py",
    "requirements.txt",
    "vision_recognition_lab.py",
}
GENERATED_RELATIVE_PATHS = {
    "measurement_plan.json",
    "python_env/cleanroom_data.json",
    *(f"SUB_cleanroom_vision_workflow/{name}" for name in EXPECTED_XSEQ),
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
    require(V12_ROOT.name == "migration_v12", f"unexpected package folder: {V12_ROOT}")
    runtime_files = {path.name for path in PYTHON_ENV.iterdir() if path.is_file()}
    require(runtime_files == EXPECTED_RUNTIME_FILES, f"runtime file mismatch: {sorted(runtime_files ^ EXPECTED_RUNTIME_FILES)}")
    xseq = {path.name for path in WORKFLOW_DIR.glob("*.xseq")}
    require(xseq == EXPECTED_XSEQ, f"XSEQ file mismatch: {sorted(xseq ^ EXPECTED_XSEQ)}")
    require(len(list((V12_ROOT / "data/standard_images/newhead").glob("*.PNG"))) == 12, "expected 12 standard captures")
    require(len(list((V12_ROOT / "reference_data/newhead").glob("*.PNG"))) == 17, "expected 17 reference images")
    require((PYTHON_ENV / "log").is_dir(), "python_env/log is missing")


def check_data_contracts() -> None:
    data = json.loads((PYTHON_ENV / "cleanroom_data.json").read_text(encoding="utf-8"))
    defaults = json.loads((V12_ROOT / "reference_data/vision_role_defaults.json").read_text(encoding="utf-8"))
    measurement = json.loads((V12_ROOT / "measurement_plan.json").read_text(encoding="utf-8"))
    manifest = json.loads((V12_ROOT / "package_manifest.json").read_text(encoding="utf-8"))
    require(data.get("schema_version") == 2, "cleanroom_data schema must be 2")
    require(data.get("role_defaults") == defaults, "cleanroom_data role defaults are not synchronized")
    require(data.get("role_default_source") == "reference_data/vision_role_defaults.json", "wrong role-default provenance")
    require(
        data.get("role_specs", {}).get("2.3.1") == ["ball_1_gross_ball", "laser_reference"],
        "2.3.1 must require only the top-view Ball 1 and laser rectangle",
    )
    require(
        data.get("role_specs", {}).get("4.3.1") == ["ball_2_gross_ball", "laser_reference"],
        "4.3.1 must require only the top-view Ball 2 and laser rectangle",
    )
    require(measurement.get("schema_version") == 2, "measurement plan schema must be 2")
    require(manifest.get("migration") == "v12", "package manifest is not V12")
    require((V12_ROOT / "requirements.txt").read_bytes() == (PYTHON_ENV / "requirements.txt").read_bytes(), "requirements copies differ")


def check_no_external_source_dependencies() -> None:
    sources = [
        *PYTHON_ENV.glob("*.py"),
        *(path for path in Path(V12_ROOT / "tools").glob("*.py") if path.resolve() != Path(__file__).resolve()),
    ]
    for path in sources:
        text = path.read_text(encoding="utf-8")
        for forbidden in FORBIDDEN_SOURCE_TEXT:
            require(forbidden not in text, f"{path.relative_to(V12_ROOT)} contains forbidden external reference {forbidden!r}")


def check_xseq_module_contracts() -> None:
    for path in WORKFLOW_DIR.glob("*.xseq"):
        root = ET.parse(path).getroot()
        calls = [statement for statement in root.findall("Statement") if statement.attrib.get("Name") == "TMPython_ExecuteScript"]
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


def check_capture_retake_contracts(workflow_dir: Path = WORKFLOW_DIR) -> None:
    """Prove every Retake repeats fresh pose queries and the exact image grab."""

    for filename, capture_ids in CAPTURE_IDS_BY_XSEQ.items():
        path = workflow_dir / filename
        statements = list(ET.parse(path).getroot().findall("Statement"))
        for capture_id in capture_ids:
            safe = capture_id.replace(".", "_")
            start_label = f"L_Capture_{safe}_Start"
            start_indexes = [index for index, statement in enumerate(statements) if statement.attrib.get("Label") == start_label]
            require(len(start_indexes) == 1, f"{filename} {capture_id} must have one retake-loop start label")
            start_index = start_indexes[0]

            grab_index = next(
                (index for index in range(start_index + 1, len(statements)) if statements[index].attrib.get("Name") == "Grab"),
                -1,
            )
            write_index = next(
                (index for index in range(grab_index + 1, len(statements)) if statements[index].attrib.get("Name") == "IMAQWriteFile"),
                -1,
            )
            require(grab_index > start_index and write_index > grab_index, f"{filename} {capture_id} has invalid query/grab/write order")

            retake_if_index = next(
                (
                    index
                    for index in range(write_index + 1, len(statements))
                    if statements[index].attrib.get("Name") == "ifstring"
                    and any(parameter.attrib.get("StringValue") == "retake_requested" for parameter in statements[index].findall("Parameter"))
                ),
                -1,
            )
            require(retake_if_index > write_index, f"{filename} {capture_id} has no Retake decision")
            require(retake_if_index + 1 < len(statements), f"{filename} {capture_id} Retake decision has no Goto")
            retake_goto = statements[retake_if_index + 1]
            retake_target = retake_goto.find("Parameter[@Name='Label']")
            require(
                retake_goto.attrib.get("Name") == "Goto"
                and retake_target is not None
                and retake_target.attrib.get("StringValue") == start_label,
                f"{filename} {capture_id} Retake must jump to {start_label}",
            )

            before_queries = [statement for statement in statements[start_index + 1 : grab_index] if statement.attrib.get("Name") == "QueryStage"]
            after_queries = [statement for statement in statements[grab_index + 1 : write_index] if statement.attrib.get("Name") == "QueryStage"]
            require(len(before_queries) == 10, f"{filename} {capture_id} must query 10 live coordinates before Grab")
            require(len(after_queries) == 10, f"{filename} {capture_id} must query 10 live coordinates after Grab")
            require(
                all(
                    any((parameter.attrib.get("VariableName") or "").startswith("d_Before") for parameter in statement.findall("Parameter"))
                    for statement in before_queries
                ),
                f"{filename} {capture_id} before-Grab QueryStage outputs use the wrong variables",
            )
            require(
                all(
                    any((parameter.attrib.get("VariableName") or "").startswith("d_After") for parameter in statement.findall("Parameter"))
                    for statement in after_queries
                ),
                f"{filename} {capture_id} after-Grab QueryStage outputs use the wrong variables",
            )
            retake_loop_names = {
                statement.attrib.get("Name") for statement in statements[start_index : retake_if_index + 2]
            }
            require("MoveStage" not in retake_loop_names, f"{filename} {capture_id} Retake loop must not move a stage")
            require("SetAnalogOut" not in retake_loop_names, f"{filename} {capture_id} Retake loop must not change settings")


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
import cleanroom_workflow
import vision_recognition_lab
import cleanroom_review_ui

modules = (cleanroom_detection_support, cleanroom_manual_save, _cleanroom_manual_save_subprocess_runner, cleanroom_workflow, vision_recognition_lab, cleanroom_review_ui)
for module in modules:
    assert Path(module.__file__).resolve().parent == python_env, (module.__name__, module.__file__)
assert cleanroom_review_ui.DETECTION_IMPORT_ERROR is None, cleanroom_review_ui.DETECTION_IMPORT_ERROR
assert cleanroom_workflow.SCHEMA_VERSION == 2
assert cleanroom_workflow.CleanroomWorkflowStep
assert cleanroom_workflow.CleanroomVisionReviewStep
assert cleanroom_manual_save.CleanroomManualSavePositionStep
assert len(cleanroom_manual_save.choices_payload()) == 16

data = cleanroom_workflow.load_cleanroom_data({{'data_path': str(python_env / 'cleanroom_data.json')}})
expected_top_only_roles = {{
    '2.3.1': ['ball_1_gross_ball', 'laser_reference'],
    '4.3.1': ['ball_2_gross_ball', 'laser_reference'],
}}
for capture_id, required_roles in expected_top_only_roles.items():
    assert cleanroom_workflow.ROLE_SPECS[capture_id] == required_roles
    defaults = data['role_defaults']['capture_defaults'][capture_id]
    session = {{
        'capture_id': capture_id,
        'selected_recognition': {{role: defaults[role] for role in required_roles}},
    }}
    cleanroom_workflow.validate_reviewed_capture(capture_id, session)
    prediction = cleanroom_workflow.camera_center_prediction(capture_id, session)
    assert prediction['prediction_kind'] == 'fine_top_zoom'
    assert prediction['pixel_source_rule'] == 'top prediction X and top prediction Y'
    assert 'side_prediction_px' not in prediction
    assert prediction['predicted_ball_center_px']['x'] == prediction['top_prediction_px']['x']
    assert prediction['predicted_ball_center_px']['y'] == prediction['top_prediction_px']['y']
    indicators = cleanroom_review_ui.next_position_indicators(capture_id, session)
    assert [indicator['view'] for indicator in indicators] == ['TOP']
    image = vision_recognition_lab.read_grayscale_image(root / f'data/standard_images/newhead/{{capture_id}}.PNG')
    position_id = cleanroom_workflow.CAPTURE_SPECS[capture_id]['position_id']
    plan = cleanroom_workflow.build_camera_centering_plan({{
        'run_id': 'v12-camera-centering-regression',
        'capture_id': capture_id,
        'revision': 1,
        'target': cleanroom_workflow.CAPTURE_SPECS[capture_id]['target'],
        'session': session,
        'image_dimensions_px': {{'image_width_px': image.shape[1], 'image_height_px': image.shape[0]}},
        'machine_positions_um': data['stored_positions'][position_id]['machine_positions_um'],
    }})
    expected_delta_z = (
        image.shape[0] / 2.0 - prediction['top_prediction_px']['y']
    ) * prediction['camera_axis_scale_um_per_pixel']['machine_z_um']
    assert abs(plan['camera_delta_um']['machine_z_um'] - expected_delta_z) < 1e-9

for capture_id, expected_y in {{'2.4.1': -45395.0, '2.5.1': -44996.0, '4.4.1': -45395.0, '4.5.1': -44996.0}}.items():
    pose = cleanroom_workflow.capture_camera_pose(data, capture_id)
    settings = cleanroom_workflow.capture_settings(data, capture_id)
    assert pose['machine_y_um'] == expected_y, (capture_id, pose)
    assert settings['zoom_um'] == 4500.0, (capture_id, settings)

initial_defaults = data['role_defaults']['capture_defaults']['2.1.1']
initial_roles = cleanroom_workflow.ROLE_SPECS['2.1.1']
initial_session = {{
    'capture_id': '2.1.1',
    'selected_recognition': {{role: initial_defaults[role] for role in initial_roles}},
}}
initial_prediction = cleanroom_workflow.camera_center_prediction('2.1.1', initial_session)
assert initial_prediction['pixel_source_rule'] == 'top prediction X combined with side prediction Y'
assert 'side_prediction_px' in initial_prediction

with tempfile.TemporaryDirectory(prefix='v12_retake_pose_') as temporary:
    temporary = Path(temporary)
    memory_path = temporary / 'memory.json'
    common = {{
        'memory_path': str(memory_path),
        'memory_output_path': str(memory_path),
        'evidence_root_dir': str(temporary / 'evidence'),
        'data_path': str(python_env / 'cleanroom_data.json'),
    }}
    cleanroom_workflow.begin_run(common)

    retake_session = {{'action': 'retake_requested', 'capture_id': '2.3.1'}}
    retake_result = cleanroom_workflow.record_capture({{
        **common,
        'capture_id': '2.3.1',
        'review_session': retake_session,
    }})
    assert retake_result['action'] == 'retake_requested'
    assert retake_result['memory_updated'] is False
    memory_after_first_retake = json.loads(memory_path.read_text(encoding='utf-8'))
    assert '2.3.1' not in memory_after_first_retake['capture_records']

    def complete_pose(base):
        return {{
            'camera': {{'machine_x_um': base + 1.0, 'machine_y_um': base + 2.0, 'machine_z_um': base + 3.0}},
            'tower_1': {{'machine_x_um': base + 4.0, 'machine_y_um': base + 5.0, 'machine_z_um': base + 6.0}},
            'tower_2': {{'machine_x_um': base + 7.0, 'machine_y_um': base + 8.0, 'machine_z_um': base + 9.0}},
            'zoom': {{'zoom_um': base + 10.0}},
        }}

    before_pose = complete_pose(0.0)
    after_pose = complete_pose(100.0)
    submit_session = {{
        'action': 'submitted',
        'capture_id': '2.3.1',
        'image_width_px': 2592,
        'image_height_px': 1944,
        'selected_recognition': {{
            role: data['role_defaults']['capture_defaults']['2.3.1'][role]
            for role in cleanroom_workflow.ROLE_SPECS['2.3.1']
        }},
    }}
    submit_result = cleanroom_workflow.record_capture({{
        **common,
        'capture_id': '2.3.1',
        'image_path': str(root / 'data/standard_images/newhead/2.3.1.PNG'),
        'review_session': submit_session,
        'machine_positions_before_grab_um': before_pose,
        'machine_positions_after_grab_um': after_pose,
    }})
    assert submit_result['action'] == 'capture_recorded'
    assert submit_result['memory_updated'] is True
    accepted_memory = json.loads(memory_path.read_text(encoding='utf-8'))
    accepted_record = accepted_memory['capture_records']['2.3.1']
    assert accepted_record['revision'] == 1
    assert accepted_record['machine_positions_before_grab_um'] == before_pose
    assert accepted_record['machine_positions_after_grab_um'] == after_pose
    assert accepted_record['machine_positions_um'] == after_pose
    assert accepted_record['fresh_pose_contract']['retake_button_requeries_machine_coordinates'] is True

    memory_bytes_before_second_retake = memory_path.read_bytes()
    second_retake_result = cleanroom_workflow.record_capture({{
        **common,
        'capture_id': '2.3.1',
        'review_session': retake_session,
    }})
    assert second_retake_result['action'] == 'retake_requested'
    assert second_retake_result['memory_updated'] is False
    assert memory_path.read_bytes() == memory_bytes_before_second_retake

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

with tempfile.TemporaryDirectory(prefix='v12_manual_save_') as temporary:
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
    run_imports_and_detection(V12_ROOT)


def check_tools_and_preflight() -> None:
    run_checked([sys.executable, "-B", str(V12_ROOT / "tools/cleanroom_role_setter.py"), "--list"], cwd=V12_ROOT)
    run_checked([sys.executable, "-B", str(V12_ROOT / "tools/demo_cleanroom_review_ui.py"), "--list"], cwd=V12_ROOT)
    run_checked([sys.executable, "-B", str(PYTHON_ENV / "cleanroom_preflight_check.py")], cwd=V12_ROOT)


def check_isolated_regeneration() -> None:
    def comparable(relative: str, root: Path) -> object:
        path = root / relative
        if relative == "measurement_plan.json":
            payload = json.loads(path.read_text(encoding="utf-8"))
            payload.pop("generated_at_utc", None)
            return payload
        return path.read_bytes()

    before = {relative: comparable(relative, V12_ROOT) for relative in GENERATED_RELATIVE_PATHS}
    with tempfile.TemporaryDirectory(prefix="migration_v12_validate_") as temporary:
        isolated_root = Path(temporary) / "Python_Automation"
        shutil.copytree(V12_ROOT, isolated_root)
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
        ("capture_retake_contracts", check_capture_retake_contracts),
        ("isolated_imports_and_detection", check_isolated_imports_and_detection),
        ("tools_and_preflight", check_tools_and_preflight),
        ("isolated_regeneration", check_isolated_regeneration),
    )
    for name, check in checks:
        check()
        print(f"[ok] {name}")
    print("Migration V12 is self-contained for staged deployment.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
