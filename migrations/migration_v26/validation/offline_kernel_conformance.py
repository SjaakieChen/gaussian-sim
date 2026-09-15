"""Execute the actual XSEQ dispatch/JSON receipt path against in-memory I/O.

This deliberately reads serialized statements rather than importing the XSEQ
generator or using the semantic VM's hand-built receipts.  It catches mistakes
between the Python protocol and YASE (including DBL-to-JSON integer formatting).
It implements only this kernel's closed statement subset, not vendor TestMaster.
The manual basis is TestMaster 2020.1.10 pp. 1019-1020 (move/query), 1024
(conditional skip), and 1049-1050 (SetString/SetStrNum). No hardware is accessed.
"""

from __future__ import annotations

import json
import math
import operator
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Mapping

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "python_env") not in sys.path:
    sys.path.insert(0, str(ROOT / "python_env"))

from standard_cleanroom_protocol import (  # noqa: E402
    STAGE_ALLOWLIST, normalize_command, normalize_observation, render_command,
)

from standard_cleanroom_kernel_config import ALL_10_STAGES, STAGE_LIST_PROFILES, KERNEL_NUMERIC_VALUES


class ConformanceError(ValueError):
    """A serialized kernel cannot honor the closed offline contract."""


class XseqKernelProbe:
    """One command round trip through real XML and simulated statement effects."""

    def __init__(self, source: Path | ET.Element) -> None:
        root = ET.parse(source).getroot() if isinstance(source, Path) else source
        self.statements = list(root.findall("./Statement"))
        self.labels = {}
        for index, statement in enumerate(self.statements):
            label = statement.get("Label", "")
            if label:
                if label in self.labels:
                    raise ConformanceError(f"duplicate label {label!r}")
                self.labels[label] = index
        self.positions = {stage: 100.125 for stage in STAGE_ALLOWLIST}
        self.user_offsets = {stage: 7.25 for stage in STAGE_ALLOWLIST}
        self.fiducialed = True
        self.settings = {"cam_12_ExpTime": 500.125, "Illu_Coax": 0.25, "Illu_1": 0.5, "Illu_2": 0.75}
        self.changes = {line: 123.125 for line in self.settings}
        self.effects: list[dict[str, Any]] = []

    def execute(self, envelope: Mapping[str, Any], *, choice_index: int = 1, timeout: bool = False) -> dict[str, Any]:
        if choice_index not in (1, 2):
            raise ConformanceError("choice index must be 1 or 2")
        variables = {"s_EntryId": envelope["entry_id"], "d_ErrorType": 0.0,
                     "s_ErrorMessage": "", "s_PythonResultJson": json.dumps(envelope, allow_nan=False)}
        call_sites = [i for i, s in enumerate(self.statements) if s.get("Name") == "TMPython_ExecuteScript"]
        if len(call_sites) != 1:
            raise ConformanceError("expected one TMPython call site")
        pc = call_sites[0] + 1
        pending_stage: str | None = None

        for _step in range(10000):
            if pc >= len(self.statements):
                raise ConformanceError("kernel ended without returning a receipt")
            statement = self.statements[pc]
            name, library = statement.get("Name"), statement.get("Library", "")
            params = {p.get("Name"): p for p in statement.findall("./Parameter") + statement.findall("./Parameters/Parameter")}

            def value(key: str) -> Any:
                param = params[key]
                if param.get("ValueType") == "Variable":
                    variable = param.get("VariableName")
                    if variable not in variables:
                        raise ConformanceError(f"{name}.{key}: uninitialized variable {variable!r}")
                    result = variables[variable]
                elif param.get("Type") in {"String", "Enum Word"}:
                    result = param.get("StringValue", "")
                else:
                    result = float(param.get("NumericValue", "0"))
                if param.get("Type") in {"DBL", "I32", "U32"}:
                    # YASE uses Boolean output variables in numeric ifnum
                    # comparisons; JSON numeric extraction itself stays typed.
                    if not isinstance(result, (float, int)) or not math.isfinite(result):
                        raise ConformanceError(f"{name}.{key}: expected a finite number")
                    if param.get("Type") in {"I32", "U32"}:
                        low, high = (0, 2**32 - 1) if param.get("Type") == "U32" else (-2**31, 2**31 - 1)
                        if result != int(result) or not low <= result <= high:
                            raise ConformanceError(f"{name}.{key}: value is outside {param.get('Type')} integer domain")
                return result

            def output(key: str, result: Any) -> None:
                param = params[key]
                variable = param.get("VariableName")
                if param.get("Direction") != "Output" or param.get("ValueType") != "Variable" or not variable:
                    raise ConformanceError(f"{name}.{key}: output is not bound")
                variables[variable] = result

            next_pc = pc + 1
            if name == "TMPython_ExecuteScript":
                if pending_stage:
                    raise ConformanceError(f"unwaited motion of {pending_stage}")
                try:
                    return json.loads(value("ParamIn"))
                except (ValueError, TypeError) as exc:
                    raise ConformanceError(f"generated receipt is not JSON: {exc}") from exc
            elif (library, name) == ("XSEQFlowControl", "****"):
                pass
            elif (library, name) == ("Standard", "SetString"):
                output("String out", value("String 1") + value("String 2"))
            elif (library, name) == ("Standard", "SetStrNum"):
                precision = int(value("Precision"))
                if not 0 <= precision <= 20:
                    raise ConformanceError("unsupported decimal precision")
                output("String out", value("String") + format(value("Number"), f".{precision}f"))
            elif (library, name) == ("Standard", "set"):
                output("Number out", value("Value"))
            elif library == "Standard" and name in {"ifnum", "ifstring"}:
                keys = ("Num1", "Num2") if name == "ifnum" else ("String1", "String2")
                comparisons = {"=": operator.eq, "<>": operator.ne, "<": operator.lt, ">": operator.gt, "<=": operator.le, ">=": operator.ge}
                if not comparisons[value("Comp")](value(keys[0]), value(keys[1])):
                    next_pc += 1
            elif (library, name) == ("XSEQFlowControl", "Goto"):
                target = value("Label")
                if target not in self.labels:
                    raise ConformanceError(f"missing Goto label {target!r}")
                next_pc = self.labels[target]
            elif library == "JSON" and str(name).startswith("JSON_GetFieldValue"):
                source = value("JSONString in")
                field = json.loads(source)
                for part in value("Path").split("."):
                    field = field[part]
                suffix = str(name).removeprefix("JSON_GetFieldValue")
                expected = {"Numeric": (int, float), "String": (str,), "Boolean": (bool,)}[suffix]
                if not isinstance(field, expected) or (suffix == "Numeric" and isinstance(field, bool)):
                    raise ConformanceError(f"JSON field {value('Path')} has wrong {suffix} type")
                output("Value", float(field) if suffix == "Numeric" else field)
                output("JSONString out", source)
            elif library == "Stage" and name in {"StageCheckAllFiducialed", "StageCheckFiducialed"}:
                if name == "StageCheckFiducialed" and value("Stage name") not in self.positions:
                    raise ConformanceError("unexpected fiducial stage")
                output("Fiducialed?", self.fiducialed)
            elif (library, name) == ("VariableIO", "GetNumVar"):
                raise ConformanceError("kernel must not read external numeric configuration")
            elif (library, name) == ("Stage", "MoveStage"):
                stage, mode = value("Stage"), value("rel/abs")
                if stage not in self.positions or mode not in {"Absolute", "Relative"} or value("Sync") != "No sync":
                    raise ConformanceError("unsupported move stage, mode or synchronization")
                if pending_stage:
                    raise ConformanceError("a second move started before the preceding stage wait")
                if value("Velocity [um/s]") <= 0:
                    raise ConformanceError("nonpositive move velocity")
                target = value("Distance [um]")
                self.positions[stage] = target if mode == "Absolute" else self.positions[stage] + target
                if not math.isfinite(self.positions[stage]):
                    raise ConformanceError("move arithmetic overflow")
                pending_stage = stage
                self.effects.append({"kind": "move_stage", "stage": stage, "mode": mode, "target_um": target})
            elif (library, name) == ("system..", "SEQ::SUB_SYS_AxisWaitFinishList"):
                if pending_stage is None or value("AxisList [CSV Format]") != pending_stage:
                    raise ConformanceError("axis wait does not match the preceding move")
                pending_stage = None
                variables["Timeout"] = 1.0 if timeout else 0.0
            elif (library, name) == ("Stage", "QueryStage"):
                if pending_stage:
                    raise ConformanceError("readback occurred before axis wait")
                if value("Query") not in {"Absolute", "User offset"}:
                    raise ConformanceError("unsupported query mode")
                positions = self.positions if value("Query") == "Absolute" else self.user_offsets
                output("Position [um]", positions[value("Stage")])
                output("Message", "")
            elif (library, name) == ("IO", "GetAnalogOut"):
                output("Value", self.settings[value("Analog Line")])
                output("LastChangeTime", self.changes[value("Analog Line")])
            elif (library, name) == ("IO", "SetAnalogOut"):
                line = value("Analog Line")
                if line not in self.settings:
                    raise ConformanceError("unknown analog line")
                self.settings[line] = value("Value")
                self.changes[line] += 1.0
                output("LastChangeTime", self.changes[line])
                self.effects.append({"kind": "set_optics", "line": line})
            elif (library, name) == ("XSEQFlowControl", "Delay"):
                self.effects.append({"kind": "delay", "milliseconds": int(value("Wait time [ms]"))})
            elif (library, name) == ("AdvancedIMAQ", "Grab"):
                if value("Camera") != "CAM_12":
                    raise ConformanceError("unexpected camera")
                output("Image Out", "offline-image-reference")
                self.effects.append({"kind": "capture_frame"})
            elif (library, name) == ("AdvancedIMAQ", "IMAQWriteFile"):
                if value("FileName") != "python_vision_input.bmp" or value("FileType") != "BMP":
                    raise ConformanceError("unexpected camera output")
                value("Image In")
            elif (library, name) == ("Standard", "DisplayStatus"):
                value("Status text")
            elif (library, name) == ("Standard", "DisplayExtdSelectionDialog"):
                next_pc += choice_index - 1
            elif library == "XSEQDefinition" and name in {"ReturnNumParam", "ReturnStrParam"}:
                pass
            elif name == "EndSeq":
                raise ConformanceError(f"kernel rejected command: {variables.get('s_ErrorMessage')}")
            else:
                raise ConformanceError(f"unsupported statement {library}::{name}")
            pc = next_pc
        raise ConformanceError("kernel statement budget exhausted")


def conformance_cases() -> list[dict[str, Any]]:
    cases = []
    for stage in STAGE_ALLOWLIST:
        for mode in ("absolute", "relative"):
            payload = {"stage": stage, "mode": mode, "target_um": -1.125,
                       "velocity_um_s": 250.125, "wait_timeout_ms": 45000}
            if mode == "relative":
                payload["start_position_um"] = 100.125
            cases.append({"kind": "move_stage", "payload": payload})
        for profile in ("single_stage", "single_stage_offset", "axis_fiducial_status"):
            cases.append({"kind": "snapshot_pose", "payload": {"profile": profile, "stage": stage}})
    for profile in STAGE_LIST_PROFILES:
        cases.append({"kind": "snapshot_pose", "payload": {"profile": "stage_list", "stages": profile}})
    cases += [
        {"kind": "snapshot_pose", "payload": {"profile": "fiducial_status"}},
        *[{"kind": "snapshot_pose", "payload": {"profile": "kernel_numeric", "variable": name}}
          for name in KERNEL_NUMERIC_VALUES],
        {"kind": "snapshot_settings", "payload": {"profile": "bundle"}},
        {"kind": "set_optics", "payload": {"settings": {"Exposure": 999.125, "Illu_1": 0.125}, "settle_ms": 50}},
        {"kind": "capture_frame", "payload": {}},
        {"kind": "capture_frame", "payload": {"bracket_pose": True, "pose_stages": list(ALL_10_STAGES), "setting_lines": ["cam_12_ExpTime", "Illu_Coax", "Illu_1", "Illu_2"]}},
        *[{"kind": "delay", "payload": {"milliseconds": ms}} for ms in (0, 50, 45000)],
        {"kind": "message", "payload": {"text": "offline check"}},
        {"kind": "choice", "payload": {"text": "offline check", "options": ["Continue", "Cancel"]}},
    ]
    return cases


def audit_receipts(source: Path | ET.Element) -> dict[str, Any]:
    checked = 0
    for raw in conformance_cases():
        command = normalize_command(raw)
        wire = render_command(session_id="offline-conformance", entry_id="SUB_OfflineConformance",
                              turn=7, action_id="action-7", command=command, attempt=1)
        envelope = {"schema_version": 1, "status": "command", "entry_id": "SUB_OfflineConformance",
                    "session_id": "offline-conformance", "turn": 7, "action_id": "action-7",
                    "attempt": 1, "ui": {"text": ""},
                    "command": {"kind": wire["kind"], "payload": wire["payload"]}}
        # Exercise both choice branches and the failed-after-effect timeout.
        variants = [(1, False), (2, False)] if command.kind == "choice" else [(1, False)]
        if command.kind == "move_stage":
            variants.append((1, True))
        for choice, timeout in variants:
            probe = XseqKernelProbe(source)
            receipt = probe.execute(envelope, choice_index=choice, timeout=timeout)
            observation = normalize_observation(receipt["observation"], expected_attempt=1, expected_command=command)
            if (receipt["entry_id"], observation["session_id"], observation["turn"], observation["action_id"]) != (
                envelope["entry_id"], envelope["session_id"], envelope["turn"], envelope["action_id"]
            ):
                raise ConformanceError("receipt identity changed")
            if command.kind == "move_stage" and not timeout:
                expected = command.payload["target_position_um"]
                if observation["result"]["position_um"] != expected:
                    raise ConformanceError("move receipt does not describe its requested endpoint")
            if command.kind == "snapshot_pose":
                profile = command.payload["profile"]
                expected = None
                if profile == "kernel_numeric":
                    expected = KERNEL_NUMERIC_VALUES[command.payload["variable"]]
                    actual = observation["result"]["value"]
                elif profile in {"single_stage", "single_stage_offset"}:
                    expected = 100.125 if profile == "single_stage" else 7.25
                    actual = observation["result"]["position_um"]
                if expected is not None and actual != expected:
                    raise ConformanceError(f"{profile} returned {actual}, expected {expected}")
            if command.kind == "choice" and observation["result"]["selected_index"] != choice:
                raise ConformanceError("choice receipt took the wrong branch")
            checked += 1
    return {"round_trips": checked, "source": str(source) if isinstance(source, Path) else "XML tree",
            "mode": "serialized XSEQ with in-memory statement effects", "hardware_access": False}


if __name__ == "__main__":
    source = Path(sys.argv[1]) if len(sys.argv) > 1 else next((ROOT / "SUB_cleanroom_manual").glob("*.xseq"))
    print(json.dumps(audit_receipts(source), indent=2))
