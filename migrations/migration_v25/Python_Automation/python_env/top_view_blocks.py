"""Portable top-view block programs over the production command/receipt API.

Only accepted image pixels and ordinary machine receipts enter calculations.
All execution state is JSON; the host owns command delivery and recovery.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
import keyword
import math
from pathlib import Path
import re

TYPES = {"capture", "vision_ui", "remember_anchor", "move_anchor", "scale", "feature", "offset", "move_to", "move_relative", "wait", "repeat"}
OUTPUTS = {"capture", "scale", "feature", "offset"}
FIELDS = {
    "capture": {"label"},
    "vision_ui": {"frame", "title", "definition"},
    "remember_anchor": {"review", "memory_name"},
    "move_anchor": {"memory_name", "tower", "x_um", "z_um", "speed_um_s", "max_distance_um"},
    "scale": {"frame", "known_length_um", "positive_axis", "perpendicular_sign"},
    "feature": {"frame", "role", "shape", "anchor"},
    "offset": {"scale", "source", "target", "dx_um", "dz_um"},
    "move_to": {"offset", "tower", "speed_um_s", "max_distance_um"},
    "move_relative": {"tower", "dx_um", "dz_um", "speed_um_s", "max_distance_um"},
    "wait": {"duration_ms"}, "repeat": {"count", "body"},
}
TOWER_AXES = {"tower1": ("Align_X1", "Align_Z1"), "tower2": ("Align_X2", "Align_Z2")}
# The installed YASE kernel constructs numeric receipt JSON using SetStrNum,
# Precision=9 (generate_standard_cleanroom_yase.concat_number). The adapter
# reproduces it with fixed decimal formatting. This is a wire representation,
# not a physical readback tolerance; distinct serialized values still differ.
RECEIPT_POSITION_DECIMALS = 9
ANCHOR_CONVENTION = "top_xz_stage_translation_v1"


def _anchor_validation(definition):
    # Package import while compiling in Develop; flat import in exported python_env.
    try:
        from .anchor_review import validate_definition
    except ImportError:
        from anchor_review import validate_definition
    clean = validate_definition(definition, require_complete=False)
    focus = clean.get("autofocus")
    if focus:
        # Same centered grid reservation as autofocus_operation.start_autofocus:
        # coarse endpoints, optional center, refined interval and verification.
        def count_grid(low, high, step):
            count = math.floor((high-low)/step + 1e-9)
            if count+2 > 64:
                raise ValueError("Autofocus scan exceeds the existing 64-sample operation budget")
            values = [low+i*step for i in range(count+1)]
            if not math.isclose(values[-1], high, abs_tol=1e-7, rel_tol=0):
                values.append(high)
            return values
        half, coarse, fine = focus["half_range_um"], focus["coarse_step_um"], focus["fine_step_um"]
        coarse_grid = count_grid(-half, half, coarse)
        if not any(math.isclose(v, 0, abs_tol=1e-7, rel_tol=0) for v in coarse_grid):
            coarse_grid.append(0)
        if len(coarse_grid)+len(count_grid(-coarse/2, coarse/2, fine))+1 > 64:
            raise ValueError("Autofocus scan exceeds the existing 64-sample operation budget")
    return clean


def number(value, name, *, positive=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{name}: enter a finite number")
    if positive and value <= 0:
        raise ValueError(f"{name}: enter a number greater than zero")
    return float(value)


def _text(value, name, limit=120):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"{name}: enter 1 to {limit} characters")
    return value.strip()


def _select(value, name, allowed):
    if value not in allowed:
        raise ValueError(f"{name}: choose one of {', '.join(map(str, allowed))}")
    return value


def validate_program(program):
    """Normalize authored data and reject broken, stale, or cross-frame chains."""
    if not isinstance(program, dict) or type(program.get("schema_version")) is not int or program["schema_version"] != 1:
        raise ValueError("Block program requires schema_version 1")
    if set(program) - {"schema_version", "name", "title", "description", "blocks"}:
        raise ValueError("Unknown block program fields")
    name = _text(program.get("name"), "Program name", 48)
    reserved = {"con", "prn", "aux", "nul", *[p+str(i) for p in ("com", "lpt") for i in range(1, 10)]}
    if not re.fullmatch(r"[a-z][a-z0-9_]{0,47}", name) or name in reserved or keyword.iskeyword(name):
        raise ValueError("Program name must start with a lowercase letter and contain letters, numbers or underscores")
    title = _text(program.get("title"), "Program title")
    ids = set()

    def clean_blocks(values, depth=0):
        if not isinstance(values, list) or not values or len(values) > 100 or depth > 3:
            raise ValueError("Use 1 to 100 blocks per chain and at most three nested repeats")
        cleaned = []
        for raw in values:
            if not isinstance(raw, dict) or set(raw) != {"id", "type", "params"}:
                raise ValueError("Each block needs exactly id, type, and params")
            key = raw["id"]
            if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,39}", key) or key in ids:
                raise ValueError("Block IDs must be unique letters, numbers or underscores, starting with a letter")
            ids.add(key)
            kind, p = raw["type"], deepcopy(raw["params"])
            if not isinstance(kind, str) or kind not in TYPES or not isinstance(p, dict):
                raise ValueError(f"{key}: unknown block type or invalid parameters")
            if set(p) != FIELDS[kind]:
                missing, extra = FIELDS[kind]-set(p), set(p)-FIELDS[kind]
                raise ValueError(f"{key}: parameters need {', '.join(sorted(missing)) or 'no missing fields'}; unknown: {', '.join(sorted(extra)) or 'none'}")
            for field in ("frame", "scale", "source", "target", "offset", "review"):
                if field in p and (not isinstance(p[field], str) or not p[field]):
                    raise ValueError(f"{key}: {field} must refer to an earlier block")
            for field in ("known_length_um", "speed_um_s", "max_distance_um"):
                if field in p:
                    p[field] = number(p[field], f"{key} {field}", positive=True)
            for field in ("dx_um", "dz_um", "x_um", "z_um"):
                if field in p:
                    p[field] = number(p[field], f"{key} {field}")
            if kind == "wait" and (type(p["duration_ms"]) is not int or not 0 <= p["duration_ms"] <= 3600000):
                raise ValueError(f"{key}: wait must be an integer between 0 and 3600000 milliseconds")
            if kind == "capture":
                p["label"] = _text(p["label"], f"{key} label", 64)
            if kind == "vision_ui":
                p["title"] = _text(p["title"], f"{key} title")
                p["definition"] = _anchor_validation(p["definition"])
            if "memory_name" in p and (not isinstance(p["memory_name"], str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]{0,95}", p["memory_name"])):
                raise ValueError(f"{key}: anchor memory name needs a letter followed by letters, digits, dots, underscores or hyphens")
            if kind == "scale":
                _select(p["positive_axis"], f"{key} positive axis", ("X", "Z"))
                if type(p["perpendicular_sign"]) is not int or p["perpendicular_sign"] not in (-1, 1):
                    raise ValueError(f"{key}: perpendicular sign must be +1 or -1")
            if kind == "feature":
                _select(p["role"], f"{key} role", ("tower1", "tower2", "target"))
                _select(p["shape"], f"{key} shape", ("point", "line", "rectangle"))
                _select(p["anchor"], f"{key} anchor", ("center", "start", "end") if p["shape"] == "line" else ("center",))
            if "tower" in p:
                _select(p["tower"], f"{key} tower", tuple(TOWER_AXES))
            if kind == "move_relative" and math.hypot(p["dx_um"], p["dz_um"]) > p["max_distance_um"]:
                raise ValueError(f"{key}: requested move exceeds its entered maximum distance")
            if kind == "repeat":
                if type(p["count"]) is not int or not 1 <= p["count"] <= 20:
                    raise ValueError(f"{key}: repeat count must be an integer from 1 to 20")
                p["body"] = clean_blocks(p["body"], depth+1)
            cleaned.append({"id": key, "type": kind, "params": p})
        return cleaned

    clean = {"schema_version": 1, "name": name, "title": title, "blocks": clean_blocks(program.get("blocks"))}
    if "description" in program:
        clean["description"] = str(program["description"])[:1000]
    flat = expand_blocks(clean["blocks"])
    outputs, saved_towers, generation = {}, {}, 0
    for b in flat:
        key, kind, p = b["id"], b["type"], b["params"]

        def ref(field, expected):
            value = p[field]
            if not isinstance(value, str) or value not in outputs or outputs[value]["type"] != expected:
                raise ValueError(f"{key}: {field} must refer to an earlier {expected} block")
            result = outputs[value]
            if result["generation"] != generation:
                raise ValueError(f"{key}: {field} is stale after motion; capture and mark a fresh frame")
            return result

        out = {"type": kind, "generation": generation, "params": p}
        if kind == "capture":
            out["frame"] = key
        elif kind in {"scale", "feature", "vision_ui"}:
            out["frame"] = ref("frame", "capture")["frame"]
        elif kind == "remember_anchor":
            reviewed = ref("review", "vision_ui")
            out["frame"] = reviewed["frame"]
            saved_towers[p["memory_name"]] = reviewed["params"]["definition"]["tower"]["tower"]
        elif kind == "offset":
            scale, source, target = ref("scale", "scale"), ref("source", "feature"), ref("target", "feature")
            if len({scale["frame"], source["frame"], target["frame"]}) != 1:
                raise ValueError(f"{key}: scale and both features must come from the same capture")
            if source["params"]["role"] not in TOWER_AXES or p["source"] == p["target"]:
                raise ValueError(f"{key}: source must be an explicitly marked tower and target a different feature")
            out.update(frame=scale["frame"], tower=source["params"]["role"])
        elif kind == "move_to":
            offset = ref("offset", "offset")
            if offset["tower"] != p["tower"]:
                raise ValueError(f"{key}: selected tower does not match the offset source feature")
        elif kind == "move_anchor" and p["memory_name"] in saved_towers and saved_towers[p["memory_name"]] != p["tower"]:
            raise ValueError(f"{key}: selected tower does not match the anchor saved earlier in this program")
        if kind in {"move_to", "move_relative", "move_anchor"}:
            generation += 1
        outputs[key] = out
    return clean


def expand_blocks(blocks):
    """Expand bounded loops; refs inside each iteration bind to that iteration."""
    flat, expanded_ids = [], set()

    def visit(values, inherited, prefix=""):
        refs = dict(inherited)
        for block in values:
            key, kind, p = block["id"], block["type"], deepcopy(block["params"])
            expanded = prefix+key
            if kind == "repeat":
                for n in range(p["count"]):
                    visit(p["body"], refs, expanded+f"_{n+1}_")
            else:
                if expanded in expanded_ids:
                    raise ValueError(f"Expanded block ID {expanded} collides with another block; rename it")
                expanded_ids.add(expanded)
                for field in ("frame", "scale", "source", "target", "offset", "review"):
                    if field in p:
                        # Keep unresolved IDs visibly unresolved; validator rejects them.
                        p[field] = refs.get(p[field], "missing:"+str(p[field]))
                flat.append({"id": expanded, "type": kind, "params": p})
                refs[key] = expanded
                if len(flat) > 500:
                    raise ValueError("Expanded program exceeds the 500-block execution budget")
    visit(blocks, {})
    return flat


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
    try:
        from .anchor_review import measure_definition
    except ImportError:
        from anchor_review import measure_definition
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


def _pose(result):
    from standard_cleanroom_kernel_config import ALL_10_STAGES, STAGE_RESULT_FIELDS
    return {axis: number(result[STAGE_RESULT_FIELDS[axis]], axis) for axis in ALL_10_STAGES}


def _snapshot():
    from program_api import command
    return command("snapshot_pose", profile="stage_list", stages="all_10")


def _capture(op, result, p, label):
    from program_api import command
    from camera_operations import archive_camera_image
    from PIL import Image
    phase = op.get("capture_phase", "start")
    def send(action, next_phase):
        op["capture_phase"] = next_phase
        return {"command": action}
    if phase == "start":
        return send(command("snapshot_settings"), "settings_before")
    if phase == "settings_before":
        op["settings"] = deepcopy(result)
        return send(_snapshot(), "pose_before")
    if phase == "pose_before":
        op["before"] = _pose(result)
        return send(command("capture_frame", capture_id=label[:64]), "image")
    if phase == "image":
        op["frame"] = archive_camera_image(result["image_path"], p.files("block_frames"),
            expected_sha256=result.get("sha256") or result.get("image_sha256"))
        with Image.open(op["frame"]["image_path"]) as im:
            op["frame"]["image_size"] = list(im.size)
        return send(_snapshot(), "pose_after")
    if phase == "pose_after":
        op["pose"] = _pose(result)
        if op["before"] != op["pose"]:
            raise ValueError("An axis or zoom changed during capture; capture again with stable readbacks")
        return send(command("snapshot_settings"), "settings_after")
    if phase == "settings_after":
        if op["settings"] != result:
            raise ValueError("Exposure or illumination changed during capture; capture again")
        op["frame"].update(pose=deepcopy(op["pose"]), settings=deepcopy(op["settings"]))
        op["capture_phase"] = "done"
    if op["capture_phase"] == "done":
        return {"result": deepcopy(op["frame"])}
    raise ValueError("Unknown frame capture phase")


def run_blocks(context, program, *, ui=None, anchor_ui=None):
    """One durable host turn. No dependency on simulator state or browser forms."""
    from program_api import Program, command
    from geometry_review import review_geometry
    p = Program(context)
    if context.entry_input:
        raise ValueError("This visual program takes its parameters from the saved blocks")
    clean = validate_program(program)
    fingerprint = hashlib.sha256(json.dumps(clean, sort_keys=True, allow_nan=False).encode()).hexdigest()
    state = p.memory.setdefault("block_program", {"fingerprint": fingerprint, "pc": 0,
        "outputs": {}, "generation": 0, "retakes": 0, "completed": []})
    if state["fingerprint"] != fingerprint:
        raise ValueError("Program changed during this run; start a new run")
    flat = expand_blocks(clean["blocks"])
    # Observe shared revisions before an operator opens a long-running review.
    # Program.publish uses these existing host revisions to prevent lost updates.
    for item in flat:
        if "memory_name" in item["params"]:
            p.shared(item["params"]["memory_name"])
    result = p.result
    review = ui or review_geometry

    def send(action):
        return p.send(action, "blocks", f"Block {state['pc']+1}/{len(flat)}: {flat[state['pc']]['id']}")

    def restart_frame(frame, reason):
        state["retakes"] += 1
        if state["retakes"] > 12:
            return p.cancel("Frame review reached its 12-retake budget. Start a new run.")
        index = frame["capture_index"]
        invalidated = {item["id"] for item in flat[index:]}
        for item in flat[index:]:
            state["outputs"].pop(item["id"], None)
        state["completed"] = [item for item in state["completed"] if item not in invalidated]
        state["completed_block_ids"] = list(state["completed"])
        state.update(pc=index, op={"capture_phase": "settings_before"}, notice=reason)
        return send(command("snapshot_settings"))

    while state["pc"] < len(flat):
        b = flat[state["pc"]]
        key, kind, args = b["id"], b["type"], b["params"]
        state["active_block_id"] = key
        state["completed_block_ids"] = list(state["completed"])
        op = state.setdefault("op", {})
        phase = op.get("phase", "start")
        outputs = state["outputs"]
        value = None

        def current(ref):
            data = outputs[ref]
            if data["generation"] != state["generation"]:
                raise ValueError("Measurement is stale after motion; capture and draw again")
            return data

        if kind == "capture":
            update = _capture(op, result, p, key)
            if update.get("command"):
                return send(update["command"])
            value = update["result"]
            value.update(frame_id=f"{key}_r{state['retakes']}", generation=state["generation"], capture_index=state["pc"], label=args["label"])
        elif kind in {"scale", "feature", "vision_ui"}:
            frame = (outputs[args["frame"]] if phase in {"autofocus", "focus_after_pose", "focus_after_settings"}
                     else current(args["frame"]))
            if hashlib.sha256(Path(frame["image_path"]).read_bytes()).hexdigest() != frame["image_sha256"]:
                raise ValueError("The retained review image changed")
            if phase == "start":
                op["phase"] = "before_pose"
                return send(_snapshot())
            if phase == "before_pose":
                op["live_pose"] = _pose(result)
                op["phase"] = "before_settings"
                return send(command("snapshot_settings"))
            if phase == "before_settings":
                if op["live_pose"] != frame["pose"] or result != frame["settings"]:
                    return restart_frame(frame, "Position, zoom or settings changed. Mark the fresh image again.")
                notice = state.get("notice", "")
                if kind == "vision_ui":
                    from anchor_review import review_anchor
                    definition = state.setdefault("review_definitions", {}).get(key, args["definition"])
                    op["answer"] = (anchor_ui or review_anchor)(frame["image_path"], definition,
                        work_dir=p.files("block_reviews"), title=args["title"],
                        request_id=f"b{state['pc']}_r{state['retakes']}", notice=notice)
                    if op["answer"].get("definition"):
                        state["review_definitions"][key] = deepcopy(op["answer"]["definition"])
                else:
                    shape = "line" if kind == "scale" else args["shape"]
                    title = (f"{key}: draw {args['known_length_um']:g} um from endpoint 1 toward +{args['positive_axis']}" if kind == "scale" else
                             f"{key}: mark {args['role']} ({args['anchor']} anchor)")
                    if kind == "scale":
                        other = "Z" if args["positive_axis"] == "X" else "X"
                        notice += f" Endpoint 1 to 2 is +{args['positive_axis']}; +{other} is the {'clockwise' if args['perpendicular_sign'] == 1 else 'counterclockwise'} perpendicular."
                    op["answer"] = review(frame["image_path"], work_dir=p.files("block_reviews"),
                        geometry=shape, title=title, request_id=f"b{state['pc']}_r{state['retakes']}", notice=notice)
                op["phase"] = "after_pose"
                return send(_snapshot())
            if phase == "after_pose":
                op["live_pose"] = _pose(result)
                op["phase"] = "after_settings"
                return send(command("snapshot_settings"))
            if phase == "after_settings":
                action = op["answer"]["action"]
                if action == "cancel":
                    return p.cancel(f"{key}: drawing cancelled")
                if action == "retake_autofocus" and kind == "vision_ui":
                    from autofocus_operation import start_autofocus
                    config = op["answer"]["definition"].get("autofocus")
                    if not config:
                        return p.cancel("Autofocus needs explicit range, step sizes and speed in this Manual vision block")
                    op["focus_start_pose"] = deepcopy(op["live_pose"])
                    op["focus_settings"] = deepcopy(result)
                    op["focus"] = start_autofocus(op["live_pose"]["Camera_Y"], **config,
                        archive_directory=p.files("block_focus", f"b{state['pc']}_r{state['retakes']}"))
                    op["phase"] = "autofocus"
                    state["generation"] += 1
                    phase, result = "autofocus", {}
                elif action == "retake" or op["live_pose"] != frame["pose"] or result != frame["settings"]:
                    return restart_frame(frame, "Fresh capture requested; accept the drawing on the new image again.")
                elif action != "accept":
                    raise ValueError("Unknown top-view review action")
                elif kind == "vision_ui":
                    from anchor_review import measure_definition
                    definition = op["answer"]["definition"]
                    measurement = measure_definition(definition, frame["image_size"])
                    value = {"definition": deepcopy(definition), "measurement": measurement,
                        "frame_id": frame["frame_id"], "image_sha256": frame["image_sha256"],
                        "generation": frame["generation"], "frame_ref": args["frame"]}
                else:
                    geometry = op["answer"]["geometry"]
                    if kind == "scale":
                        value = make_scale(geometry, args["known_length_um"], args["positive_axis"], args["perpendicular_sign"])
                    else:
                        value = {"role": args["role"], "geometry": deepcopy(geometry), "anchor": args["anchor"],
                                 "anchor_px": feature_anchor(geometry, args["anchor"]), "source": "operator_assigned"}
                    value.update(frame_id=frame["frame_id"], image_sha256=frame["image_sha256"],
                        generation=frame["generation"], frame_ref=args["frame"])
            if phase == "autofocus":
                from autofocus_operation import advance_autofocus
                update = advance_autofocus(op["focus"], result)
                if update.get("command"):
                    return send(update["command"])
                op["focus_result"] = deepcopy(update["result"])
                op["phase"] = "focus_after_pose"
                return send(_snapshot())
            if phase == "focus_after_pose":
                live = _pose(result)
                if any(live[a] != op["focus_start_pose"][a] for a in live if a != "Camera_Y"):
                    return p.cancel("Another axis or zoom changed during autofocus; review the actual machine before continuing")
                op["phase"] = "focus_after_settings"
                return send(command("snapshot_settings"))
            if phase == "focus_after_settings":
                if result != op["focus_settings"]:
                    return p.cancel("Illumination or exposure changed during autofocus; its measurement is no longer comparable")
                status = op["focus_result"]["status"]
                state.setdefault("autofocus_results", []).append(deepcopy(op["focus_result"]))
                return restart_frame(frame, f"Autofocus result: {status}. Accept the drawing on the fresh image.")
        elif kind == "remember_anchor":
            if phase == "start":
                reviewed = current(args["review"])
                frame = current(reviewed["frame_ref"])
                op["anchor"] = make_anchor(reviewed, frame, session_id=context.session_id)
                p.publish(args["memory_name"], op["anchor"])
                op["phase"] = "committed"
                return send(command("message", text=f"Saved anchor {args['memory_name']} for {op['anchor']['tower']}"))
            value = {"memory_name": args["memory_name"], "anchor": deepcopy(op["anchor"]),
                     "generation": state["generation"]}
        elif kind == "offset":
            value = calculate_offset(current(args["scale"]), current(args["source"]), current(args["target"]), args["dx_um"], args["dz_um"])
            value["frame_ref"] = outputs[args["scale"]]["frame_ref"]
        elif kind == "wait":
            if phase == "start":
                op["phase"] = "done"
                return send(command("delay", milliseconds=args["duration_ms"], reason=f"Block {key}"))
            value = {"duration_ms": args["duration_ms"]}
        elif kind in {"move_to", "move_relative", "move_anchor"}:
            if kind == "move_anchor" and phase != "start":
                observed_revision = context.shared_memory.get(args["memory_name"], {}).get("revision", 0)
                if observed_revision != op["anchor_revision"]:
                    return p.cancel(f"Saved anchor {args['memory_name']} changed during this move; start a fresh run")
            if phase == "start":
                if kind == "move_anchor":
                    try:
                        op["anchor"] = validate_anchor(p.shared(args["memory_name"]), args["tower"])
                    except ValueError as exc:
                        return p.cancel(str(exc))
                    op["anchor_revision"] = p.memory["_shared_reads"][args["memory_name"]]["revision"]
                else:
                    offset = current(args["offset"]) if kind == "move_to" else args
                    if kind == "move_to" and offset["tower"] != args["tower"]:
                        raise ValueError("Offset source tower does not match the selected moving tower")
                    op["delta"] = [offset["dx_um"], offset["dz_um"]]
                    if math.hypot(*op["delta"]) > args["max_distance_um"]:
                        return p.cancel(f"{key}: calculated move exceeds the entered maximum distance ({args['max_distance_um']:g} um)")
                op["phase"] = "plan_pose"
                return send(_snapshot())
            if phase == "plan_pose":
                op["pose"] = _pose(result)
                if kind == "move_anchor":
                    op["current_coordinates"] = anchor_coordinates(op["anchor"], op["pose"])
                    op["requested_coordinates"] = {"x_um": args["x_um"], "z_um": args["z_um"]}
                    op["delta"] = [args[a]-op["current_coordinates"][a] for a in ("x_um", "z_um")]
                    for n, coordinate in enumerate(("x", "z")):
                        # Re-requesting an already attained anchor coordinate is
                        # a no-op even when subtraction adds binary roundoff.
                        stage = TOWER_AXES[args["tower"]][n]
                        desired_stage = op["anchor"][f"zero_machine_{coordinate}_um"]+args[f"{coordinate}_um"]
                        if op["pose"][stage] in (desired_stage, float(f"{desired_stage:.{RECEIPT_POSITION_DECIMALS}f}")):
                            op["delta"][n] = 0.0
                    if math.hypot(*op["delta"]) > args["max_distance_um"]:
                        return p.cancel(f"{key}: move from the live anchor coordinate exceeds the entered maximum distance ({args['max_distance_um']:g} um)")
                op["phase"] = "plan_settings"
                return send(command("snapshot_settings"))
            if phase == "plan_settings":
                op["settings"] = deepcopy(result)
                if kind == "move_to":
                    frame = current(outputs[args["offset"]]["frame_ref"])
                    if op["pose"] != frame["pose"] or result != frame["settings"]:
                        return restart_frame(frame, "The machine changed before the move. Redraw on a fresh capture.")
                axes = TOWER_AXES[args["tower"]]
                op["targets"] = [op["pose"][axis]+op["delta"][i] for i, axis in enumerate(axes)]
                op["phase"] = "confirm"
                anchor_text = (f"Anchor {args['memory_name']}: current ({op['current_coordinates']['x_um']:.6g}, {op['current_coordinates']['z_um']:.6g}) → requested ({args['x_um']:.6g}, {args['z_um']:.6g}) um. " if kind == "move_anchor" else "")
                return send(command("choice", text=anchor_text+f"{key}: move {args['tower']} by X {op['delta'][0]:+.6g} um, Z {op['delta'][1]:+.6g} um at {args['speed_um_s']:g} um/s? Serial X then Z. Stage targets: X {op['targets'][0]:.6g}, Z {op['targets'][1]:.6g} um.", options=["Move", "Cancel"]))
            if phase == "confirm":
                if result.get("selected_index", result.get("choice")) != 1:
                    return p.cancel(f"{key}: move cancelled")
                op["phase"] = "confirm_pose"
                return send(_snapshot())
            if phase == "confirm_pose":
                if _pose(result) != op["pose"]:
                    return p.cancel(f"{key}: an axis or zoom changed while confirming. Start a fresh run.")
                op["phase"] = "confirm_settings"
                return send(command("snapshot_settings"))
            if phase == "confirm_settings":
                if result != op["settings"]:
                    return p.cancel(f"{key}: camera settings changed while confirming. Start a fresh run.")
                state["generation"] += 1
                op.update(axis_index=0, readbacks=[], phase="send_axis")
                phase = "send_axis"
            if phase == "send_axis":
                axes = TOWER_AXES[args["tower"]]
                while op["axis_index"] < 2 and op["delta"][op["axis_index"]] == 0:
                    op["axis_index"] += 1
                if op["axis_index"] < 2:
                    n = op["axis_index"]
                    axis = axes[n]
                    op["phase"] = "moved_axis"
                    return send(command("move_stage", stage=axis, mode="relative", delta_um=op["delta"][n],
                        start_position_um=op["pose"][axis], target_position_um=op["targets"][n],
                        velocity_um_s=args["speed_um_s"], wait_timeout_ms=0, intent=f"Visual program block {key}"))
                op["phase"] = "post_capture"
                phase, result = "post_capture", {}
            if phase == "moved_axis":
                op["phase"] = "readback"
                return send(_snapshot())
            if phase == "readback":
                live = _pose(result)
                axis = TOWER_AXES[args["tower"]][op["axis_index"]]
                raw_target = op["targets"][op["axis_index"]]
                expected_target = float(f"{raw_target:.{RECEIPT_POSITION_DECIMALS}f}")
                expected = {**op["pose"], axis: expected_target}
                op["readbacks"].append({"axis": axis, "requested_um": raw_target,
                    "requested_receipt_um": expected_target, "observed_um": live[axis]})
                # The emulator may return the exact arithmetic float before
                # YASE's decimal formatting. Accept either exact representation;
                # do not widen this into an epsilon/physical tolerance.
                differing_axes = [a for a in live if live[a] != expected[a]
                    and not (a == axis and live[a] == raw_target)]
                if differing_axes:
                    differences = "; ".join(f"{a}: requested {expected[a]:.12g}, observed {live[a]:.12g} um" for a in differing_axes)
                    return p.cancel(f"{key}: readback differs ({differences}). Remaining moves were cancelled; no unverified position tolerance is assumed.")
                op["pose"] = live
                op["axis_index"] += 1
                op["phase"] = "axis_settings"
                return send(command("snapshot_settings"))
            if phase == "axis_settings":
                if result != op["settings"]:
                    return p.cancel(f"{key}: camera settings changed during the move; remaining moves were cancelled")
                op["phase"] = "send_axis"
                # Commit the next-axis state through one fresh pose receipt.
                op["phase"] = "next_pose"
                return send(_snapshot())
            if phase == "next_pose":
                if _pose(result) != op["pose"]:
                    return p.cancel(f"{key}: another axis moved between serial commands")
                op["phase"] = "send_axis"
                # Dispatch using the same durable state; do not consume a move receipt twice.
                return run_blocks(context, program, ui=ui, anchor_ui=anchor_ui)
            if phase == "post_capture":
                update = _capture(op.setdefault("post", {}), result, p, key+"_after")
                if update.get("command"):
                    return send(update["command"])
                value = {"tower": args["tower"], "delta_um": op["delta"], "readbacks": op["readbacks"],
                         "after_frame": update["result"], "generation": state["generation"]}
                if kind == "move_anchor":
                    value.update(memory_name=args["memory_name"], anchor_sha256=op["anchor"]["sha256"],
                        anchor_revision=op["anchor_revision"], current_coordinates=op["current_coordinates"],
                        requested_coordinates=op["requested_coordinates"],
                        observed_coordinates=anchor_coordinates(op["anchor"], update["result"]["pose"]))
        if value is None:
            raise ValueError(f"{key}: unknown or incomplete execution phase {phase}")
        outputs[key] = value
        state["completed"].append(key)
        state["pc"] += 1
        state.pop("op", None)
        result = {}
    state["active_block_id"] = None
    state["completed_block_ids"] = list(state["completed"])
    return p.done(program=clean["name"], completed_blocks=state["completed"], outputs=state["outputs"])
