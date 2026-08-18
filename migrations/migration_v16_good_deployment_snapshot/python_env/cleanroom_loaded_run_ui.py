"""Read-only run loader and explicit loaded-position move chooser.

The UI never moves hardware. It validates evidence, shows recorded overlays,
poses, settings, and deltas, then returns one operator-confirmed selection to
the workflow. YASE remains the only motion owner.
"""

from __future__ import annotations

import json
import math
import sys
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk
from typing import Any

from cleanroom_workflow import (
    CAPTURE_ORDER_BY_TARGET,
    LOADED_POSITION_CLEARANCE_UM,
    TARGET_TOWER,
    axis_value,
    load_compatible_run_evidence,
    loaded_capture_record,
    normalize_machine_positions,
)


JsonDict = dict[str, Any]
DEFAULT_ROI_COLOR = "#808080"
LOADED_SEED_COLOR = "#2f7df6"
CAPTURE_ORDER = tuple(
    capture_id
    for target in ("ball_1", "ball_2")
    for capture_id in CAPTURE_ORDER_BY_TARGET[target]
)


def discover_run_directories(root: Path) -> list[Path]:
    if not root.is_dir():
        return []
    paths = [path.parent for path in root.glob("*/manifest.json") if path.is_file()]
    return sorted(paths, key=lambda path: path.stat().st_mtime, reverse=True)


class LoadedRunChooser(tk.Tk):
    def __init__(self, request: JsonDict):
        super().__init__()
        self.request = request
        self.result: JsonDict = {"cancelled": True}
        self.demo_mode = bool(request.get("demo_mode"))
        self.demo_records = (
            {
                str(capture_id): dict(record)
                for capture_id, record in request.get("demo_records", {}).items()
                if isinstance(record, dict)
            }
            if isinstance(request.get("demo_records"), dict)
            else {}
        )
        self.current = normalize_machine_positions(dict(request.get("machine_positions_um") or {}))
        self.evidence_root = Path(str(request.get("evidence_root_dir") or "log/cleanroom_run_evidence"))
        self.loaded: JsonDict = {}
        self.run_by_label: dict[str, Path] = {}
        self.capture_by_label: dict[str, str] = {}
        self.preview_photo: tk.PhotoImage | None = None
        self.preview_scale = 1.0
        self.busy = False
        self.loaded_run_label = ""
        self.selection_valid = False

        self.title(
            "OFFLINE DEMO - Cleanroom Load Run (NO MOTION)"
            if self.demo_mode
            else "Cleanroom Load Run - read only until Move is confirmed"
        )
        self.geometry("1060x850")
        self.lift()
        self.attributes("-topmost", True)
        self.after(200, lambda: self.attributes("-topmost", False))

        outer = ttk.Frame(self, padding=10)
        outer.pack(fill="both", expand=True)
        ttk.Label(
            outer,
            text=(
                "OFFLINE EMULATION ONLY. Load, position selection, move route, settings, and resume are previews; "
                "this process has no TestMaster or stage connection."
                if self.demo_mode
                else (
                    "Load Run is read-only. Selecting a capture is preview-only. The Move button returns a guarded "
                    "proposal to YASE. YASE waits while this window is open; Cancel or close X returns without motion."
                )
            ),
            wraplength=1000,
        ).pack(anchor="w", pady=(0, 8))

        self.run_var = tk.StringVar()
        if self.demo_mode:
            label = "OFFLINE_DEMO_CURRENT_ROOT  (current root coordinates/settings)"
            self.run_by_label[label] = Path(".")
        else:
            runs = discover_run_directories(self.evidence_root)
            for path in runs:
                label = f"{path.name}  ({path.stat().st_mtime_ns})"
                self.run_by_label[label] = path
        self.run_box = ttk.Combobox(outer, textvariable=self.run_var, values=list(self.run_by_label), state="readonly")
        self.run_box.pack(fill="x")
        self.run_box.bind("<<ComboboxSelected>>", self.on_run_selected)
        if self.run_by_label:
            self.run_var.set(next(iter(self.run_by_label)))
        self.load_button = ttk.Button(
            outer,
            text="Load emulated run (read only)" if self.demo_mode else "Load Run (read only)",
            command=self.load_run,
        )
        self.load_button.pack(fill="x", pady=5)
        self.load_status_var = tk.StringVar(
            value=(
                "Loading does not move anything. Choose a run, then press Load Run."
                if self.run_by_label
                else "No saved runs were found. Cancel or close this window; no motion will be requested."
            )
        )
        ttk.Label(outer, textvariable=self.load_status_var, wraplength=1000).pack(anchor="w", pady=(0, 4))

        self.capture_var = tk.StringVar()
        self.capture_box = ttk.Combobox(outer, textvariable=self.capture_var, state="readonly")
        self.capture_box.pack(fill="x", pady=(6, 4))
        self.capture_box.bind("<<ComboboxSelected>>", lambda _event: self.show_capture())

        preview_frame = ttk.LabelFrame(outer, text="Loaded image and saved locations", padding=6)
        preview_frame.pack(fill="both", expand=True, pady=(4, 6))
        self.preview_canvas = tk.Canvas(
            preview_frame,
            width=1000,
            height=330,
            background="#111111",
            highlightthickness=0,
        )
        self.preview_canvas.pack(fill="both", expand=True)
        self.preview_legend_var = tk.StringVar(
            value="Grey dotted = current ROI default; blue = reviewed location loaded from the selected run."
        )
        ttk.Label(preview_frame, textvariable=self.preview_legend_var, wraplength=990).pack(
            anchor="w", pady=(5, 0)
        )

        self.details = tk.Text(outer, height=17, wrap="word")
        self.details.pack(fill="both", expand=True, pady=6)
        self.details.configure(state="disabled")

        actions = ttk.Frame(outer)
        actions.pack(fill="x")
        self.move_button = ttk.Button(
            actions,
            text="Preview simulated move (NO MOTION)" if self.demo_mode else "Move to loaded position",
            command=self.confirm_move,
            state="disabled",
        )
        self.move_button.pack(side="left", fill="x", expand=True)
        if self.demo_mode:
            ttk.Button(
                actions,
                text="Preview separate Resume action",
                command=self.preview_resume,
            ).pack(side="left", fill="x", expand=True, padx=(6, 0))
        ttk.Button(actions, text="Cancel", command=self.cancel).pack(side="left", fill="x", expand=True, padx=(6, 0))
        self.protocol("WM_DELETE_WINDOW", self.cancel)
        self.bind("<Escape>", lambda _event: self.cancel())
        self.sync_button_states()
        if self.demo_mode:
            self.after(50, self.load_run)

    def set_details(self, text: str) -> None:
        self.details.configure(state="normal")
        self.details.delete("1.0", "end")
        self.details.insert("1.0", text)
        self.details.configure(state="disabled")

    def selection_matches_run(self) -> bool:
        return bool(
            self.loaded
            and self.loaded_run_label == self.run_var.get()
            and self.capture_by_label.get(self.capture_var.get())
            and self.selection_valid
        )

    def sync_button_states(self) -> None:
        self.run_box.configure(state="disabled" if self.busy else "readonly")
        self.load_button.configure(
            state="normal" if self.run_by_label and not self.busy else "disabled"
        )
        self.move_button.configure(
            state="normal" if not self.busy and self.selection_matches_run() else "disabled"
        )

    def clear_loaded_selection(self, status: str) -> None:
        self.loaded = {}
        self.loaded_run_label = ""
        self.capture_by_label = {}
        self.capture_var.set("")
        self.capture_box.configure(values=())
        self.selection_valid = False
        self.preview_photo = None
        self.preview_canvas.delete("all")
        self.preview_legend_var.set(
            "Grey dotted = current ROI default; blue = reviewed location loaded from the selected run."
        )
        self.set_details(status)
        self.load_status_var.set(status)
        self.sync_button_states()

    def on_run_selected(self, _event: tk.Event | None = None) -> None:
        if self.loaded and self.run_var.get() == self.loaded_run_label:
            return
        self.clear_loaded_selection(
            "Run selection changed. Press Load Run to validate it before choosing a position."
        )

    def set_busy(self, busy: bool) -> None:
        self.busy = busy
        self.configure(cursor="watch" if busy else "")
        self.sync_button_states()
        self.update_idletasks()

    def load_run(self) -> None:
        if self.busy:
            return
        selected_label = self.run_var.get()
        self.clear_loaded_selection("Loading and validating the selected run. No motion is possible here.")
        self.set_busy(True)
        try:
            if self.demo_mode:
                if not self.demo_records:
                    raise ValueError("no resolved demo captures were supplied")
                loaded = {
                    "run_id": str(self.request.get("demo_run_id") or "OFFLINE_DEMO_CURRENT_ROOT"),
                    "run_directory": "OFFLINE_EMULATION_ONLY",
                    "captures": self.demo_records,
                }
            else:
                path = self.run_by_label.get(selected_label)
                if path is None:
                    raise ValueError("choose a run first")
                loaded = load_compatible_run_evidence(str(path))
            self.loaded = loaded
            self.loaded_run_label = selected_label
            ordered_capture_ids = [
                capture_id for capture_id in CAPTURE_ORDER if capture_id in loaded["captures"]
            ]
            for capture_id in ordered_capture_ids:
                item = loaded["captures"][capture_id]
                revision = "DEMO" if self.demo_mode else str(item["revision"])
                label = (
                    f"{capture_id}  rev {revision}  {item['target']}  {item['view']}  "
                    f"{str(item.get('raw_image_sha256') or '')[:12]}"
                )
                self.capture_by_label[label] = capture_id
            labels = list(self.capture_by_label)
            self.capture_box.configure(values=labels)
            if not labels:
                raise ValueError("the selected run contains no accepted captures")
            start_capture_id = str(self.request.get("start_capture_id") or "")
            capture_label = next(
                (
                    label
                    for label, capture_id in self.capture_by_label.items()
                    if capture_id == start_capture_id
                ),
                labels[0],
            )
            self.capture_var.set(capture_label)
            self.show_capture()
            self.load_status_var.set(
                f"Loaded and validated {loaded['run_id']} read-only. Choose a capture, then review the route before Move."
            )
        except Exception as exc:
            self.clear_loaded_selection(
                "The selected run was not loaded. Choose another run or Cancel; no motion was requested."
            )
            messagebox.showerror("Incompatible run", str(exc), parent=self)
        finally:
            self.set_busy(False)

    def selected_capture_id(self) -> str:
        capture_id = self.capture_by_label.get(self.capture_var.get())
        if not capture_id:
            raise ValueError("load a run and choose a capture first")
        return capture_id

    def preview_text(self) -> str:
        capture_id = self.selected_capture_id()
        selected = self.selected_record(capture_id)
        item = selected["item"]
        target = str(item["target"])
        tower = TARGET_TOWER[target]
        pose = selected["pose"]
        target_tower = pose[tower]
        final_y = float(target_tower["machine_y_um"])
        current_y = axis_value(self.current, tower, "machine_y_um")
        required = final_y + LOADED_POSITION_CLEARANCE_UM
        held = max(current_y, required)
        inactive = "tower_2" if tower == "tower_1" else "tower_1"
        routes = self.preview_route_rows(selected)
        lines = [
            "*** OFFLINE EMULATION - NO MOTION OR OPERATIONAL EVIDENCE ***" if self.demo_mode else "",
            f"Run: {self.loaded['run_id']}",
            f"Capture: {capture_id}, revision {'DEMO' if self.demo_mode else item['revision']}",
            f"Image source: {item.get('source_label') or item.get('raw_image_path') or 'accepted run evidence'}",
            f"Pose source: {item.get('pose_provenance') or 'recorded accepted-run pose'}",
            f"Raw hash: {item['raw_image_sha256']}",
            f"Active arm: {tower}; inactive arm {inactive} is untouched",
            f"Required clearance: loaded Y {final_y:.3f} + 20000 = {required:.3f} um",
            f"Held elevation target: max(current {current_y:.3f}, required {required:.3f}) = {held:.3f} um",
            "Move order: active Y elevate/verify -> Camera_X -> Camera_Z -> Zoom -> Camera_Y -> active Z -> active X -> final active Y",
            "Then: command recorded setting setpoints -> settle 500 ms -> verify complete pose and settings",
            "",
            "Exact route preview:",
            *[
                f"  {index}. {row['stage']}: {row['current_um']:.3f} -> "
                f"{row['target_um']:.3f} um  (delta {row['delta_um']:+.3f})"
                for index, row in enumerate(routes, start=1)
            ],
            "",
            "Recorded command pose:",
            json.dumps({"camera": pose["camera"], "zoom": pose["zoom"], tower: pose[tower]}, indent=2, sort_keys=True),
            "",
            "Recorded command settings (actuals are comparison evidence only):",
            json.dumps(selected["settings"], indent=2, sort_keys=True),
            "",
            "Recorded setting validation:",
            json.dumps(selected["recorded_setting_validation"], indent=2, sort_keys=True),
        ]
        return "\n".join(lines)

    def selected_record(self, capture_id: str) -> JsonDict:
        if not self.demo_mode:
            return loaded_capture_record(self.loaded, capture_id)
        item = dict(self.demo_records.get(capture_id) or {})
        if not item:
            raise ValueError(f"offline demo has no capture {capture_id}")
        pose = normalize_machine_positions(dict(item.get("pose") or {}))
        return {
            "item": item,
            "review": {"review_session": {"selected_recognition": item.get("loaded_role_seeds", {})}},
            "pose": pose,
            "settings": dict(item.get("settings") or {}),
            "recorded_setting_validation": dict(item.get("recorded_setting_validation") or {}),
        }

    def preview_route_rows(self, selected: JsonDict) -> list[JsonDict]:
        item = selected["item"]
        target = str(item["target"])
        tower = TARGET_TOWER[target]
        tower_number = "1" if tower == "tower_1" else "2"
        pose = selected["pose"]
        target_tower = pose[tower]
        target_camera = pose["camera"]
        final_y = float(target_tower["machine_y_um"])
        current_y = axis_value(self.current, tower, "machine_y_um")
        held_y = max(current_y, final_y + LOADED_POSITION_CLEARANCE_UM)
        route = [
            (f"Align_Y{tower_number}", current_y, held_y),
            ("Camera_X", axis_value(self.current, "camera", "machine_x_um"), float(target_camera["machine_x_um"])),
            ("Camera_Z", axis_value(self.current, "camera", "machine_z_um"), float(target_camera["machine_z_um"])),
            ("Zoom", axis_value(self.current, "zoom", "zoom_um"), axis_value(pose, "zoom", "zoom_um")),
            ("Camera_Y", axis_value(self.current, "camera", "machine_y_um"), float(target_camera["machine_y_um"])),
            (f"Align_Z{tower_number}", axis_value(self.current, tower, "machine_z_um"), float(target_tower["machine_z_um"])),
            (f"Align_X{tower_number}", axis_value(self.current, tower, "machine_x_um"), float(target_tower["machine_x_um"])),
            (f"Align_Y{tower_number}", held_y, final_y),
        ]
        return [
            {
                "stage": stage,
                "current_um": current_um,
                "target_um": target_um,
                "delta_um": target_um - current_um,
            }
            for stage, current_um, target_um in route
        ]

    def show_capture(self) -> None:
        self.selection_valid = False
        try:
            self.set_details(self.preview_text())
            self.selection_valid = True
        except Exception as exc:
            self.set_details(f"Cannot preview selected capture: {exc}")
        try:
            self.render_capture_preview()
        except Exception as exc:
            self.preview_canvas.delete("all")
            self.preview_canvas.create_text(
                500,
                160,
                text=f"Preview unavailable: {exc}",
                fill="#ffb3b3",
                width=900,
            )
            self.preview_legend_var.set(
                "Image/overlay preview unavailable; the read-only pose and route details remain visible below."
            )
        self.sync_button_states()

    def capture_image_path(self, item: JsonDict) -> Path:
        if self.demo_mode:
            return Path(str(item.get("image_path") or ""))
        review_path = Path(str(item.get("review_path") or ""))
        annotated = review_path.with_name("annotated_image.png")
        if annotated.is_file():
            return annotated
        return Path(str(item.get("raw_image_path") or ""))

    def render_capture_preview(self) -> None:
        capture_id = self.selected_capture_id()
        selected = self.selected_record(capture_id)
        item = selected["item"]
        image_path = self.capture_image_path(item)
        self.preview_canvas.delete("all")
        if not image_path.is_file():
            raise FileNotFoundError(f"loaded preview image is missing: {image_path}")
        try:
            source_photo = tk.PhotoImage(file=str(image_path))
        except tk.TclError as exc:
            raise ValueError(
                f"cannot render {image_path.name}; accepted run previews normally use annotated_image.png"
            ) from exc
        factor = max(
            1,
            int(math.ceil(source_photo.width() / 990.0)),
            int(math.ceil(source_photo.height() / 315.0)),
        )
        self.preview_photo = source_photo.subsample(factor, factor) if factor > 1 else source_photo
        self.preview_scale = 1.0 / factor
        width = self.preview_photo.width()
        height = self.preview_photo.height()
        offset_x = max(5.0, (1000.0 - width) / 2.0)
        offset_y = max(5.0, (330.0 - height) / 2.0)
        self.preview_canvas.create_image(
            offset_x,
            offset_y,
            image=self.preview_photo,
            anchor="nw",
        )

        defaults = item.get("default_rois") if self.demo_mode else None
        if not isinstance(defaults, dict):
            role_defaults = self.request.get("role_defaults")
            defaults = (
                role_defaults.get(capture_id, {})
                if isinstance(role_defaults, dict)
                else {}
            )
        default_count = 0
        for role, entry in defaults.items():
            roi = entry.get("roi") if isinstance(entry, dict) else None
            if isinstance(roi, dict) and self.draw_roi(
                roi,
                color=DEFAULT_ROI_COLOR,
                label=f"default: {role}",
                offset_x=offset_x,
                offset_y=offset_y,
            ):
                default_count += 1

        review = selected.get("review")
        session = review.get("review_session") if isinstance(review, dict) else None
        seeds = session.get("selected_recognition") if isinstance(session, dict) else None
        if not isinstance(seeds, dict):
            seeds = item.get("loaded_role_seeds")
        seed_count = 0
        if isinstance(seeds, dict):
            for role, values in seeds.items():
                entries = values if isinstance(values, list) else [values]
                for entry in entries:
                    if not isinstance(entry, dict):
                        continue
                    shape = entry.get("shape")
                    shape_kind = str(entry.get("shape_kind") or "")
                    if isinstance(shape, dict) and self.draw_shape(
                        shape_kind,
                        shape,
                        color=LOADED_SEED_COLOR,
                        label=f"loaded: {role}",
                        offset_x=offset_x,
                        offset_y=offset_y,
                    ):
                        seed_count += 1
        source_note = str(item.get("source_label") or image_path.name)
        empty_note = (
            " Current root has no promoted grey ROI defaults yet."
            if default_count == 0
            else ""
        )
        self.preview_legend_var.set(
            f"Source: {source_note}. Grey defaults: {default_count}; blue loaded reviewed locations: {seed_count}."
            f"{empty_note}"
        )

    def _preview_xy(
        self,
        x: float,
        y: float,
        *,
        offset_x: float,
        offset_y: float,
    ) -> tuple[float, float]:
        return offset_x + x * self.preview_scale, offset_y + y * self.preview_scale

    def draw_roi(
        self,
        roi: JsonDict,
        *,
        color: str,
        label: str,
        offset_x: float,
        offset_y: float,
    ) -> bool:
        try:
            x1, y1 = self._preview_xy(float(roi["x1"]), float(roi["y1"]), offset_x=offset_x, offset_y=offset_y)
            x2, y2 = self._preview_xy(float(roi["x2"]), float(roi["y2"]), offset_x=offset_x, offset_y=offset_y)
        except (KeyError, TypeError, ValueError):
            return False
        if str(roi.get("kind") or "") == "circle":
            self.preview_canvas.create_oval(x1, y1, x2, y2, outline=color, dash=(4, 3), width=2)
        else:
            self.preview_canvas.create_rectangle(x1, y1, x2, y2, outline=color, dash=(4, 3), width=2)
        self.preview_canvas.create_text((x1 + x2) / 2.0, min(y1, y2) - 8, text=label, fill=color, font=("", 8))
        return True

    def draw_shape(
        self,
        shape_kind: str,
        shape: JsonDict,
        *,
        color: str,
        label: str,
        offset_x: float,
        offset_y: float,
    ) -> bool:
        try:
            if shape_kind == "circle":
                x, y = self._preview_xy(float(shape["x"]), float(shape["y"]), offset_x=offset_x, offset_y=offset_y)
                radius = float(shape["radius"]) * self.preview_scale
                self.preview_canvas.create_oval(x - radius, y - radius, x + radius, y + radius, outline=color, dash=(5, 3), width=2)
                label_x, label_y = x, y - radius - 8
            elif shape_kind == "line":
                x1, y1 = self._preview_xy(float(shape["x1"]), float(shape["y1"]), offset_x=offset_x, offset_y=offset_y)
                x2, y2 = self._preview_xy(float(shape["x2"]), float(shape["y2"]), offset_x=offset_x, offset_y=offset_y)
                self.preview_canvas.create_line(x1, y1, x2, y2, fill=color, dash=(5, 3), width=2)
                label_x, label_y = (x1 + x2) / 2.0, (y1 + y2) / 2.0 - 8
            elif shape_kind == "rectangle":
                corners = shape.get("corners")
                if not isinstance(corners, list) or len(corners) < 4:
                    return False
                points = [
                    self._preview_xy(float(corner["x"]), float(corner["y"]), offset_x=offset_x, offset_y=offset_y)
                    for corner in corners[:4]
                ]
                coordinates = [coordinate for point in points for coordinate in point]
                self.preview_canvas.create_polygon(*coordinates, outline=color, fill="", dash=(5, 3), width=2)
                label_x = sum(point[0] for point in points) / 4.0
                label_y = min(point[1] for point in points) - 8
            else:
                return False
        except (KeyError, TypeError, ValueError):
            return False
        self.preview_canvas.create_text(label_x, label_y, text=label, fill=color, font=("", 8))
        return True

    def confirm_move(self) -> None:
        try:
            if not self.selection_matches_run():
                raise ValueError("press Load Run for the currently selected run before choosing Move")
            capture_id = self.selected_capture_id()
            preview = self.preview_text()
            selected = self.selected_record(capture_id)
            item = selected["item"]
            tower = TARGET_TOWER[str(item["target"])]
            route = self.preview_route_rows(selected)
            confirmation = (
                f"Run: {self.loaded['run_id']}\n"
                f"Capture: {capture_id}, revision {item['revision']}\n"
                f"Active arm: {tower}; the other arm is untouched\n\n"
                f"1. Clearance first: {route[0]['stage']} to {route[0]['target_um']:.3f} um.\n"
                "2. Move and verify Camera_X, Camera_Z, Zoom, and Camera_Y.\n"
                "3. Move and verify the active arm Z and X while elevated.\n"
                f"4. Final descent: {route[-1]['stage']} to {route[-1]['target_um']:.3f} um.\n"
                "5. Restore and verify the recorded exposure and illumination settings.\n\n"
                "The exact eight-stage route is shown in the main window. Return this proposal to YASE for guarded execution?"
            )
        except Exception as exc:
            messagebox.showerror("Move unavailable", str(exc), parent=self)
            return
        if self.demo_mode:
            messagebox.showinfo(
                "Offline guarded-move preview",
                preview
                + "\n\nNO MOTION WAS SENT. On the machine, YASE would independently confirm and execute "
                "these eight stages, query every readback, restore settings, and verify the final pose.",
                parent=self,
            )
            return
        if not messagebox.askyesno(
            "Confirm guarded loaded-position move",
            confirmation,
            parent=self,
            icon=messagebox.WARNING,
            default=messagebox.NO,
        ):
            return
        self.result = {
            "cancelled": False,
            "run_directory": self.loaded["run_directory"],
            "run_id": self.loaded["run_id"],
            "capture_id": capture_id,
        }
        self.destroy()

    def preview_resume(self) -> None:
        try:
            capture_id = self.selected_capture_id()
            item = self.selected_record(capture_id)["item"]
        except Exception as exc:
            messagebox.showerror("Resume unavailable", str(exc), parent=self)
            return
        if item.get("checkpoint_complete") is not True:
            messagebox.showwarning(
                "Resume unavailable",
                "This selected capture has no complete checkpoint. The machine workflow would fail closed.",
                parent=self,
            )
            return
        messagebox.showinfo(
            "Offline resume preview",
            f"Selected checkpoint: {capture_id}\n\n"
            "On the machine this is a separate action after the loaded move has been fully verified. It would:\n"
            "1. revalidate the source run, revision, image hash, checkpoint, pose, and settings;\n"
            "2. create a new child run ID while leaving the parent immutable;\n"
            "3. import prerequisite evidence only;\n"
            "4. recapture this same checkpoint without setup motion; and\n"
            "5. open a fresh review with loaded locations in blue.\n\n"
            "Continuation remains blocked until that new capture is accepted. NO STATE OR MOTION WAS CREATED HERE.",
            parent=self,
        )

    def cancel(self) -> None:
        self.result = {"cancelled": True}
        self.destroy()


def main() -> int:
    if len(sys.argv) != 3:
        raise SystemExit("usage: cleanroom_loaded_run_ui.py REQUEST_JSON RESULT_JSON")
    request_path = Path(sys.argv[1])
    result_path = Path(sys.argv[2])
    request = json.loads(request_path.read_text(encoding="utf-8"))
    app = LoadedRunChooser(request)
    app.mainloop()
    result_path.write_text(json.dumps(app.result, indent=2, sort_keys=True), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
