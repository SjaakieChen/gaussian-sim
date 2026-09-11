"""Generate the working standard-cleanroom universal YASE wrappers.

This generator and its adjacent kernel configuration are self-contained. Registered entry points have one fixed
machine kernel; the sole executable difference is the literal ``entry_id`` in
the first request.  Python owns workflow selection and returns one command at a
time.  YASE owns every TestMaster hardware statement.

Protocol schema 1
-----------------

Host response::

    {
      "schema_version": 1,
      "status": "command" | "done" | "cancelled" | "error",
      "session_id": "safe-token",
      "turn": 0,
      "action_id": "safe-token",
      "ui": {"text": ""},
      "command": {"kind": "...", "payload": {...}},
      "summary": {"message": "structured terminal text"},
      "summary_text": "terminal text",
      "error_type": 41,
      "error_message": "terminal error text"
    }

The ``ui.text`` field is required (it may be empty) so status updates can ride
on another command without another TMPython round trip.  Session/action IDs are
restricted by the host to ``[A-Za-z0-9_.:-]+`` because YASE concatenates them
into the next JSON request.

Observation request::

    {
      "schema_version": 1,
      "entry_id": "fixed-wrapper-entry-id",
      "observation": {
        "session_id": "safe-token",
        "turn": 0,
        "action_id": "safe-token",
        "outcome": "succeeded" | "failed_after_effect",
        "result": {...},
        "error": ""
      }
    }

Closed command payloads
-----------------------

``snapshot_pose``
    ``profile=fiducial_status``;
    ``profile=kernel_numeric,variable=<captured kernel velocity preset>``;
    ``profile=single_stage|single_stage_offset|axis_fiducial_status,stage=<literal axis>``;
    or ``profile=stage_list,stages=all_10|optical_4|all_axes``.
``snapshot_settings``
    Empty payload. Reads exposure and all three illumination outputs, including
    their last-change times.
``move_stage``
    ``stage``, finite ``target_um``, positive ``velocity_um_s``,
    ``wait_timeout_ms``, and ``mode=Absolute|Relative``. Stage, mode, wait axis,
    and readback stage are selected by literal branches. The velocity is the
    kernel-owned captured preset (or an explicit program speed) and retained in the durable action. The system axis-wait
    subsequence owns the physical timeout; ``wait_timeout_ms`` is retained in
    the receipt as explicit timing provenance. The kernel never executes a
    Python-provided identifier.
``set_optics``
    Four required boolean selectors (``set_exposure``, ``set_illu_coax``,
    ``set_illu_1``, ``set_illu_2``), four numeric values (``exposure``,
    ``illu_coax``, ``illu_1``, ``illu_2``), and ``settle_ms``. Every written
    line is literal; the bundled delay runs after the writes and all four lines
    are then read back.
``capture_frame``
    Always grabs CAM_12 once and writes the same frame to the verified relative
    BMP filename ``python_vision_input.bmp``.  Plain captures use
    ``bracket_pose=false``, ``pose_stages=none``, and ``setting_lines=none``.
    The two closed composite profiles use ``bracket_pose=true``,
    ``pose_stages=all_10|optical_4``, and ``setting_lines=fixed_4``.  A
    composite preserves the legacy order: four setting readbacks before the
    grab/write, then the selected literal pose readbacks after it.  No new
    pose-before query and no multi-frame burst are introduced.
``delay``
    ``milliseconds`` (non-negative U32 supplied by the validated host).
``message``
    ``text`` for non-modal DisplayStatus.
``choice``
    ``text``, ``title``, ``option_1``, and ``option_2``. Returns
    ``selected_index`` 1 or 2 using the installed two-button skip semantics.

No file produced here is machine commissioned.  Read MACHINE_CONFIGURATION.md
and COMMON_MISTAKES.md and perform supervised commissioning before machine use.
"""

from __future__ import annotations

import argparse
import json

import os
import sys
import tempfile
import xml.etree.ElementTree as ET
from collections.abc import Iterable, Sequence
from copy import deepcopy
from decimal import Decimal
from functools import lru_cache
from html import escape
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW_DIR = ROOT / "SUB_cleanroom_vision_workflow"
MANUAL_DIR = ROOT / "SUB_cleanroom_manual"

INTERPRETER = "Python_310_PYTHON_AUTOMATION_INTERPRETER"
MODULE = "standard_cleanroom_host"
HOST_CLASS = "StandardCleanroomHost"
SCHEMA_VERSION = 1
IMAGE_FILENAME = "python_vision_input.bmp"
IMAGE_PATH = "D:/TestMasterData/data/Python_Automation/python_vision_input.bmp"

if str(ROOT / "python_env") not in sys.path:
    sys.path.insert(0, str(ROOT / "python_env"))
from standard_cleanroom_kernel_config import (
    STAGE_ALLOWLIST as STAGES, OPTICAL_STAGES, STAGE_LIST_PROFILES,
    STAGE_RESULT_FIELDS, KERNEL_NUMERIC_VALUES, KERNEL_NUMERIC_NAMES,
)
ANALOG_LINES = ("cam_12_ExpTime", "Illu_Coax", "Illu_1", "Illu_2")

# Public contract used by the host and the focused conformance test.
ACTION_CONTRACT: dict[str, tuple[str, ...]] = {
    "snapshot_pose": ("profile", "variable", "stage", "stages"),
    "snapshot_settings": (),
    "move_stage": (
        "stage",
        "target_um",
        "mode",
        "velocity_um_s",
        "wait_timeout_ms",
    ),
    "set_optics": (
        "set_exposure",
        "exposure",
        "set_illu_coax",
        "illu_coax",
        "set_illu_1",
        "illu_1",
        "set_illu_2",
        "illu_2",
        "settle_ms",
    ),
    "capture_frame": (
        "camera",
        "filename",
        "capture_id",
        "bracket_pose",
        "pose_stages",
        "setting_lines",
    ),
    "delay": ("milliseconds",),
    "message": ("text",),
    "choice": ("text", "title", "option_1", "option_2"),
}

WORKFLOW_ENTRY_FILES = (
    "SUB_CleanroomCalibrateBall1_At_1.1_ReadOnly.xseq",
    "SUB_CleanroomCalibrateBall2_At_5.1_ReadOnly.xseq",
    "SUB_CleanroomCombinedWorkflow_Guarded.xseq",
    "SUB_CleanroomOpticalAlignment_Guarded.xseq",
)
MANUAL_ENTRY_FILES = (
    "SUB_CleanroomAutofocus_Guarded.xseq",
    "SUB_CleanroomCameraOnly_To_1.1.xseq",
    "SUB_CleanroomCameraOnly_To_2.1.xseq",
    "SUB_CleanroomCameraOnly_To_5.1.xseq",
    "SUB_CleanroomCameraOnly_To_6.1.xseq",
    "SUB_CleanroomManualSavePosition_ReadOnly.xseq",
    "SUB_CleanroomMoveBothBallsToSafePosition_Guarded.xseq",
    "SUB_CleanroomMoveToPosition_1.0.xseq",
    "SUB_CleanroomMoveToPosition_5.0.xseq",
)
def direct_entry_files():
    """New Python entries register once; the generator derives their wrappers."""
    from standard_cleanroom_protocol import validate_entry_id
    manifest_path = ROOT / "python_env/program_entries.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
    return tuple(validate_entry_id(entry["entry_id"]) + ".xseq" for entry in manifest.get("entries", []))


MANUAL_ENTRY_FILES += tuple(name for name in direct_entry_files()
                           if name not in WORKFLOW_ENTRY_FILES + MANUAL_ENTRY_FILES)
ENTRY_FILES = WORKFLOW_ENTRY_FILES + MANUAL_ENTRY_FILES


def xml(value: Any) -> str:
    return escape(str(value), quote=True)


def safe_label(value: str) -> str:
    return "".join(ch if ch.isalnum() else "_" for ch in value)


@lru_cache(maxsize=1)
def editor_prototypes() -> dict[tuple[str, str], ET.Element]:
    """Use the same captured library help/flags that native YASE fills on Save."""
    source = ROOT / "reference_data" / "deployed_statement_prototypes_2026-09-07.xml"
    if not source.is_file():
        source = ROOT / "audit_reference" / "prototypes.xml"
    return {(node.attrib["Library"], node.attrib["Name"]): node
            for node in ET.fromstring(source.read_bytes()).findall("Statement")}


def editor_numeric(value: str) -> str:
    # All 266 native-save differences in the five retained wrappers are this
    # integer -> decimal spelling. Preserve other spellings and precision.
    return value + ".0" if value.lstrip("-").isdigit() else value


def param(
    name: str,
    type_: str,
    direction: str,
    *,
    string: str | None = None,
    numeric: str | None = None,
    variable: str | None = None,
) -> str:
    attrs = [
        f'Name="{xml(name)}"',
        'Description=""',
        f'Type="{xml(type_)}"',
        f'Direction="{xml(direction)}"',
    ]
    if variable is None:
        attrs.extend(
            [
                'ValueType="Constant"',
                f'NumericValue="{xml(editor_numeric(numeric or "0.0"))}"',
                f'StringValue="{xml(string or "")}"',
            ]
        )
    else:
        attrs.extend(['ValueType="Variable"', f'VariableName="{xml(variable)}"'])
    return f"<Parameter {' '.join(attrs)} />"


def statement(
    name: str,
    library: str,
    *,
    label_name: str = "",
    params: Iterable[str] = (),
) -> str:
    prototype = editor_prototypes()[(library, name)]
    descriptions = {node.attrib["Name"]: node.get("Description", "")
                    for node in prototype.findall("Parameter")}
    rendered = []
    for item in params:
        node = ET.fromstring(item)
        node.set("Description", descriptions[node.attrib["Name"]])
        rendered.append(ET.tostring(node, encoding="unicode"))
    body = "\n".join(f"      {item}" for item in rendered)
    opening = (
        f'   <Statement Label="{xml(label_name)}" Editable="{xml(prototype.get("Editable", "FALSE"))}" '
        f'Name="{xml(name)}" Library="{xml(library)}">'
    )
    return (
        f"{opening}\n{body}\n   </Statement>" if body else f"{opening}\n   </Statement>"
    )


def label(name: str) -> str:
    return statement(
        "****",
        "XSEQFlowControl",
        label_name=name,
        params=[param("Comment", "String", "Input", string="")],
    )


def goto(name: str) -> str:
    return statement(
        "Goto",
        "XSEQFlowControl",
        params=[param("Label", "String", "Input", string=name)],
    )


def if_string(variable: str, comparison: str, value: str) -> str:
    return statement(
        "ifstring",
        "Standard",
        params=[
            param("String1", "String", "Input", variable=variable),
            param("Comp", "Enum Word", "Input", string=comparison),
            param("String2", "String", "Input", string=value),
        ],
    )


def if_number(variable: str, comparison: str, value: str) -> str:
    return statement(
        "ifnum",
        "Standard",
        params=[
            param("Num1", "DBL", "Input", variable=variable),
            param("Comp", "Enum Word", "Input", string=comparison),
            param("Num2", "DBL", "Input", string=value, numeric=value),
        ],
    )


def set_number(variable: str, value: str, *, label_name: str = "") -> str:
    return statement(
        "set",
        "Standard",
        label_name=label_name,
        params=[
            param("Value", "DBL", "Input", string=value, numeric=value),
            param("Number out", "DBL", "Output", variable=variable),
        ],
    )


def set_string_const(value: str, output: str, *, label_name: str = "") -> str:
    return statement(
        "SetString",
        "Standard",
        label_name=label_name,
        params=[
            param("String 1", "String", "Input", string=value),
            param("String 2", "String", "Input", string=""),
            param("String out", "String", "Output", variable=output),
        ],
    )


def concat(
    first: str,
    output: str,
    *,
    second_text: str | None = None,
    second_variable: str | None = None,
) -> str:
    return statement(
        "SetString",
        "Standard",
        params=[
            param("String 1", "String", "Input", variable=first),
            (
                param("String 2", "String", "Input", variable=second_variable)
                if second_variable is not None
                else param("String 2", "String", "Input", string=second_text or "")
            ),
            param("String out", "String", "Output", variable=output),
        ],
    )


def concat_number(first: str, number: str, output: str, *, precision: str = "9") -> str:
    return statement(
        "SetStrNum",
        "Standard",
        params=[
            param("String", "String", "Input", variable=first),
            param("Number", "DBL", "Input", variable=number),
            param("Precision", "I32", "Input", string=precision, numeric=precision),
            param("String out", "String", "Output", variable=output),
        ],
    )


def json_get(kind: str, path: str, output: str) -> str:
    type_name = {"String": "String", "Numeric": "DBL", "Boolean": "Boolean"}[kind]
    return statement(
        f"JSON_GetFieldValue{kind}",
        "JSON",
        params=[
            param("JSONString in", "String", "Input", variable="s_PythonResultJson"),
            param("Path", "String", "Input", string=path),
            param("Value", type_name, "Output", variable=output),
            param("JSONString out", "String", "Output", variable="s_JsonParsed"),
        ],
    )


def tmpython() -> str:
    return statement(
        "TMPython_ExecuteScript",
        "",
        params=[
            param("Interpreter", "String", "Input", string=INTERPRETER),
            param("Module", "String", "Input", string=MODULE),
            param("Class", "String", "Input", string=HOST_CLASS),
            param("ParamIn", "String", "Input", variable="s_PythonInputJson"),
            param("ParamOut", "String", "Output", variable="s_PythonResultJson"),
        ],
    )


def display(variable: str) -> str:
    return statement(
        "DisplayStatus",
        "Standard",
        params=[param("Status text", "String", "Input", variable=variable)],
    )


def declare_inputs() -> list[str]:
    """Pass an optional JSON object to the selected program without feature fields."""

    return [
        statement(
            "DeclareStrParam",
            "XSEQDefinition",
            params=[
                param(
                    "Name",
                    "String",
                    "Input",
                    string="Program arguments (JSON)",
                ),
                param("Default value", "String", "Input", string="{}"),
                param("Value", "String", "Output", variable="s_EntryInputJson"),
            ],
        ),
    ]


def initial_request() -> list[str]:
    prefix = f'{{"schema_version":{SCHEMA_VERSION},"entry_id":"'
    return [
        set_string_const(prefix, "s_Init00"),
        concat("s_Init00", "s_Init01", second_variable="s_EntryId"),
        concat(
            "s_Init01",
            "s_Init02",
            second_text='","entry_input":',
        ),
        concat("s_Init02", "s_Init03", second_variable="s_EntryInputJson"),
        concat("s_Init03", "s_PythonInputJson", second_text=',"observation":null}'),
    ]


def numeric_result(fields: Sequence[tuple[str, str]]) -> list[str]:
    statements = [set_string_const("{", "s_Result00")]
    current = "s_Result00"
    counter = 1
    for index, (field, variable) in enumerate(fields):
        prefix = "" if index == 0 else ","
        next_var = f"s_Result{counter:02d}"
        statements.append(concat(current, next_var, second_text=f'{prefix}"{field}":'))
        current = next_var
        counter += 1
        next_var = f"s_Result{counter:02d}"
        # DBL is the YASE variable representation; JSON integer fields must
        # nevertheless be serialized without a decimal point.  In particular
        # 1.000000000 is not the protocol's integer choice index.
        precision = "0" if field in {"milliseconds", "wait_timeout_ms", "selected_index"} else "9"
        statements.append(concat_number(current, variable, next_var, precision=precision))
        current = next_var
        counter += 1
    statements.append(concat(current, "s_ResultJson", second_text="}"))
    return statements


def observation_envelope(outcome: str = "succeeded", error: str = "") -> list[str]:
    """Wrap s_ResultJson in the protocol receipt and return to Python."""

    return [
        set_string_const(
            f'{{"schema_version":{SCHEMA_VERSION},"entry_id":"',
            "s_Obs00",
        ),
        concat("s_Obs00", "s_Obs01", second_variable="s_EntryId"),
        concat(
            "s_Obs01",
            "s_Obs02",
            second_text='","observation":{"session_id":"',
        ),
        concat("s_Obs02", "s_Obs03", second_variable="s_SessionId"),
        concat("s_Obs03", "s_Obs04", second_text='","turn":'),
        concat_number("s_Obs04", "d_Turn", "s_Obs05", precision="0"),
        concat("s_Obs05", "s_Obs06", second_text=',"action_id":"'),
        concat("s_Obs06", "s_Obs07", second_variable="s_ActionId"),
        concat(
            "s_Obs07",
            "s_Obs08",
            second_text=f'","outcome":"{outcome}","result":',
        ),
        concat("s_Obs08", "s_Obs09", second_variable="s_ResultJson"),
        concat(
            "s_Obs09",
            "s_PythonInputJson",
            second_text=f',"error":"{error}"}}}}',
        ),
        goto("L_CallPython"),
    ]


def observation(outcome: str = "succeeded", error: str = "") -> list[str]:
    """Jump to one shared receipt builder to keep the universal kernel small."""

    if outcome == "succeeded" and error == "":
        return [goto("L_SendSuccess")]
    if outcome == "failed_after_effect" and error == "stage_wait_timeout":
        return [goto("L_SendMoveTimeout")]
    raise ValueError(f"unsupported generated observation: {outcome} / {error}")


def empty_success() -> list[str]:
    return [set_string_const("{}", "s_ResultJson"), *observation()]


def query_stage(stage: str, output: str, query: str = "Absolute") -> str:
    return statement(
        "QueryStage",
        "Stage",
        params=[
            param("Stage", "String", "Input", string=stage),
            param("Query", "Enum Word", "Input", string=query),
            param("Position [um]", "DBL", "Output", variable=output),
            param("Message", "String", "Output", variable="s_QueryStageMessage"),
        ],
    )


def get_kernel_numeric(name: str, output: str) -> str:
    # Emit a literal captured value, never a read of machine Systemvar.ini.
    return statement("set", "Standard", params=[
        param("Value", "DBL", "Input", numeric=format(KERNEL_NUMERIC_VALUES[name], ".17g")),
        param("Number out", "DBL", "Output", variable=output),
    ])


def get_analog(line: str, value: str, changed: str) -> str:
    return statement(
        "GetAnalogOut",
        "IO",
        params=[
            param("Analog Line", "String", "Input", string=line),
            param("Value", "DBL", "Output", variable=value),
            param("LastChangeTime", "DBL", "Output", variable=changed),
        ],
    )


def set_analog(line: str, value: str) -> str:
    return statement(
        "SetAnalogOut",
        "IO",
        params=[
            param("Analog Line", "String", "Input", string=line),
            param("Value", "DBL", "Input", variable=value),
            param(
                "LastChangeTime",
                "DBL",
                "Output",
                variable="d_SetAnalogLastChangeTime",
            ),
        ],
    )


SETTING_FIELDS = (
    (
        "cam_12_ExpTime",
        "d_CameraExposure",
        "d_CameraExposureLastChangeTime",
        "camera_exposure",
        "camera_exposure_last_change_time",
    ),
    (
        "Illu_Coax",
        "d_IlluCoax",
        "d_IlluCoaxLastChangeTime",
        "illu_coax",
        "illu_coax_last_change_time",
    ),
    (
        "Illu_1",
        "d_Illu1",
        "d_Illu1LastChangeTime",
        "illu_1",
        "illu_1_last_change_time",
    ),
    (
        "Illu_2",
        "d_Illu2",
        "d_Illu2LastChangeTime",
        "illu_2",
        "illu_2_last_change_time",
    ),
)


def settings_snapshot() -> list[str]:
    result: list[str] = []
    fields: list[tuple[str, str]] = []
    for line, value, changed, value_key, changed_key in SETTING_FIELDS:
        result.append(get_analog(line, value, changed))
        fields.extend([(value_key, value), (changed_key, changed)])
    result.extend(numeric_result(fields))
    result.extend(observation())
    return result


def query_all_settings() -> list[str]:
    """Read the fixed four-line bundle without ending the current action."""

    return [
        get_analog(line, value, changed)
        for line, value, changed, _value_key, _changed_key in SETTING_FIELDS
    ]


POSE_FIELDS = tuple((stage, "d_Pose_" + stage, STAGE_RESULT_FIELDS[stage]) for stage in STAGES)


def pose_list(profile: str) -> list[str]:
    selected = (
        POSE_FIELDS
        if profile == "all_axes"
        else tuple(item for item in POSE_FIELDS if item[0] in STAGE_LIST_PROFILES[profile])
    )
    result = [query_stage(stage, variable) for stage, variable, _key in selected]
    result.extend(
        numeric_result([(_key, variable) for _stage, variable, _key in selected])
    )
    result.extend(observation())
    return result


def query_pose_list(profile: str) -> list[str]:
    """Read one fixed pose profile without ending the current action."""

    selected = (
        POSE_FIELDS
        if profile == "all_axes"
        else tuple(item for item in POSE_FIELDS if item[0] in STAGE_LIST_PROFILES[profile])
    )
    return [query_stage(stage, variable) for stage, variable, _key in selected]


def composite_capture_result(profile: str) -> list[str]:
    """Serialize the exact settings-before / image / pose-after receipt."""

    selected_pose = (
        POSE_FIELDS
        if profile == "all_axes"
        else tuple(item for item in POSE_FIELDS if item[0] in STAGE_LIST_PROFILES[profile])
    )
    statements: list[str] = [set_string_const('{"settings":{', "s_CaptureResult00")]
    current = "s_CaptureResult00"
    counter = 1

    def append_number(key: str, variable: str, *, comma: bool) -> None:
        nonlocal current, counter
        prefix = "," if comma else ""
        next_variable = f"s_CaptureResult{counter:02d}"
        statements.append(
            concat(current, next_variable, second_text=f'{prefix}"{key}":')
        )
        current = next_variable
        counter += 1
        next_variable = f"s_CaptureResult{counter:02d}"
        statements.append(concat_number(current, variable, next_variable))
        current = next_variable
        counter += 1

    for index, (line, value, _changed, _value_key, _changed_key) in enumerate(
        SETTING_FIELDS
    ):
        append_number(line, value, comma=index > 0)
    next_variable = f"s_CaptureResult{counter:02d}"
    statements.append(
        concat(current, next_variable, second_text='},"last_change_times":{')
    )
    current = next_variable
    counter += 1
    for index, (line, _value, changed, _value_key, _changed_key) in enumerate(
        SETTING_FIELDS
    ):
        append_number(line, changed, comma=index > 0)
    next_variable = f"s_CaptureResult{counter:02d}"
    statements.append(
        concat(
            current,
            next_variable,
            second_text=(
                '},"camera":"CAM_12","filename":"python_vision_input.bmp",'
                f'"image_path":"{IMAGE_PATH}",'
                '"image_ref":"python_vision_input.bmp","after_pose":{'
            ),
        )
    )
    current = next_variable
    counter += 1
    for index, (stage, variable, _key) in enumerate(selected_pose):
        append_number(stage, variable, comma=index > 0)
    statements.append(concat(current, "s_ResultJson", second_text="}}"))
    statements.extend(observation())
    return statements


def move_branch(stage: str, mode: str) -> list[str]:
    label_suffix = f"{safe_label(stage)}_{mode}"
    return [
        label(f"L_Move_{label_suffix}"),
        if_number("d_ActionVelocity", "<=", "0.0"),
        goto("L_ErrorVelocity"),
        statement(
            "MoveStage",
            "Stage",
            params=[
                param("Stage", "String", "Input", string=stage),
                param(
                    "Velocity [um/s]",
                    "DBL",
                    "Input",
                    variable="d_ActionVelocity",
                ),
                param(
                    "Distance [um]",
                    "DBL",
                    "Input",
                    variable="d_ActionTargetUm",
                ),
                param("Sync", "Enum Word", "Input", string="No sync"),
                param("rel/abs", "Enum Word", "Input", string=mode),
            ],
        ),
        statement(
            "SEQ::SUB_SYS_AxisWaitFinishList",
            "system..",
            params=[
                param(
                    "AxisList [CSV Format]",
                    "String",
                    "Input",
                    string=stage,
                )
            ],
        ),
        if_number("Timeout", "=", "1.0"),
        goto("L_MoveTimeoutReceipt"),
        query_stage(stage, "d_ActionPositionUm"),
        *numeric_result(
            [
                ("position_um", "d_ActionPositionUm"),
                ("velocity_um_s", "d_ActionVelocity"),
                ("wait_timeout_ms", "d_ActionWaitTimeoutMs"),
            ]
        ),
        *observation(),
    ]


def snapshot_pose_dispatch() -> list[str]:
    statements: list[str] = [
        label("L_SnapshotPose"),
        json_get("String", "command.payload.profile", "s_PoseProfile"),
    ]
    for profile, target in (
        ("fiducial_status", "L_PoseFiducial"),
        ("kernel_numeric", "L_PoseSystemNumeric"),
        ("single_stage", "L_PoseSingleStage"),
        ("single_stage_offset", "L_PoseSingleStageOffset"),
        ("axis_fiducial_status", "L_PoseAxisFiducial"),
        ("stage_list", "L_PoseStageList"),
    ):
        statements.extend([if_string("s_PoseProfile", "=", profile), goto(target)])
    statements.append(goto("L_ErrorProfile"))
    statements.extend(
        [
            label("L_PoseFiducial"),
            statement(
                "StageCheckAllFiducialed",
                "Stage",
                params=[
                    param(
                        "Fiducialed?",
                        "Boolean",
                        "Output",
                        variable="b_StagesFiducialed",
                    )
                ],
            ),
            if_number("b_StagesFiducialed", "=", "0.0"),
            goto("L_PoseFiducialFalse"),
            set_string_const('{"fiducialed":true}', "s_ResultJson"),
            *observation(),
            label("L_PoseFiducialFalse"),
            set_string_const('{"fiducialed":false}', "s_ResultJson"),
            *observation(),
            label("L_PoseSystemNumeric"),
            json_get("String", "command.payload.variable", "s_SystemNumericName"),
        ]
    )
    for name in KERNEL_NUMERIC_NAMES:
        statements.extend(
            [
                if_string("s_SystemNumericName", "=", name),
                goto(f"L_SystemNumeric_{name}"),
            ]
        )
    statements.append(goto("L_ErrorIdentifier"))
    for name in KERNEL_NUMERIC_NAMES:
        statements.extend(
            [
                label(f"L_SystemNumeric_{name}"),
                get_kernel_numeric(name, "d_SystemNumericValue"),
                *numeric_result([("value", "d_SystemNumericValue")]),
                *observation(),
            ]
        )
    statements.extend(
        [
            label("L_PoseSingleStage"),
            json_get("String", "command.payload.stage", "s_ActionStage"),
        ]
    )
    for stage in STAGES:
        statements.extend(
            [
                if_string("s_ActionStage", "=", stage),
                goto(f"L_QuerySingle_{safe_label(stage)}"),
            ]
        )
    statements.append(goto("L_ErrorIdentifier"))
    for stage in STAGES:
        statements.extend(
            [
                label(f"L_QuerySingle_{safe_label(stage)}"),
                query_stage(stage, "d_ActionPositionUm"),
                *numeric_result([("position_um", "d_ActionPositionUm")]),
                *observation(),
            ]
        )
    statements.extend(
        [
            label("L_PoseStageList"),
            json_get("String", "command.payload.stages", "s_StageListProfile"),
            if_string("s_StageListProfile", "=", "all_10"),
            goto("L_QueryAll10"),
            if_string("s_StageListProfile", "=", "optical_4"),
            goto("L_QueryOptical4"),
            if_string("s_StageListProfile", "=", "all_axes"),
            goto("L_QueryAllAxes"),
            goto("L_ErrorIdentifier"),
            label("L_QueryAll10"),
            *pose_list("all_10"),
            label("L_QueryOptical4"),
            *pose_list("optical_4"),
            label("L_QueryAllAxes"),
            *pose_list("all_axes"),
        ]
    )
    for profile, dispatch_label, query in (
        ("single_stage_offset", "L_PoseSingleStageOffset", "User offset"),
        ("axis_fiducial_status", "L_PoseAxisFiducial", None),
    ):
        statements.extend([label(dispatch_label), json_get("String", "command.payload.stage", "s_ActionStage")])
        for stage in STAGES:
            statements.extend([if_string("s_ActionStage", "=", stage), goto(f"L_{profile}_{stage}")])
        statements.append(goto("L_ErrorIdentifier"))
        for stage in STAGES:
            statements.append(label(f"L_{profile}_{stage}"))
            if query is not None:
                statements.extend([query_stage(stage, "d_ActionPositionUm", query),
                                   *numeric_result([("position_um", "d_ActionPositionUm")]), *observation()])
            else:
                false_label = f"L_{profile}_{stage}_False"
                statements.extend([
                    statement("StageCheckFiducialed", "Stage", params=[
                        param("Stage name", "String", "Input", string=stage),
                        param("Fiducialed?", "Boolean", "Output", variable="b_AxisFiducialed"),
                    ]),
                    if_number("b_AxisFiducialed", "=", "0.0"), goto(false_label),
                    set_string_const('{"fiducialed":true}', "s_ResultJson"), *observation(),
                    label(false_label), set_string_const('{"fiducialed":false}', "s_ResultJson"), *observation(),
                ])

    return statements


def move_dispatch() -> list[str]:
    statements: list[str] = [
        label("L_MoveStage"),
        json_get("String", "command.payload.stage", "s_ActionStage"),
        json_get("Numeric", "command.payload.target_um", "d_ActionTargetUm"),
        json_get("String", "command.payload.mode", "s_ActionMoveMode"),
        json_get("Numeric", "command.payload.velocity_um_s", "d_ActionVelocity"),
        json_get(
            "Numeric",
            "command.payload.wait_timeout_ms",
            "d_ActionWaitTimeoutMs",
        ),
    ]
    for stage in STAGES:
        statements.extend(
            [
                if_string("s_ActionStage", "=", stage),
                goto(f"L_MoveValidate_{safe_label(stage)}"),
            ]
        )
    statements.append(goto("L_ErrorIdentifier"))
    for stage in STAGES:
        suffix = safe_label(stage)
        statements.extend(
            [
                label(f"L_MoveValidate_{suffix}"),
                if_string("s_ActionMoveMode", "=", "Absolute"),
                goto(f"L_Move_{suffix}_Absolute"),
                if_string("s_ActionMoveMode", "=", "Relative"),
                goto(f"L_Move_{suffix}_Relative"),
                goto("L_ErrorIdentifier"),
                *move_branch(stage, "Absolute"),
                *move_branch(stage, "Relative"),
            ]
        )
    statements.extend(
        [
            label("L_MoveTimeoutReceipt"),
            set_string_const("{}", "s_ResultJson"),
            *observation("failed_after_effect", "stage_wait_timeout"),
        ]
    )
    return statements


def optics_dispatch() -> list[str]:
    names = (
        ("exposure", "b_SetExposure", "d_SetExposure", "cam_12_ExpTime"),
        ("illu_coax", "b_SetIlluCoax", "d_SetIlluCoax", "Illu_Coax"),
        ("illu_1", "b_SetIllu1", "d_SetIllu1", "Illu_1"),
        ("illu_2", "b_SetIllu2", "d_SetIllu2", "Illu_2"),
    )
    statements: list[str] = [
        label("L_SetOptics"),
        json_get("Numeric", "command.payload.settle_ms", "d_OpticsSettleMs"),
    ]
    for key, flag, value, _line in names:
        statements.extend(
            [
                json_get("Boolean", f"command.payload.set_{key}", flag),
                json_get("Numeric", f"command.payload.{key}", value),
            ]
        )
    for key, flag, value, line in names:
        suffix = safe_label(key)
        statements.extend(
            [
                if_number(flag, "=", "0.0"),
                goto(f"L_SetOpticsSkip_{suffix}"),
                set_analog(line, value),
                label(f"L_SetOpticsSkip_{suffix}"),
            ]
        )
    statements.append(
        statement(
            "Delay",
            "XSEQFlowControl",
            params=[
                param(
                    "Wait time [ms]",
                    "U32",
                    "Input",
                    variable="d_OpticsSettleMs",
                )
            ],
        )
    )
    statements.extend(settings_snapshot())
    return statements


def capture_dispatch() -> list[str]:
    """Emit one fixed grab or one closed legacy composite capture."""

    return [
        label("L_CaptureFrame"),
        json_get("String", "command.payload.camera", "s_CaptureCamera"),
        json_get("String", "command.payload.filename", "s_CaptureFilename"),
        json_get("Boolean", "command.payload.bracket_pose", "b_CaptureBracketPose"),
        json_get("String", "command.payload.pose_stages", "s_CapturePoseProfile"),
        json_get(
            "String",
            "command.payload.setting_lines",
            "s_CaptureSettingsProfile",
        ),
        if_string("s_CaptureCamera", "=", "CAM_12"),
        goto("L_CaptureValidateFilename"),
        goto("L_ErrorIdentifier"),
        label("L_CaptureValidateFilename"),
        if_string("s_CaptureFilename", "=", IMAGE_FILENAME),
        goto("L_CaptureValidateBracket"),
        goto("L_ErrorIdentifier"),
        label("L_CaptureValidateBracket"),
        if_number("b_CaptureBracketPose", "=", "0.0"),
        goto("L_CaptureValidatePlainPose"),
        if_number("b_CaptureBracketPose", "=", "1.0"),
        goto("L_CaptureValidateCompositeSettings"),
        goto("L_ErrorProfile"),
        label("L_CaptureValidatePlainPose"),
        if_string("s_CapturePoseProfile", "=", "none"),
        goto("L_CaptureValidatePlainSettings"),
        goto("L_ErrorProfile"),
        label("L_CaptureValidatePlainSettings"),
        if_string("s_CaptureSettingsProfile", "=", "none"),
        goto("L_CaptureGrab"),
        goto("L_ErrorProfile"),
        label("L_CaptureValidateCompositeSettings"),
        if_string("s_CaptureSettingsProfile", "=", "fixed_4"),
        goto("L_CaptureValidateCompositePose"),
        goto("L_ErrorProfile"),
        label("L_CaptureValidateCompositePose"),
        if_string("s_CapturePoseProfile", "=", "all_10"),
        goto("L_CaptureReadSettings"),
        if_string("s_CapturePoseProfile", "=", "optical_4"),
        goto("L_CaptureReadSettings"),
        goto("L_ErrorProfile"),
        label("L_CaptureReadSettings"),
        *query_all_settings(),
        label("L_CaptureGrab"),
        statement(
            "Grab",
            "AdvancedIMAQ",
            params=[
                param("Camera", "String", "Input", string="CAM_12"),
                param("Image Out", "String", "Output", variable="r_Image_Ref"),
            ],
        ),
        statement(
            "IMAQWriteFile",
            "AdvancedIMAQ",
            params=[
                param("Image In", "String", "Input", variable="r_Image_Ref"),
                param("FileName", "String", "Input", string=IMAGE_FILENAME),
                param("FileType", "Enum Word", "Input", string="BMP"),
            ],
        ),
        if_number("b_CaptureBracketPose", "=", "0.0"),
        goto("L_CapturePlainReturn"),
        if_string("s_CapturePoseProfile", "=", "all_10"),
        goto("L_CaptureAfterAll10"),
        if_string("s_CapturePoseProfile", "=", "optical_4"),
        goto("L_CaptureAfterOptical4"),
        goto("L_ErrorProfile"),
        label("L_CapturePlainReturn"),
        set_string_const(
            '{"camera":"CAM_12","filename":"python_vision_input.bmp",'
            f'"image_path":"{IMAGE_PATH}",'
            '"image_ref":"python_vision_input.bmp"}',
            "s_ResultJson",
        ),
        *observation(),
        label("L_CaptureAfterAll10"),
        *query_pose_list("all_10"),
        *composite_capture_result("all_10"),
        label("L_CaptureAfterOptical4"),
        *query_pose_list("optical_4"),
        *composite_capture_result("optical_4"),
    ]


def choice_dispatch() -> list[str]:
    return [
        label("L_Choice"),
        json_get("String", "command.payload.text", "s_ChoiceText"),
        json_get("String", "command.payload.title", "s_ChoiceTitle"),
        json_get("String", "command.payload.option_1", "s_ChoiceOption1"),
        json_get("String", "command.payload.option_2", "s_ChoiceOption2"),
        statement(
            "DisplayExtdSelectionDialog",
            "Standard",
            params=[
                param("Dialog text", "String", "Input", variable="s_ChoiceText"),
                param("LeftPos", "DBL", "Input", string="", numeric="0.0"),
                param("TopPos", "DBL", "Input", string="", numeric="0.0"),
                param("Window Title", "String", "Input", variable="s_ChoiceTitle"),
                param(
                    "Button 1 (OK) text",
                    "String",
                    "Input",
                    variable="s_ChoiceOption1",
                ),
                param(
                    "Button 2 (Skip) text",
                    "String",
                    "Input",
                    variable="s_ChoiceOption2",
                ),
            ],
        ),
        # Button 2 skips the immediately following statement on this machine.
        goto("L_ChoiceOption1"),
        goto("L_ChoiceOption2"),
        set_number("d_ChoiceIndex", "1.0", label_name="L_ChoiceOption1"),
        goto("L_ChoiceReturn"),
        set_number("d_ChoiceIndex", "2.0", label_name="L_ChoiceOption2"),
        label("L_ChoiceReturn"),
        *numeric_result([("selected_index", "d_ChoiceIndex")]),
        *observation(),
    ]


def build_statements(entry_id: str) -> list[str]:
    statements: list[str] = [
        label("L_Start"),
        *declare_inputs(),
        set_number("d_ErrorType", "0.0"),
        set_string_const("", "s_ErrorMessage"),
        set_string_const(entry_id, "s_EntryId"),
        *initial_request(),
        label("L_CallPython"),
        tmpython(),
        json_get("Numeric", "schema_version", "d_ResponseSchemaVersion"),
        if_number("d_ResponseSchemaVersion", "<>", "1.0"),
        goto("L_ErrorProtocol"),
        json_get("String", "status", "s_HostStatus"),
        json_get("String", "ui.text", "s_UiText"),
        if_string("s_UiText", "=", ""),
        goto("L_AfterUiText"),
        display("s_UiText"),
        label("L_AfterUiText"),
        if_string("s_HostStatus", "=", "command"),
        goto("L_ParseCommand"),
        if_string("s_HostStatus", "=", "done"),
        goto("L_Done"),
        if_string("s_HostStatus", "=", "cancelled"),
        goto("L_Cancelled"),
        if_string("s_HostStatus", "=", "error"),
        goto("L_HostError"),
        goto("L_ErrorProtocol"),
        label("L_ParseCommand"),
        json_get("String", "session_id", "s_SessionId"),
        json_get("Numeric", "turn", "d_Turn"),
        json_get("String", "action_id", "s_ActionId"),
        json_get("String", "command.kind", "s_ActionKind"),
    ]
    for kind, target in (
        ("snapshot_pose", "L_SnapshotPose"),
        ("snapshot_settings", "L_SnapshotSettings"),
        ("move_stage", "L_MoveStage"),
        ("set_optics", "L_SetOptics"),
        ("capture_frame", "L_CaptureFrame"),
        ("delay", "L_Delay"),
        ("message", "L_Message"),
        ("choice", "L_Choice"),
    ):
        statements.extend([if_string("s_ActionKind", "=", kind), goto(target)])
    statements.append(goto("L_ErrorAction"))
    statements.extend(snapshot_pose_dispatch())
    statements.extend([label("L_SnapshotSettings"), *settings_snapshot()])
    statements.extend(move_dispatch())
    statements.extend(optics_dispatch())
    statements.extend(capture_dispatch())
    statements.extend(
        [
            label("L_Delay"),
            json_get("Numeric", "command.payload.milliseconds", "d_ActionMilliseconds"),
            statement(
                "Delay",
                "XSEQFlowControl",
                params=[
                    param(
                        "Wait time [ms]",
                        "U32",
                        "Input",
                        variable="d_ActionMilliseconds",
                    )
                ],
            ),
            *numeric_result([("milliseconds", "d_ActionMilliseconds")]),
            *observation(),
            label("L_Message"),
            json_get("String", "command.payload.text", "s_MessageText"),
            display("s_MessageText"),
            *empty_success(),
            *choice_dispatch(),
            label("L_SendSuccess"),
            *observation_envelope(),
            label("L_SendMoveTimeout"),
            *observation_envelope("failed_after_effect", "stage_wait_timeout"),
            label("L_Done"),
            json_get("String", "summary_text", "s_ErrorMessage"),
            goto("L_End"),
            label("L_Cancelled"),
            json_get("String", "summary_text", "s_ErrorMessage"),
            goto("L_End"),
            label("L_HostError"),
            json_get("Numeric", "error_type", "d_ErrorType"),
            json_get("String", "error_message", "s_ErrorMessage"),
            goto("L_End"),
            set_number("d_ErrorType", "41.0", label_name="L_ErrorProtocol"),
            set_string_const(
                "Standard cleanroom host returned malformed protocol data.",
                "s_ErrorMessage",
            ),
            goto("L_End"),
            set_number("d_ErrorType", "41.0", label_name="L_ErrorAction"),
            set_string_const(
                "Standard cleanroom host requested an unsupported action.",
                "s_ErrorMessage",
            ),
            goto("L_End"),
            set_number("d_ErrorType", "71.0", label_name="L_ErrorProfile"),
            set_string_const(
                "Standard cleanroom host requested an unsupported snapshot profile.",
                "s_ErrorMessage",
            ),
            goto("L_End"),
            set_number("d_ErrorType", "71.0", label_name="L_ErrorIdentifier"),
            set_string_const(
                "Standard cleanroom host requested an identifier outside the literal allowlist.",
                "s_ErrorMessage",
            ),
            goto("L_End"),
            set_number("d_ErrorType", "61.0", label_name="L_ErrorVelocity"),
            set_string_const(
                "Configured stage velocity was not positive.",
                "s_ErrorMessage",
            ),
            goto("L_End"),
            statement(
                "DisplayStatus",
                "Standard",
                label_name="L_End",
                params=[
                    param(
                        "Status text",
                        "String",
                        "Input",
                        variable="s_ErrorMessage",
                    )
                ],
            ),
            statement(
                "ReturnNumParam",
                "XSEQDefinition",
                params=[
                    param("Name", "String", "Input", string="ErrorType"),
                    param("Value", "DBL", "Input", variable="d_ErrorType"),
                ],
            ),
            statement(
                "ReturnStrParam",
                "XSEQDefinition",
                params=[
                    param("Name", "String", "Input", string="ErrorMessage"),
                    param("Value", "String", "Input", variable="s_ErrorMessage"),
                ],
            ),
            statement("EndSeq", "Standard"),
        ]
    )
    return statements


EDITOR_SECTIONS: tuple[tuple[str, str], ...] = (
    ("L_Start", "Startup - inputs and first request"),
    ("L_CallPython", "Python - call and response status"),
    ("L_ParseCommand", "Dispatch - choose the requested action"),
    ("L_SnapshotPose", "Read position - choose snapshot profile"),
    ("L_PoseFiducial", "Read position - machine fiducial status"),
    ("L_PoseSystemNumeric", "Read settings - kernel velocity presets"),
    ("L_PoseSingleStage", "Read position - single axis"),
    ("L_PoseStageList", "Read position - axis groups"),
    ("L_PoseSingleStageOffset", "Read position - user offsets"),
    ("L_PoseAxisFiducial", "Read position - per-axis fiducial status"),
    ("L_SnapshotSettings", "Read settings - exposure and illumination"),
    ("L_MoveStage", "Motion - move, wait and read back"),
    ("L_SetOptics", "Optics - set exposure and illumination"),
    ("L_CaptureFrame", "Camera - capture frame and readings"),
    ("L_Delay", "Delay - wait for the requested time"),
    ("L_Message", "Message - display status"),
    ("L_Choice", "Choice - ask the operator"),
    ("L_SendSuccess", "Reply - report successful action to Python"),
    ("L_SendMoveTimeout", "Reply - report motion timeout to Python"),
    ("L_Done", "Finish - done, cancelled or host error"),
    ("L_ErrorProtocol", "Errors - protocol and command validation"),
    ("L_End", "Return - error code, message and end sequence"),
)


def build_editor_rows(entry_id: str) -> list[str]:
    """Add native YASE Shrink rows without changing executable statements.

    The saved-machine format is an empty sibling before the rows it folds,
    not a container: 3f3102e:yase_process/MAIN_PROCESS.xseq. Size counts
    following editor rows (including comments); this body has statements only.
    See Yase_TM_HB_Sep_2018.pdf section 10.1.1, pages 43-45.
    """
    statements = build_statements(entry_id)
    label_indexes = {
        node.attrib["Label"]: index
        for index, text in enumerate(statements)
        if (node := ET.fromstring(text)).attrib.get("Label")
    }
    starts = [label_indexes[label_name] for label_name, _ in EDITOR_SECTIONS]
    if starts[0] != 0 or starts != sorted(set(starts)):
        raise ValueError("YASE editor sections must cover the body in statement order")

    rows: list[str] = []
    for number, ((_, title), start, end) in enumerate(
        zip(EDITOR_SECTIONS, starts, starts[1:] + [len(statements)]), start=1
    ):
        rows.append(
            f'   <Shrink Comment="{xml(f"{number:02d}. {title}")}" '
            f'Size="{end - start}" Collapsed="true">\n   </Shrink>'
        )
        rows.extend(statements[start:end])
    return rows


def build_sequence(entry_id: str) -> str:
    description = (
        "Experimental standard cleanroom entry. Python selects the workflow; "
        "this universal YASE kernel dispatches only fixed machine actions."
    )
    comments = [
        f"   <Comment>{xml(entry_id)}</Comment>",
        f"   <Comment>{xml(description)}</Comment>",
        "   <Comment>Offline experimental architecture; not machine commissioned.</Comment>",
    ]
    tail = f"""   <SequenceProperties>
   </SequenceProperties>
   <SequenceTags>
      <Tag>standard_cleanroom_experimental_entry</Tag>
   </SequenceTags>
   <History>
      <Sequence-Description>{xml(description)}</Sequence-Description>
      <Entry>Generated by template yase cleanroom/tools/generate_standard_cleanroom_yase.py</Entry>
   </History>"""
    return (
        '<?xml version="1.0" encoding="ISO-8859-1"?>\n<Sequence>\n'
        + "\n".join(comments + build_editor_rows(entry_id) + [tail])
        + "\n</Sequence>\n"
    ).replace("\n", "\r\n")


def render_sequence(path: Path) -> str:
    """Regenerate code while retaining operator folds, help and editor history."""
    root = ET.fromstring(build_sequence(path.stem))
    if path.is_file():
        previous = ET.fromstring(path.read_bytes())
        folds = {node.get("Comment"): node.get("Collapsed")
                 for node in previous.findall("Shrink")}
        for node in root.findall("Shrink"):
            collapsed = folds.get(node.get("Comment"))
            if collapsed in {"true", "false"}:
                node.set("Collapsed", collapsed)
        for tag in ("SequenceProperties", "SequenceTags", "History"):
            old, current = previous.find(tag), root.find(tag)
            if old is not None and current is not None:
                root[list(root).index(current)] = deepcopy(old)
        old_rows = previous.findall("Statement")
        for row, old in zip(root.findall("Statement"), old_rows):
            if any(row.get(k) != old.get(k) for k in ("Name", "Library", "Label")):
                continue
            old_help = {p.get("Name"): p.get("Description") for p in old.findall("Parameter")}
            for parameter in row.findall("Parameter"):
                description = old_help.get(parameter.get("Name"))
                if description:
                    parameter.set("Description", description)
    return ('<?xml version="1.0" encoding="ISO-8859-1"?>\n' +
            ET.tostring(root, encoding="unicode") + "\n").replace("\n", "\r\n")


def xml_signature(text: str | bytes) -> tuple:
    """Ignore serialization whitespace/numeric spelling, never execution data."""
    def visit(node: ET.Element) -> tuple:
        attrs = dict(node.attrib)
        if "NumericValue" in attrs:
            attrs["NumericValue"] = str(Decimal(attrs["NumericValue"]).normalize())
        return (node.tag, tuple(sorted(attrs.items())), (node.text or "") if (node.text or "").strip() else "",
                tuple(visit(child) for child in node))
    return visit(ET.fromstring(text))


def entry_path(filename: str) -> Path:
    return (WORKFLOW_DIR if filename in WORKFLOW_ENTRY_FILES else MANUAL_DIR) / filename


def generated_paths() -> tuple[Path, ...]:
    return tuple(entry_path(filename) for filename in ENTRY_FILES)


def parameter_map(statement_node: ET.Element) -> dict[str, ET.Element]:
    return {node.attrib["Name"]: node for node in statement_node.findall("Parameter")}


def validate_sequence(text: str) -> None:
    root = ET.fromstring(text)
    statements = root.findall("Statement")
    labels = [node.attrib["Label"] for node in statements if node.attrib.get("Label")]
    if len(labels) != len(set(labels)):
        raise ValueError("duplicate XSEQ labels")
    label_set = set(labels)
    for node in statements:
        if node.attrib.get("Name") != "Goto":
            continue
        target = parameter_map(node)["Label"].attrib["StringValue"]
        if target not in label_set:
            raise ValueError(f"Goto target has no exact label: {target}")

    forbidden = (
        "Python_310_ALIGNMENT_TEST",
        "Python_37_PYTHON_AUTOMATION_INTERPRETER",
        "#SM_PROCESS#\\Python",
        "Input JSON",
        "Result JSON",
        "universal_yase_host",
    )
    for term in forbidden:
        if term in text:
            raise ValueError(f"forbidden machine term {term!r}")

    tmpython_nodes = [
        node
        for node in statements
        if node.attrib.get("Name") == "TMPython_ExecuteScript"
    ]
    if len(tmpython_nodes) != 1:
        raise ValueError(
            "universal wrapper must contain exactly one TMPython call site"
        )
    tmp = parameter_map(tmpython_nodes[0])
    expected_tmp = {
        "Interpreter": ("Constant", INTERPRETER),
        "Module": ("Constant", MODULE),
        "Class": ("Constant", HOST_CLASS),
        "ParamIn": ("Variable", "s_PythonInputJson"),
        "ParamOut": ("Variable", "s_PythonResultJson"),
    }
    for name, (value_type, value) in expected_tmp.items():
        node = tmp[name]
        actual = (
            node.attrib.get("StringValue")
            if value_type == "Constant"
            else node.attrib.get("VariableName")
        )
        if node.attrib.get("ValueType") != value_type or actual != value:
            raise ValueError(f"invalid TMPython {name} binding")

    fixed_input_names = {"Program arguments (JSON)"}
    declared_nodes = [
        node
        for node in statements
        if node.attrib.get("Name") in {"DeclareStrParam", "DeclareNumParam"}
    ]
    declared = {parameter_map(node)["Name"].attrib.get("StringValue") for node in declared_nodes}
    if len(declared_nodes) != 1 or declared != fixed_input_names:
        raise ValueError("generic program argument interface drifted")
    argument = parameter_map(declared_nodes[0])
    if (declared_nodes[0].get("Name") != "DeclareStrParam"
            or argument["Default value"].get("StringValue") != "{}"
            or argument["Value"].get("VariableName") != "s_EntryInputJson"):
        raise ValueError("generic program argument binding drifted")

    for node in statements:
        name = node.attrib.get("Name")
        params = parameter_map(node)
        if name in {"QueryStage", "MoveStage"}:
            stage = params["Stage"]
            if (
                stage.attrib.get("ValueType") != "Constant"
                or stage.attrib.get("StringValue") not in STAGES
            ):
                raise ValueError(f"{name} has non-literal or unknown stage")
        if name == "SEQ::SUB_SYS_AxisWaitFinishList":
            axis = params["AxisList [CSV Format]"]
            if (
                axis.attrib.get("ValueType") != "Constant"
                or axis.attrib.get("StringValue") not in STAGES
            ):
                raise ValueError("axis wait has non-literal or unknown stage")
        if name in {"GetAnalogOut", "SetAnalogOut"}:
            line = params["Analog Line"]
            if (
                line.attrib.get("ValueType") != "Constant"
                or line.attrib.get("StringValue") not in ANALOG_LINES
            ):
                raise ValueError(f"{name} has non-literal or unknown analog line")
        if name == "SetAnalogOut":
            signature = [
                (p.attrib["Name"], p.attrib["Type"], p.attrib["Direction"])
                for p in node.findall("Parameter")
            ]
            if (
                signature
                != [
                    ("Analog Line", "String", "Input"),
                    ("Value", "DBL", "Input"),
                    ("LastChangeTime", "DBL", "Output"),
                ]
                or node.attrib.get("Library") != "IO"
            ):
                raise ValueError(
                    "SetAnalogOut does not match the official IO prototype"
                )
        if name == "Grab":
            camera = params["Camera"]
            if (
                camera.attrib.get("ValueType") != "Constant"
                or camera.attrib.get("StringValue") != "CAM_12"
            ):
                raise ValueError("Grab camera is not the literal CAM_12")
        if name == "IMAQWriteFile":
            filename = params["FileName"]
            if (
                filename.attrib.get("ValueType") != "Constant"
                or filename.attrib.get("StringValue") != IMAGE_FILENAME
            ):
                raise ValueError(
                    "IMAQWriteFile does not use the fixed relative BMP filename"
                )

    branch_literals = {
        parameter_map(node)["String2"].attrib.get("StringValue")
        for node in statements
        if node.attrib.get("Name") == "ifstring"
    }
    if not set(ACTION_CONTRACT).issubset(branch_literals):
        raise ValueError("one or more protocol command branches are missing")

    return_names = {
        parameter_map(node)["Name"].attrib.get("StringValue")
        for node in statements
        if node.attrib.get("Name") in {"ReturnNumParam", "ReturnStrParam"}
    }
    if return_names != {"ErrorType", "ErrorMessage"}:
        raise ValueError("callable return interface drifted")


def generate_wrapper(entry_id: str, output_path: str | Path, *, check: bool = False) -> Path:
    """Generate a native wrapper for a registered Python entry, using the same kernel.

    Custom wrappers need not be added to the fixed production inventory. The
    filename is the entry identity, and program-specific options travel solely
    through the optional Program arguments (JSON) input.
    """
    path = Path(output_path)
    if (not entry_id or any(char not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.:-" for char in entry_id)
            or path.stem != entry_id or path.suffix.lower() != ".xseq"):
        raise ValueError("output must be an .xseq named after a safe entry_id")
    text = render_sequence(path)
    validate_sequence(text)
    encoded = text.encode("iso-8859-1")
    if check:
        if not path.is_file() or xml_signature(path.read_bytes()) != xml_signature(encoded):
            raise SystemExit(f"generated wrapper is stale: {path}")
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        # Write new bytes completely before replacing a cloud-synced file.
        # Short temporary names also avoid extending long sequence names.
        descriptor, temporary = tempfile.mkstemp(prefix=".yase-", suffix=".tmp", dir=path.parent)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(encoded)
            os.replace(temporary, path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
    return path


def write_all(*, check: bool = False) -> tuple[Path, ...]:
    return tuple(generate_wrapper(Path(filename).stem, entry_path(filename), check=check)
                 for filename in ENTRY_FILES)


def main(argv: Sequence[str] = ()) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--entry-id", help="Generate one custom registered entry")
    parser.add_argument("--output", type=Path, help="Custom entry's .xseq output path")
    args = parser.parse_args(list(argv))
    if bool(args.entry_id) != bool(args.output):
        parser.error("--entry-id and --output must be supplied together")
    paths = ((generate_wrapper(args.entry_id, args.output, check=args.check),)
             if args.entry_id else write_all(check=args.check))
    for path in paths:
        print(path)


if __name__ == "__main__":
    main(sys.argv[1:])
