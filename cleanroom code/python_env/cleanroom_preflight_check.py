"""Read-only cleanroom deployment preflight checks."""

from __future__ import annotations

import argparse
import ast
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

# Exact statement prototypes used by the active cleanroom package.  Vendor
# statements and parameters were checked against TestMaster Documentation
# 2020.1.10.  SEQ::SUB_SYS_AxisWaitFinishList is a site subsequence rather
# than a vendor statement; its one-parameter prototype is identical in every
# existing repository use and still requires machine-side availability.
STATEMENT_CONTRACTS: dict[str, tuple[str, tuple[tuple[str, str, str], ...]]] = {
    "****": ("XSEQFlowControl", (("Comment", "String", "Input"),)),
    "Delay": ("XSEQFlowControl", (("Wait time [ms]", "U32", "Input"),)),
    "DisplayExtdSelectionDialog": (
        "Standard",
        (
            ("Dialog text", "String", "Input"),
            ("LeftPos", "DBL", "Input"),
            ("TopPos", "DBL", "Input"),
            ("Window Title", "String", "Input"),
            ("Button 1 (OK) text", "String", "Input"),
            ("Button 2 (Skip) text", "String", "Input"),
        ),
    ),
    "DisplayStatus": ("Standard", (("Status text", "String", "Input"),)),
    "EndSeq": ("Standard", ()),
    "GetAnalogOut": (
        "IO",
        (
            ("Analog Line", "String", "Input"),
            ("Value", "DBL", "Output"),
            ("LastChangeTime", "DBL", "Output"),
        ),
    ),
    "GetNumVar": (
        "VariableIO",
        (
            ("from", "Enum Word", "Input"),
            ("Path", "String", "Input"),
            ("Section", "String", "Input"),
            ("Name", "String", "Input"),
            ("VarValueOut", "DBL", "Output"),
        ),
    ),
    "Goto": ("XSEQFlowControl", (("Label", "String", "Input"),)),
    "Grab": (
        "AdvancedIMAQ",
        (("Camera", "String", "Input"), ("Image Out", "String", "Output")),
    ),
    "IMAQWriteFile": (
        "AdvancedIMAQ",
        (
            ("Image In", "String", "Input"),
            ("FileName", "String", "Input"),
            ("FileType", "Enum Word", "Input"),
        ),
    ),
    "JSON_GetFieldValueBoolean": (
        "JSON",
        (
            ("JSONString in", "String", "Input"),
            ("Path", "String", "Input"),
            ("Value", "Boolean", "Output"),
            ("JSONString out", "String", "Output"),
        ),
    ),
    "JSON_GetFieldValueNumeric": (
        "JSON",
        (
            ("JSONString in", "String", "Input"),
            ("Path", "String", "Input"),
            ("Value", "DBL", "Output"),
            ("JSONString out", "String", "Output"),
        ),
    ),
    "JSON_GetFieldValueString": (
        "JSON",
        (
            ("JSONString in", "String", "Input"),
            ("Path", "String", "Input"),
            ("Value", "String", "Output"),
            ("JSONString out", "String", "Output"),
        ),
    ),
    "MoveStage": (
        "Stage",
        (
            ("Stage", "String", "Input"),
            ("Velocity [um/s]", "DBL", "Input"),
            ("Distance [um]", "DBL", "Input"),
            ("Sync", "Enum Word", "Input"),
            ("rel/abs", "Enum Word", "Input"),
        ),
    ),
    "QueryStage": (
        "Stage",
        (
            ("Stage", "String", "Input"),
            ("Query", "Enum Word", "Input"),
            ("Position [um]", "DBL", "Output"),
            ("Message", "String", "Output"),
        ),
    ),
    "ReturnNumParam": (
        "XSEQDefinition",
        (("Name", "String", "Input"), ("Value", "DBL", "Input")),
    ),
    "ReturnStrParam": (
        "XSEQDefinition",
        (("Name", "String", "Input"), ("Value", "String", "Input")),
    ),
    "SEQ::SUB_SYS_AxisWaitFinishList": (
        "system..",
        (("AxisList [CSV Format]", "String", "Input"),),
    ),
    "SetAnalogOut": (
        "IO",
        (
            ("Analog Line", "String", "Input"),
            ("Value", "DBL", "Input"),
            ("LastChangeTime", "DBL", "Output"),
        ),
    ),
    "SetStrNum": (
        "Standard",
        (
            ("String", "String", "Input"),
            ("Number", "DBL", "Input"),
            ("Precision", "I32", "Input"),
            ("String out", "String", "Output"),
        ),
    ),
    "SetString": (
        "Standard",
        (
            ("String 1", "String", "Input"),
            ("String 2", "String", "Input"),
            ("String out", "String", "Output"),
        ),
    ),
    "StageCheckAllFiducialed": ("Stage", (("Fiducialed?", "Boolean", "Output"),)),
    "TMPython_ExecuteScript": (
        "",
        (
            ("Interpreter", "String", "Input"),
            ("Module", "String", "Input"),
            ("Class", "String", "Input"),
            ("ParamIn", "String", "Input"),
            ("ParamOut", "String", "Output"),
        ),
    ),
    "WriteToFile": (
        "FileIO",
        (
            ("File Path", "String", "Input"),
            ("Mode", "Enum Word", "Input"),
            ("Data", "String", "Input"),
            ("success", "Boolean", "Output"),
        ),
    ),
    "ifnum": (
        "Standard",
        (("Num1", "DBL", "Input"), ("Comp", "Enum Word", "Input"), ("Num2", "DBL", "Input")),
    ),
    "ifstring": (
        "Standard",
        (
            ("String1", "String", "Input"),
            ("Comp", "Enum Word", "Input"),
            ("String2", "String", "Input"),
        ),
    ),
    "set": (
        "Standard",
        (("Value", "DBL", "Input"), ("Number out", "DBL", "Output")),
    ),
}
ALLOWED_STAGE_NAMES = {
    "Camera_X",
    "Camera_Y",
    "Camera_Z",
    "Align_X1",
    "Align_Y1",
    "Align_Z1",
    "Align_X2",
    "Align_Y2",
    "Align_Z2",
    "Zoom",
}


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

    statements = root.findall("Statement")
    labels = [statement.attrib.get("Label", "") for statement in statements if statement.attrib.get("Label", "")]
    duplicate_labels = sorted({label for label in labels if labels.count(label) > 1})
    if duplicate_labels:
        results.append(fail(f"{path.name}:labels", "duplicate labels", {"labels": duplicate_labels}))

    label_set = set(labels)
    for index, statement in enumerate(statements):
        results.extend(check_statement_contract(path.name, statement))
        if statement.attrib.get("Name") == "Goto":
            target = parameter_value(statement, "Label")
            if target not in label_set:
                results.append(fail(f"{path.name}:goto", f"Goto target is missing: {target}"))
        if statement.attrib.get("Name") == "TMPython_ExecuteScript":
            results.extend(check_tmpython_statement(path, statement))
        if statement.attrib.get("Name") == "IMAQWriteFile":
            file_name = parameter_value(statement, "FileName")
            if file_name != "python_vision_input.bmp":
                results.append(fail(f"{path.name}:imaq_write", f"IMAQWriteFile must use relative python_vision_input.bmp, found {file_name!r}"))
        if statement.attrib.get("Name") in {"MoveStage", "QueryStage"}:
            results.extend(check_stage_statement(path.name, statements, index))
        for parameter in statement.findall("Parameter"):
            string_value = unescape(parameter.attrib.get("StringValue", ""))
            if '{"' in string_value and "D:\\" in string_value:
                results.append(fail(f"{path.name}:json_path", "JSON StringValue contains backslash Windows paths"))

    results.extend(check_move_count_contract(path.name, statements))
    if not any(result.status == "fail" and result.name.startswith(path.name) for result in results):
        results.append(
            ok(
                f"{path.name}:xseq_contract",
                "XML, labels, exact statement prototypes, guarded stages, JSON paths, TMPython classes, and image bridge checks passed",
            )
        )
    return results


def parameter_value(statement: ET.Element, name: str) -> str:
    parameter = statement.find(f"Parameter[@Name='{name}']")
    if parameter is None:
        return ""
    return parameter.attrib.get("StringValue") or parameter.attrib.get("VariableName") or ""


def check_statement_contract(file_name: str, statement: ET.Element) -> list[CheckResult]:
    name = statement.attrib.get("Name", "")
    contract = STATEMENT_CONTRACTS.get(name)
    if contract is None:
        return [
            fail(
                f"{file_name}:statement:{name or '<empty>'}",
                "statement is not in the audited TestMaster/project allowlist",
            )
        ]
    expected_library, expected_parameters = contract
    actual_library = statement.attrib.get("Library", "")
    actual_parameters = tuple(
        (
            parameter.attrib.get("Name", ""),
            parameter.attrib.get("Type", ""),
            parameter.attrib.get("Direction", ""),
        )
        for parameter in statement.findall("Parameter")
    )
    results: list[CheckResult] = []
    if actual_library != expected_library:
        results.append(
            fail(
                f"{file_name}:statement_library:{name}",
                f"expected library {expected_library!r}, found {actual_library!r}",
            )
        )
    if actual_parameters != expected_parameters:
        results.append(
            fail(
                f"{file_name}:statement_parameters:{name}",
                "statement parameter names/types/directions do not match the audited prototype",
                {"expected": expected_parameters, "actual": actual_parameters},
            )
        )
    return results


def check_stage_statement(
    file_name: str,
    statements: list[ET.Element],
    index: int,
) -> list[CheckResult]:
    statement = statements[index]
    stage_parameter = statement.find("Parameter[@Name='Stage']")
    if stage_parameter is None:
        return [fail(f"{file_name}:stage_parameter", "stage statement has no Stage parameter")]
    value_type = stage_parameter.attrib.get("ValueType")
    if value_type == "Constant":
        stage = stage_parameter.attrib.get("StringValue", "")
        if stage not in ALLOWED_STAGE_NAMES:
            return [fail(f"{file_name}:stage_allowlist", f"unapproved constant stage {stage!r}")]
        distance_parameter = statement.find("Parameter[@Name='Distance [um]']")
        distance_variable = (
            distance_parameter.attrib.get("VariableName", "")
            if distance_parameter is not None and distance_parameter.attrib.get("ValueType") == "Variable"
            else ""
        )
        if distance_variable.startswith("d_CameraCenter"):
            if index < 3:
                return [fail(f"{file_name}:camera_center_confirmation", "returned camera target has no confirmation guard")]
            dialog, abort_goto, approval_label = statements[index - 3:index]
            if (
                dialog.attrib.get("Name") != "DisplayExtdSelectionDialog"
                or abort_goto.attrib.get("Name") != "Goto"
                or parameter_value(abort_goto, "Label") != "L_Error_UserAbort"
                or approval_label.attrib.get("Name") != "****"
                or not approval_label.attrib.get("Label", "").endswith("OperatorApproved")
            ):
                return [
                    fail(
                        f"{file_name}:camera_center_confirmation",
                        "returned camera target must be operator-confirmed and fail closed before MoveStage",
                    )
                ]
        return []
    if statement.attrib.get("Name") != "MoveStage" or value_type != "Variable":
        return [fail(f"{file_name}:stage_value_type", "only guarded MoveStage may use a variable Stage")]

    stage_var = stage_parameter.attrib.get("VariableName", "")
    if index < 3:
        return [fail(f"{file_name}:move_guard", "variable-stage MoveStage has no confirmation guard")]
    dialog, abort_goto, approval_label = statements[index - 3:index]
    results: list[CheckResult] = []
    if dialog.attrib.get("Name") != "DisplayExtdSelectionDialog":
        results.append(fail(f"{file_name}:move_confirmation", "variable-stage move lacks an immediately preceding confirmation dialog"))
        return results
    if abort_goto.attrib.get("Name") != "Goto" or parameter_value(abort_goto, "Label") != "L_Error_UserAbort":
        results.append(fail(f"{file_name}:move_confirmation_abort", "confirmation must fail closed to L_Error_UserAbort"))
    if approval_label.attrib.get("Name") != "****" or not approval_label.attrib.get("Label", "").endswith("OperatorApproved"):
        results.append(fail(f"{file_name}:move_confirmation_flow", "Move button must skip only the abort Goto before an approval label"))
    if parameter_value(dialog, "Dialog text") == "" or dialog.find("Parameter[@Name='Dialog text']").attrib.get("ValueType") != "Variable":
        results.append(fail(f"{file_name}:move_confirmation_text", "confirmation text must come from the reviewed Python response"))
    if parameter_value(dialog, "Button 1 (OK) text") != "Abort" or parameter_value(dialog, "Button 2 (Skip) text") != "Move":
        results.append(fail(f"{file_name}:move_confirmation_buttons", "confirmation buttons must preserve Abort=OK and Move=Skip fail-closed flow"))

    stage_label = dialog.attrib.get("Label", "")
    if any(marker in stage_label for marker in ("entry_ball_1", "2_1_to_2_2", "2_2_to_2_3", "ball_1_final")):
        expected_stages = {"Align_X1", "Align_Y1", "Align_Z1"}
    elif any(marker in stage_label for marker in ("entry_ball_2", "4_1_to_4_2", "4_2_to_4_3", "ball_2_final")):
        expected_stages = {"Align_X2", "Align_Y2", "Align_Z2"}
    else:
        expected_stages = set()
    comparison_stages = {
        parameter_value(candidate, "String2")
        for candidate in statements[max(0, index - 12):index - 3]
        if candidate.attrib.get("Name") == "ifstring"
        and parameter_value(candidate, "String1") == stage_var
        and parameter_value(candidate, "Comp") == "="
    }
    if not expected_stages or comparison_stages != expected_stages:
        results.append(
            fail(
                f"{file_name}:returned_stage_allowlist",
                "variable-stage move is not independently restricted to the expected active tower",
                {"expected": sorted(expected_stages), "actual": sorted(comparison_stages)},
            )
        )
    return results


def check_move_count_contract(file_name: str, statements: list[ET.Element]) -> list[CheckResult]:
    results: list[CheckResult] = []
    for index, statement in enumerate(statements):
        if statement.attrib.get("Name") != "JSON_GetFieldValueNumeric" or parameter_value(statement, "Path") != "move_count":
            continue
        value_variable = parameter_value(statement, "Value")
        if value_variable == "d_CameraCenterMoveCount":
            camera_gates = {
                parameter_value(candidate, "Num2")
                for candidate in statements[index + 1:index + 6]
                if candidate.attrib.get("Name") == "ifnum"
                and parameter_value(candidate, "Num1") == value_variable
                and parameter_value(candidate, "Comp") == "="
            }
            if "2.0" not in camera_gates:
                results.append(
                    fail(
                        f"{file_name}:camera_center_move_count_contract",
                        "camera_center_move_requested must be gated to exactly two moves",
                    )
                )
            continue
        if value_variable != "d_MoveCount":
            results.append(fail(f"{file_name}:move_count_variable", f"unreviewed move_count output variable {value_variable!r}"))
            continue
        gated_counts = {
            parameter_value(candidate, "Num2")
            for candidate in statements[index + 1:index + 24]
            if candidate.attrib.get("Name") == "ifnum"
            and parameter_value(candidate, "Num1") == "d_MoveCount"
            and parameter_value(candidate, "Comp") == "="
        }
        expected_counts = {"0.0", "1.0", "4.0"}
        if not expected_counts.issubset(gated_counts):
            results.append(
                fail(
                    f"{file_name}:move_count_contract",
                    "transition_complete, move_requested, and entry_move_requested are not gated to 0, 1, and 4 moves",
                    {"found": sorted(gated_counts)},
                )
            )
    return results


def check_tmpython_statement(path: Path, statement: ET.Element) -> list[CheckResult]:
    results: list[CheckResult] = []
    file_name = path.name
    interpreter = parameter_value(statement, "Interpreter")
    if interpreter != INTERPRETER:
        results.append(fail(f"{file_name}:tmpython_interpreter", f"wrong interpreter: {interpreter!r}"))
    module = parameter_value(statement, "Module")
    if not module or module.endswith(".py") or "." in module:
        results.append(fail(f"{file_name}:tmpython_module", f"module must be a bare python_env filename, found {module!r}"))
    else:
        module_path = path.parent.parent / "python_env" / f"{module}.py"
        if not module_path.is_file():
            results.append(fail(f"{file_name}:tmpython_module_exists", f"TMPython module does not exist: {module_path.name}"))
        else:
            try:
                tree = ast.parse(module_path.read_text(encoding="utf-8-sig"), filename=str(module_path))
            except (OSError, SyntaxError) as exc:
                results.append(fail(f"{file_name}:tmpython_module_parse", f"cannot parse {module_path.name}: {exc}"))
            else:
                class_name = parameter_value(statement, "Class")
                class_names = {node.name for node in ast.walk(tree) if isinstance(node, ast.ClassDef)}
                if class_name not in class_names:
                    results.append(
                        fail(
                            f"{file_name}:tmpython_class_exists",
                            f"TMPython class {class_name!r} does not exist in {module_path.name}",
                        )
                    )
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
