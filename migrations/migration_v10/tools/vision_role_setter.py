"""Vision role defaults setter, and the production V10 capture review UI.

This module grew two purposes:

1. A standalone, dev-only Tk tool (``VisionRoleSetter``, run via
   ``python migrations/migration_v10/tools/vision_role_setter.py [--image-root PATH]``)
   for recording each vision role's default (expected) shape and pixel
   coordinates per standard position, authoring
   ``standard_positions_v10/vision_role_defaults.json``. It reuses the
   detection algorithms, dataclasses, and role tables from
   ``migrations.migration_v10.vision_recognition_lab`` unchanged, but does not
   touch any capture/session/baseline review state.
2. ``run_v10_vision_review_session()`` - the module IS now migrated to the
   TestMaster machine: this is the actual production review backend that
   ``open_v10_vision_review_ui()`` (in ``python_vision_geometry/v10_offset_workflow.py``)
   launches via ``_vision_review_subprocess_runner.py`` for every real
   reviewed capture. It can show prior session shapes in the same
   zoom/hand-drawn review UI, but it deliberately does not mark any role as
   confirmed when the window opens. Do not remove this module thinking it is
   dev-only - only the standalone ``VisionRoleSetter`` CLI entry point above
   is.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk
from typing import Any, Sequence

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from migrations.migration_v10.vision_recognition_lab import (  # noqa: E402
    CAPTURE_FEATURE_ROLE_OPTIONS,
    CAPTURE_REVIEW_CONTEXT_LABELS,
    COARSE_TOP_CAPTURE_IDS,
    DEFAULT_BRIGHT_RECTANGLE_SENSITIVITY,
    DEFAULT_GEOMETRY_RECOGNIZER_NAME,
    DEFAULT_GEOMETRY_SENSITIVITY,
    MAX_VIEW_SCALE,
    VisionCircle,
    VisionLine,
    VisionPositionImage,
    VisionROI,
    VisionRectangle,
    VisionRecognitionResult,
    clamp_bright_rectangle_sensitivity,
    clamp_geometry_sensitivity,
    coarse_skip_session_payload,
    detect_side_trench_ruler_lines,
    feature_role_display_label,
    feature_role_options_for_capture,
    fit_subsample_factor,
    load_display_photo_image,
    load_standard_position_library,
    read_grayscale_image,
    recognize_coarse_top_ball,
    recognize_shapes,
    standard_position_sort_key,
    vision_circle_to_dict,
    vision_line_to_dict,
    vision_rectangle_to_dict,
    vision_roi_to_dict,
    vision_session_payload,
    _write_json,
)

DEFAULTS_SCHEMA_VERSION = 1
DEFAULTS_PATH = Path(__file__).resolve().parents[1] / "standard_positions_v10" / "vision_role_defaults.json"
V10_STANDARD_POSITION_IMAGE_ROOT = Path(__file__).resolve().parents[1] / "standard_positions_v10"
SAVED_POSITION_REFERENCES_PATH = (
    Path(__file__).resolve().parents[1] / "standard_positions_v10" / "saved_position_references.json"
)

# The user's own rule: ball roles are always circles; laser/trench roles are
# always lines/rectangles. This mapping decides which drawing tool and which
# saved-shape schema applies to each role.
LINE_ROLES = frozenset({
    "trench_top_surface", "trench_bottom_floor",
    "trench_side_left", "trench_side_right",
    "chip_reference",
})
RECTANGLE_ROLES = frozenset({"laser_reference"})

# The v10-local standard image set aliases old side-close photos under the
# workflow capture ids, so these now load as normal captures instead of stand-ins.
CAPTURE_IMAGE_FALLBACK: dict[str, str] = {}

ROI_COLORS = {"circle": "#00c8ff", "edges": "#ffd23f", "rectangle": "#ff4fd8"}
DETECTED_COLOR = "#39ff6a"
SELECTED_COLOR = "#ff2a6d"
SAVED_DEFAULT_COLOR = "#9a9a9a"
SAVED_POSITION_REFERENCE_COLOR = "#6fa8dc"
REVIEWED_ROLE_COLOR = "#ffd23f"
# Kept for tests/older imports; yellow now means a role reviewed in this UI
# session, not a saved/default role loaded from disk.
SAVED_POSITION_COLOR = REVIEWED_ROLE_COLOR
MIRROR_ROI_COLOR = "#ff9d00"

SHAPE_TOOL_LABELS = {
    "circle": "Circle ROI (ball)",
    "edges": "Edges ROI (trench lines)",
    "rectangle": "Rectangle ROI (laser)",
}


def role_shape_kind(role: str) -> str:
    if role in LINE_ROLES:
        return "line"
    if role in RECTANGLE_ROLES:
        return "rectangle"
    return "circle"


def roi_kind_for_shape_kind(shape_kind: str) -> str:
    if shape_kind == "line":
        return "edges"
    if shape_kind == "rectangle":
        return "rectangle"
    return "circle"


def shape_kind_for_roi_kind(roi_kind: str) -> str:
    if roi_kind == "edges":
        return "line"
    return roi_kind  # "circle" -> "circle", "rectangle" -> "rectangle"


def capture_requires_mirror_roi(capture_id: str) -> bool:
    for role, _label in feature_role_options_for_capture(capture_id):
        if role in ("trench_top_surface", "trench_bottom_floor") or role.endswith("_side_ball"):
            return True
    return False


def load_saved_position_references() -> dict[str, Any]:
    if not SAVED_POSITION_REFERENCES_PATH.is_file():
        return {"schema_version": 1, "entry_transition_references": {}}
    try:
        payload = json.loads(SAVED_POSITION_REFERENCES_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"schema_version": 1, "entry_transition_references": {}}
    if not isinstance(payload, dict):
        return {"schema_version": 1, "entry_transition_references": {}}
    payload.setdefault("schema_version", 1)
    payload.setdefault("entry_transition_references", {})
    return payload


def saved_position_overlay_entries(
    defaults: dict[str, Any],
    references: dict[str, Any],
) -> dict[str, list[dict[str, Any]]]:
    overlays: dict[str, list[dict[str, Any]]] = {}
    capture_defaults = defaults.get("capture_defaults", {})
    for reference in (references.get("entry_transition_references") or {}).values():
        if not isinstance(reference, dict):
            continue
        capture_id = str(reference.get("target_capture_id") or "").strip()
        if not capture_id:
            continue
        for role, entry in (capture_defaults.get(capture_id) or {}).items():
            if not isinstance(entry, dict):
                continue
            overlays.setdefault(capture_id, []).append(
                {
                    "role": role,
                    "shape_kind": entry.get("shape_kind"),
                    "shape": entry.get("shape") or {},
                    "source": "migration_back_saved_position_reference",
                    "reference": {
                        "tower": reference.get("tower"),
                        "chain": reference.get("chain"),
                        "from_save_label": reference.get("from_save_label"),
                        "to_save_label": reference.get("to_save_label"),
                        "to_copy_number": reference.get("to_copy_number"),
                        "to_saved_at_utc": reference.get("to_saved_at_utc"),
                    },
                }
            )
    return overlays


def vision_roi_from_dict(payload: dict[str, Any]) -> VisionROI:
    return VisionROI(
        kind=str(payload.get("kind") or "circle"),
        x1=float(payload["x1"]), y1=float(payload["y1"]),
        x2=float(payload["x2"]), y2=float(payload["y2"]),
        orientation=str(payload.get("orientation") or "right"),
    )


def vision_shape_from_dict(shape_kind: str, payload: dict[str, Any]) -> VisionCircle | VisionLine | VisionRectangle:
    label = str(payload.get("label") or "reviewed")
    score = float(payload.get("score") or 0.0)
    if shape_kind == "circle":
        return VisionCircle(x=float(payload["x"]), y=float(payload["y"]), radius=float(payload["radius"]), score=score, label=label)
    if shape_kind == "line":
        return VisionLine(x1=float(payload["x1"]), y1=float(payload["y1"]), x2=float(payload["x2"]), y2=float(payload["y2"]), score=score, label=label)
    if shape_kind == "rectangle":
        corners = tuple(
            (float(corner["x"]), float(corner["y"])) for corner in payload.get("corners") or ()
        )
        return VisionRectangle(
            x1=float(payload["x1"]), y1=float(payload["y1"]), x2=float(payload["x2"]), y2=float(payload["y2"]),
            missing_side=payload.get("missing_side"), score=score, label=label, corners=corners,
        )
    raise ValueError(f"unsupported shape_kind: {shape_kind}")


def roi_kinds_for_capture(capture_id: str) -> tuple[str, ...]:
    """Which ROI-drawing tool kinds are relevant for this capture's roles."""

    kinds: set[str] = set()
    for role, _label in feature_role_options_for_capture(capture_id):
        if role == "ignore":
            continue
        kinds.add(roi_kind_for_shape_kind(role_shape_kind(role)))
    return tuple(sorted(kinds))


def in_scope_capture_ids() -> tuple[str, ...]:
    return tuple(sorted(CAPTURE_FEATURE_ROLE_OPTIONS, key=standard_position_sort_key))


def load_role_defaults() -> dict[str, Any]:
    if not DEFAULTS_PATH.is_file():
        return {"schema_version": DEFAULTS_SCHEMA_VERSION, "capture_defaults": {}}
    try:
        payload = json.loads(DEFAULTS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"schema_version": DEFAULTS_SCHEMA_VERSION, "capture_defaults": {}}
    if not isinstance(payload, dict):
        return {"schema_version": DEFAULTS_SCHEMA_VERSION, "capture_defaults": {}}
    payload.setdefault("schema_version", DEFAULTS_SCHEMA_VERSION)
    payload.setdefault("capture_defaults", {})
    return payload


def save_role_default(
    defaults: dict[str, Any],
    *,
    capture_id: str,
    role: str,
    roi: VisionROI,
    shape_kind: str,
    shape: VisionCircle | VisionLine | VisionRectangle,
    source: str,
) -> None:
    if shape_kind == "circle":
        shape_payload = vision_circle_to_dict(shape)
    elif shape_kind == "line":
        shape_payload = vision_line_to_dict(shape)
    elif shape_kind == "rectangle":
        shape_payload = vision_rectangle_to_dict(shape)
    else:
        raise ValueError(f"unsupported shape_kind: {shape_kind}")
    capture_defaults = defaults.setdefault("capture_defaults", {})
    capture_entry = capture_defaults.setdefault(capture_id, {})
    capture_entry[role] = {
        "shape_kind": shape_kind,
        "source": source,
        "roi": vision_roi_to_dict(roi),
        "shape": shape_payload,
    }
    _write_json(DEFAULTS_PATH, defaults)


def _merge_recognition_results(*results: VisionRecognitionResult | None) -> VisionRecognitionResult:
    present = [result for result in results if result is not None]
    if not present:
        return VisionRecognitionResult(
            algorithm_name="none", display_name="No detection", lines=(), intersections=(),
            circles=(), rectangles=(), semicircles=(), silhouettes=(),
            message="Draw an ROI matching a role's shape kind to detect it.",
        )
    return VisionRecognitionResult(
        algorithm_name="+".join(result.algorithm_name for result in present),
        display_name=" + ".join(result.display_name for result in present),
        lines=sum((result.lines for result in present), ()),
        intersections=sum((result.intersections for result in present), ()),
        circles=sum((result.circles for result in present), ()),
        rectangles=sum((result.rectangles for result in present), ()),
        semicircles=sum((result.semicircles for result in present), ()),
        silhouettes=sum((result.silhouettes for result in present), ()),
        message="; ".join(result.message for result in present),
    )


def _shape_representative_point(kind: str, shape: Any) -> tuple[float, float]:
    if kind == "circle":
        return float(shape.x), float(shape.y)
    return (
        (float(shape.x1) + float(shape.x2)) / 2.0,
        (float(shape.y1) + float(shape.y2)) / 2.0,
    )


class VisionRoleSetter(tk.Tk):
    """Standalone dev tool: draw an ROI, detect, pick a role, save the default."""

    def __init__(
        self,
        image_root: str | Path | None = None,
        *,
        review_mode: bool = False,
        image_path: str | Path | None = None,
        capture_id: str | None = None,
        initial_session: dict[str, Any] | None = None,
    ) -> None:
        super().__init__()
        self._review_mode = review_mode
        self.title(
            f"Vision Review (migration_v10) - {capture_id}" if review_mode
            else "Vision Role Defaults Setter (migration_v10)"
        )
        self.geometry("1280x820")

        if review_mode:
            self.library = None
        elif image_root is not None:
            self.library = load_standard_position_library(image_root)
        else:
            self.library = load_standard_position_library(V10_STANDARD_POSITION_IMAGE_ROOT)
        self.capture_ids = () if review_mode else in_scope_capture_ids()
        self.defaults = load_role_defaults()
        self.saved_position_references = load_saved_position_references()
        self.saved_position_overlays = saved_position_overlay_entries(
            self.defaults,
            self.saved_position_references,
        )
        self._capture_id: str = ""
        self._rois: list[VisionROI] = []
        self._last_result: VisionRecognitionResult | None = None
        # self._detected_items is derived: hand-drawn items (persist across
        # ROI re-detection) followed by the latest auto-detected items.
        self._hand_items: list[tuple[str, Any, VisionROI]] = []
        self._auto_items: list[tuple[str, Any]] = []
        self._detected_items: list[tuple[str, Any]] = []
        self._item_rois: dict[int, VisionROI] = {}
        self._item_sources: dict[int, str] = {}
        self._selected_detected_index: int | None = None
        self._role_options: list[tuple[str, str]] = []

        self._source_gray_image = None
        self._source_photo_image: tk.PhotoImage | None = None
        self._display_photo_image: tk.PhotoImage | None = None
        self._scale: float = 1.0
        self._requested_scale: float | None = None  # None = fit to window
        self._display_origin = (0, 0)
        self._display_size: tuple[int, int] = (1, 1)
        self._drag_start_image: tuple[float, float] | None = None
        self._drag_preview_item: int | None = None
        self._hand_drag_start: tuple[float, float] | None = None  # circle/line hand-draw start
        self._hand_click_points: list[tuple[float, float]] = []  # rectangle corner accumulation
        self._hand_preview_items: list[int] = []  # canvas item ids for in-progress hand preview

        # Review-mode only: every role confirmed this session, and the final
        # submit/cancel/skip payload (schema matches vision_session_payload()),
        # so run_v10_vision_review_session() can read it back after mainloop().
        self._reviewed_roles: dict[str, dict[str, Any]] = {}
        self._review_image_path: Path | None = Path(image_path) if image_path is not None else None
        self._review_mirror_roi: dict[str, Any] | None = None
        self._review_result: dict[str, Any] | None = None

        self._build_ui()
        if review_mode:
            self._load_review_capture(str(capture_id or ""), initial_session or {})
        elif self.capture_ids:
            self._load_capture(self.capture_ids[0])
        else:  # pragma: no cover - defensive, should not happen
            messagebox.showerror("No captures", "No capture ids configured in CAPTURE_FEATURE_ROLE_OPTIONS.")

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        top = ttk.Frame(self, padding=6)
        top.pack(side="top", fill="x")

        picker_state = "disabled" if self._review_mode else "normal"
        ttk.Button(top, text="<< Prev", command=self._on_prev_capture, state=picker_state).pack(side="left")
        self.capture_var = tk.StringVar()
        self.capture_combobox = ttk.Combobox(
            top, textvariable=self.capture_var, values=list(self.capture_ids),
            state="disabled" if self._review_mode else "readonly", width=10,
        )
        self.capture_combobox.pack(side="left", padx=4)
        self.capture_combobox.bind("<<ComboboxSelected>>", self._on_capture_selected)
        ttk.Button(top, text="Next >>", command=self._on_next_capture, state=picker_state).pack(side="left")

        self.capture_title_var = tk.StringVar()
        ttk.Label(top, textvariable=self.capture_title_var, font=("", 10, "bold")).pack(side="left", padx=12)

        self.roles_status_var = tk.StringVar()
        ttk.Label(top, textvariable=self.roles_status_var).pack(side="right")

        zoom_bar = ttk.Frame(self, padding=(6, 0, 6, 6))
        zoom_bar.pack(side="top", fill="x")
        ttk.Label(zoom_bar, text="Zoom:").pack(side="left")
        ttk.Button(zoom_bar, text="-", width=3, command=self._on_zoom_out).pack(side="left", padx=(4, 0))
        self.zoom_status_var = tk.StringVar(value="100%")
        ttk.Label(zoom_bar, textvariable=self.zoom_status_var, width=6, anchor="center").pack(
            side="left", padx=4
        )
        ttk.Button(zoom_bar, text="+", width=3, command=self._on_zoom_in).pack(side="left")
        ttk.Button(zoom_bar, text="Fit", command=self._on_zoom_fit).pack(side="left", padx=(6, 0))
        ttk.Label(zoom_bar, text="(mouse wheel also zooms, centered on the cursor)").pack(
            side="left", padx=(10, 0)
        )

        body = ttk.Frame(self)
        body.pack(side="top", fill="both", expand=True)

        canvas_frame = ttk.Frame(body)
        canvas_frame.pack(side="left", fill="both", expand=True)
        canvas_frame.rowconfigure(0, weight=1)
        canvas_frame.columnconfigure(0, weight=1)

        self.image_canvas = tk.Canvas(canvas_frame, background="#202020", highlightthickness=0)
        self.image_canvas.grid(row=0, column=0, sticky="nsew")
        h_scroll = ttk.Scrollbar(canvas_frame, orient="horizontal", command=self.image_canvas.xview)
        h_scroll.grid(row=1, column=0, sticky="ew")
        v_scroll = ttk.Scrollbar(canvas_frame, orient="vertical", command=self.image_canvas.yview)
        v_scroll.grid(row=0, column=1, sticky="ns")
        self.image_canvas.configure(xscrollcommand=h_scroll.set, yscrollcommand=v_scroll.set)

        self.image_canvas.bind("<ButtonPress-1>", self._on_canvas_press)
        self.image_canvas.bind("<B1-Motion>", self._on_canvas_drag)
        self.image_canvas.bind("<ButtonRelease-1>", self._on_canvas_release)
        self.image_canvas.bind("<Button-3>", lambda _event: self._cancel_hand_shape())  # right-click cancels
        self.image_canvas.bind("<Configure>", lambda _event: self._render())
        self.image_canvas.bind("<MouseWheel>", self._on_mouse_wheel)  # Windows / macOS
        self.image_canvas.bind("<Button-4>", lambda _event: self._zoom_step(1))  # Linux scroll up
        self.image_canvas.bind("<Button-5>", lambda _event: self._zoom_step(-1))  # Linux scroll down
        self.bind("<Escape>", lambda _event: self._cancel_hand_shape())

        sidebar = ttk.Frame(body, padding=6, width=360)
        sidebar.pack(side="right", fill="y")
        sidebar.pack_propagate(False)

        mode_frame = ttk.LabelFrame(sidebar, text="Input mode", padding=6)
        mode_frame.pack(side="top", fill="x", pady=(0, 6))
        self.input_mode_var = tk.StringVar(value="roi")
        ttk.Radiobutton(
            mode_frame, text="Draw ROI (auto-detect)", value="roi",
            variable=self.input_mode_var, command=self._on_input_mode_changed,
        ).pack(side="top", anchor="w")
        ttk.Radiobutton(
            mode_frame, text="Hand-drawn shape", value="hand",
            variable=self.input_mode_var, command=self._on_input_mode_changed,
        ).pack(side="top", anchor="w")
        ttk.Radiobutton(
            mode_frame, text="Mirror ROI (side-view boundary)", value="mirror",
            variable=self.input_mode_var, command=self._on_input_mode_changed,
        ).pack(side="top", anchor="w")
        self.hand_hint_var = tk.StringVar()
        ttk.Label(mode_frame, textvariable=self.hand_hint_var, wraplength=320, foreground="#666").pack(
            side="top", anchor="w", pady=(4, 0)
        )

        tool_frame = ttk.LabelFrame(sidebar, text="Shape tool", padding=6)
        tool_frame.pack(side="top", fill="x", pady=(0, 6))
        self.shape_tool_var = tk.StringVar(value="circle")
        self._tool_frame = tool_frame
        self._tool_radios: list[ttk.Radiobutton] = []

        sens_frame = ttk.LabelFrame(sidebar, text="Detection sensitivity", padding=6)
        sens_frame.pack(side="top", fill="x", pady=(0, 6))
        self.geometry_sensitivity_var = tk.DoubleVar(value=DEFAULT_GEOMETRY_SENSITIVITY)
        ttk.Label(sens_frame, text="Circle / line (geometry)").grid(row=0, column=0, sticky="w")
        ttk.Scale(
            sens_frame, from_=0.05, to=1.0, variable=self.geometry_sensitivity_var,
            command=lambda _v: self._on_sensitivity_changed(),
        ).grid(row=0, column=1, sticky="ew")
        self.bright_rectangle_sensitivity_var = tk.DoubleVar(value=DEFAULT_BRIGHT_RECTANGLE_SENSITIVITY)
        ttk.Label(sens_frame, text="Rectangle (laser)").grid(row=1, column=0, sticky="w")
        ttk.Scale(
            sens_frame, from_=0.05, to=1.0, variable=self.bright_rectangle_sensitivity_var,
            command=lambda _v: self._on_sensitivity_changed(),
        ).grid(row=1, column=1, sticky="ew")
        sens_frame.columnconfigure(1, weight=1)

        ttk.Button(sidebar, text="Clear ROIs & shapes", command=self._on_clear_rois).pack(
            side="top", fill="x", pady=(0, 6)
        )

        detected_frame = ttk.LabelFrame(sidebar, text="Detected shapes", padding=6)
        detected_frame.pack(side="top", fill="both", expand=True, pady=(0, 6))
        self.detected_tree = ttk.Treeview(
            detected_frame, columns=("kind", "source", "description", "score"),
            show="headings", height=8, selectmode="browse",
        )
        for column, width in (("kind", 60), ("source", 50), ("description", 155), ("score", 45)):
            self.detected_tree.heading(column, text=column.title())
            self.detected_tree.column(column, width=width, anchor="w")
        self.detected_tree.pack(side="top", fill="both", expand=True)
        self.detected_tree.bind("<<TreeviewSelect>>", self._on_detected_selected)

        role_frame = ttk.LabelFrame(
            sidebar, text="Confirm role" if self._review_mode else "Save as default for role", padding=6
        )
        role_frame.pack(side="top", fill="x")
        self.role_var = tk.StringVar()
        self.role_combobox = ttk.Combobox(role_frame, textvariable=self.role_var, state="readonly")
        self.role_combobox.pack(side="top", fill="x")
        ttk.Button(
            role_frame,
            text="Confirm this role" if self._review_mode else "Save as default",
            command=self._on_confirm_role if self._review_mode else self._on_save_default,
        ).pack(side="top", fill="x", pady=(6, 0))

        if self._review_mode:
            review_actions = ttk.LabelFrame(sidebar, text="Review", padding=6)
            review_actions.pack(side="top", fill="x", pady=(6, 0))
            self.review_status_var = tk.StringVar()
            ttk.Label(review_actions, textvariable=self.review_status_var, wraplength=320).pack(
                side="top", anchor="w"
            )
            ttk.Button(review_actions, text="Submit review", command=self._on_submit_review).pack(
                side="top", fill="x", pady=(6, 2)
            )
            ttk.Button(review_actions, text="Retake image", command=self._on_retake_review).pack(
                side="top", fill="x", pady=2
            )
            ttk.Button(review_actions, text="Cancel review", command=self._on_cancel_review).pack(
                side="top", fill="x", pady=2
            )
            self.skip_coarse_button = ttk.Button(
                review_actions, text="Skip - assume aligned", command=self._on_skip_coarse
            )
            self.skip_coarse_button.pack(side="top", fill="x", pady=2)

        self.status_var = tk.StringVar(value="Draw an ROI to detect shapes.")
        ttk.Label(self, textvariable=self.status_var, padding=4, relief="sunken", anchor="w").pack(
            side="bottom", fill="x"
        )

    def _rebuild_shape_tool_radios(self) -> None:
        for radio in self._tool_radios:
            radio.destroy()
        self._tool_radios = []
        kinds = roi_kinds_for_capture(self._capture_id)
        for kind in kinds:
            radio = ttk.Radiobutton(
                self._tool_frame,
                text=SHAPE_TOOL_LABELS.get(kind, kind),
                value=kind,
                variable=self.shape_tool_var,
                command=self._on_shape_tool_changed,
            )
            radio.pack(side="top", anchor="w")
            self._tool_radios.append(radio)
        if kinds:
            self.shape_tool_var.set(kinds[0])
        self._update_hand_hint()

    def _rebuild_role_options(self, filter_shape_kind: str | None = None) -> None:
        saved = self.defaults.get("capture_defaults", {}).get(self._capture_id, {})
        options = [
            (role, label)
            for role, label in feature_role_options_for_capture(self._capture_id)
            if role != "ignore"
        ]
        if filter_shape_kind is not None:
            options = [
                (role, label) for role, label in options if role_shape_kind(role) == filter_shape_kind
            ]
        self._role_options = options
        display_values = [
            f"{'[saved] ' if role in saved else ''}{label}" for role, label in options
        ]
        self.role_combobox["values"] = display_values
        if display_values and filter_shape_kind is not None:
            self.role_combobox.current(0)
        else:
            self.role_var.set("")

    # ------------------------------------------------------------------
    # Capture navigation
    # ------------------------------------------------------------------

    def _image_for_capture(self, capture_id: str) -> VisionPositionImage | None:
        return next((image for image in self.library.images if image.path.stem == capture_id), None)

    def _load_capture(self, capture_id: str) -> None:
        image = self._image_for_capture(capture_id)
        stand_in_id = None
        if image is None:
            stand_in_id = CAPTURE_IMAGE_FALLBACK.get(capture_id)
            if stand_in_id is not None:
                image = self._image_for_capture(stand_in_id)
        if image is None:
            messagebox.showerror("Image not found", f"No standard-position image found for capture {capture_id}.")
            return
        self._capture_id = capture_id
        self.capture_var.set(capture_id)
        title = CAPTURE_REVIEW_CONTEXT_LABELS.get(capture_id, capture_id)
        if stand_in_id is not None:
            title = f"{title}  [STAND-IN: showing {stand_in_id}'s photo - {capture_id} not yet captured]"
        self.capture_title_var.set(title)
        self._cancel_hand_shape()
        self._rois = []
        self._last_result = None
        self._hand_items = []
        self._auto_items = []
        self._selected_detected_index = None
        self._requested_scale = None  # reset to fit-to-window for each new image

        self._source_gray_image = read_grayscale_image(image.path)
        self._source_photo_image = load_display_photo_image(image.path, self._source_gray_image, master=self)

        self._rebuild_shape_tool_radios()
        self._rebuild_role_options()
        self._rebuild_detected_items()
        self._update_roles_status()
        if stand_in_id is not None:
            self.status_var.set(
                f"Loaded {stand_in_id} as a stand-in for {capture_id} (same camera settings, "
                f"{capture_id} not yet photographed on the machine); defaults still save under {capture_id}."
            )
        else:
            self.status_var.set(f"Loaded {capture_id}; draw an ROI to detect shapes.")
        self._render()

    def _load_review_capture(self, capture_id: str, initial_session: dict[str, Any]) -> None:
        """Review-mode equivalent of _load_capture(): a fixed real image path
        and capture_id (no picker). Prior selected_recognition items are shown
        as candidate shapes only; the operator must explicitly confirm every
        role in the current UI session."""

        if self._review_image_path is None or not self._review_image_path.is_file():
            messagebox.showerror("Image not found", f"Capture image does not exist: {self._review_image_path}")
            return
        self._capture_id = capture_id
        self.capture_title_var.set(CAPTURE_REVIEW_CONTEXT_LABELS.get(capture_id, capture_id))
        self._cancel_hand_shape()
        self._rois = []
        self._last_result = None
        self._hand_items = []
        self._auto_items = []
        self._reviewed_roles = {}
        self._selected_detected_index = None
        self._requested_scale = None
        self._review_mirror_roi = initial_session.get("mirror_roi")

        self._source_gray_image = read_grayscale_image(self._review_image_path)
        self._source_photo_image = load_display_photo_image(
            self._review_image_path, self._source_gray_image, master=self
        )

        for items in (initial_session.get("selected_recognition") or {}).values():
            for item in items or ():
                role = str(item.get("feature_role") or item.get("role") or "").strip()
                shape_kind = str(item.get("shape_kind") or "").strip()
                roi_payload = item.get("roi")
                if not role or role == "ignore" or shape_kind not in ("circle", "line", "rectangle") or not roi_payload:
                    continue
                try:
                    roi = vision_roi_from_dict(roi_payload)
                    shape = vision_shape_from_dict(shape_kind, item.get("shape") or {})
                except (KeyError, TypeError, ValueError):
                    continue
                self._hand_items.append((shape_kind, shape, roi))

        self._rebuild_shape_tool_radios()
        self._rebuild_role_options()
        self._rebuild_detected_items()
        self._update_review_status()
        self.status_var.set(f"Reviewing {capture_id}; confirm or adjust each role, then submit.")
        self._render()

    def _on_prev_capture(self) -> None:
        index = self.capture_ids.index(self._capture_id)
        self._load_capture(self.capture_ids[(index - 1) % len(self.capture_ids)])

    def _on_next_capture(self) -> None:
        index = self.capture_ids.index(self._capture_id)
        self._load_capture(self.capture_ids[(index + 1) % len(self.capture_ids)])

    def _on_capture_selected(self, _event: tk.Event | None = None) -> None:
        capture_id = self.capture_var.get().strip()
        if capture_id and capture_id != self._capture_id:
            self._load_capture(capture_id)

    def _update_roles_status(self) -> None:
        saved = self.defaults.get("capture_defaults", {}).get(self._capture_id, {})
        total = len(feature_role_options_for_capture(self._capture_id)) - 1  # exclude "ignore"
        self.roles_status_var.set(f"roles set: {len(saved)} / {total}")

    # ------------------------------------------------------------------
    # Canvas rendering + coordinate transforms
    # ------------------------------------------------------------------

    def _canvas_viewport_size(self) -> tuple[int, int]:
        width = self.image_canvas.winfo_width()
        height = self.image_canvas.winfo_height()
        if width <= 1 or height <= 1:
            # update_idletasks() alone does not force geometry negotiation
            # before the window has ever been mapped (e.g. right after
            # __init__, or in a test harness that withdraws immediately);
            # update() processes pending geometry events too.
            self.update()
            width = self.image_canvas.winfo_width()
            height = self.image_canvas.winfo_height()
        return max(width, 1), max(height, 1)

    def _image_to_canvas(self, ix: float, iy: float) -> tuple[float, float]:
        x0, y0 = self._display_origin
        return x0 + ix * self._scale, y0 + iy * self._scale

    def _canvas_to_image(self, cx: float, cy: float) -> tuple[float, float]:
        x0, y0 = self._display_origin
        return (cx - x0) / self._scale, (cy - y0) / self._scale

    @staticmethod
    def _display_photo_for_scale(source: tk.PhotoImage, scale: float) -> tuple[tk.PhotoImage, float]:
        """Render one Tk PhotoImage at an integer zoom/subsample nearest ``scale``."""

        if scale >= 1.0:
            zoom = max(1, int(round(scale)))
            return source.zoom(zoom, zoom), float(zoom)
        subsample = max(1, int(round(1.0 / max(scale, 1e-9))))
        return source.subsample(subsample, subsample), 1.0 / subsample

    def _current_fit_scale(self) -> float:
        canvas_width, canvas_height = self._canvas_viewport_size()
        source = self._source_photo_image
        if source is None:
            return 1.0
        return 1.0 / fit_subsample_factor(source.width(), source.height(), canvas_width, canvas_height)

    def _render(self) -> None:
        canvas = self.image_canvas
        if self._source_photo_image is None:
            canvas.delete("all")
            return
        canvas_width, canvas_height = self._canvas_viewport_size()
        source = self._source_photo_image
        fit_scale = self._current_fit_scale()
        requested_scale = (
            fit_scale if self._requested_scale is None else max(fit_scale, min(MAX_VIEW_SCALE, self._requested_scale))
        )
        display, actual_scale = self._display_photo_for_scale(source, requested_scale)
        self._scale = actual_scale

        canvas.delete("all")
        self._display_photo_image = display
        display_width, display_height = display.width(), display.height()
        x = max(0, (canvas_width - display_width) // 2)
        y = max(0, (canvas_height - display_height) // 2)
        self._display_origin = (x, y)
        self._display_size = (display_width, display_height)
        canvas.create_image(x, y, image=display, anchor="nw")
        canvas.configure(
            scrollregion=(0, 0, max(canvas_width, display_width), max(canvas_height, display_height))
        )
        self._draw_saved_defaults()
        self._draw_saved_position_overlays()
        self._draw_rois()
        self._draw_detected_overlay()
        self._draw_reviewed_role_overlays()
        self._draw_mirror_roi()
        self.zoom_status_var.set(f"{actual_scale * 100:.0f}%")

    def _scroll_to_image_point(
        self, image_point: tuple[float, float], canvas_point: tuple[float, float]
    ) -> None:
        canvas_width, canvas_height = self._canvas_viewport_size()
        display_width, display_height = self._display_size
        scroll_width = max(canvas_width, display_width)
        scroll_height = max(canvas_height, display_height)
        image_canvas_x, image_canvas_y = self._image_to_canvas(*image_point)
        target_left = max(0.0, min(image_canvas_x - canvas_point[0], float(max(scroll_width - canvas_width, 0))))
        target_top = max(0.0, min(image_canvas_y - canvas_point[1], float(max(scroll_height - canvas_height, 0))))
        if scroll_width > canvas_width:
            self.image_canvas.xview_moveto(target_left / max(float(scroll_width), 1.0))
        else:
            self.image_canvas.xview_moveto(0.0)
        if scroll_height > canvas_height:
            self.image_canvas.yview_moveto(target_top / max(float(scroll_height), 1.0))
        else:
            self.image_canvas.yview_moveto(0.0)

    def _zoom_levels(self) -> tuple[float, ...]:
        """Discrete scales actually achievable by Tk's integer zoom()/subsample()."""

        fit_scale = self._current_fit_scale()
        levels = {fit_scale, 1.0}
        levels.update(1.0 / denominator for denominator in (10, 8, 6, 5, 4, 3, 2))
        levels.update(float(zoom) for zoom in range(1, int(MAX_VIEW_SCALE) + 1))
        return tuple(sorted(level for level in levels if fit_scale - 1e-9 <= level <= MAX_VIEW_SCALE + 1e-9))

    def _zoom_step(self, direction: int, canvas_point: tuple[float, float] | None = None) -> None:
        """Move exactly one step up/down the discrete zoom-level list.

        Stepping from a multiplicative factor applied to the current scale
        can get stuck between two adjacent discrete levels (e.g. 0.5 * 1.25 =
        0.625, which still rounds back down to the same subsample of 2), so
        each click instead jumps to the next/previous achievable level.
        """

        if self._source_photo_image is None:
            return
        canvas_width, canvas_height = self._canvas_viewport_size()
        if canvas_point is None:
            canvas_point = (canvas_width / 2.0, canvas_height / 2.0)
        anchor_canvas_x = self.image_canvas.canvasx(canvas_point[0])
        anchor_canvas_y = self.image_canvas.canvasy(canvas_point[1])
        anchor_image_point = self._canvas_to_image(anchor_canvas_x, anchor_canvas_y)

        levels = self._zoom_levels()
        current_index = min(range(len(levels)), key=lambda index: abs(levels[index] - self._scale))
        new_index = max(0, min(len(levels) - 1, current_index + direction))
        self._requested_scale = levels[new_index]

        self._render()
        self._scroll_to_image_point(anchor_image_point, canvas_point)

    def _on_zoom_in(self) -> None:
        self._zoom_step(1)

    def _on_zoom_out(self) -> None:
        self._zoom_step(-1)

    def _on_zoom_fit(self) -> None:
        self._requested_scale = None
        self._render()
        self.image_canvas.xview_moveto(0.0)
        self.image_canvas.yview_moveto(0.0)

    def _on_mouse_wheel(self, event: tk.Event) -> None:
        self._zoom_step(1 if event.delta > 0 else -1, canvas_point=(event.x, event.y))

    def _corners_to_canvas_coords(self, corners: Sequence[tuple[float, float]]) -> list[float]:
        coords: list[float] = []
        for point_x, point_y in corners:
            canvas_x, canvas_y = self._image_to_canvas(point_x, point_y)
            coords.extend((canvas_x, canvas_y))
        return coords

    def _draw_rectangle_shape(
        self,
        *,
        corners: Sequence[tuple[float, float]] | None,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        color: str,
        dash: tuple[int, int] | None = None,
    ) -> tuple[float, float]:
        """Draw a (possibly slanted) rectangle; returns a canvas point for a label above it."""

        if corners and len(corners) >= 3:
            coords = self._corners_to_canvas_coords(corners)
            kwargs = {"outline": color, "fill": "", "width": 2}
            if dash is not None:
                kwargs["dash"] = dash
            self.image_canvas.create_polygon(*coords, **kwargs)
            xs = coords[0::2]
            ys = coords[1::2]
            return (sum(xs) / len(xs), min(ys) - 10)
        canvas_x1, canvas_y1 = self._image_to_canvas(x1, y1)
        canvas_x2, canvas_y2 = self._image_to_canvas(x2, y2)
        kwargs = {"outline": color, "width": 2}
        if dash is not None:
            kwargs["dash"] = dash
        self.image_canvas.create_rectangle(canvas_x1, canvas_y1, canvas_x2, canvas_y2, **kwargs)
        return ((canvas_x1 + canvas_x2) / 2, canvas_y1 - 10)

    def _draw_saved_defaults(self) -> None:
        saved = self.defaults.get("capture_defaults", {}).get(self._capture_id, {})
        for role, entry in saved.items():
            shape = entry.get("shape", {})
            kind = entry.get("shape_kind")
            label = feature_role_display_label(role, self._capture_id)
            try:
                if kind == "circle":
                    x, y = self._image_to_canvas(shape["x"], shape["y"])
                    r = float(shape["radius"]) * self._scale
                    self.image_canvas.create_oval(
                        x - r, y - r, x + r, y + r, outline=SAVED_DEFAULT_COLOR, dash=(4, 3), width=2
                    )
                    self.image_canvas.create_text(
                        x, y - r - 10, text=label, fill=SAVED_DEFAULT_COLOR, font=("", 8)
                    )
                elif kind == "line":
                    x1, y1 = self._image_to_canvas(shape["x1"], shape["y1"])
                    x2, y2 = self._image_to_canvas(shape["x2"], shape["y2"])
                    self.image_canvas.create_line(x1, y1, x2, y2, fill=SAVED_DEFAULT_COLOR, dash=(4, 3), width=2)
                    self.image_canvas.create_text(
                        (x1 + x2) / 2, (y1 + y2) / 2 - 10, text=label, fill=SAVED_DEFAULT_COLOR, font=("", 8)
                    )
                elif kind == "rectangle":
                    corners = shape.get("corners")
                    corner_points = (
                        [(corner["x"], corner["y"]) for corner in corners] if corners else None
                    )
                    label_x, label_y = self._draw_rectangle_shape(
                        corners=corner_points,
                        x1=shape["x1"], y1=shape["y1"], x2=shape["x2"], y2=shape["y2"],
                        color=SAVED_DEFAULT_COLOR, dash=(4, 3),
                    )
                    self.image_canvas.create_text(
                        label_x, label_y, text=label, fill=SAVED_DEFAULT_COLOR, font=("", 8)
                    )
            except (KeyError, TypeError, ZeroDivisionError):  # pragma: no cover - defensive
                continue

    def _draw_saved_position_overlays(self) -> None:
        for entry in self._saved_position_overlay_entries_for_current_capture():
            role = str(entry.get("role") or "").strip()
            shape = entry.get("shape", {})
            kind = entry.get("shape_kind")
            reference = entry.get("reference") or {}
            label = self._saved_position_overlay_label(role, entry, reference)
            try:
                if kind == "circle":
                    x, y = self._image_to_canvas(shape["x"], shape["y"])
                    r = float(shape["radius"]) * self._scale
                    self.image_canvas.create_oval(
                        x - r, y - r, x + r, y + r,
                        outline=SAVED_POSITION_REFERENCE_COLOR,
                        dash=(2, 4),
                        width=2,
                    )
                    self.image_canvas.create_text(
                        x, y + r + 12, text=label, fill=SAVED_POSITION_REFERENCE_COLOR, font=("", 8)
                    )
                elif kind == "line":
                    x1, y1 = self._image_to_canvas(shape["x1"], shape["y1"])
                    x2, y2 = self._image_to_canvas(shape["x2"], shape["y2"])
                    self.image_canvas.create_line(
                        x1, y1, x2, y2, fill=SAVED_POSITION_REFERENCE_COLOR, dash=(2, 4), width=2
                    )
                    self.image_canvas.create_text(
                        (x1 + x2) / 2,
                        (y1 + y2) / 2 + 12,
                        text=label,
                        fill=SAVED_POSITION_REFERENCE_COLOR,
                        font=("", 8),
                    )
                elif kind == "rectangle":
                    corners = shape.get("corners")
                    corner_points = (
                        [(corner["x"], corner["y"]) for corner in corners] if corners else None
                    )
                    label_x, label_y = self._draw_rectangle_shape(
                        corners=corner_points,
                        x1=shape["x1"], y1=shape["y1"], x2=shape["x2"], y2=shape["y2"],
                        color=SAVED_POSITION_REFERENCE_COLOR, dash=(2, 4),
                    )
                    self.image_canvas.create_text(
                        label_x, label_y + 22, text=label, fill=SAVED_POSITION_REFERENCE_COLOR, font=("", 8)
                    )
            except (KeyError, TypeError, ValueError, ZeroDivisionError):  # pragma: no cover - defensive
                continue

    def _saved_position_overlay_entries_for_current_capture(self) -> list[dict[str, Any]]:
        self.saved_position_overlays = saved_position_overlay_entries(
            self.defaults,
            self.saved_position_references,
        )
        return list(self.saved_position_overlays.get(self._capture_id, []))

    def _saved_position_overlay_label(
        self,
        role: str,
        entry: dict[str, Any],
        reference: dict[str, Any],
    ) -> str:
        role_label = feature_role_display_label(role, self._capture_id)
        label = f"saved {role_label}"
        copy_number = reference.get("to_copy_number")
        if copy_number is not None:
            label = f"{label} c{int(copy_number):03d}"
        return label

    def _draw_reviewed_role_overlays(self) -> None:
        if not self._reviewed_roles:
            return
        for role, entry in self._reviewed_roles.items():
            kind = entry.get("shape_kind")
            shape = entry.get("shape")
            label = f"reviewed {feature_role_display_label(role, self._capture_id)}"
            try:
                if kind == "circle":
                    x, y = self._image_to_canvas(shape.x, shape.y)
                    r = float(shape.radius) * self._scale
                    self.image_canvas.create_oval(
                        x - r, y - r, x + r, y + r,
                        outline=REVIEWED_ROLE_COLOR,
                        dash=(2, 4),
                        width=2,
                    )
                    self.image_canvas.create_text(
                        x, y + r + 12, text=label, fill=REVIEWED_ROLE_COLOR, font=("", 8)
                    )
                elif kind == "line":
                    x1, y1 = self._image_to_canvas(shape.x1, shape.y1)
                    x2, y2 = self._image_to_canvas(shape.x2, shape.y2)
                    self.image_canvas.create_line(
                        x1, y1, x2, y2, fill=REVIEWED_ROLE_COLOR, dash=(2, 4), width=2
                    )
                    self.image_canvas.create_text(
                        (x1 + x2) / 2,
                        (y1 + y2) / 2 + 12,
                        text=label,
                        fill=REVIEWED_ROLE_COLOR,
                        font=("", 8),
                    )
                elif kind == "rectangle":
                    label_x, label_y = self._draw_rectangle_shape(
                        corners=shape.corners or None,
                        x1=shape.x1, y1=shape.y1, x2=shape.x2, y2=shape.y2,
                        color=REVIEWED_ROLE_COLOR, dash=(2, 4),
                    )
                    self.image_canvas.create_text(
                        label_x, label_y + 22, text=label, fill=REVIEWED_ROLE_COLOR, font=("", 8)
                    )
            except (AttributeError, TypeError, ValueError, ZeroDivisionError):  # pragma: no cover - defensive
                continue

    def _draw_mirror_roi(self) -> None:
        roi = self._review_mirror_roi
        if not roi:
            return
        try:
            label_x, label_y = self._draw_rectangle_shape(
                corners=None,
                x1=float(roi["x1"]), y1=float(roi["y1"]), x2=float(roi["x2"]), y2=float(roi["y2"]),
                color=MIRROR_ROI_COLOR,
                dash=(4, 3),
            )
        except (KeyError, TypeError, ValueError):  # pragma: no cover - defensive
            return
        self.image_canvas.create_text(
            label_x, label_y, text="mirror ROI", fill=MIRROR_ROI_COLOR, font=("", 8)
        )

    def _draw_rois(self) -> None:
        for roi in self._rois:
            normalized = roi.normalized
            x1, y1 = self._image_to_canvas(normalized.x1, normalized.y1)
            x2, y2 = self._image_to_canvas(normalized.x2, normalized.y2)
            color = ROI_COLORS.get(normalized.kind, "#ffffff")
            if normalized.kind == "circle":
                self.image_canvas.create_oval(x1, y1, x2, y2, outline=color, width=2)
            else:
                self.image_canvas.create_rectangle(x1, y1, x2, y2, outline=color, width=2)

    def _draw_detected_overlay(self) -> None:
        for index, (kind, shape) in enumerate(self._detected_items):
            color = SELECTED_COLOR if index == self._selected_detected_index else DETECTED_COLOR
            if kind == "circle":
                x, y = self._image_to_canvas(shape.x, shape.y)
                r = shape.radius * self._scale
                self.image_canvas.create_oval(x - r, y - r, x + r, y + r, outline=color, width=2)
            elif kind == "line":
                x1, y1 = self._image_to_canvas(shape.x1, shape.y1)
                x2, y2 = self._image_to_canvas(shape.x2, shape.y2)
                self.image_canvas.create_line(x1, y1, x2, y2, fill=color, width=2)
            elif kind == "rectangle":
                self._draw_rectangle_shape(
                    corners=shape.corners or None,
                    x1=shape.x1, y1=shape.y1, x2=shape.x2, y2=shape.y2,
                    color=color,
                )

    # ------------------------------------------------------------------
    # ROI drawing
    # ------------------------------------------------------------------

    def _on_canvas_press(self, event: tk.Event) -> None:
        if self._source_photo_image is None:
            return
        mode = self.input_mode_var.get()
        if mode == "hand":
            self._on_hand_press(event)
            return
        if mode == "mirror":
            self._on_mirror_press(event)
            return
        canvas_x = self.image_canvas.canvasx(event.x)
        canvas_y = self.image_canvas.canvasy(event.y)
        self._drag_start_image = self._canvas_to_image(canvas_x, canvas_y)
        color = ROI_COLORS.get(self.shape_tool_var.get(), "#ffffff")
        self._drag_preview_item = self.image_canvas.create_rectangle(
            canvas_x, canvas_y, canvas_x, canvas_y, outline=color, dash=(4, 3), width=2
        )

    def _on_canvas_drag(self, event: tk.Event) -> None:
        mode = self.input_mode_var.get()
        if mode == "hand":
            self._on_hand_drag(event)
            return
        if mode == "mirror":
            self._on_mirror_drag(event)
            return
        if self._drag_start_image is None or self._drag_preview_item is None:
            return
        canvas_x = self.image_canvas.canvasx(event.x)
        canvas_y = self.image_canvas.canvasy(event.y)
        start_x, start_y = self._image_to_canvas(*self._drag_start_image)
        self.image_canvas.coords(self._drag_preview_item, start_x, start_y, canvas_x, canvas_y)

    def _on_canvas_release(self, event: tk.Event) -> None:
        mode = self.input_mode_var.get()
        if mode == "hand":
            self._on_hand_release(event)
            return
        if mode == "mirror":
            self._on_mirror_release(event)
            return
        if self._drag_start_image is None:
            return
        canvas_x = self.image_canvas.canvasx(event.x)
        canvas_y = self.image_canvas.canvasy(event.y)
        image_x, image_y = self._canvas_to_image(canvas_x, canvas_y)
        start_x, start_y = self._drag_start_image
        if self._drag_preview_item is not None:
            self.image_canvas.delete(self._drag_preview_item)
            self._drag_preview_item = None
        self._drag_start_image = None

        roi = VisionROI(kind=self.shape_tool_var.get(), x1=start_x, y1=start_y, x2=image_x, y2=image_y).normalized
        if roi.width < 3.0 or roi.height < 3.0:
            return
        self._rois.append(roi)
        self._run_recognition()
        self._render()

    def _on_mirror_press(self, event: tk.Event) -> None:
        canvas_x = self.image_canvas.canvasx(event.x)
        canvas_y = self.image_canvas.canvasy(event.y)
        self._drag_start_image = self._canvas_to_image(canvas_x, canvas_y)
        self._drag_preview_item = self.image_canvas.create_rectangle(
            canvas_x, canvas_y, canvas_x, canvas_y,
            outline=MIRROR_ROI_COLOR,
            dash=(4, 3),
            width=2,
        )

    def _on_mirror_drag(self, event: tk.Event) -> None:
        if self._drag_start_image is None or self._drag_preview_item is None:
            return
        canvas_x = self.image_canvas.canvasx(event.x)
        canvas_y = self.image_canvas.canvasy(event.y)
        start_x, start_y = self._image_to_canvas(*self._drag_start_image)
        self.image_canvas.coords(self._drag_preview_item, start_x, start_y, canvas_x, canvas_y)

    def _on_mirror_release(self, event: tk.Event) -> None:
        if self._drag_start_image is None:
            return
        canvas_x = self.image_canvas.canvasx(event.x)
        canvas_y = self.image_canvas.canvasy(event.y)
        image_x, image_y = self._canvas_to_image(canvas_x, canvas_y)
        start_x, start_y = self._drag_start_image
        if self._drag_preview_item is not None:
            self.image_canvas.delete(self._drag_preview_item)
            self._drag_preview_item = None
        self._drag_start_image = None

        x1, x2 = sorted((start_x, image_x))
        y1, y2 = sorted((start_y, image_y))
        if (x2 - x1) < 3.0 or (y2 - y1) < 3.0:
            return
        self._review_mirror_roi = {
            "x1": x1, "y1": y1, "x2": x2, "y2": y2,
            "source": "reviewed_mirror_roi",
        }
        self.status_var.set(f"Mirror ROI set for {self._capture_id}.")
        if self._review_mode:
            self._update_review_status()
        self._render()

    def _on_clear_rois(self) -> None:
        self._cancel_hand_shape()
        self._rois = []
        self._last_result = None
        self._hand_items = []
        self._auto_items = []
        self._selected_detected_index = None
        self._rebuild_detected_items()
        self._rebuild_role_options()
        self.status_var.set("ROIs and shapes cleared.")
        self._render()

    def _on_sensitivity_changed(self) -> None:
        if self._rois:
            self._run_recognition()
            self._render()

    # ------------------------------------------------------------------
    # Hand-drawn shapes (alternative to ROI + auto-detect)
    # ------------------------------------------------------------------

    def _on_input_mode_changed(self) -> None:
        self._cancel_hand_shape()
        self._update_hand_hint()

    def _on_shape_tool_changed(self) -> None:
        self._cancel_hand_shape()
        self._update_hand_hint()

    def _update_hand_hint(self) -> None:
        mode = self.input_mode_var.get()
        if mode == "hand":
            self.hand_hint_var.set(self._hand_mode_hint_text())
        elif mode == "mirror":
            required = capture_requires_mirror_roi(self._capture_id)
            suffix = (
                " Required for this side-view capture."
                if required
                else " Not required for this capture."
            )
            self.hand_hint_var.set(
                "Click-drag a rectangle around the mirrored side-view region." + suffix
            )
        else:
            self.hand_hint_var.set("")

    def _hand_mode_hint_text(self) -> str:
        kind = self.shape_tool_var.get()
        if kind == "circle":
            return "Click the ball center, drag to its edge, release to set the circle."
        if kind == "edges":
            return "Click-drag from one trench line endpoint to the other."
        if kind == "rectangle":
            return "Click all 4 corners in order (supports a slanted rectangle); right-click or Esc to cancel."
        return ""

    def _cancel_hand_shape(self) -> None:
        for item in self._hand_preview_items:
            self.image_canvas.delete(item)
        self._hand_preview_items = []
        self._hand_click_points = []
        if self._drag_preview_item is not None:
            self.image_canvas.delete(self._drag_preview_item)
            self._drag_preview_item = None
        self._hand_drag_start = None
        self._drag_start_image = None

    def _render_hand_click_preview(self) -> None:
        for item in self._hand_preview_items:
            self.image_canvas.delete(item)
        self._hand_preview_items = []
        if not self._hand_click_points:
            return
        color = ROI_COLORS.get("rectangle", "#ffffff")
        canvas_points = [self._image_to_canvas(x, y) for x, y in self._hand_click_points]
        for canvas_x, canvas_y in canvas_points:
            self._hand_preview_items.append(
                self.image_canvas.create_oval(
                    canvas_x - 4, canvas_y - 4, canvas_x + 4, canvas_y + 4, outline=color, width=2
                )
            )
        if len(canvas_points) >= 2:
            flat = [coordinate for point in canvas_points for coordinate in point]
            self._hand_preview_items.append(
                self.image_canvas.create_line(*flat, fill=color, dash=(2, 2), width=2)
            )

    def _on_hand_press(self, event: tk.Event) -> None:
        canvas_x = self.image_canvas.canvasx(event.x)
        canvas_y = self.image_canvas.canvasy(event.y)
        image_point = self._canvas_to_image(canvas_x, canvas_y)
        kind = self.shape_tool_var.get()

        if kind == "rectangle":
            self._hand_click_points.append(image_point)
            self._render_hand_click_preview()
            if len(self._hand_click_points) >= 4:
                self._finalize_hand_rectangle()
            return

        self._hand_drag_start = image_point
        color = ROI_COLORS.get(kind, "#ffffff")
        if kind == "circle":
            self._drag_preview_item = self.image_canvas.create_oval(
                canvas_x, canvas_y, canvas_x, canvas_y, outline=color, dash=(2, 2), width=2
            )
        else:  # "edges" -> hand-drawn line
            self._drag_preview_item = self.image_canvas.create_line(
                canvas_x, canvas_y, canvas_x, canvas_y, fill=color, dash=(2, 2), width=2
            )

    def _on_hand_drag(self, event: tk.Event) -> None:
        if self.shape_tool_var.get() == "rectangle":
            return  # rectangle corners are accumulated by clicks, not drag
        if self._hand_drag_start is None or self._drag_preview_item is None:
            return
        canvas_x = self.image_canvas.canvasx(event.x)
        canvas_y = self.image_canvas.canvasy(event.y)
        start_x, start_y = self._image_to_canvas(*self._hand_drag_start)
        if self.shape_tool_var.get() == "circle":
            radius = math.hypot(canvas_x - start_x, canvas_y - start_y)
            self.image_canvas.coords(
                self._drag_preview_item, start_x - radius, start_y - radius, start_x + radius, start_y + radius
            )
        else:
            self.image_canvas.coords(self._drag_preview_item, start_x, start_y, canvas_x, canvas_y)

    def _on_hand_release(self, event: tk.Event) -> None:
        if self.shape_tool_var.get() == "rectangle":
            return  # finalized incrementally in _on_hand_press, not on release
        if self._hand_drag_start is None:
            return
        canvas_x = self.image_canvas.canvasx(event.x)
        canvas_y = self.image_canvas.canvasy(event.y)
        image_x, image_y = self._canvas_to_image(canvas_x, canvas_y)
        start_x, start_y = self._hand_drag_start
        if self._drag_preview_item is not None:
            self.image_canvas.delete(self._drag_preview_item)
            self._drag_preview_item = None
        self._hand_drag_start = None

        kind = self.shape_tool_var.get()
        if kind == "circle":
            radius = math.hypot(image_x - start_x, image_y - start_y)
            if radius < 3.0:
                return
            shape = VisionCircle(x=start_x, y=start_y, radius=radius, score=1.0, label="hand-drawn circle")
            roi = VisionROI(
                kind="circle", x1=start_x - radius, y1=start_y - radius, x2=start_x + radius, y2=start_y + radius,
            )
            self._append_hand_shape("circle", shape, roi)
        else:  # "edges" -> line
            if math.hypot(image_x - start_x, image_y - start_y) < 3.0:
                return
            shape = VisionLine(x1=start_x, y1=start_y, x2=image_x, y2=image_y, score=1.0, label="hand-drawn line")
            margin = 10.0
            roi = VisionROI(
                kind="edges",
                x1=min(start_x, image_x) - margin, y1=min(start_y, image_y) - margin,
                x2=max(start_x, image_x) + margin, y2=max(start_y, image_y) + margin,
            )
            self._append_hand_shape("line", shape, roi)

    def _finalize_hand_rectangle(self) -> None:
        corners = tuple(self._hand_click_points)
        self._cancel_hand_shape()
        xs = [corner[0] for corner in corners]
        ys = [corner[1] for corner in corners]
        shape = VisionRectangle(
            x1=min(xs), y1=min(ys), x2=max(xs), y2=max(ys),
            missing_side=None, score=1.0, label="hand-drawn rectangle", corners=corners,
        )
        margin = 10.0
        roi = VisionROI(
            kind="rectangle",
            x1=min(xs) - margin, y1=min(ys) - margin, x2=max(xs) + margin, y2=max(ys) + margin,
        )
        self._append_hand_shape("rectangle", shape, roi)

    def _append_hand_shape(self, kind: str, shape: Any, roi: VisionROI) -> None:
        self._hand_items.append((kind, shape, roi))
        self._rebuild_detected_items()
        index = len(self._hand_items) - 1
        self._selected_detected_index = index
        self.detected_tree.selection_set(str(index))
        self._rebuild_role_options(filter_shape_kind=kind)
        self.status_var.set(f"Hand-drawn {kind} added; pick a role and save, or draw another shape.")
        self._render()

    def _rebuild_detected_items(self) -> None:
        self._detected_items = [(kind, shape) for kind, shape, _roi in self._hand_items] + self._auto_items
        self._item_rois = {index: roi for index, (_kind, _shape, roi) in enumerate(self._hand_items)}
        self._item_sources = {index: "hand_drawn" for index in range(len(self._hand_items))}
        self._populate_detected_list()

    # ------------------------------------------------------------------
    # Detection
    # ------------------------------------------------------------------

    def _run_recognition(self) -> None:
        if self._source_gray_image is None or not self._rois:
            self._last_result = None
            self._auto_items = []
            self._selected_detected_index = None
            self._rebuild_detected_items()
            return

        rois = tuple(self._rois)
        if self._capture_id in COARSE_TOP_CAPTURE_IDS:
            # recognize_coarse_top_ball only ever looks for the ball circle
            # (with lower-mirror rejection) and ignores everything else, so
            # a laser_reference rectangle ROI at these captures needs its own
            # generic detection pass, merged alongside the coarse-ball result.
            circle_rois = tuple(roi for roi in rois if roi.kind == "circle")
            other_rois = tuple(roi for roi in rois if roi.kind != "circle")
            coarse_result = (
                recognize_coarse_top_ball(self._source_gray_image, circle_rois, self._capture_id)
                if circle_rois else None
            )
            generic_result = (
                recognize_shapes(
                    self._source_gray_image,
                    DEFAULT_GEOMETRY_RECOGNIZER_NAME,
                    other_rois,
                    geometry_sensitivity=clamp_geometry_sensitivity(self.geometry_sensitivity_var.get()),
                    bright_rectangle_sensitivity=clamp_bright_rectangle_sensitivity(
                        self.bright_rectangle_sensitivity_var.get()
                    ),
                    silhouette_algorithm_name=None,
                    silhouette_sensitivity=None,
                )
                if other_rois else None
            )
            result = _merge_recognition_results(coarse_result, generic_result)
        else:
            result = recognize_shapes(
                self._source_gray_image,
                DEFAULT_GEOMETRY_RECOGNIZER_NAME,
                rois,
                geometry_sensitivity=clamp_geometry_sensitivity(self.geometry_sensitivity_var.get()),
                bright_rectangle_sensitivity=clamp_bright_rectangle_sensitivity(
                    self.bright_rectangle_sensitivity_var.get()
                ),
                silhouette_algorithm_name=None,
                silhouette_sensitivity=None,
            )

        if self._capture_id in {
            "2.1.1", "2.2.1", "2.2.2", "2.3.1",
            "4.1.1", "4.2.1", "4.2.2", "4.3.1",
        }:
            # Restrict to edges-kind ROIs only. detect_side_trench_ruler_lines
            # just uses the combined bounding box of whatever it's given, with
            # no kind filtering of its own; at a single-role capture like
            # 2.2.2 the ball's circle ROI is always nested inside the trench
            # edges ROI so this is a no-op there, but at a dual-view capture
            # like 2.3.1 a lone Rectangle ROI (laser, unrelated top region)
            # would otherwise get treated as the trench search box and its
            # own top/bottom edges reported back as fake trench lines.
            edges_rois = tuple(roi for roi in rois if roi.kind in {"edges", "box"})
            trench_lines = detect_side_trench_ruler_lines(self._source_gray_image, edges_rois)
            if trench_lines:
                result = VisionRecognitionResult(
                    algorithm_name=f"{result.algorithm_name}+two_line_trench_ruler",
                    display_name=f"{result.display_name} + two-line trench ruler",
                    lines=tuple(trench_lines) + result.lines,
                    intersections=result.intersections,
                    circles=result.circles,
                    rectangles=result.rectangles,
                    semicircles=result.semicircles,
                    silhouettes=result.silhouettes,
                    message=(
                        f"{result.message}; proposed physical trench floor and top lines "
                        "for the reviewed 300 um mirror ruler"
                    ),
                )

        self._last_result = result
        self._auto_items = (
            [("circle", circle) for circle in result.circles]
            + [("line", line) for line in result.lines]
            + [("rectangle", rectangle) for rectangle in result.rectangles]
        )
        self._selected_detected_index = None
        self._rebuild_detected_items()
        self.status_var.set(result.message)

    def _populate_detected_list(self) -> None:
        tree = self.detected_tree
        tree.delete(*tree.get_children())
        for index, (kind, shape) in enumerate(self._detected_items):
            source_label = "hand" if index < len(self._hand_items) else "auto"
            tree.insert(
                "", "end", iid=str(index),
                values=(kind, source_label, self._describe_shape(kind, shape), f"{shape.score:.1f}"),
            )

    @staticmethod
    def _describe_shape(kind: str, shape: Any) -> str:
        if kind == "circle":
            return f"({shape.x:.1f}, {shape.y:.1f}) r={shape.radius:.1f}"
        if kind in {"line", "rectangle"}:
            return f"({shape.x1:.1f},{shape.y1:.1f})-({shape.x2:.1f},{shape.y2:.1f})"
        return ""

    def _on_detected_selected(self, _event: tk.Event | None = None) -> None:
        selection = self.detected_tree.selection()
        if not selection:
            self._selected_detected_index = None
            self._rebuild_role_options()
            self._render()
            return
        index = int(selection[0])
        self._selected_detected_index = index
        kind, _shape = self._detected_items[index]
        self._rebuild_role_options(filter_shape_kind=kind)
        self._render()

    def _roi_for_shape(self, kind: str, shape: Any) -> VisionROI | None:
        wanted_kinds = {"edges", "box"} if kind == "line" else {roi_kind_for_shape_kind(kind)}
        point_x, point_y = _shape_representative_point(kind, shape)
        candidates = [roi for roi in self._rois if roi.kind in wanted_kinds]
        for roi in candidates:
            normalized = roi.normalized
            if (
                normalized.x1 - 1 <= point_x <= normalized.x2 + 1
                and normalized.y1 - 1 <= point_y <= normalized.y2 + 1
            ):
                return roi
        return candidates[-1] if candidates else None

    # ------------------------------------------------------------------
    # Saving defaults
    # ------------------------------------------------------------------

    def _on_save_default(self) -> None:
        if self._selected_detected_index is None:
            messagebox.showwarning("No shape selected", "Select a detected shape first.")
            return
        role_choice_index = self.role_combobox.current()
        if role_choice_index < 0 or role_choice_index >= len(self._role_options):
            messagebox.showwarning("No role selected", "Select a role for this shape.")
            return
        role, role_label = self._role_options[role_choice_index]
        kind, shape = self._detected_items[self._selected_detected_index]
        expected_kind = role_shape_kind(role)
        if expected_kind != kind:
            messagebox.showerror(
                "Role/shape mismatch",
                f"{role_label} expects a {expected_kind}, but the selected detection is a {kind}.",
            )
            return
        roi = self._item_rois.get(self._selected_detected_index) or self._roi_for_shape(kind, shape)
        if roi is None:
            messagebox.showerror("No matching ROI", "Could not determine which drawn ROI produced this detection.")
            return

        saved = self.defaults.get("capture_defaults", {}).get(self._capture_id, {})
        if role in saved and not messagebox.askyesno(
            "Replace default?", f"{role_label} already has a saved default for {self._capture_id}. Replace it?"
        ):
            return

        source = self._item_sources.get(
            self._selected_detected_index,
            self._last_result.algorithm_name if self._last_result is not None else "unknown",
        )
        save_role_default(
            self.defaults,
            capture_id=self._capture_id,
            role=role,
            roi=roi,
            shape_kind=kind,
            shape=shape,
            source=source,
        )
        self._rebuild_role_options(filter_shape_kind=kind)
        self._update_roles_status()
        self.status_var.set(f"Saved default for {role} at {self._capture_id}")
        self._render()

    # ------------------------------------------------------------------
    # Review mode: confirm/submit/cancel/skip
    # ------------------------------------------------------------------

    def _update_review_status(self) -> None:
        required = [role for role, _label in feature_role_options_for_capture(self._capture_id) if role != "ignore"]
        done = sum(1 for role in required if role in self._reviewed_roles)
        status = f"roles confirmed: {done} / {len(required)}"
        if capture_requires_mirror_roi(self._capture_id):
            status += " | mirror ROI: SET" if self._review_mirror_roi else " | mirror ROI: NOT SET"
        self.review_status_var.set(status)
        if self._capture_id in COARSE_TOP_CAPTURE_IDS:
            self.skip_coarse_button.state(["!disabled"])
        else:
            self.skip_coarse_button.state(["disabled"])

    def _on_confirm_role(self) -> None:
        if self._selected_detected_index is None:
            messagebox.showwarning("No shape selected", "Select a detected shape first.")
            return
        role_choice_index = self.role_combobox.current()
        if role_choice_index < 0 or role_choice_index >= len(self._role_options):
            messagebox.showwarning("No role selected", "Select a role for this shape.")
            return
        role, role_label = self._role_options[role_choice_index]
        kind, shape = self._detected_items[self._selected_detected_index]
        expected_kind = role_shape_kind(role)
        if expected_kind != kind:
            messagebox.showerror(
                "Role/shape mismatch",
                f"{role_label} expects a {expected_kind}, but the selected detection is a {kind}.",
            )
            return
        roi = self._item_rois.get(self._selected_detected_index) or self._roi_for_shape(kind, shape)
        if roi is None:
            messagebox.showerror("No matching ROI", "Could not determine which drawn ROI produced this detection.")
            return
        source = self._item_sources.get(
            self._selected_detected_index,
            self._last_result.algorithm_name if self._last_result is not None else "unknown",
        )
        self._reviewed_roles[role] = {"shape_kind": kind, "shape": shape, "roi": roi, "source": source}
        self._update_review_status()
        self.status_var.set(f"Confirmed {role} for {self._capture_id}")
        self._render()

    def _selected_recognition_payload(self) -> dict[str, Any]:
        items = []
        for index, (role, entry) in enumerate(self._reviewed_roles.items(), start=1):
            kind = entry["shape_kind"]
            shape = entry["shape"]
            if kind == "circle":
                shape_payload = vision_circle_to_dict(shape)
            elif kind == "line":
                shape_payload = vision_line_to_dict(shape)
            else:
                shape_payload = vision_rectangle_to_dict(shape)
            items.append(
                {
                    "shape_kind": kind,
                    "feature_role": role,
                    "selection_index": index,
                    "source": entry["source"],
                    "roi": vision_roi_to_dict(entry["roi"]),
                    "shape": shape_payload,
                }
            )
        return {"roi_1": items} if items else {}

    def _image_dimensions_px(self) -> dict[str, int] | None:
        if self._source_gray_image is None:
            return None
        return {
            "image_width_px": int(self._source_gray_image.shape[1]),
            "image_height_px": int(self._source_gray_image.shape[0]),
        }

    def _finish_review(self, payload: dict[str, Any]) -> None:
        self._review_result = payload
        self.quit()

    def _on_submit_review(self) -> None:
        required = [role for role, _label in feature_role_options_for_capture(self._capture_id) if role != "ignore"]
        missing = [role for role in required if role not in self._reviewed_roles]
        if missing and not messagebox.askyesno(
            "Roles not confirmed",
            f"{len(missing)} role(s) not yet confirmed for {self._capture_id}: {', '.join(missing)}. Submit anyway?",
        ):
            return
        if (
            not self._review_mirror_roi
            and capture_requires_mirror_roi(self._capture_id)
            and not messagebox.askyesno(
                "Mirror ROI not set",
                f"No mirror ROI has been drawn for {self._capture_id}. Submit anyway?",
            )
        ):
            return
        payload = vision_session_payload(
            image_path=self._review_image_path,
            rois=list(self._rois),
            result=self._last_result,
            status=f"Vision review submitted for {self._capture_id}",
            ok=True,
            selected_recognition=self._selected_recognition_payload(),
            capture_id=self._capture_id,
            mirror_roi=self._review_mirror_roi,
            image_dimensions_px=self._image_dimensions_px(),
        )
        self._finish_review(payload)

    def _on_retake_review(self) -> None:
        payload = vision_session_payload(
            image_path=self._review_image_path,
            rois=(),
            result=None,
            status=f"Retake requested for {self._capture_id}; no memory update is allowed",
            ok=True,
            capture_id=self._capture_id,
            action="vision_lab_retake_requested",
        )
        payload["retake_requested"] = True
        self._finish_review(payload)

    def _on_cancel_review(self) -> None:
        payload = vision_session_payload(
            image_path=self._review_image_path,
            rois=(),
            result=None,
            status=f"Vision review cancelled for {self._capture_id}; no memory update is allowed",
            ok=False,
            capture_id=self._capture_id,
            action="vision_lab_cancelled",
        )
        self._finish_review(payload)

    def _on_skip_coarse(self) -> None:
        if self._capture_id not in COARSE_TOP_CAPTURE_IDS:
            messagebox.showwarning(
                "Not a coarse capture", "Assume-aligned skip is only available for the coarse top captures."
            )
            return
        if not messagebox.askyesno(
            "Assume aligned?",
            f"Skip review for {self._capture_id} and assume the current position is already aligned?",
        ):
            return
        payload = coarse_skip_session_payload(
            image_path=self._review_image_path,
            capture_id=self._capture_id,
            image_dimensions_px=self._image_dimensions_px(),
        )
        self._finish_review(payload)


def run_v10_vision_review_session(
    image_path: str | Path,
    *,
    roi_output_path: str | Path | None = None,
    result_output_path: str | Path | None = None,
    initial_session: dict[str, Any] | None = None,
    capture_id: str | None = None,
) -> dict[str, Any]:
    """Review one v10 capture using VisionRoleSetter's zoom/hand-draw UI.

    Same contract as vision_recognition_lab.run_vision_recognition_lab_session()
    (the operator-facing review this replaces): loads the real captured image,
    lets the operator confirm or adjust each required role, and returns a
    vision_session_payload()-shaped dict - review_and_record_capture() needs
    no changes to consume it.
    """

    source_path = Path(image_path)
    if not source_path.is_file():
        raise FileNotFoundError(f"captured image does not exist: {source_path}")

    app = VisionRoleSetter(
        review_mode=True,
        image_path=source_path,
        capture_id=capture_id,
        initial_session=initial_session,
    )
    app.protocol("WM_DELETE_WINDOW", app._on_cancel_review)  # pylint: disable=protected-access
    try:
        app.mainloop()
        payload = app._review_result  # pylint: disable=protected-access
        if payload is None:
            payload = vision_session_payload(
                image_path=source_path,
                rois=(),
                result=None,
                status="Vision review ended without a submit/cancel decision",
                ok=False,
                capture_id=capture_id,
                action="vision_lab_cancelled",
            )
        if roi_output_path is not None:
            roi_payload = {
                "schema_version": payload["schema_version"],
                "image_path": payload["image_path"],
                "roi_count": payload.get("roi_count", 0),
                "rois": payload.get("rois", []),
            }
            payload["roi_output_path"] = _write_json(roi_output_path, roi_payload)
        if result_output_path is not None:
            payload["result_output_path"] = str(Path(result_output_path))
            _write_json(result_output_path, payload)
        return payload
    finally:
        try:
            app.destroy()
        except tk.TclError:
            pass


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Record default vision role locations for migration_v10.")
    parser.add_argument(
        "--image-root", type=Path, default=None, help="Standard position image root (defaults to repo root)."
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> None:
    args = parse_args(argv)
    app = VisionRoleSetter(image_root=args.image_root)
    app.mainloop()


if __name__ == "__main__":
    main()
