"""Cleanroom ball placement workflow for TMPython/YASE.

This module is intentionally self-contained. It imports no archived workflow
code; the data and formulas below are the active cleanroom contract.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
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

SCHEMA_VERSION = 2
LEGACY_SCHEMA_VERSION = 1
RUN_SCOPED_MEMORY_KEYS = (
    "capture_records",
    "capture_history",
    "camera_centering_plans",
    "transitions",
    "y_position_tracking",
    "xz_position_tracking",
    "workflow_status",
)

DEFAULT_BALL_DIAMETER_UM = 500.0
DEFAULT_BALL_RADIUS_UM = DEFAULT_BALL_DIAMETER_UM / 2.0
LASER_RECTANGLE_SHORT_EDGE_UM = 500.0
LASER_RECTANGLE_SIDEVIEW_SHORT_EDGE_UM = 150.0
TRENCH_TOP_TO_FLOOR_UM = 300.0
TRENCH_SIDE_SURFACE_GAP_UM = 150.0
TRENCH_COARSE_FLOOR_CLEARANCE_UM = 100.0
TRENCH_RAISED_TOP_CLEARANCE_UM = 700.0
LASER_CLEARANCE_UM = 100.0
RISE_AND_CLEAR_X_CLEARANCE_UM = 50.0
ENTRY_CLEARANCE_ABOVE_ENTRY_TARGET_UM = 20000.0
ENTRY_START_POSITION_TOLERANCE_UM = 1.0
APPLIED_MOVE_POSITION_TOLERANCE_UM = 1.0
CAPTURE_SETTINGS_SETTLE_DELAY_MS = 500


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

# Position anchors pair a reviewed vision coordinate with the raw tower pose
# from that exact grab.  The gross dual-view image establishes coarse X/Z and
# Y anchors.  Later captures promote the active anchor to a more precise
# candidate without discarding the still-valid coarse fallback.  Every move
# reads the current tower pose afresh, so commanded or manual motion after the
# source image is included exactly once.
COARSE_ANCHOR_SOURCE_CAPTURE = {"ball_1": "2.1.1", "ball_2": "4.1.1"}
Y_ANCHOR_SOURCE_CAPTURE = {"ball_1": "2.2.3", "ball_2": "4.2.3"}
XZ_ANCHOR_REFERENCE_CAPTURE = {"ball_1": "2.4.1", "ball_2": "4.4.1"}
XZ_ANCHOR_BALL_CAPTURE = {"ball_1": "2.5.1", "ball_2": "4.5.1"}
Y_ANCHOR_PRECISION_ORDER = ("coarse", "refined")
XZ_ANCHOR_PRECISION_ORDER = ("coarse", "fine")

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
        "laser_rectangle_sideview",
        "trench_bottom_floor",
    ],
    "2.2.1": ["ball_1_side_ball", "laser_rectangle_sideview", "trench_bottom_floor"],
    "2.2.2": ["ball_1_side_ball", "laser_rectangle_sideview", "trench_bottom_floor"],
    "2.2.3": ["ball_1_side_ball", "laser_rectangle_sideview", "trench_bottom_floor"],
    "2.3.1": ["ball_1_gross_ball", "laser_reference"],
    "2.3.2": ["ball_1_gross_ball", "laser_reference"],
    "2.4.1": ["laser_reference"],
    "2.5.1": ["ball_1_top_ball"],
    "4.1.1": [
        "ball_2_gross_ball",
        "laser_reference",
        "chip_reference",
        "trench_side_left",
        "trench_side_right",
        "ball_2_side_ball",
        "laser_rectangle_sideview",
        "trench_bottom_floor",
    ],
    "4.2.1": ["ball_2_side_ball", "laser_rectangle_sideview", "trench_bottom_floor"],
    "4.2.2": ["ball_2_side_ball", "laser_rectangle_sideview", "trench_bottom_floor"],
    "4.2.3": ["ball_2_side_ball", "laser_rectangle_sideview", "trench_bottom_floor"],
    "4.3.1": ["ball_2_gross_ball", "laser_reference"],
    "4.3.2": ["ball_2_gross_ball", "laser_reference"],
    "4.4.1": ["laser_reference"],
    "4.5.1": ["ball_2_top_ball"],
}

CAPTURE_SPECS: dict[str, JsonDict] = {
    "2.1.1": {"position_id": "2.1", "target": "ball_1", "view": "dual_top_and_side"},
    "2.2.1": {"position_id": "2.2", "target": "ball_1", "view": "side_confirm"},
    "2.2.2": {"position_id": "2.2", "target": "ball_1", "view": "side_zoom_intermediate"},
    "2.2.3": {"position_id": "2.2", "target": "ball_1", "view": "side_zoom_refine"},
    "2.3.1": {"position_id": "2.3", "target": "ball_1", "view": "top_ball_and_laser_confirm"},
    "2.3.2": {"position_id": "2.3", "target": "ball_1", "view": "top_half_zoom"},
    "2.4.1": {"position_id": "2.4", "target": "ball_1", "view": "fine_top_laser"},
    "2.5.1": {"position_id": "2.5", "target": "ball_1", "view": "fine_top_ball"},
    "4.1.1": {"position_id": "4.1", "target": "ball_2", "view": "dual_top_and_side"},
    "4.2.1": {"position_id": "4.2", "target": "ball_2", "view": "side_confirm"},
    "4.2.2": {"position_id": "4.2", "target": "ball_2", "view": "side_zoom_intermediate"},
    "4.2.3": {"position_id": "4.2", "target": "ball_2", "view": "side_zoom_refine"},
    "4.3.1": {"position_id": "4.3", "target": "ball_2", "view": "top_ball_and_laser_confirm"},
    "4.3.2": {"position_id": "4.3", "target": "ball_2", "view": "top_half_zoom"},
    "4.4.1": {"position_id": "4.4", "target": "ball_2", "view": "fine_top_laser"},
    "4.5.1": {"position_id": "4.5", "target": "ball_2", "view": "fine_top_ball"},
}

CAPTURE_ORDER_BY_TARGET = {
    "ball_1": ["2.1.1", "2.2.1", "2.2.2", "2.2.3", "2.3.1", "2.3.2", "2.4.1", "2.5.1"],
    "ball_2": ["4.1.1", "4.2.1", "4.2.2", "4.2.3", "4.3.1", "4.3.2", "4.4.1", "4.5.1"],
}

# An accepted source capture calculates and stores one absolute Camera_X/Z
# target for the later zoom entry.  Initial X.1.1 captures combine top X with
# side Y for the side zoom.  Later X.3.1 captures use top X and top Y only for
# the fine-top zoom.  The YASE workflow reads the remembered target immediately
# before the zoom capture; it never re-derives it from the current camera pose.
CAMERA_CENTERING_DESTINATION_BY_SOURCE = {
    "2.1.1": "2.2.2",
    "4.1.1": "4.2.2",
    "2.2.2": "2.2.3",
    "4.2.2": "4.2.3",
    "2.3.1": "2.3.2",
    "4.3.1": "4.3.2",
    "2.3.2": "2.4.1",
    "4.3.2": "4.4.1",
}
DUAL_VIEW_CAMERA_CENTERING_SOURCE_IDS = frozenset({"2.1.1", "4.1.1"})
SIDE_RECENTER_CAMERA_CENTERING_SOURCE_IDS = frozenset({"2.2.2", "4.2.2"})
TOP_VIEW_CAMERA_CENTERING_SOURCE_IDS = frozenset({"2.3.1", "4.3.1", "2.3.2", "4.3.2"})
CAMERA_CENTERING_SOURCE_BY_DESTINATION = {
    destination: source
    for source, destination in CAMERA_CENTERING_DESTINATION_BY_SOURCE.items()
}
CAMERA_CENTERING_PRESERVE_THROUGH = {
    "2.4.1": "2.5.1",
    "4.4.1": "4.5.1",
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
        "refine_capture_id": "2.2.3",
    },
    "4.2_to_4.3": {
        "target": "ball_2",
        "kind": "rise_and_clear_laser",
        "coarse_capture_id": "4.1.1",
        "refine_capture_id": "4.2.3",
    },
    "ball_1_final": {
        "target": "ball_1",
        "kind": "final_place",
        "refine_capture_id": "2.2.3",
        "laser_capture_id": "2.4.1",
        "ball_capture_id": "2.5.1",
    },
    "ball_2_final": {
        "target": "ball_2",
        "kind": "final_place",
        "refine_capture_id": "4.2.3",
        "laser_capture_id": "4.4.1",
        "ball_capture_id": "4.5.1",
    },
}
FINAL_PLACEMENT_TRANSITION_ORDER = ("ball_2_final", "ball_1_final")

DEFAULT_CLEANROOM_DATA: JsonDict = {
    "schema_version": SCHEMA_VERSION,
    "description": (
        "Cleanroom ball placement source data. The 1.1, 2.1, 3.1, and 4.1 "
        "poses are the trusted August 4 manual saves preserved in migration V13; "
        "V13 workflow code and V9/V10 are reference only."
    ),
    "stored_positions": {
        "1.1": {
            "label": "pickup_b1_lowered_vacuum",
            "machine_positions_um": {
                "tower_1": {
                    "machine_x_um": -26622.991842,
                    "machine_y_um": 11199.999301,
                    "machine_z_um": 50397.838237,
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
                "source": "migrations/migration_v13/migration back/manual_saved_positions_2026-08-04/manual_saved_position_images/1.1/copy_001_2026-08-04T14_32_38Z/metadata.json",
            },
        },
        "2.1": {
            "label": "dual_view_focus",
            "machine_positions_um": {
                "tower_1": {
                    "machine_x_um": 4376.941408,
                    "machine_y_um": 12699.999263,
                    "machine_z_um": 14398.140471,
                },
                "camera": {
                    "machine_x_um": -38997.0,
                    "machine_y_um": -45495.75,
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
                "source": "migrations/migration_v13/migration back/manual_saved_positions_2026-08-04/manual_saved_position_images/2.1.1/copy_001_2026-08-04T15_44_11Z/metadata.json",
            },
        },
        "3.1": {
            "label": "pickup_ball_2_vac",
            "machine_positions_um": {
                "tower_2": {
                    "machine_x_um": 35300.00183,
                    "machine_y_um": 11599.981292,
                    "machine_z_um": -34100.009371,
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
                "source": "migrations/migration_v13/migration back/manual_saved_positions_2026-08-04/manual_saved_position_images/3.1/copy_001_2026-08-04T14_36_47Z/metadata.json",
            },
        },
        "4.1": {
            "label": "dual_view_focus_ball",
            "machine_positions_um": {
                "tower_2": {
                    "machine_x_um": 499.948286,
                    "machine_y_um": 12599.939334,
                    "machine_z_um": -14899.891906,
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
                "source": "migrations/migration_v13/migration back/manual_saved_positions_2026-08-04/manual_saved_position_images/4.1.1/copy_001_2026-08-04T14_51_58Z/metadata.json",
            },
        },
        "2.2": {"label": "side_height_dual", "machine_positions_um": {"camera": {"machine_x_um": -38997.0, "machine_y_um": -45996.0, "machine_z_um": -97694.0}}, "camera_settings": {"exposure": 10990.0, "Illu_Coax": 0.9, "Illu_1": 0.9, "Illu_2": 0.9, "zoom_um": 0.0}},
        "2.3": {"label": "top_close", "machine_positions_um": {"camera": {"machine_x_um": -38997.0, "machine_y_um": -45996.0, "machine_z_um": -97694.0}}, "camera_settings": {"exposure": 10990.0, "Illu_Coax": 0.9, "Illu_1": 0.9, "Illu_2": 0.9, "zoom_um": 0.0}},
        "2.4": {"label": "top_close_zoom_focus_plank", "machine_positions_um": {"camera": {"machine_y_um": -44997.0}}, "camera_settings": {"exposure": 160055.0, "Illu_Coax": 0.9, "Illu_1": 0.9, "Illu_2": 0.9, "zoom_um": 4000.0, "source": "provisional seed traced to V13 4.4.1 manual record; outside trusted entry-pose provenance; retune on machine"}},
        "2.5": {"label": "top_close_zoom_focus_ball", "machine_positions_um": {"camera": {"machine_y_um": -44196.75}}, "camera_settings": {"exposure": 75005.0, "Illu_Coax": 0.9, "Illu_1": 0.9, "Illu_2": 0.9, "zoom_um": 4000.0, "source": "provisional seed traced to V13 4.5.1 manual record; outside trusted entry-pose provenance; retune on machine"}},
        "4.2": {"label": "dual_view_side_in_trench", "machine_positions_um": {"camera": {"machine_x_um": -38997.0, "machine_y_um": -45996.0, "machine_z_um": -97694.0}}, "camera_settings": {"exposure": 10990.0, "Illu_Coax": 0.9, "Illu_1": 0.9, "Illu_2": 0.9, "zoom_um": 0.0}},
        "4.3": {"label": "top_close", "machine_positions_um": {"camera": {"machine_x_um": -38997.0, "machine_y_um": -45996.0, "machine_z_um": -97694.0}}, "camera_settings": {"exposure": 10100.0, "Illu_Coax": 0.9, "Illu_1": 0.9, "Illu_2": 0.9, "zoom_um": 0.0}},
        "4.4": {"label": "top_close_focus_plank_zoom", "machine_positions_um": {"camera": {"machine_y_um": -44997.0}}, "camera_settings": {"exposure": 160055.0, "Illu_Coax": 0.9, "Illu_1": 0.9, "Illu_2": 0.9, "zoom_um": 4000.0, "source": "provisional seed traced to V13 4.4.1 manual record; outside trusted entry-pose provenance; retune on machine"}},
        "4.5": {"label": "top_close_focus_ball_zoom", "machine_positions_um": {"camera": {"machine_y_um": -44196.75}}, "camera_settings": {"exposure": 75005.0, "Illu_Coax": 0.9, "Illu_1": 0.9, "Illu_2": 0.9, "zoom_um": 4000.0, "source": "provisional seed traced to V13 4.5.1 manual record; outside trusted entry-pose provenance; retune on machine"}},
    },
    "capture_camera_pose_overrides": {
        "2.2.2": {"machine_y_um": -47798.0},
        "2.2.3": {"machine_y_um": -47798.0},
        "2.3.1": {"machine_y_um": -45095.0},
        "2.3.2": {"machine_y_um": -44997.0},
        "4.2.2": {"machine_y_um": -47798.0},
        "4.2.3": {"machine_y_um": -47798.0},
        "4.3.1": {"machine_y_um": -45095.0},
        "4.3.2": {"machine_y_um": -44997.0},
    },
    "capture_settings_overrides": {
        "2.2.2": {
            "exposure": 10990.0,
            "Illu_Coax": 0.9,
            "Illu_1": 0.9,
            "Illu_2": 0.9,
            "zoom_um": 2000.0,
            "source": "provisional - no real hardware capture yet, needs on-machine re-tuning",
        },
        "2.2.3": {
            "exposure": 101010.0,
            "Illu_Coax": 0.9,
            "Illu_1": 0.9,
            "Illu_2": 0.9,
            "zoom_um": 4500.0,
            "source": "operator-approved shared refined-side exposure and final Camera_Y/Zoom configuration",
        },
        "2.3.2": {
            "exposure": 10990.0,
            "Illu_Coax": 0.9,
            "Illu_1": 0.9,
            "Illu_2": 0.9,
            "zoom_um": 2000.0,
            "source": "provisional - no real hardware capture yet, needs on-machine re-tuning",
        },
        "4.2.2": {
            "exposure": 10990.0,
            "Illu_Coax": 0.9,
            "Illu_1": 0.9,
            "Illu_2": 0.9,
            "zoom_um": 2000.0,
            "source": "provisional - no real hardware capture yet, needs on-machine re-tuning",
        },
        "4.2.3": {
            "exposure": 101010.0,
            "Illu_Coax": 0.9,
            "Illu_1": 0.9,
            "Illu_2": 0.9,
            "zoom_um": 4500.0,
            "source": "operator-approved shared refined-side exposure and final Camera_Y/Zoom configuration",
        },
        "4.3.2": {
            "exposure": 10990.0,
            "Illu_Coax": 0.9,
            "Illu_1": 0.9,
            "Illu_2": 0.9,
            "zoom_um": 2000.0,
            "source": "provisional - no real hardware capture yet, needs on-machine re-tuning",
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


def empty_memory(calibrations: JsonDict | None = None) -> JsonDict:
    memory: JsonDict = {
        "schema_version": SCHEMA_VERSION,
        "created_at_utc": utc_now_text(),
        "calibrations": deepcopy_json(calibrations or {}),
        "active_run": {},
    }
    for key in RUN_SCOPED_MEMORY_KEYS:
        memory[key] = {}
    return memory


def read_memory_file(params: JsonDict) -> JsonDict | None:
    path = memory_path_from_params(params)
    if not path.is_file():
        return None
    loaded = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        raise ValueError("cleanroom memory root must be a JSON object")
    return loaded


def load_memory(params: JsonDict) -> JsonDict:
    memory = read_memory_file(params)
    if memory is None:
        return empty_memory()
    version = int(memory.get("schema_version") or 0)
    if version != SCHEMA_VERSION:
        raise ValueError(
            f"cleanroom memory schema_version {version} cannot drive schema {SCHEMA_VERSION}; "
            "run SUB_CleanroomStartRun_ReadOnly before any workflow motion"
        )
    memory.setdefault("calibrations", {})
    memory.setdefault("active_run", {})
    for key in RUN_SCOPED_MEMORY_KEYS:
        memory.setdefault(key, {})
    return memory


def load_memory_for_calibration_or_run_start(params: JsonDict) -> JsonDict:
    """Load v2 memory, or import calibrations only from legacy v1 memory."""

    memory = read_memory_file(params)
    if memory is None:
        return empty_memory()
    version = int(memory.get("schema_version") or 0)
    if version == SCHEMA_VERSION:
        memory.setdefault("calibrations", {})
        memory.setdefault("active_run", {})
        for key in RUN_SCOPED_MEMORY_KEYS:
            memory.setdefault(key, {})
        return memory
    if version == LEGACY_SCHEMA_VERSION:
        return empty_memory(as_dict(memory.get("calibrations")))
    raise ValueError(
        f"unsupported cleanroom memory schema_version {version}; expected {SCHEMA_VERSION} "
        f"or legacy {LEGACY_SCHEMA_VERSION} for calibration-only import"
    )


def persist_memory(memory: JsonDict, params: JsonDict) -> None:
    memory["schema_version"] = SCHEMA_VERSION
    memory["updated_at_utc"] = utc_now_text()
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


def capture_camera_pose(data: JsonDict, capture_id: str) -> JsonDict:
    """Return the stored camera pose with capture-specific overrides applied."""
    spec = as_dict(CAPTURE_SPECS.get(capture_id))
    if not spec:
        raise ValueError(f"capture {capture_id} is not defined")
    position_id = str(spec.get("position_id") or "")
    base = as_dict(as_dict(stored_position(data, position_id).get("machine_positions_um")).get("camera"))
    result = deepcopy_json(base)
    override = as_dict(as_dict(data.get("capture_camera_pose_overrides")).get(capture_id))
    result.update(deepcopy_json(override))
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
        "velocity": "VelocityAlignMedium" if stage.startswith("Align_") else "VelocityCameraMedium",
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


def new_run_id() -> str:
    # Short suffix keeps evidence paths (run_id/captures/<id>/revision_.../file)
    # under Windows/OneDrive path-length limits; second-resolution timestamp
    # plus 32 bits of randomness is ample for manually started cleanroom runs.
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return f"{timestamp}_{uuid.uuid4().hex[:8]}"


def require_active_run(memory: JsonDict) -> JsonDict:
    run = as_dict(memory.get("active_run"))
    run_id = str(run.get("run_id") or "").strip()
    status = str(run.get("status") or "").strip()
    if not run_id:
        raise ValueError("no cleanroom run is active; run SUB_CleanroomStartRun_ReadOnly first")
    if status != "active":
        raise ValueError(
            f"cleanroom run {run_id} is {status or 'not active'}; "
            "run SUB_CleanroomStartRun_ReadOnly before workflow motion"
        )
    return run


def require_entity_run_id(entity: JsonDict, run: JsonDict, label: str) -> None:
    expected = str(run.get("run_id") or "")
    actual = str(entity.get("run_id") or "")
    if actual != expected:
        raise ValueError(
            f"{label} belongs to run {actual or '<missing>'}, not active run {expected}; "
            "old run-scoped memory cannot be used"
        )


def dispatch(params_in: JsonDict) -> JsonDict:
    require_schema(params_in)
    command = required_text(params_in, "command")
    if command == "init":
        return init_memory(params_in)
    if command == "begin_run":
        return begin_run(params_in)
    if command == "require_active_run":
        return require_active_run_command(params_in)
    if command == "complete_run":
        return complete_run(params_in)
    if command == "record_calibration":
        return record_calibration(params_in)
    if command == "require_calibration":
        return require_calibration_command(params_in)
    if command == "next_entry_move":
        return next_entry_move(params_in)
    if command == "record_capture":
        return record_capture(params_in)
    if command == "next_camera_center_move":
        return next_camera_center_move(params_in)
    if command == "next_transition_move":
        return next_transition_move(params_in)
    if command == "record_applied_move":
        return record_applied_move(params_in)
    if command == "mark_workflow_ready":
        return mark_workflow_ready(params_in)
    if command == "final_ball_to_laser":
        return final_ball_to_laser(params_in)
    raise ValueError(
        "command must be init, begin_run, require_active_run, complete_run, "
        "record_calibration, require_calibration, next_entry_move, "
        "record_capture, next_camera_center_move, next_transition_move, record_applied_move, "
        "mark_workflow_ready, or final_ball_to_laser"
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
    memory = load_memory_for_calibration_or_run_start(params)
    memory["schema_version"] = SCHEMA_VERSION
    memory["last_initialized_at_utc"] = utc_now_text()
    memory.setdefault("calibrations", {})
    memory.setdefault("capture_records", {})
    memory.setdefault("capture_history", {})
    memory.setdefault("camera_centering_plans", {})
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


def begin_run(params: JsonDict) -> JsonDict:
    previous = load_memory_for_calibration_or_run_start(params)
    previous_run = as_dict(previous.get("active_run"))
    run_id = new_run_id()
    started_at = utc_now_text()
    memory = empty_memory(as_dict(previous.get("calibrations")))
    memory["active_run"] = {
        "run_id": run_id,
        "status": "active",
        "started_at_utc": started_at,
        "completed_at_utc": None,
        "latest_capture_revisions": {},
    }
    persist_memory(memory, params)
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "run_started",
        "status": f"started cleanroom run {run_id}; previous run-scoped memory was cleared",
        "move_count": 0,
        "run_id": run_id,
        "started_at_utc": started_at,
        "abandoned_run_id": previous_run.get("run_id"),
        "calibration_targets_preserved": sorted(as_dict(memory.get("calibrations"))),
    }


def require_active_run_command(params: JsonDict) -> JsonDict:
    run = require_active_run(load_memory(params))
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "active_run_confirmed",
        "status": f"cleanroom run {run['run_id']} is active",
        "move_count": 0,
        "run_id": run["run_id"],
        "started_at_utc": run.get("started_at_utc"),
    }


def complete_run(params: JsonDict) -> JsonDict:
    memory = load_memory(params)
    run = require_active_run(memory)
    for target in ("ball_1", "ball_2"):
        require_workflow_ready(memory, target)
    if not run.get("final_placement_recorded_at_utc"):
        raise ValueError("final placement diagnostics must be recorded before the cleanroom run can be completed")
    completed_at = utc_now_text()
    run["status"] = "completed"
    run["completed_at_utc"] = completed_at
    memory["active_run"] = run
    persist_memory(memory, params)
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "run_completed",
        "status": f"completed cleanroom run {run['run_id']}",
        "move_count": 0,
        "run_id": run["run_id"],
        "completed_at_utc": completed_at,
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
    memory = load_memory_for_calibration_or_run_start(params)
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
    require_calibration(load_memory_for_calibration_or_run_start(params), target)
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
    run = require_active_run(memory)
    transition_id = "entry_ball_1" if target == "ball_1" else "entry_ball_2"
    transitions = as_dict(memory.setdefault("transitions", {}))
    if transition_id in transitions:
        existing_raw = transitions.get(transition_id)
        if not isinstance(existing_raw, dict) or not existing_raw:
            raise ValueError(
                f"{target} entry marker for active run {run['run_id']} is malformed; "
                "refusing to overwrite uncertain run state. Start a new run."
            )
        existing_entry = existing_raw
        require_entity_run_id(existing_entry, run, f"transition {transition_id}")
        raise ValueError(
            f"{target} entry was already planned for active run {run['run_id']}; "
            "refusing to recreate or reuse the daily calibration offset. "
            "Start a new run before requesting another calibrated entry."
        )
    calibration = require_calibration(memory, target)
    offset = as_dict(calibration.get("daily_offset_um"))
    current = required_machine_positions_payload(params)
    target_axes = {
        axis: axis_value(entry_pose, tower, axis) + finite_float(offset.get(axis), f"{target}.daily_offset_um.{axis}")
        for axis in MACHINE_AXES
    }
    stored_pickup = normalize_machine_positions(
        as_dict(calibration.get("stored_pickup_machine_positions_um"))
    )
    calibrated_pickup_y_um = (
        axis_value(stored_pickup, tower, "machine_y_um")
        + finite_float(offset.get("machine_y_um"), f"{target}.daily_offset_um.machine_y_um")
    )
    offset_adjusted_entry_y_um = target_axes["machine_y_um"]
    clearance_y_um = offset_adjusted_entry_y_um + ENTRY_CLEARANCE_ABOVE_ENTRY_TARGET_UM
    current_y_um = axis_value(current, tower, "machine_y_um")
    if current_y_um > clearance_y_um + APPLIED_MOVE_POSITION_TOLERANCE_UM:
        raise ValueError(
            f"{target} current Y {current_y_um:.6f} um is already above planned "
            f"clearance Y {clearance_y_um:.6f} um; refusing to descend before "
            "lateral entry motion"
        )
    live_pickup = normalize_machine_positions(
        as_dict(calibration.get("live_pickup_machine_positions_um"))
    )
    pickup_errors_um = {
        axis: axis_value(current, tower, axis) - axis_value(live_pickup, tower, axis)
        for axis in MACHINE_AXES
    }
    outside_pickup_tolerance = {
        axis: error
        for axis, error in pickup_errors_um.items()
        if abs(error) > ENTRY_START_POSITION_TOLERANCE_UM
    }
    if outside_pickup_tolerance:
        details = ", ".join(
            f"{axis} error {error:+.6f} um"
            for axis, error in outside_pickup_tolerance.items()
        )
        raise ValueError(
            f"{target} entry must start at the live calibrated {spec['pickup_position_id']} "
            f"tower pose within {ENTRY_START_POSITION_TOLERANCE_UM:.6f} um; {details}. "
            "Refusing to plan entry from an unknown or partially moved pose."
        )

    # The entry path is deliberately staged rather than passed through the
    # normal three-axis ordering helper. Align_Y first raises the ball to a
    # clearance height exactly 20000 um above the offset-adjusted stored X.1
    # entry target. Align_Z is
    # then committed before Align_X, and only after both lateral axes finish
    # does Align_Y lower to the offset-adjusted X.1 capture height.
    moves = [
        move_payload(
            stage=stage_for(tower, "machine_y_um"),
            target_um=clearance_y_um,
            current_um=current_y_um,
            phase=f"{target}_entry_raise_from_calibration",
            note=(
                f"stored {entry_position_id} entry Y plus daily offset plus "
                f"{ENTRY_CLEARANCE_ABOVE_ENTRY_TARGET_UM:.0f} um"
            ),
            metadata={
                "calibrated_pickup_y_um": calibrated_pickup_y_um,
                "offset_adjusted_entry_y_um": offset_adjusted_entry_y_um,
                "clearance_above_entry_target_um": ENTRY_CLEARANCE_ABOVE_ENTRY_TARGET_UM,
            },
        ),
        move_payload(
            stage=stage_for(tower, "machine_z_um"),
            target_um=target_axes["machine_z_um"],
            current_um=axis_value(current, tower, "machine_z_um"),
            phase=f"{target}_entry_z_before_x",
            note="stored entry Z plus daily calibration offset while held at clearance Y",
        ),
        move_payload(
            stage=stage_for(tower, "machine_x_um"),
            target_um=target_axes["machine_x_um"],
            current_um=axis_value(current, tower, "machine_x_um"),
            phase=f"{target}_entry_x_after_z",
            note="stored entry X plus daily calibration offset while held at clearance Y",
        ),
        move_payload(
            stage=stage_for(tower, "machine_y_um"),
            target_um=target_axes["machine_y_um"],
            current_um=clearance_y_um,
            phase=f"{target}_entry_lower_to_{entry_position_id}",
            note="stored entry Y plus daily calibration offset after Z and X are complete",
        ),
    ]
    transitions[transition_id] = {
        "run_id": run["run_id"],
        "transition_id": transition_id,
        "target": target,
        "kind": "calibrated_entry",
        "status": "pending",
        "next_index": 0,
        "created_at_utc": utc_now_text(),
        "anchor_machine_positions_um": deepcopy_json(current),
        "planned_moves": deepcopy_json(moves),
        "target_axes_um": deepcopy_json(target_axes),
        "calibrated_pickup_y_um": calibrated_pickup_y_um,
        "offset_adjusted_entry_y_um": offset_adjusted_entry_y_um,
        "clearance_machine_y_um": clearance_y_um,
        "clearance_above_entry_target_um": ENTRY_CLEARANCE_ABOVE_ENTRY_TARGET_UM,
        "entry_axis_order": ["machine_y_um", "machine_z_um", "machine_x_um", "machine_y_um"],
        "daily_offset_um": deepcopy_json(offset),
        "calibration_offset_used": True,
        "calibration_offset_reuse_allowed": False,
        "entry_start_position_tolerance_um": ENTRY_START_POSITION_TOLERANCE_UM,
        "entry_start_position_errors_um": deepcopy_json(pickup_errors_um),
    }
    memory["transitions"] = transitions
    persist_memory(memory, params)
    return flatten_moves(
        moves,
        action="entry_move_requested",
        status=f"{target} entry move targets stored {entry_position_id} plus the daily calibration offset",
        extra={
            "run_id": run["run_id"],
            "target": target,
            "tower": tower,
            "entry_position_id": entry_position_id,
            "daily_offset_um": deepcopy_json(offset),
            "target_axes_um": target_axes,
            "calibrated_pickup_y_um": calibrated_pickup_y_um,
            "offset_adjusted_entry_y_um": offset_adjusted_entry_y_um,
            "clearance_machine_y_um": clearance_y_um,
            "clearance_above_entry_target_um": ENTRY_CLEARANCE_ABOVE_ENTRY_TARGET_UM,
            "entry_axis_order": ["machine_y_um", "machine_z_um", "machine_x_um", "machine_y_um"],
            "calibration_offset_used": True,
            "calibration_offset_reuse_allowed": False,
            "entry_start_position_tolerance_um": ENTRY_START_POSITION_TOLERANCE_UM,
            "entry_start_position_errors_um": deepcopy_json(pickup_errors_um),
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
    memory = load_memory(params)
    run = require_active_run(memory)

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
            "run_id": run["run_id"],
        }
    if review_session.get("cancelled") is True or str(review_session.get("action") or "") == "cancelled":
        return {
            "schema_version": SCHEMA_VERSION,
            "ok": False,
            "action": "cancelled",
            "status": f"operator cancelled review for {capture_id}; memory was not updated",
            "move_count": 0,
            "memory_updated": False,
            "run_id": run["run_id"],
        }

    before, after = capture_pose_pair(params)
    validate_reviewed_capture(capture_id, review_session)
    camera_prediction: JsonDict | None = None
    if capture_id in CAMERA_CENTERING_DESTINATION_BY_SOURCE:
        # Recompute at the trusted workflow boundary from the submitted roles;
        # the UI preview and the remembered machine target therefore share the
        # same canonical geometry even if a caller supplied stale preview data.
        camera_prediction = camera_center_prediction(capture_id, review_session)
        review_session["camera_center_prediction"] = deepcopy_json(camera_prediction)
    invalidate_downstream_for_capture(memory, capture_id)

    records = as_dict(memory.setdefault("capture_records", {}))
    previous = as_dict(records.get(capture_id))
    if previous:
        require_entity_run_id(previous, run, f"capture {capture_id}")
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
        "run_id": run["run_id"],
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
        "evidence_reference": {
            "run_id": run["run_id"],
            "capture_id": capture_id,
            "revision": revision,
            "operational_use": False,
        },
    }
    if camera_prediction is not None:
        record["camera_center_prediction"] = deepcopy_json(camera_prediction)
    records[capture_id] = record
    memory["capture_records"] = records
    update_position_anchors_after_capture(memory, capture_id, record)
    if camera_prediction is not None:
        plan = build_camera_centering_plan(record)
        as_dict(memory.setdefault("camera_centering_plans", {}))[str(plan["destination_capture_id"])] = plan
    as_dict(memory["active_run"].setdefault("latest_capture_revisions", {}))[capture_id] = revision
    persist_memory(memory, params)
    evidence_saved = False
    evidence_warning = ""
    evidence: JsonDict = {}
    try:
        evidence = save_capture_evidence(params, record)
        evidence_saved = True
        if evidence.get("warnings"):
            evidence_warning = "; ".join(str(item) for item in evidence["warnings"])
    except Exception as exc:
        evidence_warning = f"debug evidence was not saved for {capture_id} revision {revision}: {exc}"
    status = f"recorded reviewed cleanroom capture {capture_id} revision {revision} in run {run['run_id']}"
    if evidence_warning:
        status += f"; WARNING: {evidence_warning}"
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "capture_recorded",
        "status": status,
        "move_count": 0,
        "capture_id": capture_id,
        "revision": revision,
        "run_id": run["run_id"],
        "confirmed_role_count": len(ROLE_SPECS[capture_id]),
        "memory_updated": True,
        "evidence_saved": evidence_saved,
        "evidence_warning": evidence_warning,
        "evidence": evidence,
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


def safe_path_component(value: Any) -> str:
    text = str(value).strip()
    safe = "".join(char if char.isalnum() or char in "._-" else "_" for char in text)
    safe = "_".join(part for part in safe.split("_") if part)
    return safe or "record"


def machine_path_text(path: Path) -> str:
    return str(path).replace("\\", "/")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def copy_file_atomic(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{destination.name}.", suffix=".tmp", dir=str(destination.parent)
    )
    os.close(descriptor)
    temporary = Path(temporary_name)
    try:
        shutil.copy2(source, temporary)
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)


def write_json_atomic(path: Path, payload: JsonDict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(temporary, path)


def publish_directory_atomic(staging: Path, destination: Path) -> None:
    """Publish one completed bundle, tolerating transient Windows file scans."""

    for attempt in range(8):
        try:
            os.replace(staging, destination)
            return
        except PermissionError:
            if destination.exists() or attempt == 7:
                raise
            time.sleep(0.05 * (attempt + 1))


def default_evidence_root(params: JsonDict) -> Path:
    configured = params.get("evidence_root_dir") or params.get("record_folder_root")
    if configured:
        root = Path(str(configured))
        return root if root.is_absolute() else Path.cwd() / root
    return memory_path_from_params(params).parent / "cleanroom_run_evidence"


def selected_role_records(session: JsonDict) -> JsonDict:
    roles: JsonDict = {}
    selected = as_dict(session.get("selected_recognition"))
    for role, raw_items in selected.items():
        items = raw_items if isinstance(raw_items, list) else [raw_items]
        normalized = []
        for raw in items:
            item = as_dict(raw)
            if not item:
                continue
            normalized.append(
                {
                    "feature_role": str(item.get("feature_role") or role),
                    "shape_kind": item.get("shape_kind"),
                    "shape": deepcopy_json(as_dict(item.get("shape"))),
                    "roi": deepcopy_json(as_dict(item.get("roi"))),
                    "source": item.get("source"),
                }
            )
        roles[str(role)] = normalized
    return roles


def fallback_overlay_snapshot(session: JsonDict) -> JsonDict:
    confirmed = []
    for role, items in selected_role_records(session).items():
        for item in items:
            confirmed.append({"role": role, **deepcopy_json(item)})
    return {
        "schema_version": 1,
        "coordinate_frame": "raw_image_pixels_origin_top_left",
        "colors": {"prediction": "#ff4fd8"},
        "defaults": [],
        "rois": [],
        "detections": [],
        "confirmed": confirmed,
        "predictions": deepcopy_json(session.get("next_position_indicators") or []),
    }


def hex_to_bgr(value: str) -> tuple[int, int, int]:
    text = value.lstrip("#")
    if len(text) != 6:
        return (255, 255, 255)
    red, green, blue = (int(text[index : index + 2], 16) for index in (0, 2, 4))
    return blue, green, red


def render_annotated_image(source: Path, overlay: JsonDict, destination: Path) -> tuple[int, int]:
    import cv2  # type: ignore

    image = cv2.imread(str(source), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError(f"OpenCV could not read accepted image {source}")
    height, width = image.shape[:2]

    def point(x: Any, y: Any) -> tuple[int, int]:
        return int(round(finite_float(x, "overlay x"))), int(round(finite_float(y, "overlay y")))

    def label_at(text: str, x: int, y: int, color: tuple[int, int, int]) -> None:
        cv2.putText(image, text, (x, max(12, y - 8)), cv2.FONT_HERSHEY_SIMPLEX, 0.45, color, 1, cv2.LINE_AA)

    def draw_shape(entry: JsonDict, color_hex: str, *, thickness: int = 2) -> None:
        kind = str(entry.get("shape_kind") or "")
        shape = as_dict(entry.get("shape"))
        color = hex_to_bgr(color_hex)
        label = str(entry.get("role") or entry.get("label") or "")
        if kind == "circle":
            center = point(shape.get("x"), shape.get("y"))
            radius = max(1, int(round(positive_float(shape.get("radius"), "overlay radius"))))
            cv2.circle(image, center, radius, color, thickness, cv2.LINE_AA)
            label_at(label, center[0], center[1] - radius, color)
        elif kind == "line":
            first = point(shape.get("x1"), shape.get("y1"))
            second = point(shape.get("x2"), shape.get("y2"))
            cv2.line(image, first, second, color, thickness, cv2.LINE_AA)
            label_at(label, (first[0] + second[0]) // 2, (first[1] + second[1]) // 2, color)
        elif kind == "rectangle":
            corners = shape.get("corners")
            if isinstance(corners, list) and len(corners) >= 4:
                points = [point(as_dict(corner).get("x"), as_dict(corner).get("y")) for corner in corners[:4]]
                for index, first in enumerate(points):
                    cv2.line(image, first, points[(index + 1) % len(points)], color, thickness, cv2.LINE_AA)
                label_at(label, sum(item[0] for item in points) // 4, min(item[1] for item in points), color)
            else:
                first = point(shape.get("x1"), shape.get("y1"))
                second = point(shape.get("x2"), shape.get("y2"))
                cv2.rectangle(image, first, second, color, thickness, cv2.LINE_AA)
                label_at(label, (first[0] + second[0]) // 2, min(first[1], second[1]), color)

    def draw_roi(item: JsonDict, color_hex: str, *, thickness: int = 2, label: str = "") -> None:
        kind = str(item.get("kind") or "")
        color = hex_to_bgr(color_hex)
        first = point(item.get("x1"), item.get("y1"))
        second = point(item.get("x2"), item.get("y2"))
        if kind == "circle":
            center = ((first[0] + second[0]) // 2, (first[1] + second[1]) // 2)
            axes = (max(1, abs(second[0] - first[0]) // 2), max(1, abs(second[1] - first[1]) // 2))
            cv2.ellipse(image, center, axes, 0, 0, 360, color, thickness, cv2.LINE_AA)
        else:
            cv2.rectangle(image, first, second, color, thickness, cv2.LINE_AA)
        if label:
            label_at(label, (first[0] + second[0]) // 2, min(first[1], second[1]), color)

    colors = as_dict(overlay.get("colors"))
    for entry in overlay.get("defaults") or []:
        item = as_dict(entry)
        roi = as_dict(item.get("roi"))
        if roi:
            draw_roi(
                roi,
                str(colors.get("default") or "#808080"),
                thickness=1,
                label=str(item.get("role") or item.get("label") or ""),
            )
    for roi in overlay.get("rois") or []:
        item = as_dict(roi)
        kind = str(item.get("kind") or "")
        draw_roi(item, str(as_dict(colors.get("roi")).get(kind) or "#27a4ff"), thickness=2)
    for entry in overlay.get("detections") or []:
        item = as_dict(entry)
        color = str(
            (colors.get("selected") if item.get("selected") else colors.get("detected"))
            or ("#ff2a6d" if item.get("selected") else "#39c96b")
        )
        draw_shape(item, color, thickness=4 if item.get("selected") else 2)
    for entry in overlay.get("confirmed") or []:
        draw_shape(as_dict(entry), str(colors.get("confirmed") or "#d6b100"), thickness=2)
    prediction_color = hex_to_bgr(str(colors.get("prediction") or "#ff4fd8"))
    for entry in overlay.get("predictions") or []:
        item = as_dict(entry)
        center = point(item.get("x"), item.get("y"))
        radius = max(8, int(round(positive_float(item.get("radius"), "prediction radius"))))
        arm = max(12, int(round(radius * 0.35)))
        cv2.circle(image, center, radius, prediction_color, 4, cv2.LINE_AA)
        cv2.line(image, (center[0] - arm, center[1]), (center[0] + arm, center[1]), prediction_color, 4, cv2.LINE_AA)
        cv2.line(image, (center[0], center[1] - arm), (center[0], center[1] + arm), prediction_color, 4, cv2.LINE_AA)
        label_at(str(item.get("label") or "next"), center[0], center[1] - radius, prediction_color)

    destination.parent.mkdir(parents=True, exist_ok=True)
    success, encoded = cv2.imencode(".png", image)
    if not success:
        raise ValueError("OpenCV could not encode annotated PNG")
    temporary = destination.with_suffix(destination.suffix + ".tmp")
    temporary.write_bytes(encoded.tobytes())
    os.replace(temporary, destination)
    return width, height


def update_evidence_manifest(run_root: Path, entry: JsonDict) -> None:
    manifest_path = run_root / "manifest.json"
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if not isinstance(manifest, dict):
            raise ValueError("run evidence manifest root must be a JSON object")
    else:
        manifest = {
            "schema_version": SCHEMA_VERSION,
            "record_type": "cleanroom_run_evidence_manifest",
            "run_id": entry["run_id"],
            "captures": [],
            "latest_by_capture": {},
        }
    if str(manifest.get("run_id") or "") != str(entry.get("run_id") or ""):
        raise ValueError("run evidence manifest has the wrong run_id")
    captures = manifest.get("captures")
    if not isinstance(captures, list):
        captures = []
    captures.append(deepcopy_json(entry))
    manifest["captures"] = captures
    as_dict(manifest.setdefault("latest_by_capture", {}))[str(entry["capture_id"])] = deepcopy_json(entry)
    manifest["updated_at_utc"] = utc_now_text()
    write_json_atomic(manifest_path, manifest)


def save_capture_evidence(params: JsonDict, record: JsonDict) -> JsonDict:
    run_id = required_text(record, "run_id")
    capture_id = required_text(record, "capture_id")
    revision = int(record.get("revision") or 0)
    if revision <= 0:
        raise ValueError("capture evidence revision must be positive")
    source = Path(required_text(record, "image_path"))
    if not source.is_absolute():
        source = Path.cwd() / source
    if not source.is_file():
        raise FileNotFoundError(f"accepted capture image was not found at {source}")

    evidence_root = default_evidence_root(params)
    run_root = evidence_root / safe_path_component(run_id)
    final_folder = run_root / "captures" / safe_path_component(capture_id) / f"revision_{revision:03d}"
    final_folder.parent.mkdir(parents=True, exist_ok=True)
    if final_folder.exists():
        raise FileExistsError(f"capture evidence folder already exists: {final_folder}")
    staging = Path(tempfile.mkdtemp(prefix=f".{final_folder.name}.", dir=str(final_folder.parent)))
    try:
        raw_path = staging / "raw_image.bmp"
        annotated_path = staging / "annotated_image.png"
        review_path = staging / "review.json"
        source_hash = sha256_file(source)
        copy_file_atomic(source, raw_path)
        raw_hash = sha256_file(raw_path)
        if raw_hash != source_hash:
            raise ValueError(f"accepted capture hash mismatch: source {source_hash}, saved {raw_hash}")
        session = as_dict(record.get("session"))
        overlay = as_dict(session.get("overlay_snapshot")) or fallback_overlay_snapshot(session)
        annotated_width, annotated_height = render_annotated_image(source, overlay, annotated_path)
        final_raw = final_folder / raw_path.name
        final_annotated = final_folder / annotated_path.name
        final_review = final_folder / review_path.name
        metadata = {
            "schema_version": SCHEMA_VERSION,
            "record_type": "cleanroom_accepted_capture_evidence",
            "operational_use": False,
            "run_id": run_id,
            "capture_id": capture_id,
            "revision": revision,
            "recorded_at_utc": record.get("recorded_at_utc"),
            "source_image_path": machine_path_text(source),
            "saved_raw_image_path": machine_path_text(final_raw),
            "saved_annotated_image_path": machine_path_text(final_annotated),
            "saved_review_path": machine_path_text(final_review),
            "source_image_sha256": source_hash,
            "saved_raw_image_sha256": raw_hash,
            "annotated_image_sha256": sha256_file(annotated_path),
            "image_dimensions_px": {"image_width_px": annotated_width, "image_height_px": annotated_height},
            "machine_positions_before_grab_um": deepcopy_json(record.get("machine_positions_before_grab_um")),
            "machine_positions_after_grab_um": deepcopy_json(record.get("machine_positions_after_grab_um")),
            "camera_settings": deepcopy_json(record.get("camera_settings")),
            "roles_in_raw_image_pixels": selected_role_records(session),
            "camera_center_prediction": deepcopy_json(record.get("camera_center_prediction")),
            "overlay_snapshot": deepcopy_json(overlay),
            "review_session": deepcopy_json(session),
        }
        write_json_atomic(review_path, metadata)
        publish_directory_atomic(staging, final_folder)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise

    manifest_entry = {
        "run_id": run_id,
        "capture_id": capture_id,
        "revision": revision,
        "recorded_at_utc": record.get("recorded_at_utc"),
        "folder": machine_path_text(final_folder),
        "raw_image": machine_path_text(final_folder / "raw_image.bmp"),
        "annotated_image": machine_path_text(final_folder / "annotated_image.png"),
        "review": machine_path_text(final_folder / "review.json"),
    }
    warnings = []
    try:
        update_evidence_manifest(run_root, manifest_entry)
    except Exception as exc:
        warnings.append(f"run manifest update failed: {exc}")
    return {
        "record_folder": machine_path_text(final_folder),
        "saved_raw_image_path": manifest_entry["raw_image"],
        "saved_annotated_image_path": manifest_entry["annotated_image"],
        "saved_review_path": manifest_entry["review"],
        "source_image_sha256": source_hash,
        "saved_raw_image_sha256": raw_hash,
        "warnings": warnings,
    }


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
    camera_plans = as_dict(memory.get("camera_centering_plans"))
    for destination_capture_id, plan in list(camera_plans.items()):
        if str(as_dict(plan).get("source_capture_id") or "") in current_and_downstream_captures:
            camera_plans.pop(destination_capture_id, None)
    transitions = as_dict(memory.get("transitions"))
    for transition_id, transition_spec in TRANSITION_SPECS.items():
        if transition_spec.get("target") == target and any(
            source in current_and_downstream_captures
            for source in source_capture_ids_for_transition(transition_spec)
        ):
            transitions.pop(transition_id, None)
    # Remove only anchor candidates that depend on the re-recorded capture or
    # on a downstream capture being purged.  If a fine/refined candidate is
    # removed, the still-valid coarse candidate becomes active again.
    invalidate_anchor_candidates(
        as_dict(memory.get("y_position_tracking")),
        target,
        current_and_downstream_captures,
        Y_ANCHOR_PRECISION_ORDER,
        axis_group="y",
    )
    invalidate_anchor_candidates(
        as_dict(memory.get("xz_position_tracking")),
        target,
        current_and_downstream_captures,
        XZ_ANCHOR_PRECISION_ORDER,
        axis_group="xz",
    )
    workflow_status = as_dict(memory.get("workflow_status"))
    workflow_status.pop(target, None)


def anchor_source_capture_ids(anchor: JsonDict) -> set[str]:
    return {
        str(anchor.get(key) or "")
        for key in ("source_capture_id", "source_reference_capture_id", "source_ball_capture_id")
        if anchor.get(key)
    }


def inferred_anchor_precision(anchor: JsonDict, *, axis_group: str) -> str:
    precision = str(anchor.get("precision") or anchor.get("active_precision") or "")
    if precision:
        return precision
    if axis_group == "xz" and (anchor.get("source_reference_capture_id") or anchor.get("source_ball_capture_id")):
        return "fine"
    source_capture_id = str(anchor.get("source_capture_id") or "")
    if source_capture_id in COARSE_ANCHOR_SOURCE_CAPTURE.values():
        return "coarse"
    return "refined" if axis_group == "y" else "coarse"


def anchor_candidates(entry: JsonDict, precision_order: tuple[str, ...], *, axis_group: str) -> JsonDict:
    candidates = {
        str(precision): deepcopy_json(as_dict(anchor))
        for precision, anchor in as_dict(entry.get("anchors")).items()
        if str(precision) in precision_order and as_dict(anchor)
    }
    if candidates or not entry:
        return candidates
    # Backward-compatible migration of a pre-tiered active anchor.
    precision = inferred_anchor_precision(entry, axis_group=axis_group)
    if precision not in precision_order:
        return {}
    legacy = {
        key: deepcopy_json(value)
        for key, value in entry.items()
        if key not in {"anchors", "active_precision", "available_precisions"}
    }
    legacy["precision"] = precision
    return {precision: legacy}


def promote_anchor_candidates(
    tracking: JsonDict,
    target: str,
    candidates: JsonDict,
    precision_order: tuple[str, ...],
) -> None:
    available = [precision for precision in precision_order if as_dict(candidates.get(precision))]
    if not available:
        tracking.pop(target, None)
        return
    active_precision = available[-1]
    active = deepcopy_json(as_dict(candidates[active_precision]))
    active["precision"] = active_precision
    active["active_precision"] = active_precision
    active["available_precisions"] = available
    active["anchors"] = {precision: deepcopy_json(as_dict(candidates[precision])) for precision in available}
    tracking[target] = active


def set_anchor_candidate(
    tracking: JsonDict,
    target: str,
    precision: str,
    anchor: JsonDict,
    precision_order: tuple[str, ...],
    *,
    axis_group: str,
) -> None:
    if precision not in precision_order:
        raise ValueError(f"unsupported {axis_group} anchor precision {precision}")
    candidates = anchor_candidates(as_dict(tracking.get(target)), precision_order, axis_group=axis_group)
    candidate = deepcopy_json(anchor)
    candidate["precision"] = precision
    candidates[precision] = candidate
    promote_anchor_candidates(tracking, target, candidates, precision_order)


def invalidate_anchor_candidates(
    tracking: JsonDict,
    target: str,
    invalidated_capture_ids: set[str],
    precision_order: tuple[str, ...],
    *,
    axis_group: str,
) -> None:
    entry = as_dict(tracking.get(target))
    if not entry:
        return
    candidates = anchor_candidates(entry, precision_order, axis_group=axis_group)
    retained = {
        precision: anchor
        for precision, anchor in candidates.items()
        if anchor_source_capture_ids(as_dict(anchor)).isdisjoint(invalidated_capture_ids)
    }
    promote_anchor_candidates(tracking, target, retained, precision_order)


def make_y_anchor(record: JsonDict, *, precision: str) -> JsonDict:
    target = str(record.get("target") or "")
    tower = TARGET_TOWER[target]
    capture_id = str(record.get("capture_id") or "")
    session = as_dict(record.get("session"))
    machine_positions = as_dict(record.get("machine_positions_um"))
    side = side_center_y_down_um(session, f"{target}_side_ball")
    measured_machine_y_um = axis_value(machine_positions, tower, "machine_y_um")
    measured_side_y_down_um = finite_float(side["side_y_down_um"], "side_y_down_um")
    return {
        "run_id": required_text(record, "run_id"),
        "target": target,
        "precision": precision,
        "coordinate_frame": "side_y_down_from_trench_top",
        "source_capture_id": capture_id,
        "source_capture_revision": int(record.get("revision") or 0),
        "source_machine_y_um": measured_machine_y_um,
        "source_side_y_down_um": measured_side_y_down_um,
        # machine_y_um increases upward while side_y_down_um increases toward
        # the floor, so the machine coordinate at side_y_down=0 is their sum.
        "zero_machine_y_um": measured_machine_y_um + measured_side_y_down_um,
        "recorded_at_utc": utc_now_text(),
    }


def make_coarse_xz_anchor(record: JsonDict) -> JsonDict:
    target = str(record.get("target") or "")
    tower = TARGET_TOWER[target]
    capture_id = str(record.get("capture_id") or "")
    machine_positions = as_dict(record.get("machine_positions_um"))
    measurement = top_ball_relative_to_laser_same_capture(
        as_dict(record.get("session")), f"{target}_gross_ball"
    )
    measured_machine_x_um = axis_value(machine_positions, tower, "machine_x_um")
    measured_machine_z_um = axis_value(machine_positions, tower, "machine_z_um")
    return {
        "run_id": required_text(record, "run_id"),
        "target": target,
        "precision": "coarse",
        "coordinate_frame": "laser_rectangle_right_short_edge_and_short_axis_center",
        "source_capture_id": capture_id,
        "source_capture_revision": int(record.get("revision") or 0),
        "source_machine_x_um": measured_machine_x_um,
        "source_machine_z_um": measured_machine_z_um,
        "source_relative_x_um": finite_float(measurement["measured_machine_x_um"], "coarse measured x"),
        "source_relative_z_um": finite_float(measurement["measured_machine_z_um"], "coarse measured z"),
        "zero_machine_x_um": measured_machine_x_um - finite_float(measurement["measured_machine_x_um"], "coarse measured x"),
        "zero_machine_z_um": measured_machine_z_um - finite_float(measurement["measured_machine_z_um"], "coarse measured z"),
        "recorded_at_utc": utc_now_text(),
    }


def make_fine_xz_anchor(memory: JsonDict, record: JsonDict) -> JsonDict:
    target = str(record.get("target") or "")
    tower = TARGET_TOWER[target]
    capture_id = str(record.get("capture_id") or "")
    reference_capture_id = XZ_ANCHOR_REFERENCE_CAPTURE[target]
    reference_record = recorded_capture(memory, reference_capture_id)
    machine_positions = as_dict(record.get("machine_positions_um"))
    measurement = top_ball_measurement(
        memory,
        reference_capture_id=reference_capture_id,
        ball_capture_id=capture_id,
        target=target,
    )
    measured_machine_x_um = axis_value(machine_positions, tower, "machine_x_um")
    measured_machine_z_um = axis_value(machine_positions, tower, "machine_z_um")
    return {
        "run_id": required_text(record, "run_id"),
        "target": target,
        "precision": "fine",
        "coordinate_frame": "laser_rectangle_right_short_edge_and_short_axis_center",
        "source_reference_capture_id": reference_capture_id,
        "source_reference_capture_revision": int(reference_record.get("revision") or 0),
        "source_ball_capture_id": capture_id,
        "source_ball_capture_revision": int(record.get("revision") or 0),
        "source_machine_x_um": measured_machine_x_um,
        "source_machine_z_um": measured_machine_z_um,
        "source_relative_x_um": finite_float(measurement["measured_machine_x_um"], "fine measured x"),
        "source_relative_z_um": finite_float(measurement["measured_machine_z_um"], "fine measured z"),
        "zero_machine_x_um": measured_machine_x_um - finite_float(measurement["measured_machine_x_um"], "fine measured x"),
        "zero_machine_z_um": measured_machine_z_um - finite_float(measurement["measured_machine_z_um"], "fine measured z"),
        "recorded_at_utc": utc_now_text(),
    }


def update_position_anchors_after_capture(memory: JsonDict, capture_id: str, record: JsonDict) -> None:
    target = str(record.get("target") or "")
    tower = TARGET_TOWER.get(target)
    if not tower:
        return
    y_tracking = as_dict(memory.setdefault("y_position_tracking", {}))
    xz_tracking = as_dict(memory.setdefault("xz_position_tracking", {}))

    if COARSE_ANCHOR_SOURCE_CAPTURE.get(target) == capture_id:
        set_anchor_candidate(
            y_tracking,
            target,
            "coarse",
            make_y_anchor(record, precision="coarse"),
            Y_ANCHOR_PRECISION_ORDER,
            axis_group="y",
        )
        set_anchor_candidate(
            xz_tracking,
            target,
            "coarse",
            make_coarse_xz_anchor(record),
            XZ_ANCHOR_PRECISION_ORDER,
            axis_group="xz",
        )

    if Y_ANCHOR_SOURCE_CAPTURE.get(target) == capture_id:
        set_anchor_candidate(
            y_tracking,
            target,
            "refined",
            make_y_anchor(record, precision="refined"),
            Y_ANCHOR_PRECISION_ORDER,
            axis_group="y",
        )

    if XZ_ANCHOR_BALL_CAPTURE.get(target) == capture_id:
        reference_capture_id = XZ_ANCHOR_REFERENCE_CAPTURE[target]
        if as_dict(as_dict(memory.get("capture_records")).get(reference_capture_id)):
            set_anchor_candidate(
                xz_tracking,
                target,
                "fine",
                make_fine_xz_anchor(memory, record),
                XZ_ANCHOR_PRECISION_ORDER,
                axis_group="xz",
            )


def y_position_anchor(memory: JsonDict, target: str, *, required_precision: str | None = None) -> JsonDict:
    run = require_active_run(memory)
    anchor = as_dict(as_dict(memory.get("y_position_tracking")).get(target))
    if not anchor:
        raise ValueError(
            f"{target} has no recorded Y anchor; capture {COARSE_ANCHOR_SOURCE_CAPTURE.get(target)} first"
        )
    precision = inferred_anchor_precision(anchor, axis_group="y")
    if required_precision and precision != required_precision:
        raise ValueError(f"{target} requires a {required_precision} Y anchor; active precision is {precision}")
    require_entity_run_id(anchor, run, f"{target} Y anchor")
    return anchor


def current_tracked_side_y_down_um(
    memory: JsonDict,
    target: str,
    current_positions: JsonDict,
    *,
    required_precision: str | None = None,
) -> float:
    anchor = y_position_anchor(memory, target, required_precision=required_precision)
    tower = TARGET_TOWER[target]
    current_raw_y = axis_value(current_positions, tower, "machine_y_um")
    zero_machine_y_um = finite_float(anchor["zero_machine_y_um"], f"{target}.y_anchor.zero_machine_y_um")
    # Inverse of the write-side sum: side_y_down_um = zero - current, since
    # machine_y_um increases upward and side_y_down_um increases downward.
    return zero_machine_y_um - current_raw_y


def xz_position_anchor(memory: JsonDict, target: str, *, required_precision: str | None = None) -> JsonDict:
    run = require_active_run(memory)
    anchor = as_dict(as_dict(memory.get("xz_position_tracking")).get(target))
    if not anchor:
        raise ValueError(
            f"{target} has no recorded X/Z anchor; capture {COARSE_ANCHOR_SOURCE_CAPTURE.get(target)} first"
        )
    precision = inferred_anchor_precision(anchor, axis_group="xz")
    if required_precision and precision != required_precision:
        raise ValueError(f"{target} requires a {required_precision} X/Z anchor; active precision is {precision}")
    require_entity_run_id(anchor, run, f"{target} X/Z anchor")
    return anchor


def current_tracked_xz_um(
    memory: JsonDict,
    target: str,
    current_positions: JsonDict,
    *,
    required_precision: str | None = None,
) -> tuple[float, float]:
    anchor = xz_position_anchor(memory, target, required_precision=required_precision)
    tower = TARGET_TOWER[target]
    current_raw_x = axis_value(current_positions, tower, "machine_x_um")
    current_raw_z = axis_value(current_positions, tower, "machine_z_um")
    zero_machine_x_um = finite_float(anchor["zero_machine_x_um"], f"{target}.xz_anchor.zero_machine_x_um")
    zero_machine_z_um = finite_float(anchor["zero_machine_z_um"], f"{target}.xz_anchor.zero_machine_z_um")
    return current_raw_x - zero_machine_x_um, current_raw_z - zero_machine_z_um


def recorded_capture(memory: JsonDict, capture_id: str) -> JsonDict:
    run = require_active_run(memory)
    record = as_dict(as_dict(memory.get("capture_records")).get(capture_id))
    if not record:
        raise ValueError(f"reviewed capture {capture_id} is required")
    require_entity_run_id(record, run, f"capture {capture_id}")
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


def side_rectangle_geometry(rectangle: Rectangle, short_edge_um: float) -> JsonDict:
    """Lower long edge = trench-surface reference; short edge = vertical scale.

    The long edge's own pixel length is used only internally to tell it apart
    from the short edge. It is not a distance from any reference boundary, so
    it is deliberately not returned as an "overhang" - there is no reference
    edge yet to measure an overhang from, and exposing a bare edge length
    under that name invited it to be misused as one.
    """
    corners = rectangle.corners
    if len(corners) != 4:
        raise ValueError("side laser rectangle requires four corners")
    edges = []
    for index, start in enumerate(corners):
        end = corners[(index + 1) % 4]
        length = math.hypot(end[0] - start[0], end[1] - start[1])
        if length <= 0:
            raise ValueError("side laser rectangle has a zero-length edge")
        edges.append((length, index))
    _, long_index = max(edges, key=lambda item: item[0])
    short_length = min(item[0] for item in edges)
    edge_a = (corners[long_index], corners[(long_index + 1) % 4])
    edge_b = (corners[(long_index + 2) % 4], corners[(long_index + 3) % 4])
    y_a = 0.5 * (edge_a[0][1] + edge_a[1][1])
    y_b = 0.5 * (edge_b[0][1] + edge_b[1][1])
    lower_y, upper_y = (y_a, y_b) if y_a >= y_b else (y_b, y_a)
    scale = short_edge_um / short_length
    return {
        "lower_long_edge_y_px": lower_y,
        "upper_long_edge_y_px": upper_y,
        "short_edge_length_px": short_length,
        "um_per_pixel": scale,
    }


def side_geometry(session: JsonDict, ball_role: str) -> JsonDict:
    rectangle = rectangle_for_role(session, "laser_rectangle_sideview")
    geometry = side_rectangle_geometry(rectangle, LASER_RECTANGLE_SIDEVIEW_SHORT_EDGE_UM)
    floor_line = line_for_role(session, "trench_bottom_floor")
    top_y = geometry["lower_long_edge_y_px"]
    floor_y = floor_line.y_mid
    signed_separation_px = floor_y - top_y
    if abs(signed_separation_px) <= 1e-12:
        raise ValueError("side-view direction is invalid: trench floor and rectangle lower edge have the same image y")
    separation_px = abs(signed_separation_px)
    # Scale is self-calibrated from the laser-rectangle-sideview's own known
    # short edge (150um), not from the trench_bottom_floor/rectangle-edge
    # separation - the same manufactured-reference approach the top view's
    # laser_reference rectangle already uses, replacing the previous
    # ball-radius-derived scale. See COMMON_MISTAKES.md item 25 for why a
    # detected/drawn feature's own separation was previously found unsafe to
    # trust for *scale* (only for direction).
    um_per_pixel = geometry["um_per_pixel"]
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
            "physical side_y_um is positive from the laser-rectangle-sideview's lower long edge "
            "(resting on the trench surface) toward trench_bottom_floor; scale is self-calibrated "
            "from the rectangle's known 150um short edge; direction comes from whichever of the "
            "rectangle's lower edge/trench_bottom_floor has the larger image y"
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


def rectangle_local_um_to_image_px(
    frame: JsonDict,
    machine_x_um: float,
    machine_z_um: float,
) -> tuple[float, float]:
    center = as_dict(frame["center_px"])
    x_axis = as_dict(frame["machine_x_axis_image_unit"])
    z_axis = as_dict(frame["machine_z_axis_image_unit"])
    scale = positive_float(frame["um_per_pixel"], "rectangle.um_per_pixel")
    dx_px = (
        machine_x_um / scale * finite_float(x_axis.get("x"), "rectangle.x_axis.x")
        + machine_z_um / scale * finite_float(z_axis.get("x"), "rectangle.z_axis.x")
    )
    dy_px = (
        machine_x_um / scale * finite_float(x_axis.get("y"), "rectangle.x_axis.y")
        + machine_z_um / scale * finite_float(z_axis.get("y"), "rectangle.z_axis.y")
    )
    return (
        finite_float(center.get("x"), "rectangle.center.x") + dx_px,
        finite_float(center.get("y"), "rectangle.center.y") + dy_px,
    )


def side_y_down_um_to_image_y_px(geometry: JsonDict, side_y_down_um: float) -> float:
    return finite_float(geometry.get("top_y_px"), "side.top_y_px") + side_y_down_um / finite_float(
        geometry.get("signed_um_per_pixel"),
        "side.signed_um_per_pixel",
    )


def camera_center_prediction(capture_id: str, session: JsonDict) -> JsonDict:
    """Predict the raw-image point to center before a zoom capture.

    Initial X.1.1 dual-view captures use top-view X and side-view Y to enter the
    intermediate side zoom.  The intermediate X.2.2 side-only captures recenter
    on their own detected side ball for the final side zoom (X.2.3).  X.3.1 and
    the intermediate X.3.2 top captures both use X and Y from the top-view
    laser frame so the fine-top zoom cannot be redirected to the side ball.
    """

    if capture_id not in CAMERA_CENTERING_DESTINATION_BY_SOURCE:
        raise ValueError(f"capture {capture_id} is not a camera-centering source")
    spec = as_dict(CAPTURE_SPECS.get(capture_id))
    target = str(spec.get("target") or "")

    if capture_id in SIDE_RECENTER_CAMERA_CENTERING_SOURCE_IDS:
        side_ball_role = f"{target}_side_ball"
        side_ball = circle_for_role(session, side_ball_role)
        side = side_geometry(session, side_ball_role)
        scale = side["um_per_pixel"]
        return {
            "source_capture_id": capture_id,
            "destination_capture_id": CAMERA_CENTERING_DESTINATION_BY_SOURCE[capture_id],
            "target": target,
            "prediction_kind": "side_recenter",
            "side_prediction_px": {
                "x": float(side_ball.x),
                "y": float(side_ball.y),
                "radius": float(side_ball.radius),
                "label": "next SIDE",
            },
            "predicted_ball_center_px": {"x": float(side_ball.x), "y": float(side_ball.y)},
            "camera_axis_scale_um_per_pixel": {
                "machine_x_um": float(scale),
                "machine_z_um": float(scale),
            },
            "pixel_source_rule": (
                "side ball's own detected pixel position; isotropic scale from the side "
                "laser-rectangle's known 150um short edge"
            ),
        }

    ball_role = f"{target}_gross_ball"
    top_ball = circle_for_role(session, ball_role)

    if capture_id in DUAL_VIEW_CAMERA_CENTERING_SOURCE_IDS:
        side_ball_role = f"{target}_side_ball"
        side_ball = circle_for_role(session, side_ball_role)
        side = side_geometry(session, side_ball_role)
        prediction_kind = "coarse_to_trench"
        top_scale = ball_um_per_pixel(top_ball)
        wall_role = "trench_side_left" if target == "ball_1" else "trench_side_right"
        wall = line_for_role(session, wall_role)
        side_offset_px = (DEFAULT_BALL_RADIUS_UM + TRENCH_SIDE_SURFACE_GAP_UM) / top_scale
        top_x_px = wall.x_mid + side_offset_px if target == "ball_1" else wall.x_mid - side_offset_px
        top_y_px = line_for_role(session, "chip_reference").y_mid
        target_side_y_down_um = TRENCH_TOP_TO_FLOOR_UM - (
            TRENCH_COARSE_FLOOR_CLEARANCE_UM + DEFAULT_BALL_RADIUS_UM
        )
        top_radius_px = top_ball.radius
        side_y_px = side_y_down_um_to_image_y_px(side, target_side_y_down_um)
        return {
            "source_capture_id": capture_id,
            "destination_capture_id": CAMERA_CENTERING_DESTINATION_BY_SOURCE[capture_id],
            "target": target,
            "prediction_kind": prediction_kind,
            "top_prediction_px": {
                "x": float(top_x_px),
                "y": float(top_y_px),
                "radius": float(top_radius_px),
                "label": "next TOP",
            },
            "side_prediction_px": {
                "x": float(side_ball.x),
                "y": float(side_y_px),
                "radius": float(side_ball.radius),
                "label": "next SIDE",
            },
            "predicted_ball_center_px": {"x": float(top_x_px), "y": float(side_y_px)},
            "camera_axis_scale_um_per_pixel": {
                "machine_x_um": float(top_scale),
                # Use the positive side-ball scale magnitude. Its signed scale
                # describes physical trench depth, not raw Camera_Z image shift.
                "machine_z_um": positive_float(side["um_per_pixel"], "side.um_per_pixel"),
            },
            "pixel_source_rule": "top prediction X combined with side prediction Y",
        }

    if capture_id not in TOP_VIEW_CAMERA_CENTERING_SOURCE_IDS:
        raise ValueError(f"capture {capture_id} has no camera-centering prediction policy")
    frame = rectangle_frame(rectangle_for_role(session, "laser_reference"))
    top_scale = positive_float(frame["um_per_pixel"], "rectangle.um_per_pixel")
    target_x_from_centroid_um = finite_float(
        frame["right_short_edge_x_um"],
        "right_short_edge_x_um",
    ) - (DEFAULT_BALL_RADIUS_UM + RISE_AND_CLEAR_X_CLEARANCE_UM)
    if target == "ball_1":
        target_z_um = (
            finite_float(frame["top_edge_z_um"], "top_edge_z_um")
            + LASER_CLEARANCE_UM
            + DEFAULT_BALL_RADIUS_UM
        )
    else:
        target_z_um = (
            finite_float(frame["bottom_edge_z_um"], "bottom_edge_z_um")
            - LASER_CLEARANCE_UM
            - DEFAULT_BALL_RADIUS_UM
        )
    top_x_px, top_y_px = rectangle_local_um_to_image_px(
        frame,
        target_x_from_centroid_um,
        target_z_um,
    )
    return {
        "source_capture_id": capture_id,
        "destination_capture_id": CAMERA_CENTERING_DESTINATION_BY_SOURCE[capture_id],
        "target": target,
        "prediction_kind": "fine_top_zoom",
        "top_prediction_px": {
            "x": float(top_x_px),
            "y": float(top_y_px),
            "radius": float(top_ball.radius),
            "label": "laser clear TOP",
        },
        "predicted_ball_center_px": {"x": float(top_x_px), "y": float(top_y_px)},
        "camera_axis_scale_um_per_pixel": {
            "machine_x_um": float(top_scale),
            "machine_z_um": float(top_scale),
        },
        "pixel_source_rule": "top prediction X and top prediction Y",
    }


def dual_view_camera_prediction(capture_id: str, session: JsonDict) -> JsonDict:
    """Compatibility wrapper for the initial dual-view centering captures."""

    if capture_id not in DUAL_VIEW_CAMERA_CENTERING_SOURCE_IDS:
        raise ValueError(f"capture {capture_id} is not a dual-view camera-centering source")
    return camera_center_prediction(capture_id, session)


def build_camera_centering_plan(record: JsonDict) -> JsonDict:
    source_capture_id = str(record.get("capture_id") or "")
    destination_capture_id = CAMERA_CENTERING_DESTINATION_BY_SOURCE.get(source_capture_id)
    if not destination_capture_id:
        raise ValueError(f"capture {source_capture_id} does not produce a camera-centering plan")
    prediction = camera_center_prediction(source_capture_id, as_dict(record.get("session")))
    dimensions = as_dict(record.get("image_dimensions_px"))
    width_px = positive_float(dimensions.get("image_width_px"), "image_width_px")
    height_px = positive_float(dimensions.get("image_height_px"), "image_height_px")
    image_center = {"x": width_px / 2.0, "y": height_px / 2.0}
    predicted = as_dict(prediction["predicted_ball_center_px"])
    scale = as_dict(prediction["camera_axis_scale_um_per_pixel"])
    predicted_x_px = finite_float(predicted.get("x"), "predicted_ball_center_px.x")
    predicted_y_px = finite_float(predicted.get("y"), "predicted_ball_center_px.y")
    scale_x = positive_float(scale.get("machine_x_um"), "camera scale X")
    scale_z = positive_float(scale.get("machine_z_um"), "camera scale Z")
    source_pose = normalize_machine_positions(as_dict(record.get("machine_positions_um")))
    source_camera_x_um = axis_value(source_pose, "camera", "machine_x_um")
    source_camera_z_um = axis_value(source_pose, "camera", "machine_z_um")

    # Camera motion shifts the observed image opposite to tower/object motion:
    # +Camera_X shifts the object left; +Camera_Z shifts it down.  Therefore X
    # uses (prediction-center), while Z uses (center-prediction).
    delta_camera_x_um = (predicted_x_px - image_center["x"]) * scale_x
    delta_camera_z_um = (image_center["y"] - predicted_y_px) * scale_z
    target_pose = {
        "machine_x_um": source_camera_x_um + delta_camera_x_um,
        "machine_z_um": source_camera_z_um + delta_camera_z_um,
    }
    plan: JsonDict = {
        "run_id": required_text(record, "run_id"),
        "source_capture_id": source_capture_id,
        "source_capture_revision": int(record.get("revision") or 0),
        "destination_capture_id": destination_capture_id,
        "target": record.get("target"),
        "calculated_at_utc": utc_now_text(),
        "prediction": deepcopy_json(prediction),
        "source_camera_pose_um": {
            "machine_x_um": source_camera_x_um,
            "machine_z_um": source_camera_z_um,
        },
        "image_center_px": image_center,
        "pixel_offset_prediction_minus_center_px": {
            "image_x_px": predicted_x_px - image_center["x"],
            "image_y_px": predicted_y_px - image_center["y"],
        },
        "camera_delta_um": {
            "machine_x_um": delta_camera_x_um,
            "machine_z_um": delta_camera_z_um,
        },
        "target_camera_pose_um": target_pose,
        "camera_y_policy": "use the destination capture's stored or capture-specific Camera_Y",
        "zoom_policy": "move Camera_X/Camera_Z first, then apply the stored capture zoom",
    }
    preserve_through = CAMERA_CENTERING_PRESERVE_THROUGH.get(destination_capture_id)
    if preserve_through:
        plan["preserve_camera_pose_through_capture_id"] = preserve_through
        plan["preserve_camera_pose_policy"] = (
            "the follow-up capture preserves Camera_X/Camera_Z and Zoom, but applies its stored Camera_Y"
        )
    return plan


def coarse_to_trench_deltas(memory: JsonDict, spec: JsonDict, current_positions: JsonDict) -> JsonDict:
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
    captured_side_y_um = (side_ball.y - side["top_y_px"]) * side["signed_um_per_pixel"]
    target_side_y_um = TRENCH_TOP_TO_FLOOR_UM - (TRENCH_COARSE_FLOOR_CLEARANCE_UM + DEFAULT_BALL_RADIUS_UM)

    coarse_top = top_ball_relative_to_laser_same_capture(session, ball_role)
    captured_relative_x_um = finite_float(coarse_top["measured_machine_x_um"], "coarse captured x")
    captured_relative_z_um = finite_float(coarse_top["measured_machine_z_um"], "coarse captured z")
    target_relative_x_um = captured_relative_x_um + delta_x_um
    target_relative_z_um = captured_relative_z_um + delta_z_um
    current_relative_x_um, current_relative_z_um = current_tracked_xz_um(
        memory, target, current_positions, required_precision="coarse"
    )
    current_side_y_um = current_tracked_side_y_down_um(
        memory, target, current_positions, required_precision="coarse"
    )
    return {
        "machine_x_um": target_relative_x_um - current_relative_x_um,
        "machine_z_um": target_relative_z_um - current_relative_z_um,
        # machine_y increases upward while side_y_down increases downward.
        "machine_y_um": current_side_y_um - target_side_y_um,
        "target_side_y_down_um": target_side_y_um,
        "measurement": {
            "source_capture_id": capture_id,
            "anchor_precision": "coarse",
            "top_um_per_pixel": um_per_pixel_top,
            "side_um_per_pixel": side["um_per_pixel"],
            "wall_role": wall_role,
            "side_y_rule": side["coordinate_rule"],
            "captured_side_y_down_um": captured_side_y_um,
            "current_tracked_side_y_down_um": current_side_y_um,
            "target_relative_x_um": target_relative_x_um,
            "target_relative_z_um": target_relative_z_um,
            "current_tracked_relative_x_um": current_relative_x_um,
            "current_tracked_relative_z_um": current_relative_z_um,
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
    source_edge_x_um = finite_float(frame["right_short_edge_x_um"], "right_short_edge_x_um")
    return {
        # Use the same physical origin as the fine X/Z anchor. Promotion from
        # coarse to fine changes measurement precision, not coordinate meaning.
        "measured_machine_x_um": measured["machine_x_um"] - source_edge_x_um,
        "measured_machine_z_um": measured["machine_z_um"],
        "measured_machine_x_from_centroid_um": measured["machine_x_um"],
        "laser_rectangle_frame": frame,
    }


def rise_and_clear_deltas(memory: JsonDict, spec: JsonDict, current_positions: JsonDict) -> JsonDict:
    target = str(spec["target"])
    refine_record = recorded_capture(memory, str(spec["refine_capture_id"]))
    refine_session = as_dict(refine_record.get("session"))
    side_role = f"{target}_side_ball"
    side = side_center_y_down_um(refine_session, side_role)
    captured_side_y_um = finite_float(side["side_y_down_um"], "captured_side_y_down_um")
    target_side_y_um = -(TRENCH_RAISED_TOP_CLEARANCE_UM + DEFAULT_BALL_RADIUS_UM)

    coarse_record = recorded_capture(memory, str(spec["coarse_capture_id"]))
    coarse_session = as_dict(coarse_record.get("session"))
    ball_role = f"{target}_gross_ball"
    top = top_ball_relative_to_laser_same_capture(coarse_session, ball_role)
    frame = as_dict(top["laser_rectangle_frame"])
    # Both coarse and fine anchors define X=0 at the rectangle's right short
    # edge. Clear it by one radius plus RISE_AND_CLEAR_X_CLEARANCE_UM extra
    # margin, rather than letting the ball edge sit exactly on the edge.
    target_x_um = -(DEFAULT_BALL_RADIUS_UM + RISE_AND_CLEAR_X_CLEARANCE_UM)
    if target == "ball_1":
        target_z_um = finite_float(frame["top_edge_z_um"], "top_edge_z_um") + LASER_CLEARANCE_UM + DEFAULT_BALL_RADIUS_UM
    else:
        target_z_um = finite_float(frame["bottom_edge_z_um"], "bottom_edge_z_um") - LASER_CLEARANCE_UM - DEFAULT_BALL_RADIUS_UM
    current_x_um, current_z_um = current_tracked_xz_um(
        memory, target, current_positions, required_precision="coarse"
    )
    current_side_y_um = current_tracked_side_y_down_um(
        memory, target, current_positions, required_precision="refined"
    )
    return {
        "machine_y_um": current_side_y_um - target_side_y_um,
        "machine_x_um": target_x_um - current_x_um,
        "machine_z_um": target_z_um - current_z_um,
        "target_side_y_down_um": target_side_y_um,
        "measurement": {
            "refine_capture_id": spec["refine_capture_id"],
            "coarse_capture_id": spec["coarse_capture_id"],
            "xz_anchor_precision": "coarse",
            "y_anchor_precision": "refined",
            "captured_side_y_down_um": captured_side_y_um,
            "current_side_y_down_um": current_side_y_um,
            "current_laser_relative_x_um": current_x_um,
            "current_laser_relative_z_um": current_z_um,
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
    current_x, current_z = current_tracked_xz_um(
        memory, target, current_positions, required_precision="fine"
    )
    current_y = current_tracked_side_y_down_um(
        memory, target, current_positions, required_precision="refined"
    )
    return {
        "machine_x_um": desired["machine_x_um"] - current_x,
        "machine_z_um": desired["machine_z_um"] - current_z,
        # side_y_down and raw machine Y have opposite signs.
        "machine_y_um": current_y - desired["machine_y_um"],
        "target_side_y_down_um": desired["machine_y_um"],
        "measurement": {
            "source": "position_anchors",
            "xz_anchor": deepcopy_json(xz_position_anchor(memory, target, required_precision="fine")),
            "y_anchor": deepcopy_json(y_position_anchor(memory, target, required_precision="refined")),
            "current_tracked_machine_x_um": current_x,
            "current_tracked_machine_z_um": current_z,
            "current_tracked_side_y_down_um": current_y,
        },
        "target_coordinates_um": deepcopy_json(desired),
    }


def next_camera_center_move(params: JsonDict) -> JsonDict:
    destination_capture_id = required_text(params, "capture_id")
    expected_source = CAMERA_CENTERING_SOURCE_BY_DESTINATION.get(destination_capture_id)
    if not expected_source:
        raise ValueError(f"capture {destination_capture_id} does not use dynamic camera centering")
    current_positions = required_machine_positions_payload(params)
    memory = load_memory(params)
    run = require_active_run(memory)
    plan = as_dict(as_dict(memory.get("camera_centering_plans")).get(destination_capture_id))
    if not plan:
        raise ValueError(
            f"camera-centering plan for {destination_capture_id} is missing; "
            f"submit and record {expected_source} first"
        )
    require_entity_run_id(plan, run, f"camera-centering plan for {destination_capture_id}")
    if str(plan.get("source_capture_id") or "") != expected_source:
        raise ValueError(f"camera-centering plan for {destination_capture_id} has the wrong source capture")
    source_record = recorded_capture(memory, expected_source)
    if int(plan.get("source_capture_revision") or 0) != int(source_record.get("revision") or 0):
        raise ValueError(f"camera-centering plan for {destination_capture_id} is stale")
    target_pose = as_dict(plan.get("target_camera_pose_um"))
    target_camera_x_um = finite_float(target_pose.get("machine_x_um"), "target Camera_X")
    target_camera_z_um = finite_float(target_pose.get("machine_z_um"), "target Camera_Z")
    moves = [
        move_payload(
            stage="Camera_X",
            target_um=target_camera_x_um,
            current_um=axis_value(current_positions, "camera", "machine_x_um"),
            phase=f"camera_center_{destination_capture_id}",
            note=f"remembered {expected_source} camera-center prediction X to image center",
            metadata={"source_capture_id": expected_source, "source_revision": plan["source_capture_revision"]},
        ),
        move_payload(
            stage="Camera_Z",
            target_um=target_camera_z_um,
            current_um=axis_value(current_positions, "camera", "machine_z_um"),
            phase=f"camera_center_{destination_capture_id}",
            note=f"remembered {expected_source} camera-center prediction Y to image center",
            metadata={"source_capture_id": expected_source, "source_revision": plan["source_capture_revision"]},
        ),
    ]
    return flatten_moves(
        moves,
        action="camera_center_move_requested",
        status=(
            f"camera target for {destination_capture_id} loaded from remembered "
            f"{expected_source} revision {plan['source_capture_revision']} prediction"
        ),
        extra={
            "run_id": run["run_id"],
            "capture_id": destination_capture_id,
            "source_capture_id": expected_source,
            "source_capture_revision": int(plan["source_capture_revision"]),
            "target_camera_x_um": target_camera_x_um,
            "target_camera_z_um": target_camera_z_um,
            "camera_centering_plan": deepcopy_json(plan),
        },
    )


def next_transition_move(params: JsonDict) -> JsonDict:
    transition_id = required_text(params, "transition_id")
    spec = as_dict(TRANSITION_SPECS.get(transition_id))
    if not spec:
        raise ValueError(f"unsupported transition_id {transition_id}")
    current_positions = required_machine_positions_payload(params)
    memory = load_memory(params)
    run = require_active_run(memory)
    transitions = as_dict(memory.setdefault("transitions", {}))
    plan = as_dict(transitions.get(transition_id))
    if plan:
        require_entity_run_id(plan, run, f"transition {transition_id}")
    if not plan or str(plan.get("status") or "") not in {"pending", "complete"}:
        plan = build_transition_plan(memory, transition_id, spec, current_positions)
        transitions[transition_id] = plan
        memory["transitions"] = transitions
        persist_memory(memory, params)
    if str(plan.get("status") or "") == "complete":
        return flatten_moves(
            [],
            action="transition_complete",
            status=f"{transition_id} already complete",
            extra={"run_id": run["run_id"], "transition_id": transition_id},
        )
    return next_pending_plan_move(plan, transition_id)


def build_transition_plan(memory: JsonDict, transition_id: str, spec: JsonDict, current_positions: JsonDict) -> JsonDict:
    run = require_active_run(memory)
    target = str(spec["target"])
    tower = TARGET_TOWER[target]
    kind = str(spec["kind"])
    if kind == "coarse_to_trench":
        deltas = coarse_to_trench_deltas(memory, spec, current_positions)
        order = ("machine_x_um", "machine_z_um", "machine_y_um")
    elif kind == "rise_and_clear_laser":
        deltas = rise_and_clear_deltas(memory, spec, current_positions)
        order = ("machine_y_um", "machine_x_um", "machine_z_um")
    elif kind == "final_place":
        require_workflow_ready(memory, target)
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
        "run_id": run["run_id"],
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
        return flatten_moves(
            [],
            action="transition_complete",
            status=f"{transition_id} complete",
            extra={"run_id": plan.get("run_id"), "transition_id": transition_id},
        )
    move = as_dict(moves[next_index])
    return flatten_moves(
        [move],
        action="move_requested",
        status=f"{transition_id} move {next_index + 1} of {len(moves)} requested",
        extra={"run_id": plan.get("run_id"), "transition_id": transition_id, "move_index": next_index},
    )


def record_applied_move(params: JsonDict) -> JsonDict:
    transition_id = required_text(params, "transition_id")
    stage = required_text(params, "stage")
    post_positions = required_machine_positions_payload(params)
    memory = load_memory(params)
    run = require_active_run(memory)
    plan = as_dict(as_dict(memory.get("transitions")).get(transition_id))
    if not plan:
        raise ValueError(f"transition {transition_id} has no pending plan")
    require_entity_run_id(plan, run, f"transition {transition_id}")
    moves = list(plan.get("planned_moves") or [])
    index = int(plan.get("next_index") or 0)
    if index >= len(moves):
        plan["status"] = "complete"
    else:
        expected = as_dict(moves[index])
        if str(expected.get("stage") or "") != stage:
            raise ValueError(f"applied stage {stage} does not match expected {expected.get('stage')}")
        stage_axis = AXIS_FOR_STAGE.get(stage)
        if stage_axis is None:
            raise ValueError(f"applied stage {stage} is not a supported queried stage")
        stage_group, axis = stage_axis
        expected_target_um = finite_float(expected.get("target_um"), f"{transition_id}.{stage}.target_um")
        observed_target_um = axis_value(post_positions, stage_group, axis)
        target_error_um = observed_target_um - expected_target_um
        if abs(target_error_um) > APPLIED_MOVE_POSITION_TOLERANCE_UM:
            raise ValueError(
                f"applied stage {stage} queried {observed_target_um:.6f} um after move, "
                f"expected {expected_target_um:.6f} um within "
                f"{APPLIED_MOVE_POSITION_TOLERANCE_UM:.6f} um"
            )
        applied = plan.get("applied_moves")
        if not isinstance(applied, list):
            applied = []
        applied.append(
            {
                "run_id": run["run_id"],
                "stage": stage,
                "recorded_at_utc": utc_now_text(),
                "expected_target_um": expected_target_um,
                "observed_target_um": observed_target_um,
                "target_error_um": target_error_um,
                "position_tolerance_um": APPLIED_MOVE_POSITION_TOLERANCE_UM,
                "post_move_positions_um": post_positions,
            }
        )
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
        "run_id": run["run_id"],
        "transition_id": transition_id,
        "complete": str(plan.get("status") or "") == "complete",
    }


def mark_workflow_ready(params: JsonDict) -> JsonDict:
    target = required_text(params, "target")
    if target not in TARGET_TOWER:
        raise ValueError("target must be ball_1 or ball_2")
    memory = load_memory(params)
    run = require_active_run(memory)
    required_captures = CAPTURE_ORDER_BY_TARGET[target]
    missing = [capture_id for capture_id in required_captures if not as_dict(memory.get("capture_records")).get(capture_id)]
    if missing:
        raise ValueError(f"{target} workflow cannot be ready; missing captures: {', '.join(missing)}")
    for capture_id in required_captures:
        recorded_capture(memory, capture_id)
    y_position_anchor(memory, target, required_precision="refined")
    xz_position_anchor(memory, target, required_precision="fine")
    workflow_status = as_dict(memory.setdefault("workflow_status", {}))
    workflow_status[target] = {
        "run_id": run["run_id"],
        "status": "ready_for_final",
        "updated_at_utc": utc_now_text(),
        "latest_capture_revisions": {
            capture_id: int(recorded_capture(memory, capture_id).get("revision") or 0)
            for capture_id in required_captures
        },
    }
    persist_memory(memory, params)
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "workflow_ready_for_final",
        "status": f"{target} workflow is ready for final placement",
        "move_count": 0,
        "run_id": run["run_id"],
    }


def require_workflow_ready(memory: JsonDict, target: str) -> JsonDict:
    run = require_active_run(memory)
    status = as_dict(as_dict(memory.get("workflow_status")).get(target))
    require_entity_run_id(status, run, f"{target} workflow status")
    if str(status.get("status") or "") != "ready_for_final":
        raise ValueError(f"{target} is not ready for final placement")
    latest_revisions = as_dict(status.get("latest_capture_revisions"))
    for capture_id in CAPTURE_ORDER_BY_TARGET[target]:
        record = recorded_capture(memory, capture_id)
        expected_revision = int(latest_revisions.get(capture_id) or 0)
        if expected_revision != int(record.get("revision") or 0):
            raise ValueError(
                f"{target} workflow-ready state is stale for {capture_id}; "
                "mark the workflow ready again after its latest accepted capture"
            )
    return status


def final_ball_to_laser(params: JsonDict) -> JsonDict:
    memory = load_memory(params)
    run = require_active_run(memory)
    current_positions = required_machine_positions_payload(params)
    compact = {}
    for target in ("ball_1", "ball_2"):
        require_workflow_ready(memory, target)
        current_x, current_z = current_tracked_xz_um(
            memory, target, current_positions, required_precision="fine"
        )
        current_y = current_tracked_side_y_down_um(
            memory, target, current_positions, required_precision="refined"
        )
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
    run["final_placement_recorded_at_utc"] = utc_now_text()
    run["final_capture_revisions"] = {
        capture_id: int(recorded_capture(memory, capture_id).get("revision") or 0)
        for target in ("ball_1", "ball_2")
        for capture_id in CAPTURE_ORDER_BY_TARGET[target]
    }
    memory["active_run"] = run
    persist_memory(memory, params)
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "final_ball_to_laser_recorded",
        "status": "final ball positions relative to laser rectangle computed",
        "move_count": 0,
        "run_id": run["run_id"],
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
                "side_y_down_um": "positive from the laser-rectangle-sideview's lower long edge toward trench_bottom_floor (deeper into the trench)",
                "machine_y_um": "increases upward (confirmed against the real machine); opposite physical direction from side_y_down_um",
            },
        },
        "final_targets_um": {
            "reference_feature": "laser_reference rectangle's right short edge (the physical source), not its centroid",
            **deepcopy_json(FINAL_TARGETS_UM),
            "center_spacing_um": FINAL_CENTER_SPACING_UM,
        },
        "final_surface_gaps_um": deepcopy_json(FINAL_SURFACE_GAPS_UM),
        "position_anchor_policy": {
            "current_position_rule": "active anchor plus every fresh QueryStage change; manual and commanded moves are included once",
            "y_precision_order": list(Y_ANCHOR_PRECISION_ORDER),
            "xz_precision_order": list(XZ_ANCHOR_PRECISION_ORDER),
            "coarse_sources": deepcopy_json(COARSE_ANCHOR_SOURCE_CAPTURE),
            "refined_y_sources": deepcopy_json(Y_ANCHOR_SOURCE_CAPTURE),
            "fine_xz_reference_sources": deepcopy_json(XZ_ANCHOR_REFERENCE_CAPTURE),
            "fine_xz_ball_sources": deepcopy_json(XZ_ANCHOR_BALL_CAPTURE),
            "final_required_precision": {"machine_y_um": "refined", "machine_x_um": "fine", "machine_z_um": "fine"},
        },
        "run_memory_policy": {
            "run_id": "UUID-based and required on every operational record, plan, transition, anchor, and workflow-ready state",
            "start_rule": "begin_run preserves calibrations only and clears all previous run-scoped state",
            "legacy_rule": "legacy memory may import calibration records only and cannot drive motion",
            "motion_rule": "every movement-producing command rejects missing, completed, or mismatched active runs",
            "revision_rule": "run identity supplements rather than replaces source-capture revision checks",
            "final_rule": "both workflow-ready snapshots must match the latest accepted active-run revisions before final placement",
            "calibration_rule": "calibrations carry no run_id and remain reusable across runs",
            "entry_rule": "each ball must start within 1 um of its live calibrated pickup pose and may create one calibrated entry plan per active run; a second request is rejected instead of reusing the offset",
        },
        "accepted_capture_evidence_policy": {
            "operational_use": False,
            "save_trigger": "final accepted Submit only; Retake creates no evidence",
            "relative_folder": "cleanroom_run_evidence/<run_id>/captures/<capture_id>/revision_###",
            "files": ["raw_image.bmp", "annotated_image.png", "review.json"],
            "manifest": "run-level manifest indexes historical and latest capture revisions",
            "failure_rule": "warn the operator after operational memory is committed; do not stop the workflow",
        },
        "capture_timing_policy": {
            "initial_capture_settings_settle_delay_ms": CAPTURE_SETTINGS_SETTLE_DELAY_MS,
            "delay_placement": "after initial movement/settings setup and immediately before the retake-loop label",
            "retake_delay_ms": 0,
            "scope": "ball-workflow review captures only; manual save, camera-only, and final placement are excluded",
        },
        "camera_centering_policy": {
            "source_to_zoom_capture": deepcopy_json(CAMERA_CENTERING_DESTINATION_BY_SOURCE),
            "fine_top_lateral_pose_and_zoom_preserved_through": deepcopy_json(CAMERA_CENTERING_PRESERVE_THROUGH),
            "camera_y_by_capture_um": {
                capture_id: capture_camera_pose(DEFAULT_CLEANROOM_DATA, capture_id).get("machine_y_um")
                for capture_ids in CAPTURE_ORDER_BY_TARGET.values()
                for capture_id in capture_ids
            },
            "effective_zoom_by_capture_um": {
                capture_id: capture_settings(DEFAULT_CLEANROOM_DATA, capture_id).get("zoom_um")
                for capture_ids in CAPTURE_ORDER_BY_TARGET.values()
                for capture_id in capture_ids
            },
            "prediction_rule": (
                "X.1.1 side-zoom entry combines top-view X with side-view Y, targeting the "
                "intermediate X.2.2 zoom; X.2.2 recenters on its own detected side ball "
                "(isotropic scale from the side laser-rectangle's known 150um short edge), "
                "targeting the final X.2.3 zoom; X.3.1 targets the intermediate X.3.2 half "
                "zoom, and X.3.2 targets the fine-top X.4.1 zoom - both top-view hops use "
                "top-view X and top-view Y only from the same laser-rectangle formula"
            ),
            "target_rule": "absolute Camera_X/Camera_Z target is calculated and remembered when the source capture is accepted",
            "current_pose_rule": "fresh current pose is used only to report the pending absolute move delta; it never rebases the remembered target",
            "camera_y_rule": (
                "capture-specific: intermediate side zoom -47798 (provisional), refined side "
                "-47798, laser-clear wide -45095, top half zoom -44997 (provisional), fine "
                "rectangle -44997, and fine ball -44196.75 um for both balls"
            ),
            "zoom_rule": "intermediate side/half-top zooms (X.2.2/X.3.2) use 2000 um (provisional); refined side (X.2.3) uses 4500 um; fine rectangle/ball (X.4.1/X.5.1) use 4000 um; X.5.1 inherits X.4.1 Zoom without another Zoom move",
            "retake_rule": "no camera, zoom, tower, exposure, or illumination changes inside the retake loop",
        },
        "physical_constants_um": {
            "ball_diameter_um": DEFAULT_BALL_DIAMETER_UM,
            "ball_radius_um": DEFAULT_BALL_RADIUS_UM,
            "laser_rectangle_short_edge_um": LASER_RECTANGLE_SHORT_EDGE_UM,
            "trench_top_to_floor_um": TRENCH_TOP_TO_FLOOR_UM,
            "trench_side_surface_gap_um": TRENCH_SIDE_SURFACE_GAP_UM,
            "trench_coarse_floor_clearance_um": TRENCH_COARSE_FLOOR_CLEARANCE_UM,
            "trench_raised_top_clearance_um": TRENCH_RAISED_TOP_CLEARANCE_UM,
            "laser_clearance_um": LASER_CLEARANCE_UM,
            "rise_and_clear_x_clearance_um": RISE_AND_CLEAR_X_CLEARANCE_UM,
            "entry_clearance_above_entry_target_um": ENTRY_CLEARANCE_ABOVE_ENTRY_TARGET_UM,
        },
        "motion_ordering_policy": {
            "principle": "raise to clearance Y before lateral X/Z motion; lower Y only after lateral motion is committed",
            "coarse_to_trench_axis_order": ["machine_x_um", "machine_z_um", "machine_y_um"],
            "rise_and_clear_laser_axis_order": ["machine_y_um", "machine_x_um", "machine_z_um"],
            "final_place_axis_order": ["machine_x_um", "machine_z_um", "machine_y_um"],
            "final_ball_order": [TRANSITION_SPECS[transition_id]["target"] for transition_id in FINAL_PLACEMENT_TRANSITION_ORDER],
            "entry_axis_order": ["machine_y_um", "machine_z_um", "machine_x_um", "machine_y_um"],
            "entry_move_rule": (
                "raise Align_Y to stored entry Y plus its daily offset plus 20000 um; "
                "move offset-adjusted entry Z before entry X; then lower Align_Y to the "
                "offset-adjusted entry Y"
            ),
        },
        "dispatch_commands": [
            "init",
            "begin_run",
            "require_active_run",
            "complete_run",
            "record_calibration",
            "require_calibration",
            "next_entry_move",
            "record_capture",
            "next_camera_center_move",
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
