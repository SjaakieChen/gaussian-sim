"""Standalone manual-confirm autofocus UI (autofocus_prototype).

Status: standalone / SIMULATED sandbox for UI iteration -- see README.md.
The real, machine-targeted implementation is
``python_env/cleanroom_autofocus.py``, called from the generated
``SUB_CleanroomAutofocus_Guarded.xseq``. This prototype runs against
``camera_interface.SimulatedCameraInterface`` by default, which
synthetically blurs a real sharp sample image rather than talking to actual
hardware, so the UI/algorithm can still be iterated on without a rig.

Workflow:

1. The current (simulated) camera frame is shown. Click the ball's center
   and drag to its edge to draw the focus ROI (same click-center /
   drag-radius interaction as the top-level "autofocus lab").
2. Click "Start Autofocus" to record the focus score at the current
   position as the baseline. This locks the ROI.
3. Click "Step" to move the camera by the current step (100 um to start),
   retake the image, and score it:
     - sharper than the last reading -> keep going the same direction next
       time, same step size.
     - not sharper -> the peak was just crossed: reverse direction and
       halve the step size for the next step.
   Every step requires this explicit click -- nothing moves on its own.
4. Click "Focused -- stop here" whenever you're satisfied. You can then
   save the session log (ROI + full step history) to sessions/.

Run:

    python "cleanroom code\\autofocus_prototype\\autofocus_ui.py"
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
import tkinter as tk
from datetime import datetime, timezone
from pathlib import Path
from tkinter import messagebox, ttk

import cv2
import numpy as np

_SUB_ROOT = Path(__file__).resolve().parent
_REPO_ROOT = _SUB_ROOT.parents[1]
_AUTOFOCUS_LAB = _REPO_ROOT / "autofocus lab"
_ACTIVE_REFERENCE_DATA = _REPO_ROOT / "cleanroom code" / "reference_data" / "newhead"
sys.path.insert(0, str(_SUB_ROOT))
sys.path.insert(0, str(_AUTOFOCUS_LAB))

from camera_interface import CameraInterface, load_simulated_camera  # noqa: E402
from focus_metrics import CircleShape, crop_and_mask_annulus, score_image_circle  # noqa: E402
from hill_climb import FocusStep, HillClimbController  # noqa: E402

DEFAULT_SIM_IMAGE = _ACTIVE_REFERENCE_DATA / "8.1.4.PNG"
SESSIONS_DIR = _SUB_ROOT / "sessions"
ANNULUS_HALF_WIDTH_PX = 45.0
MAX_PREVIEW_WIDTH = 620
MAX_ROI_PREVIEW_WIDTH = 420
RING_INNER_COLOR = "#3ba1ff"
RING_OUTER_COLOR = "#ff3b30"
DRAG_PREVIEW_COLOR = "#39ff14"
MIN_DRAG_PX = 8
INITIAL_STEP_UM = 100.0


def to_display_u8(gray_f64: np.ndarray) -> np.ndarray:
    return np.clip(np.rint(gray_f64), 0, 255).astype(np.uint8, copy=False)


def photo_image_from_grayscale(gray_u8: np.ndarray) -> tk.PhotoImage:
    height, width = gray_u8.shape
    header = f"P5\n{width} {height}\n255\n".encode("ascii")
    return tk.PhotoImage(data=header + gray_u8.tobytes())


class AutofocusUIApp:
    def __init__(
        self,
        root: tk.Tk,
        camera: CameraInterface,
        *,
        simulated: bool,
        initial_step_um: float = INITIAL_STEP_UM,
    ) -> None:
        self.root = root
        self.camera = camera
        self.simulated = simulated
        self.initial_step_um = initial_step_um

        self.shape: CircleShape | None = None
        self.controller: HillClimbController | None = None
        self.current_image: np.ndarray = camera.grab_image()
        self._display_scale = 1.0
        self._drag_start: tuple[float, float] | None = None
        self._drag_preview_ids: list[int] = []
        self._full_photo: tk.PhotoImage | None = None
        self._roi_photo: tk.PhotoImage | None = None

        root.title(
            "autofocus_prototype -- manual-confirm hill-climb"
            + (" [SIMULATED]" if simulated else " [LIVE]")
        )

        outer = ttk.Frame(root, padding=8)
        outer.pack(fill="both", expand=True)

        left = ttk.Frame(outer)
        left.pack(side="left", fill="y", padx=(0, 8))

        badge = "SIMULATED camera (no hardware)" if simulated else "LIVE camera"
        ttk.Label(left, text=badge, font=("Segoe UI", 9, "bold"), foreground="#a03") .pack(
            anchor="w"
        )
        ttk.Label(
            left,
            text="Click the ball's center and drag to its edge to set the ROI.",
            wraplength=340,
            justify="left",
            foreground="#555555",
        ).pack(anchor="w", pady=(2, 6))

        self.shape_var = tk.StringVar(value="No ROI drawn yet.")
        ttk.Label(left, textvariable=self.shape_var, wraplength=340, justify="left").pack(
            anchor="w", pady=(0, 8)
        )

        button_row = ttk.Frame(left)
        button_row.pack(anchor="w", pady=(0, 6))
        self.start_button = ttk.Button(
            button_row, text="Start Autofocus", command=self._on_start, state="disabled"
        )
        self.start_button.pack(side="left", padx=(0, 6))
        self.step_button = ttk.Button(
            button_row, text="Step", command=self._on_step, state="disabled"
        )
        self.step_button.pack(side="left", padx=(0, 6))
        self.focused_button = ttk.Button(
            button_row, text="Focused -- stop here", command=self._on_focused, state="disabled"
        )
        self.focused_button.pack(side="left")

        self.save_button = ttk.Button(
            left, text="Save session log", command=self._on_save_session, state="disabled"
        )
        self.save_button.pack(anchor="w", pady=(0, 8))

        self.status_var = tk.StringVar(value="Draw the ROI to begin.")
        ttk.Label(left, textvariable=self.status_var, wraplength=340, justify="left").pack(
            anchor="w", pady=(0, 8)
        )

        columns = ("step", "dir", "step_um", "delta_um", "z_um", "score", "verdict")
        self.tree = ttk.Treeview(left, columns=columns, show="headings", height=10)
        headings = {
            "step": "#",
            "dir": "Dir",
            "step_um": "Step (µm)",
            "delta_um": "Δz (µm)",
            "z_um": "Z (µm)",
            "score": "Score",
            "verdict": "Verdict",
        }
        widths = {
            "step": 30,
            "dir": 40,
            "step_um": 70,
            "delta_um": 70,
            "z_um": 80,
            "score": 80,
            "verdict": 110,
        }
        for col in columns:
            self.tree.heading(col, text=headings[col])
            self.tree.column(col, width=widths[col], anchor="center")
        self.tree.pack(fill="y", expand=False)

        right = ttk.Frame(outer)
        right.pack(side="left", fill="both", expand=True)

        ttk.Label(right, text="Live frame (ROI overlaid)").grid(row=0, column=0, sticky="w")
        self.full_canvas = tk.Canvas(right, width=MAX_PREVIEW_WIDTH, height=1, background="black")
        self.full_canvas.grid(row=1, column=0, padx=(0, 8))
        self.full_canvas.bind("<ButtonPress-1>", self._on_canvas_press)
        self.full_canvas.bind("<B1-Motion>", self._on_canvas_drag)
        self.full_canvas.bind("<ButtonRelease-1>", self._on_canvas_release)
        ttk.Label(
            right,
            text=(
                "Green dashed = drawn radius (align with the ball's edge). "
                f"Blue/red = ±{ANNULUS_HALF_WIDTH_PX:.0f}px scored band."
            ),
            wraplength=MAX_PREVIEW_WIDTH,
            justify="left",
            foreground="#555555",
        ).grid(row=2, column=0, sticky="w", padx=(0, 8))

        self.roi_label_var = tk.StringVar(value="Ring crop")
        ttk.Label(right, textvariable=self.roi_label_var).grid(row=0, column=1, sticky="w")
        self.roi_canvas = tk.Canvas(right, width=1, height=1, background="black")
        self.roi_canvas.grid(row=1, column=1)

        self._render_frame()

    # -- ROI drawing (click = center, drag = radius) -------------------------

    def _on_canvas_press(self, event: tk.Event) -> None:
        if self.controller is not None:
            return  # ROI is locked once autofocus has started
        self._drag_start = (event.x, event.y)
        self._clear_drag_preview()

    def _on_canvas_drag(self, event: tk.Event) -> None:
        if self._drag_start is None:
            return
        cx, cy = self._drag_start
        radius = ((event.x - cx) ** 2 + (event.y - cy) ** 2) ** 0.5
        self._clear_drag_preview()
        self._drag_preview_ids = [
            self.full_canvas.create_oval(
                cx - radius, cy - radius, cx + radius, cy + radius,
                outline=DRAG_PREVIEW_COLOR, width=2, dash=(4, 2),
            ),
            self.full_canvas.create_oval(
                cx - 3, cy - 3, cx + 3, cy + 3, fill=DRAG_PREVIEW_COLOR, outline=""
            ),
        ]

    def _on_canvas_release(self, event: tk.Event) -> None:
        if self._drag_start is None:
            return
        cx, cy = self._drag_start
        self._drag_start = None
        self._clear_drag_preview()

        radius_px = ((event.x - cx) ** 2 + (event.y - cy) ** 2) ** 0.5
        if radius_px < MIN_DRAG_PX:
            return

        scale = self._display_scale or 1.0
        self.shape = CircleShape(center_x=cx / scale, center_y=cy / scale, radius=radius_px / scale)
        self.shape_var.set(
            f"ROI: center=({self.shape.center_x:.0f}, {self.shape.center_y:.0f}), "
            f"radius={self.shape.radius:.0f}px"
        )
        self.start_button.config(state="normal")
        self.status_var.set("ROI set. Click “Start Autofocus” to record the baseline.")
        self._render_frame()

    def _clear_drag_preview(self) -> None:
        for item_id in self._drag_preview_ids:
            self.full_canvas.delete(item_id)
        self._drag_preview_ids = []

    # -- autofocus loop --------------------------------------------------------

    def _on_start(self) -> None:
        if self.shape is None:
            return
        self.controller = HillClimbController(initial_step_um=self.initial_step_um)
        score = score_image_circle(self.current_image, self.shape).laplacian_variance
        baseline = self.controller.record_baseline(score, z_um=self.camera.current_z_um())
        self._append_history_row(baseline, verdict="baseline")
        self.start_button.config(state="disabled")
        self.step_button.config(state="normal")
        self.focused_button.config(state="normal")
        self.status_var.set(
            f"Baseline recorded: score {score:,.1f} at Z={baseline.z_um:,.1f} µm. "
            f"Next move: {self.controller.next_delta_um():+.1f} µm."
        )

    def _on_step(self) -> None:
        if self.controller is None or self.shape is None:
            return

        def mover(delta_um: float) -> tuple[float, float]:
            new_z = self.camera.move_camera_z_um(delta_um)
            image = self.camera.grab_image()
            self.current_image = image
            score = score_image_circle(image, self.shape).laplacian_variance
            return new_z, score

        step = self.controller.step(mover)
        verdict = "sharper -- continuing" if step.improved else "worse -- reversed & halved step"
        self._append_history_row(step, verdict=verdict)
        self._render_frame()
        self.status_var.set(
            f"Step {step.index}: moved {step.delta_um:+.1f} µm → Z={step.z_um:,.1f} µm, "
            f"score {step.score:,.1f} ({verdict}). "
            f"Next move: {self.controller.next_delta_um():+.1f} µm."
        )

    def _on_focused(self) -> None:
        if self.controller is None:
            return
        self.step_button.config(state="disabled")
        self.focused_button.config(state="disabled")
        self.save_button.config(state="normal")
        best = self.controller.best_step
        if best is not None:
            self.status_var.set(
                f"Stopped. Best reading so far: step {best.index}, score {best.score:,.1f} "
                f"at Z={best.z_um:,.1f} µm. Current position may differ if you kept "
                f"stepping past it -- check the history table."
            )

    def _on_save_session(self) -> None:
        if self.controller is None or self.shape is None:
            return
        SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        payload = {
            "schema_version": 1,
            "simulated": self.simulated,
            "roi": dataclasses.asdict(self.shape),
            "annulus_half_width_px": ANNULUS_HALF_WIDTH_PX,
            "initial_step_um": self.initial_step_um,
            "history": [dataclasses.asdict(step) for step in self.controller.history],
            "best_step": dataclasses.asdict(self.controller.best_step)
            if self.controller.best_step
            else None,
            "saved_at_utc": timestamp,
        }
        out_path = SESSIONS_DIR / f"{timestamp}.json"
        out_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        messagebox.showinfo("Session saved", f"Saved to {out_path}")

    def _append_history_row(self, step: FocusStep, *, verdict: str) -> None:
        direction_label = "n/a" if step.direction == 0 or step.step_size_um == 0 else (
            "+" if step.direction > 0 else "-"
        )
        self.tree.insert(
            "",
            "end",
            values=(
                step.index,
                direction_label,
                f"{step.step_size_um:,.1f}",
                f"{step.delta_um:+,.1f}",
                f"{step.z_um:,.1f}",
                f"{step.score:,.1f}",
                verdict,
            ),
        )
        children = self.tree.get_children()
        if children:
            self.tree.see(children[-1])

    # -- rendering ---------------------------------------------------------

    def _render_frame(self) -> None:
        gray = self.current_image
        height, width = gray.shape
        scale = min(1.0, MAX_PREVIEW_WIDTH / width)
        self._display_scale = scale
        disp_w, disp_h = max(1, int(width * scale)), max(1, int(height * scale))
        disp = cv2.resize(to_display_u8(gray), (disp_w, disp_h), interpolation=cv2.INTER_AREA)
        self._full_photo = photo_image_from_grayscale(disp)
        self.full_canvas.config(width=disp_w, height=disp_h)
        self.full_canvas.delete("all")
        self.full_canvas.create_image(0, 0, image=self._full_photo, anchor="nw")

        if self.shape is None:
            self.roi_canvas.delete("all")
            self.roi_canvas.config(width=1, height=1)
            return

        cx, cy, r = self.shape.center_x * scale, self.shape.center_y * scale, self.shape.radius * scale
        hw = ANNULUS_HALF_WIDTH_PX * scale
        self.full_canvas.create_oval(
            cx - r, cy - r, cx + r, cy + r, outline=DRAG_PREVIEW_COLOR, width=1, dash=(3, 2)
        )
        self.full_canvas.create_oval(
            cx - (r - hw), cy - (r - hw), cx + (r - hw), cy + (r - hw),
            outline=RING_INNER_COLOR, width=1,
        )
        self.full_canvas.create_oval(
            cx - (r + hw), cy - (r + hw), cx + (r + hw), cy + (r + hw),
            outline=RING_OUTER_COLOR, width=1,
        )

        crop_f64, mask = crop_and_mask_annulus(gray, self.shape, ANNULUS_HALF_WIDTH_PX)
        crop = to_display_u8(crop_f64)
        tinted = cv2.cvtColor(crop, cv2.COLOR_GRAY2BGR)
        tinted[mask] = (0.55 * tinted[mask] + np.array([0, 0, 90])).astype(np.uint8)
        crop_h, crop_w = crop.shape
        zoom = max(0.25, min(3.0, MAX_ROI_PREVIEW_WIDTH / crop_w))
        zoomed = cv2.resize(
            tinted,
            (max(1, round(crop_w * zoom)), max(1, round(crop_h * zoom))),
            interpolation=cv2.INTER_NEAREST if zoom >= 1.0 else cv2.INTER_AREA,
        )
        self.roi_label_var.set(f"Ring crop, zoomed {zoom:.2f}x")
        zoomed_rgb = cv2.cvtColor(zoomed, cv2.COLOR_BGR2RGB)
        header = f"P6\n{zoomed_rgb.shape[1]} {zoomed_rgb.shape[0]}\n255\n".encode("ascii")
        self._roi_photo = tk.PhotoImage(data=header + zoomed_rgb.tobytes())
        self.roi_canvas.config(width=zoomed_rgb.shape[1], height=zoomed_rgb.shape[0])
        self.roi_canvas.delete("all")
        self.roi_canvas.create_image(0, 0, image=self._roi_photo, anchor="nw")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--sim-image", type=Path, default=DEFAULT_SIM_IMAGE,
        help="Sharp sample image the simulated camera blurs (default: the active 8.1.4 reference capture).",
    )
    parser.add_argument(
        "--initial-step-um", type=float, default=INITIAL_STEP_UM,
        help="Starting step size in micrometers (default: 100).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    camera = load_simulated_camera(args.sim_image)
    root = tk.Tk()
    AutofocusUIApp(root, camera, simulated=True, initial_step_um=args.initial_step_um)
    root.mainloop()


if __name__ == "__main__":
    main()
