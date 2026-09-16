"""Accepted anchor drawings, pixel measurements and coordinate conventions."""
from __future__ import annotations

from copy import deepcopy
import math
import re

ACTIONS = ("accept", "retake", "retake_autofocus", "cancel")


FOCUS_FIELDS = ("half_range_um", "coarse_step_um", "fine_step_um", "speed_um_s")


IDENTIFIER = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,39}\Z")


def default_definition():
    return {"schema_version": 1, "image_size": None, "shapes": [
        {"id": "scale_line", "name": "Scale line", "kind": "line", "points": []},
        {"id": "tower_center", "name": "Tower center", "kind": "point", "points": []},
        {"id": "background", "name": "Background anchor", "kind": "point", "points": []}],
        "scale": {"shape": "scale_line", "known_length_um": None, "positive_axis": "Z", "perpendicular_sign": 1},
        "tower": {"tower": "tower1", "shape": "tower_center", "point": "center"},
        "anchor": {"name": "Background anchor", "shape": "background", "point": "center"},
        "buttons": [{"id": "accept", "label": "Accept", "action": "accept"},
                    {"id": "retake", "label": "Retake", "action": "retake"},
                    {"id": "cancel", "label": "Cancel", "action": "cancel"}], "autofocus": None}


def _text(value, label, limit=80):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"{label}: enter 1 to {limit} characters")
    return value.strip()


def _number(value, label, *, optional=False):
    if optional and value in (None, ""):
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
        raise ValueError(f"{label}: enter a positive finite number")
    return float(value)


def _id(value, label):
    if not isinstance(value, str) or not IDENTIFIER.fullmatch(value):
        raise ValueError(f"{label}: use a short identifier beginning with a letter")
    return value


def _image_size(value):
    if not isinstance(value, (list, tuple)) or len(value) != 2 or any(type(n) is not int or n < 1 for n in value):
        raise ValueError("Image size needs positive integer width and height")
    return list(value)


def validate_definition(definition, image_size=None, *, require_complete=False, allow_draft=False):
    """Normalize a definition; incomplete configure drafts contain empty marks."""
    if definition is None:
        if not allow_draft:
            raise ValueError("Configure the named shapes and scale before running")
        definition = default_definition()
    if not isinstance(definition, dict) or type(definition.get("schema_version", 1)) is not int or definition.get("schema_version", 1) != 1:
        raise ValueError("Anchor definition requires schema version 1")
    allowed = {"schema_version", "image_size", "shapes", "scale", "tower", "anchor", "buttons", "autofocus"}
    if set(definition) - allowed:
        raise ValueError("Unknown anchor definition fields")
    reference_size = None if definition.get("image_size") is None else _image_size(definition["image_size"])
    if image_size is not None:
        image_size = _image_size(image_size)
        if reference_size is not None and reference_size != image_size:
            raise ValueError("Saved marks use a different image size; reopen the review and check the current image")
        reference_size = image_size
    values = definition.get("shapes", [])
    if not isinstance(values, list) or not 1 <= len(values) <= 40:
        raise ValueError("Define 1 to 40 named shapes")
    shapes, names = {}, set()
    for raw in values:
        if not isinstance(raw, dict) or set(raw) != {"id", "name", "kind", "points"}:
            raise ValueError("Each shape needs id, name, kind and points")
        key, name, kind = _id(raw["id"], "Shape ID"), _text(raw["name"], "Shape name", 60), raw["kind"]
        if key in shapes or name.casefold() in names:
            raise ValueError("Shape IDs and names must be unique")
        if kind not in {"point", "line", "rectangle"}:
            raise ValueError("Choose a point, line or rectangle")
        points = raw["points"]
        needed = 1 if kind == "point" else 2
        if not isinstance(points, list) or len(points) not in ({needed} if require_complete else {0, needed}):
            raise ValueError(f"{name}: draw {'one point' if needed == 1 else 'two endpoints'}")
        clean_points = []
        for point in points:
            if (not isinstance(point, (list, tuple)) or len(point) != 2 or any(isinstance(n, bool) or
                    not isinstance(n, (int, float)) or not math.isfinite(n) for n in point)):
                raise ValueError(f"{name}: image points need finite x and y")
            x, y = map(float, point)
            if x < 0 or y < 0 or image_size is not None and (x > image_size[0]-1 or y > image_size[1]-1):
                raise ValueError(f"{name}: draw inside the current image")
            clean_points.append([x, y])
        if clean_points and kind == "line" and math.dist(*clean_points) < 1:
            raise ValueError(f"{name}: line endpoints must be at least one pixel apart")
        if clean_points and kind == "rectangle":
            clean_points = [[min(p[i] for p in clean_points) for i in (0, 1)],
                            [max(p[i] for p in clean_points) for i in (0, 1)]]
            if min(clean_points[1][i]-clean_points[0][i] for i in (0, 1)) < 1:
                raise ValueError(f"{name}: rectangle needs positive width and height")
        shapes[key] = {"id": key, "name": name, "kind": kind, "points": clean_points}
        names.add(name.casefold())

    def binding(raw, label, allowed_extra):
        if not isinstance(raw, dict) or set(raw) - ({"shape", "point", "other_shape"} | allowed_extra):
            raise ValueError(f"Invalid {label} binding")
        key, point = raw.get("shape", ""), raw.get("point", "center")
        if key not in shapes:
            if require_complete or not allow_draft or key:
                raise ValueError(f"{label}: choose a named shape")
        if point not in {"center", "start", "end", "intersection"}:
            raise ValueError(f"{label}: choose a center, endpoint or intersection")
        if key in shapes and point != "center" and shapes[key]["kind"] != "line":
            raise ValueError(f"{label}: endpoints and intersections need a line")
        result = {"shape": key, "point": point}
        if point == "intersection":
            other = raw.get("other_shape", "")
            if other in shapes:
                if other == key or shapes[other]["kind"] != "line":
                    raise ValueError(f"{label}: intersection needs a different line")
            elif require_complete or not allow_draft or other:
                raise ValueError(f"{label}: choose the second line")
            result["other_shape"] = other
        return result

    raw_scale = definition.get("scale", {})
    if not isinstance(raw_scale, dict) or set(raw_scale) - {"shape", "known_length_um", "positive_axis", "perpendicular_sign"}:
        raise ValueError("Invalid scale definition")
    scale_shape = raw_scale.get("shape", "")
    if scale_shape in shapes:
        if shapes[scale_shape]["kind"] != "line":
            raise ValueError("Scale must use a line")
    elif require_complete or not allow_draft or scale_shape:
        raise ValueError("Choose the scale line")
    positive_axis, sign = raw_scale.get("positive_axis", "Z"), raw_scale.get("perpendicular_sign", 1)
    if positive_axis not in {"X", "Z"} or type(sign) is not int or sign not in {-1, 1}:
        raise ValueError("Choose the drawn positive X/Z axis and perpendicular direction")
    scale = {"shape": scale_shape, "known_length_um": _number(raw_scale.get("known_length_um"), "Known length", optional=allow_draft and not require_complete),
             "positive_axis": positive_axis, "perpendicular_sign": sign}
    raw_tower, raw_anchor = definition.get("tower", {}), definition.get("anchor", {})
    tower = binding(raw_tower, "Tower", {"tower"})
    tower_id = raw_tower.get("tower", "tower1")
    if tower_id not in {"tower1", "tower2"}:
        raise ValueError("Choose Tower 1 or Tower 2")
    tower["tower"] = tower_id
    anchor = binding(raw_anchor, "Background anchor", {"name"})
    anchor["name"] = _text(raw_anchor.get("name", "Background anchor"), "Anchor name", 60)
    def role_key(role):
        if role["point"] == "intersection":
            return ("intersection", tuple(sorted((role["shape"], role.get("other_shape", "")))))
        return (role["shape"], role["point"])
    if tower["shape"] and anchor["shape"] and role_key(tower) == role_key(anchor):
        raise ValueError("Choose a background reference point distinct from the tower point")
    buttons, button_ids = [], set()
    if not isinstance(definition.get("buttons"), list) or not 2 <= len(definition["buttons"]) <= 8:
        raise ValueError("Define 2 to 8 buttons, including Accept and Cancel actions")
    for raw in definition["buttons"]:
        if not isinstance(raw, dict) or set(raw) != {"id", "label", "action"}:
            raise ValueError("Each button needs id, label and action")
        key = _id(raw["id"], "Button ID")
        if key in button_ids or raw["action"] not in ACTIONS:
            raise ValueError("Buttons need unique IDs and a supported action")
        button_ids.add(key)
        buttons.append({"id": key, "label": _text(raw["label"], "Button label", 40), "action": raw["action"]})
    if not {"accept", "cancel"}.issubset({button["action"] for button in buttons}):
        raise ValueError("Keep an Accept action and a Cancel action")
    autofocus = definition.get("autofocus")
    if autofocus is not None:
        if not isinstance(autofocus, dict) or set(autofocus) != set(FOCUS_FIELDS):
            raise ValueError("Autofocus needs range, coarse step, fine step and speed")
        autofocus = {key: _number(autofocus[key], key.replace("_", " "), optional=allow_draft and not require_complete) for key in FOCUS_FIELDS}
        if all(autofocus[key] is not None for key in FOCUS_FIELDS):
            if (autofocus["coarse_step_um"] > autofocus["half_range_um"] or
                    autofocus["fine_step_um"] > autofocus["coarse_step_um"] / 2):
                raise ValueError("Autofocus needs coarse step <= half range and fine step <= half the coarse step")
    if (require_complete or not allow_draft) and any(button["action"] == "retake_autofocus" for button in buttons) and autofocus is None:
        raise ValueError("Configure autofocus before adding its retake action")
    clean = {"schema_version": 1, "image_size": reference_size, "shapes": list(shapes.values()), "scale": scale, "tower": tower,
             "anchor": anchor, "buttons": buttons, "autofocus": autofocus}
    if require_complete:
        resolve_point(clean, tower)
        resolve_point(clean, anchor)
    return clean


def resolve_point(definition, binding):
    """Resolve a named shape's point; intersection uses two infinite lines."""
    shapes = {shape["id"]: shape for shape in definition["shapes"]}
    shape = shapes[binding["shape"]]
    points, mode = shape["points"], binding["point"]
    if not points:
        raise ValueError(f"Draw {shape['name']}")
    if mode == "intersection":
        other = shapes[binding["other_shape"]]
        if shape["kind"] != "line" or other["kind"] != "line" or len(other["points"]) != 2:
            raise ValueError("Intersection needs two drawn lines")
        a, b = points
        c, d = other["points"]
        u, v = [b[i]-a[i] for i in (0, 1)], [d[i]-c[i] for i in (0, 1)]
        cross = u[0]*v[1]-u[1]*v[0]
        if abs(cross) <= 1e-12 * math.hypot(*u) * math.hypot(*v):
            raise ValueError("The selected lines are parallel; choose a defined intersection")
        t = ((c[0]-a[0])*v[1]-(c[1]-a[1])*v[0])/cross
        result = [a[i]+t*u[i] for i in (0, 1)]
    elif mode in {"start", "end"} and shape["kind"] == "line":
        result = list(points[0 if mode == "start" else 1])
    elif mode == "center":
        result = [sum(point[i] for point in points)/len(points) for i in (0, 1)]
    else:
        raise ValueError("Point selection does not match the shape")
    if not all(math.isfinite(value) for value in result):
        raise ValueError("Anchor point is not finite")
    return result


def measure_definition(definition, image_size):
    clean = validate_definition(definition, image_size, require_complete=True)
    shapes = {shape["id"]: shape for shape in clean["shapes"]}
    scale = clean["scale"]
    line = shapes[scale["shape"]]
    a, b = line["points"]
    delta = [b[i]-a[i] for i in (0, 1)]
    length = math.hypot(*delta)
    primary = [value/length for value in delta]
    other = [-primary[1]*scale["perpendicular_sign"], primary[0]*scale["perpendicular_sign"]]
    calibration = {"um_per_pixel": scale["known_length_um"]/length, "positive_axis": scale["positive_axis"],
        "perpendicular_sign": scale["perpendicular_sign"], "line": {"kind": "line", "points": deepcopy(line["points"])},
        "x_basis": primary if scale["positive_axis"] == "X" else other,
        "z_basis": primary if scale["positive_axis"] == "Z" else other}
    tower, anchor = resolve_point(clean, clean["tower"]), resolve_point(clean, clean["anchor"])
    difference = [tower[i]-anchor[i] for i in (0, 1)]
    return {"calibration": calibration, "tower": clean["tower"]["tower"], "tower_anchor_px": tower,
        "background_anchor_px": anchor, "relative_x_um": sum(difference[i]*calibration["x_basis"][i] for i in (0, 1))*calibration["um_per_pixel"],
        "relative_z_um": sum(difference[i]*calibration["z_basis"][i] for i in (0, 1))*calibration["um_per_pixel"],
        "anchor_name": clean["anchor"]["name"], "coordinate_convention": "top_xz_stage_translation_v1"}
