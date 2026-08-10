"""Cleanroom ball placement workflow for TMPython/YASE.

This module is intentionally self-contained.  It does not import migration_v9
or migration_v10 runtime code.  The older migrations are reference material
only; the data and formulas below are the cleanroom contract.
"""

from __future__ import annotations

import copy
import json
import math
import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:  # pragma: no cover - exercised only inside TMPython.
    from tmpython.statement import TMPythonStatementJ
except Exception:  # pragma: no cover - local unit-test fallback.
    class TMPythonStatementJ:  # type: ignore[no-redef]
        pass


JsonDict = dict[str, Any]

SCHEMA_VERSION = 1

DEFAULT_BALL_DIAMETER_UM = 500.0
DEFAULT_BALL_RADIUS_UM = DEFAULT_BALL_DIAMETER_UM / 2.0
LASER_RECTANGLE_SHORT_EDGE_UM = 500.0
TRENCH_TOP_TO_FLOOR_UM = 300.0
TRENCH_SIDE_SURFACE_GAP_UM = 50.0
TRENCH_COARSE_FLOOR_CLEARANCE_UM = 100.0
TRENCH_RAISED_TOP_CLEARANCE_UM = 100.0
LASER_CLEARANCE_UM = 100.0


# machine_x_um is measured from the laser rectangle's right short edge (the
# source/optical-axis reference), not its centroid: ball_1 = 39 um source gap
# + 250 um radius; ball_2 = 1278 um source-to-taper span - 39 um taper gap -
# 250 um radius. See top_ball_measurement()'s source_edge_x_um shift.
FINAL_TARGETS_UM: dict[str, dict[str, float]] = {
    "ball_1": {"machine_x_um": 289.0, "machine_y_um": 0.0, "machine_z_um": 0.0},
    "ball_2": {"machine_x_um": 989.0, "machine_y_um": 0.0, "machine_z_um": 0.0},
}
FINAL_CENTER_SPACING_UM = 700.0
FINAL_SURFACE_GAPS_UM = {
    "source_to_ball_1_surface_gap_um": 39.0,
    "ball_1_to_ball_2_surface_gap_um": 200.0,
    "ball_2_to_taper_surface_gap_um": 39.0,
    "ball_surface_to_trench_floor_gap_um": 50.0,
}

MACHINE_AXES = ("machine_x_um", "machine_y_um", "machine_z_um")
STAGE_FOR_AXIS = {
    ("camera", "machine_x_um"): "Camera_X",
    ("camera", "machine_y_um"): "Camera_Y",
    ("camera", "machine_z_um"): "Camera_Z",
    ("tower_1", "machine_x_um"): "Align_X1",
    ("tower_1", "machine_y_um"): "Align_Y1",
    ("tower_1", "machine_z_um"): "Align_Z1",
    ("tower_2", "machine_x_um"): "Align_X2",
    ("tower_2", "machine_y_um"): "Align_Y2",
    ("tower_2", "machine_z_um"): "Align_Z2",
    ("zoom", "zoom_um"): "Zoom",
}
AXIS_FOR_STAGE = {stage: axis for axis, stage in STAGE_FOR_AXIS.items()}
TARGET_TOWER = {"ball_1": "tower_1", "ball_2": "tower_2"}

# Position-anchor sources: the one capture whose vision measurement plus its
# own recorded raw tower position, taken together, calibrate a fixed mapping
# between "raw stage coordinate" and "physical/vision-relative position" for
# that axis group. Once recorded, the current physical position at any later
# point is (anchor value) + (fresh raw stage coordinate - anchor raw stage
# coordinate) -- no re-photographing required, and immune to any motion
# (commanded or manual) that happened since, because it is always computed
# from a fresh QueryStage reading, not a cached "last known" value.
Y_ANCHOR_SOURCE_CAPTURE = {"ball_1": "2.2.2", "ball_2": "4.2.2"}
XZ_ANCHOR_REFERENCE_CAPTURE = {"ball_1": "2.4.1", "ball_2": "4.4.1"}
XZ_ANCHOR_BALL_CAPTURE = {"ball_1": "2.5.1", "ball_2": "4.5.1"}

CALIBRATION_BY_TARGET = {
    "ball_1": {
        "pickup_position_id": "1.1",
        "entry_position_id": "2.1",
        "tower": "tower_1",
    },
    "ball_2": {
        "pickup_position_id": "3.1",
        "entry_position_id": "4.1",
        "tower": "tower_2",
    },
}

ROLE_SPECS: dict[str, list[str]] = {
    "2.1.1": [
        "ball_1_gross_ball",
        "laser_reference",
        "chip_reference",
        "trench_side_left",
        "trench_side_right",
        "ball_1_side_ball",
        "trench_top_surface",
        "trench_bottom_floor",
    ],
    "2.2.1": ["ball_1_side_ball", "trench_top_surface", "trench_bottom_floor"],
    "2.2.2": ["ball_1_side_ball", "trench_top_surface", "trench_bottom_floor"],
    "2.3.1": [
        "ball_1_gross_ball",
        "laser_reference",
        "chip_reference",
        "trench_side_left",
        "trench_side_right",
        "ball_1_side_ball",
        "trench_top_surface",
        "trench_bottom_floor",
    ],
    "2.4.1": ["laser_reference"],
    "2.5.1": ["ball_1_top_ball"],
    "4.1.1": [
        "ball_2_gross_ball",
        "laser_reference",
        "chip_reference",
        "trench_side_left",
        "trench_side_right",
        "ball_2_side_ball",
        "trench_top_surface",
        "trench_bottom_floor",
    ],
    "4.2.1": ["ball_2_side_ball", "trench_top_surface", "trench_bottom_floor"],
    "4.2.2": ["ball_2_side_ball", "trench_top_surface", "trench_bottom_floor"],
    "4.3.1": [
        "ball_2_gross_ball",
        "laser_reference",
        "chip_reference",
        "trench_side_left",
        "trench_side_right",
        "ball_2_side_ball",
        "trench_top_surface",
        "trench_bottom_floor",
    ],
    "4.4.1": ["laser_reference"],
    "4.5.1": ["ball_2_top_ball"],
}

CAPTURE_SPECS: dict[str, JsonDict] = {
    "2.1.1": {"position_id": "2.1", "target": "ball_1", "view": "dual_top_and_side"},
    "2.2.1": {"position_id": "2.2", "target": "ball_1", "view": "side_confirm"},
    "2.2.2": {"position_id": "2.2", "target": "ball_1", "view": "side_zoom_refine"},
    "2.3.1": {"position_id": "2.3", "target": "ball_1", "view": "dual_top_and_side_confirm"},
    "2.4.1": {"position_id": "2.4", "target": "ball_1", "view": "fine_top_laser"},
    "2.5.1": {"position_id": "2.5", "target": "ball_1", "view": "fine_top_ball"},
    "4.1.1": {"position_id": "4.1", "target": "ball_2", "view": "dual_top_and_side"},
    "4.2.1": {"position_id": "4.2", "target": "ball_2", "view": "side_confirm"},
    "4.2.2": {"position_id": "4.2", "target": "ball_2", "view": "side_zoom_refine"},
    "4.3.1": {"position_id": "4.3", "target": "ball_2", "view": "dual_top_and_side_confirm"},
    "4.4.1": {"position_id": "4.4", "target": "ball_2", "view": "fine_top_laser"},
    "4.5.1": {"position_id": "4.5", "target": "ball_2", "view": "fine_top_ball"},
}

CAPTURE_ORDER_BY_TARGET = {
    "ball_1": ["2.1.1", "2.2.1", "2.2.2", "2.3.1", "2.4.1", "2.5.1"],
    "ball_2": ["4.1.1", "4.2.1", "4.2.2", "4.3.1", "4.4.1", "4.5.1"],
}
TRANSITION_ORDER_BY_TARGET = {
    "ball_1": ["entry_ball_1", "2.1_to_2.2", "2.2_to_2.3", "ball_1_final"],
    "ball_2": ["entry_ball_2", "4.1_to_4.2", "4.2_to_4.3", "ball_2_final"],
}
TRANSITION_SPECS: dict[str, JsonDict] = {
    "2.1_to_2.2": {"target": "ball_1", "kind": "coarse_to_trench", "coarse_capture_id": "2.1.1"},
    "4.1_to_4.2": {"target": "ball_2", "kind": "coarse_to_trench", "coarse_capture_id": "4.1.1"},
    "2.2_to_2.3": {
        "target": "ball_1",
        "kind": "rise_and_clear_laser",
        "coarse_capture_id": "2.1.1",
        "refine_capture_id": "2.2.2",
    },
    "4.2_to_4.3": {
        "target": "ball_2",
        "kind": "rise_and_clear_laser",
        "coarse_capture_id": "4.1.1",
        "refine_capture_id": "4.2.2",
    },
    "ball_1_final": {"target": "ball_1", "kind": "final_place", "laser_capture_id": "2.4.1", "ball_capture_id": "2.5.1"},
    "ball_2_final": {"target": "ball_2", "kind": "final_place", "laser_capture_id": "4.4.1", "ball_capture_id": "4.5.1"},
}

DEFAULT_CLEANROOM_DATA: JsonDict = {
    "schema_version": 1,
    "description": "Cleanroom ball placement source data. V9/V10 are reference only.",
    "stored_positions": {
        "1.1": {
            "label": "pickup_b1_lowered_vacuum",
            "machine_positions_um": {
                "tower_1": {
                    "machine_x_um": -26622.934515,
                    "machine_y_um": 11510.003081,
                    "machine_z_um": 49498.059037,
                },
                "camera": {
                    "machine_x_um": -74996.25,
                    "machine_y_um": -44001.0,
                    "machine_z_um": -60395.25,
                },
                "zoom": {"zoom_um": 0.0},
            },
            "camera_settings": {
                "exposure": 10990.0,
                "Illu_Coax": 0.9,
                "Illu_1": 0.9,
                "Illu_2": 0.9,
                "zoom_um": 0.0,
                "source": "v9_saved_position_images/1.1/copy_002_2026-07-30T10_34_19Z",
            },
        },
        "2.1": {
            "label": "dual_view_focus",
            "machine_positions_um": {
                "tower_1": {
                    "machine_x_um": 5031.218077,
                    "machine_y_um": 12589.984344,
                    "machine_z_um": 12398.191008,
                },
                "camera": {
                    "machine_x_um": -38997.0,
                    "machine_y_um": -45996.0,
                    "machine_z_um": -97694.25,
                },
                "zoom": {"zoom_um": 0.0},
            },
            "camera_settings": {
                "exposure": 10990.0,
                "Illu_Coax": 0.9,
                "Illu_1": 0.9,
                "Illu_2": 0.9,
                "zoom_um": 0.0,
                "source": "v9_saved_position_images/2.1.1/copy_001_2026-07-30T10_38_03Z",
            },
        },
        "3.1": {
            "label": "pickup_ball_2_vac",
            "machine_positions_um": {
                "tower_2": {
                    "machine_x_um": 35499.979257,
                    "machine_y_um": 11000.004967,
                    "machine_z_um": -34300.015785,
                },
                "camera": {
                    "machine_x_um": -3500.25,
                    "machine_y_um": -45996.75,
                    "machine_z_um": -119193.75,
                },
                "zoom": {"zoom_um": 0.0},
            },
            "camera_settings": {
                "exposure": 10990.0,
                "Illu_Coax": 0.9,
                "Illu_1": 0.9,
                "Illu_2": 0.9,
                "zoom_um": 0.0,
                "source": "v9_saved_position_images/3.1/copy_001_2026-07-30T09_55_36Z",
            },
        },
        "4.1": {
            "label": "dual_view_focus_ball",
            "machine_positions_um": {
                "tower_2": {
                    "machine_x_um": 700.021298,
                    "machine_y_um": 12499.981967,
                    "machine_z_um": -14999.997627,
                },
                "camera": {
                    "machine_x_um": -38997.0,
                    "machine_y_um": -45996.75,
                    "machine_z_um": -97694.25,
                },
                "zoom": {"zoom_um": 0.0},
            },
            "camera_settings": {
                "exposure": 10990.0,
                "Illu_Coax": 0.9,
                "Illu_1": 0.9,
                "Illu_2": 0.9,
                "zoom_um": 0.0,
                "source": "v9_saved_position_images/4.1.1/copy_001_2026-07-30T10_01_34Z",
            },
        },
        "2.2": {"label": "side_height_dual", "machine_positions_um": {"camera": {"machine_x_um": -38997.0, "machine_y_um": -45996.0, "machine_z_um": -97694.0}}, "camera_settings": {"exposure": 10990.0, "Illu_Coax": 0.9, "Illu_1": 0.9, "Illu_2": 0.9, "zoom_um": 0.0}},
        "2.3": {"label": "top_close", "machine_positions_um": {"camera": {"machine_x_um": -38997.0, "machine_y_um": -45996.0, "machine_z_um": -97694.0}}, "camera_settings": {"exposure": 10990.0, "Illu_Coax": 0.9, "Illu_1": 0.9, "Illu_2": 0.9, "zoom_um": 0.0}},
        "2.4": {"label": "top_close_zoom_focus_plank", "machine_positions_um": {"camera": {"machine_x_um": -38997.0, "machine_y_um": -45395.0, "machine_z_um": -93995.0}}, "camera_settings": {"exposure": 10990.0, "Illu_Coax": 0.9, "Illu_1": 0.9, "Illu_2": 0.9, "zoom_um": 4500.0}},
        "2.5": {"label": "top_close_zoom_focus_ball", "machine_positions_um": {"camera": {"machine_x_um": -38997.0, "machine_y_um": -44996.0, "machine_z_um": -93995.0}}, "camera_settings": {"exposure": 10990.0, "Illu_Coax": 0.9, "Illu_1": 0.9, "Illu_2": 0.9, "zoom_um": 4500.0}},
        "4.2": {"label": "dual_view_side_in_trench", "machine_positions_um": {"camera": {"machine_x_um": -38997.0, "machine_y_um": -45996.0, "machine_z_um": -97694.0}}, "camera_settings": {"exposure": 10990.0, "Illu_Coax": 0.9, "Illu_1": 0.9, "Illu_2": 0.9, "zoom_um": 0.0}},
        "4.3": {"label": "top_close", "machine_positions_um": {"camera": {"machine_x_um": -38997.0, "machine_y_um": -45996.0, "machine_z_um": -97694.0}}, "camera_settings": {"exposure": 10100.0, "Illu_Coax": 0.9, "Illu_1": 0.9, "Illu_2": 0.9, "zoom_um": 0.0}},
        "4.4": {"label": "top_close_focus_plank_zoom", "machine_positions_um": {"camera": {"machine_x_um": -38997.0, "machine_y_um": -45345.0, "machine_z_um": -94696.0}}, "camera_settings": {"exposure": 10100.0, "Illu_Coax": 0.9, "Illu_1": 0.9, "Illu_2": 0.9, "zoom_um": 4500.0}},
        "4.5": {"label": "top_close_focus_ball_zoom", "machine_positions_um": {"camera": {"machine_x_um": -38997.0, "machine_y_um": -44843.0, "machine_z_um": -94696.0}}, "camera_settings": {"exposure": 10100.0, "Illu_Coax": 0.9, "Illu_1": 0.9, "Illu_2": 0.9, "zoom_um": 4500.0}},
    },
    "capture_settings_overrides": {
        "2.2.2": {
            "exposure": 200000.0,
            "Illu_Coax": 0.0,
            "Illu_1": 0.0,
            "Illu_2": 0.0,
            "zoom_um": 4500.0,
            "source": "v9 standard 2.6 side close settings",
        },
        "4.2.2": {
            "exposure": 101010.0,
            "Illu_Coax": 0.9,
            "Illu_1": 0.9,
            "Illu_2": 0.9,
            "zoom_um": 4000.0,
            "source": "v9_saved_position_images/4.2.2/copy_003_2026-07-30T10_17_34Z",
        },
    },
    "role_specs": ROLE_SPECS,
    "role_defaults": {"capture_defaults": {}},
}


@dataclass(frozen=True)
class Circle:
    x: float
    y: float
    radius: float


@dataclass(frozen=True)
class Line:
    x1: float
    y1: float
    x2: float
    y2: float

    @property
    def x_mid(self) -> float:
        return 0.5 * (self.x1 + self.x2)

    @property
    def y_mid(self) -> float:
        return 0.5 * (self.y1 + self.y2)


@dataclass(frozen=True)
class Rectangle:
    corners: tuple[tuple[float, float], ...]


def utc_now_text() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def deepcopy_json(value: Any) -> Any:
    return copy.deepcopy(value)


def as_dict(value: Any) -> JsonDict:
    return value if isinstance(value, dict) else {}


def finite_float(value: Any, label: str) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label} must be a finite number") from exc
    if not math.isfinite(result):
        raise ValueError(f"{label} must be a finite number")
    return result


def positive_float(value: Any, label: str) -> float:
    result = finite_float(value, label)
    if result <= 0:
        raise ValueError(f"{label} must be positive")
    return result


def required_text(mapping: JsonDict, key: str) -> str:
    value = str(mapping.get(key) or "").strip()
    if not value:
        raise ValueError(f"{key} is required")
    return value


def require_schema(params: JsonDict) -> None:
    version = int(finite_float(params.get("schema_version"), "schema_version"))
    if version != SCHEMA_VERSION:
        raise ValueError(f"schema_version must be {SCHEMA_VERSION}")


def default_memory_path() -> Path:
    return Path.cwd() / "log" / "cleanroom_vision_memory.json"


def memory_path_from_params(params: JsonDict) -> Path:
    return Path(str(params.get("memory_path") or default_memory_path()))


def load_memory(params: JsonDict) -> JsonDict:
    path = memory_path_from_params(params)
    if not path.is_file():
        return {
            "schema_version": SCHEMA_VERSION,
            "created_at_utc": utc_now_text(),
            "calibrations": {},
            "capture_records": {},
            "capture_history": {},
            "transitions": {},
            "y_position_tracking": {},
            "xz_position_tracking": {},
            "workflow_status": {},
        }
    return json.loads(path.read_text(encoding="utf-8"))


def persist_memory(memory: JsonDict, params: JsonDict) -> None:
    path = Path(str(params.get("memory_output_path") or params.get("output_path") or memory_path_from_params(params)))
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(memory, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(tmp, path)


def load_cleanroom_data(params: JsonDict | None = None) -> JsonDict:
    params = params or {}
    data_path = params.get("data_path") or params.get("cleanroom_data_path")
    if data_path:
        path = Path(str(data_path))
        if path.is_file():
            data = json.loads(path.read_text(encoding="utf-8"))
            if int(data.get("schema_version") or 0) != SCHEMA_VERSION:
                raise ValueError("cleanroom data schema_version mismatch")
            return data
    local = Path(__file__).with_name("cleanroom_data.json")
    if local.is_file():
        data = json.loads(local.read_text(encoding="utf-8"))
        if int(data.get("schema_version") or 0) != SCHEMA_VERSION:
            raise ValueError("cleanroom data schema_version mismatch")
        return data
    return deepcopy_json(DEFAULT_CLEANROOM_DATA)


def stored_position(data: JsonDict, position_id: str) -> JsonDict:
    position = as_dict(as_dict(data.get("stored_positions")).get(position_id))
    if not position:
        raise ValueError(f"stored position {position_id} is missing")
    return position


def capture_settings(data: JsonDict, capture_id: str) -> JsonDict:
    override = as_dict(as_dict(data.get("capture_settings_overrides")).get(capture_id))
    if override:
        return deepcopy_json(override)
    position_id = str(as_dict(CAPTURE_SPECS.get(capture_id)).get("position_id") or capture_id)
    settings = as_dict(stored_position(data, position_id).get("camera_settings"))
    if not settings:
        raise ValueError(f"camera settings for capture {capture_id} are missing")
    result = deepcopy_json(settings)
    result.setdefault("source", f"stored position {position_id}")
    return result


def normalize_stage_axes(stage: str, raw: JsonDict) -> JsonDict:
    axes: JsonDict = {}
    aliases = {
        "machine_x_um": ("machine_x_um", "x", "X"),
        "machine_y_um": ("machine_y_um", "y", "Y"),
        "machine_z_um": ("machine_z_um", "z", "Z"),
        "zoom_um": ("zoom_um", "zoom"),
    }
    wanted = ("zoom_um",) if stage == "zoom" else MACHINE_AXES
    for canonical in wanted:
        for key in aliases[canonical]:
            if raw.get(key) is not None:
                axes[canonical] = finite_float(raw[key], f"{stage}.{canonical}")
                break
    return axes


def normalize_machine_positions(raw_positions: JsonDict) -> JsonDict:
    result: JsonDict = {}
    for stage in ("camera", "tower_1", "tower_2", "zoom"):
        raw_stage = as_dict(raw_positions.get(stage))
        axes = normalize_stage_axes(stage, raw_stage)
        if axes:
            result[stage] = axes
    if raw_positions.get("zoom_um") is not None:
        result.setdefault("zoom", {})["zoom_um"] = finite_float(raw_positions["zoom_um"], "zoom_um")
    return result


def machine_positions_from_flat_params(params: JsonDict, prefix: str = "") -> JsonDict:
    fields = {
        "camera": {
            "machine_x_um": f"{prefix}camera_machine_x_um",
            "machine_y_um": f"{prefix}camera_machine_y_um",
            "machine_z_um": f"{prefix}camera_machine_z_um",
        },
        "tower_1": {
            "machine_x_um": f"{prefix}tower_1_machine_x_um",
            "machine_y_um": f"{prefix}tower_1_machine_y_um",
            "machine_z_um": f"{prefix}tower_1_machine_z_um",
        },
        "tower_2": {
            "machine_x_um": f"{prefix}tower_2_machine_x_um",
            "machine_y_um": f"{prefix}tower_2_machine_y_um",
            "machine_z_um": f"{prefix}tower_2_machine_z_um",
        },
        "zoom": {"zoom_um": f"{prefix}zoom_um"},
    }
    result: JsonDict = {}
    for stage, axis_map in fields.items():
        axes = {axis: finite_float(params[key], key) for axis, key in axis_map.items() if params.get(key) is not None}
        if axes:
            result[stage] = axes
    return result


def required_machine_positions_payload(params: JsonDict, *, prefix: str = "") -> JsonDict:
    raw = as_dict(params.get(f"{prefix}machine_positions_um")) if prefix else as_dict(params.get("machine_positions_um"))
    if not raw:
        raw = machine_positions_from_flat_params(params, prefix=prefix)
    normalized = normalize_machine_positions(raw)
    require_complete_machine_pose(normalized, f"{prefix}machine_positions_um")
    return normalized


def capture_pose_pair(params: JsonDict) -> tuple[JsonDict, JsonDict]:
    before = normalize_machine_positions(
        as_dict(params.get("machine_positions_before_grab_um"))
        or machine_positions_from_flat_params(params, prefix="before_")
    )
    after = normalize_machine_positions(
        as_dict(params.get("machine_positions_after_grab_um"))
        or machine_positions_from_flat_params(params, prefix="after_")
    )
    if not before or not after:
        raise ValueError("retake-safe capture requires before and after machine positions from fresh QueryStage calls")
    require_complete_machine_pose(before, "machine_positions_before_grab_um")
    require_complete_machine_pose(after, "machine_positions_after_grab_um")
    return before, after


def require_complete_machine_pose(machine_positions: JsonDict, label: str) -> None:
    for stage in ("camera", "tower_1", "tower_2"):
        axes = as_dict(machine_positions.get(stage))
        for axis in MACHINE_AXES:
            if axis not in axes:
                raise ValueError(f"{label}.{stage}.{axis} is required")
            finite_float(axes[axis], f"{label}.{stage}.{axis}")
    zoom = as_dict(machine_positions.get("zoom"))
    if "zoom_um" not in zoom:
        raise ValueError(f"{label}.zoom.zoom_um is required")
    finite_float(zoom["zoom_um"], f"{label}.zoom.zoom_um")


def axis_value(machine_positions: JsonDict, stage: str, axis: str) -> float:
    return finite_float(as_dict(machine_positions.get(stage)).get(axis), f"{stage}.{axis}")


def stage_for(stage: str, axis: str) -> str:
    try:
        return STAGE_FOR_AXIS[(stage, axis)]
    except KeyError as exc:
        raise ValueError(f"unsupported stage axis {stage}.{axis}") from exc


def move_payload(
    *,
    stage: str,
    target_um: float,
    current_um: float | None,
    phase: str,
    note: str,
    metadata: JsonDict | None = None,
) -> JsonDict:
    delta = target_um - current_um if current_um is not None else 0.0
    return {
        "stage": stage,
        "target_um": float(target_um),
        "delta_um": float(delta),
        "move_mode": "Absolute",
        "velocity": "VelocityAlignMedium" if stage.startswith("Align_") else "VelocityCameraFast",
        "phase": phase,
        "confirm_text": f"{phase}: move {stage} to {target_um:.3f} um ({note}).",
        "metadata": deepcopy_json(metadata or {}),
    }


def flatten_moves(moves: list[JsonDict], *, action: str, status: str, extra: JsonDict | None = None) -> JsonDict:
    response: JsonDict = {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": action,
        "status": status,
        "move_count": len(moves),
        "planned_moves": deepcopy_json(moves),
    }
    for index, move in enumerate(moves, start=1):
        response[f"stage{index}"] = move["stage"]
        response[f"target{index}_um"] = move["target_um"]
        response[f"delta{index}_um"] = move["delta_um"]
        response[f"move_mode{index}"] = move.get("move_mode", "Absolute")
        response[f"confirm_text{index}"] = move.get("confirm_text", "")
        response[f"phase{index}"] = move.get("phase", "")
    if extra:
        response.update(extra)
    return response


def dispatch(params_in: JsonDict) -> JsonDict:
    require_schema(params_in)
    command = required_text(params_in, "command")
    if command == "init":
        return init_memory(params_in)
    if command == "record_calibration":
        return record_calibration(params_in)
    if command == "require_calibration":
        return require_calibration_command(params_in)
    if command == "next_entry_move":
        return next_entry_move(params_in)
    if command == "record_capture":
        return record_capture(params_in)
    if command == "next_transition_move":
        return next_transition_move(params_in)
    if command == "record_applied_move":
        return record_applied_move(params_in)
    if command == "mark_workflow_ready":
        return mark_workflow_ready(params_in)
    if command == "final_ball_to_laser":
        return final_ball_to_laser(params_in)
    raise ValueError(
        "command must be init, record_calibration, require_calibration, next_entry_move, "
        "record_capture, next_transition_move, record_applied_move, mark_workflow_ready, or final_ball_to_laser"
    )


def error_response(exc: Exception) -> JsonDict:
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": False,
        "action": "error",
        "status": str(exc),
        "move_count": 0,
    }


class CleanroomWorkflowStep(TMPythonStatementJ):
    def run(self, params_in: JsonDict) -> JsonDict:
        try:
            return dispatch(params_in)
        except Exception as exc:  # pragma: no cover - TMPython boundary.
            return error_response(exc)


class CleanroomVisionReviewStep(CleanroomWorkflowStep):
    """Separate class name for YASE capture/review statements."""


def init_memory(params: JsonDict) -> JsonDict:
    memory = load_memory(params)
    memory["schema_version"] = SCHEMA_VERSION
    memory["last_initialized_at_utc"] = utc_now_text()
    memory.setdefault("calibrations", {})
    memory.setdefault("capture_records", {})
    memory.setdefault("capture_history", {})
    memory.setdefault("transitions", {})
    memory.setdefault("y_position_tracking", {})
    memory.setdefault("xz_position_tracking", {})
    memory.setdefault("workflow_status", {})
    persist_memory(memory, params)
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "initialized",
        "status": "cleanroom memory initialized",
        "move_count": 0,
    }


def calibration_spec_for_params(params: JsonDict) -> tuple[str, JsonDict]:
    target = str(params.get("target") or "").strip()
    if not target:
        tower = str(params.get("tower") or "").strip()
        target = next((candidate for candidate, spec in CALIBRATION_BY_TARGET.items() if spec["tower"] == tower), "")
    if target not in CALIBRATION_BY_TARGET:
        raise ValueError("target must be ball_1 or ball_2 for calibration")
    return target, CALIBRATION_BY_TARGET[target]


def record_calibration(params: JsonDict) -> JsonDict:
    target, spec = calibration_spec_for_params(params)
    tower = str(spec["tower"])
    pickup_position_id = str(spec["pickup_position_id"])
    data = load_cleanroom_data(params)
    stored = normalize_machine_positions(as_dict(stored_position(data, pickup_position_id).get("machine_positions_um")))
    live = required_machine_positions_payload(params)
    offset = {
        axis: axis_value(live, tower, axis) - axis_value(stored, tower, axis)
        for axis in MACHINE_AXES
    }
    memory = load_memory(params)
    memory.setdefault("calibrations", {})[target] = {
        "target": target,
        "tower": tower,
        "pickup_position_id": pickup_position_id,
        "entry_position_id": spec["entry_position_id"],
        "recorded_at_utc": utc_now_text(),
        "stored_pickup_machine_positions_um": deepcopy_json(stored),
        "live_pickup_machine_positions_um": deepcopy_json(live),
        "daily_offset_um": offset,
        "offset_application_rule": "apply once to the first entry target only",
    }
    persist_memory(memory, params)
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "calibration_recorded",
        "status": f"recorded {target} calibration offset from live {pickup_position_id}",
        "move_count": 0,
        "target": target,
        "tower": tower,
        "daily_offset_um": offset,
    }


def require_calibration_command(params: JsonDict) -> JsonDict:
    target, _spec = calibration_spec_for_params(params)
    require_calibration(load_memory(params), target)
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "calibration_present",
        "status": f"{target} calibration is present",
        "move_count": 0,
    }


def require_calibration(memory: JsonDict, target: str) -> JsonDict:
    calibration = as_dict(as_dict(memory.get("calibrations")).get(target))
    if not calibration:
        raise ValueError(f"{target} calibration is required before entry move")
    return calibration


def next_entry_move(params: JsonDict) -> JsonDict:
    target, spec = calibration_spec_for_params(params)
    tower = str(spec["tower"])
    entry_position_id = str(spec["entry_position_id"])
    data = load_cleanroom_data(params)
    entry_position = stored_position(data, entry_position_id)
    entry_pose = normalize_machine_positions(as_dict(entry_position.get("machine_positions_um")))
    memory = load_memory(params)
    calibration = require_calibration(memory, target)
    offset = as_dict(calibration.get("daily_offset_um"))
    current = required_machine_positions_payload(params)
    target_axes = {
        axis: axis_value(entry_pose, tower, axis) + finite_float(offset.get(axis), f"{target}.daily_offset_um.{axis}")
        for axis in MACHINE_AXES
    }
    moves = ordered_tower_moves(
        tower=tower,
        current_positions=current,
        target_axes=target_axes,
        phase=f"{target}_entry_to_{entry_position_id}",
        note="stored entry plus daily calibration offset",
    )
    transition_id = "entry_ball_1" if target == "ball_1" else "entry_ball_2"
    transitions = as_dict(memory.setdefault("transitions", {}))
    transitions[transition_id] = {
        "transition_id": transition_id,
        "target": target,
        "kind": "calibrated_entry",
        "status": "pending",
        "next_index": 0,
        "created_at_utc": utc_now_text(),
        "anchor_machine_positions_um": deepcopy_json(current),
        "planned_moves": deepcopy_json(moves),
        "target_axes_um": deepcopy_json(target_axes),
        "daily_offset_um": deepcopy_json(offset),
        "calibration_offset_used": True,
        "calibration_offset_reuse_allowed": False,
    }
    memory["transitions"] = transitions
    persist_memory(memory, params)
    return flatten_moves(
        moves,
        action="entry_move_requested",
        status=f"{target} entry move targets stored {entry_position_id} plus the daily calibration offset",
        extra={
            "target": target,
            "tower": tower,
            "entry_position_id": entry_position_id,
            "daily_offset_um": deepcopy_json(offset),
            "target_axes_um": target_axes,
            "calibration_offset_used": True,
            "calibration_offset_reuse_allowed": False,
        },
    )


def ordered_tower_moves(
    *,
    tower: str,
    current_positions: JsonDict,
    target_axes: JsonDict,
    phase: str,
    note: str,
    metadata_by_axis: dict[str, JsonDict] | None = None,
) -> list[JsonDict]:
    metadata_by_axis = metadata_by_axis or {}
    current_y = axis_value(current_positions, tower, "machine_y_um")
    target_y = finite_float(target_axes.get("machine_y_um", current_y), f"{tower}.target.machine_y_um")
    order = []
    # machine_y_um increases upward (confirmed against the real machine: a
    # larger Align_Y value means the tower is physically higher); a larger
    # target_y is therefore a rise, so rise first, matching the fixed axis
    # order every other transition kind uses (never descend before lateral
    # motion is committed).
    if "machine_y_um" in target_axes and target_y > current_y:
        order.append("machine_y_um")
    for axis in ("machine_x_um", "machine_z_um"):
        if axis in target_axes:
            order.append(axis)
    if "machine_y_um" in target_axes and "machine_y_um" not in order:
        order.append("machine_y_um")
    moves = []
    for axis in order:
        target_um = finite_float(target_axes[axis], f"{tower}.{axis}.target")
        moves.append(
            move_payload(
                stage=stage_for(tower, axis),
                target_um=target_um,
                current_um=axis_value(current_positions, tower, axis),
                phase=phase,
                note=note,
                metadata=metadata_by_axis.get(axis),
            )
        )
    return moves


def record_capture(params: JsonDict) -> JsonDict:
    capture_id = required_text(params, "capture_id")
    spec = as_dict(CAPTURE_SPECS.get(capture_id))
    if not spec:
        raise ValueError(f"unsupported capture_id {capture_id}")

    review_session = as_dict(params.get("review_session"))
    if not review_session:
        review_session = open_review_ui(params)

    if str(review_session.get("action") or "") == "retake_requested":
        return {
            "schema_version": SCHEMA_VERSION,
            "ok": True,
            "action": "retake_requested",
            "status": f"operator requested a fresh image for {capture_id}; YASE must re-query stages and grab again",
            "move_count": 0,
            "memory_updated": False,
        }
    if review_session.get("cancelled") is True or str(review_session.get("action") or "") == "cancelled":
        return {
            "schema_version": SCHEMA_VERSION,
            "ok": False,
            "action": "cancelled",
            "status": f"operator cancelled review for {capture_id}; memory was not updated",
            "move_count": 0,
            "memory_updated": False,
        }

    before, after = capture_pose_pair(params)
    validate_reviewed_capture(capture_id, review_session)
    memory = load_memory(params)
    invalidate_downstream_for_capture(memory, capture_id)

    records = as_dict(memory.setdefault("capture_records", {}))
    previous = as_dict(records.get(capture_id))
    revision = int(previous.get("revision") or 0) + 1
    if previous:
        history = memory.setdefault("capture_history", {})
        prior = history.get(capture_id)
        if not isinstance(prior, list):
            prior = []
        archived = deepcopy_json(previous)
        archived["superseded_at_utc"] = utc_now_text()
        prior.append(archived)
        history[capture_id] = prior

    image_path = required_text(params, "image_path")
    record = {
        "capture_id": capture_id,
        "position_id": spec["position_id"],
        "target": spec["target"],
        "view": spec["view"],
        "revision": revision,
        "recorded_at_utc": utc_now_text(),
        "image_path": image_path,
        "image_dimensions_px": image_dimensions_payload(image_path, review_session),
        "session": deepcopy_json(review_session),
        "machine_positions_before_grab_um": before,
        "machine_positions_after_grab_um": after,
        "machine_positions_um": after,
        "camera_settings": capture_settings_payload(params, after),
        "fresh_pose_contract": {
            "retake_button_requeries_machine_coordinates": True,
            "pose_source": "YASE QueryStage before and after the exact reviewed grab",
        },
    }
    records[capture_id] = record
    memory["capture_records"] = records
    update_position_anchors_after_capture(memory, capture_id, record)
    persist_memory(memory, params)
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "capture_recorded",
        "status": f"recorded reviewed cleanroom capture {capture_id} revision {revision}",
        "move_count": 0,
        "capture_id": capture_id,
        "revision": revision,
        "confirmed_role_count": len(ROLE_SPECS[capture_id]),
        "memory_updated": True,
    }


def open_review_ui(params: JsonDict) -> JsonDict:
    runner = Path(__file__).with_name("cleanroom_review_ui.py")
    if not runner.is_file():
        raise ValueError("cleanroom_review_ui.py is missing and no review_session was supplied")
    payload = deepcopy_json(params)
    with tempfile.TemporaryDirectory(prefix="cleanroom_review_") as temp_dir:
        request_path = Path(temp_dir) / "request.json"
        result_path = Path(temp_dir) / "result.json"
        payload["result_path"] = str(result_path)
        request_path.write_text(json.dumps(payload), encoding="utf-8")
        subprocess.run([sys.executable, str(runner), str(request_path), str(result_path)], check=True)
        if not result_path.is_file():
            raise ValueError("review UI exited without writing a result")
        return json.loads(result_path.read_text(encoding="utf-8"))


def validate_reviewed_capture(capture_id: str, session: JsonDict) -> None:
    required = ROLE_SPECS[capture_id]
    confirmed = confirmed_roles(session)
    missing = [role for role in required if role not in confirmed]
    if missing:
        raise ValueError(f"capture {capture_id} is missing confirmed roles: {', '.join(missing)}")


def confirmed_roles(session: JsonDict) -> set[str]:
    roles: set[str] = set()
    selected = as_dict(session.get("selected_recognition"))
    for key, value in selected.items():
        if key in ROLE_SPECS.get(str(session.get("capture_id") or ""), []) and isinstance(value, dict):
            roles.add(key)
        items = value if isinstance(value, list) else [value]
        for item in items:
            item_dict = as_dict(item)
            role = str(item_dict.get("feature_role") or item_dict.get("role") or "").strip()
            if role and role != "ignore":
                roles.add(role)
    for item in session.get("items") or []:
        item_dict = as_dict(item)
        role = str(item_dict.get("feature_role") or item_dict.get("role") or "").strip()
        if role and role != "ignore":
            roles.add(role)
    return roles


def image_dimensions_payload(image_path: str, session: JsonDict) -> JsonDict:
    width = session.get("image_width_px")
    height = session.get("image_height_px")
    if width is not None and height is not None:
        return {"image_width_px": int(finite_float(width, "image_width_px")), "image_height_px": int(finite_float(height, "image_height_px"))}
    path = Path(image_path)
    if path.is_file():
        try:
            return bmp_dimensions(path)
        except Exception:
            pass
    return {"image_width_px": 0, "image_height_px": 0}


def bmp_dimensions(path: Path) -> JsonDict:
    with path.open("rb") as handle:
        header = handle.read(26)
    if len(header) < 26 or header[:2] != b"BM":
        raise ValueError("not a BMP file")
    width = int.from_bytes(header[18:22], "little", signed=True)
    height = int.from_bytes(header[22:26], "little", signed=True)
    return {"image_width_px": abs(width), "image_height_px": abs(height)}


def capture_settings_payload(params: JsonDict, after_pose: JsonDict) -> JsonDict:
    settings = as_dict(params.get("camera_settings"))
    result = deepcopy_json(settings)
    if not result:
        capture_id = str(params.get("capture_id") or "")
        result = capture_settings(load_cleanroom_data(params), capture_id)
    result["recorded_zoom_um"] = axis_value(after_pose, "zoom", "zoom_um")
    result["recorded_camera_pose_um"] = deepcopy_json(after_pose.get("camera"))
    return result


def invalidate_downstream_for_capture(memory: JsonDict, capture_id: str) -> None:
    spec = as_dict(CAPTURE_SPECS.get(capture_id))
    target = str(spec.get("target") or "")
    order = CAPTURE_ORDER_BY_TARGET.get(target, [])
    if capture_id not in order:
        return
    current_and_downstream_captures = set(order[order.index(capture_id) :])
    downstream_captures = set(order[order.index(capture_id) + 1 :])
    for downstream in downstream_captures:
        as_dict(memory.get("capture_records")).pop(downstream, None)
    transitions = as_dict(memory.get("transitions"))
    for transition_id, transition_spec in TRANSITION_SPECS.items():
        if transition_spec.get("target") == target and any(
            source in current_and_downstream_captures
            for source in source_capture_ids_for_transition(transition_spec)
        ):
            transitions.pop(transition_id, None)
    # Only clear a position anchor if the capture it was actually built from
    # (not just any capture belonging to the same target) is being
    # re-recorded now or purged as downstream of an earlier retake. A capture
    # unrelated to that anchor's own source has no bearing on whether the
    # anchor is still valid.
    y_tracking = as_dict(memory.get("y_position_tracking"))
    y_anchor = as_dict(y_tracking.get(target))
    if y_anchor and str(y_anchor.get("source_capture_id") or "") in current_and_downstream_captures:
        y_tracking.pop(target, None)
    xz_tracking = as_dict(memory.get("xz_position_tracking"))
    xz_anchor = as_dict(xz_tracking.get(target))
    if xz_anchor and (
        str(xz_anchor.get("source_reference_capture_id") or "") in current_and_downstream_captures
        or str(xz_anchor.get("source_ball_capture_id") or "") in current_and_downstream_captures
    ):
        xz_tracking.pop(target, None)
    workflow_status = as_dict(memory.get("workflow_status"))
    workflow_status.pop(target, None)


def update_position_anchors_after_capture(memory: JsonDict, capture_id: str, record: JsonDict) -> None:
    target = str(record.get("target") or "")
    tower = TARGET_TOWER.get(target)
    if not tower:
        return
    session = as_dict(record.get("session"))
    machine_positions = as_dict(record.get("machine_positions_um"))

    if Y_ANCHOR_SOURCE_CAPTURE.get(target) == capture_id:
        side = side_center_y_down_um(session, f"{target}_side_ball")
        measured_machine_y_um = axis_value(machine_positions, tower, "machine_y_um")
        measured_side_y_down_um = finite_float(side["side_y_down_um"], "side_y_down_um")
        # machine_y_um increases upward while side_y_down_um increases toward
        # the floor (opposite physical directions), so the machine coordinate
        # at which the ball would read exactly 0 (level with trench_top_surface)
        # is the SUM of the two measured values, not their difference.
        as_dict(memory.setdefault("y_position_tracking", {}))[target] = {
            "target": target,
            "source_capture_id": capture_id,
            "source_capture_revision": int(record.get("revision") or 0),
            "zero_machine_y_um": measured_machine_y_um + measured_side_y_down_um,
            "recorded_at_utc": utc_now_text(),
        }

    if XZ_ANCHOR_BALL_CAPTURE.get(target) == capture_id:
        reference_capture_id = XZ_ANCHOR_REFERENCE_CAPTURE[target]
        reference_record = as_dict(as_dict(memory.get("capture_records")).get(reference_capture_id))
        if reference_record:
            measurement = top_ball_measurement(
                memory,
                reference_capture_id=reference_capture_id,
                ball_capture_id=capture_id,
                target=target,
            )
            measured_machine_x_um = axis_value(machine_positions, tower, "machine_x_um")
            measured_machine_z_um = axis_value(machine_positions, tower, "machine_z_um")
            # machine_x_um/machine_z_um and the edge-relative measurement move
            # together (same direction), so the machine coordinate at which
            # the ball would read exactly 0 (on the rectangle's edge / its
            # short-axis center) is the DIFFERENCE of the two measured values.
            as_dict(memory.setdefault("xz_position_tracking", {}))[target] = {
                "target": target,
                "source_reference_capture_id": reference_capture_id,
                "source_reference_capture_revision": int(reference_record.get("revision") or 0),
                "source_ball_capture_id": capture_id,
                "source_ball_capture_revision": int(record.get("revision") or 0),
                "zero_machine_x_um": measured_machine_x_um - finite_float(measurement["measured_machine_x_um"], "measured x"),
                "zero_machine_z_um": measured_machine_z_um - finite_float(measurement["measured_machine_z_um"], "measured z"),
                "recorded_at_utc": utc_now_text(),
            }


def y_position_anchor(memory: JsonDict, target: str) -> JsonDict:
    anchor = as_dict(as_dict(memory.get("y_position_tracking")).get(target))
    if not anchor:
        raise ValueError(
            f"{target} has no recorded Y anchor; capture {Y_ANCHOR_SOURCE_CAPTURE.get(target)} first"
        )
    return anchor


def current_tracked_side_y_down_um(memory: JsonDict, target: str, current_positions: JsonDict) -> float:
    anchor = y_position_anchor(memory, target)
    tower = TARGET_TOWER[target]
    current_raw_y = axis_value(current_positions, tower, "machine_y_um")
    zero_machine_y_um = finite_float(anchor["zero_machine_y_um"], f"{target}.y_anchor.zero_machine_y_um")
    # Inverse of the write-side sum: side_y_down_um = zero - current, since
    # machine_y_um increases upward and side_y_down_um increases downward.
    return zero_machine_y_um - current_raw_y


def xz_position_anchor(memory: JsonDict, target: str) -> JsonDict:
    anchor = as_dict(as_dict(memory.get("xz_position_tracking")).get(target))
    if not anchor:
        raise ValueError(
            f"{target} has no recorded X/Z anchor; capture {XZ_ANCHOR_BALL_CAPTURE.get(target)} first"
        )
    return anchor


def current_tracked_xz_um(memory: JsonDict, target: str, current_positions: JsonDict) -> tuple[float, float]:
    anchor = xz_position_anchor(memory, target)
    tower = TARGET_TOWER[target]
    current_raw_x = axis_value(current_positions, tower, "machine_x_um")
    current_raw_z = axis_value(current_positions, tower, "machine_z_um")
    zero_machine_x_um = finite_float(anchor["zero_machine_x_um"], f"{target}.xz_anchor.zero_machine_x_um")
    zero_machine_z_um = finite_float(anchor["zero_machine_z_um"], f"{target}.xz_anchor.zero_machine_z_um")
    return current_raw_x - zero_machine_x_um, current_raw_z - zero_machine_z_um


def recorded_capture(memory: JsonDict, capture_id: str) -> JsonDict:
    record = as_dict(as_dict(memory.get("capture_records")).get(capture_id))
    if not record:
        raise ValueError(f"reviewed capture {capture_id} is required")
    return record


def selected_items(session: JsonDict) -> list[JsonDict]:
    result: list[JsonDict] = []
    selected = as_dict(session.get("selected_recognition"))
    for key, value in selected.items():
        if isinstance(value, dict):
            item = deepcopy_json(value)
            item.setdefault("feature_role", key)
            result.append(item)
        elif isinstance(value, list):
            for raw in value:
                item = as_dict(raw)
                if item:
                    result.append(item)
    for raw in session.get("items") or []:
        item = as_dict(raw)
        if item:
            result.append(item)
    return result


def item_for_role(session: JsonDict, role: str) -> JsonDict:
    matches = [
        item
        for item in selected_items(session)
        if str(item.get("feature_role") or item.get("role") or "").strip() == role
    ]
    if len(matches) != 1:
        raise ValueError(f"review session must contain exactly one confirmed {role}; found {len(matches)}")
    return matches[0]


def circle_for_role(session: JsonDict, role: str) -> Circle:
    item = item_for_role(session, role)
    if str(item.get("shape_kind") or "") != "circle":
        raise ValueError(f"{role} must be a circle")
    shape = as_dict(item.get("shape"))
    return Circle(
        x=finite_float(shape.get("x"), f"{role}.shape.x"),
        y=finite_float(shape.get("y"), f"{role}.shape.y"),
        radius=positive_float(shape.get("radius"), f"{role}.shape.radius"),
    )


def line_for_role(session: JsonDict, role: str) -> Line:
    item = item_for_role(session, role)
    if str(item.get("shape_kind") or "") != "line":
        raise ValueError(f"{role} must be a line")
    shape = as_dict(item.get("shape"))
    return Line(
        x1=finite_float(shape.get("x1"), f"{role}.shape.x1"),
        y1=finite_float(shape.get("y1"), f"{role}.shape.y1"),
        x2=finite_float(shape.get("x2"), f"{role}.shape.x2"),
        y2=finite_float(shape.get("y2"), f"{role}.shape.y2"),
    )


def rectangle_for_role(session: JsonDict, role: str) -> Rectangle:
    item = item_for_role(session, role)
    if str(item.get("shape_kind") or "") != "rectangle":
        raise ValueError(f"{role} must be a rectangle")
    shape = as_dict(item.get("shape"))
    corners_raw = shape.get("corners")
    if isinstance(corners_raw, list) and len(corners_raw) >= 4:
        corners = tuple(
            (finite_float(as_dict(c).get("x"), f"{role}.corner.x"), finite_float(as_dict(c).get("y"), f"{role}.corner.y"))
            for c in corners_raw[:4]
        )
    else:
        x1 = finite_float(shape.get("x1"), f"{role}.shape.x1")
        y1 = finite_float(shape.get("y1"), f"{role}.shape.y1")
        x2 = finite_float(shape.get("x2"), f"{role}.shape.x2")
        y2 = finite_float(shape.get("y2"), f"{role}.shape.y2")
        corners = ((x1, y1), (x2, y1), (x2, y2), (x1, y2))
    return Rectangle(corners=corners)


def ball_um_per_pixel(circle: Circle) -> float:
    return DEFAULT_BALL_DIAMETER_UM / (2.0 * positive_float(circle.radius, "ball radius px"))


def side_geometry(session: JsonDict, ball_role: str) -> JsonDict:
    top_line = line_for_role(session, "trench_top_surface")
    floor_line = line_for_role(session, "trench_bottom_floor")
    top_y = top_line.y_mid
    floor_y = floor_line.y_mid
    signed_separation_px = floor_y - top_y
    if abs(signed_separation_px) <= 1e-12:
        raise ValueError("side-view direction is invalid: trench floor and top surface have the same image y")
    separation_px = abs(signed_separation_px)
    # Scale is self-calibrated from the ball's own known physical radius (same
    # method ball_um_per_pixel() already uses for the top view), not from the
    # trench_top_surface/trench_bottom_floor line separation. Those two lines
    # are manually drawn only ~50-70px apart - far shorter than the ball's own
    # diameter - so trusting them for *scale* (rather than only for direction)
    # let a few pixels of drawing imprecision get amplified once extrapolated
    # out to the ball's actual position, which is what produced a real Y drop
    # roughly double what was expected. See COMMON_MISTAKES.md item 25.
    ball = circle_for_role(session, ball_role)
    um_per_pixel = ball_um_per_pixel(ball)
    image_down_sign = 1.0 if signed_separation_px > 0.0 else -1.0
    signed_um_per_pixel = um_per_pixel * image_down_sign
    return {
        "top_y_px": top_y,
        "floor_y_px": floor_y,
        "separation_px": separation_px,
        "signed_separation_px": signed_separation_px,
        "um_per_pixel": um_per_pixel,
        "signed_um_per_pixel": signed_um_per_pixel,
        "image_y_per_um": 1.0 / signed_um_per_pixel,
        "image_y_down_to_side_y_sign": image_down_sign,
        "coordinate_rule": (
            "physical side_y_um is positive from trench_top_surface toward trench_bottom_floor; "
            "scale is self-calibrated from the ball's own known radius; direction comes from "
            "whichever of trench_top_surface/trench_bottom_floor has the larger image y"
        ),
    }


def side_center_y_down_um(session: JsonDict, ball_role: str) -> JsonDict:
    ball = circle_for_role(session, ball_role)
    geometry = side_geometry(session, ball_role)
    y_um = (ball.y - geometry["top_y_px"]) * geometry["signed_um_per_pixel"]
    return {
        "ball_center_y_px": ball.y,
        "side_y_down_um": y_um,
        "side_y_um": y_um,
        "um_per_pixel": geometry["um_per_pixel"],
        "signed_um_per_pixel": geometry["signed_um_per_pixel"],
        "top_y_px": geometry["top_y_px"],
        "floor_y_px": geometry["floor_y_px"],
    }


def coarse_to_trench_deltas(memory: JsonDict, spec: JsonDict) -> JsonDict:
    target = str(spec["target"])
    capture_id = str(spec["coarse_capture_id"])
    session = as_dict(recorded_capture(memory, capture_id).get("session"))
    ball_role = f"{target}_gross_ball"
    side_ball_role = f"{target}_side_ball"
    ball = circle_for_role(session, ball_role)
    um_per_pixel_top = ball_um_per_pixel(ball)
    wall_role = "trench_side_left" if target == "ball_1" else "trench_side_right"
    wall = line_for_role(session, wall_role)
    wall_x = wall.x_mid
    side_offset_um = DEFAULT_BALL_RADIUS_UM + TRENCH_SIDE_SURFACE_GAP_UM
    if target == "ball_1":
        target_ball_x_px = wall_x + side_offset_um / um_per_pixel_top
    else:
        target_ball_x_px = wall_x - side_offset_um / um_per_pixel_top
    delta_x_um = (target_ball_x_px - ball.x) * um_per_pixel_top

    chip = line_for_role(session, "chip_reference")
    delta_z_um = -(chip.y_mid - ball.y) * um_per_pixel_top

    side_ball = circle_for_role(session, side_ball_role)
    side = side_geometry(session, side_ball_role)
    current_side_y_um = (side_ball.y - side["top_y_px"]) * side["signed_um_per_pixel"]
    current_gap_surface_to_floor_um = TRENCH_TOP_TO_FLOOR_UM - current_side_y_um - DEFAULT_BALL_RADIUS_UM
    # Positive here means "move further down, toward the floor" in
    # side_y_down_um terms. machine_y_um increases upward -- the opposite
    # physical direction -- so the machine_y_um delta is this negated.
    delta_side_y_down_um = current_gap_surface_to_floor_um - TRENCH_COARSE_FLOOR_CLEARANCE_UM
    target_side_y_um = TRENCH_TOP_TO_FLOOR_UM - (TRENCH_COARSE_FLOOR_CLEARANCE_UM + DEFAULT_BALL_RADIUS_UM)
    return {
        "machine_x_um": delta_x_um,
        "machine_z_um": delta_z_um,
        "machine_y_um": -delta_side_y_down_um,
        "target_side_y_down_um": target_side_y_um,
        "measurement": {
            "source_capture_id": capture_id,
            "top_um_per_pixel": um_per_pixel_top,
            "side_um_per_pixel": side["um_per_pixel"],
            "wall_role": wall_role,
            "side_y_rule": side["coordinate_rule"],
        },
    }


def rectangle_frame(rectangle: Rectangle) -> JsonDict:
    corners = rectangle.corners
    if len(corners) != 4:
        raise ValueError("laser rectangle requires four corners")
    center_x = sum(point[0] for point in corners) / 4.0
    center_y = sum(point[1] for point in corners) / 4.0
    edges = []
    for index, start in enumerate(corners):
        end = corners[(index + 1) % 4]
        dx = end[0] - start[0]
        dy = end[1] - start[1]
        length = math.hypot(dx, dy)
        if length <= 0:
            raise ValueError("laser rectangle has a zero-length edge")
        edges.append((length, dx, dy, index))
    long_length, long_dx, long_dy, long_index = max(edges, key=lambda item: item[0])
    short_length = min(item[0] for item in edges)
    ux = long_dx / long_length
    uy = long_dy / long_length
    if ux < 0 or (abs(ux) < 1e-12 and uy > 0):
        ux = -ux
        uy = -uy
    zx = uy
    zy = -ux
    scale = LASER_RECTANGLE_SHORT_EDGE_UM / short_length
    local = []
    for x, y in corners:
        dx = x - center_x
        dy = y - center_y
        local.append({"machine_x_um": (dx * ux + dy * uy) * scale, "machine_z_um": (dx * zx + dy * zy) * scale})
    return {
        "center_px": {"x": center_x, "y": center_y},
        "machine_x_axis_image_unit": {"x": ux, "y": uy},
        "machine_z_axis_image_unit": {"x": zx, "y": zy},
        "short_edge_length_px": short_length,
        "long_edge_length_px": long_length,
        "long_edge_index": long_index,
        "um_per_pixel": scale,
        "right_short_edge_x_um": max(point["machine_x_um"] for point in local),
        "top_edge_z_um": max(point["machine_z_um"] for point in local),
        "bottom_edge_z_um": min(point["machine_z_um"] for point in local),
    }


def project_delta_to_rectangle_frame(delta_px: JsonDict, frame: JsonDict) -> JsonDict:
    dx = finite_float(delta_px.get("image_x_px"), "image_delta.image_x_px")
    dy = finite_float(delta_px.get("image_y_px"), "image_delta.image_y_px")
    x_axis = as_dict(frame["machine_x_axis_image_unit"])
    z_axis = as_dict(frame["machine_z_axis_image_unit"])
    scale = finite_float(frame["um_per_pixel"], "rectangle.um_per_pixel")
    return {
        "machine_x_um": (dx * finite_float(x_axis["x"], "x_axis.x") + dy * finite_float(x_axis["y"], "x_axis.y")) * scale,
        "machine_z_um": (dx * finite_float(z_axis["x"], "z_axis.x") + dy * finite_float(z_axis["y"], "z_axis.y")) * scale,
    }


def top_ball_relative_to_laser_same_capture(session: JsonDict, ball_role: str) -> JsonDict:
    rectangle = rectangle_for_role(session, "laser_reference")
    ball = circle_for_role(session, ball_role)
    frame = rectangle_frame(rectangle)
    center = as_dict(frame["center_px"])
    delta_px = {"image_x_px": ball.x - center["x"], "image_y_px": ball.y - center["y"]}
    measured = project_delta_to_rectangle_frame(delta_px, frame)
    return {"measured_machine_x_um": measured["machine_x_um"], "measured_machine_z_um": measured["machine_z_um"], "laser_rectangle_frame": frame}


def rise_and_clear_deltas(memory: JsonDict, spec: JsonDict) -> JsonDict:
    target = str(spec["target"])
    refine_record = recorded_capture(memory, str(spec["refine_capture_id"]))
    refine_session = as_dict(refine_record.get("session"))
    side_role = f"{target}_side_ball"
    side = side_center_y_down_um(refine_session, side_role)
    current_side_y_um = finite_float(side["side_y_down_um"], "current_side_y_down_um")
    target_side_y_um = -(TRENCH_RAISED_TOP_CLEARANCE_UM + DEFAULT_BALL_RADIUS_UM)
    # Positive here means "move further down, toward the floor" in
    # side_y_down_um terms. machine_y_um increases upward -- the opposite
    # physical direction -- so the machine_y_um delta is this negated.
    delta_side_y_down_um = target_side_y_um - current_side_y_um

    coarse_record = recorded_capture(memory, str(spec["coarse_capture_id"]))
    coarse_session = as_dict(coarse_record.get("session"))
    ball_role = f"{target}_gross_ball"
    top = top_ball_relative_to_laser_same_capture(coarse_session, ball_role)
    frame = as_dict(top["laser_rectangle_frame"])
    target_x_um = finite_float(frame["right_short_edge_x_um"], "right_short_edge_x_um") - DEFAULT_BALL_RADIUS_UM
    if target == "ball_1":
        target_z_um = finite_float(frame["top_edge_z_um"], "top_edge_z_um") + LASER_CLEARANCE_UM + DEFAULT_BALL_RADIUS_UM
    else:
        target_z_um = finite_float(frame["bottom_edge_z_um"], "bottom_edge_z_um") - LASER_CLEARANCE_UM - DEFAULT_BALL_RADIUS_UM
    delta_x_um = target_x_um - finite_float(top["measured_machine_x_um"], "measured_machine_x_um")
    delta_z_um = target_z_um - finite_float(top["measured_machine_z_um"], "measured_machine_z_um")
    return {
        "machine_y_um": -delta_side_y_down_um,
        "machine_x_um": delta_x_um,
        "machine_z_um": delta_z_um,
        "target_side_y_down_um": target_side_y_um,
        "measurement": {
            "refine_capture_id": spec["refine_capture_id"],
            "coarse_capture_id": spec["coarse_capture_id"],
            "current_side_y_down_um": current_side_y_um,
            "target_laser_clear_x_um": target_x_um,
            "target_laser_clear_z_um": target_z_um,
        },
    }


def top_ball_measurement(memory: JsonDict, *, reference_capture_id: str, ball_capture_id: str, target: str) -> JsonDict:
    reference_record = recorded_capture(memory, reference_capture_id)
    ball_record = recorded_capture(memory, ball_capture_id)
    reference_session = as_dict(reference_record.get("session"))
    ball_session = as_dict(ball_record.get("session"))
    rectangle = rectangle_for_role(reference_session, "laser_reference")
    ball = circle_for_role(ball_session, f"{target}_top_ball")
    frame = rectangle_frame(rectangle)
    center = as_dict(frame["center_px"])
    scale = finite_float(frame["um_per_pixel"], "rectangle.um_per_pixel")

    reference_pose = normalize_machine_positions(as_dict(reference_record.get("machine_positions_um")))
    ball_pose = normalize_machine_positions(as_dict(ball_record.get("machine_positions_um")))
    camera_compensation_px = {
        "image_x_px": (axis_value(ball_pose, "camera", "machine_x_um") - axis_value(reference_pose, "camera", "machine_x_um")) / scale,
        "image_y_px": -(axis_value(ball_pose, "camera", "machine_z_um") - axis_value(reference_pose, "camera", "machine_z_um")) / scale,
    }
    image_delta_px = {
        "image_x_px": ball.x - finite_float(center["x"], "rectangle.center.x"),
        "image_y_px": ball.y - finite_float(center["y"], "rectangle.center.y"),
    }
    compensated = {
        "image_x_px": image_delta_px["image_x_px"] + camera_compensation_px["image_x_px"],
        "image_y_px": image_delta_px["image_y_px"] + camera_compensation_px["image_y_px"],
    }
    measured = project_delta_to_rectangle_frame(compensated, frame)
    source_edge_x_um = finite_float(frame["right_short_edge_x_um"], "right_short_edge_x_um")
    return {
        "reference_capture_id": reference_capture_id,
        "ball_capture_id": ball_capture_id,
        "reference_center_px": deepcopy_json(center),
        "ball_center_px": {"x": ball.x, "y": ball.y},
        "image_delta_ball_minus_reference_px": image_delta_px,
        "camera_compensation_px_equivalent": camera_compensation_px,
        "image_delta_camera_compensated_px": compensated,
        "laser_rectangle_frame": frame,
        # Shift from centroid-relative to source-edge-relative so this lines up
        # with FINAL_TARGETS_UM's machine_x_um (see the comment above that table).
        "measured_machine_x_um": measured["machine_x_um"] - source_edge_x_um,
        "measured_machine_z_um": measured["machine_z_um"],
    }


def final_place_deltas(memory: JsonDict, spec: JsonDict, current_positions: JsonDict) -> JsonDict:
    target = str(spec["target"])
    desired = FINAL_TARGETS_UM[target]
    current_x, current_z = current_tracked_xz_um(memory, target, current_positions)
    current_y = current_tracked_side_y_down_um(memory, target, current_positions)
    return {
        "machine_x_um": desired["machine_x_um"] - current_x,
        "machine_z_um": desired["machine_z_um"] - current_z,
        "machine_y_um": desired["machine_y_um"] - current_y,
        "target_side_y_down_um": desired["machine_y_um"],
        "measurement": {
            "source": "position_anchors",
            "xz_anchor": deepcopy_json(xz_position_anchor(memory, target)),
            "y_anchor": deepcopy_json(y_position_anchor(memory, target)),
            "current_tracked_machine_x_um": current_x,
            "current_tracked_machine_z_um": current_z,
            "current_tracked_side_y_down_um": current_y,
        },
        "target_coordinates_um": deepcopy_json(desired),
    }


def next_transition_move(params: JsonDict) -> JsonDict:
    transition_id = required_text(params, "transition_id")
    spec = as_dict(TRANSITION_SPECS.get(transition_id))
    if not spec:
        raise ValueError(f"unsupported transition_id {transition_id}")
    current_positions = required_machine_positions_payload(params)
    memory = load_memory(params)
    transitions = as_dict(memory.setdefault("transitions", {}))
    plan = as_dict(transitions.get(transition_id))
    if not plan or str(plan.get("status") or "") not in {"pending", "complete"}:
        plan = build_transition_plan(memory, transition_id, spec, current_positions)
        transitions[transition_id] = plan
        memory["transitions"] = transitions
        persist_memory(memory, params)
    if str(plan.get("status") or "") == "complete":
        return flatten_moves([], action="transition_complete", status=f"{transition_id} already complete")
    return next_pending_plan_move(plan, transition_id)


def build_transition_plan(memory: JsonDict, transition_id: str, spec: JsonDict, current_positions: JsonDict) -> JsonDict:
    target = str(spec["target"])
    tower = TARGET_TOWER[target]
    kind = str(spec["kind"])
    if kind == "coarse_to_trench":
        deltas = coarse_to_trench_deltas(memory, spec)
        order = ("machine_x_um", "machine_z_um", "machine_y_um")
    elif kind == "rise_and_clear_laser":
        deltas = rise_and_clear_deltas(memory, spec)
        order = ("machine_y_um", "machine_x_um", "machine_z_um")
    elif kind == "final_place":
        deltas = final_place_deltas(memory, spec, current_positions)
        order = ("machine_x_um", "machine_z_um", "machine_y_um")
    else:
        raise ValueError(f"unsupported transition kind {kind}")
    moves = []
    for axis in order:
        if axis not in deltas:
            continue
        target_um = axis_value(current_positions, tower, axis) + finite_float(deltas[axis], f"{transition_id}.{axis}")
        metadata: JsonDict = {"transition_id": transition_id, "target": target, "axis": axis}
        moves.append(
            move_payload(
                stage=stage_for(tower, axis),
                target_um=target_um,
                current_um=axis_value(current_positions, tower, axis),
                phase=transition_id,
                note="vision-derived absolute target anchored at transition start",
                metadata=metadata,
            )
        )
    revisions = {
        capture_id: int(recorded_capture(memory, capture_id).get("revision") or 0)
        for capture_id in source_capture_ids_for_transition(spec)
    }
    return {
        "transition_id": transition_id,
        "target": target,
        "kind": kind,
        "status": "pending",
        "next_index": 0,
        "created_at_utc": utc_now_text(),
        "anchor_machine_positions_um": deepcopy_json(current_positions),
        "source_capture_revisions": revisions,
        "deltas_um": {axis: deltas[axis] for axis in MACHINE_AXES if axis in deltas},
        "measurement": deepcopy_json(deltas.get("measurement")),
        "planned_moves": moves,
    }


def source_capture_ids_for_transition(spec: JsonDict) -> list[str]:
    return [
        str(spec[key])
        for key in ("coarse_capture_id", "refine_capture_id", "laser_capture_id", "ball_capture_id")
        if spec.get(key)
    ]


def next_pending_plan_move(plan: JsonDict, transition_id: str) -> JsonDict:
    moves = list(plan.get("planned_moves") or [])
    next_index = int(plan.get("next_index") or 0)
    if next_index >= len(moves):
        plan["status"] = "complete"
        plan["completed_at_utc"] = utc_now_text()
        return flatten_moves([], action="transition_complete", status=f"{transition_id} complete")
    move = as_dict(moves[next_index])
    return flatten_moves(
        [move],
        action="move_requested",
        status=f"{transition_id} move {next_index + 1} of {len(moves)} requested",
        extra={"transition_id": transition_id, "move_index": next_index},
    )


def record_applied_move(params: JsonDict) -> JsonDict:
    transition_id = required_text(params, "transition_id")
    stage = required_text(params, "stage")
    post_positions = required_machine_positions_payload(params)
    memory = load_memory(params)
    plan = as_dict(as_dict(memory.get("transitions")).get(transition_id))
    if not plan:
        raise ValueError(f"transition {transition_id} has no pending plan")
    moves = list(plan.get("planned_moves") or [])
    index = int(plan.get("next_index") or 0)
    if index >= len(moves):
        plan["status"] = "complete"
    else:
        expected = as_dict(moves[index])
        if str(expected.get("stage") or "") != stage:
            raise ValueError(f"applied stage {stage} does not match expected {expected.get('stage')}")
        applied = plan.get("applied_moves")
        if not isinstance(applied, list):
            applied = []
        applied.append({"stage": stage, "recorded_at_utc": utc_now_text(), "post_move_positions_um": post_positions})
        plan["applied_moves"] = applied
        plan["next_index"] = index + 1
        if plan["next_index"] >= len(moves):
            plan["status"] = "complete"
            plan["completed_at_utc"] = utc_now_text()
    as_dict(memory.setdefault("transitions", {}))[transition_id] = plan
    persist_memory(memory, params)
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "move_recorded",
        "status": f"recorded {stage} for {transition_id}",
        "move_count": 0,
        "transition_id": transition_id,
        "complete": str(plan.get("status") or "") == "complete",
    }


def mark_workflow_ready(params: JsonDict) -> JsonDict:
    target = required_text(params, "target")
    if target not in TARGET_TOWER:
        raise ValueError("target must be ball_1 or ball_2")
    memory = load_memory(params)
    required_captures = CAPTURE_ORDER_BY_TARGET[target]
    missing = [capture_id for capture_id in required_captures if not as_dict(memory.get("capture_records")).get(capture_id)]
    if missing:
        raise ValueError(f"{target} workflow cannot be ready; missing captures: {', '.join(missing)}")
    workflow_status = as_dict(memory.setdefault("workflow_status", {}))
    workflow_status[target] = {"status": "ready_for_final", "updated_at_utc": utc_now_text()}
    persist_memory(memory, params)
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "workflow_ready_for_final",
        "status": f"{target} workflow is ready for final placement",
        "move_count": 0,
    }


def final_ball_to_laser(params: JsonDict) -> JsonDict:
    memory = load_memory(params)
    current_positions = required_machine_positions_payload(params)
    compact = {}
    for target in ("ball_1", "ball_2"):
        current_x, current_z = current_tracked_xz_um(memory, target, current_positions)
        current_y = current_tracked_side_y_down_um(memory, target, current_positions)
        compact[target] = {
            "machine_x_um": current_x,
            "machine_y_um": current_y,
            "machine_z_um": current_z,
        }
    residuals = {
        target: {axis: compact[target][axis] - FINAL_TARGETS_UM[target][axis] for axis in MACHINE_AXES}
        for target in ("ball_1", "ball_2")
    }
    spacing = compact["ball_2"]["machine_x_um"] - compact["ball_1"]["machine_x_um"]
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "final_ball_to_laser_recorded",
        "status": "final ball positions relative to laser rectangle computed",
        "move_count": 0,
        "target_coordinates_um": deepcopy_json(FINAL_TARGETS_UM),
        "measured_coordinates_um": compact,
        "coordinate_residuals_um": residuals,
        "measured_center_spacing_um": spacing,
        "target_center_spacing_um": FINAL_CENTER_SPACING_UM,
        "spacing_residual_um": spacing - FINAL_CENTER_SPACING_UM,
        "surface_gap_model_um": deepcopy_json(FINAL_SURFACE_GAPS_UM),
    }


def export_default_data(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(DEFAULT_CLEANROOM_DATA, indent=2, sort_keys=True), encoding="utf-8")


def measurement_plan_snapshot() -> JsonDict:
    """A read-only snapshot of this module's geometry contract for human/documentation
    use.  Always derived from the constants above; never hand-edit the output file."""
    return {
        "schema_version": SCHEMA_VERSION,
        "description": (
            "Cleanroom ball-to-laser measurement contract, generated from "
            "cleanroom_workflow.py. This file is a snapshot for reference only; "
            "the Python module is the single source of truth."
        ),
        "generated_at_utc": utc_now_text(),
        "canonical_axes": {
            "units": "um",
            "fine_top_xz_view": {
                "image_x_px": "machine_x_um (positive toward the laser rectangle's long-axis, image right)",
                "image_y_px": "negative machine_z_um",
            },
            "side_y_view": {
                "side_y_down_um": "positive from trench_top_surface toward trench_bottom_floor (deeper into the trench)",
                "machine_y_um": "increases upward (confirmed against the real machine); opposite physical direction from side_y_down_um",
            },
        },
        "final_targets_um": {
            "reference_feature": "laser_reference rectangle's right short edge (the physical source), not its centroid",
            **deepcopy_json(FINAL_TARGETS_UM),
            "center_spacing_um": FINAL_CENTER_SPACING_UM,
        },
        "final_surface_gaps_um": deepcopy_json(FINAL_SURFACE_GAPS_UM),
        "physical_constants_um": {
            "ball_diameter_um": DEFAULT_BALL_DIAMETER_UM,
            "ball_radius_um": DEFAULT_BALL_RADIUS_UM,
            "laser_rectangle_short_edge_um": LASER_RECTANGLE_SHORT_EDGE_UM,
            "trench_top_to_floor_um": TRENCH_TOP_TO_FLOOR_UM,
            "trench_side_surface_gap_um": TRENCH_SIDE_SURFACE_GAP_UM,
            "trench_coarse_floor_clearance_um": TRENCH_COARSE_FLOOR_CLEARANCE_UM,
            "trench_raised_top_clearance_um": TRENCH_RAISED_TOP_CLEARANCE_UM,
            "laser_clearance_um": LASER_CLEARANCE_UM,
        },
        "motion_ordering_policy": {
            "principle": "raise to clearance Y before lateral X/Z motion; lower Y only after lateral motion is committed",
            "coarse_to_trench_axis_order": ["machine_x_um", "machine_z_um", "machine_y_um"],
            "rise_and_clear_laser_axis_order": ["machine_y_um", "machine_x_um", "machine_z_um"],
            "final_place_axis_order": ["machine_x_um", "machine_z_um", "machine_y_um"],
            "entry_move_rule": "machine_y_um moves first only if its target is above the current position, otherwise last",
        },
        "dispatch_commands": [
            "init",
            "record_calibration",
            "require_calibration",
            "next_entry_move",
            "record_capture",
            "next_transition_move",
            "record_applied_move",
            "mark_workflow_ready",
            "final_ball_to_laser",
        ],
    }


def export_measurement_plan(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(measurement_plan_snapshot(), indent=2, sort_keys=True), encoding="utf-8")


if __name__ == "__main__":  # pragma: no cover - local manual bridge.
    incoming = json.loads(sys.stdin.read() or "{}")
    print(json.dumps(dispatch(incoming), indent=2))
