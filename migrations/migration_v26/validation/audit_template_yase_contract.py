"""Independently audit the generated template against the deployed prototype.

This is a read-only checkout audit. It compares every generated statement and
ordered parameter signature with the current process-local ``prototypes.xml``;
the generator is deliberately not used as the source of truth for that check.
It also checks the fixed TMPython target, closed machine identifiers, exact
Goto labels, and stale or developer-local paths.

Passing this audit is repository evidence, not TestMaster commissioning.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
import sys
import xml.etree.ElementTree as ET
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

TEMPLATE_ROOT = Path(__file__).resolve().parents[1]
TOOLS_ROOT = Path(__file__).resolve().parent
REPOSITORY_ROOT = TEMPLATE_ROOT.parent
DEFAULT_PROTOTYPE = TEMPLATE_ROOT / "reference_data" / "deployed_statement_prototypes_2026-09-07.xml"
if str(TOOLS_ROOT) not in sys.path:
    # Isolated Python (-I) omits the script directory. Sibling audit modules
    # still belong to this copied toolset, so resolve that directory explicitly.
    sys.path.insert(0, str(TOOLS_ROOT))

INTERPRETER = "Python_310_PYTHON_AUTOMATION_INTERPRETER"
MODULE = "standard_cleanroom_host"
HOST_CLASS = "StandardCleanroomHost"
FIXED_CAMERA = "CAM_12"
FIXED_IMAGE_NAME = "python_vision_input.bmp"
if str(TEMPLATE_ROOT / "python_env") not in sys.path:
    sys.path.insert(0, str(TEMPLATE_ROOT / "python_env"))
from standard_cleanroom_kernel_config import STAGE_ALLOWLIST, KERNEL_NUMERIC_VALUES
STAGES = set(STAGE_ALLOWLIST)
ANALOG_LINES = {"cam_12_ExpTime", "Illu_Coax", "Illu_1", "Illu_2"}
PROHIBITED_XSEQ_TEXT = (
    "Python_310_ALIGNMENT_TEST",
    "Python_37_PYTHON_AUTOMATION_INTERPRETER",
    "#SM_PROCESS#\\Python",
    "Input JSON",
    "Result JSON",
)
ALLOWED_ABSOLUTE_PREFIXES = (
    "D:/TestMasterData/Process/Python_Automation",
    "D:/TestMasterData/data/Python_Automation",
    "D:/TestMasterData/config/Sequencer.ini",
)


class AuditFailure(RuntimeError):
    """Raised when a generated machine-facing contract is not proven."""


def _source_text(path: Path) -> str:
    if path.suffix.lower() == ".xseq":
        # Native YASE writes its declared ISO-8859-1, including Ã‚Âµ in library
        # help. Let the XML parser honor that declaration instead of UTF-8.
        return ET.tostring(ET.fromstring(path.read_bytes()), encoding="unicode")
    return path.read_text(encoding="utf-8")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _parameters(statement: ET.Element) -> list[ET.Element]:
    return list(statement.findall("./Parameter")) + list(statement.findall("./Parameters/Parameter"))


def _signature(statement: ET.Element) -> tuple[tuple[str, str, str], ...]:
    return tuple(
        (
            parameter.attrib.get("Name", ""),
            parameter.attrib.get("Type", ""),
            parameter.attrib.get("Direction", ""),
        )
        for parameter in _parameters(statement)
    )


def _parameter(statement: ET.Element, name: str) -> ET.Element:
    matches = [
        item for item in _parameters(statement) if item.attrib.get("Name") == name
    ]
    if len(matches) != 1:
        raise AuditFailure(
            f"{statement.attrib.get('Name')} requires exactly one {name!r} parameter"
        )
    return matches[0]


def _constant_text(statement: ET.Element, name: str) -> str:
    parameter = _parameter(statement, name)
    if parameter.attrib.get("ValueType") != "Constant":
        raise AuditFailure(f"{statement.attrib.get('Name')}.{name} is not constant")
    return parameter.attrib.get("StringValue", "")


def _prototype_contract(
    path: Path,
) -> dict[tuple[str, str], tuple[tuple[str, str, str], ...]]:
    if not path.is_file():
        raise AuditFailure(f"deployed prototype snapshot is unavailable: {path}")
    root = ET.parse(path).getroot()
    contract: dict[tuple[str, str], tuple[tuple[str, str, str], ...]] = {}
    for statement in root.findall("./Statement"):
        key = (statement.attrib.get("Library", ""), statement.attrib.get("Name", ""))
        signature = _signature(statement)
        previous = contract.setdefault(key, signature)
        if previous != signature:
            raise AuditFailure(f"prototype contains conflicting signatures for {key}")
    return contract


def _wrapper_paths() -> list[Path]:
    paths = sorted((TEMPLATE_ROOT / "SUB_cleanroom_manual").glob("*.xseq"))
    paths += sorted((TEMPLATE_ROOT / "SUB_cleanroom_vision_workflow").glob("*.xseq"))
    registry = json.loads((TEMPLATE_ROOT / "python_env/program_entries.json").read_text(encoding="utf-8"))
    expected = {item["entry_id"] for item in registry.get("entries", [])}
    if "standard_cleanroom_entries" in registry.get("registration_modules", []):
        source = ast.parse((TEMPLATE_ROOT / "python_env/standard_cleanroom_entries.py").read_text(encoding="utf-8"))
        declared = next(ast.literal_eval(node.value) for node in source.body
                        if isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and
                            target.id == "ENTRY_PROGRAMS" for target in node.targets))
        expected.update(declared)
    actual = {path.stem for path in paths}
    if not expected or actual != expected or len(actual) != len(paths):
        raise AuditFailure(f"wrapper inventory differs from registered programs; missing={sorted(expected-actual)}, unexpected={sorted(actual-expected)}")
    return paths


def _normalized_body(statements: Iterable[ET.Element], entry_id: str) -> str:
    body: list[dict[str, Any]] = []
    for statement in statements:
        row: dict[str, Any] = {
            "label": statement.attrib.get("Label", ""),
            "library": statement.attrib.get("Library", ""),
            "name": statement.attrib.get("Name", ""),
            "parameters": [],
        }
        for parameter in _parameters(statement):
            value = {
                key: parameter.attrib.get(key, "")
                for key in (
                    "Name",
                    "Type",
                    "Direction",
                    "ValueType",
                    "NumericValue",
                    "StringValue",
                    "VariableName",
                )
            }
            value["StringValue"] = value["StringValue"].replace(entry_id, "<ENTRY_ID>")
            row["parameters"].append(value)
        body.append(row)
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _assert_output_bindings(statement: ET.Element, path: Path) -> None:
    for parameter in _parameters(statement):
        direction = parameter.attrib.get("Direction")
        value_type = parameter.attrib.get("ValueType")
        if direction == "Output" and value_type != "Variable":
            raise AuditFailure(
                f"{path.name}: output {statement.attrib.get('Name')}::"
                f"{parameter.attrib.get('Name')} is not variable-bound"
            )
        if direction == "Input" and value_type not in {"Constant", "Variable"}:
            raise AuditFailure(
                f"{path.name}: input {statement.attrib.get('Name')}::"
                f"{parameter.attrib.get('Name')} has invalid ValueType {value_type!r}"
            )


def _assert_host_source() -> None:
    source = TEMPLATE_ROOT / "python_env" / f"{MODULE}.py"
    if not source.is_file():
        raise AuditFailure(f"bare TMPython module is missing: {source}")
    tree = ast.parse(source.read_text(encoding="utf-8"), filename=str(source))
    classes = {node.name for node in ast.walk(tree) if isinstance(node, ast.ClassDef)}
    if HOST_CLASS not in classes:
        raise AuditFailure(
            f"TMPython class {HOST_CLASS!r} is missing from {source.name}"
        )


def _assert_no_stale_paths(paths: Sequence[Path]) -> None:
    # Split the deny-listed name so the auditor does not match its own source.
    old_name = "standard " + "cleanroom code"
    for path in TEMPLATE_ROOT.rglob("*"):
        if not path.is_file() or path.suffix.lower() not in {
            ".py",
            ".md",
            ".json",
            ".xseq",
        }:
            continue
        try:
            text = _source_text(path)
        except UnicodeDecodeError:
            continue
        if old_name in text:
            raise AuditFailure(
                f"old folder name remains in {path.relative_to(TEMPLATE_ROOT)}"
            )

    runtime_paths = list(paths)
    runtime_paths += list((TEMPLATE_ROOT / "python_env").glob("*.py"))
    runtime_paths += list((TEMPLATE_ROOT / "reference_data/compiled_program_sources").rglob("*.xseq"))
    drive_pattern = re.compile(r"[A-Za-z]:/[^\"<&\s}]*")
    for path in runtime_paths:
        text = _source_text(path)
        if re.search(r"C:[/\\]Users[/\\]", text, flags=re.IGNORECASE):
            raise AuditFailure(
                f"developer-local path remains in {path.relative_to(TEMPLATE_ROOT)}"
            )
        for value in drive_pattern.findall(text):
            normalized = value.rstrip("\\")
            if not normalized.startswith(ALLOWED_ABSOLUTE_PREFIXES):
                raise AuditFailure(
                    f"unapproved absolute path {normalized!r} in {path.relative_to(TEMPLATE_ROOT)}"
                )


def audit(prototype_path: Path) -> dict[str, Any]:
    contract = _prototype_contract(prototype_path)
    prototype_root = ET.parse(prototype_path).getroot()
    move_prototype = next(item for item in prototype_root.findall('Statement') if item.get('Name') == 'MoveStage')
    installed_stages = set(_parameter(move_prototype, 'Stage').get('EnumStrings', '').split(','))
    if STAGES != installed_stages:
        raise AuditFailure('kernel axis registry differs from the captured installed stage enumeration')
    paths = _wrapper_paths()
    _assert_host_source()
    _assert_no_stale_paths(paths)

    body_hashes: set[str] = set()
    used_statements: set[tuple[str, str]] = set()
    counts: dict[str, int] = {}
    for path in paths:
        text = _source_text(path)
        for prohibited in PROHIBITED_XSEQ_TEXT:
            if prohibited in text:
                raise AuditFailure(
                    f"{path.name} contains prohibited text {prohibited!r}"
                )
        if (
            "Generated by template yase cleanroom/tools/generate_standard_cleanroom_yase.py"
            not in text
        ):
            raise AuditFailure(f"{path.name} contains stale generator history")

        root = ET.fromstring(text)
        statements = list(root.findall(".//Statement"))
        body = _normalized_body(statements, path.stem)
        body_hashes.add(hashlib.sha256(body.encode("utf-8")).hexdigest())

        labels = {
            item.attrib.get("Label", "")
            for item in statements
            if item.attrib.get("Label")
        }
        for statement in statements:
            key = (
                statement.attrib.get("Library", ""),
                statement.attrib.get("Name", ""),
            )
            used_statements.add(key)
            if key not in contract:
                raise AuditFailure(
                    f"{path.name}: statement {key} is absent from prototypes.xml"
                )
            if _signature(statement) != contract[key]:
                raise AuditFailure(
                    f"{path.name}: signature mismatch for {key}: "
                    f"{_signature(statement)!r} != {contract[key]!r}"
                )
            _assert_output_bindings(statement, path)
            counts[key[1]] = counts.get(key[1], 0) + 1
            if key == ("XSEQFlowControl", "Goto"):
                target = _constant_text(statement, "Label")
                if target not in labels:
                    raise AuditFailure(
                        f"{path.name}: Goto target {target!r} does not exist"
                    )

        python_calls = [
            item
            for item in statements
            if item.attrib.get("Name") == "TMPython_ExecuteScript"
        ]
        if len(python_calls) != 1:
            raise AuditFailure(
                f"{path.name}: expected one TMPython call, found {len(python_calls)}"
            )
        python_call = python_calls[0]
        expected = {
            "Interpreter": INTERPRETER,
            "Module": MODULE,
            "Class": HOST_CLASS,
        }
        for name, value in expected.items():
            if _constant_text(python_call, name) != value:
                raise AuditFailure(f"{path.name}: wrong TMPython {name}")
        if _parameter(python_call, "ParamIn").attrib.get("ValueType") != "Variable":
            raise AuditFailure(f"{path.name}: ParamIn is not a variable")
        if _parameter(python_call, "ParamOut").attrib.get("ValueType") != "Variable":
            raise AuditFailure(f"{path.name}: ParamOut is not a variable")

        move_stages = {
            _constant_text(item, "Stage")
            for item in statements
            if item.attrib.get("Name") == "MoveStage"
        }
        query_stages = {
            _constant_text(item, "Stage")
            for item in statements
            if item.attrib.get("Name") == "QueryStage"
        }
        wait_stages = {
            _constant_text(item, "AxisList [CSV Format]")
            for item in statements
            if item.attrib.get("Name") == "SEQ::SUB_SYS_AxisWaitFinishList"
        }
        if move_stages != STAGES or query_stages != STAGES or wait_stages != STAGES:
            raise AuditFailure(
                f"{path.name}: stage branches do not cover the configured stage set"
            )

        analog_reads = {
            _constant_text(item, "Analog Line")
            for item in statements
            if item.attrib.get("Name") == "GetAnalogOut"
        }
        analog_writes = {
            _constant_text(item, "Analog Line")
            for item in statements
            if item.attrib.get("Name") == "SetAnalogOut"
        }
        if analog_reads != ANALOG_LINES or analog_writes != ANALOG_LINES:
            raise AuditFailure(
                f"{path.name}: analog branches are not the fixed four-line set"
            )

        numerics = {
            _constant_text(item, "Name")
            for item in statements
            if item.attrib.get("Name") == "GetNumVar"
        }
        if numerics:
            raise AuditFailure(f"{path.name}: external numeric variables remain: {sorted(numerics)}")
        for name, expected_value in KERNEL_NUMERIC_VALUES.items():
            marker = next((i for i, item in enumerate(statements) if item.get("Label") == f"L_SystemNumeric_{name}"), None)
            if marker is None:
                raise AuditFailure(f"{path.name}: missing kernel numeric {name}")
            assignment = statements[marker + 1]
            if assignment.get("Name") != "set" or float(_parameter(assignment, "Value").get("NumericValue")) != expected_value:
                raise AuditFailure(f"{path.name}: kernel numeric {name} differs from configuration")


        for item in statements:
            if (
                item.attrib.get("Name") == "Grab"
                and _constant_text(item, "Camera") != FIXED_CAMERA
            ):
                raise AuditFailure(f"{path.name}: capture does not use {FIXED_CAMERA}")
            if item.attrib.get("Name") == "IMAQWriteFile":
                if _constant_text(item, "FileName") != FIXED_IMAGE_NAME:
                    raise AuditFailure(
                        f"{path.name}: image filename is not the verified relative BMP name"
                    )
                if _constant_text(item, "FileType") != "BMP":
                    raise AuditFailure(f"{path.name}: image file type is not BMP")

    if len(body_hashes) != 1:
        raise AuditFailure(
            f"generated wrappers have {len(body_hashes)} executable bodies"
        )

    # Exercise actual serialized dispatch and receipt formatting. The semantic
    # VM alone cannot expose an incorrect SetStrNum precision in real XML.
    from offline_kernel_conformance import audit_receipts

    receipt_audit = audit_receipts(paths[0])

    return {
        "status": "passed",
        "wrapper_count": len(paths),
        "normalized_body_sha256": next(iter(body_hashes)),
        "prototype_path": str(prototype_path.resolve()),
        "prototype_sha256": _sha256(prototype_path),
        "statement_contracts_checked": len(used_statements),
        "serialized_receipt_conformance": receipt_audit,
        "tmpython_target": f"{MODULE}.{HOST_CLASS}",
        "interpreter": INTERPRETER,
        "fixed_stage_count": len(STAGES),
        "external_numeric_reads": 0,
        "kernel_numeric_count": len(KERNEL_NUMERIC_VALUES),
        "fixed_analog_count": len(ANALOG_LINES),
        "fixed_camera": FIXED_CAMERA,
        "fixed_image_name": FIXED_IMAGE_NAME,
        "machine_registration_still_required": [
            "global JSON statement path",
            "TMPython interpreter installation",
            "system axis-wait subsequence",
            "live stage and I/O mappings",
        ],
    }


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prototype", type=Path, default=DEFAULT_PROTOTYPE)
    return parser.parse_args(argv)


def main(argv: Sequence[str] = ()) -> int:
    args = parse_args(argv)
    try:
        result = audit(args.prototype)
    except (AuditFailure, ET.ParseError, OSError, ValueError) as exc:
        print(json.dumps({"status": "failed", "error": str(exc)}, indent=2))
        return 1
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
