"""Five-position centered/adaptive autofocus: TMPython entry point.

Called repeatedly by ``SUB_CleanroomAutofocus_Guarded.xseq`` inside one
continuous guarded run (see that file's generator,
``tools/generate_cleanroom_yase.py:autofocus_sequence()``). YASE owns all
motion (``MoveStage``) and image capture (``Grab``/``IMAQWriteFile``); this
module only computes the next move target, scores retaken images, tracks
where the sharpness peak is being bracketed to, and shows the operator two
   small dialogs (draw/adjust the yellow rectangle or true circle once; a peak-scan
   decision only when a window is genuinely uncertain).

Status: statically validated, not yet machine-run -- see the
``autofocus_prototype`` folder's README and this module's own docstring
notes below on what still needs confirming on the real rig (the ``Camera_Y``
sign convention for "toward focus").

Five commands, dispatched via ``CleanroomAutofocusStep.run()``'s
``command`` field (same one-class/multiple-commands shape as
``cleanroom_workflow.CleanroomWorkflowStep``):

* ``autofocus_start`` -- one-shot. Locks the reviewed yellow ROI from the
  just-grabbed frame and starts a fresh persisted ``PeakScanController`` session.
* ``autofocus_next_target`` -- read-only, no move, no UI. Loads the
  persisted state and returns the next absolute ``Camera_Y`` target for the
  in-progress batch.
* ``autofocus_record_step`` -- called right after YASE has moved and
  retaken. Scores the new frame, records it into the current window (no UI).
  Returns ``action: "continue_batch"`` while the window (5 points) is still
  filling, or ``action: "batch_ready"`` once it is full.
* ``autofocus_batch_review`` -- called once a window is full. Analyzes all
  5 points (see ``peak_scan.analyze_batch``), updates the adaptive scan state,
  and requests a move to the unique measured best point. A tied window has no
  safe automatic target and requests review without a move.
* ``autofocus_window_review`` -- verifies the best-point Camera_Y readback,
  then shows a review dialog only for a genuinely uncertain completed window.
  The operator may continue, accept the measured focus, or cancel so the
  calling capture is forced through a fresh retake.

The operator is prompted only when a complete five-sample window is genuinely
uncertain; individual moves and unique tallest multiple-peak refinements are automatic.
There is deliberately no travel or step-count safety cap: the per-batch
bound (exactly 5 samples with spacing capped at 500 um) is the safety
property, and the operator can always stop from the review UI.

Each ``TMPython_ExecuteScript`` call is a fresh Python interpreter -- there
is no in-process state across the loop's repeated calls. State is
therefore persisted to a small JSON file between calls, the same
atomic-tmp-file pattern ``cleanroom_workflow.py``'s
``load_memory``/``persist_memory`` already uses for its own run-scoped
state (see that module's docstring), just in a dedicated file rather than
the shared ``cleanroom_vision_memory.json``.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
from standard_cleanroom_run_storage import temporary_directory
import time
import traceback
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    from tmpython.statement import TMPythonStatementJ
except Exception:  # pragma: no cover - developer machines do not have TMPython

    class TMPythonStatementJ:  # type: ignore[no-redef]
        """Local fallback used by repository tests."""


ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from cleanroom_focus_metrics import (  # noqa: E402
    BoxShape,
    CircleShape,
    box_shape_from_dict,
    box_shape_to_dict,
    circle_shape_from_dict,
    circle_shape_to_dict,
    read_grayscale_image,
    score_image_box,
    score_image_circle,
)
from peak_scan import (  # noqa: E402
    BATCH_SIZE,
    MAX_STEP_UM,
    MIN_REFINEMENT_STEP_UM,
    BatchAnalysis,
    BatchPoint,
    PeakScanController,
)

JsonDict = dict[str, Any]

SCHEMA_VERSION = 6
PROCEDURE_TYPE = "autofocus"
IMAGE_RETENTION_POLICY = "metadata_for_every_sample_plus_initial_and_final_best_snapshots"
MAX_RETAINED_IMAGES = 2
ATOMIC_REPLACE_ATTEMPTS = 20
ATOMIC_REPLACE_RETRY_SECONDS = 0.05

# The axis this sequence sweeps. Confirmed against two independent pieces of
# repo evidence (cleanroom_workflow.py's axis-role comments; the
# FFTAutofocus.set preset literally named "Camera_Y_Focus_Highmag") but NOT
# yet confirmed against the real machine's sign convention -- see
# COMMON_MISTAKES.md items #23/#25 on this exact codebase's history of
# axis-sign mistakes. Verify empirically before trusting a real move.
FOCUS_STAGE = "Camera_Y"

INITIAL_STEP_UM = 400.0
READBACK_TOLERANCE_UM = 1.0

# Which of score_image_box()'s two metrics drives the peak/gradient
# decisions. Tenengrad (mean squared Sobel gradient magnitude) works on first
# derivatives rather than the Laplacian's second derivatives, so it is less
# sensitive to sensor noise -- which matters here because peak_scan's bracket
# test uses strict inequalities, so near focus (where scores flatten) noise is
# what decides whether a peak counts as "certain".
FOCUS_METRIC_NAME = "tenengrad"
DIALOG_MAX_PREVIEW_WIDTH = 620
DRAG_PREVIEW_COLOR = "#39ff14"
ROI_BOX_COLOR = "#39ff14"
MIN_DRAG_PX = 8
MIN_ZOOM = 1.0
MAX_ZOOM = 8.0
ZOOM_STEP_FACTOR = 1.25


# ---------------------------------------------------------------------------
# TMPython entry point
# ---------------------------------------------------------------------------


class CleanroomAutofocusStep(TMPythonStatementJ):
    """TMPython entry point for the five-position autofocus loop."""

    def run(self, params_in: JsonDict) -> JsonDict:
        try:
            return run_autofocus_step(params_in)
        except Exception as exc:  # pragma: no cover - machine fail-closed boundary
            result = {
                "schema_version": SCHEMA_VERSION,
                "ok": False,
                "action": "autofocus_failed",
                "status": f"CleanroomAutofocusStep failed: {exc}",
                "move_count": 0,
                "traceback": traceback.format_exc(),
            }
            try:
                write_json_atomic(result, params_in.get("output_path"))
            except Exception:
                pass
            return result


def run_autofocus_step(params_in: JsonDict) -> JsonDict:
    require_schema(params_in)
    command = str(params_in.get("command") or "").strip()
    if command == "autofocus_start":
        return autofocus_start(params_in)
    if command == "autofocus_next_target":
        return autofocus_next_target(params_in)
    if command == "autofocus_record_step":
        return autofocus_record_step(params_in)
    if command == "autofocus_batch_review":
        return autofocus_batch_review(params_in)
    if command == "autofocus_window_review":
        return autofocus_window_review(params_in)
    raise ValueError(
        f"unsupported command {command!r}; expected one of "
        "autofocus_start, autofocus_next_target, autofocus_record_step, "
        "autofocus_batch_review, autofocus_window_review"
    )


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------


def focus_score(
    gray: Any,
    shape: BoxShape | CircleShape,
) -> float:
    """The single focus metric every reading in a session is scored with.

    Both the baseline and every batch point must use the same metric or their
    scores are not comparable, which is the whole basis of the peak test --
    hence one helper rather than two call sites that can drift apart.
    """

    scored = (
        score_image_circle(gray, shape)
        if isinstance(shape, CircleShape)
        else score_image_box(gray, shape)
    )
    return getattr(scored, FOCUS_METRIC_NAME)


def focus_shape_from_dict(value: JsonDict) -> BoxShape | CircleShape:
    kind = str(as_dict(value).get("kind") or "")
    if kind == "circle":
        return circle_shape_from_dict(value)
    if kind == "rectangle":
        return box_shape_from_dict(value)
    raise ValueError("autofocus ROI kind must be rectangle or circle")


def focus_shape_to_dict(shape: BoxShape | CircleShape) -> JsonDict:
    if isinstance(shape, CircleShape):
        return circle_shape_to_dict(shape)
    return box_shape_to_dict(shape)


def validate_focus_shape_bounds(
    shape: BoxShape | CircleShape,
    image_shape: tuple[int, ...],
) -> None:
    height, width = int(image_shape[0]), int(image_shape[1])
    x1, y1, x2, y2 = shape.bbox
    if not all(math.isfinite(value) for value in (x1, y1, x2, y2)):
        raise ValueError("autofocus ROI coordinates must be finite")
    if x1 < 0.0 or y1 < 0.0 or x2 > width or y2 > height:
        raise ValueError(
            f"autofocus ROI must be fully inside the {width}x{height} image"
        )


def autofocus_start(params_in: JsonDict) -> JsonDict:
    """Lock the operator-selected ROI and create the first centered window."""

    image_path = required_text(params_in, "image_path")
    current_camera_y_um = finite_float(params_in.get("current_camera_y_um"), "current_camera_y_um")

    roi_in = as_dict(params_in.get("roi"))
    if not roi_in:
        roi_kind = str(params_in.get("roi_kind") or "").strip().lower()
        if roi_kind == "circle" and all(
            params_in.get(key) is not None
            for key in ("roi_center_x", "roi_center_y", "roi_radius")
        ):
            roi_in = {
                "kind": "circle",
                "center_x": params_in.get("roi_center_x"),
                "center_y": params_in.get("roi_center_y"),
                "radius": params_in.get("roi_radius"),
            }
        elif roi_kind in ("", "rectangle") and all(
            params_in.get(key) is not None
            for key in ("roi_x1", "roi_y1", "roi_x2", "roi_y2")
        ):
            roi_in = {
                "kind": "rectangle",
                "x1": params_in.get("roi_x1"),
                "y1": params_in.get("roi_y1"),
                "x2": params_in.get("roi_x2"),
                "y2": params_in.get("roi_y2"),
            }
    dialog: JsonDict = {}
    if not roi_in:
        dialog = open_autofocus_dialog(
            image_path,
            roi=None,
            score=None,
            verdict=None,
            peak_found=None,
        )
        if dialog.get("cancelled"):
            result = {
                "schema_version": SCHEMA_VERSION,
                "ok": True,
                "action": "cancelled",
                "status": "operator cancelled ROI selection; no autofocus session started",
                "move_count": 0,
                "camera_y_moved": False,
            }
            write_json_atomic(result, params_in.get("output_path"))
            return result
        roi_in = as_dict(dialog.get("roi"))
    gray = read_grayscale_image(image_path)
    shape = focus_shape_from_dict(roi_in)
    validate_focus_shape_bounds(shape, gray.shape)
    controller = PeakScanController(initial_step_um=INITIAL_STEP_UM, initial_direction=1)
    controller.start(z_um=current_camera_y_um)

    state = {
        "schema_version": SCHEMA_VERSION,
        "session_id": str(params_in.get("session_id") or uuid.uuid4().hex),
        "capture_id": str(params_in.get("capture_id") or "manual_autofocus"),
        "run_id": str(params_in.get("run_id") or ""),
        "run_evidence_dir": str(params_in.get("run_evidence_dir") or ""),
        "procedure_id": str(params_in.get("session_id") or ""),
        "procedure_type": PROCEDURE_TYPE,
        "status": "running",
        "started_at_utc": utc_now_text(),
        "roi": focus_shape_to_dict(shape),
        "controller": serialize_controller(controller),
        "camera_y_moved": False,
        "setup_image_path": image_path,
        "setup_image_sha256": sha256_file(Path(image_path)),
        "windows": [],
        "sample_evidence": [],
        "image_retention": {
            "policy": IMAGE_RETENTION_POLICY,
            "maximum_retained_images": MAX_RETAINED_IMAGES,
            "initial": None,
            "final": None,
            "current_window_index": None,
            "current_window_best_score": None,
        },
    }
    state["procedure_id"] = state["session_id"]
    state["evidence_dir"] = str(autofocus_evidence_root(params_in, state))
    (Path(state["evidence_dir"]) / "images").mkdir(parents=True, exist_ok=True)
    (Path(state["evidence_dir"]) / "tables").mkdir(parents=True, exist_ok=True)
    persist_autofocus_state(state, params_in)

    result = {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "loop",
        "status": (
            f"{str(roi_in.get('kind')).title()} ROI set at {FOCUS_STAGE}={current_camera_y_um:,.1f} um. "
            f"The first complete window is centered here with {BATCH_SIZE} commanded "
            f"move/captures at {INITIAL_STEP_UM:,.0f} um spacing; first target is "
            f"{current_camera_y_um - (BATCH_SIZE // 2) * INITIAL_STEP_UM:,.1f} um."
        ),
        "move_count": 0,
        "window_size": BATCH_SIZE,
        "step_um": INITIAL_STEP_UM,
        "first_target_camera_y_um": current_camera_y_um - (BATCH_SIZE // 2) * INITIAL_STEP_UM,
    }
    write_json_atomic(result, params_in.get("output_path"))
    return result


def autofocus_next_target(params_in: JsonDict) -> JsonDict:
    """Read-only, no UI: the next absolute target within the current batch."""

    state = load_autofocus_state(params_in)
    controller = deserialize_controller(as_dict(state.get("controller")))

    target_camera_y_um = controller.next_target_um()
    step_number = controller.batch_index + 1

    result = {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "move",
        "status": (
            f"window {controller.window_index + 1}, sample {step_number}/{BATCH_SIZE}: "
            f"move to {FOCUS_STAGE} {target_camera_y_um:,.1f} um "
            f"({controller.mode}, spacing {controller.step_um:,.1f} um)"
        ),
        "target_camera_y_um": target_camera_y_um,
        "window_index": controller.window_index,
        "sample_index": controller.batch_index,
        "scan_mode": controller.mode,
        "step_um": controller.step_um,
        "move_count": 1,
    }
    write_json_atomic(result, params_in.get("output_path"))
    return result


def autofocus_record_step(params_in: JsonDict) -> JsonDict:
    """No UI: score the freshly-retaken frame and record it into the batch."""

    image_path = required_text(params_in, "image_path")
    current_camera_y_um = finite_float(params_in.get("current_camera_y_um"), "current_camera_y_um")
    commanded_camera_y_um = finite_float(
        params_in.get("commanded_camera_y_um"), "commanded_camera_y_um"
    )

    state = load_autofocus_state(params_in)
    shape = focus_shape_from_dict(as_dict(state.get("roi")))
    controller = deserialize_controller(as_dict(state.get("controller")))

    expected = controller.next_target_um()
    if abs(commanded_camera_y_um - expected) > 1e-6:
        raise ValueError(
            f"commanded target {commanded_camera_y_um:.6f} does not match persisted "
            f"window target {expected:.6f}"
        )
    readback_error_um = current_camera_y_um - commanded_camera_y_um
    if abs(readback_error_um) > READBACK_TOLERANCE_UM:
        raise ValueError(
            f"Camera_Y readback {current_camera_y_um:.6f} differs from target "
            f"{commanded_camera_y_um:.6f} by {readback_error_um:+.6f} um; "
            f"tolerance is {READBACK_TOLERANCE_UM:.6f} um"
        )
    gray = read_grayscale_image(image_path)
    validate_focus_shape_bounds(shape, gray.shape)
    score = focus_score(gray, shape)
    window_index = controller.window_index
    sample_index = controller.batch_index
    recorded_at = utc_now_text()
    retained = archive_autofocus_frame(
        image_path,
        state,
        params_in,
        window_index=window_index,
        sample_index=sample_index,
        focus_score=score,
        recorded_at_utc=recorded_at,
    )
    batch_complete = controller.record_step(
        z_um=current_camera_y_um,
        score=score,
        position_tolerance_um=READBACK_TOLERANCE_UM,
    )
    state["camera_y_moved"] = True
    evidence = state.setdefault("sample_evidence", [])
    if not isinstance(evidence, list):
        raise ValueError("autofocus sample_evidence is malformed")
    evidence.append(
        {
            "window_index": window_index,
            "sample_index": sample_index,
            "scan_mode": controller.mode,
            "step_um": controller.step_um,
            "commanded_camera_y_um": commanded_camera_y_um,
            "readback_camera_y_um": current_camera_y_um,
            "readback_error_um": readback_error_um,
            "focus_score": score,
            "source_image_sha256": retained["source_image_sha256"],
            "image_path": None,
            "image_sha256": None,
            "retained_image_role": retained.get("retained_image_role"),
            "image_retention": "metadata_only"
            if retained.get("retained_image_role") is None
            else "retained_snapshot",
            "recorded_at_utc": recorded_at,
        }
    )

    state["controller"] = serialize_controller(controller)
    persist_autofocus_state(state, params_in)

    action = "batch_ready" if batch_complete else "continue_batch"
    result = {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": action,
        "status": (
            f"recorded point {controller.batch_index if not batch_complete else BATCH_SIZE}/{BATCH_SIZE} "
            f"(score {score:,.1f} at {FOCUS_STAGE}={current_camera_y_um:,.1f} um)"
        ),
        "focus_score": score,
        "window_index": window_index,
        "sample_index": sample_index,
        "commanded_camera_y_um": commanded_camera_y_um,
        "readback_camera_y_um": current_camera_y_um,
        "readback_error_um": readback_error_um,
        "move_count": 0,
    }
    write_json_atomic(result, params_in.get("output_path"))
    return result


def autofocus_batch_review(params_in: JsonDict) -> JsonDict:
    """Analyze a complete window and request the exact measured best move."""

    state = load_autofocus_state(params_in)
    controller = deserialize_controller(as_dict(state.get("controller")))

    analysis = controller.finish_batch()
    state["controller"] = serialize_controller(controller)
    state["pending_analysis"] = dataclasses.asdict(analysis)
    completed_evidence = [
        entry
        for entry in (state.get("sample_evidence") or [])
        if int(as_dict(entry).get("window_index") or 0) == controller.window_index - 1
    ]
    windows = state.setdefault("windows", [])
    if not isinstance(windows, list):
        raise ValueError("autofocus windows evidence is malformed")
    windows.append(
        {
            "window_index": controller.window_index - 1,
            "analysis": dataclasses.asdict(analysis),
            "samples": completed_evidence,
            "analyzed_at_utc": utc_now_text(),
        }
    )
    persist_autofocus_state(state, params_in)

    verdict = describe_batch_analysis(analysis, controller)
    # For uncertain noise with one unique valid maximum, leave Camera_Y at
    # that already-measured point before review. Ties have no safe automatic
    # choice and therefore review without another move.
    action = "move_to_best" if analysis.peak_z_um is not None else "review_without_move"
    result = {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": action,
        "status": verdict,
        "move_count": 0 if analysis.peak_z_um is None else 1,
        "target_camera_y_um": analysis.peak_z_um,
        "peak_state": analysis.peak_state,
        "window_index": controller.window_index - 1,
    }
    write_json_atomic(result, params_in.get("output_path"))
    return result


def autofocus_window_review(params_in: JsonDict) -> JsonDict:
    """Verify the best-point move and pause only for genuine uncertainty."""

    current_camera_y_um = finite_float(params_in.get("current_camera_y_um"), "current_camera_y_um")
    state = load_autofocus_state(params_in)
    controller = deserialize_controller(as_dict(state.get("controller")))
    analysis_data = as_dict(state.get("pending_analysis"))
    if not analysis_data:
        raise ValueError("no pending autofocus window analysis")
    analysis = BatchAnalysis(**analysis_data)
    if analysis.peak_z_um is not None:
        error = current_camera_y_um - analysis.peak_z_um
        if abs(error) > READBACK_TOLERANCE_UM:
            raise ValueError(
                f"best-point Camera_Y readback mismatch {error:+.6f} um; "
                f"tolerance is {READBACK_TOLERANCE_UM:.6f} um"
            )

    window = as_dict((state.get("windows") or [])[-1])
    samples = [as_dict(item) for item in (window.get("samples") or [])]
    best_image_path = required_text(params_in, "image_path")
    retained_final = as_dict(as_dict(state.get("image_retention")).get("final"))
    if retained_final.get("path"):
        best_image_path = str(retained_final["path"])
    verdict = describe_batch_analysis(analysis, controller)
    completed_window = controller.completed_windows[-1] if controller.completed_windows else {}
    scan_step_um = finite_float(
        (samples[0].get("step_um") if samples else None) or completed_window.get("step_um") or controller.step_um,
        "autofocus scan step",
    )
    needs_operator_decision = analysis.peak_state == "uncertain"
    if needs_operator_decision:
        dialog = open_autofocus_dialog(
            best_image_path,
            roi=as_dict(state.get("roi")),
            score=analysis.peak_score,
            verdict=verdict,
            peak_found=analysis.peak_found,
            samples=samples,
            peak_state=analysis.peak_state,
        )
        decision = str(dialog.get("decision") or "cancelled")
    elif analysis.peak_found and scan_step_um <= MIN_REFINEMENT_STEP_UM:
        dialog = {}
        decision = "focused"
    else:
        dialog = {}
        decision = "continue"
    state["last_operator_decision"] = {
        "decision": decision,
        "window_index": int(window.get("window_index") or 0),
        "decided_at_utc": utc_now_text(),
    }
    state.pop("pending_analysis", None)
    if dialog.get("cancelled") or decision == "cancelled":
        action = "cancelled_after_move" if state.get("camera_y_moved") else "cancelled"
        status = "operator cancelled autofocus; the calling capture must retake before review continues"
    elif decision == "focused" and analysis.peak_z_um is not None:
        action = "session_complete"
        status = (
            f"focus accepted at the tallest measured sample {analysis.peak_z_um:,.1f} um "
            f"with score {analysis.peak_score:,.1f} and {scan_step_um:g} um scan spacing"
        )
    elif decision == "continue" and analysis.peak_state != "uncertain":
        action = "continue"
        status = verdict
    else:
        action = "uncertain"
        status = analysis.uncertain_reason or "autofocus window is uncertain"
    state["last_action"] = action
    if action == "session_complete":
        state["status"] = "complete"
        state["completed_at_utc"] = utc_now_text()
        state["best_focus"] = {
            "camera_y_um": analysis.peak_z_um,
            "focus_score": analysis.peak_score,
            "scan_step_um": scan_step_um,
            "retained_image": retained_final or None,
        }
    elif action in {"cancelled", "cancelled_after_move"}:
        state["status"] = "cancelled"
        state["completed_at_utc"] = utc_now_text()
    persist_autofocus_state(state, params_in)
    result = {
        "schema_version": SCHEMA_VERSION,
        "ok": action not in {"uncertain"},
        "action": action,
        "status": status,
        "move_count": 0,
        "camera_y_moved": bool(state.get("camera_y_moved")),
        "selected_best_camera_y_um": analysis.peak_z_um,
        "peak_state": analysis.peak_state,
        "scan_step_um": scan_step_um,
    }
    write_json_atomic(result, params_in.get("output_path"))
    return result


def describe_batch_analysis(analysis: BatchAnalysis, controller: PeakScanController) -> str:
    if analysis.peak_state == "interior":
        return (
            f"Interior peak at {FOCUS_STAGE}={analysis.peak_z_um:,.1f} um "
            f"(score {analysis.peak_score:,.1f}). The next centered window uses "
            f"{controller.step_um:,.1f} um spacing."
        )
    if analysis.peak_state == "edge bracketed":
        return (
            f"Direction reversal brackets the focus peak at the shared edge "
            f"{analysis.peak_z_um:,.1f} um (score {analysis.peak_score:,.1f}). "
            f"The next centered window uses {analysis.next_step_um:,.1f} um spacing."
        )
    if analysis.peak_state == "multiple peaks":
        return (
            f"MULTIPLE PEAKS: tallest measured sample is {FOCUS_STAGE}={analysis.peak_z_um:,.1f} um "
            f"(score {analysis.peak_score:,.1f}). The next window automatically centers here at "
            f"{controller.step_um:g} um spacing."
        )
    if analysis.peak_state == "uncertain":
        return f"UNCERTAIN: {analysis.uncertain_reason}. No automatic next scan is authorized."
    axis_word = f"+{FOCUS_STAGE}" if analysis.direction_hint > 0 else f"-{FOCUS_STAGE}"
    return (
        f"Peak is {analysis.peak_state}; next directional scan starts from "
        f"{analysis.next_anchor_um:,.1f} um toward {axis_word} at "
        f"{analysis.next_step_um:,.1f} um spacing (maximum {MAX_STEP_UM:,.0f} um)."
    )


# ---------------------------------------------------------------------------
# State persistence (per-run file, atomic write -- same shape as
# cleanroom_workflow.py's load_memory/persist_memory)
# ---------------------------------------------------------------------------


def default_autofocus_state_path() -> Path:
    return Path.cwd() / "log" / "cleanroom_autofocus_state.json"


def autofocus_state_path(params_in: JsonDict) -> Path:
    return Path(str(params_in.get("state_path") or default_autofocus_state_path()))


def load_autofocus_state(params_in: JsonDict) -> JsonDict:
    path = autofocus_state_path(params_in)
    if not path.is_file():
        raise RuntimeError(
            f"no autofocus session state at {path}; run the autofocus_start command first"
        )
    state = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(state, dict):
        raise ValueError("autofocus state root must be a JSON object")
    version = exact_integer(state.get("schema_version"), "autofocus state schema_version")
    if version != SCHEMA_VERSION:
        raise ValueError(f"autofocus state schema_version {version} != {SCHEMA_VERSION}")
    if state.get("controller") is None or state.get("roi") is None:
        raise ValueError("autofocus state is missing roi/controller; run autofocus_start again")
    return state


def persist_autofocus_state(state: JsonDict, params_in: JsonDict) -> None:
    state["schema_version"] = SCHEMA_VERSION
    state["updated_at_utc"] = utc_now_text()
    path = Path(str(params_in.get("state_output_path") or params_in.get("state_path") or default_autofocus_state_path()))
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(state, indent=2, sort_keys=True), encoding="utf-8")
    replace_with_retry(tmp, path)

    evidence_dir = autofocus_evidence_root(params_in, state)
    state["evidence_dir"] = str(evidence_dir)
    tables_dir = evidence_dir / "tables"
    tables_dir.mkdir(parents=True, exist_ok=True)
    compliance = autofocus_storage_compliance(state)
    write_json_atomic(state, evidence_dir / "session.json")
    write_json_atomic(
        {"schema_version": SCHEMA_VERSION, "samples": list(state.get("sample_evidence") or [])},
        tables_dir / "samples.json",
    )
    write_json_atomic(
        {"schema_version": SCHEMA_VERSION, "windows": list(state.get("windows") or [])},
        tables_dir / "windows.json",
    )
    write_json_atomic(compliance, evidence_dir / "storage_compliance.json")
    manifest = autofocus_procedure_manifest(state, compliance)
    write_json_atomic(manifest, evidence_dir / "manifest.json")
    if state.get("run_id"):
        update_autofocus_run_manifest(state, manifest)


def serialize_controller(controller: PeakScanController) -> JsonDict:
    return {
        "step_um": controller.step_um,
        "direction": controller.direction,
        "center_um": controller.center_um,
        "anchor_um": controller.anchor_um,
        "mode": controller.mode,
        "last_peak_um": controller.last_peak_um,
        "batch": [dataclasses.asdict(point) for point in controller.batch],
        "history": [dataclasses.asdict(point) for point in controller.history],
        "completed_windows": [
            {
                **{key: value for key, value in window.items() if key != "analysis"},
                "analysis": dataclasses.asdict(window["analysis"]),
            }
            for window in controller.completed_windows
        ],
        "last_analysis": (
            dataclasses.asdict(controller.last_analysis)
            if controller.last_analysis is not None
            else None
        ),
    }


def deserialize_controller(data: JsonDict) -> PeakScanController:
    center_um = finite_float(data.get("center_um"), "controller.center_um")
    controller = PeakScanController(
        initial_step_um=finite_float(data.get("step_um"), "controller.step_um"),
        initial_direction=int(data.get("direction") or 1),
    )
    controller.center_um = center_um
    controller.anchor_um = finite_float(data.get("anchor_um", center_um), "controller.anchor_um")
    controller.mode = str(data.get("mode") or "centered")
    if controller.mode not in {"centered", "directional"}:
        raise ValueError("controller.mode must be centered or directional")
    controller.last_peak_um = (
        finite_float(data.get("last_peak_um"), "controller.last_peak_um")
        if data.get("last_peak_um") is not None
        else None
    )
    controller.batch = [validated_batch_point(entry, "controller.batch") for entry in (data.get("batch") or [])]
    controller.history = [validated_batch_point(entry, "controller.history") for entry in (data.get("history") or [])]
    controller.completed_windows = []
    for raw_window in data.get("completed_windows") or []:
        window = as_dict(raw_window)
        analysis = BatchAnalysis(**as_dict(window.get("analysis")))
        controller.completed_windows.append({**window, "analysis": analysis})
    last_analysis = as_dict(data.get("last_analysis"))
    controller.last_analysis = BatchAnalysis(**last_analysis) if last_analysis else None
    return controller


def validated_batch_point(raw: Any, label: str) -> BatchPoint:
    entry = as_dict(raw)
    return BatchPoint(
        z_um=finite_float(entry.get("z_um"), f"{label}.z_um"),
        score=finite_float(entry.get("score"), f"{label}.score"),
    )


def autofocus_evidence_root(params_in: JsonDict, state: JsonDict) -> Path:
    persisted = str(state.get("evidence_dir") or "").strip()
    if persisted:
        return Path(persisted)
    run_id = str(state.get("run_id") or params_in.get("run_id") or "").strip()
    run_evidence_dir = str(
        state.get("run_evidence_dir") or params_in.get("run_evidence_dir") or ""
    ).strip()
    if run_id or run_evidence_dir:
        if not run_id or not run_evidence_dir:
            raise ValueError("run_id and run_evidence_dir must be supplied together")
        run_root = Path(run_evidence_dir)
        if run_root.name != run_id:
            raise ValueError("run_evidence_dir does not match run_id")
        return run_root / "procedures" / PROCEDURE_TYPE / str(
            state.get("session_id") or "unknown_session"
        )
    raw = params_in.get("evidence_root_dir")
    if raw:
        root = Path(str(raw))
    else:
        raise ValueError(
            "autofocus evidence requires an active run (run_id plus run_evidence_dir) "
            "or an explicit evidence_root_dir"
        )
    return root / str(state.get("session_id") or "unknown_session")


def archive_autofocus_frame(
    image_path: str,
    state: JsonDict,
    params_in: JsonDict,
    *,
    window_index: int,
    sample_index: int,
    focus_score: float,
    recorded_at_utc: str,
) -> JsonDict:
    source = Path(image_path)
    if not source.is_file():
        raise FileNotFoundError(f"autofocus frame is missing: {source}")
    source_hash = sha256_file(source)
    evidence_dir = autofocus_evidence_root(params_in, state)
    images_dir = evidence_dir / "images"
    images_dir.mkdir(parents=True, exist_ok=True)
    retention = state.setdefault("image_retention", {})
    if not isinstance(retention, dict):
        raise ValueError("autofocus image_retention is malformed")
    retention["policy"] = IMAGE_RETENTION_POLICY
    retention["maximum_retained_images"] = MAX_RETAINED_IMAGES

    retained_roles: list[str] = []
    if not as_dict(retention.get("initial")):
        initial = images_dir / f"initial{source.suffix.lower() or '.bmp'}"
        copy_verified_image(source, initial, source_hash)
        retention["initial"] = retained_image_record(
            initial,
            source_hash,
            window_index=window_index,
            sample_index=sample_index,
            focus_score=focus_score,
            recorded_at_utc=recorded_at_utc,
        )
        retained_roles.append("initial")

    previous_window = retention.get("current_window_index")
    previous_best = retention.get("current_window_best_score")
    new_window = previous_window is None or int(previous_window) != int(window_index)
    is_window_best = new_window or previous_best is None or focus_score > float(previous_best)
    if is_window_best:
        final = images_dir / f"final{source.suffix.lower() or '.bmp'}"
        copy_verified_image(source, final, source_hash)
        retention["final"] = retained_image_record(
            final,
            source_hash,
            window_index=window_index,
            sample_index=sample_index,
            focus_score=focus_score,
            recorded_at_utc=recorded_at_utc,
        )
        retention["current_window_index"] = window_index
        retention["current_window_best_score"] = focus_score
        retained_roles.append("final")
    assert_autofocus_image_retention(state)
    return {
        "source_image_sha256": source_hash,
        "retained_image_role": "_and_".join(retained_roles) if retained_roles else None,
    }


def copy_verified_image(source: Path, destination: Path, source_hash: str) -> None:
    temporary = destination.with_suffix(destination.suffix + ".tmp")
    shutil.copyfile(source, temporary)
    replace_with_retry(temporary, destination)
    if sha256_file(destination) != source_hash:
        raise IOError("autofocus retained image hash mismatch")


def retained_image_record(
    path: Path,
    sha256: str,
    *,
    window_index: int,
    sample_index: int,
    focus_score: float,
    recorded_at_utc: str,
) -> JsonDict:
    return {
        "path": str(path),
        "sha256": sha256,
        "size_bytes": path.stat().st_size,
        "window_index": window_index,
        "sample_index": sample_index,
        "focus_score": focus_score,
        "recorded_at_utc": recorded_at_utc,
    }


def autofocus_image_files(state: JsonDict) -> list[Path]:
    images_dir = Path(str(state["evidence_dir"])) / "images"
    if not images_dir.is_dir():
        return []
    return [path for path in images_dir.iterdir() if path.is_file() and path.suffix.lower() in {".bmp", ".png", ".jpg", ".jpeg", ".tif", ".tiff"}]


def assert_autofocus_image_retention(state: JsonDict) -> None:
    files = autofocus_image_files(state)
    if len(files) > MAX_RETAINED_IMAGES:
        raise RuntimeError(
            f"autofocus storage policy violation: {len(files)} retained images; "
            f"maximum is {MAX_RETAINED_IMAGES}"
        )


def autofocus_storage_compliance(state: JsonDict) -> JsonDict:
    files = autofocus_image_files(state)
    compliant = len(files) <= MAX_RETAINED_IMAGES
    if not compliant:
        raise RuntimeError(
            f"autofocus storage policy violation: {len(files)} retained images; "
            f"maximum is {MAX_RETAINED_IMAGES}"
        )
    return {
        "schema_version": SCHEMA_VERSION,
        "record_type": "cleanroom_autofocus_storage_compliance",
        "procedure_id": state.get("procedure_id"),
        "policy": IMAGE_RETENTION_POLICY,
        "maximum_retained_images": MAX_RETAINED_IMAGES,
        "retained_image_count": len(files),
        "retained_images": [str(path) for path in sorted(files)],
        "all_sample_measurements_stored_as_metadata": True,
        "compliant": True,
        "checked_at_utc": utc_now_text(),
    }


def autofocus_procedure_manifest(state: JsonDict, compliance: JsonDict) -> JsonDict:
    evidence_dir = Path(str(state["evidence_dir"]))
    return {
        "schema_version": SCHEMA_VERSION,
        "record_type": "cleanroom_autofocus_manifest",
        "run_id": state.get("run_id"),
        "procedure_type": PROCEDURE_TYPE,
        "procedure_id": state.get("procedure_id"),
        "status": state.get("status"),
        "started_at_utc": state.get("started_at_utc"),
        "completed_at_utc": state.get("completed_at_utc"),
        "capture_id": state.get("capture_id"),
        "sample_count": len(list(state.get("sample_evidence") or [])),
        "window_count": len(list(state.get("windows") or [])),
        "best_focus": state.get("best_focus"),
        "image_retention": state.get("image_retention"),
        "storage_compliance": compliance,
        "folder": str(evidence_dir),
        "files": {
            "session": str(evidence_dir / "session.json"),
            "samples": str(evidence_dir / "tables" / "samples.json"),
            "windows": str(evidence_dir / "tables" / "windows.json"),
            "storage_compliance": str(evidence_dir / "storage_compliance.json"),
            "images": str(evidence_dir / "images"),
        },
    }


def update_autofocus_run_manifest(state: JsonDict, procedure_manifest: JsonDict) -> None:
    run_id = required_text(state, "run_id")
    run_root = Path(required_text(state, "run_evidence_dir"))
    if run_root.name != run_id:
        raise ValueError("run_evidence_dir does not match run_id")
    evidence_dir = Path(required_text(state, "evidence_dir"))
    expected_parent = run_root / "procedures" / PROCEDURE_TYPE
    if evidence_dir.parent != expected_parent or evidence_dir.name != str(state.get("procedure_id")):
        raise ValueError("autofocus evidence folder is outside its run procedure tree")
    path = run_root / "manifest.json"
    if path.is_file():
        manifest = as_dict(json.loads(path.read_text(encoding="utf-8")))
    else:
        manifest = {
            "schema_version": 3,
            "record_type": "cleanroom_run_evidence_manifest",
            "run_id": run_id,
            "captures": [],
            "latest_by_capture": {},
        }
    if str(manifest.get("run_id") or "") != run_id:
        raise ValueError("run evidence manifest has the wrong run_id")
    entry = {
        "schema_version": SCHEMA_VERSION,
        "record_type": "cleanroom_run_procedure_entry",
        "run_id": run_id,
        "procedure_type": PROCEDURE_TYPE,
        "procedure_id": state.get("procedure_id"),
        "status": state.get("status"),
        "started_at_utc": state.get("started_at_utc"),
        "completed_at_utc": state.get("completed_at_utc"),
        "folder": state.get("evidence_dir"),
        "session_path": str(evidence_dir / "session.json"),
        "manifest_path": str(evidence_dir / "manifest.json"),
        "sample_count": procedure_manifest["sample_count"],
        "window_count": procedure_manifest["window_count"],
        "retained_image_count": as_dict(procedure_manifest.get("storage_compliance")).get(
            "retained_image_count"
        ),
    }
    procedures = manifest.get("procedures")
    if not isinstance(procedures, list):
        procedures = []
    for index, value in enumerate(procedures):
        if str(as_dict(value).get("procedure_id") or "") == str(entry["procedure_id"]):
            procedures[index] = entry
            break
    else:
        procedures.append(entry)
    manifest["procedures"] = procedures
    latest = manifest.setdefault("latest_by_procedure_type", {})
    if not isinstance(latest, dict):
        latest = {}
        manifest["latest_by_procedure_type"] = latest
    latest[PROCEDURE_TYPE] = entry
    manifest["updated_at_utc"] = utc_now_text()
    write_json_atomic(manifest, path)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


# ---------------------------------------------------------------------------
# Operator dialog (subprocess, per COMMON_MISTAKES.md #17 / MACHINE_CONFIGURATION.md)
# ---------------------------------------------------------------------------


def open_autofocus_dialog(
    image_path: str,
    *,
    roi: JsonDict | None,
    score: float | None,
    verdict: str | None,
    peak_found: bool | None,
    samples: list[JsonDict] | None = None,
    peak_state: str | None = None,
) -> JsonDict:
    runner = Path(__file__).with_name("_cleanroom_autofocus_subprocess_runner.py")
    if not runner.is_file():
        raise FileNotFoundError(f"autofocus dialog runner is missing: {runner}")
    payload = {
        "image_path": image_path,
        "roi": roi,
        "score": score,
        "verdict": verdict,
        "peak_found": peak_found,
        "samples": samples or [],
        "peak_state": peak_state,
    }
    with temporary_directory(prefix="cleanroom_autofocus_") as temporary:
        args_path = Path(temporary) / "args.json"
        result_path = Path(temporary) / "result.json"
        args_path.write_text(json.dumps(payload), encoding="utf-8")
        process = subprocess.run(
            [sys.executable, str(runner), str(args_path), str(result_path)],
            cwd=str(Path(__file__).resolve().parent),
            capture_output=True,
            text=True,
        )
        if not result_path.is_file():
            raise RuntimeError(
                "autofocus dialog subprocess produced no result "
                f"(exit code {process.returncode}); stderr: {process.stderr[-4000:]}"
            )
        response = json.loads(result_path.read_text(encoding="utf-8"))
    if not response.get("ok"):
        raise RuntimeError(
            f"autofocus dialog subprocess failed: {response.get('error')}\n"
            f"{response.get('traceback', '')}"
        )
    return as_dict(response.get("result"))


def run_autofocus_dialog_ui(
    image_path: str,
    *,
    roi: JsonDict | None,
    score: float | None,
    verdict: str | None,
    peak_found: bool | None = None,
    samples: list[JsonDict] | None = None,
    peak_state: str | None = None,
    parent: Any = None,
) -> JsonDict:
    """The actual Tk dialog. Draw mode if ``roi`` is None, else batch-review mode.

    Both modes support mouse-wheel zoom (centered on the cursor) and
    right-click-drag panning, so the operator can zoom in on the intended
    feature before drawing/reviewing the ROI rather than being stuck at the
    fit-to-window preview size. Left-click-drag draws the opposite corners of
    the rectangular scoring box in draw mode.

    No Pillow dependency (not in python_env/requirements.txt) -- builds the
    Tk image directly from the grayscale array via a raw PGM header, the
    same dependency-free trick proven in ``autofocus lab/autofocus_lab.py``.
    """

    import tkinter as tk
    from tkinter import ttk

    import cv2
    import numpy as np

    # root must exist before any tk.PhotoImage/widget is created -- PhotoImage
    # attaches to the default root, and there is no implicit one in a fresh
    # subprocess (unlike an interactive session where an earlier Tk() may
    # already be lying around). Creating it out of order raises "Too early to
    # create image: no default root window" the first time this runs in a
    # clean process, which is every real invocation from the subprocess
    # runner.
    root = tk.Toplevel(parent) if parent is not None else tk.Tk()
    if parent is not None:
        root.transient(parent)
        root.grab_set()
    # ``verdict is None`` is the standalone setup UI. Embedded capture
    # autofocus supplies its already-reviewed tagged ROI without reopening
    # this setup dialog.
    draw_mode = verdict is None
    root.title("Cleanroom Autofocus" + (" - draw ROI" if draw_mode else " - batch review"))
    # This dialog is launched from a background TMPython subprocess (see
    # COMMON_MISTAKES.md #17) with no guarantee it opens on top of whatever
    # the operator is currently looking at -- force it to the front once so
    # a waiting operator actually sees it appear.
    root.lift()
    root.attributes("-topmost", True)
    root.after(200, lambda: root.attributes("-topmost", False))
    root.focus_force()
    result: JsonDict = {"cancelled": True}

    gray = cv2.imread(image_path, cv2.IMREAD_GRAYSCALE)
    if gray is None:
        raise ValueError(f"could not read image: {image_path}")
    img_h, img_w = gray.shape
    base_scale = min(1.0, DIALOG_MAX_PREVIEW_WIDTH / img_w)
    disp_w = max(1, int(img_w * base_scale))
    disp_h = max(1, int(img_h * base_scale))

    outer = ttk.Frame(root, padding=8)
    outer.pack(fill="both", expand=True)

    canvas = tk.Canvas(outer, width=disp_w, height=disp_h, background="black")
    canvas.grid(row=0, column=0, rowspan=8, padx=(0, 10))

    panel = ttk.Frame(outer)
    panel.grid(row=0, column=1, sticky="nw")

    # --- Zoom/pan view state -------------------------------------------------
    view = {"zoom": MIN_ZOOM, "center_x": img_w / 2.0, "center_y": img_h / 2.0}
    photo_holder: dict[str, Any] = {}
    current_shape: dict[str, dict | None] = {"value": None}

    def effective_scale() -> float:
        return base_scale * view["zoom"]

    def half_extent() -> tuple[float, float]:
        scale = effective_scale()
        return (disp_w / 2.0) / scale, (disp_h / 2.0) / scale

    def canvas_to_image(cx: float, cy: float) -> tuple[float, float]:
        scale = effective_scale()
        half_w, half_h = half_extent()
        origin_x, origin_y = view["center_x"] - half_w, view["center_y"] - half_h
        return origin_x + cx / scale, origin_y + cy / scale

    def image_to_canvas(ix: float, iy: float) -> tuple[float, float]:
        scale = effective_scale()
        half_w, half_h = half_extent()
        origin_x, origin_y = view["center_x"] - half_w, view["center_y"] - half_h
        return (ix - origin_x) * scale, (iy - origin_y) * scale

    def clamp_view_center() -> None:
        half_w, half_h = half_extent()
        view["center_x"] = img_w / 2.0 if img_w <= 2 * half_w else min(max(view["center_x"], half_w), img_w - half_w)
        view["center_y"] = img_h / 2.0 if img_h <= 2 * half_h else min(max(view["center_y"], half_h), img_h - half_h)

    def draw_focus_shape(value: JsonDict) -> None:
        shape = focus_shape_from_dict(value)
        x1, y1, x2, y2 = shape.bbox
        cx1, cy1 = image_to_canvas(x1, y1)
        cx2, cy2 = image_to_canvas(x2, y2)
        creator = canvas.create_oval if isinstance(shape, CircleShape) else canvas.create_rectangle
        creator(cx1, cy1, cx2, cy2, outline=ROI_BOX_COLOR, width=2)

    def render() -> None:
        clamp_view_center()
        scale = effective_scale()
        half_w, half_h = half_extent()
        x1, y1 = view["center_x"] - half_w, view["center_y"] - half_h
        x2, y2 = view["center_x"] + half_w, view["center_y"] + half_h
        ix1 = int(round(max(0, min(x1, img_w))))
        iy1 = int(round(max(0, min(y1, img_h))))
        ix2 = int(round(max(0, min(x2, img_w))))
        iy2 = int(round(max(0, min(y2, img_h))))
        if ix2 <= ix1:
            ix2 = min(img_w, ix1 + 1)
        if iy2 <= iy1:
            iy2 = min(img_h, iy1 + 1)
        crop = np.clip(np.rint(gray[iy1:iy2, ix1:ix2]), 0, 255).astype(np.uint8)
        interp = cv2.INTER_AREA if scale <= 1.0 else cv2.INTER_NEAREST
        resized = cv2.resize(crop, (disp_w, disp_h), interpolation=interp)
        header = f"P5\n{disp_w} {disp_h}\n255\n".encode("ascii")
        photo_holder["photo"] = tk.PhotoImage(master=root, data=header + resized.tobytes())
        canvas.delete("all")
        canvas.create_image(0, 0, image=photo_holder["photo"], anchor="nw")
        if current_shape["value"] is not None:
            draw_focus_shape(as_dict(current_shape["value"]))

    def on_mousewheel(event: Any) -> None:
        old_zoom = view["zoom"]
        factor = ZOOM_STEP_FACTOR if event.delta > 0 else (1.0 / ZOOM_STEP_FACTOR)
        new_zoom = min(MAX_ZOOM, max(MIN_ZOOM, old_zoom * factor))
        if new_zoom == old_zoom:
            return
        img_x, img_y = canvas_to_image(event.x, event.y)
        view["zoom"] = new_zoom
        scale = effective_scale()
        view["center_x"] = img_x - (event.x - disp_w / 2.0) / scale
        view["center_y"] = img_y - (event.y - disp_h / 2.0) / scale
        render()

    pan_start: dict[str, float] = {}

    def on_pan_press(event: Any) -> None:
        pan_start["x"], pan_start["y"] = event.x, event.y
        pan_start["center_x"], pan_start["center_y"] = view["center_x"], view["center_y"]

    def on_pan_drag(event: Any) -> None:
        if "x" not in pan_start:
            return
        scale = effective_scale()
        view["center_x"] = pan_start["center_x"] - (event.x - pan_start["x"]) / scale
        view["center_y"] = pan_start["center_y"] - (event.y - pan_start["y"]) / scale
        render()

    def on_reset_view() -> None:
        view["zoom"] = MIN_ZOOM
        view["center_x"], view["center_y"] = img_w / 2.0, img_h / 2.0
        render()

    canvas.bind("<MouseWheel>", on_mousewheel)
    canvas.bind("<ButtonPress-3>", on_pan_press)
    canvas.bind("<B3-Motion>", on_pan_drag)

    if draw_mode:
        ttk.Label(
            panel,
            text=(
                "Drag a box around the feature that should be sharp.\n"
                "The pixels inside the displayed box are exactly the pixels scored.\n"
                "Scroll to zoom in/out, right-click-drag to pan."
            ),
            wraplength=320,
            justify="left",
        ).grid(row=0, column=0, sticky="w", pady=(0, 8))

        start_button = ttk.Button(panel, text="Start Autofocus", state="disabled")
        cancel_button = ttk.Button(panel, text="Cancel")
        reset_view_button = ttk.Button(panel, text="Reset View", command=on_reset_view)
        start_button.grid(row=1, column=0, sticky="w", pady=(0, 4))
        cancel_button.grid(row=2, column=0, sticky="w", pady=(0, 4))
        reset_view_button.grid(row=3, column=0, sticky="w")

        drawn_shape: dict[str, float] = {}
        if isinstance(roi, dict) and roi:
            seeded = focus_shape_from_dict(roi)
            current_shape["value"] = focus_shape_to_dict(seeded)
            if isinstance(seeded, BoxShape):
                drawn_shape.update(x1=seeded.x1, y1=seeded.y1, x2=seeded.x2, y2=seeded.y2)
            start_button.configure(state="normal")
        drag_start: dict[str, float] = {}
        drag_preview_ids: list[int] = []

        def clear_drag_preview() -> None:
            for item_id in drag_preview_ids:
                canvas.delete(item_id)
            drag_preview_ids.clear()

        def on_press(event: Any) -> None:
            drag_start["x"], drag_start["y"] = event.x, event.y
            clear_drag_preview()

        def on_drag(event: Any) -> None:
            if "x" not in drag_start:
                return
            cx, cy = drag_start["x"], drag_start["y"]
            clear_drag_preview()
            drag_preview_ids.append(
                canvas.create_rectangle(
                    cx, cy, event.x, event.y,
                    outline=DRAG_PREVIEW_COLOR, width=2, dash=(4, 2),
                )
            )

        def on_release(event: Any) -> None:
            if "x" not in drag_start:
                return
            cx, cy = drag_start["x"], drag_start["y"]
            drag_start.clear()
            clear_drag_preview()
            if abs(event.x - cx) < MIN_DRAG_PX or abs(event.y - cy) < MIN_DRAG_PX:
                return
            x1, y1 = canvas_to_image(cx, cy)
            x2, y2 = canvas_to_image(event.x, event.y)
            x1, x2 = (max(0.0, min(float(img_w), x)) for x in (x1, x2))
            y1, y2 = (max(0.0, min(float(img_h), y)) for y in (y1, y2))
            if abs(x2 - x1) < 8.0 or abs(y2 - y1) < 8.0:
                return
            drawn_shape.update(x1=min(x1, x2), y1=min(y1, y2), x2=max(x1, x2), y2=max(y1, y2))
            box_shape_from_dict({"kind": "rectangle", **drawn_shape})
            current_shape["value"] = {"kind": "rectangle", **drawn_shape}
            start_button.configure(state="normal")
            render()

        canvas.bind("<ButtonPress-1>", on_press)
        canvas.bind("<B1-Motion>", on_drag)
        canvas.bind("<ButtonRelease-1>", on_release)

        def on_start() -> None:
            if not current_shape["value"]:
                return
            result.clear()
            result.update(
                {
                    "cancelled": False,
                    "roi": as_dict(current_shape["value"]),
                }
            )
            root.destroy()

        def on_cancel() -> None:
            result.clear()
            result.update({"cancelled": True})
            root.destroy()

        start_button.configure(command=on_start)
        cancel_button.configure(command=on_cancel)
        root.protocol("WM_DELETE_WINDOW", on_cancel)
    else:
        shape = focus_shape_from_dict(roi)
        current_shape["value"] = focus_shape_to_dict(shape)

        if peak_state == "multiple peaks":
            peak_text, peak_color = "MULTIPLE PEAKS - CHOOSE CONTINUE OR STOP", "#f39c12"
        elif peak_state == "uncertain":
            peak_text, peak_color = "UNCERTAIN - NO AUTOMATIC CONTINUATION", "#e74c3c"
        elif peak_found:
            peak_text, peak_color = "PEAK FOUND", "#2ecc71"
        elif peak_found is False:
            peak_text, peak_color = "SEARCHING -- no peak bracketed yet", "#f39c12"
        else:
            peak_text, peak_color = "", "#f39c12"
        if peak_text:
            ttk.Label(panel, text=peak_text, foreground=peak_color, font=("Segoe UI", 10, "bold")).grid(
                row=0, column=0, sticky="w", pady=(0, 4)
            )

        score_text = "n/a" if score is None else f"{score:,.1f}"
        ttk.Label(
            panel, text=f"Latest peak score: {score_text}", font=("Segoe UI", 10, "bold")
        ).grid(row=1, column=0, sticky="w", pady=(0, 4))
        ttk.Label(panel, text=verdict or "", wraplength=320, justify="left").grid(
            row=2, column=0, sticky="w", pady=(0, 4)
        )
        ttk.Label(
            panel, text="Scroll to zoom in/out, right-click-drag to pan.", wraplength=320, justify="left",
            foreground="#888888",
        ).grid(row=3, column=0, sticky="w", pady=(0, 12))
        ttk.Label(panel, text="The green box is the exact scored pixel region.", wraplength=320).grid(
            row=4, column=0, sticky="w", pady=(0, 12)
        )

        sample_text = "\n".join(
            f"{int(entry.get('sample_index', index)) + 1}: "
            f"Y={float(entry.get('readback_camera_y_um')):,.1f} um  "
            f"score={float(entry.get('focus_score')):,.1f}"
            for index, entry in enumerate(samples or [])
        )
        if sample_text:
            ttk.Label(
                panel,
                text="Seven measured samples:\n" + sample_text,
                wraplength=320,
                justify="left",
                font=("Consolas", 9),
            ).grid(row=5, column=0, sticky="w", pady=(0, 12))

        continue_button = ttk.Button(panel, text="Continue scanning")
        focused_button = ttk.Button(panel, text="Stop on tallest peak")
        cancel_button = ttk.Button(panel, text="Cancel / abort")
        reset_view_button = ttk.Button(panel, text="Reset View", command=on_reset_view)
        continue_button.grid(row=6, column=0, sticky="w", pady=(0, 4))
        focused_button.grid(row=7, column=0, sticky="w", pady=(0, 4))
        cancel_button.grid(row=8, column=0, sticky="w", pady=(8, 4))
        reset_view_button.grid(row=9, column=0, sticky="w")
        if peak_state == "uncertain":
            continue_button.configure(state="disabled")
        if peak_state == "uncertain" and peak_found is not True:
            focused_button.configure(state="disabled")

        def on_continue() -> None:
            result.clear()
            result.update({"cancelled": False, "decision": "continue"})
            root.destroy()

        def on_focused() -> None:
            result.clear()
            result.update({"cancelled": False, "decision": "focused"})
            root.destroy()

        def on_cancel() -> None:
            result.clear()
            result.update({"cancelled": True, "decision": "cancelled"})
            root.destroy()

        continue_button.configure(command=on_continue)
        focused_button.configure(command=on_focused)
        cancel_button.configure(command=on_cancel)
        root.protocol("WM_DELETE_WINDOW", on_cancel)

    render()
    if parent is not None:
        parent.wait_window(root)
    else:
        root.mainloop()
    return result


# ---------------------------------------------------------------------------
# Small shared helpers (deliberately duplicated from cleanroom_manual_save.py
# rather than imported -- each cleanroom python_env module is self-contained,
# matching cleanroom_workflow.py's own docstring: "imports no archived
# workflow code")
# ---------------------------------------------------------------------------


def write_json_atomic(payload: JsonDict, raw_path: Any) -> None:
    if not raw_path:
        return
    path = Path(str(raw_path))
    if not path.is_absolute():
        path = Path.cwd() / path
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent), text=True
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(payload, indent=2, sort_keys=True))
        replace_with_retry(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def replace_with_retry(source: Path, destination: Path) -> None:
    for attempt in range(ATOMIC_REPLACE_ATTEMPTS):
        try:
            os.replace(source, destination)
            return
        except PermissionError:
            if attempt + 1 >= ATOMIC_REPLACE_ATTEMPTS:
                raise
            time.sleep(ATOMIC_REPLACE_RETRY_SECONDS)


def require_schema(params_in: JsonDict) -> None:
    if exact_integer(params_in.get("schema_version"), "schema_version") != SCHEMA_VERSION:
        raise ValueError(
            f"unsupported schema_version {params_in.get('schema_version')!r}; expected {SCHEMA_VERSION}"
        )


def required_text(mapping: JsonDict, key: str) -> str:
    value = str(mapping.get(key) or "").strip()
    if not value:
        raise ValueError(f"{key} is required")
    return value


def finite_float(value: Any, name: str) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a number") from exc
    if not math.isfinite(result):
        raise ValueError(f"{name} must be finite")
    return result


def exact_integer(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an exact integer")
    return value


def as_dict(value: Any) -> JsonDict:
    return value if isinstance(value, dict) else {}


def utc_now_text() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
