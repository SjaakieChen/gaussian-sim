"""5-step batch-scan autofocus: TMPython entry point.

Called repeatedly by ``SUB_CleanroomAutofocus_Guarded.xseq`` inside one
continuous guarded run (see that file's generator,
``tools/generate_cleanroom_yase.py:autofocus_sequence()``). YASE owns all
motion (``MoveStage``) and image capture (``Grab``/``IMAQWriteFile``); this
module only computes the next move target, scores retaken images, tracks
where the sharpness peak is being bracketed to, and shows the operator two
small dialogs (draw the ROI once; a peak-scan review after every batch of
5 moves).

Status: statically validated, not yet machine-run -- see the
``autofocus_prototype`` folder's README and this module's own docstring
notes below on what still needs confirming on the real rig (the ``Camera_Y``
sign convention for "toward focus").

Four commands, dispatched via ``CleanroomAutofocusStep.run()``'s
``command`` field (same one-class/multiple-commands shape as
``cleanroom_workflow.CleanroomWorkflowStep``):

* ``autofocus_start`` -- one-shot. Opens the ROI-draw dialog on the just-
  grabbed frame and starts a fresh persisted ``PeakScanController`` session.
* ``autofocus_next_target`` -- read-only, no move, no UI. Loads the
  persisted state and returns the next absolute ``Camera_Y`` target for the
  in-progress batch.
* ``autofocus_record_step`` -- called right after YASE has moved and
  retaken. Scores the new frame, records it into the current batch (no UI).
  Returns ``action: "continue_batch"`` while the batch (5 points) is still
  filling, or ``action: "batch_ready"`` once it is full.
* ``autofocus_batch_review`` -- called once a batch is full. Analyzes the
  5 points for a bracketed peak (see ``peak_scan.analyze_batch``), updates
  direction/step size/origin for the next batch, shows the operator the
  review dialog (with a peak-found/searching indicator), and persists the
  updated state. Returns ``action: "continue"`` (next batch) or
  ``"session_complete"`` (operator clicked Focused, or cancelled).

The operator is only ever prompted after a full batch of 5 moves, not after
every single move -- individual moves within a batch are fully automatic.
There is deliberately no travel or step-count safety cap: the per-batch
bound (at most 5 unreviewed moves of ``step_um`` each) is the safety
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
import json
import math
import os
import subprocess
import sys
import tempfile
import time
import traceback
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
    CircleShape,
    circle_shape_from_dict,
    circle_shape_to_dict,
    read_grayscale_image,
    score_image_circle,
)
from peak_scan import BatchAnalysis, BatchPoint, PeakScanController  # noqa: E402

JsonDict = dict[str, Any]

SCHEMA_VERSION = 2
ATOMIC_REPLACE_ATTEMPTS = 20
ATOMIC_REPLACE_RETRY_SECONDS = 0.05

# The axis this sequence sweeps. Confirmed against two independent pieces of
# repo evidence (cleanroom_workflow.py's axis-role comments; the
# FFTAutofocus.set preset literally named "Camera_Y_Focus_Highmag") but NOT
# yet confirmed against the real machine's sign convention -- see
# COMMON_MISTAKES.md items #23/#25 on this exact codebase's history of
# axis-sign mistakes. Verify empirically before trusting a real move.
FOCUS_STAGE = "Camera_Y"

INITIAL_STEP_UM = 500.0
BATCH_SIZE = 5  # kept as a local alias of peak_scan.BATCH_SIZE for readability here
ANNULUS_HALF_WIDTH_PX = 45.0
MIN_ANNULUS_HALF_WIDTH_PX = 1.0
MAX_ANNULUS_HALF_WIDTH_PX = 1000.0

# Which of score_image_circle()'s two metrics drives the peak/gradient
# decisions. Tenengrad (mean squared Sobel gradient magnitude) works on first
# derivatives rather than the Laplacian's second derivatives, so it is less
# sensitive to sensor noise -- which matters here because peak_scan's bracket
# test uses strict inequalities, so near focus (where scores flatten) noise is
# what decides whether a peak counts as "certain".
FOCUS_METRIC_NAME = "tenengrad"
DIALOG_MAX_PREVIEW_WIDTH = 620
DRAG_PREVIEW_COLOR = "#39ff14"
RING_INNER_COLOR = "#3ba1ff"
RING_OUTER_COLOR = "#ff3b30"
MIN_DRAG_PX = 8
MIN_ZOOM = 1.0
MAX_ZOOM = 8.0
ZOOM_STEP_FACTOR = 1.25


# ---------------------------------------------------------------------------
# TMPython entry point
# ---------------------------------------------------------------------------


class CleanroomAutofocusStep(TMPythonStatementJ):
    """TMPython entry point for the 5-step batch-scan autofocus loop."""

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
    raise ValueError(
        f"unsupported command {command!r}; expected one of "
        "autofocus_start, autofocus_next_target, autofocus_record_step, autofocus_batch_review"
    )


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------


def validated_annulus_half_width(raw_value: Any, shape: CircleShape) -> float:
    """Return a safe operator-selected annulus half-width for ``shape``.

    The scored band extends this distance both inside and outside the drawn
    circle.  Keeping it smaller than the radius preserves a genuine annulus
    instead of silently turning the inner edge into a full disk.  The value is
    selected once and persisted for the session so every score uses the same
    pixels relative to the ball edge.
    """

    value = finite_float(
        ANNULUS_HALF_WIDTH_PX if raw_value is None else raw_value,
        "annulus_half_width_px",
    )
    if value < MIN_ANNULUS_HALF_WIDTH_PX or value > MAX_ANNULUS_HALF_WIDTH_PX:
        raise ValueError(
            "annulus_half_width_px must be between "
            f"{MIN_ANNULUS_HALF_WIDTH_PX:g} and {MAX_ANNULUS_HALF_WIDTH_PX:g} px"
        )
    if value >= shape.radius:
        raise ValueError(
            f"annulus_half_width_px ({value:g}) must be smaller than the "
            f"drawn circle radius ({shape.radius:g})"
        )
    return value


def focus_score(
    gray: Any,
    shape: CircleShape,
    annulus_half_width_px: float = ANNULUS_HALF_WIDTH_PX,
) -> float:
    """The single focus metric every reading in a session is scored with.

    Both the baseline and every batch point must use the same metric or their
    scores are not comparable, which is the whole basis of the peak test --
    hence one helper rather than two call sites that can drift apart.
    """

    half_width = validated_annulus_half_width(annulus_half_width_px, shape)
    return getattr(score_image_circle(gray, shape, half_width), FOCUS_METRIC_NAME)


def autofocus_start(params_in: JsonDict) -> JsonDict:
    """One-shot: draw the ROI on the just-grabbed frame, start a fresh session."""

    image_path = required_text(params_in, "image_path")
    current_camera_y_um = finite_float(params_in.get("current_camera_y_um"), "current_camera_y_um")

    dialog = open_autofocus_dialog(
        image_path,
        roi=None,
        score=None,
        verdict=None,
        peak_found=None,
        annulus_half_width_px=ANNULUS_HALF_WIDTH_PX,
    )
    if dialog.get("cancelled"):
        result = {
            "schema_version": SCHEMA_VERSION,
            "ok": True,
            "action": "cancelled",
            "status": "operator cancelled ROI selection; no autofocus session started",
            "move_count": 0,
        }
        write_json_atomic(result, params_in.get("output_path"))
        return result

    roi_in = as_dict(dialog.get("roi"))
    shape = CircleShape(
        center_x=finite_float(roi_in.get("center_x"), "roi.center_x"),
        center_y=finite_float(roi_in.get("center_y"), "roi.center_y"),
        radius=finite_float(roi_in.get("radius"), "roi.radius"),
    )
    annulus_half_width_px = validated_annulus_half_width(
        dialog.get("annulus_half_width_px"), shape
    )
    gray = read_grayscale_image(image_path)
    baseline_score = focus_score(gray, shape, annulus_half_width_px)

    controller = PeakScanController(initial_step_um=INITIAL_STEP_UM, initial_direction=1)
    controller.start(z_um=current_camera_y_um, score=baseline_score)

    state = {
        "schema_version": SCHEMA_VERSION,
        "roi": circle_shape_to_dict(shape),
        "annulus_half_width_px": annulus_half_width_px,
        "controller": serialize_controller(controller),
    }
    persist_autofocus_state(state, params_in)

    result = {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "loop",
        "status": (
            f"ROI set (radius {shape.radius:.0f}px, ring half-width "
            f"{annulus_half_width_px:.0f}px); baseline score {baseline_score:,.1f} "
            f"at {FOCUS_STAGE}={current_camera_y_um:,.1f} um. Scanning in batches of "
            f"{BATCH_SIZE} moves of {INITIAL_STEP_UM:,.0f} um each."
        ),
        "move_count": 0,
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
            f"batch step {step_number}/{BATCH_SIZE}: move to {FOCUS_STAGE} "
            f"{target_camera_y_um:,.1f} um (step size {controller.step_um:,.1f} um, "
            f"direction {'+' if controller.direction > 0 else '-'})"
        ),
        "target_camera_y_um": target_camera_y_um,
        "move_count": 1,
    }
    write_json_atomic(result, params_in.get("output_path"))
    return result


def autofocus_record_step(params_in: JsonDict) -> JsonDict:
    """No UI: score the freshly-retaken frame and record it into the batch."""

    image_path = required_text(params_in, "image_path")
    current_camera_y_um = finite_float(params_in.get("current_camera_y_um"), "current_camera_y_um")

    state = load_autofocus_state(params_in)
    shape = circle_shape_from_dict(as_dict(state.get("roi")))
    annulus_half_width_px = validated_annulus_half_width(
        state.get("annulus_half_width_px"), shape
    )
    controller = deserialize_controller(as_dict(state.get("controller")))

    gray = read_grayscale_image(image_path)
    score = focus_score(gray, shape, annulus_half_width_px)
    batch_complete = controller.record_step(z_um=current_camera_y_um, score=score)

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
        "move_count": 0,
    }
    write_json_atomic(result, params_in.get("output_path"))
    return result


def autofocus_batch_review(params_in: JsonDict) -> JsonDict:
    """Analyze the completed batch, update state, and ask the operator."""

    image_path = required_text(params_in, "image_path")

    state = load_autofocus_state(params_in)
    shape = circle_shape_from_dict(as_dict(state.get("roi")))
    annulus_half_width_px = validated_annulus_half_width(
        state.get("annulus_half_width_px"), shape
    )
    controller = deserialize_controller(as_dict(state.get("controller")))

    analysis = controller.finish_batch()

    state["controller"] = serialize_controller(controller)
    persist_autofocus_state(state, params_in)

    verdict = describe_batch_analysis(analysis, controller)
    dialog = open_autofocus_dialog(
        image_path,
        roi=state["roi"],
        score=analysis.peak_score,
        verdict=verdict,
        peak_found=analysis.peak_found,
        annulus_half_width_px=annulus_half_width_px,
    )

    if dialog.get("cancelled") or dialog.get("decision") == "focused":
        best = controller.best_point
        status = (
            f"operator stopped. Best score {best.score:,.1f} at {FOCUS_STAGE}={best.z_um:,.1f} um."
            if best
            else "operator stopped."
        )
        result = {
            "schema_version": SCHEMA_VERSION,
            "ok": True,
            "action": "session_complete",
            "status": status,
            "move_count": 0,
        }
        write_json_atomic(result, params_in.get("output_path"))
        return result

    result = {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "continue",
        "status": verdict,
        "move_count": 0,
    }
    write_json_atomic(result, params_in.get("output_path"))
    return result


def describe_batch_analysis(analysis: BatchAnalysis, controller: PeakScanController) -> str:
    axis_word = f"+{FOCUS_STAGE}" if analysis.direction_hint > 0 else f"-{FOCUS_STAGE}"
    if analysis.peak_found:
        return (
            f"Peak found at {FOCUS_STAGE}={analysis.peak_z_um:,.1f} um "
            f"(score {analysis.peak_score:,.1f}). Halving step to {controller.step_um:,.1f} um "
            f"and rescanning around it."
        )
    return (
        f"No peak bracketed yet -- continuing to scan toward {axis_word} "
        f"(step size unchanged at {controller.step_um:,.1f} um)."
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
    version = int(state.get("schema_version") or 0)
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


def serialize_controller(controller: PeakScanController) -> JsonDict:
    return {
        "step_um": controller.step_um,
        "direction": controller.direction,
        "origin": dataclasses.asdict(controller.origin) if controller.origin is not None else None,
        "batch": [dataclasses.asdict(point) for point in controller.batch],
        "history": [dataclasses.asdict(point) for point in controller.history],
    }


def deserialize_controller(data: JsonDict) -> PeakScanController:
    origin_in = data.get("origin")
    if not isinstance(origin_in, dict):
        raise ValueError("autofocus controller state has no origin (missing start())")
    controller = PeakScanController(
        initial_step_um=finite_float(data.get("step_um"), "controller.step_um"),
        initial_direction=int(data.get("direction") or 1),
    )
    controller.origin = BatchPoint(
        z_um=finite_float(origin_in.get("z_um"), "controller.origin.z_um"),
        score=finite_float(origin_in.get("score"), "controller.origin.score"),
    )
    controller.batch = [BatchPoint(**entry) for entry in (data.get("batch") or [])]
    controller.history = [BatchPoint(**entry) for entry in (data.get("history") or [])]
    return controller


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
    annulus_half_width_px: float = ANNULUS_HALF_WIDTH_PX,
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
        "annulus_half_width_px": annulus_half_width_px,
    }
    with tempfile.TemporaryDirectory(prefix="cleanroom_autofocus_") as temporary:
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
    annulus_half_width_px: float = ANNULUS_HALF_WIDTH_PX,
) -> JsonDict:
    """The actual Tk dialog. Draw mode if ``roi`` is None, else batch-review mode.

    Both modes support mouse-wheel zoom (centered on the cursor) and
    right-click-drag panning, so the operator can zoom in on the ball edge
    before drawing/reviewing the ROI rather than being stuck at the
    fit-to-window preview size. Left-click-drag is reserved for drawing the
    ROI (click = center, drag = radius) in draw mode.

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
    root = tk.Tk()
    draw_mode = roi is None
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
    current_ring: dict[str, dict | None] = {"value": None}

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

    def draw_rings(
        center_x: float,
        center_y: float,
        radius: float,
        half_width: float,
    ) -> None:
        cx, cy = image_to_canvas(center_x, center_y)
        scale = effective_scale()
        r, hw = radius * scale, half_width * scale
        canvas.create_oval(cx - r, cy - r, cx + r, cy + r, outline=DRAG_PREVIEW_COLOR, width=1, dash=(3, 2))
        canvas.create_oval(cx - (r - hw), cy - (r - hw), cx + (r - hw), cy + (r - hw), outline=RING_INNER_COLOR, width=1)
        canvas.create_oval(cx - (r + hw), cy - (r + hw), cx + (r + hw), cy + (r + hw), outline=RING_OUTER_COLOR, width=1)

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
        photo_holder["photo"] = tk.PhotoImage(data=header + resized.tobytes())
        canvas.delete("all")
        canvas.create_image(0, 0, image=photo_holder["photo"], anchor="nw")
        if current_ring["value"] is not None:
            draw_rings(**current_ring["value"])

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
                "Click the ball's center and drag to its edge to set the focus ROI.\n"
                "Adjust the scored ring width, then start autofocus.\n"
                "Scroll to zoom in/out, right-click-drag to pan."
            ),
            wraplength=320,
            justify="left",
        ).grid(row=0, column=0, sticky="w", pady=(0, 8))

        ring_half_width_var = tk.StringVar(value=f"{annulus_half_width_px:g}")
        ring_status_var = tk.StringVar(value="Draw the circle to preview the scored ring.")
        ttk.Label(panel, text="Scored band: +/- full-resolution pixels around the circle edge:").grid(
            row=1, column=0, sticky="w"
        )
        ring_spinbox = ttk.Spinbox(
            panel,
            from_=MIN_ANNULUS_HALF_WIDTH_PX,
            to=MAX_ANNULUS_HALF_WIDTH_PX,
            increment=1.0,
            textvariable=ring_half_width_var,
            width=10,
        )
        ring_spinbox.grid(row=2, column=0, sticky="w", pady=(0, 4))
        ttk.Label(
            panel,
            textvariable=ring_status_var,
            wraplength=320,
            justify="left",
        ).grid(row=3, column=0, sticky="w", pady=(0, 8))

        start_button = ttk.Button(panel, text="Start Autofocus", state="disabled")
        cancel_button = ttk.Button(panel, text="Cancel")
        reset_view_button = ttk.Button(panel, text="Reset View", command=on_reset_view)
        start_button.grid(row=4, column=0, sticky="w", pady=(0, 4))
        cancel_button.grid(row=5, column=0, sticky="w", pady=(0, 4))
        reset_view_button.grid(row=6, column=0, sticky="w")

        drawn_shape: dict[str, float] = {}
        drag_start: dict[str, float] = {}
        drag_preview_ids: list[int] = []

        def clear_drag_preview() -> None:
            for item_id in drag_preview_ids:
                canvas.delete(item_id)
            drag_preview_ids.clear()

        def selected_ring_half_width() -> float:
            if not drawn_shape:
                raise ValueError("draw the circle before setting the ring")
            return validated_annulus_half_width(
                ring_half_width_var.get(), CircleShape(**drawn_shape)
            )

        def refresh_ring_preview(*_args: Any) -> None:
            if not drawn_shape:
                current_ring["value"] = None
                start_button.configure(state="disabled")
                ring_status_var.set("Draw the circle to preview the scored ring.")
                render()
                return
            try:
                half_width = selected_ring_half_width()
            except (TypeError, ValueError) as exc:
                current_ring["value"] = {**drawn_shape, "half_width": 0.0}
                start_button.configure(state="disabled")
                ring_status_var.set(str(exc))
                render()
                return
            current_ring["value"] = {**drawn_shape, "half_width": half_width}
            start_button.configure(state="normal")
            ring_status_var.set(
                f"Scoring {half_width:g} px inside and {half_width:g} px outside the circle."
            )
            render()

        ring_half_width_var.trace_add("write", refresh_ring_preview)

        def on_press(event: Any) -> None:
            drag_start["x"], drag_start["y"] = event.x, event.y
            clear_drag_preview()

        def on_drag(event: Any) -> None:
            if "x" not in drag_start:
                return
            cx, cy = drag_start["x"], drag_start["y"]
            radius = math.hypot(event.x - cx, event.y - cy)
            clear_drag_preview()
            drag_preview_ids.append(
                canvas.create_oval(
                    cx - radius, cy - radius, cx + radius, cy + radius,
                    outline=DRAG_PREVIEW_COLOR, width=2, dash=(4, 2),
                )
            )

        def on_release(event: Any) -> None:
            if "x" not in drag_start:
                return
            cx, cy = drag_start["x"], drag_start["y"]
            drag_start.clear()
            clear_drag_preview()
            radius_canvas_px = math.hypot(event.x - cx, event.y - cy)
            if radius_canvas_px < MIN_DRAG_PX:
                return
            center_img_x, center_img_y = canvas_to_image(cx, cy)
            edge_img_x, edge_img_y = canvas_to_image(event.x, event.y)
            radius_img = math.hypot(edge_img_x - center_img_x, edge_img_y - center_img_y)
            drawn_shape["center_x"] = center_img_x
            drawn_shape["center_y"] = center_img_y
            drawn_shape["radius"] = radius_img
            ring_spinbox.configure(
                to=min(MAX_ANNULUS_HALF_WIDTH_PX, max(MIN_ANNULUS_HALF_WIDTH_PX, radius_img - 0.001))
            )
            refresh_ring_preview()

        canvas.bind("<ButtonPress-1>", on_press)
        canvas.bind("<B1-Motion>", on_drag)
        canvas.bind("<ButtonRelease-1>", on_release)

        def on_start() -> None:
            if not drawn_shape:
                return
            half_width = selected_ring_half_width()
            result.clear()
            result.update(
                {
                    "cancelled": False,
                    "roi": dict(drawn_shape),
                    "annulus_half_width_px": half_width,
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
        shape = circle_shape_from_dict(roi)
        saved_half_width = validated_annulus_half_width(annulus_half_width_px, shape)
        current_ring["value"] = {
            "center_x": shape.center_x,
            "center_y": shape.center_y,
            "radius": shape.radius,
            "half_width": saved_half_width,
        }

        if peak_found:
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
        ttk.Label(
            panel,
            text=(
                f"Scored ring half-width: {saved_half_width:g} px "
                "(locked for this autofocus session)."
            ),
            wraplength=320,
            justify="left",
        ).grid(row=4, column=0, sticky="w", pady=(0, 12))

        continue_button = ttk.Button(panel, text="Continue scanning")
        focused_button = ttk.Button(panel, text="Focused -- stop here")
        reset_view_button = ttk.Button(panel, text="Reset View", command=on_reset_view)
        continue_button.grid(row=5, column=0, sticky="w", pady=(0, 4))
        focused_button.grid(row=6, column=0, sticky="w", pady=(0, 4))
        reset_view_button.grid(row=7, column=0, sticky="w")

        def on_continue() -> None:
            result.clear()
            result.update({"cancelled": False, "decision": "step"})
            root.destroy()

        def on_focused() -> None:
            result.clear()
            result.update({"cancelled": False, "decision": "focused"})
            root.destroy()

        continue_button.configure(command=on_continue)
        focused_button.configure(command=on_focused)
        root.protocol("WM_DELETE_WINDOW", on_focused)

    render()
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
    if int(params_in.get("schema_version") or 0) != SCHEMA_VERSION:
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


def as_dict(value: Any) -> JsonDict:
    return value if isinstance(value, dict) else {}


def utc_now_text() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
