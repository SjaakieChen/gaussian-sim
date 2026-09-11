"""Mutation regressions: bad real XSEQ must fail before simulated success."""

from __future__ import annotations

import copy
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "python_env"))

import standard_cleanroom_xseq_adapter as adapter
from offline_kernel_conformance import ConformanceError, audit_receipts
from standard_cleanroom_protocol import ProtocolError, normalize_command


def kernel() -> ET.Element:
    return ET.parse(next((ROOT / "SUB_cleanroom_manual").glob("*.xseq"))).getroot()


def parameter(statement: ET.Element, name: str) -> ET.Element:
    return next(p for p in statement.findall("Parameter") if p.get("Name") == name)


def test_real_serialized_kernel_dispatches_all_commands_and_typed_receipts() -> None:
    assert audit_receipts(kernel())["round_trips"] == 159


@pytest.mark.parametrize("variable,field", [
    ("d_ActionWaitTimeoutMs", "wait_timeout_ms"),
    ("d_ActionMilliseconds", "milliseconds"),
    ("d_ChoiceIndex", "selected_index"),
])
def test_real_formatter_regression_to_decimal_integers_is_detected(variable: str, field: str) -> None:
    root = kernel()
    changed = 0
    for statement in root.findall("Statement"):
        if statement.get("Name") == "SetStrNum" and parameter(statement, "Number").get("VariableName") == variable:
            parameter(statement, "Precision").set("NumericValue", "9")
            changed += 1
    assert changed
    with pytest.raises(ProtocolError, match=field + " must be an integer"):
        audit_receipts(root)


@pytest.mark.parametrize("mutation", ["missing_wait", "wrong_wait_axis", "offset_query", "wrong_mode", "wrong_output", "missing_label"])
def test_serialized_movement_and_syntax_mutations_do_not_silently_pass(mutation: str) -> None:
    root = kernel()
    statements = root.findall("Statement")
    index = next(i for i, s in enumerate(statements) if s.get("Name") == "MoveStage")
    if mutation == "missing_wait":
        root.remove(statements[index + 1])
    elif mutation == "wrong_wait_axis":
        parameter(statements[index + 1], "AxisList [CSV Format]").set("StringValue", "Typo_X")
    elif mutation == "offset_query":
        for statement in statements:
            if statement.get("Name") == "QueryStage":
                parameter(statement, "Query").set("StringValue", "User offset")
    elif mutation == "wrong_mode":
        parameter(statements[index], "rel/abs").set("StringValue", "relative")
    elif mutation == "wrong_output":
        for statement in statements:
            if statement.get("Name") == "SetStrNum":
                parameter(statement, "String out").set("ValueType", "Constant")
    elif mutation == "missing_label":
        target = next(s for s in statements if s.get("Label") == "L_SendSuccess")
        target.set("Label", "renamed_success")
    with pytest.raises(ConformanceError):
        audit_receipts(root)


def compiled(statements: list[ET.Element], tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    root = ET.Element("Sequence")
    root.extend(statements)
    path = tmp_path / "probe.xseq"
    path.write_bytes(ET.tostring(root, encoding="utf-8", xml_declaration=True))
    monkeypatch.setattr(adapter, "_program_path", lambda _program_id: path)
    return "probe"


def test_compiled_optical_four_stage_snapshot_is_a_stage_list(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    statements = kernel().findall("Statement")
    queries = []
    for stage in ("Align_Z1", "Align_Y1", "Align_Z2", "Align_Y2"):
        queries.append(copy.deepcopy(next(s for s in statements if s.get("Name") == "QueryStage" and parameter(s, "Stage").get("StringValue") == stage)))
    program = compiled(queries, tmp_path, monkeypatch)
    result = adapter.advance(program, {}, {}, None)
    command = normalize_command(result["command"])
    assert command.payload == {"profile": "stage_list", "stages": "optical_4", "metadata": {}}


@pytest.mark.parametrize("mutation", ["missing_wait", "wrong_wait_axis", "sync_mode", "unknown_variable"])
def test_compiled_adapter_checks_motion_before_yielding(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mutation: str) -> None:
    statements = kernel().findall("Statement")
    index = next(i for i, s in enumerate(statements) if s.get("Name") == "MoveStage")
    move, wait = copy.deepcopy(statements[index]), copy.deepcopy(statements[index + 1])
    for name, value in (("Distance [um]", "1.125"), ("Velocity [um/s]", "250.125")):
        param = parameter(move, name)
        param.set("ValueType", "Constant")
        param.set("NumericValue", value)
    if mutation == "wrong_wait_axis":
        parameter(wait, "AxisList [CSV Format]").set("StringValue", "Align_Y2")
    elif mutation == "sync_mode":
        parameter(move, "Sync").set("StringValue", "Sync")
    elif mutation == "unknown_variable":
        parameter(move, "Distance [um]").set("ValueType", "Variable")
        parameter(move, "Distance [um]").set("VariableName", "typo_target")
    program = compiled([move] if mutation == "missing_wait" else [move, wait], tmp_path, monkeypatch)
    with pytest.raises(adapter.BytecodeError):
        adapter.advance(program, {}, {}, None)


@pytest.mark.parametrize("value", [0.5, -1, 2**32, float("nan"), float("inf")])
def test_compiled_delay_cannot_truncate_or_wrap_invalid_milliseconds(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, value: float) -> None:
    delay = copy.deepcopy(next(s for s in kernel().findall("Statement") if s.get("Name") == "Delay"))
    parameter(delay, "Wait time [ms]").set("ValueType", "Constant")
    parameter(delay, "Wait time [ms]").set("NumericValue", str(value))
    program = compiled([delay], tmp_path, monkeypatch)
    with pytest.raises(adapter.BytecodeError):
        adapter.advance(program, {}, {}, None)


@pytest.mark.parametrize("kind,payload", [
    ("delay", {"milliseconds": 2**32}),
    ("set_optics", {"settings": {"Exposure": 500.0}, "settle_ms": 2**32}),
])
def test_host_rejects_time_values_that_cannot_reach_yase_u32(kind: str, payload: dict) -> None:
    with pytest.raises(ProtocolError, match="U32 maximum"):
        normalize_command({"kind": kind, "payload": payload})


def test_host_rejects_finite_operands_whose_relative_endpoint_overflows() -> None:
    with pytest.raises(ProtocolError, match="computed target_position_um"):
        normalize_command({"kind": "move_stage", "payload": {
            "stage": "Align_Z1", "mode": "relative", "start_position_um": 1e308,
            "delta_um": 1e308, "velocity_um_s": 1000.0, "wait_timeout_ms": 0,
        }})
