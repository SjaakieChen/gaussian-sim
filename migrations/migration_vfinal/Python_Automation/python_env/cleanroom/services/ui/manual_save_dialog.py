"""Native image-archive selection dialog and operator-facing labels."""
from __future__ import annotations

from typing import Any

JsonDict = dict[str, Any]

CUSTOM_SAVE_LABEL = "custom"


def run_manual_save_selection_ui(
    image_path: str,
    *,
    choices: list[JsonDict],
    machine_positions: JsonDict,
    camera_settings: JsonDict,
    capture_pose_pair: JsonDict,
    pose_delta: JsonDict,
) -> JsonDict:
    import tkinter as tk
    from tkinter import ttk

    root = tk.Tk()
    root.title("Cleanroom Manual Save Position v3 - read only")
    root.geometry("980x680")
    root.minsize(760, 520)
    result: JsonDict = {"cancelled": True}
    selected_label = tk.StringVar(value="")
    custom_name = tk.StringVar(value="")
    root.columnconfigure(0, weight=3)
    root.columnconfigure(1, weight=2)
    root.rowconfigure(0, weight=1)

    preview_frame = ttk.Frame(root, padding=8)
    preview_frame.grid(row=0, column=0, sticky="nsew")
    preview_frame.columnconfigure(0, weight=1)
    preview_frame.rowconfigure(0, weight=1)
    canvas = tk.Canvas(preview_frame, background="#111111", highlightthickness=0)
    canvas.grid(row=0, column=0, sticky="nsew")
    photo_ref: dict[str, Any] = {}
    try:
        from PIL import Image, ImageTk

        image = Image.open(image_path)
        image.thumbnail((620, 560), Image.LANCZOS)
        photo = ImageTk.PhotoImage(image)
        photo_ref["photo"] = photo
        canvas.create_image(10, 10, image=photo, anchor="nw")
        canvas.configure(scrollregion=(0, 0, max(photo.width(), 620), max(photo.height(), 560)))
    except Exception as exc:
        canvas.create_text(
            20,
            20,
            text=f"Image preview unavailable\n{image_path}\n{type(exc).__name__}: {exc}",
            anchor="nw",
            fill="#ffffff",
            font=("Segoe UI", 10),
        )

    panel = ttk.Frame(root, padding=10)
    panel.grid(row=0, column=1, sticky="nsew")
    panel.columnconfigure(0, weight=1)
    panel.rowconfigure(5, weight=1)
    ttk.Label(
        panel,
        text="This tool only records the current values and image. It does not move a stage or change settings.",
        wraplength=340,
    ).grid(row=0, column=0, sticky="ew", pady=(0, 10))
    ttk.Label(panel, text="Position label").grid(row=1, column=0, sticky="w")
    labels = [str(choice["save_label"]) for choice in choices] + [CUSTOM_SAVE_LABEL]
    display_by_label = {
        str(choice["save_label"]): manual_save_choice_display_text(choice)
        for choice in choices
    }
    combo = ttk.Combobox(panel, values=labels, textvariable=selected_label, state="readonly")
    combo.grid(row=2, column=0, sticky="ew", pady=(4, 10))
    ttk.Label(panel, text="Custom name (used when Position label = custom)").grid(row=3, column=0, sticky="w")
    custom_entry = ttk.Entry(panel, textvariable=custom_name, state="disabled")
    custom_entry.grid(row=4, column=0, sticky="ew", pady=(4, 10))
    details = tk.Text(panel, height=24, wrap="none")
    details.grid(row=5, column=0, sticky="nsew")
    details.insert("end", "Pose immediately before grab\n")
    details.insert(
        "end",
        flattened_values_text(capture_pose_pair["machine_positions_before_grab_um"]),
    )
    details.insert("end", "\nPose immediately after grab\n")
    details.insert(
        "end",
        flattened_values_text(capture_pose_pair["machine_positions_after_grab_um"]),
    )
    details.insert("end", "\nObserved after-minus-before difference (diagnostic only)\n")
    details.insert("end", flattened_values_text(pose_delta))
    details.insert("end", "\nCamera and light\n")
    details.insert("end", flattened_values_text(camera_settings))
    details.configure(state="disabled")
    selected_display = ttk.Label(panel, text="", wraplength=340)
    selected_display.grid(row=6, column=0, sticky="ew", pady=(8, 8))
    button_row = ttk.Frame(panel)
    button_row.grid(row=7, column=0, sticky="e")
    save_button = ttk.Button(button_row, text="Save image + pose", state="disabled")
    cancel_button = ttk.Button(button_row, text="Cancel")
    save_button.grid(row=0, column=0, padx=(0, 6))
    cancel_button.grid(row=0, column=1)

    def on_select(_event: Any = None) -> None:
        value = selected_label.get()
        is_custom = value == CUSTOM_SAVE_LABEL
        custom_entry.configure(state="normal" if is_custom else "disabled")
        selected_display.configure(
            text="Enter the archive name below." if is_custom else display_by_label.get(value, "")
        )
        save_button.configure(
            state="normal" if value and (not is_custom or custom_name.get().strip()) else "disabled"
        )

    custom_name.trace_add("write", lambda *_args: on_select())

    def on_save() -> None:
        value = selected_label.get().strip()
        name = custom_name.get().strip()
        if value and (value != CUSTOM_SAVE_LABEL or name):
            result.clear()
            result.update(
                {
                    "cancelled": False,
                    "selected_save_label": value,
                    "custom_save_name": name if value == CUSTOM_SAVE_LABEL else "",
                }
            )
            root.destroy()

    def on_cancel() -> None:
        result.clear()
        result.update({"cancelled": True})
        root.destroy()

    combo.bind("<<ComboboxSelected>>", on_select)
    save_button.configure(command=on_save)
    cancel_button.configure(command=on_cancel)
    root.protocol("WM_DELETE_WINDOW", on_cancel)
    root.mainloop()
    return result


def manual_save_choice_display_text(choice: JsonDict) -> str:
    """Return one concise label plus any required manual calibration setup."""

    display = str(choice.get("display_label") or choice.get("save_label") or "")
    intent = choice.get("calibration_intent")
    if not isinstance(intent, dict):
        return display
    instruction = str(intent.get("operator_instruction") or "").strip()
    if not instruction:
        return display
    return (
        f"{display}\n\nRequired manual setup (this saver will not move anything):\n"
        f"{instruction}\n\nIf the captured image does not match, Cancel, reposition, and run "
        "Manual Save again."
    )


def flattened_values_text(payload: JsonDict, *, prefix: str = "") -> str:
    lines: list[str] = []
    for key in sorted(payload):
        value = payload[key]
        label = f"{prefix}{key}"
        if isinstance(value, dict):
            lines.append(flattened_values_text(value, prefix=f"{label}."))
        else:
            lines.append(f"{label}: {value}")
    return "\n".join(line for line in lines if line) + ("\n" if lines else "")
