"""Reviewed image anchors bound to tower, frame and calibration provenance."""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
import math

TOWER_AXES = {"tower1": ("Align_X1", "Align_Z1"), "tower2": ("Align_X2", "Align_Z2")}


ANCHOR_CONVENTION = "top_xz_stage_translation_v1"


def number(value, name, *, positive=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{name}: enter a finite number")
    if positive and value <= 0:
        raise ValueError(f"{name}: enter a number greater than zero")
    return float(value)


def _select(value, name, allowed):
    if value not in allowed:
        raise ValueError(f"{name}: choose one of {', '.join(map(str, allowed))}")
    return value


def make_scale(geometry, known_length_um, positive_axis, perpendicular_sign):
    """Drawn endpoint 1 -> 2 defines +axis; clockwise normal defines the other."""
    if geometry.get("kind") != "line" or len(geometry.get("points", [])) != 2:
        raise ValueError("Scale needs one accepted directed line")
    a, b = geometry["points"]
    dx, dy = b[0]-a[0], b[1]-a[1]
    length = math.hypot(dx, dy)
    if length < 1 or not math.isfinite(length):
        raise ValueError("Scale endpoints must be at least one pixel apart")
    units = number(known_length_um, "Known length", positive=True)/length
    _select(positive_axis, "Positive axis", ("X", "Z"))
    if type(perpendicular_sign) is not int or perpendicular_sign not in (-1, 1):
        raise ValueError("Choose the perpendicular sign explicitly")
    primary = [dx/length, dy/length]
    other = [-primary[1]*perpendicular_sign, primary[0]*perpendicular_sign]
    return {"um_per_pixel": units, "positive_axis": positive_axis,
            "perpendicular_sign": perpendicular_sign, "line": deepcopy(geometry),
            "x_basis": primary if positive_axis == "X" else other,
            "z_basis": primary if positive_axis == "Z" else other}


def feature_anchor(geometry, anchor):
    points = geometry["points"]
    if geometry["kind"] == "point" and anchor == "center" and len(points) == 1:
        return list(points[0])
    if geometry["kind"] == "line" and anchor in {"start", "end"}:
        return list(points[0 if anchor == "start" else 1])
    if geometry["kind"] in {"line", "rectangle"} and anchor == "center" and len(points) == 2:
        return [(points[0][a]+points[1][a])/2 for a in (0, 1)]
    raise ValueError("Anchor is incompatible with the accepted geometry")


def calculate_offset(scale, source, target, dx_um=0, dz_um=0):
    """Desired tower position = target + entered X/Z gap; delta = desired - source."""
    bindings = {(v.get("frame_id"), v.get("image_sha256"), v.get("generation")) for v in (scale, source, target)}
    if len(bindings) != 1 or None in next(iter(bindings)):
        raise ValueError("Scale and features must share the exact current capture provenance")
    if source.get("role") not in TOWER_AXES:
        raise ValueError("Offset source must be explicitly assigned to a tower")
    delta = [target["anchor_px"][a]-source["anchor_px"][a] for a in (0, 1)]
    x = sum(delta[a]*scale["x_basis"][a] for a in (0, 1))*scale["um_per_pixel"] + number(dx_um, "X gap")
    z = sum(delta[a]*scale["z_basis"][a] for a in (0, 1))*scale["um_per_pixel"] + number(dz_um, "Z gap")
    if not all(math.isfinite(v) for v in (x, z)):
        raise ValueError("Calculated move is nonfinite")
    return {"dx_um": x, "dz_um": z, "distance_um": math.hypot(x, z),
            "tower": source["role"], "frame_id": scale["frame_id"],
            "image_sha256": scale["image_sha256"], "generation": scale["generation"],
            "source_anchor_px": deepcopy(source["anchor_px"]), "target_anchor_px": deepcopy(target["anchor_px"]),
            "gap_um": [dx_um, dz_um]}


def _anchor_hash(value):
    return hashlib.sha256(json.dumps({k: v for k, v in value.items() if k != "sha256"},
        sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def make_anchor(review, frame, *, session_id=""):
    """Same translation anchor as Combined: zero_machine = source_stage - measured.

    A confirmed pixel measurement is converted once into machine coordinates.
    Later stage readbacks update the tower coordinate without reusing old pixels.
    """
    measured = review["measurement"]
    if measured.get("coordinate_convention") != ANCHOR_CONVENTION:
        raise ValueError("Manual vision result uses an incompatible top-view coordinate convention")
    tower = measured.get("tower")
    if tower not in TOWER_AXES:
        raise ValueError("Manual vision must bind a tower explicitly")
    axes = TOWER_AXES[tower]
    source_x, source_z = (number(frame["pose"][axis], axis) for axis in axes)
    relative_x = number(measured["relative_x_um"], "Measured anchor X")
    relative_z = number(measured["relative_z_um"], "Measured anchor Z")
    anchor = {"schema_version": 1, "kind": "top_view_anchor", "coordinate_convention": ANCHOR_CONVENTION,
        "tower": tower, "axes": list(axes), "anchor_name": measured["anchor_name"],
        "source_session_id": session_id, "source_frame_id": frame["frame_id"],
        "source_image_sha256": frame["image_sha256"], "source_image_size": deepcopy(frame["image_size"]),
        "source_pose": deepcopy(frame["pose"]),
        "source_settings": deepcopy(frame["settings"]),
        "source_machine_x_um": source_x, "source_machine_z_um": source_z,
        "source_relative_x_um": relative_x, "source_relative_z_um": relative_z,
        "zero_machine_x_um": source_x-relative_x, "zero_machine_z_um": source_z-relative_z,
        "calibration": deepcopy(measured["calibration"]),
        "accepted_definition": deepcopy(review["definition"]),
        "background_policy": "operator_assigned_stationary_reference"}
    anchor["sha256"] = _anchor_hash(anchor)
    return validate_anchor(anchor, tower)


def validate_anchor(anchor, tower):
    if not isinstance(anchor, dict) or anchor.get("kind") != "top_view_anchor" or type(anchor.get("schema_version")) is not int or anchor["schema_version"] != 1:
        raise ValueError("No compatible saved top-view anchor exists; run Manual vision and Remember anchor first")
    if anchor.get("coordinate_convention") != ANCHOR_CONVENTION:
        raise ValueError("Saved anchor uses an incompatible coordinate convention; measure it again")
    if tower not in TOWER_AXES or anchor.get("tower") != tower or anchor.get("axes") != list(TOWER_AXES[tower]):
        raise ValueError("Saved anchor belongs to a different tower or machine axes")
    required = {"source_machine_x_um", "source_machine_z_um", "source_relative_x_um", "source_relative_z_um",
        "zero_machine_x_um", "zero_machine_z_um", "source_pose", "source_image_size", "accepted_definition", "calibration"}
    if not required.issubset(anchor) or not isinstance(anchor["source_pose"], dict) or not isinstance(anchor["calibration"], dict):
        raise ValueError("Saved anchor is missing its measurement or capture provenance; measure it again")
    image_size = anchor["source_image_size"]
    if not isinstance(image_size, list) or len(image_size) != 2 or any(type(v) is not int or v <= 0 for v in image_size):
        raise ValueError("Saved anchor image dimensions are incompatible")
    if anchor.get("sha256") != _anchor_hash(anchor):
        raise ValueError("Saved anchor calibration or provenance changed; measure it again")
    for axis in ("x", "z"):
        source = number(anchor.get(f"source_machine_{axis}_um"), "Saved source stage")
        relative = number(anchor.get(f"source_relative_{axis}_um"), "Saved source coordinate")
        zero = number(anchor.get(f"zero_machine_{axis}_um"), "Saved zero stage")
        if zero != source-relative:
            raise ValueError("Saved anchor zero does not match its source measurement")
    calibration = anchor.get("calibration") or {}
    number(calibration.get("um_per_pixel"), "Saved image scale", positive=True)
    _select(calibration.get("positive_axis"), "Saved positive axis", ("X", "Z"))
    if type(calibration.get("perpendicular_sign")) is not int or calibration["perpendicular_sign"] not in (-1, 1):
        raise ValueError("Saved anchor has no explicit perpendicular axis convention")
    from cleanroom.domain.anchor_geometry import measure_definition
    measured = measure_definition(anchor["accepted_definition"], anchor["source_image_size"])
    if (measured["tower"] != tower or measured["calibration"] != calibration
            or measured["relative_x_um"] != anchor["source_relative_x_um"]
            or measured["relative_z_um"] != anchor["source_relative_z_um"]):
        raise ValueError("Saved anchor calibration is incompatible with its accepted geometry")
    for coordinate, stage in zip(("x", "z"), TOWER_AXES[tower]):
        if anchor["source_pose"][stage] != anchor[f"source_machine_{coordinate}_um"]:
            raise ValueError("Saved anchor source stage does not match its capture readback")
    return deepcopy(anchor)


def anchor_coordinates(anchor, pose):
    """Combined current_tracked_xz_um: live raw stage minus the saved zero."""
    anchor = validate_anchor(anchor, anchor.get("tower"))
    ax, az = TOWER_AXES[anchor["tower"]]
    return {"x_um": number(pose[ax], ax)-anchor["zero_machine_x_um"],
            "z_um": number(pose[az], az)-anchor["zero_machine_z_um"]}
