"""Native autofocus ROI and measured-window review dialog."""
from __future__ import annotations

from typing import Any
from cleanroom.domain.contracts import as_dict
from cleanroom.domain.focus_metrics import BoxShape, CircleShape, box_shape_from_dict
from cleanroom.domain.focus_shapes import focus_shape_from_dict, focus_shape_to_dict

JsonDict = dict[str, Any]

DIALOG_MAX_PREVIEW_WIDTH = 620


DRAG_PREVIEW_COLOR = "#39ff14"


ROI_BOX_COLOR = "#39ff14"


MIN_DRAG_PX = 8


MIN_ZOOM = 1.0


MAX_ZOOM = 8.0


ZOOM_STEP_FACTOR = 1.25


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
                "Scroll to zoom in/out, right-click-drag to pan.\n"
                "Or skip autofocus to use current focus."
            ),
            wraplength=320,
            justify="left",
        ).grid(row=0, column=0, sticky="w", pady=(0, 8))

        start_button = ttk.Button(panel, text="Start Autofocus", state="disabled")
        skip_button = ttk.Button(panel, text="Skip autofocus — use current focus")
        cancel_button = ttk.Button(panel, text="Cancel")
        reset_view_button = ttk.Button(panel, text="Reset View", command=on_reset_view)
        start_button.grid(row=1, column=0, sticky="w", pady=(0, 4))
        skip_button.grid(row=2, column=0, sticky="w", pady=(0, 4))
        cancel_button.grid(row=3, column=0, sticky="w", pady=(8, 4))
        reset_view_button.grid(row=4, column=0, sticky="w")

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

        def on_skip() -> None:
            result.clear()
            result.update({"cancelled": False, "decision": "skip_autofocus"})
            root.destroy()

        start_button.configure(command=on_start)
        skip_button.configure(command=on_skip)
        cancel_button.configure(command=on_cancel)
        root.protocol("WM_DELETE_WINDOW", on_cancel)
    else:
        shape = focus_shape_from_dict(roi)
        current_shape["value"] = focus_shape_to_dict(shape)

        if peak_state == "multiple peaks":
            peak_text, peak_color = "MULTIPLE PEAKS - CHOOSE HOW TO CONTINUE", "#f39c12"
        elif peak_state == "uncertain":
            peak_text, peak_color = "FOCUS RESULT UNCERTAIN", "#e74c3c"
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
                text=f"{len(samples or [])} measured samples:\n" + sample_text,
                wraplength=320,
                justify="left",
                font=("Consolas", 9),
            ).grid(row=5, column=0, sticky="w", pady=(0, 12))

        ttk.Label(
            panel,
            text=("You can adjust the camera manually, then continue at its current position. "
                  "This accepts your current focus without moving to a saved peak."),
            wraplength=320,
            justify="left",
        ).grid(row=6, column=0, sticky="w", pady=(0, 8))

        current_button = ttk.Button(panel, text="Continue at current position")
        continue_button = ttk.Button(panel, text="Continue scanning")
        focused_button = ttk.Button(panel, text="Stop on tallest peak")
        cancel_button = ttk.Button(panel, text="Cancel / abort")
        reset_view_button = ttk.Button(panel, text="Reset View", command=on_reset_view)
        current_button.grid(row=7, column=0, sticky="w", pady=(0, 4))
        continue_button.grid(row=8, column=0, sticky="w", pady=(0, 4))
        focused_button.grid(row=9, column=0, sticky="w", pady=(0, 4))
        cancel_button.grid(row=10, column=0, sticky="w", pady=(8, 4))
        reset_view_button.grid(row=11, column=0, sticky="w")
        if peak_state == "uncertain":
            continue_button.configure(state="disabled")
        if peak_state == "uncertain" and peak_found is not True:
            focused_button.configure(state="disabled")

        def on_continue() -> None:
            result.clear()
            result.update({"cancelled": False, "decision": "continue"})
            root.destroy()

        def on_current() -> None:
            result.clear()
            result.update({"cancelled": False, "decision": "continue_current"})
            root.destroy()

        def on_focused() -> None:
            result.clear()
            result.update({"cancelled": False, "decision": "focused"})
            root.destroy()

        def on_cancel() -> None:
            result.clear()
            result.update({"cancelled": True, "decision": "cancelled"})
            root.destroy()

        current_button.configure(command=on_current)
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
