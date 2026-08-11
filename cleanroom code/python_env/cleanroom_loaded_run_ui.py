"""Read-only run loader and explicit loaded-position move chooser.

The UI never moves hardware. It validates evidence, shows recorded overlays,
poses, settings, and deltas, then returns one operator-confirmed selection to
the workflow. YASE remains the only motion owner.
"""

from __future__ import annotations

import json
import sys
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk
from typing import Any

from cleanroom_workflow import (
    LOADED_POSITION_CLEARANCE_UM,
    TARGET_TOWER,
    axis_value,
    load_compatible_run_evidence,
    loaded_capture_record,
    normalize_machine_positions,
)


JsonDict = dict[str, Any]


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
        self.current = normalize_machine_positions(dict(request.get("machine_positions_um") or {}))
        self.evidence_root = Path(str(request.get("evidence_root_dir") or "log/cleanroom_run_evidence"))
        self.loaded: JsonDict = {}
        self.run_by_label: dict[str, Path] = {}
        self.capture_by_label: dict[str, str] = {}

        self.title("Cleanroom Load Run - read only until Move is confirmed")
        self.geometry("900x680")
        self.lift()
        self.attributes("-topmost", True)
        self.after(200, lambda: self.attributes("-topmost", False))

        outer = ttk.Frame(self, padding=10)
        outer.pack(fill="both", expand=True)
        ttk.Label(
            outer,
            text="Load Run is read-only. Selecting a capture is preview-only. The Move button returns a guarded proposal to YASE.",
            wraplength=850,
        ).pack(anchor="w", pady=(0, 8))

        self.run_var = tk.StringVar()
        runs = discover_run_directories(self.evidence_root)
        for path in runs:
            label = f"{path.name}  ({path.stat().st_mtime_ns})"
            self.run_by_label[label] = path
        self.run_box = ttk.Combobox(outer, textvariable=self.run_var, values=list(self.run_by_label), state="readonly")
        self.run_box.pack(fill="x")
        if self.run_by_label:
            self.run_var.set(next(iter(self.run_by_label)))
        ttk.Button(outer, text="Load Run (read only)", command=self.load_run).pack(fill="x", pady=5)

        self.capture_var = tk.StringVar()
        self.capture_box = ttk.Combobox(outer, textvariable=self.capture_var, state="readonly")
        self.capture_box.pack(fill="x", pady=(6, 4))
        self.capture_box.bind("<<ComboboxSelected>>", lambda _event: self.show_capture())

        self.details = tk.Text(outer, height=25, wrap="word")
        self.details.pack(fill="both", expand=True, pady=6)
        self.details.configure(state="disabled")

        actions = ttk.Frame(outer)
        actions.pack(fill="x")
        ttk.Button(actions, text="Move to loaded position", command=self.confirm_move).pack(side="left", fill="x", expand=True)
        ttk.Button(actions, text="Cancel", command=self.cancel).pack(side="left", fill="x", expand=True, padx=(6, 0))
        self.protocol("WM_DELETE_WINDOW", self.cancel)

    def set_details(self, text: str) -> None:
        self.details.configure(state="normal")
        self.details.delete("1.0", "end")
        self.details.insert("1.0", text)
        self.details.configure(state="disabled")

    def load_run(self) -> None:
        path = self.run_by_label.get(self.run_var.get())
        if path is None:
            messagebox.showwarning("No run", "Choose a run first.")
            return
        try:
            loaded = load_compatible_run_evidence(str(path))
        except Exception as exc:
            messagebox.showerror("Incompatible run", str(exc))
            return
        self.loaded = loaded
        self.capture_by_label = {}
        for capture_id, item in loaded["captures"].items():
            label = f"{capture_id}  rev {item['revision']}  {item['target']}  {item['view']}  {item['raw_image_sha256'][:12]}"
            self.capture_by_label[label] = capture_id
        labels = list(self.capture_by_label)
        self.capture_box.configure(values=labels)
        if labels:
            self.capture_var.set(labels[-1])
            self.show_capture()

    def selected_capture_id(self) -> str:
        capture_id = self.capture_by_label.get(self.capture_var.get())
        if not capture_id:
            raise ValueError("load a run and choose a capture first")
        return capture_id

    def preview_text(self) -> str:
        capture_id = self.selected_capture_id()
        selected = loaded_capture_record(self.loaded, capture_id)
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
        lines = [
            f"Run: {self.loaded['run_id']}",
            f"Capture: {capture_id}, revision {item['revision']}",
            f"Raw hash: {item['raw_image_sha256']}",
            f"Active arm: {tower}; inactive arm {inactive} is untouched",
            f"Required clearance: loaded Y {final_y:.3f} + 20000 = {required:.3f} um",
            f"Held elevation target: max(current {current_y:.3f}, required {required:.3f}) = {held:.3f} um",
            "Move order: active Y elevate/verify -> Camera_X -> Camera_Z -> Zoom -> Camera_Y -> active Z -> active X -> final active Y",
            "Then: command recorded setting setpoints -> settle 500 ms -> verify complete pose and settings",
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

    def show_capture(self) -> None:
        try:
            self.set_details(self.preview_text())
        except Exception as exc:
            self.set_details(f"Cannot preview selected capture: {exc}")

    def confirm_move(self) -> None:
        try:
            capture_id = self.selected_capture_id()
            preview = self.preview_text()
        except Exception as exc:
            messagebox.showerror("Move unavailable", str(exc))
            return
        if not messagebox.askyesno(
            "Confirm guarded loaded-position move",
            preview + "\n\nReturn this exact proposal to YASE for guarded execution?",
        ):
            return
        self.result = {
            "cancelled": False,
            "run_directory": self.loaded["run_directory"],
            "run_id": self.loaded["run_id"],
            "capture_id": capture_id,
        }
        self.destroy()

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
