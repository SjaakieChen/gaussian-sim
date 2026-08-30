"""Generate the fixed, workflow-independent universal YASE kernel."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from html import escape
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "SUB_UniversalPythonHost.xseq"
INTERPRETER = "Python_310_PYTHON_AUTOMATION_INTERPRETER"
MODULE = "universal_yase_host"
HOST_CLASS = "UniversalYaseHost"
ACTION_CLASS = "UniversalYasePythonAction"
JOB_PATH = "D:/TestMasterData/Process/Python_Automation/python_env/universal_job.json"
PROTOCOL = "universal-yase/1.0"


def xml(value: Any) -> str:
    return escape(str(value), quote=True)


def param(name: str, type_: str, direction: str, *, string: str | None = None, numeric: str | None = None, variable: str | None = None) -> str:
    attrs = [f'Name="{xml(name)}"', 'Description=""', f'Type="{xml(type_)}"', f'Direction="{xml(direction)}"']
    if variable is None:
        attrs.extend(['ValueType="Constant"', f'NumericValue="{xml(numeric or "0.0")}"', f'StringValue="{xml(string or "")}"'])
    else:
        attrs.extend(['ValueType="Variable"', f'VariableName="{xml(variable)}"'])
    return f"<Parameter {' '.join(attrs)} />"


def statement(name: str, library: str, *, label: str = "", params: list[str] | None = None) -> str:
    inner = "\n".join(f"      {item}" for item in (params or []))
    if inner:
        return f'   <Statement Label="{xml(label)}" Editable="FALSE" Name="{xml(name)}" Library="{xml(library)}">\n{inner}\n   </Statement>'
    return f'   <Statement Label="{xml(label)}" Editable="FALSE" Name="{xml(name)}" Library="{xml(library)}">\n   </Statement>'


def label(name: str) -> str:
    return statement("****", "XSEQFlowControl", label=name, params=[param("Comment", "String", "Input", string="")])


def goto(name: str) -> str:
    return statement("Goto", "XSEQFlowControl", params=[param("Label", "String", "Input", string=name)])


def ifstring(variable: str, comp: str, value: str) -> str:
    return statement("ifstring", "Standard", params=[
        param("String1", "String", "Input", variable=variable),
        param("Comp", "Enum Word", "Input", string=comp),
        param("String2", "String", "Input", string=value),
    ])


def ifnum(variable: str, comp: str, value: str) -> str:
    return statement("ifnum", "Standard", params=[
        param("Num1", "DBL", "Input", variable=variable),
        param("Comp", "Enum Word", "Input", string=comp),
        param("Num2", "DBL", "Input", string=value, numeric=value),
    ])


def set_string_const(value: str, output: str, *, label_name: str = "") -> str:
    return statement("SetString", "Standard", label=label_name, params=[
        param("String 1", "String", "Input", string=value),
        param("String 2", "String", "Input", string=""),
        param("String out", "String", "Output", variable=output),
    ])


def concat(first: str, *, second_text: str | None = None, second_var: str | None = None, output: str) -> str:
    return statement("SetString", "Standard", params=[
        param("String 1", "String", "Input", variable=first),
        param("String 2", "String", "Input", variable=second_var) if second_var else param("String 2", "String", "Input", string=second_text or ""),
        param("String out", "String", "Output", variable=output),
    ])


def concat_num(first: str, number: str, output: str) -> str:
    return statement("SetStrNum", "Standard", params=[
        param("String", "String", "Input", variable=first),
        param("Number", "DBL", "Input", variable=number),
        param("Precision", "I32", "Input", string="9", numeric="9"),
        param("String out", "String", "Output", variable=output),
    ])


def json_get(kind: str, path: str, output: str, *, source: str = "s_PythonResultJson") -> str:
    type_name = {"String": "String", "Numeric": "DBL", "Boolean": "Boolean"}[kind]
    return statement(f"JSON_GetFieldValue{kind}", "JSON", params=[
        param("JSONString in", "String", "Input", variable=source),
        param("Path", "String", "Input", string=path),
        param("Value", type_name, "Output", variable=output),
        param("JSONString out", "String", "Output", variable="s_JsonParsed"),
    ])


def tmpython(class_name: str, input_var: str = "s_PythonInputJson", output_var: str = "s_PythonResultJson") -> str:
    return statement("TMPython_ExecuteScript", "", params=[
        param("Interpreter", "String", "Input", string=INTERPRETER),
        param("Module", "String", "Input", string=MODULE),
        param("Class", "String", "Input", string=class_name),
        param("ParamIn", "String", "Input", variable=input_var),
        param("ParamOut", "String", "Output", variable=output_var),
    ])


def wrap_completion_object(completion_var: str) -> list[str]:
    prefix = f'{{"protocol_version":"{PROTOCOL}","job_path":"{JOB_PATH}","completion":'
    return [
        set_string_const(prefix, "s_JsonA"),
        concat("s_JsonA", second_var=completion_var, output="s_JsonB"),
        concat("s_JsonB", second_text="}", output="s_PythonInputJson"),
        goto("L_CallPython"),
    ]


def numeric_completion(field: str, number_var: str) -> list[str]:
    prefix = f'{{"protocol_version":"{PROTOCOL}","job_path":"{JOB_PATH}","completion":{{"command_id":"'
    return [
        set_string_const(prefix, "s_JsonA"),
        concat("s_JsonA", second_var="s_CommandId", output="s_JsonB"),
        concat("s_JsonB", second_text=f'","ok":true,"result":{{"{field}":', output="s_JsonC"),
        concat_num("s_JsonC", number_var, "s_JsonD"),
        concat("s_JsonD", second_text='},"error":""}}}', output="s_PythonInputJson"),
        goto("L_CallPython"),
    ]


def empty_completion() -> list[str]:
    prefix = f'{{"protocol_version":"{PROTOCOL}","job_path":"{JOB_PATH}","completion":{{"command_id":"'
    return [
        set_string_const(prefix, "s_JsonA"),
        concat("s_JsonA", second_var="s_CommandId", output="s_JsonB"),
        concat("s_JsonB", second_text='","ok":true,"result":{},"error":""}}}', output="s_PythonInputJson"),
        goto("L_CallPython"),
    ]


def build() -> str:
    statements: list[str] = [
        label("L_Start"),
        set_string_const("Universal Python host: fixed machine kernel", "s_Status"),
        statement("DisplayStatus", "Standard", params=[param("Status text", "String", "Input", variable="s_Status")]),
        statement("StageCheckAllFiducialed", "Stage", params=[param("Fiducialed?", "Boolean", "Output", variable="b_StagesFiducialed")]),
        ifnum("b_StagesFiducialed", "=", "0.0"),
        goto("L_ErrorFiducial"),
        set_string_const(f'{{"protocol_version":"{PROTOCOL}","job_path":"{JOB_PATH}","completion":null}}', "s_PythonInputJson"),
        label("L_CallPython"),
        tmpython(HOST_CLASS),
        statement("DisplayStatus", "Standard", params=[param("Status text", "String", "Input", variable="s_PythonResultJson")]),
        json_get("String", "status", "s_HostStatus"),
        ifstring("s_HostStatus", "=", "command"), goto("L_Dispatch"),
        ifstring("s_HostStatus", "=", "done"), goto("L_Done"),
        ifstring("s_HostStatus", "=", "aborted"), goto("L_Aborted"),
        goto("L_ErrorPython"),
        label("L_Dispatch"),
        json_get("String", "command.command_id", "s_CommandId"),
        json_get("String", "command.kind", "s_Action"),
    ]
    for action, branch in (
        ("read_stage", "L_ReadStage"), ("move_stage", "L_MoveStage"),
        ("read_analog", "L_ReadAnalog"), ("write_analog", "L_WriteAnalog"),
        ("wait", "L_Wait"), ("grab", "L_Grab"), ("display", "L_Display"),
        ("review", "L_Review"), ("done", "L_TerminalAction"), ("abort", "L_TerminalAction"),
    ):
        statements.extend([ifstring("s_Action", "=", action), goto(branch)])
    statements.append(goto("L_ErrorUnsupported"))

    statements.extend([
        label("L_ReadStage"),
        json_get("String", "command.args.stage", "s_ActionStage"),
        statement("QueryStage", "Stage", params=[
            param("Stage", "String", "Input", variable="s_ActionStage"),
            param("Query", "Enum Word", "Input", string="Absolute"),
            param("Position [um]", "DBL", "Output", variable="d_ActionPositionUm"),
            param("Message", "String", "Output", variable="s_QueryStageMessage"),
        ]),
        *numeric_completion("position_um", "d_ActionPositionUm"),
        label("L_MoveStage"),
        json_get("String", "command.args.stage", "s_ActionStage"),
        json_get("Numeric", "command.args.distance_um", "d_ActionDistanceUm"),
        json_get("Numeric", "command.args.velocity_um_s", "d_ActionVelocityUmS"),
        json_get("String", "command.args.mode", "s_ActionMoveMode"),
        statement("MoveStage", "Stage", params=[
            param("Stage", "String", "Input", variable="s_ActionStage"),
            param("Velocity [um/s]", "DBL", "Input", variable="d_ActionVelocityUmS"),
            param("Distance [um]", "DBL", "Input", variable="d_ActionDistanceUm"),
            param("Sync", "Enum Word", "Input", string="No sync"),
            param("rel/abs", "Enum Word", "Input", variable="s_ActionMoveMode"),
        ]),
        statement("SEQ::SUB_SYS_AxisWaitFinishList", "system..", params=[param("AxisList [CSV Format]", "String", "Input", variable="s_ActionStage")]),
        ifnum("Timeout", "=", "1.0"), goto("L_ErrorTimeout"),
        statement("QueryStage", "Stage", params=[
            param("Stage", "String", "Input", variable="s_ActionStage"),
            param("Query", "Enum Word", "Input", string="Absolute"),
            param("Position [um]", "DBL", "Output", variable="d_ActionPositionUm"),
            param("Message", "String", "Output", variable="s_QueryStageMessage"),
        ]),
        *numeric_completion("position_um", "d_ActionPositionUm"),
        label("L_ReadAnalog"),
        json_get("String", "command.args.line", "s_ActionAnalogLine"),
        statement("GetAnalogOut", "IO", params=[
            param("Analog Line", "String", "Input", variable="s_ActionAnalogLine"),
            param("Value", "DBL", "Output", variable="d_ActionAnalogValue"),
            param("LastChangeTime", "DBL", "Output", variable="d_ActionLastChangeTime"),
        ]),
        *numeric_completion("value", "d_ActionAnalogValue"),
        label("L_WriteAnalog"),
        json_get("String", "command.args.line", "s_ActionAnalogLine"),
        json_get("Numeric", "command.args.value", "d_ActionAnalogValue"),
        statement("SetAnalogOut", "IO", params=[
            param("Analog Line", "String", "Input", variable="s_ActionAnalogLine"),
            param("Value", "DBL", "Input", variable="d_ActionAnalogValue"),
            param("LastChangeTime", "DBL", "Output", variable="d_ActionLastChangeTime"),
        ]),
        statement("GetAnalogOut", "IO", params=[
            param("Analog Line", "String", "Input", variable="s_ActionAnalogLine"),
            param("Value", "DBL", "Output", variable="d_ActionAnalogValue"),
            param("LastChangeTime", "DBL", "Output", variable="d_ActionLastChangeTime"),
        ]),
        *numeric_completion("value", "d_ActionAnalogValue"),
        label("L_Wait"),
        json_get("Numeric", "command.args.milliseconds", "d_ActionMilliseconds"),
        statement("Delay", "XSEQFlowControl", params=[param("Wait time [ms]", "U32", "Input", variable="d_ActionMilliseconds")]),
        *numeric_completion("milliseconds", "d_ActionMilliseconds"),
        label("L_Grab"),
        json_get("String", "command.args.camera", "s_ActionCamera"),
        json_get("String", "command.args.filename", "s_ActionFilename"),
        statement("Grab", "AdvancedIMAQ", params=[
            param("Camera", "String", "Input", variable="s_ActionCamera"),
            param("Image Out", "String", "Output", variable="r_Image_Ref"),
        ]),
        statement("IMAQWriteFile", "AdvancedIMAQ", params=[
            param("Image In", "String", "Input", variable="r_Image_Ref"),
            param("FileName", "String", "Input", variable="s_ActionFilename"),
            param("FileType", "Enum Word", "Input", string="BMP"),
        ]),
        *empty_completion(),
        label("L_Display"),
        json_get("String", "command.args.text", "s_Status"),
        statement("DisplayStatus", "Standard", params=[param("Status text", "String", "Input", variable="s_Status")]),
        *empty_completion(),
        label("L_Review"),
        # Pass the already-valid host envelope to the Python-only review runner.
        tmpython(ACTION_CLASS, input_var="s_PythonResultJson", output_var="s_PythonActionResultJson"),
        *wrap_completion_object("s_PythonActionResultJson"),
        label("L_TerminalAction"),
        *empty_completion(),
        label("L_Done"),
        set_string_const("Universal Python workflow complete.", "s_Status"),
        statement("DisplayStatus", "Standard", params=[param("Status text", "String", "Input", variable="s_Status")]),
        goto("L_End"),
        label("L_Aborted"),
        set_string_const("Universal Python workflow aborted by program.", "s_ErrorMessage"),
        goto("L_End"),
        label("L_ErrorFiducial"),
        set_string_const("Universal kernel: stages are not fiducialed.", "s_ErrorMessage"),
        goto("L_End"),
        label("L_ErrorTimeout"),
        set_string_const("Universal kernel: stage wait timed out.", "s_ErrorMessage"),
        goto("L_End"),
        label("L_ErrorUnsupported"),
        set_string_const("Universal kernel: Python requested an unsupported primitive.", "s_ErrorMessage"),
        goto("L_End"),
        label("L_ErrorPython"),
        json_get("String", "error", "s_ErrorMessage"),
        label("L_End"),
        statement("DisplayStatus", "Standard", params=[param("Status text", "String", "Input", variable="s_ErrorMessage")]),
        statement("EndSeq", "Standard"),
    ])
    comments = [
        "   <Comment>SUB_UniversalPythonHost</Comment>",
        "   <Comment>Fixed workflow-independent machine kernel. Python owns program flow; this XSEQ only dispatches versioned primitives.</Comment>",
        "   <Comment>Changing Python programs or job JSON does not require editing this sequence.</Comment>",
    ]
    history = """   <SequenceProperties>\n   </SequenceProperties>\n   <SequenceTags>\n      <Tag>universal_python_kernel</Tag>\n   </SequenceTags>\n   <History>\n      <Sequence-Description>Universal YASE primitive dispatcher</Sequence-Description>\n      <Entry>Generated from universal_yase_vm/tools/generate_universal_xseq.py</Entry>\n   </History>"""
    return '<?xml version="1.0" encoding="ISO-8859-1"?>\n<Sequence>\n' + "\n".join(comments + statements + [history]) + "\n</Sequence>\n"


def validate(text: str) -> None:
    root = ET.fromstring(text)
    labels = [node.attrib["Label"] for node in root.findall("Statement") if node.attrib.get("Label")]
    if len(labels) != len(set(labels)):
        raise ValueError("duplicate XSEQ labels")
    names = [node.attrib.get("Name") for node in root.findall("Statement")]
    required = {"TMPython_ExecuteScript", "QueryStage", "MoveStage", "Grab", "IMAQWriteFile", "GetAnalogOut", "SetAnalogOut", "Delay", "EndSeq"}
    missing = required - set(names)
    if missing:
        raise ValueError(f"missing universal primitives: {sorted(missing)}")
    forbidden = {"Python_310_ALIGNMENT_TEST", "Python_37_PYTHON_AUTOMATION_INTERPRETER", "#SM_PROCESS#\\Python", "Input JSON", "Result JSON"}
    for value in forbidden:
        if value in text:
            raise ValueError(f"forbidden machine term {value!r}")


def main() -> None:
    text = build()
    validate(text)
    OUTPUT.write_text(text, encoding="iso-8859-1")
    print(OUTPUT)


if __name__ == "__main__":
    main()
