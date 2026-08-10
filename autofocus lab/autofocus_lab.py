"""Tkinter viewer for the autofocus-lab prototype.

Loads small sets of real camera captures, each set showing the *same
object at the same framing* but different focus quality, scores a
hand-fit circle on each with two no-reference sharpness metrics (see
``focus_metrics.py``), and shows the images side by side with the circle's
annulus mask overlaid so you can sanity-check the metric against what your
eyes already tell you about which capture is sharper.

Run:

    python "autofocus lab\\autofocus_lab.py"

Sample sets live under ``autofocus lab/samples/<position_id>/``:

* ``copy_NNN/image.bmp`` (+ optional ``metadata.json``) -- one real capture.
* ``manual_shape.json`` -- a hand-fit circle (center + radius) for the ball
  in that position's images, in the same ``{"roi": {"kind": "circle",
  "x1"/"y1"/"x2"/"y2": ...}}`` schema saved by
  ``cleanroom code/tools/cleanroom_role_setter.py`` / the vision lab's role
  setter. A position without a ``manual_shape.json`` is skipped -- there is
  no fallback auto-detection in this build.

Only pixels in a thin ring straddling the circle's boundary are scored
(``focus_metrics.score_image_circle``), which keeps the flat ball interior,
flat background, and any textured background well outside the ring from
diluting or inflating the metric.

Each position_id is its own group. Scores are only ever ranked *within* a
group, never across groups, since different groups can use different
exposure/framing and are not numerically comparable -- see
``focus_metrics.POSITION_NOTES``.

* ``4.5.1`` -- three real BMP captures saved by an operator at the "fine
  zoom ball" position (target ball_2) while manually refocusing.
* ``4.4.1`` -- a single real BMP capture at the "fine zoom plank/laser"
  position (also target ball_2). The ball visible in this frame is even
  softer than any of the 4.5.1 copies, but the exposure and framing differ,
  so its score is a separate, non-comparable reference point.

See each copy's metadata.json for the camera Z / zoom / exposure recorded
with that capture, and each manual_shape.json for how its circle was fit.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import tkinter as tk
from dataclasses import dataclass
from pathlib import Path
from tkinter import ttk

import cv2
import numpy as np

_LAB_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(_LAB_ROOT))

from focus_metrics import (  # noqa: E402
    CircleShape,
    DEFAULT_ANNULUS_HALF_WIDTH_PX,
    FocusScore,
    POSITION_NOTES,
    crop_and_mask_annulus,
    load_manual_circle,
    rank_scores,
    read_grayscale_image,
    save_manual_circle,
    score_image_circle,
)

DEFAULT_SAMPLES_PARENT = _LAB_ROOT / "samples"
DEFAULT_WINDOW_TITLE = "Autofocus lab -- hand-fit circle focus scoring"
MAX_PREVIEW_WIDTH = 620
MAX_ROI_PREVIEW_WIDTH = 420
RING_INNER_COLOR = "#3ba1ff"
RING_OUTER_COLOR = "#ff3b30"
DRAG_PREVIEW_COLOR = "#39ff14"
MIN_DRAG_PX = 8
BEST_ROW_TAG = "best"
WORST_ROW_TAG = "worst"


@dataclass(frozen=True)
class Sample:
    """One captured image plus whatever metadata was saved alongside it."""

    label: str
    image_path: Path
    metadata: dict


@dataclass(frozen=True)
class PositionGroup:
    """One position_id's samples plus the hand-fit circle used to score them."""

    position_id: str
    samples: list[Sample]
    shape: CircleShape


def discover_samples(samples_root: Path) -> list[Sample]:
    """Find copy_NNN/image.bmp (+ optional metadata.json) folders under ``samples_root``."""

    samples: list[Sample] = []
    if not samples_root.exists():
        return samples
    for copy_dir in sorted(p for p in samples_root.iterdir() if p.is_dir()):
        image_path = copy_dir / "image.bmp"
        if not image_path.exists():
            continue
        metadata_path = copy_dir / "metadata.json"
        metadata: dict = {}
        if metadata_path.exists():
            try:
                metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                metadata = {}
        samples.append(Sample(label=copy_dir.name, image_path=image_path, metadata=metadata))
    return samples


def discover_position_groups(samples_parent: Path) -> dict[str, PositionGroup]:
    """Find samples/<position_id>/ groups that have both captures and a manual_shape.json.

    A position folder missing ``manual_shape.json`` is skipped outright --
    there is no auto-detected fallback ROI in this build, by design (see
    the module docstring).
    """

    groups: dict[str, PositionGroup] = {}
    if not samples_parent.exists():
        return groups
    for position_dir in sorted(p for p in samples_parent.iterdir() if p.is_dir()):
        shape_path = position_dir / "manual_shape.json"
        if not shape_path.exists():
            continue
        try:
            shape = load_manual_circle(shape_path)
        except (OSError, json.JSONDecodeError, ValueError, KeyError):
            continue
        samples = discover_samples(position_dir)
        if samples:
            groups[position_dir.name] = PositionGroup(
                position_id=position_dir.name, samples=samples, shape=shape
            )
    return groups


def photo_image_from_grayscale(gray_u8: np.ndarray) -> tk.PhotoImage:
    """Build a Tk image straight from a uint8 grayscale array, no Pillow required."""

    if gray_u8.ndim != 2:
        raise ValueError(f"expected a 2D grayscale image, got shape {gray_u8.shape}")
    height, width = gray_u8.shape
    header = f"P5\n{width} {height}\n255\n".encode("ascii")
    return tk.PhotoImage(data=header + gray_u8.tobytes())


def to_display_u8(gray_f64: np.ndarray) -> np.ndarray:
    return np.clip(np.rint(gray_f64), 0, 255).astype(np.uint8, copy=False)


def camera_z_um(metadata: dict) -> float | None:
    try:
        return float(metadata["machine_positions_um"]["camera"]["machine_z_um"])
    except (KeyError, TypeError, ValueError):
        return None


class AutofocusLabApp:
    def __init__(
        self,
        root: tk.Tk,
        samples_parent: Path,
        notes: dict[str, str] = POSITION_NOTES,
        half_width: float = DEFAULT_ANNULUS_HALF_WIDTH_PX,
    ) -> None:
        self.root = root
        self.samples_parent = samples_parent
        self.notes = notes
        self.half_width = half_width
        self.groups = discover_position_groups(samples_parent)

        self.group: PositionGroup | None = None
        self.current_shape: CircleShape | None = None
        self.images: dict[str, np.ndarray] = {}
        self.scores: dict[str, FocusScore] = {}
        self._display_scale: float = 1.0
        self._drag_start: tuple[float, float] | None = None
        self._drag_preview_ids: list[int] = []
        self._dirty: bool = False

        root.title(DEFAULT_WINDOW_TITLE)

        if not self.groups:
            ttk.Label(
                root,
                text=(
                    f"No position groups with a manual_shape.json found under {samples_parent}"
                ),
                padding=20,
            ).pack()
            return

        outer = ttk.Frame(root, padding=8)
        outer.pack(fill="both", expand=True)

        left = ttk.Frame(outer)
        left.pack(side="left", fill="y", padx=(0, 8))

        ttk.Label(left, text="Position group:", font=("Segoe UI", 9, "bold")).pack(anchor="w")
        self.group_var = tk.StringVar(value=sorted(self.groups)[0])
        self.group_combo = ttk.Combobox(
            left,
            textvariable=self.group_var,
            values=sorted(self.groups),
            state="readonly",
            width=20,
        )
        self.group_combo.pack(anchor="w", pady=(0, 6))
        self.group_combo.bind("<<ComboboxSelected>>", self._on_group_change)

        self.note_var = tk.StringVar(value="")
        ttk.Label(left, textvariable=self.note_var, wraplength=340, justify="left").pack(
            anchor="w", pady=(0, 8)
        )

        ttk.Label(left, text="Hand-fit circle (full-res px):", font=("Segoe UI", 9, "bold")).pack(
            anchor="w"
        )
        self.shape_var = tk.StringVar(value="")
        ttk.Label(left, textvariable=self.shape_var).pack(anchor="w")
        ttk.Label(
            left,
            text=(
                "Click the ball's center on the full-frame image (right) and drag "
                "outward to set the radius."
            ),
            wraplength=340,
            justify="left",
            foreground="#555555",
        ).pack(anchor="w", pady=(2, 4))

        button_row = ttk.Frame(left)
        button_row.pack(anchor="w", pady=(0, 2))
        ttk.Button(button_row, text="Save circle", command=self._on_save_shape).pack(
            side="left", padx=(0, 6)
        )
        ttk.Button(button_row, text="Reset to saved", command=self._on_reset_shape).pack(
            side="left"
        )

        self.dirty_var = tk.StringVar(value="")
        ttk.Label(
            left, textvariable=self.dirty_var, wraplength=340, justify="left", foreground="#b8860b"
        ).pack(anchor="w", pady=(2, 8))

        columns = ("copy", "camera_z", "lap_var", "tenengrad", "rank")
        self.tree = ttk.Treeview(left, columns=columns, show="headings", height=6)
        headings = {
            "copy": "Sample",
            "camera_z": "Camera Z (µm)",
            "lap_var": "Laplacian var",
            "tenengrad": "Tenengrad",
            "rank": "Focus rank",
        }
        widths = {"copy": 90, "camera_z": 100, "lap_var": 100, "tenengrad": 100, "rank": 80}
        for col in columns:
            self.tree.heading(col, text=headings[col])
            self.tree.column(col, width=widths[col], anchor="center")
        self.tree.tag_configure(BEST_ROW_TAG, background="#d7f5d7")
        self.tree.tag_configure(WORST_ROW_TAG, background="#f7d7d7")
        self.tree.pack(fill="y", expand=False)
        self.tree.bind("<<TreeviewSelect>>", self._on_select)

        self.status_var = tk.StringVar(value="")
        ttk.Label(left, textvariable=self.status_var, wraplength=340, justify="left").pack(
            anchor="w", pady=(10, 0)
        )

        right = ttk.Frame(outer)
        right.pack(side="left", fill="both", expand=True)

        ttk.Label(right, text="Full frame (annulus outlined)").grid(row=0, column=0, sticky="w")
        self.full_canvas = tk.Canvas(right, width=MAX_PREVIEW_WIDTH, height=1, background="black")
        self.full_canvas.grid(row=1, column=0, padx=(0, 8))
        self.full_canvas.bind("<ButtonPress-1>", self._on_canvas_press)
        self.full_canvas.bind("<B1-Motion>", self._on_canvas_drag)
        self.full_canvas.bind("<ButtonRelease-1>", self._on_canvas_release)
        ttk.Label(
            right,
            text=(
                "Green dashed = your drawn radius — align THIS with the ball's edge. "
                f"Blue/red = that radius ± {self.half_width:.0f}px (the scored band)."
            ),
            wraplength=MAX_PREVIEW_WIDTH,
            justify="left",
            foreground="#555555",
        ).grid(row=2, column=0, sticky="w", padx=(0, 8))

        self.roi_label_var = tk.StringVar(value="Ring crop")
        ttk.Label(right, textvariable=self.roi_label_var).grid(row=0, column=1, sticky="w")
        self.roi_canvas = tk.Canvas(right, width=1, height=1, background="black")
        self.roi_canvas.grid(row=1, column=1)
        ttk.Label(
            right,
            text="Red tint = the actual pixels the focus score is computed from.",
            foreground="#555555",
        ).grid(row=2, column=1, sticky="w")

        self._full_photo: tk.PhotoImage | None = None
        self._roi_photo: tk.PhotoImage | None = None

        self._load_group(self.group_var.get())

    def _on_group_change(self, _event: object = None) -> None:
        self._load_group(self.group_var.get())

    def _load_group(self, position_id: str) -> None:
        self.group = self.groups[position_id]
        self.current_shape = self.group.shape
        self._dirty = False
        self.dirty_var.set("")
        self._set_shape_label(self.current_shape)
        self.note_var.set(self.notes.get(position_id, ""))

        self.images = {}
        self.scores = {}
        for sample in self.group.samples:
            gray = read_grayscale_image(sample.image_path)
            self.images[sample.label] = gray
            self.scores[sample.label] = score_image_circle(
                gray, self.current_shape, self.half_width, label=sample.label
            )

        self.tree.delete(*self.tree.get_children())
        self._populate_tree()

        first_label = self._ranked_labels()[0]
        self.tree.selection_set(first_label)
        self.tree.focus(first_label)
        self._show_sample(first_label)

    def _set_shape_label(self, shape: CircleShape) -> None:
        self.shape_var.set(
            f"center=({shape.center_x:.0f}, {shape.center_y:.0f}), radius={shape.radius:.0f}, "
            f"ring half-width={self.half_width:.0f}"
        )

    def _ranked_labels(self) -> list[str]:
        return [s.label for s in rank_scores(list(self.scores.values()))]

    def _populate_tree(self) -> None:
        assert self.group is not None
        ranked = rank_scores(list(self.scores.values()))
        best_label = ranked[0].label if ranked else None
        worst_label = ranked[-1].label if len(ranked) > 1 else None
        rank_by_label = {score.label: i + 1 for i, score in enumerate(ranked)}
        for sample in self.group.samples:
            score = self.scores[sample.label]
            z = camera_z_um(sample.metadata)
            tags = []
            if sample.label == best_label:
                tags.append(BEST_ROW_TAG)
            elif sample.label == worst_label:
                tags.append(WORST_ROW_TAG)
            self.tree.insert(
                "",
                "end",
                iid=sample.label,
                values=(
                    sample.label,
                    "n/a" if z is None else f"{z:,.1f}",
                    f"{score.laplacian_variance:,.1f}",
                    f"{score.tenengrad:,.1f}",
                    rank_by_label[sample.label],
                ),
                tags=tags,
            )

    def _on_select(self, _event: object = None) -> None:
        selection = self.tree.selection()
        if not selection:
            return
        self._show_sample(selection[0])

    def _show_sample(self, label: str) -> None:
        assert self.group is not None
        assert self.current_shape is not None
        shape = self.current_shape
        gray = self.images[label]
        score = self.scores[label]
        height, width = gray.shape

        scale = min(1.0, MAX_PREVIEW_WIDTH / width)
        self._display_scale = scale
        disp_w, disp_h = max(1, int(width * scale)), max(1, int(height * scale))
        disp = cv2.resize(to_display_u8(gray), (disp_w, disp_h), interpolation=cv2.INTER_AREA)
        self._full_photo = photo_image_from_grayscale(disp)
        self.full_canvas.config(width=disp_w, height=disp_h)
        self.full_canvas.delete("all")
        self.full_canvas.create_image(0, 0, image=self._full_photo, anchor="nw")
        cx, cy, r = shape.center_x * scale, shape.center_y * scale, shape.radius * scale
        hw = self.half_width * scale
        # The drawn/loaded radius itself -- this is what should sit ON the
        # ball's edge. Blue/red below are just this ± half_width, so they
        # land inside/outside the edge, not on it.
        self.full_canvas.create_oval(
            cx - r, cy - r, cx + r, cy + r, outline=DRAG_PREVIEW_COLOR, width=1, dash=(3, 2)
        )
        self.full_canvas.create_oval(
            cx - (r - hw), cy - (r - hw), cx + (r - hw), cy + (r - hw), outline=RING_INNER_COLOR, width=1
        )
        self.full_canvas.create_oval(
            cx - (r + hw), cy - (r + hw), cx + (r + hw), cy + (r + hw), outline=RING_OUTER_COLOR, width=1
        )

        crop_f64, mask = crop_and_mask_annulus(gray, shape, self.half_width)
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

        ranked = self._ranked_labels()
        position = ranked.index(label) + 1
        if len(ranked) == 1:
            verdict = "only capture in this group"
        elif position == 1:
            verdict = "sharpest of the group"
        elif position == len(ranked):
            verdict = "least sharp of the group"
        else:
            verdict = "middle of the group"
        self.status_var.set(
            f"{label}: Laplacian var {score.laplacian_variance:,.1f}, "
            f"Tenengrad {score.tenengrad:,.1f} — {verdict} "
            f"(rank {position} of {len(ranked)})."
        )

    # -- interactive circle drawing -----------------------------------------
    #
    # Click marks the CENTER of the circle; dragging out from that fixed
    # point sets the radius (distance from click to current mouse position).
    # This matters because the annulus is centered on that point -- a
    # corner-to-corner box drag would let the center drift to wherever the
    # box's midpoint happened to land, not where you actually clicked.

    def _on_canvas_press(self, event: tk.Event) -> None:
        if self.group is None:
            return
        self._drag_start = (event.x, event.y)
        self._clear_drag_preview()

    def _on_canvas_drag(self, event: tk.Event) -> None:
        if self._drag_start is None:
            return
        cx, cy = self._drag_start
        radius = math.hypot(event.x - cx, event.y - cy)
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

        radius_px = math.hypot(event.x - cx, event.y - cy)
        if radius_px < MIN_DRAG_PX:
            return  # too small to be an intentional drag -- ignore stray clicks

        scale = self._display_scale or 1.0
        new_shape = CircleShape(
            center_x=cx / scale,
            center_y=cy / scale,
            radius=radius_px / scale,
        )
        self._apply_new_shape(new_shape, mark_dirty=True)

    def _clear_drag_preview(self) -> None:
        for item_id in self._drag_preview_ids:
            self.full_canvas.delete(item_id)
        self._drag_preview_ids = []

    def _apply_new_shape(self, shape: CircleShape, *, mark_dirty: bool) -> None:
        assert self.group is not None
        self.current_shape = shape
        self._set_shape_label(shape)
        if mark_dirty:
            self._dirty = True
            self.dirty_var.set("Unsaved circle — click “Save circle” to write manual_shape.json.")

        for sample in self.group.samples:
            self.scores[sample.label] = score_image_circle(
                self.images[sample.label], shape, self.half_width, label=sample.label
            )

        selected = self.tree.selection()
        label = selected[0] if selected else self._ranked_labels()[0]
        self.tree.delete(*self.tree.get_children())
        self._populate_tree()
        self.tree.selection_set(label)
        self.tree.focus(label)
        self._show_sample(label)

    def _on_save_shape(self) -> None:
        if self.group is None or self.current_shape is None:
            return
        position_dir = self.samples_parent / self.group.position_id
        save_manual_circle(
            position_dir / "manual_shape.json",
            self.current_shape,
            source="drawn_in_autofocus_lab_app",
            note=(
                "Hand-drawn interactively by dragging on the full-frame canvas in "
                "autofocus_lab.py (replaces any earlier hand-fit shape)."
            ),
        )
        self.group = PositionGroup(
            position_id=self.group.position_id,
            samples=self.group.samples,
            shape=self.current_shape,
        )
        self.groups[self.group.position_id] = self.group
        self._dirty = False
        self.dirty_var.set(f"Saved to samples/{self.group.position_id}/manual_shape.json.")

    def _on_reset_shape(self) -> None:
        if self.group is None:
            return
        shape_path = self.samples_parent / self.group.position_id / "manual_shape.json"
        try:
            shape = load_manual_circle(shape_path)
        except (OSError, json.JSONDecodeError, ValueError, KeyError):
            return
        self.group = PositionGroup(
            position_id=self.group.position_id, samples=self.group.samples, shape=shape
        )
        self.groups[self.group.position_id] = self.group
        self._apply_new_shape(shape, mark_dirty=False)
        self._dirty = False
        self.dirty_var.set("Reset to the saved circle.")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--samples-root",
        type=Path,
        default=DEFAULT_SAMPLES_PARENT,
        help="Parent folder containing <position_id>/{copy_NNN/, manual_shape.json} groups.",
    )
    parser.add_argument(
        "--half-width",
        type=float,
        default=DEFAULT_ANNULUS_HALF_WIDTH_PX,
        help="Annulus ring half-width in pixels either side of the hand-fit circle's radius.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    root = tk.Tk()
    AutofocusLabApp(root, args.samples_root, half_width=args.half_width)
    root.mainloop()


if __name__ == "__main__":
    main()
