"""Validate Migration V21 as a self-contained staged-deployment package.

This proves package layout, hashes, serialization, generated-file identity,
and the repository contracts frozen in the package. It does not commission
motion, signs, limits, optics, lighting, focus, or repeatability on hardware.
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


V21_ROOT = Path(__file__).resolve().parents[1]
PYTHON_ENV = V21_ROOT / "python_env"
TOOLS_DIR = V21_ROOT / "tools"
WORKFLOW_DIR = V21_ROOT / "SUB_cleanroom_vision_workflow"
MANUAL_DIR = V21_ROOT / "SUB_cleanroom_manual"
PROTOTYPES_PATH = V21_ROOT / "provenance/deployed_statement_prototypes_2026-08-04.xml"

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
    "SUB_CleanroomOpticalOptimizationEvaluation_Guarded.xseq",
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
    "cleanroom_optical_optimization_evaluation.py",
    "cleanroom_optical_strategies.py",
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
    "prepare_move_back_snapshot.py",
    "validate_active_cleanroom_changes.py",
    "validate_migration_v21.py",
    "validate_side_trench_detection.py",
}
EXPECTED_ROOT_FILES = {
    ".gitattributes",
    "CLEANROOM_MOVEMENT_LOGIC.md",
    "COMMON_MISTAKES.md",
    "file_manifest_sha256.json",
    "MACHINE_CONFIGURATION.md",
    "measurement_plan.json",
    "OPEN_CLEANROOM_DEMOS.cmd",
    "package_manifest.json",
    "README.md",
    "V21_CHANGES.md",
    "VISION_SYSTEM_CURRENT_STATE.md",
}
EXPECTED_DOC_FILES = {
    "README.md",
    "audits/MIGRATION_V20_MOVE_BACK_COMPLAINT_INTERPRETATION_AND_FIX_PLAN_2026-08-27.md",
    "audits/MOVE_BACK_TO_CURRENT_DIFFERENTIAL_AUDIT_2026-08-26.md",
}
EXPECTED_REFERENCE_FILES = {
    "README.md",
    "cleanroom_optical_optimization_evaluation_contract_v2.schema.json",
    "cleanroom_optical_optimizer_contract_v7.schema.json",
    "cleanroom_rb_step_profiles_calibration_v3.json",
    "vision_role_defaults.json",
}
EXPECTED_STANDARD_IMAGES = {"2.2.1.PNG", "6.2.1.PNG"}
EXPECTED_REFERENCE_IMAGES = {
    "1.1.1.PNG", "2.1.1.PNG", "2.2.1.PNG", "3.1.1.PNG", "4.1.1.PNG",
    "4.1.3.PNG", "4.1.4.PNG", "6.1.1.PNG", "6.2.1.PNG", "7.1.1.PNG",
    "8.1.1.PNG", "8.1.3.PNG", "8.1.4.PNG",
}
EXPECTED_LOG_FILES = {
    "README.md",
    "cleanroom_run_evidence/README.md",
    "manual_saved_position_images/README.md",
    "manual_saved_position_images/layout_placeholder.json",
}
OPTICAL_STAGES = ("Align_Z1", "Align_Y1", "Align_Z2", "Align_Y2")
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
    require(V21_ROOT.name == "migration_v21", f"unexpected package folder: {V21_ROOT}")
    root_files = {path.name for path in V21_ROOT.iterdir() if path.is_file()}
    runtime_files = {path.name for path in PYTHON_ENV.iterdir() if path.is_file()}
    tool_files = {path.name for path in TOOLS_DIR.iterdir() if path.is_file()}
    workflow_files = {path.name for path in WORKFLOW_DIR.glob("*.xseq")}
    manual_files = {path.name for path in MANUAL_DIR.glob("*.xseq")}
    reference_files = {path.name for path in (V21_ROOT / "reference_data").iterdir() if path.is_file()}
    doc_files = {
        path.relative_to(V21_ROOT / "docs").as_posix()
        for path in (V21_ROOT / "docs").rglob("*") if path.is_file()
    }
    require(root_files == EXPECTED_ROOT_FILES, f"root mismatch: {sorted(root_files ^ EXPECTED_ROOT_FILES)}")
    require(runtime_files == EXPECTED_RUNTIME_FILES, f"runtime mismatch: {sorted(runtime_files ^ EXPECTED_RUNTIME_FILES)}")
    require(tool_files == EXPECTED_TOOL_FILES, f"tool mismatch: {sorted(tool_files ^ EXPECTED_TOOL_FILES)}")
    require(workflow_files == EXPECTED_WORKFLOW_XSEQ, f"workflow XSEQ mismatch: {sorted(workflow_files ^ EXPECTED_WORKFLOW_XSEQ)}")
    require(manual_files == EXPECTED_MANUAL_XSEQ, f"manual XSEQ mismatch: {sorted(manual_files ^ EXPECTED_MANUAL_XSEQ)}")
    require(reference_files == EXPECTED_REFERENCE_FILES, f"reference mismatch: {sorted(reference_files ^ EXPECTED_REFERENCE_FILES)}")
    require(doc_files == EXPECTED_DOC_FILES, f"documentation mismatch: {sorted(doc_files ^ EXPECTED_DOC_FILES)}")
    standard = {path.name for path in (V21_ROOT / "data/standard_images/newhead").glob("*.PNG")}
    reference = {path.name for path in (V21_ROOT / "reference_data/newhead").glob("*.PNG")}
    require(standard == EXPECTED_STANDARD_IMAGES, "standard-image inventory changed")
    require(reference == EXPECTED_REFERENCE_IMAGES, "reference-image inventory changed")
    log_files = {
        path.relative_to(PYTHON_ENV / "log").as_posix()
        for path in (PYTHON_ENV / "log").rglob("*") if path.is_file()
    }
    require(log_files == EXPECTED_LOG_FILES, f"operational log dirt packaged: {sorted(log_files ^ EXPECTED_LOG_FILES)}")
    for excluded in ("inspection_output", "Processvar.ini", "Positioning_ManualPositionAdjustmentMain.vi"):
        require(not (V21_ROOT / excluded).exists(), f"transient/nondeployment file packaged: {excluded}")
    require(not (V21_ROOT / "reference_data/vision_lab_authority").exists(), "authority corpus was packaged")
    require(len(list((V21_ROOT / "provenance/v13_manual_saved_entry_positions").glob("*/metadata.json"))) == 4,
            "trusted pose provenance count changed")


def check_package_manifest() -> None:
    manifest = json.loads((V21_ROOT / "package_manifest.json").read_text(encoding="utf-8"))
    require(manifest.get("migration") == "v21", "package manifest is not V21")
    require(manifest.get("capture_contract_version") == 6, "capture contract changed")
    require(manifest.get("active_run_contract_version") == 3, "run contract changed")
    require(manifest.get("manual_save_contract_version") == 3, "manual-save contract changed")
    counts = manifest.get("expected_counts", {})
    require(counts.get("xseq") == 19 and counts.get("workflow_xseq") == 8 and counts.get("manual_xseq") == 11,
            "manifest XSEQ counts changed")
    require(counts.get("python_env_root_files") == 24 and counts.get("tool_files_including_validator") == 9,
            "manifest source counts changed")
    require(counts.get("documentation_files") == 3, "manifest documentation count changed")
    optimizer = manifest.get("optical_optimizer_contract", {})
    require(optimizer.get("schema_version") == 7, "optimizer schema changed")
    require(optimizer.get("strategy_implementation_version") == 2, "strategy version changed")
    require(optimizer.get("axis_order") == list(OPTICAL_STAGES), "optimizer axis order changed")
    require(optimizer.get("step_schedule_um") == [1.0, 0.5, 0.25], "optimizer schedule changed")
    require(optimizer.get("legacy_schema_versions_accepted") == [], "optimizer permits a legacy schema")
    evaluation = manifest.get("optical_evaluation_contract", {})
    require(evaluation.get("schema_version") == 2, "evaluation schema changed")
    require(evaluation.get("physical_separation_sign_commissioned") is False,
            "evaluation claims a physical separation sign")
    require(evaluation.get("legacy_schema_versions_accepted") == [], "evaluation permits a legacy schema")


def check_hash_manifest() -> None:
    manifest_path = V21_ROOT / "file_manifest_sha256.json"
    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    require(payload.get("algorithm") == "sha256", "file manifest must use sha256")
    expected = payload.get("files")
    require(isinstance(expected, dict), "file manifest has no files object")
    actual = {
        path.relative_to(V21_ROOT).as_posix()
        for path in V21_ROOT.rglob("*")
        if path.is_file() and path != manifest_path
        and "__pycache__" not in path.relative_to(V21_ROOT).parts
        and path.suffix.lower() != ".pyc"
    }
    require(set(expected) == actual, f"hash path mismatch: {sorted(set(expected) ^ actual)}")
    for relative, expected_hash in expected.items():
        require(sha256_path(V21_ROOT / relative) == expected_hash, f"SHA-256 mismatch: {relative}")


def parameter(statement: ET.Element, name: str) -> ET.Element:
    for value in statement.findall("./Parameters/Parameter"):
        if value.get("Name") == name:
            return value
    raise RuntimeError(f"statement {statement.get('Name')} has no parameter {name}")


def check_syntax_and_machine_contract() -> None:
    with tempfile.TemporaryDirectory(prefix="migration_v21_compile_") as temporary:
        for path in V21_ROOT.rglob("*.py"):
            py_compile.compile(str(path), cfile=str(Path(temporary) / f"{sha256_path(path)}.pyc"), doraise=True)
    for path in V21_ROOT.rglob("*.json"):
        json.loads(path.read_text(encoding="utf-8"))
    for path in [*WORKFLOW_DIR.glob("*.xseq"), *MANUAL_DIR.glob("*.xseq")]:
        root = ET.parse(path).getroot()
        source = path.read_text(encoding="utf-8")
        for forbidden in (
            "Python_310_ALIGNMENT_TEST",
            "Python_37_PYTHON_AUTOMATION_INTERPRETER",
            "#SM_PROCESS#\\Python",
            "Input JSON",
            "Result JSON",
        ):
            require(forbidden not in source, f"retired machine contract {forbidden!r} in {path.name}")
        for statement in root.iter("Statement"):
            if statement.get("Name") != "TMPython_ExecuteScript":
                continue
            require(parameter(statement, "Interpreter").get("StringValue") == "Python_310_PYTHON_AUTOMATION_INTERPRETER",
                    f"wrong TMPython interpreter in {path.name}")
            parameter(statement, "ParamIn")
            parameter(statement, "ParamOut")

    for path, schema, module, class_name in (
        (WORKFLOW_DIR / "SUB_CleanroomOpticalAlignment_Guarded.xseq", 7,
         "cleanroom_optical_alignment", "CleanroomOpticalAlignmentStep"),
        (MANUAL_DIR / "SUB_CleanroomOpticalOptimizationEvaluation_Guarded.xseq", 2,
         "cleanroom_optical_optimization_evaluation", "CleanroomOpticalOptimizationEvaluationStep"),
    ):
        root = ET.parse(path).getroot()
        statements = list(root.iter("Statement"))
        move_indices = [index for index, value in enumerate(statements) if value.get("Name") == "MoveStage"]
        stages = [parameter(statements[index], "Stage").get("StringValue") for index in move_indices]
        require(stages == list(OPTICAL_STAGES), f"optical stage literals/order changed in {path.name}: {stages}")
        for index in move_indices:
            require(index + 1 < len(statements) and statements[index + 1].get("Name") == "SEQ::SUB_SYS_AxisWaitFinishList",
                    f"MoveStage lacks immediate AxisWait in {path.name}")
        source = path.read_text(encoding="utf-8")
        require(f"&quot;schema_version&quot;:{schema}" in source, f"wrong schema handoff in {path.name}")
        require(f'StringValue="{module}"' in source and f'StringValue="{class_name}"' in source,
                f"wrong TMPython module/class in {path.name}")
        require("move_count" in source and "QueryStage" in source and "CAM_12" in source,
                f"optical move/readback/camera contract incomplete in {path.name}")

    manual_root = ET.parse(MANUAL_DIR / "SUB_CleanroomManualSavePosition_ReadOnly.xseq").getroot()
    manual_names = [value.get("Name", "") for value in manual_root.iter("Statement")]
    require(manual_names.count("GetAnalogOut") == 4, "manual-save analog readback count changed")
    require(manual_names.count("QueryStage") == 20, "manual-save pose bracket changed")
    require(manual_names.count("Grab") == 1, "manual-save grab count changed")
    require("MoveStage" not in manual_names and "SetAnalogOut" not in manual_names,
            "manual save introduced motion or lighting writes")


def import_package_modules() -> tuple[Any, Any, Any, Any, Any]:
    sys.path.insert(0, str(TOOLS_DIR))
    sys.path.insert(0, str(PYTHON_ENV))
    names = (
        "cleanroom_workflow",
        "cleanroom_manual_save",
        "cleanroom_optical_strategies",
        "cleanroom_optical_alignment",
        "cleanroom_optical_optimization_evaluation",
    )
    for name in names:
        sys.modules.pop(name, None)
    import cleanroom_workflow as workflow
    import cleanroom_manual_save as manual
    import cleanroom_optical_strategies as strategies
    import cleanroom_optical_alignment as optical
    import cleanroom_optical_optimization_evaluation as evaluation
    return workflow, manual, strategies, optical, evaluation


def expect_rejected(call: Any, value: Any, label: str) -> None:
    try:
        call(value)
    except (TypeError, ValueError):
        return
    raise RuntimeError(f"{label} was accepted")


def check_runtime_contracts() -> None:
    workflow, manual, strategies, optical, evaluation = import_package_modules()
    require(workflow.SCHEMA_VERSION == 3 and workflow.CAPTURE_CONTRACT_VERSION == 6,
            "workflow contract changed")
    require(workflow.ACTIVE_RUN_CONTRACT_VERSION == 3, "active-run contract changed")
    require("Migration V21" in workflow.DEFAULT_CLEANROOM_DATA["description"], "runtime data is not V21")
    require(manual.MANUAL_SAVE_CONTRACT_VERSION == 3, "manual-save contract changed")
    require(optical.SCHEMA_VERSION == 7 and optical.SCORE_DEFINITION_VERSION == 2,
            "optimizer schema/score contract changed")
    require(strategies.IMPLEMENTATION_VERSION == 2, "strategy version changed")
    require(tuple(strategies.STEP_SCHEDULE_UM) == (1.0, 0.5, 0.25), "step schedule changed")
    require(tuple(optical.OPTIMIZER_AXIS_ORDER) == OPTICAL_STAGES, "optimizer axis order changed")
    require(evaluation.SCHEMA_VERSION == 2 and evaluation.AXIS_ORDER == OPTICAL_STAGES,
            "evaluation schema/axis order changed")
    require([value["id"] for value in evaluation.MODE_SPECS] == [
        "z_common", "z_differential", "y_common", "y_differential"
    ], "evaluation mode order changed")
    require([tuple(value["vector"]) for value in evaluation.MODE_SPECS] == [
        (1.0, 0.0, 1.0, 0.0),
        (1.0, 0.0, -1.0, 0.0),
        (0.0, 1.0, 0.0, 1.0),
        (0.0, 1.0, 0.0, -1.0),
    ], "common/differential signs changed")
    for old in (1, 2, 3, 4, 5, 6, 7.5, "7"):
        expect_rejected(lambda value: optical.require_schema({"schema_version": value}), old,
                        f"legacy/malformed optimizer schema {old!r}")
    for old in (1, 2.5, "2"):
        expect_rejected(lambda value: evaluation.require_schema({"schema_version": value}), old,
                        f"legacy/malformed evaluation schema {old!r}")
    optimizer_schema = json.loads((V21_ROOT / "reference_data/cleanroom_optical_optimizer_contract_v7.schema.json").read_text(encoding="utf-8"))
    evaluation_schema = json.loads((V21_ROOT / "reference_data/cleanroom_optical_optimization_evaluation_contract_v2.schema.json").read_text(encoding="utf-8"))
    require(optimizer_schema["$defs"]["request"]["properties"]["schema_version"] == {"const": 7},
            "optimizer JSON schema is not current-only")
    require(evaluation_schema["$defs"]["request"]["properties"]["schema_version"] == {"const": 2},
            "evaluation JSON schema is not current-only")


def check_provenance() -> None:
    require(sha256_path(PROTOTYPES_PATH) == PROTOTYPES_SHA256,
            "deployed statement prototype snapshot changed")


def check_package_tools_and_regeneration() -> None:
    active = run_checked([sys.executable, "-B", str(TOOLS_DIR / "validate_active_cleanroom_changes.py")], cwd=V21_ROOT)
    require("validation passed" in active.stdout, "active validator produced no success result")
    preflight = run_checked([sys.executable, "-B", str(PYTHON_ENV / "cleanroom_preflight_check.py")], cwd=V21_ROOT)
    require("all expected cleanroom entry points are present" in preflight.stdout,
            "preflight did not validate V21 entry points")

    def comparable(relative: str, root: Path) -> object:
        path = root / relative
        if relative == "measurement_plan.json":
            payload = json.loads(path.read_text(encoding="utf-8"))
            payload.pop("generated_at_utc", None)
            return payload
        return path.read_bytes()

    before = {relative: comparable(relative, V21_ROOT) for relative in GENERATED_RELATIVE_PATHS}
    with tempfile.TemporaryDirectory(prefix="migration_v21_validate_") as temporary:
        isolated_root = Path(temporary) / "migration_v21"
        shutil.copytree(
            V21_ROOT,
            isolated_root,
            ignore=shutil.ignore_patterns(".venv", "__pycache__", ".pytest_cache", "*.pyc"),
        )
        run_checked([sys.executable, "-B", str(isolated_root / "tools/generate_cleanroom_yase.py")], cwd=isolated_root)
        run_checked([sys.executable, "-B", str(isolated_root / "python_env/cleanroom_preflight_check.py")], cwd=isolated_root)
        for relative, expected in before.items():
            require(comparable(relative, isolated_root) == expected,
                    f"isolated regeneration changed {relative}")


def main() -> int:
    checks = (
        ("file_layout", check_file_layout),
        ("package_manifest", check_package_manifest),
        ("file_hash_manifest", check_hash_manifest),
        ("syntax_and_machine_contract", check_syntax_and_machine_contract),
        ("runtime_contracts", check_runtime_contracts),
        ("provenance", check_provenance),
        ("package_tools_and_regeneration", check_package_tools_and_regeneration),
    )
    for name, check in checks:
        check()
        print(f"[ok] {name}")
    print("Migration V21 is self-contained and repository-audited for staged deployment.")
    print("Physical machine commissioning is still required.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
