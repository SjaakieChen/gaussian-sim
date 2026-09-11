"""Offline conformance tests for the experimental universal YASE wrappers."""

from __future__ import annotations

import importlib.util
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GENERATOR_PATH = ROOT / "tools" / "generate_standard_cleanroom_yase.py"
SPEC = importlib.util.spec_from_file_location(
    "generate_standard_cleanroom_yase", GENERATOR_PATH
)
assert SPEC is not None and SPEC.loader is not None
generator = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(generator)


def _root(path: Path) -> ET.Element:
    return ET.fromstring(path.read_bytes().decode("iso-8859-1"))


def _parameters(node: ET.Element) -> dict[str, ET.Element]:
    return {item.attrib["Name"]: item for item in node.findall("Parameter")}


def _signature(path: Path) -> tuple[object, ...]:
    """Normalize the one allowed executable difference: literal entry_id."""

    entry_id = path.stem
    result: list[object] = []
    for node in _root(path).findall("Statement"):
        statement_signature: list[object] = [
            node.attrib.get("Label", ""),
            node.attrib.get("Name", ""),
            node.attrib.get("Library", ""),
            node.attrib.get("Editable", ""),
        ]
        for item in node.findall("Parameter"):
            attrs = dict(item.attrib)
            for key, value in tuple(attrs.items()):
                attrs[key] = value.replace(entry_id, "<ENTRY_ID>")
            statement_signature.append(tuple(sorted(attrs.items())))
        result.append(tuple(statement_signature))
    return tuple(result)


def test_exact_active_entry_inventory_and_generated_bytes() -> None:
    expected = set(generator.generated_paths())
    discovered = set((ROOT / "SUB_cleanroom_manual").glob("*.xseq")) | set(
        (ROOT / "SUB_cleanroom_vision_workflow").glob("*.xseq")
    )
    assert len(expected) == 14
    assert len(generator.WORKFLOW_ENTRY_FILES) == 4
    assert len(generator.MANUAL_ENTRY_FILES) == 10
    assert ROOT / "SUB_cleanroom_manual/SUB_CalibratePlate.xseq" in expected
    assert discovered == expected

    for path in expected:
        expected_text = generator.render_sequence(path)
        generator.validate_sequence(expected_text)
        assert path.read_bytes() == expected_text.encode("iso-8859-1")


def test_native_encoding_help_and_editor_flags_are_emitted_without_yase_save() -> None:
    text = generator.build_sequence("SUB_CleanroomCameraOnly_To_2.1")
    raw = text.encode("iso-8859-1")
    assert b"\xb5" in raw  # The deployed library's micrometre help is Latin-1.
    assert b"\xc2\xb5" not in raw
    assert b"\n" not in raw.replace(b"\r\n", b"")
    root = ET.fromstring(raw)
    prototypes = ET.fromstring((ROOT / "reference_data/deployed_statement_prototypes_2026-09-07.xml").read_bytes())
    metadata = {(node.get("Library"), node.get("Name")): node for node in prototypes.findall("Statement")}
    for row in root.findall("Statement"):
        prototype = metadata[row.get("Library"), row.get("Name")]
        assert row.get("Editable") == prototype.get("Editable")
        descriptions = {node.get("Name"): node.get("Description", "") for node in prototype.findall("Parameter")}
        assert all(node.get("Description") == descriptions[node.get("Name")] for node in row.findall("Parameter"))
    precision = next(node for node in root.findall(".//Parameter") if node.get("Name") == "Precision")
    assert precision.get("NumericValue") == "9.0"
    assert precision.get("StringValue") == "9"


def test_regeneration_preserves_operator_folds_custom_help_and_history(tmp_path) -> None:
    path = tmp_path / "SUB_CleanroomCameraOnly_To_2.1.xseq"
    root = ET.fromstring(generator.build_sequence(path.stem))
    root.find("Shrink").set("Collapsed", "false")
    root.find("Statement/Parameter").set("Description", "Operator note with µ")
    ET.SubElement(root.find("History"), "Entry").text = "Saved in the editor by the operator"
    path.write_bytes(b'<?xml version="1.0" encoding="ISO-8859-1"?>\n' + ET.tostring(root, encoding="iso-8859-1", xml_declaration=False))
    rendered = generator.render_sequence(path)
    rebuilt = ET.fromstring(rendered)
    assert rebuilt.find("Shrink").get("Collapsed") == "false"
    assert rebuilt.find("Statement/Parameter").get("Description") == "Operator note with µ"
    assert rebuilt.find("History").findall("Entry")[-1].text == "Saved in the editor by the operator"
    path.write_bytes(rendered.encode("iso-8859-1"))
    assert generator.render_sequence(path) == rendered


def test_serialization_check_ignores_save_formatting_but_detects_program_changes() -> None:
    text = generator.build_sequence("SUB_CleanroomCameraOnly_To_2.1")
    resaved = text.replace("\r\n", "\n").replace('NumericValue="6.0"', 'NumericValue="6"')
    assert generator.xml_signature(text) == generator.xml_signature(resaved.encode("iso-8859-1"))
    altered = resaved.replace('VariableName="s_EntryInputJson"', 'VariableName="wrong_input"', 1)
    assert generator.xml_signature(text) != generator.xml_signature(altered)


def test_all_wrappers_have_one_canonical_executable_body() -> None:
    signatures = {_signature(path) for path in generator.generated_paths()}
    assert len(signatures) == 1
    assert len(next(iter(signatures))) > 100

    for path in generator.generated_paths():
        statements = _root(path).findall("Statement")
        entry_id_writes = [
            node
            for node in statements
            if node.attrib.get("Name") == "SetString"
            and _parameters(node)["String out"].attrib.get("VariableName")
            == "s_EntryId"
        ]
        assert len(entry_id_writes) == 1
        assert (
            _parameters(entry_id_writes[0])["String 1"].attrib["StringValue"]
            == path.stem
        )

        constants = [
            item.attrib.get("StringValue", "")
            for node in statements
            for item in node.findall("Parameter")
            if item.attrib.get("ValueType") == "Constant"
        ]
        # One prefix starts the request; the success and failed-after-effect
        # receipt paths each construct their own complete observation.
        assert constants.count('{"schema_version":1,"entry_id":"') == 3


def test_native_shrink_sections_cover_unchanged_executable_rows() -> None:
    # Historical YASE saves use empty Shrink siblings; Size counts the following
    # editor rows, not XML descendants (3f3102e:yase_process/MAIN_PROCESS.xseq).
    def check_sections(root: ET.Element) -> list[ET.Element]:
        rows = list(root)
        shrinks = root.findall("Shrink")
        assert len(shrinks) == len(generator.EDITOR_SECTIONS) == 22
        assert root.findall(".//Shrink") == shrinks

        covered: list[ET.Element] = []
        for number, (shrink, (label, title)) in enumerate(
            zip(shrinks, generator.EDITOR_SECTIONS), start=1
        ):
            assert len(shrink) == 0
            assert not (shrink.text or "").strip()
            size = int(shrink.attrib["Size"])
            assert size > 0
            assert shrink.attrib["Collapsed"] in {"true", "false"}
            assert {key: value for key, value in shrink.attrib.items() if key != "Collapsed"} == {
                "Comment": f"{number:02d}. {title}",
                "Size": str(size),
            }
            start = rows.index(shrink) + 1
            section = rows[start : start + size]
            assert len(section) == size
            assert all(row.tag == "Statement" for row in section)
            assert section[0].attrib["Label"] == label
            covered.extend(section)

        assert covered == root.findall("Statement")
        return covered

    for path in generator.generated_paths():
        generated = ET.fromstring(generator.build_sequence(path.stem))
        assert all(node.get("Collapsed") == "true" for node in generated.findall("Shrink"))
        covered = check_sections(generated)
        # Ignore only inter-row whitespace; preserve every statement, parameter,
        # label and literal value, including their original execution order.
        for node in covered:
            node.tail = None
        assert [ET.tostring(node) for node in covered] == [
            ET.tostring(ET.fromstring(text))
            for text in generator.build_statements(path.stem)
        ]

        # YASE-resaved files can retain editor metadata and numeric formatting
        # different from the generator. Their sections must cover their own
        # existing statements without requiring those older bytes to change.
        check_sections(_root(path))


def test_tmpython_and_callable_interfaces_are_exact() -> None:
    root = _root(generator.generated_paths()[0])
    statements = root.findall("Statement")
    calls = [
        node
        for node in statements
        if node.attrib.get("Name") == "TMPython_ExecuteScript"
    ]
    assert len(calls) == 1
    params = _parameters(calls[0])
    assert list(params) == ["Interpreter", "Module", "Class", "ParamIn", "ParamOut"]
    assert {key: value for key, value in params["Interpreter"].attrib.items() if key != "Description"} == {
        "Name": "Interpreter",
        "Type": "String",
        "Direction": "Input",
        "ValueType": "Constant",
        "NumericValue": "0.0",
        "StringValue": "Python_310_PYTHON_AUTOMATION_INTERPRETER",
    }
    assert params["Module"].attrib["StringValue"] == "standard_cleanroom_host"
    assert params["Class"].attrib["StringValue"] == "StandardCleanroomHost"
    assert params["ParamIn"].attrib["ValueType"] == "Variable"
    assert params["ParamIn"].attrib["VariableName"] == "s_PythonInputJson"
    assert params["ParamOut"].attrib["ValueType"] == "Variable"
    assert params["ParamOut"].attrib["VariableName"] == "s_PythonResultJson"

    declared = [
        node
        for node in statements
        if node.attrib.get("Name") in {"DeclareStrParam", "DeclareNumParam"}
    ]
    assert len(declared) == 1
    assert [_parameters(node)["Name"].attrib["StringValue"] for node in declared] == [
        "Program arguments (JSON)",
    ]
    assert _parameters(declared[0])["Default value"].attrib["StringValue"] == "{}"
    assert _parameters(declared[0])["Value"].attrib["VariableName"] == "s_EntryInputJson"

    returns = {
        _parameters(node)["Name"].attrib["StringValue"]: node.attrib["Name"]
        for node in statements
        if node.attrib.get("Name") in {"ReturnNumParam", "ReturnStrParam"}
    }
    assert returns == {"ErrorType": "ReturnNumParam", "ErrorMessage": "ReturnStrParam"}


def test_closed_protocol_vocabulary_and_payload_paths() -> None:
    root = _root(generator.generated_paths()[0])
    statements = root.findall("Statement")
    branch_values = {
        _parameters(node)["String2"].attrib.get("StringValue")
        for node in statements
        if node.attrib.get("Name") == "ifstring"
    }
    assert set(generator.ACTION_CONTRACT) <= branch_values
    assert {
        "fiducial_status",
        "kernel_numeric",
        "single_stage",
        "stage_list",
    } <= branch_values
    assert {"all_10", "optical_4", "Absolute", "Relative"} <= branch_values
    assert set(generator.STAGES) <= branch_values
    assert set(generator.KERNEL_NUMERIC_NAMES) <= branch_values

    json_paths = {
        _parameters(node)["Path"].attrib["StringValue"]
        for node in statements
        if node.attrib.get("Name", "").startswith("JSON_GetFieldValue")
    }
    required_paths = {
        "schema_version",
        "status",
        "session_id",
        "turn",
        "action_id",
        "ui.text",
        "command.kind",
        "command.payload.stage",
        "command.payload.target_um",
        "command.payload.mode",
        "command.payload.velocity_um_s",
        "command.payload.wait_timeout_ms",
        "command.payload.variable",
        "command.payload.settle_ms",
        "command.payload.camera",
        "command.payload.filename",
        "command.payload.bracket_pose",
        "command.payload.pose_stages",
        "command.payload.setting_lines",
        "command.payload.milliseconds",
        "command.payload.text",
        "command.payload.title",
        "command.payload.option_1",
        "command.payload.option_2",
        "summary_text",
        "error_type",
        "error_message",
    }
    assert required_paths <= json_paths

    constant_strings = "\n".join(
        item.attrib.get("StringValue", "")
        for node in statements
        for item in node.findall("Parameter")
        if item.attrib.get("ValueType") == "Constant"
    )
    assert '","entry_input":' in constant_strings
    assert 'Replay' not in constant_strings
    assert '"outcome":"failed_after_effect"' in constant_strings
    assert '"settings":{' in constant_strings
    assert '"last_change_times":{' in constant_strings
    assert '"after_pose":{' in constant_strings
    assert generator.IMAGE_PATH in constant_strings


def test_initial_request_passes_program_json_as_an_object_without_quoting() -> None:
    arguments = {"label": 'quoted "name"', "nested": {"count": 2, "enabled": True}}
    variables = {"s_EntryId": "ExampleProgram", "s_EntryInputJson": json.dumps(arguments)}
    for text in generator.initial_request():
        row = ET.fromstring(text)
        assert row.get("Name") == "SetString"
        params = _parameters(row)

        def value(name: str) -> str:
            param = params[name]
            return (variables[param.get("VariableName")]
                    if param.get("ValueType") == "Variable" else param.get("StringValue", ""))

        variables[params["String out"].get("VariableName")] = value("String 1") + value("String 2")
    assert json.loads(variables["s_PythonInputJson"]) == {
        "schema_version": 1, "entry_id": "ExampleProgram",
        "entry_input": arguments, "observation": None,
    }


def test_custom_python_entry_uses_the_same_native_wrapper_without_inventory_changes(tmp_path) -> None:
    inventory = generator.generated_paths()
    path = tmp_path / "custom" / "SUB_DemoVisionPushSquare.xseq"
    assert generator.generate_wrapper(path.stem, path) == path
    generator.generate_wrapper(path.stem, path, check=True)
    assert generator.generated_paths() == inventory
    assert len(inventory) == 14
    assert _signature(path) == _signature(inventory[0])
    assert b"\n" not in path.read_bytes().replace(b"\r\n", b"")


def test_preflight_compares_kernel_execution_without_rejecting_editor_metadata(monkeypatch, tmp_path) -> None:
    monkeypatch.syspath_prepend(str(ROOT / "python_env"))
    import cleanroom_preflight_check as preflight

    template = tmp_path / (preflight.STANDARD_ADAPTER_TEMPLATE + ".xseq")
    generator.generate_wrapper(template.stem, template)
    monkeypatch.setattr(preflight, "default_manual_dir", lambda: tmp_path)
    other = tmp_path / "SUB_AnotherProgram.xseq"
    root = ET.fromstring(generator.build_sequence(other.stem))
    root.find("Shrink").set("Collapsed", "false")
    ET.SubElement(root.find("History"), "Entry").text = "Operator save"
    root.find("Statement/Parameter").set("Description", "Operator help")
    rendered = ET.tostring(root, encoding="unicode")
    results = preflight.check_standard_adapter_xseq(other, rendered)
    assert all(result.status == "ok" for result in results), results
    altered = rendered.replace('VariableName="s_EntryInputJson"', 'VariableName="wrong_input"', 1)
    assert any(result.status == "fail" for result in preflight.check_standard_adapter_xseq(other, altered))


def test_machine_identifiers_are_literal_and_statement_shapes_are_fixed() -> None:
    root = _root(generator.generated_paths()[0])
    statements = root.findall("Statement")
    names = [node.attrib.get("Name") for node in statements]
    assert names.count("Grab") == 1
    assert names.count("IMAQWriteFile") == 1
    assert names.count("DisplayExtdSelectionDialog") == 1
    assert names.count("MoveStage") == len(generator.STAGES) * 2

    label_indexes = {
        node.attrib["Label"]: index
        for index, node in enumerate(statements)
        if node.attrib.get("Label")
    }
    optics_slice = statements[
        label_indexes["L_SetOptics"] : label_indexes["L_CaptureFrame"]
    ]
    optics_names = [node.attrib.get("Name") for node in optics_slice]
    optics_delay = optics_names.index("Delay")
    set_indexes = [
        index for index, name in enumerate(optics_names) if name == "SetAnalogOut"
    ]
    get_indexes = [
        index for index, name in enumerate(optics_names) if name == "GetAnalogOut"
    ]
    assert len(set_indexes) == 4
    assert len(get_indexes) == 4
    assert max(set_indexes) < optics_delay < min(get_indexes)
    assert {key: value for key, value in _parameters(optics_slice[optics_delay])["Wait time [ms]"].attrib.items()
            if key != "Description"} == {
        "Name": "Wait time [ms]",
        "Type": "U32",
        "Direction": "Input",
        "ValueType": "Variable",
        "VariableName": "d_OpticsSettleMs",
    }

    capture_slice = statements[
        label_indexes["L_CaptureFrame"] : label_indexes["L_Delay"]
    ]
    capture_names = [node.attrib.get("Name") for node in capture_slice]
    capture_grab = capture_names.index("Grab")
    capture_setting_reads = [
        index for index, name in enumerate(capture_names) if name == "GetAnalogOut"
    ]
    capture_pose_reads = [
        index for index, name in enumerate(capture_names) if name == "QueryStage"
    ]
    assert capture_names.count("Grab") == 1
    assert capture_names.count("IMAQWriteFile") == 1
    assert len(capture_setting_reads) == 4
    assert len(capture_pose_reads) == len(generator.STAGE_LIST_PROFILES["all_10"]) + len(
        generator.OPTICAL_STAGES
    )
    assert max(capture_setting_reads) < capture_grab < min(capture_pose_reads)

    branch_literals = {
        _parameters(node)["String2"].attrib.get("StringValue")
        for node in capture_slice
        if node.attrib.get("Name") == "ifstring"
    }
    assert {
        "CAM_12",
        "python_vision_input.bmp",
        "none",
        "fixed_4",
        "all_10",
        "optical_4",
    } <= branch_literals

    for index, node in enumerate(statements):
        name = node.attrib.get("Name")
        params = _parameters(node)
        if name in {"QueryStage", "MoveStage"}:
            stage = params["Stage"]
            assert stage.attrib["ValueType"] == "Constant"
            assert stage.attrib["StringValue"] in generator.STAGES
        if name == "SEQ::SUB_SYS_AxisWaitFinishList":
            axis = params["AxisList [CSV Format]"]
            assert axis.attrib["ValueType"] == "Constant"
            assert axis.attrib["StringValue"] in generator.STAGES
        if name in {"GetAnalogOut", "SetAnalogOut"}:
            line = params["Analog Line"]
            assert line.attrib["ValueType"] == "Constant"
            assert line.attrib["StringValue"] in generator.ANALOG_LINES
        if name == "SetAnalogOut":
            assert node.attrib["Library"] == "IO"
            assert [
                (item.attrib["Name"], item.attrib["Type"], item.attrib["Direction"])
                for item in node.findall("Parameter")
            ] == [
                ("Analog Line", "String", "Input"),
                ("Value", "DBL", "Input"),
                ("LastChangeTime", "DBL", "Output"),
            ]
            assert params["LastChangeTime"].attrib["ValueType"] == "Variable"
        if name == "Grab":
            assert params["Camera"].attrib["ValueType"] == "Constant"
            assert params["Camera"].attrib["StringValue"] == "CAM_12"
        if name == "IMAQWriteFile":
            assert params["FileName"].attrib["ValueType"] == "Constant"
            assert params["FileName"].attrib["StringValue"] == "python_vision_input.bmp"
            assert params["FileType"].attrib["StringValue"] == "BMP"
        if name == "MoveStage":
            # Exact active ordering: move -> axis wait -> timeout branch -> fresh readback.
            assert names[index + 1 : index + 5] == [
                "SEQ::SUB_SYS_AxisWaitFinishList",
                "ifnum",
                "Goto",
                "QueryStage",
            ]
            stage = params["Stage"].attrib["StringValue"]
            assert (
                _parameters(statements[index + 1])["AxisList [CSV Format]"].attrib[
                    "StringValue"
                ]
                == stage
            )
            assert (
                _parameters(statements[index + 4])["Stage"].attrib["StringValue"]
                == stage
            )

    numeric_reads = [
        node for node in statements if node.attrib.get("Name") == "GetNumVar"
    ]
    assert numeric_reads == []
    for name, expected in generator.KERNEL_NUMERIC_VALUES.items():
        assignment = statements[label_indexes[f"L_SystemNumeric_{name}"] + 1]
        assert assignment.get("Name") == "set"
        assert float(_parameters(assignment)["Value"].get("NumericValue")) == expected


def test_no_banned_or_unapproved_machine_fields() -> None:
    forbidden = (
        "Python_310_ALIGNMENT_TEST",
        "Python_37_PYTHON_AUTOMATION_INTERPRETER",
        "#SM_PROCESS#\\Python",
        "Input JSON",
        "Result JSON",
        "universal_yase_host",
    )
    safe_token = re.compile(r"^[A-Za-z0-9_.:-]+$")
    assert safe_token.fullmatch("session-1.action:2")

    for path in generator.generated_paths():
        raw = path.read_bytes()
        assert raw.startswith(b'<?xml version="1.0" encoding="ISO-8859-1"?>')
        text = raw.decode("iso-8859-1")
        assert all(term not in text for term in forbidden)
        assert "@L_" not in text
        generator.validate_sequence(text)

        root = ET.fromstring(text)
        labels = {
            node.attrib["Label"]
            for node in root.findall("Statement")
            if node.attrib.get("Label")
        }
        targets = {
            _parameters(node)["Label"].attrib["StringValue"]
            for node in root.findall("Statement")
            if node.attrib.get("Name") == "Goto"
        }
        assert targets <= labels
