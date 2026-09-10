"""Read authoritative YASE files directly; no generated JSON program files.

The returned statement dictionaries exist only in Python memory. Raw source
bytes bind each running program to its exact YASE definition.
"""
from __future__ import annotations

from copy import deepcopy
from functools import lru_cache
import hashlib
from pathlib import Path
import xml.etree.ElementTree as ET


SOURCE_ROOT = Path(__file__).resolve().parents[1] / "reference_data" / "compiled_program_sources"
PROGRAM_SOURCES = {
    "calibrate_ball_1": "SUB_cleanroom_vision_workflow/SUB_CleanroomCalibrateBall1_At_1.1_ReadOnly.xseq",
    "calibrate_ball_2": "SUB_cleanroom_vision_workflow/SUB_CleanroomCalibrateBall2_At_5.1_ReadOnly.xseq",
    "combined_workflow": "SUB_cleanroom_vision_workflow/SUB_CleanroomCombinedWorkflow_Guarded.xseq",
    "optical_alignment": "SUB_cleanroom_vision_workflow/SUB_CleanroomOpticalAlignment_Guarded.xseq",
    "autofocus": "SUB_cleanroom_manual/SUB_CleanroomAutofocus_Guarded.xseq",
    "camera_only_1_1": "SUB_cleanroom_manual/SUB_CleanroomCameraOnly_To_1.1.xseq",
    "camera_only_2_1": "SUB_cleanroom_manual/SUB_CleanroomCameraOnly_To_2.1.xseq",
    "camera_only_5_1": "SUB_cleanroom_manual/SUB_CleanroomCameraOnly_To_5.1.xseq",
    "camera_only_6_1": "SUB_cleanroom_manual/SUB_CleanroomCameraOnly_To_6.1.xseq",
    "manual_save": "SUB_cleanroom_manual/SUB_CleanroomManualSavePosition_ReadOnly.xseq",
    "safe_position": "SUB_cleanroom_manual/SUB_CleanroomMoveBothBallsToSafePosition_Guarded.xseq",
    "move_to_1_0": "SUB_cleanroom_manual/SUB_CleanroomMoveToPosition_1.0.xseq",
    "move_to_5_0": "SUB_cleanroom_manual/SUB_CleanroomMoveToPosition_5.0.xseq",
}


def source_path(program_id: str, source_root: Path = SOURCE_ROOT) -> Path:
    if program_id not in PROGRAM_SOURCES:
        raise ValueError(f"Unknown YASE program: {program_id!r}")
    root = Path(source_root).resolve()
    path = (root / PROGRAM_SOURCES[program_id]).resolve(strict=True)
    if not path.is_relative_to(root) or not path.is_file():
        raise ValueError("YASE program source must stay inside its deployment")
    return path


@lru_cache(maxsize=16)
def _parse(raw: bytes):
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise ValueError(f"Invalid YASE XML: {exc}") from exc
    if root.tag != "Sequence":
        raise ValueError("YASE source must have a Sequence root")
    statements = []
    labels = {}
    for index, item in enumerate(root.findall("./Statement")):
        label = item.get("Label", "")
        if label:
            if label in labels:
                raise ValueError(f"Duplicate YASE label: {label}")
            labels[label] = index
        parameters = [dict(parameter.attrib) for parameter in item.findall("./Parameter")]
        names = [parameter.get("Name") for parameter in parameters]
        if any(not name for name in names) or len(names) != len(set(names)):
            raise ValueError(f"YASE statement {index} has duplicate or empty parameter names")
        if not item.get("Name"):
            raise ValueError(f"YASE statement {index} needs a name")
        statements.append({"index": index, "label": label, "name": item.get("Name"),
                           "library": item.get("Library", ""), "parameters": parameters})
    if not statements:
        raise ValueError("YASE program has no statements")
    return statements, labels


def load_source(path: Path, *, program_id: str = "", source_relative_path: str | None = None) -> dict:
    path = Path(path)
    raw = path.read_bytes()
    statements, labels = _parse(raw)
    return {"source_format": "yase_xseq", "entry_id": program_id or path.stem,
            "source_relative_path": source_relative_path or path.name,
            "source_sha256": hashlib.sha256(raw).hexdigest(), "statement_count": len(statements),
            "labels": dict(labels), "statements": deepcopy(statements)}


def load_program(program_id: str, source_root: Path = SOURCE_ROOT) -> dict:
    return load_source(source_path(program_id, source_root), program_id=program_id,
                       source_relative_path=PROGRAM_SOURCES[program_id])
