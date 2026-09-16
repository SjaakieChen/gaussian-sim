"""Main-thread Tk subprocess used by Start Run to collect an operator name."""

from __future__ import annotations

import json
import math
import os
import sys
import tempfile
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk
from typing import Any

from cleanroom.configuration import BALL_REFRACTIVE_INDEX_KEY, DEFAULT_BALL_REFRACTIVE_INDEX
from cleanroom.domain.ball_optics import ball_lens_focal_length_um


JsonDict = dict[str, Any]
TOP_VIEW_SCALE_REFERENCE_KEY = "top_view_laser_short_edge_um"
SIDE_VIEW_SCALE_REFERENCE_KEY = "side_view_lasing_to_air_height_um"
FOCAL_LENGTH_BALL_LENS_KEY = "focal_length_ball_lens_um"
LASER_OVERHEAD_KEY = "laser_overhead_um"
BALL_DIAMETER_KEY = "ball_diameter_um"


def positive_distance_um(value: Any, label: str) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label} must be a number greater than zero") from exc
    if not math.isfinite(result) or result <= 0.0:
        raise ValueError(f"{label} must be a number greater than zero")
    return result


def nonnegative_distance_um(value: Any, label: str) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label} must be a number at least zero") from exc
    if not math.isfinite(result) or result < 0.0:
        raise ValueError(f"{label} must be a number at least zero")
    return result


def write_json_atomic(path: Path, payload: JsonDict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent), text=True
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(payload, stream, indent=2, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary_name, path)
    except Exception:
        try:
            os.unlink(temporary_name)
        except OSError:
            pass
        raise


def focus_run_name_entry(root: tk.Tk, entry: ttk.Entry) -> None:
    """Bring the mapped Start Run dialog forward and focus its name field."""

    try:
        if not root.winfo_exists():
            return
        root.lift()
        root.focus_force()
        entry.focus_force()
        entry.icursor(tk.END)
    except tk.TclError:
        # A queued retry may run while the dialog is being destroyed.
        return


def clear_temporary_topmost(root: tk.Tk) -> None:
    """Release the activation aid without failing during dialog shutdown."""

    try:
        if root.winfo_exists():
            root.attributes("-topmost", False)
    except tk.TclError:
        return


def run_dialog(request: JsonDict) -> JsonDict:
    root = tk.Tk()
    root.withdraw()
    root.title(str(request.get("title") or "Start cleanroom run"))
    root.resizable(False, False)
    result: JsonDict = {"action": "cancelled", "cancelled": True}
    name_var = tk.StringVar()
    top_scale_var = tk.StringVar(
        value=f"{float(request.get(TOP_VIEW_SCALE_REFERENCE_KEY, 500.0)):g}"
    )
    side_scale_var = tk.StringVar(
        value=f"{float(request.get(SIDE_VIEW_SCALE_REFERENCE_KEY, 150.0)):g}"
    )
    focal_length_var = tk.StringVar()
    laser_overhead_var = tk.StringVar(
        value=f"{float(request.get(LASER_OVERHEAD_KEY, 50.0)):g}"
    )
    ball_diameter_var = tk.StringVar(
        value=str(request.get(BALL_DIAMETER_KEY, 500))
    )
    index = request.get(BALL_REFRACTIVE_INDEX_KEY, DEFAULT_BALL_REFRACTIVE_INDEX)
    refractive_index_var = tk.StringVar(
        value="1.760" if index == DEFAULT_BALL_REFRACTIVE_INDEX else str(index)
    )

    def update_focal_length(*_args: Any) -> None:
        try:
            focal_length_var.set(str(ball_lens_focal_length_um(
                ball_diameter_var.get(), refractive_index_var.get())))
        except ValueError:
            focal_length_var.set("")

    ball_diameter_var.trace_add("write", update_focal_length)
    refractive_index_var.trace_add("write", update_focal_length)
    update_focal_length()

    frame = ttk.Frame(root, padding=14)
    frame.grid(row=0, column=0, sticky="nsew")
    ttk.Label(
        frame,
        text=str(request.get("prompt") or "Enter a name for this run."),
        wraplength=360,
        justify="left",
    ).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 8))
    entry = ttk.Entry(frame, textvariable=name_var, width=42)
    entry.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, 12))

    scale_frame = ttk.LabelFrame(frame, text="Run geometry - set once", padding=8)
    scale_frame.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(0, 12))
    scale_frame.columnconfigure(1, weight=1)
    ttk.Label(scale_frame, text="Top rectangle short-edge scale (um)").grid(
        row=0, column=0, sticky="w", padx=(0, 8), pady=2
    )
    ttk.Entry(scale_frame, textvariable=top_scale_var, width=12).grid(
        row=0, column=1, sticky="ew", pady=2
    )
    ttk.Label(scale_frame, text="Side lasing-to-air height (um)").grid(
        row=1, column=0, sticky="w", padx=(0, 8), pady=2
    )
    ttk.Entry(scale_frame, textvariable=side_scale_var, width=12).grid(
        row=1, column=1, sticky="ew", pady=2
    )
    ttk.Label(scale_frame, text="Ball diameter (um)").grid(
        row=2, column=0, sticky="w", padx=(0, 8), pady=2
    )
    ttk.Entry(scale_frame, textvariable=ball_diameter_var, width=12).grid(
        row=2, column=1, sticky="ew", pady=2
    )
    ttk.Label(scale_frame, text="Ball refractive index").grid(
        row=3, column=0, sticky="w", padx=(0, 8), pady=2
    )
    ttk.Entry(scale_frame, textvariable=refractive_index_var, width=12).grid(
        row=3, column=1, sticky="ew", pady=2
    )
    ttk.Label(scale_frame, text="Calculated focal length from surface (um)").grid(
        row=4, column=0, sticky="w", padx=(0, 8), pady=2
    )
    ttk.Entry(scale_frame, textvariable=focal_length_var, state="readonly", width=12).grid(
        row=4, column=1, sticky="ew", pady=2
    )
    ttk.Label(scale_frame, text="Laser overhead (um)").grid(
        row=5, column=0, sticky="w", padx=(0, 8), pady=2
    )
    ttk.Entry(scale_frame, textvariable=laser_overhead_var, width=12).grid(
        row=5, column=1, sticky="ew", pady=2
    )
    ttk.Label(
        scale_frame,
        text=(
            "The first two values calibrate image scale. Diameter and refractive index "
            "calculate the focal surface gap in air, rounded to the nearest whole um. "
            "These lens values apply to both balls. Laser overhead is subtracted from the measured "
            "trench-left to trench-right span. Ball diameter applies to both balls "
            "and sets their physical outlines and placement clearances."
        ),
        wraplength=350,
        justify="left",
    ).grid(row=6, column=0, columnspan=2, sticky="w", pady=(6, 0))

    def submit(_event: tk.Event[Any] | None = None) -> None:
        nonlocal result
        try:
            top_scale_um = positive_distance_um(
                top_scale_var.get(),
                "Top rectangle short-edge scale",
            )
            side_scale_um = positive_distance_um(
                side_scale_var.get(),
                "Side lasing-to-air height",
            )
            laser_overhead_um = nonnegative_distance_um(
                laser_overhead_var.get(),
                "Laser overhead",
            )
            ball_diameter_um = positive_distance_um(
                ball_diameter_var.get(),
                "Ball diameter",
            )
            refractive_index = positive_distance_um(
                refractive_index_var.get(), "Ball refractive index")
            focal_length_um = ball_lens_focal_length_um(ball_diameter_um, refractive_index)
            positive_distance_um(focal_length_um, "Focal length ball lens")
        except ValueError as exc:
            messagebox.showerror("Invalid run geometry", str(exc), parent=root)
            return
        result = {
            "action": "submitted",
            "cancelled": False,
            "run_name": name_var.get(),
            TOP_VIEW_SCALE_REFERENCE_KEY: top_scale_um,
            SIDE_VIEW_SCALE_REFERENCE_KEY: side_scale_um,
            FOCAL_LENGTH_BALL_LENS_KEY: focal_length_um,
            LASER_OVERHEAD_KEY: laser_overhead_um,
            BALL_DIAMETER_KEY: ball_diameter_um,
            BALL_REFRACTIVE_INDEX_KEY: refractive_index,
            "measurement_scale_source": "operator_start_run_dialog",
            "placement_parameters_source": "operator_start_run_dialog",
        }
        root.destroy()

    def cancel() -> None:
        root.destroy()

    ttk.Button(frame, text="Start Run", command=submit).grid(row=3, column=0, sticky="e", padx=(0, 6))
    ttk.Button(frame, text="Cancel", command=cancel).grid(row=3, column=1, sticky="w")
    root.protocol("WM_DELETE_WINDOW", cancel)
    root.bind("<Return>", submit)
    root.bind("<Escape>", lambda _event: cancel())
    root.update_idletasks()
    root.eval("tk::PlaceWindow . center")
    root.deiconify()
    root.lift()
    root.grab_set()
    # The dialog is a subprocess window. On Windows, focus_set() before the
    # window is mapped can leave TestMaster/YASE owning keyboard focus. Make
    # the entry active after mapping and retry once after window activation.
    root.attributes("-topmost", True)
    root.after_idle(lambda: focus_run_name_entry(root, entry))
    root.after(100, lambda: focus_run_name_entry(root, entry))
    root.after(250, lambda: clear_temporary_topmost(root))
    root.mainloop()
    return result


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        raise SystemExit("usage: _cleanroom_run_name_subprocess_runner.py REQUEST_JSON RESULT_JSON")
    request_path = Path(argv[0])
    result_path = Path(argv[1])
    request = json.loads(request_path.read_text(encoding="utf-8"))
    if not isinstance(request, dict):
        raise ValueError("request JSON root must be an object")
    write_json_atomic(result_path, run_dialog(request))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
