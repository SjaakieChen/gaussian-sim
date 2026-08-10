"""Read-only cleanroom deployment preflight checks."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from html import unescape
import importlib.util
from pathlib import Path
import re
import sys
from typing import Any, Sequence
import xml.etree.ElementTree as ET


EXPECTED_WORKFLOW_FILES = {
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
# Manually-invoked utility sequences: autofocus, manual position save, and
# move-to-a-saved-standard-position -- kept apart from the automatic vision
# workflow entry points above (see SUB_cleanroom_manual).
EXPECTED_MANUAL_FILES = {
    "SUB_CleanroomManualSavePosition_ReadOnly.xseq",
    "SUB_CleanroomMoveToPosition_1.0.xseq",
    "SUB_CleanroomMoveToPosition_3.0.xseq",
    "SUB_CleanroomAutofocus_Guarded.xseq",
}

INTERPRETER = "Python_310_PYTHON_AUTOMATION_INTERPRETER"
FORBIDDEN_TERMS = (
    "@L_",
    "Python_37",
    "Python_310_ALIGNMENT_TEST",
    "Input JSON",
    "Result JSON",
    "#SM_PROCESS#",
    "SaveImageToSpreadsheetFile",
    "mirror_roi",
    "mirror region",
    "mirror_point_transform",
    "MaxSingleMoveUm",
    "max_step_um",
)
UNSAFE_TMPYTHON_STDOUT_PATTERN = re.compile(
    r"print\s*\(\s*pformat\s*\(\s*self\.input_params\s*\)\s*\)",
    flags=re.MULTILINE,
)


@dataclass(frozen=True)
class CheckResult:
    status: str
    name: str
    detail: str
    extra: dict[str, Any] | None = None


def ok(name: str, detail: str, extra: dict[str, Any] | None = None) -> CheckResult:
    return CheckResult("ok", name, detail, extra)


def warning(name: str, detail: str, extra: dict[str, Any] | None = None) -> CheckResult:
    return CheckResult("warning", name, detail, extra)


def fail(name: str, detail: str, extra: dict[str, Any] | None = None) -> CheckResult:
    return CheckResult("fail", name, detail, extra)


def default_yase_dir() -> Path:
    return Path(__file__).resolve().parents[1] / "SUB_cleanroom_vision_workflow"


def default_manual_dir() -> Path:
    return Path(__file__).resolve().parents[1] / "SUB_cleanroom_manual"


def check_yase_workflow(yase_dir: Path, expected: set[str], *, label: str) -> list[CheckResult]:
    results: list[CheckResult] = []
    if not yase_dir.is_dir():
        return [fail(f"yase_{label}_dir", f"YASE {label} folder does not exist: {yase_dir}")]

    found = {path.name for path in yase_dir.glob("*.xseq")}
    missing = sorted(expected - found)
    extra = sorted(found - expected)
    if missing:
        results.append(fail(f"yase_{label}_entry_points", "missing generated cleanroom entry points", {"missing": missing}))
    elif extra:
        results.append(warning(f"yase_{label}_entry_points", "unexpected extra XSEQ files present", {"extra": extra}))
    else:
        results.append(ok(f"yase_{label}_entry_points", "all expected cleanroom entry points are present"))

    for path in sorted(yase_dir.glob("*.xseq")):
        results.extend(check_one_xseq(path))
    return results


def check_one_xseq(path: Path) -> list[CheckResult]:
    results: list[CheckResult] = []
    text = path.read_text(encoding="utf-8")
    semantic_text = unescape(text)
    for term in FORBIDDEN_TERMS:
        if term in text:
            results.append(fail(f"{path.name}:forbidden:{term}", f"forbidden term appears in {path.name}"))

    try:
        root = ET.parse(path).getroot()
    except ET.ParseError as exc:
        return results + [fail(f"{path.name}:xml", f"XML parse failed: {exc}")]

    if path.name == "SUB_CleanroomStartRun_ReadOnly.xseq":
        if '"command":"begin_run"' not in semantic_text or 'Name="MoveStage"' in text:
            results.append(fail(f"{path.name}:run_start_contract", "Start Run must call begin_run and perform no motion"))
    elif path.name == "SUB_CleanroomManualSavePosition_ReadOnly.xseq":
        statement_names = [statement.attrib.get("Name") for statement in root.findall("Statement")]
        if "MoveStage" in statement_names or "SetAnalogOut" in statement_names:
            results.append(fail(f"{path.name}:read_only_contract", "manual saver must not move or change settings"))
        if statement_names.count("QueryStage") != 10 or statement_names.count("GetAnalogOut") != 4:
            results.append(fail(f"{path.name}:readback_contract", "manual saver must query all pose and setting values"))
        if "Grab" not in statement_names or "IMAQWriteFile" not in statement_names:
            results.append(fail(f"{path.name}:image_contract", "manual saver must grab and write one CAM_12 image"))
    elif path.name in {
        "SUB_CleanroomBall1Workflow_Guarded.xseq",
        "SUB_CleanroomBall2Workflow_Guarded.xseq",
        "SUB_CleanroomFinalPlacement_BothBalls_Guarded.xseq",
    }:
        guard_index = semantic_text.find('"command":"require_active_run"')
        move_index = semantic_text.find('Name="MoveStage"')
        if guard_index < 0 or (move_index >= 0 and guard_index > move_index):
            results.append(fail(f"{path.name}:active_run_order", "active-run guard must precede the first MoveStage"))
    if path.name.startswith("SUB_CleanroomBall") and "Workflow_Guarded" in path.name:
        if "cleanroom_run_evidence" not in text:
            results.append(fail(f"{path.name}:evidence_root", "accepted capture payloads do not name the run evidence root"))
    if path.name == "SUB_CleanroomFinalPlacement_BothBalls_Guarded.xseq":
        final_index = semantic_text.find('"command":"final_ball_to_laser"')
        complete_index = semantic_text.find('"command":"complete_run"')
        if final_index < 0 or complete_index < final_index:
            results.append(fail(f"{path.name}:complete_run_order", "complete_run must follow final diagnostics"))

    labels = [statement.attrib.get("Label", "") for statement in root.findall("Statement") if statement.attrib.get("Label", "")]
    duplicate_labels = sorted({label for label in labels if labels.count(label) > 1})
    if duplicate_labels:
        results.append(fail(f"{path.name}:labels", "duplicate labels", {"labels": duplicate_labels}))

    label_set = set(labels)
    for statement in root.findall("Statement"):
        if statement.attrib.get("Name") == "Goto":
            target = parameter_value(statement, "Label")
            if target not in label_set:
                results.append(fail(f"{path.name}:goto", f"Goto target is missing: {target}"))
        if statement.attrib.get("Name") == "TMPython_ExecuteScript":
            results.extend(check_tmpython_statement(path.name, statement))
        if statement.attrib.get("Name") == "IMAQWriteFile":
            file_name = parameter_value(statement, "FileName")
            if file_name != "python_vision_input.bmp":
                results.append(fail(f"{path.name}:imaq_write", f"IMAQWriteFile must use relative python_vision_input.bmp, found {file_name!r}"))
        for parameter in statement.findall("Parameter"):
            string_value = unescape(parameter.attrib.get("StringValue", ""))
            if '{"' in string_value and "D:\\" in string_value:
                results.append(fail(f"{path.name}:json_path", "JSON StringValue contains backslash Windows paths"))

    if not any(result.status == "fail" and result.name.startswith(path.name) for result in results):
        results.append(ok(f"{path.name}:xseq_contract", "XML, labels, JSON paths, TMPython, and image bridge checks passed"))
    return results


def parameter_value(statement: ET.Element, name: str) -> str:
    parameter = statement.find(f"Parameter[@Name='{name}']")
    if parameter is None:
        return ""
    return parameter.attrib.get("StringValue") or parameter.attrib.get("VariableName") or ""


def check_tmpython_statement(file_name: str, statement: ET.Element) -> list[CheckResult]:
    results: list[CheckResult] = []
    interpreter = parameter_value(statement, "Interpreter")
    if interpreter != INTERPRETER:
        results.append(fail(f"{file_name}:tmpython_interpreter", f"wrong interpreter: {interpreter!r}"))
    module = parameter_value(statement, "Module")
    if not module or module.endswith(".py") or "." in module:
        results.append(fail(f"{file_name}:tmpython_module", f"module must be a bare python_env filename, found {module!r}"))
    for parameter_name in ("ParamIn", "ParamOut"):
        parameter = statement.find(f"Parameter[@Name='{parameter_name}']")
        if parameter is None or parameter.attrib.get("ValueType") != "Variable" or not parameter.attrib.get("VariableName"):
            results.append(fail(f"{file_name}:tmpython_{parameter_name}", f"{parameter_name} must be connected to a variable"))
    return results


def check_tmpython_import(require_tmpython: bool) -> CheckResult:
    try:
        found = importlib.util.find_spec("tmpython.statement") is not None
    except ModuleNotFoundError:
        found = False
    if found:
        return ok("import:tmpython.statement", "TMPython vendor package is importable")
    detail = "TMPython vendor package is not importable; the machine venv must include testmaster-pyexec."
    return fail("import:tmpython.statement", detail) if require_tmpython else warning("import:tmpython.statement", detail)


def check_tmpython_stdout_safety() -> CheckResult:
    try:
        package_spec = importlib.util.find_spec("tmpython")
    except (ImportError, ModuleNotFoundError):
        package_spec = None
    roots = tuple(package_spec.submodule_search_locations or ()) if package_spec else ()
    if not roots:
        return warning("tmpython_stdout_safety", "TMPython source is unavailable, so stdout-pipe safety was not checked")

    matches: list[str] = []
    for root in roots:
        for source_path in Path(root).rglob("*.py"):
            try:
                source = source_path.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            if UNSAFE_TMPYTHON_STDOUT_PATTERN.search(source):
                matches.append(str(source_path))
    if matches:
        return fail(
            "tmpython_stdout_safety",
            f"unsafe vendor stdout print is present; run {sys.executable} patch_tmpython_stdout.py and restart TestMaster",
            {"matching_sources": matches},
        )
    return ok("tmpython_stdout_safety", "no unsafe TMPython input print found")


def check_yase_json_statement_registration(sequencer_ini_path: Path, *, required: bool) -> CheckResult:
    if not sequencer_ini_path.is_file():
        detail = f"Sequencer.ini was not found at {sequencer_ini_path}; JSON statement registration was not checked"
        return fail("yase_json_statement_registration", detail) if required else warning("yase_json_statement_registration", detail)
    text = sequencer_ini_path.read_text(encoding="utf-8", errors="ignore")
    normalized = text.replace("\\\\", "\\").lower()
    expected = "#sm_root#\\functions\\json\\json_statements"
    if expected not in normalized:
        detail = "global Sequencer.ini does not include #SM_ROOT#\\Functions\\JSON\\JSON_Statements"
        return fail("yase_json_statement_registration", detail) if required else warning("yase_json_statement_registration", detail)
    return ok("yase_json_statement_registration", "JSON_GetFieldValue statements are registered in Sequencer.ini")


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run read-only cleanroom deployment preflight checks.")
    parser.add_argument("--yase-workflow-dir", type=Path, default=default_yase_dir())
    parser.add_argument("--yase-manual-dir", type=Path, default=default_manual_dir())
    parser.add_argument("--require-tmpython", action="store_true")
    parser.add_argument("--sequencer-ini", type=Path, default=Path("D:/TestMasterData/config/Sequencer.ini"))
    parser.add_argument("--require-yase-json-statements", action="store_true")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    results = [
        *check_yase_workflow(args.yase_workflow_dir, EXPECTED_WORKFLOW_FILES, label="workflow"),
        *check_yase_workflow(args.yase_manual_dir, EXPECTED_MANUAL_FILES, label="manual"),
        check_tmpython_import(args.require_tmpython),
        check_tmpython_stdout_safety(),
        check_yase_json_statement_registration(
            args.sequencer_ini,
            required=args.require_yase_json_statements,
        ),
    ]
    for result in results:
        print(f"[{result.status}] {result.name}: {result.detail}")
        if result.extra:
            print(f"    {result.extra}")
    return 1 if any(result.status == "fail" for result in results) else 0


if __name__ == "__main__":
    raise SystemExit(main())
