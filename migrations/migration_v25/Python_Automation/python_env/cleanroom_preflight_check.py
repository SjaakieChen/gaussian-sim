"""Read-only cleanroom deployment preflight checks."""

from __future__ import annotations

import argparse
import ast
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal
from functools import lru_cache
from html import unescape
import importlib.util
import json
from pathlib import Path
import re
import sys
from typing import Any, Sequence
import xml.etree.ElementTree as ET


EXPECTED_WORKFLOW_FILES = {
    "SUB_CleanroomCalibrateBall1_At_1.1_ReadOnly.xseq",
    "SUB_CleanroomCalibrateBall2_At_5.1_ReadOnly.xseq",
    "SUB_CleanroomCombinedWorkflow_Guarded.xseq",
    "SUB_CleanroomOpticalAlignment_Guarded.xseq",
}
# Manually-invoked utility sequences: autofocus, camera-only moves, manual
# position save, guarded safe positioning, and saved-position utilities
# -- kept apart from the automatic vision workflow entry points above.
EXPECTED_MANUAL_FILES = {
    "SUB_CleanroomManualSavePosition_ReadOnly.xseq",
    "SUB_CleanroomMoveToPosition_1.0.xseq",
    "SUB_CleanroomMoveToPosition_5.0.xseq",
    "SUB_CleanroomCameraOnly_To_1.1.xseq",
    "SUB_CleanroomCameraOnly_To_2.1.xseq",
    "SUB_CleanroomCameraOnly_To_5.1.xseq",
    "SUB_CleanroomCameraOnly_To_6.1.xseq",
    "SUB_CleanroomAutofocus_Guarded.xseq",
    "SUB_CleanroomMoveBothBallsToSafePosition_Guarded.xseq",
}

STANDARD_ADAPTER_TAG = "standard_cleanroom_experimental_entry"
STANDARD_ADAPTER_HOST = "standard_cleanroom_host"
STANDARD_ADAPTER_TEMPLATE = "SUB_CleanroomCameraOnly_To_2.1"

INTERPRETER = "Python_310_PYTHON_AUTOMATION_INTERPRETER"
FORBIDDEN_TERMS = (
    "@L_",
    "Python_37",
    "Python_310_ALIGNMENT_TEST",
    "Input JSON",
    "Result JSON",
    "#SM_PROCESS#",
    "DisplayExtdSelectionDialog",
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
    "DeclareNumParam": (
        "XSEQDefinition",
        (("Name", "String", "Input"), ("Default value", "DBL", "Input"), ("Value", "DBL", "Output")),
    ),
    "DeclareStrParam": (
        "XSEQDefinition",
        (("Name", "String", "Input"), ("Default value", "String", "Input"), ("Value", "String", "Output")),
    ),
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
CANONICAL_CAPTURE_IDS = {
    "2.1.1R", "2.1.1B", "2.1.2R", "2.1.2B", "2.2.1",
    "3.1.1R", "3.1.1B", "3.1.2R", "3.1.2B",
    "4.1.1R", "4.1.1B", "4.1.2R", "4.1.2B", "4.1.3R", "4.1.4B",
    "6.1.1R", "6.1.1B", "6.1.2R", "6.1.2B", "6.2.1",
    "7.1.1R", "7.1.1B", "7.1.2R", "7.1.2B",
    "8.1.1R", "8.1.1B", "8.1.2R", "8.1.2B", "8.1.3R", "8.1.4B",
}
CANONICAL_STORED_POSITION_IDS = {"1.1", "2.1", "2.2", "3.1", "4.1", "5.1", "6.1", "6.2", "7.1", "8.1"}
SIMULATOR_CALIBRATION_SAVE_LABELS = {
    "simcal_operator_designated_startup_park_pose",
    "simcal_camera_plate_center",
    "simcal_camera_plate_image_left_edge_midpoint",
    "simcal_camera_plate_image_right_edge_midpoint",
    "simcal_camera_plate_image_top_edge_midpoint",
    "simcal_camera_plate_image_bottom_edge_midpoint",
    "simcal_tower1_bare_tool_head_plate_image_left_edge_midpoint",
    "simcal_tower1_bare_tool_head_plate_image_right_edge_midpoint",
    "simcal_tower1_bare_tool_head_plate_image_top_edge_midpoint",
    "simcal_tower1_bare_tool_head_plate_image_bottom_edge_midpoint",
    "simcal_tower2_bare_tool_head_plate_image_left_edge_midpoint",
    "simcal_tower2_bare_tool_head_plate_image_right_edge_midpoint",
    "simcal_tower2_bare_tool_head_plate_image_top_edge_midpoint",
    "simcal_tower2_bare_tool_head_plate_image_bottom_edge_midpoint",
    "simcal_fov_reference_ball_zoom_um_0",
    "simcal_fov_reference_ball_zoom_um_2000",
    "simcal_fov_reference_ball_zoom_um_4000",
    "simcal_fov_reference_ball_zoom_um_4500",
    "simcal_fov_reference_ball_zoom_um_6000",
}
EXPECTED_MANUAL_SAVE_LABELS = (
    CANONICAL_CAPTURE_IDS
    | {"1.0", "1.1", "5.0", "5.1", "9.0"}
    | SIMULATOR_CALIBRATION_SAVE_LABELS
)
BLACK_GEOMETRY_CAPTURE_IDS = {
    "3.1.1R", "3.1.1B", "3.1.2R", "3.1.2B",
    "4.1.1R", "4.1.1B", "4.1.2R", "4.1.2B", "4.1.3R",
    "7.1.1R", "7.1.1B", "7.1.2R", "7.1.2B",
    "8.1.1R", "8.1.1B", "8.1.2R", "8.1.2B", "8.1.3R",
}
EXPECTED_ACCEPTED_RUN_BLACK_SETTINGS = {
    "3.1.1R": (100000.0, 0.2, 0.0, 0.0), "3.1.1B": (100000.0, 0.2, 0.0, 0.0),
    "3.1.2R": (200000.0, 0.2, 0.0, 0.0), "3.1.2B": (200000.0, 0.2, 0.0, 0.0),
    "4.1.1R": (100000.0, 0.2, 0.0, 0.0), "4.1.1B": (100000.0, 0.2, 0.0, 0.0),
    "4.1.2R": (100000.0, 0.2, 0.0, 0.0), "4.1.2B": (100000.0, 0.2, 0.0, 0.0),
    "4.1.3R": (200000.0, 0.2, 0.0, 0.0),
    "7.1.1R": (100000.0, 0.2, 0.0, 0.0), "7.1.1B": (100000.0, 0.2, 0.0, 0.0),
    "7.1.2R": (200000.0, 0.2, 0.0, 0.0), "7.1.2B": (200000.0, 0.2, 0.0, 0.0),
    "8.1.1R": (100000.0, 0.2, 0.0, 0.0), "8.1.1B": (100000.0, 0.2, 0.0, 0.0),
    "8.1.2R": (100000.0, 0.2, 0.0, 0.0), "8.1.2B": (100000.0, 0.2, 0.0, 0.0),
    "8.1.3R": (200000.0, 0.2, 0.9, 0.9),
}
EXPECTED_CAPTURE_LIGHTING_SETTINGS = {
    "2.1.1R": (200000.0, 0.05, 0.0, 0.0), "2.1.1B": (200000.0, 0.05, 0.0, 0.0),
    "2.1.2R": (200000.0, 0.05, 0.0, 0.0), "2.1.2B": (200000.0, 0.05, 0.0, 0.0),
    "2.2.1": (10990.0, 0.9, 0.9, 0.9),
    **EXPECTED_ACCEPTED_RUN_BLACK_SETTINGS,
    "4.1.4B": (75005.0, 0.9, 0.0, 0.0),
    "6.1.1R": (200000.0, 0.05, 0.0, 0.0), "6.1.1B": (200000.0, 0.05, 0.0, 0.0),
    "6.1.2R": (200000.0, 0.05, 0.0, 0.0), "6.1.2B": (200000.0, 0.05, 0.0, 0.0),
    "6.2.1": (10990.0, 0.9, 0.9, 0.9),
    "8.1.4B": (75005.0, 0.9, 0.0, 0.0),
}
REMOVED_ROLE_NAMES = {
    "laser_rectangle_sideview",
    "trench_bottom_floor",
    "laser_reference",
    "laser_side_top_edge",
    "laser_side_surface_edge",
    "laser_side_end_edge",
    "trench_left_edge_sideview",
}
EXPECTED_TRUSTED_TOWER_POSES = {
    "1.1": ("tower_1", -26622.991842, 11199.999301, 50397.838237),
    "2.1": ("tower_1", 4376.941408, 12699.999263, 14398.140471),
    "5.1": ("tower_2", 35300.00183, 11599.981292, -34100.009371),
    "6.1": ("tower_2", 499.948286, 12599.939334, -14899.891906),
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
        results.append(fail(f"yase_{label}_entry_points", "unexpected/stale XSEQ files present", {"extra": extra}))
    else:
        results.append(ok(f"yase_{label}_entry_points", "all expected cleanroom entry points are present"))

    for path in sorted(yase_dir.glob("*.xseq")):
        results.extend(check_one_xseq(path))
    return results


def check_canonical_cleanroom_data(cleanroom_root: Path) -> list[CheckResult]:
    path = cleanroom_root / "python_env" / "cleanroom_data.json"
    if not path.is_file():
        return [fail("canonical_data", f"generated cleanroom data is missing: {path}")]
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return [fail("canonical_data", f"cannot read generated cleanroom data: {exc}")]
    results: list[CheckResult] = []
    positions = data.get("stored_positions") if isinstance(data.get("stored_positions"), dict) else {}
    if set(positions) != CANONICAL_STORED_POSITION_IDS:
        results.append(
            fail(
                "canonical_data:stored_positions",
                    "stored-position keys do not exactly match the current root contract",
                {"actual": sorted(positions)},
            )
        )
    for position_id, (tower, expected_x, expected_y, expected_z) in EXPECTED_TRUSTED_TOWER_POSES.items():
        pose = positions.get(position_id, {}).get("machine_positions_um", {}).get(tower, {})
        actual = tuple(pose.get(axis) for axis in ("machine_x_um", "machine_y_um", "machine_z_um"))
        expected = (expected_x, expected_y, expected_z)
        if any(value is None or abs(float(value) - reference) > 1e-6 for value, reference in zip(actual, expected)):
            results.append(
                fail(
                    f"canonical_data:trusted_pose:{position_id}",
                    "trusted manual-save tower coordinates changed",
                    {"expected": expected, "actual": actual},
                )
            )
    for key in ("capture_camera_pose_overrides", "capture_settings_overrides", "role_specs"):
        mapping = data.get(key) if isinstance(data.get(key), dict) else {}
        if set(mapping) != CANONICAL_CAPTURE_IDS:
            results.append(
                fail(
                    f"canonical_data:{key}",
                    f"{key} keys do not exactly match canonical captures",
                    {"actual": sorted(mapping)},
                )
            )
    roles = data.get("role_specs") if isinstance(data.get("role_specs"), dict) else {}
    all_roles = {str(role) for values in roles.values() if isinstance(values, list) for role in values}
    stale_roles = sorted(all_roles & REMOVED_ROLE_NAMES)
    if stale_roles:
        results.append(fail("canonical_data:removed_roles", "removed roles remain active", {"roles": stale_roles}))
    defaults = data.get("role_defaults", {}).get("capture_defaults", {})
    if not isinstance(defaults, dict) or set(defaults) != CANONICAL_CAPTURE_IDS:
        results.append(
            fail(
                "canonical_data:role_defaults",
                "role-default capture keys do not exactly match canonical captures",
                {"actual": sorted(defaults) if isinstance(defaults, dict) else []},
            )
        )
    settings = data.get("capture_settings_overrides") if isinstance(data.get("capture_settings_overrides"), dict) else {}
    for capture_id, expected in EXPECTED_CAPTURE_LIGHTING_SETTINGS.items():
        entry = settings.get(capture_id, {})
        try:
            actual = (
                float(entry.get("exposure", -1.0)),
                float(entry.get("Illu_Coax", -1.0)),
                float(entry.get("Illu_1", -1.0)),
                float(entry.get("Illu_2", -1.0)),
            )
        except (TypeError, ValueError):
            actual = (-1.0, -1.0, -1.0, -1.0)
        if actual != expected:
            results.append(
                fail(
                    f"canonical_data:lighting_regime:{capture_id}",
                    "capture does not match the explicit active cleanroom lighting regime",
                    {"actual": actual, "expected": expected},
                )
            )
        if str(entry.get("source") or "") != "explicit active cleanroom lighting regime":
            results.append(
                fail(
                    f"canonical_data:lighting_regime_source:{capture_id}",
                    "capture settings do not identify the explicit active lighting regime",
                )
            )
    # reference_data/newhead is calibration/archive material, not an active-ID
    # namespace. Only the generated same-ID standard-image folder is active.
    for folder in (cleanroom_root / "data" / "standard_images" / "newhead",):
        if not folder.is_dir():
            continue
        stale_images = sorted(path.name for path in folder.glob("*.PNG") if path.stem not in CANONICAL_CAPTURE_IDS and path.stem != "1.1.1")
        if stale_images:
            results.append(fail(f"canonical_data:images:{folder.name}", "stale image identifiers remain", {"files": stale_images}))
    standard_folder = cleanroom_root / "data" / "standard_images" / "newhead"
    standard_ids = {
        path.stem
        for path in standard_folder.iterdir()
        if path.is_file() and path.suffix.lower() in {".png", ".bmp"}
    } if standard_folder.is_dir() else set()
    missing_standard_ids = CANONICAL_CAPTURE_IDS - standard_ids
    placeholder_path = cleanroom_root / "tools" / "demo_capture_placeholders.json"
    try:
        placeholder_data = json.loads(placeholder_path.read_text(encoding="utf-8"))
        placeholder_entries = placeholder_data.get("placeholders")
        if int(placeholder_data.get("schema_version") or 0) != 1:
            raise ValueError("wrong schema_version")
        if str(placeholder_data.get("record_type") or "") != "cleanroom_demo_placeholder_manifest":
            raise ValueError("wrong record_type")
        if not isinstance(placeholder_entries, dict):
            raise ValueError("placeholders must be an object")
        if set(placeholder_entries) != missing_standard_ids:
            raise ValueError(
                f"placeholder IDs {sorted(placeholder_entries)} do not match missing standards "
                f"{sorted(missing_standard_ids)}"
            )
        for capture_id, entry in placeholder_entries.items():
            if not isinstance(entry, dict):
                raise ValueError(f"placeholder {capture_id} is not an object")
            if entry.get("unavailable") is True:
                if entry.get("source_capture_id"):
                    raise ValueError(f"unavailable placeholder {capture_id} must not map another capture")
                continue
            source_id = str(entry.get("source_capture_id") or "")
            if source_id not in standard_ids or source_id not in CANONICAL_CAPTURE_IDS:
                raise ValueError(f"placeholder {capture_id} has unavailable source {source_id}")
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
        results.append(
            fail(
                "canonical_data:demo_placeholders",
                f"demo placeholder coverage is invalid: {exc}",
            )
        )
    manual_layout_path = (
        cleanroom_root
        / "python_env"
        / "log"
        / "manual_saved_position_images"
        / "layout_placeholder.json"
    )
    try:
        manual_layout = json.loads(manual_layout_path.read_text(encoding="utf-8"))
        if str(manual_layout.get("record_type") or "") != "cleanroom_manual_archive_layout_placeholder":
            raise ValueError("wrong record_type")
        if manual_layout.get("evidence") is not False:
            raise ValueError("layout placeholder must explicitly say evidence=false")
        if set(manual_layout.get("save_labels") or []) != EXPECTED_MANUAL_SAVE_LABELS:
            raise ValueError("manual-save labels do not match canonical choices")
        if manual_layout.get("archive_root_relative_to_python_env") != "log/manual_saved_position_images":
            raise ValueError("manual-save archive root is not migration-portable")
        expected_folder_template = (
            "log/manual_saved_position_images/<save_label>/copy_###_<timestamp>"
        )
        if manual_layout.get("folder_template_relative_to_python_env") != expected_folder_template:
            raise ValueError("manual-save folder template does not match the runtime archiver")
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
        results.append(
            fail(
                "canonical_data:manual_log_layout",
                f"manual-save pretend log layout is invalid: {exc}",
            )
        )
    if not results:
        results.append(
            ok(
                "canonical_data",
                "canonical IDs, trusted poses, roles, images/placeholders, portable log layout, and black-feature settings passed",
            )
        )
    return results


def load_xseq(path: Path) -> tuple[str, ET.Element, str]:
    """Decode an XSEQ exactly as saved and parse its unchanged semantic text."""

    raw = path.read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        candidates = (("utf-8-sig", "utf-8-bom"),)
    else:
        candidates = (("utf-8", "utf-8"), ("cp1252", "windows-1252"))
    text: str | None = None
    detected = ""
    last_error: UnicodeDecodeError | None = None
    for codec, label in candidates:
        try:
            text = raw.decode(codec, errors="strict")
        except UnicodeDecodeError as exc:
            last_error = exc
            continue
        detected = label
        break
    if text is None:
        raise ValueError(f"unsupported or malformed XSEQ byte encoding: {last_error}")

    declaration = re.match(r"\s*<\?xml[^>]*encoding=[\"']([^\"']+)[\"'][^>]*\?>", text, flags=re.IGNORECASE)
    declared = declaration.group(1).lower().replace("_", "-") if declaration else ""
    if declared and declared not in {
        "utf-8",
        "utf8",
        "windows-1252",
        "cp1252",
        "iso-8859-1",
        "iso8859-1",
    }:
        raise ValueError(f"unsupported XSEQ XML encoding declaration: {declared}")

    # ElementTree must receive bytes matching the declaration.  Normalize only
    # the declaration for parsing; all semantic validation below uses `text`.
    parse_text = re.sub(
        r"(<\?xml[^>]*encoding=)[\"'][^\"']+[\"']",
        r'\1"UTF-8"',
        text,
        count=1,
        flags=re.IGNORECASE,
    )
    root = ET.fromstring(parse_text.encode("utf-8"))
    return text, root, detected


def check_one_xseq(path: Path) -> list[CheckResult]:
    results: list[CheckResult] = []
    try:
        text, root, detected_encoding = load_xseq(path)
    except (OSError, ValueError, ET.ParseError) as exc:
        return [fail(f"{path.name}:xml", f"XSEQ decode/XML parse failed: {exc}")]
    results.append(
        ok(
            f"{path.name}:encoding",
            f"accepted exact saved XSEQ bytes as {detected_encoding}",
            {"detected_encoding": detected_encoding},
        )
    )
    if STANDARD_ADAPTER_TAG in text:
        results.extend(check_standard_adapter_xseq(path, text))
        return results
    semantic_text = unescape(text)
    for term in FORBIDDEN_TERMS:
        if term in text:
            results.append(fail(f"{path.name}:forbidden:{term}", f"forbidden term appears in {path.name}"))

    if path.name == "SUB_CleanroomManualSavePosition_ReadOnly.xseq":
        statement_names = [statement.attrib.get("Name") for statement in root.findall("Statement")]
        if "MoveStage" in statement_names or "SetAnalogOut" in statement_names:
            results.append(fail(f"{path.name}:read_only_contract", "manual saver must not move or change settings"))
        if statement_names.count("QueryStage") != 20 or statement_names.count("GetAnalogOut") != 4:
            results.append(fail(f"{path.name}:readback_contract", "manual saver must bracket the grab with all ten pose readbacks and read all four settings"))
        if '"manual_save_contract_version":3' not in semantic_text:
            results.append(fail(f"{path.name}:version_contract", "manual saver must use current-only contract version 3"))
        for field in ("before_camera_machine_x_um", "after_camera_machine_x_um"):
            if f'"{field}"' not in semantic_text:
                results.append(fail(f"{path.name}:pose_bracket", f"manual saver is missing {field}"))
        if "Grab" not in statement_names or "IMAQWriteFile" not in statement_names:
            results.append(fail(f"{path.name}:image_contract", "manual saver must grab and write one CAM_12 image"))
    elif path.name == "SUB_CleanroomCombinedWorkflow_Guarded.xseq":
        guard_index = semantic_text.find('"command":"begin_run"')
        move_index = semantic_text.find('Name="MoveStage"')
        if guard_index < 0 or (move_index >= 0 and guard_index > move_index):
            results.append(fail(f"{path.name}:embedded_run_order", "embedded begin_run must precede the first MoveStage"))
        if '"command":"require_active_run"' in semantic_text:
            results.append(fail(f"{path.name}:embedded_run_contract", "Combined must create a fresh run rather than resume one"))
    if path.name == "SUB_CleanroomCombinedWorkflow_Guarded.xseq":
        if "cleanroom_run_evidence" not in text:
            results.append(fail(f"{path.name}:evidence_root", "accepted capture payloads do not name the run evidence root"))
    if path.name == "SUB_CleanroomCombinedWorkflow_Guarded.xseq":
        final_index = semantic_text.find('"command":"final_ball_to_laser"')
        complete_index = semantic_text.find('"command":"complete_run"')
        if final_index < 0 or complete_index < final_index:
            results.append(fail(f"{path.name}:complete_run_order", "complete_run must follow final diagnostics"))

    statements = root.findall("Statement")
    labels = [statement.attrib.get("Label", "") for statement in statements if statement.attrib.get("Label", "")]
    duplicate_labels = sorted(label for label, count in Counter(labels).items() if count > 1)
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


def check_standard_adapter_xseq(path: Path, text: str) -> list[CheckResult]:
    """Validate current host adapters without treating their prototype catalog as live flow."""

    results: list[CheckResult] = []
    entry_name = path.stem
    if text.count(entry_name) != 2:
        results.append(
            fail(
                f"{path.name}:standard_adapter_identity",
                "standard adapter must contain exactly two copies of its entry name",
            )
        )
    if STANDARD_ADAPTER_HOST not in text:
        results.append(
            fail(
                f"{path.name}:standard_adapter_host",
                f"standard adapter does not invoke {STANDARD_ADAPTER_HOST}",
            )
        )

    template_path = default_manual_dir() / f"{STANDARD_ADAPTER_TEMPLATE}.xseq"
    if not template_path.is_file():
        results.append(
            fail(
                f"{path.name}:standard_adapter_template",
                f"standard adapter template is missing: {template_path}",
            )
        )
    else:
        try:
            template_text, _template_root, _template_encoding = load_xseq(template_path)
        except (OSError, ValueError, ET.ParseError) as exc:
            results.append(
                fail(
                    f"{path.name}:standard_adapter_template",
                    f"standard adapter template is invalid: {exc}",
                )
            )
        else:
            def execution_signature(sequence_text: str, identity: str) -> list[Any]:
                rows = []
                for node in ET.fromstring(sequence_text).findall("Statement"):
                    parameters = []
                    for item in node.findall("Parameter"):
                        attributes = {key: value for key, value in item.attrib.items() if key != "Description"}
                        if attributes.get("StringValue") == identity:
                            attributes["StringValue"] = "<ENTRY_ID>"
                        if "NumericValue" in attributes:
                            attributes["NumericValue"] = str(Decimal(attributes["NumericValue"]).normalize())
                        parameters.append(tuple(sorted(attributes.items())))
                    rows.append((node.get("Name"), node.get("Library"), node.get("Label"), tuple(parameters)))
                return rows

            # Editor folds, help, tags and Save history do not execute. Comparing
            # their raw XML incorrectly rejects native-saved copies of one kernel.
            if execution_signature(text, entry_name) != execution_signature(template_text, STANDARD_ADAPTER_TEMPLATE):
                results.append(
                    fail(
                        f"{path.name}:standard_adapter_shape",
                        "adapter execution differs from the live standard template beyond its entry name",
                    )
                )

    if not results:
        results.append(
            ok(
                f"{path.name}:standard_adapter_contract",
                "entry identity and standard-host adapter shape passed",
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
    if statement.attrib.get("Name") == "QueryStage":
        if value_type != "Constant":
            return [fail(f"{file_name}:query_stage_value_type", "QueryStage must use an allowlisted constant stage")]
        stage = stage_parameter.attrib.get("StringValue", "")
        if stage not in ALLOWED_STAGE_NAMES:
            return [fail(f"{file_name}:stage_allowlist", f"unapproved constant stage {stage!r}")]
        return []

    if statement.attrib.get("Name") != "MoveStage":
        return [fail(f"{file_name}:stage_statement", "unexpected stage statement type")]
    results: list[CheckResult] = []
    stage_value = parameter_value(statement, "Stage")
    if value_type == "Constant":
        if stage_value not in ALLOWED_STAGE_NAMES:
            results.append(fail(f"{file_name}:stage_allowlist", f"unapproved constant stage {stage_value!r}"))
    elif value_type == "Variable":
        stage_var = stage_parameter.attrib.get("VariableName", "")
        preceding = statements[max(0, index - 24):index]
        comparison_stages = {
            parameter_value(candidate, "String2")
            for candidate in preceding
            if candidate.attrib.get("Name") == "ifstring"
            and parameter_value(candidate, "String1") == stage_var
            and parameter_value(candidate, "Comp") == "="
        }
        stage_guard_ok = comparison_stages in (
            {"Align_X1", "Align_Y1", "Align_Z1"},
            {"Align_X2", "Align_Y2", "Align_Z2"},
        )
        if not stage_guard_ok:
            results.append(
                fail(
                    f"{file_name}:returned_stage_allowlist",
                    "variable-stage move is not independently restricted to exactly one active tower",
                    {"actual": sorted(comparison_stages)},
                )
            )
    else:
        results.append(fail(f"{file_name}:stage_value_type", "MoveStage stage must be a constant or guarded variable"))

    following = statements[index + 1:index + 90]
    following_names = [candidate.attrib.get("Name") for candidate in following]
    if not following_names or following_names[0] != "SEQ::SUB_SYS_AxisWaitFinishList":
        results.append(fail(f"{file_name}:move_wait", "MoveStage must be followed immediately by the audited axis-wait subsequence"))
    if "QueryStage" not in following_names:
        results.append(fail(f"{file_name}:post_move_query", "MoveStage has no fresh post-move QueryStage"))
    semantic_following = unescape(
        " ".join(
            value
            for candidate in following
            for parameter in candidate.findall("Parameter")
            for value in parameter.attrib.values()
        )
    )
    if value_type == "Constant":
        move_mode = parameter_value(statement, "rel/abs")
        accepted_readback_command = (
            '"command":"validate_safe_position_relative_move"'
            if move_mode == "Relative"
            else '"command":"validate_stage_readback"'
        )
        optical_schema_by_file = {
            "SUB_CleanroomOpticalAlignment_Guarded.xseq": 12,
        }
        if file_name in optical_schema_by_file:
            accepted_readback_command = '"command":"record_move"'
            try:
                python_index = following_names.index("TMPython_ExecuteScript")
            except ValueError:
                python_index = len(following)
            optical_handoff = following[:python_index]
            optical_handoff_names = [candidate.attrib.get("Name") for candidate in optical_handoff]
            optical_handoff_text = unescape(
                " ".join(
                    value
                    for candidate in optical_handoff
                    for parameter in candidate.findall("Parameter")
                    for value in parameter.attrib.values()
                )
            )
            if optical_handoff_names.count("QueryStage") != 10:
                results.append(
                    fail(
                        f"{file_name}:optical_move_readbacks",
                        "optical MoveStage must hand ten fresh pose readbacks to record_move",
                    )
                )
            expected_optical_schema = optical_schema_by_file[file_name]
            if f'"schema_version":{expected_optical_schema}' not in optical_handoff_text:
                results.append(
                    fail(
                        f"{file_name}:optical_move_schema",
                        f"optical record_move handoff must use schema {expected_optical_schema}",
                    )
                )
            if '"command":"validate_stage_readback"' in semantic_following:
                results.append(
                    fail(
                        f"{file_name}:optical_uncommissioned_tolerance",
                        "optical moves must not claim the general 1 um target tolerance as a sub-micron gate",
                    )
                )
        if accepted_readback_command not in semantic_following:
            results.append(
                fail(
                    f"{file_name}:direct_move_readback",
                    f"direct {move_mode or 'unknown-mode'} MoveStage lacks {accepted_readback_command}",
                )
            )
    elif (
        '"command":"record_applied_move"' not in semantic_following
        and '"command":"record_loaded_position_move"' not in semantic_following
    ):
        results.append(fail(f"{file_name}:returned_move_readback", "returned MoveStage lacks record_applied_move readback validation"))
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
        if value_variable == "d_AutofocusMoveCount":
            autofocus_gates = {
                parameter_value(candidate, "Num2")
                for candidate in statements[index + 1:index + 14]
                if candidate.attrib.get("Name") == "ifnum"
                and parameter_value(candidate, "Num1") == value_variable
                and parameter_value(candidate, "Comp") == "="
            }
            if not autofocus_gates or not autofocus_gates.issubset({"0.0", "1.0"}):
                results.append(
                    fail(
                        f"{file_name}:autofocus_move_count_contract",
                        "autofocus action must be gated to exactly zero or one move",
                        {"found": sorted(autofocus_gates)},
                    )
                )
            continue
        if value_variable == "d_OpticalMoveCount":
            optical_gates = {
                parameter_value(candidate, "Num2")
                for candidate in statements[index + 1:index + 24]
                if candidate.attrib.get("Name") == "ifnum"
                and parameter_value(candidate, "Num1") == value_variable
                and parameter_value(candidate, "Comp") == "="
            }
            if not optical_gates or not optical_gates.issubset({"0.0", "1.0"}):
                results.append(
                    fail(
                        f"{file_name}:optical_move_count_contract",
                        "optical action must be gated to exactly zero or one move",
                        {"found": sorted(optical_gates)},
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


@lru_cache(maxsize=32)
def parsed_python_class_names(path_text: str, modified_ns: int, size: int) -> frozenset[str]:
    del modified_ns, size
    module_path = Path(path_text)
    tree = ast.parse(module_path.read_text(encoding="utf-8-sig"), filename=str(module_path))
    return frozenset(node.name for node in ast.walk(tree) if isinstance(node, ast.ClassDef))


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
                stat = module_path.stat()
                class_names = parsed_python_class_names(
                    str(module_path.resolve()),
                    stat.st_mtime_ns,
                    stat.st_size,
                )
            except (OSError, SyntaxError) as exc:
                results.append(fail(f"{file_name}:tmpython_module_parse", f"cannot parse {module_path.name}: {exc}"))
            else:
                class_name = parameter_value(statement, "Class")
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
    cleanroom_root = Path(__file__).resolve().parents[1]
    results = [
        *check_yase_workflow(args.yase_workflow_dir, EXPECTED_WORKFLOW_FILES, label="workflow"),
        *check_yase_workflow(args.yase_manual_dir, EXPECTED_MANUAL_FILES, label="manual"),
        *check_canonical_cleanroom_data(cleanroom_root),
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
