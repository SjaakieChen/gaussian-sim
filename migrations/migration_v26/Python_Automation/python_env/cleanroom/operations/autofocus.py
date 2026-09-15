"""Reusable, bounded autofocus operation over ordinary kernel commands.

The caller persists this JSON state with its program state, validates action
outcomes, and decides how to present uncertainty. This module has no GUI,
emulator imports, hardware access, known focus coordinate, or hidden motion.
Scores are meaningful only for a fixed scene, ROI, zoom and illumination.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import math
from pathlib import Path

from cleanroom.domain.focus_metrics import crop_roi, tenengrad
from cleanroom.services.vision.focus_io import read_grayscale_image
from standard_cleanroom_protocol import normalize_command


MAX_SAMPLES = 64  # An operation budget, never a hardware travel limit.
_PEAK_EPSILON = 1e-6  # Numerical equality policy, not a measured noise floor.
SCAN_READBACK_ALLOWANCE_UM = 0.4  # Two independent +/-0.2 um encoder readings.


def _number(value, name):
    if isinstance(value, bool):
        raise ValueError(f"{name} must be finite numeric data")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{name} must be finite numeric data")
    return number


def _grid(low, high, step):
    count = math.floor((high - low) / step + 1e-9)
    if count + 2 > MAX_SAMPLES:
        raise ValueError("Autofocus scan exceeds its sample budget")
    values = [low + index * step for index in range(count + 1)]
    if not math.isclose(values[-1], high, abs_tol=1e-7, rel_tol=0):
        values.append(high)
    return values


def start_autofocus(center_y_um, *, half_range_um=800, coarse_step_um=400,
                    fine_step_um=50, roi=None, speed_um_s=500, archive_directory=None):
    """Create an operation; this function neither reads images nor moves axes.

    ``roi`` is an optional fixed image box [x1,y1,x2,y2] in pixels. All scan
    distances and speeds are caller-selected recipe values. The operation does
    not know machine limits or extend the requested scan after an endpoint peak.
    """
    center = _number(center_y_um, "center_y_um")
    half = _number(half_range_um, "half_range_um")
    coarse = _number(coarse_step_um, "coarse_step_um")
    fine = _number(fine_step_um, "fine_step_um")
    speed = _number(speed_um_s, "speed_um_s")
    if half <= 0 or coarse <= 0 or fine <= 0 or speed <= 0 or coarse > half or fine > coarse / 2:
        raise ValueError("Autofocus requires positive range/speed and fine_step <= coarse_step/2 <= half_range/2")
    low, high = center - half, center + half
    if not math.isfinite(low) or not math.isfinite(high):
        raise ValueError("Autofocus scan bounds must be finite")
    targets = _grid(low, high, coarse)
    if not any(math.isclose(value, center, abs_tol=1e-7, rel_tol=0) for value in targets):
        targets = sorted([*targets, center])
    refined_count = len(_grid(-coarse / 2, coarse / 2, fine))
    if len(targets) + refined_count + 1 > MAX_SAMPLES:
        raise ValueError("Autofocus scan exceeds its sample budget")
    if roi is not None:
        if not isinstance(roi, (list, tuple)) or len(roi) != 4:
            raise ValueError("Autofocus ROI must be [x1,y1,x2,y2]")
        roi = [_number(value, "ROI coordinate") for value in roi]
        if min(roi) < 0 or roi[2] - roi[0] < 1 or roi[3] - roi[1] < 1:
            raise ValueError("Autofocus ROI must be a nonempty positive image box")
    state = {"operation": "autofocus", "schema_version": 1, "phase": "ready", "pass": "coarse",
            "center_y_um": center, "bounds_y_um": [low, high], "coarse_step_um": coarse,
            "fine_step_um": fine, "speed_um_s": speed, "roi": roi,
            "remaining_targets_um": targets, "samples": [], "result": None}
    if archive_directory is not None:
        state["archive_directory"] = str(Path(archive_directory).resolve())
    return state


def _command(kind, **payload):
    return normalize_command({"kind": kind, "payload": payload}).as_dict()


def _move(state, target, phase):
    state.update(phase=phase, target_y_um=target)
    return {"command": _command("move_stage", stage="Camera_Y", mode="absolute",
        target_position_um=target, velocity_um_s=state["speed_um_s"], wait_timeout_ms=0,
        intent="Bounded autofocus sample"), "result": None}


def _capture(state, phase, label):
    state["phase"] = phase
    return {"command": _command("capture_frame", capture_id=label), "result": None}


def _best(samples):
    return max(samples, key=lambda sample: sample["score"]) if samples else None


def _finish(state, status, reason=""):
    best = _best(state["samples"])
    state["phase"] = "done"
    state["result"] = {"status": status, "reason": reason,
        "best_y_um": best["observed_y_um"] if best else None,
        "score": best["score"] if best else None, "metric": "tenengrad",
        "samples": deepcopy(state["samples"]), "final_image": deepcopy(state.get("final_image")),
        "verified_y_um": state.get("verified_y_um"), "bounds_y_um": list(state["bounds_y_um"])}
    return {"command": None, "result": deepcopy(state["result"])}


def _peak(samples):
    ordered = sorted(samples, key=lambda sample: sample["observed_y_um"])
    if len(ordered) < 3:
        return None, "Too few measured focus positions"
    if any(math.isclose(a["observed_y_um"], b["observed_y_um"], abs_tol=1e-7, rel_tol=0)
           for a, b in zip(ordered, ordered[1:])):
        return None, "Distinct requested samples returned the same camera position"
    scores = [sample["score"] for sample in ordered]
    best_index = max(range(len(scores)), key=scores.__getitem__)
    epsilon = max(1e-9, max(scores) * _PEAK_EPSILON)
    if max(scores) - min(scores) <= epsilon or max(scores) <= 0:
        return None, "Focus scores are flat; no measured peak"
    if sum(abs(value - scores[best_index]) <= epsilon for value in scores) != 1:
        return None, "Several measured positions share the best focus score"
    if best_index in {0, len(scores) - 1}:
        return None, "Best measured focus lies at the scan endpoint"
    peaks = [index for index in range(1, len(scores) - 1)
             if scores[index] > scores[index - 1] + epsilon and scores[index] > scores[index + 1] + epsilon]
    if peaks != [best_index]:
        return None, "Multiple or ambiguous measured focus peaks"
    return ordered[best_index], ""


def _sample(state, result):
    raw_path = result.get("image_path") or result.get("image_ref")
    if not isinstance(raw_path, str) or not raw_path:
        raise ValueError("Capture did not return a readable image path")
    path = Path(raw_path)
    if state.get("archive_directory"):
        from cleanroom.operations.camera import archive_camera_image
        retained = archive_camera_image(path, state["archive_directory"],
                    expected_sha256=result.get("sha256") or result.get("image_sha256"))
        raw_path, digest = retained["image_path"], retained["image_sha256"]
        path = Path(raw_path)
    else:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if result.get("sha256") and result["sha256"] != digest:
            raise ValueError("Capture image changed before focus scoring")
    gray = read_grayscale_image(path)
    shape = [int(gray.shape[1]), int(gray.shape[0])]
    if state.get("image_size_px") and state["image_size_px"] != shape:
        raise ValueError("Image size changed during autofocus")
    state["image_size_px"] = shape
    if state["roi"] is not None:
        if state["roi"][2] > shape[0] or state["roi"][3] > shape[1]:
            raise ValueError("Autofocus ROI is outside the captured image")
        gray = crop_roi(gray, state["roi"])
    score = _number(tenengrad(gray), "focus score")
    return {"target_y_um": state["target_y_um"], "observed_y_um": state["observed_y_um"],
            "score": score, "image_path": raw_path, "image_sha256": digest,
            "image_size_px": shape, "roi": deepcopy(state["roi"]),
            "pass": state["pass"]}


def advance_autofocus(state, receipt_result=None):
    """Consume the preceding command's successful result and emit the next one.

    The caller must reject failed/indeterminate outer receipts before calling.
    A terminal operation is idempotent: repeated calls never emit more motion.
    Uncertainty ends scanning at the current pose and reports the best measured
    target; it does not move there without the caller's next decision.
    """
    if state.get("operation") != "autofocus" or state.get("schema_version") != 1:
        raise ValueError("Unsupported autofocus operation state")
    if state["phase"] == "done":
        return {"command": None, "result": deepcopy(state["result"])}
    phase = state["phase"]
    result = receipt_result or {}
    try:
        if phase in {"await_move", "await_final_move"}:
            observed = _number(result.get("position_um"), "Camera_Y move readback")
            low, high = state["bounds_y_um"]
            if observed < low - SCAN_READBACK_ALLOWANCE_UM - 1e-7 or observed > high + SCAN_READBACK_ALLOWANCE_UM + 1e-7:
                return _finish(state, "uncertain", "Camera_Y readback is outside the requested focus scan")
            state["observed_y_um"] = observed
            return _capture(state, "await_capture" if phase == "await_move" else "await_final_capture",
                            f"autofocus_{state['pass']}_{len(state['samples'])}" if phase == "await_move" else "autofocus_verify")
        if phase in {"await_capture", "await_final_capture"}:
            sample = _sample(state, result)
            if phase == "await_final_capture":
                best = state["selected_best"]
                others = [value["score"] for value in state["samples"] if value["observed_y_um"] != best["observed_y_um"]]
                if sample["score"] <= max(others, default=0):
                    state["final_image"] = sample
                    return _finish(state, "uncertain", "Fresh image no longer supports the measured focus peak")
                state["final_image"] = sample
                state["phase"] = "await_verification_pose"
                return {"command": _command("snapshot_pose", profile="single_stage", stage="Camera_Y"), "result": None}
            state["samples"].append(sample)
            state["phase"] = "ready"
        elif phase == "await_verification_pose":
            observed = _number(result.get("position_um"), "Camera_Y verification readback")
            state["verified_y_um"] = observed
            selected = state["selected_best"]["observed_y_um"]
            # Half a requested fine step is the operation's sampling-resolution
            # criterion, not a statement about a physical stage's tolerance.
            if abs(observed - selected) > state["fine_step_um"] / 2:
                return _finish(state, "uncertain", "Camera_Y changed beyond half a fine step during focus verification")
            return _finish(state, "focused")
        elif phase != "ready":
            raise ValueError(f"Unknown autofocus phase: {phase}")
        if state["remaining_targets_um"]:
            return _move(state, state["remaining_targets_um"].pop(0), "await_move")
        best, reason = _peak(state["samples"])
        if best is None:
            return _finish(state, "uncertain", reason)
        if state["pass"] == "coarse":
            half_step = state["coarse_step_um"] / 2
            low, high = state["bounds_y_um"]
            measured = [sample["target_y_um"] for sample in state["samples"]]
            # Keep the refinement grid on commanded sample positions. Encoder
            # shake must not insert a near-duplicate of the measured best point.
            targets = _grid(max(low, best["target_y_um"] - half_step),
                            min(high, best["target_y_um"] + half_step), state["fine_step_um"])
            state["remaining_targets_um"] = [value for value in targets
                if not any(math.isclose(value, previous, abs_tol=1e-7, rel_tol=0) for previous in measured)]
            state["pass"] = "fine"
            if state["remaining_targets_um"]:
                return _move(state, state["remaining_targets_um"].pop(0), "await_move")
        state["selected_best"] = deepcopy(best)
        return _move(state, best["target_y_um"], "await_final_move")
    except (OSError, TypeError, ValueError) as exc:
        return _finish(state, "uncertain", str(exc))
