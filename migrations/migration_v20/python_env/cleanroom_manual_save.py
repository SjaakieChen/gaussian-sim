"""Independent read-only machine-position and CAM_12 image archiver.

This is the self-contained cleanroom port of V10's entry save-position tool.
It records queried values supplied by YASE and copies an already-grabbed image;
it has no hardware API and never returns a movement target.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
from datetime import datetime, timezone
from typing import Any

from cleanroom_workflow import CAPTURE_SPECS, SCHEMA_VERSION, capture_contract_payload

try:
    from tmpython.statement import TMPythonStatementJ
except Exception:  # pragma: no cover - developer machines do not have TMPython

    class TMPythonStatementJ:  # type: ignore[no-redef]
        """Local fallback used by repository tests."""


JsonDict = dict[str, Any]
ATOMIC_REPLACE_ATTEMPTS = 20
ATOMIC_REPLACE_RETRY_SECONDS = 0.05
MANUAL_SAVE_CONTRACT_VERSION = 2
MANUAL_SAVE_COMMAND = "save_position_image_archive"

# Canonical current-root operator choices. Historical migration labels are deliberately
# not exposed here, so a newly saved record cannot revive a stale position ID.
MANUAL_SAVE_CHOICES: tuple[JsonDict, ...] = (
    {"save_label": "1.0", "position_id": "1.0", "settings_source_position_id": "1.1", "position_label": "ball_1_calibration_clearance", "source": "canonical_calibration_approach"},
    {"save_label": "1.1", "position_id": "1.1", "position_label": "pickup_b1_lowered_vacuum", "source": "standard_position"},
    *(
        {
            "save_label": capture_id,
            "position_id": str(spec["position_id"]),
            "position_label": f"{spec['view']}_{spec['target_kind']}",
            "target": str(spec["target"]),
            "view": str(spec["view"]),
            "target_kind": str(spec["target_kind"]),
        }
        for capture_id, spec in CAPTURE_SPECS.items()
        if str(spec["target"]) == "ball_1"
    ),
    {"save_label": "5.0", "position_id": "5.0", "settings_source_position_id": "5.1", "position_label": "ball_2_calibration_clearance", "source": "canonical_calibration_approach"},
    {"save_label": "5.1", "position_id": "5.1", "position_label": "pickup_ball_2_vac", "source": "standard_position"},
    *(
        {
            "save_label": capture_id,
            "position_id": str(spec["position_id"]),
            "position_label": f"{spec['view']}_{spec['target_kind']}",
            "target": str(spec["target"]),
            "view": str(spec["view"]),
            "target_kind": str(spec["target_kind"]),
        }
        for capture_id, spec in CAPTURE_SPECS.items()
        if str(spec["target"]) == "ball_2"
    ),
    {"save_label": "9.0", "position_id": "9.0", "position_label": "final_ball_placement", "source": "final_position"},
)
CUSTOM_SAVE_LABEL = "custom"


class CleanroomManualSavePositionStep(TMPythonStatementJ):
    """TMPython entry point for the independent manual archive."""

    def run(self, params_in: JsonDict) -> JsonDict:
        try:
            return save_position_image_archive(params_in)
        except Exception as exc:  # pragma: no cover - machine fail-closed boundary
            result = {
                "schema_version": SCHEMA_VERSION,
                "manual_save_contract_version": MANUAL_SAVE_CONTRACT_VERSION,
                "ok": False,
                "action": "manual_save_position_failed",
                "status": f"CleanroomManualSavePositionStep failed: {exc}",
                "read_only": True,
                "move_count": 0,
                "operational_memory_updated": False,
                "traceback": traceback.format_exc(),
            }
            try:
                write_json_atomic(result, params_in.get("output_path"))
            except Exception:
                pass
            return result


def choices_payload() -> list[JsonDict]:
    result: list[JsonDict] = []
    for raw in MANUAL_SAVE_CHOICES:
        choice = dict(raw)
        choice.setdefault("settings_source_position_id", choice["position_id"])
        choice["display_label"] = f"{choice['save_label']} - {choice['position_label']}"
        result.append(choice)
    return result


def save_position_image_archive(params_in: JsonDict) -> JsonDict:
    """Save one exact image plus current pose without touching run memory."""

    require_manual_save_request(params_in)
    ui_result = as_dict(params_in.get("ui_result"))
    selected_label = str(
        params_in.get("selected_save_label")
        or params_in.get("save_label")
        or ui_result.get("selected_save_label")
        or ""
    ).strip()
    custom_name = str(
        params_in.get("custom_save_name")
        or params_in.get("custom_name")
        or ui_result.get("custom_save_name")
        or ""
    ).strip()
    if not selected_label and truthy(ui_result.get("cancelled")):
        result = cancelled_response()
        write_json_atomic(result, params_in.get("output_path"))
        return result

    capture_pose_pair = required_capture_pose_pair(params_in)
    machine_positions = capture_pose_pair["machine_positions_before_grab_um"]
    pose_delta = machine_position_delta(
        capture_pose_pair["machine_positions_before_grab_um"],
        capture_pose_pair["machine_positions_after_grab_um"],
    )
    camera_settings = camera_settings_payload(params_in, machine_positions)
    choices = choices_payload()
    if not selected_label:
        ui_result = open_manual_save_ui(
            required_text(params_in, "image_path"),
            choices=choices,
            machine_positions=machine_positions,
            camera_settings=camera_settings,
            capture_pose_pair=capture_pose_pair,
            pose_delta=pose_delta,
        )
        if truthy(ui_result.get("cancelled")):
            result = cancelled_response()
            write_json_atomic(result, params_in.get("output_path"))
            return result
        selected_label = str(ui_result.get("selected_save_label") or "").strip()
        custom_name = str(ui_result.get("custom_save_name") or "").strip()

    choice_by_label = {choice["save_label"]: choice for choice in choices}
    if selected_label == CUSTOM_SAVE_LABEL:
        if not custom_name:
            raise ValueError("enter a custom save-position name")
        choice = {
            "save_label": CUSTOM_SAVE_LABEL,
            "position_id": CUSTOM_SAVE_LABEL,
            "position_label": custom_name,
            "settings_source_position_id": CUSTOM_SAVE_LABEL,
            "source": "operator_named_custom_position",
        }
        archive_label = custom_name
    elif selected_label in choice_by_label:
        choice = choice_by_label[selected_label]
        archive_label = selected_label
    else:
        raise ValueError(
            f"unsupported save label {selected_label!r}; expected one of "
            + ", ".join([*choice_by_label, CUSTOM_SAVE_LABEL])
        )

    raw_archive_root = params_in.get("archive_root")
    archive_root = (
        absolute_path(raw_archive_root, "archive_root")
        if raw_archive_root
        else default_manual_archive_root()
    )
    source_image = absolute_path(params_in.get("image_path"), "image_path")
    if not source_image.is_file():
        raise FileNotFoundError(f"manual-save image was not found at {source_image}")

    saved_at_utc = utc_now_text()
    folder, copy_number = next_archive_folder(
        archive_root / safe_path_component(archive_label), saved_at_utc
    )
    saved_image = folder / f"image{source_image.suffix or '.bmp'}"
    metadata_path = folder / "metadata.json"
    source_hash = sha256_file(source_image)
    copy_file_atomic(source_image, saved_image)
    saved_hash = sha256_file(saved_image)
    if saved_hash != source_hash:
        raise ValueError(
            f"manual-save image hash mismatch: source {source_hash}, copy {saved_hash}"
        )

    analog_readbacks = analog_readbacks_payload(params_in)
    metadata = {
        "schema_version": SCHEMA_VERSION,
        "manual_save_contract_version": MANUAL_SAVE_CONTRACT_VERSION,
        "record_type": "cleanroom_manual_saved_position_image",
        "archive_type": "manual_save_position_image",
        "read_only": True,
        "run_scoped": False,
        "operational_memory_updated": False,
        "move_count": 0,
        "save_label": archive_label,
        "position_id": choice["position_id"],
        "position_label": choice["position_label"],
        "settings_source_position_id": choice["settings_source_position_id"],
        "target": choice.get("target"),
        "view": choice.get("view"),
        "capture_contract": (
            capture_contract_payload(selected_label)
            if selected_label in CAPTURE_SPECS
            else None
        ),
        "copy_number": copy_number,
        "saved_at_utc": saved_at_utc,
        "source_image_path": machine_path_text(source_image),
        "saved_image_path": machine_path_text(saved_image),
        "saved_metadata_path": machine_path_text(metadata_path),
        "archive_folder": machine_path_text(folder),
        "archive_root_relative_to_python_env": portable_python_env_path(archive_root),
        "archive_folder_relative_to_python_env": portable_python_env_path(folder),
        "saved_image_relative_to_python_env": portable_python_env_path(saved_image),
        "saved_metadata_relative_to_python_env": portable_python_env_path(metadata_path),
        "machine_positions_um": machine_positions,
        "machine_positions_before_grab_um": capture_pose_pair[
            "machine_positions_before_grab_um"
        ],
        "machine_positions_after_grab_um": capture_pose_pair[
            "machine_positions_after_grab_um"
        ],
        "observed_machine_position_delta_during_grab_um": pose_delta,
        "pose_evidence_kind": capture_pose_pair["pose_evidence_kind"],
        "camera_settings": camera_settings,
        "lighting_settings": {
            key: camera_settings[key]
            for key in ("Illu_Coax", "Illu_1", "Illu_2")
            if key in camera_settings
        },
        "analog_readbacks": analog_readbacks,
        "source_image_sha256": source_hash,
        "saved_image_sha256": saved_hash,
        "operator_selection": {
            "selected_save_label": selected_label,
            "custom_save_name": custom_name or None,
            "ui_result": ui_result,
        },
    }
    write_json_atomic(metadata, metadata_path)
    result = {
        "schema_version": SCHEMA_VERSION,
        "manual_save_contract_version": MANUAL_SAVE_CONTRACT_VERSION,
        "ok": True,
        "action": "manual_save_position_archived",
        "status": f"saved manual position/image {archive_label} copy {copy_number:03d}",
        "read_only": True,
        "run_scoped": False,
        "operational_memory_updated": False,
        "move_count": 0,
        "save_label": archive_label,
        "copy_number": copy_number,
        "archive_folder": machine_path_text(folder),
        "archive_root_relative_to_python_env": portable_python_env_path(archive_root),
        "archive_folder_relative_to_python_env": portable_python_env_path(folder),
        "saved_image_path": machine_path_text(saved_image),
        "saved_image_relative_to_python_env": portable_python_env_path(saved_image),
        "saved_metadata_path": machine_path_text(metadata_path),
        "saved_metadata_relative_to_python_env": portable_python_env_path(metadata_path),
        "source_image_sha256": source_hash,
        "saved_image_sha256": saved_hash,
        "pose_evidence_kind": capture_pose_pair["pose_evidence_kind"],
        "observed_machine_position_delta_during_grab_um": pose_delta,
    }
    write_json_atomic(result, params_in.get("output_path"))
    return result


def cancelled_response() -> JsonDict:
    return {
        "schema_version": SCHEMA_VERSION,
        "manual_save_contract_version": MANUAL_SAVE_CONTRACT_VERSION,
        "ok": True,
        "action": "manual_save_position_cancelled",
        "status": "operator cancelled manual save-position archive",
        "read_only": True,
        "run_scoped": False,
        "operational_memory_updated": False,
        "archive_saved": False,
        "move_count": 0,
    }


def default_manual_archive_root() -> Path:
    """Mirror the deployed ``python_env/log`` layout on every checkout."""

    return Path(__file__).resolve().parent / "log" / "manual_saved_position_images"


def portable_python_env_path(path: Path) -> str | None:
    """Return a slash-separated path that survives migration-back copying."""

    python_env = Path(__file__).resolve().parent
    try:
        return path.resolve().relative_to(python_env).as_posix()
    except ValueError:
        return None


def required_machine_positions(params_in: JsonDict) -> JsonDict:
    nested = as_dict(params_in.get("machine_positions_um"))
    if nested:
        return normalized_machine_positions(nested, "machine_positions_um")

    result = {}
    for stage in ("camera", "tower_1", "tower_2"):
        result[stage] = {
            axis: finite_float(params_in.get(f"{stage}_{axis}"), f"{stage}_{axis}")
            for axis in ("machine_x_um", "machine_y_um", "machine_z_um")
        }
    result["zoom"] = {"zoom_um": finite_float(params_in.get("zoom_um"), "zoom_um")}
    return result


def normalized_machine_positions(payload: JsonDict, context: str) -> JsonDict:
    result = {
        stage: {
            axis: finite_float(
                as_dict(payload.get(stage)).get(axis), f"{context}.{stage}.{axis}"
            )
            for axis in ("machine_x_um", "machine_y_um", "machine_z_um")
        }
        for stage in ("camera", "tower_1", "tower_2")
    }
    result["zoom"] = {
        "zoom_um": finite_float(
            as_dict(payload.get("zoom")).get("zoom_um"), f"{context}.zoom.zoom_um"
        )
    }
    return result


def flat_machine_positions(params_in: JsonDict, prefix: str) -> JsonDict:
    result: JsonDict = {}
    for stage in ("camera", "tower_1", "tower_2"):
        result[stage] = {
            axis: finite_float(
                params_in.get(f"{prefix}{stage}_{axis}"), f"{prefix}{stage}_{axis}"
            )
            for axis in ("machine_x_um", "machine_y_um", "machine_z_um")
        }
    result["zoom"] = {
        "zoom_um": finite_float(params_in.get(f"{prefix}zoom_um"), f"{prefix}zoom_um")
    }
    return result


def required_capture_pose_pair(params_in: JsonDict) -> JsonDict:
    """Return the pose immediately before and after the archived camera grab.

    Contract v2 YASE sends the flat before/after fields used by ordinary
    cleanroom capture evidence. The nested form is useful to offsite callers.
    Legacy single-pose callers remain readable, but their metadata explicitly
    says that the image was not bracketed.
    """

    before_nested = as_dict(params_in.get("machine_positions_before_grab_um"))
    after_nested = as_dict(params_in.get("machine_positions_after_grab_um"))
    if before_nested or after_nested:
        if not before_nested or not after_nested:
            raise ValueError("both before-grab and after-grab machine positions are required")
        before = normalized_machine_positions(
            before_nested, "machine_positions_before_grab_um"
        )
        after = normalized_machine_positions(
            after_nested, "machine_positions_after_grab_um"
        )
        kind = "query_stage_before_and_after_grab"
    elif any(key.startswith(("before_", "after_")) for key in params_in):
        before = flat_machine_positions(params_in, "before_")
        after = flat_machine_positions(params_in, "after_")
        kind = "query_stage_before_and_after_grab"
    else:
        before = required_machine_positions(params_in)
        after = json.loads(json.dumps(before))
        kind = "legacy_single_pose_not_bracketed"
    return {
        "machine_positions_before_grab_um": before,
        "machine_positions_after_grab_um": after,
        "pose_evidence_kind": kind,
    }


def machine_position_delta(before: JsonDict, after: JsonDict) -> JsonDict:
    """Record after-minus-before readback differences without imposing a gate."""

    result: JsonDict = {}
    for stage in ("camera", "tower_1", "tower_2"):
        result[stage] = {
            axis: float(after[stage][axis]) - float(before[stage][axis])
            for axis in ("machine_x_um", "machine_y_um", "machine_z_um")
        }
    result["zoom"] = {
        "zoom_um": float(after["zoom"]["zoom_um"]) - float(before["zoom"]["zoom_um"])
    }
    return result


def camera_settings_payload(params_in: JsonDict, positions: JsonDict) -> JsonDict:
    supplied = as_dict(params_in.get("camera_settings"))
    result: JsonDict = {"zoom_um": positions["zoom"]["zoom_um"]}
    if supplied.get("source"):
        result["source"] = str(supplied["source"])
    aliases = {
        "exposure": ("exposure", "camera_exposure"),
        "Illu_Coax": ("Illu_Coax", "illu_coax"),
        "Illu_1": ("Illu_1", "illu_1"),
        "Illu_2": ("Illu_2", "illu_2"),
    }
    for output_name, keys in aliases.items():
        for key in keys:
            raw = supplied.get(key, params_in.get(key))
            if raw is not None:
                result[output_name] = finite_float(raw, f"camera_settings.{output_name}")
                break
    return result


def analog_readbacks_payload(params_in: JsonDict) -> JsonDict:
    specs = {
        "cam_12_ExpTime": ("camera_exposure", "camera_exposure_last_change_time"),
        "Illu_Coax": ("illu_coax", "illu_coax_last_change_time"),
        "Illu_1": ("illu_1", "illu_1_last_change_time"),
        "Illu_2": ("illu_2", "illu_2_last_change_time"),
    }
    result: JsonDict = {}
    for line, (value_key, time_key) in specs.items():
        if params_in.get(value_key) is None:
            continue
        entry: JsonDict = {"value": finite_float(params_in[value_key], value_key)}
        if params_in.get(time_key) is not None:
            entry["last_change_time"] = finite_float(params_in[time_key], time_key)
        result[line] = entry
    return result


def open_manual_save_ui(
    image_path: str,
    *,
    choices: list[JsonDict],
    machine_positions: JsonDict,
    camera_settings: JsonDict,
    capture_pose_pair: JsonDict,
    pose_delta: JsonDict,
) -> JsonDict:
    runner = Path(__file__).with_name("_cleanroom_manual_save_subprocess_runner.py")
    if not runner.is_file():
        raise FileNotFoundError(f"manual-save UI runner is missing: {runner}")
    payload = {
        "image_path": image_path,
        "choices": choices,
        "machine_positions": machine_positions,
        "camera_settings": camera_settings,
        "capture_pose_pair": capture_pose_pair,
        "pose_delta": pose_delta,
    }
    with tempfile.TemporaryDirectory(prefix="cleanroom_manual_save_") as temporary:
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
                "manual-save subprocess produced no result "
                f"(exit code {process.returncode}); stderr: {process.stderr[-4000:]}"
            )
        response = json.loads(result_path.read_text(encoding="utf-8"))
    if not response.get("ok"):
        raise RuntimeError(
            f"manual-save subprocess failed: {response.get('error')}\n"
            f"{response.get('traceback', '')}"
        )
    return as_dict(response.get("result"))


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
    root.title("Cleanroom Manual Save Position v2 - read only")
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
        str(choice["save_label"]): str(choice["display_label"]) for choice in choices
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


def require_manual_save_request(params_in: JsonDict) -> None:
    require_schema(params_in)
    if str(params_in.get("command") or "") != MANUAL_SAVE_COMMAND:
        raise ValueError(f"command must be {MANUAL_SAVE_COMMAND!r}")
    if int(params_in.get("manual_save_contract_version") or 0) != MANUAL_SAVE_CONTRACT_VERSION:
        raise ValueError(
            "manual_save_contract_version must be "
            f"{MANUAL_SAVE_CONTRACT_VERSION}"
        )


def next_archive_folder(label_folder: Path, saved_at_utc: str) -> tuple[Path, int]:
    label_folder.mkdir(parents=True, exist_ok=True)
    highest = 0
    for child in label_folder.iterdir():
        pieces = child.name.split("_", 2)
        if child.is_dir() and len(pieces) >= 2 and pieces[0] == "copy" and pieces[1].isdigit():
            highest = max(highest, int(pieces[1]))
    copy_number = highest + 1
    timestamp = safe_path_component(saved_at_utc)
    while True:
        folder = label_folder / f"copy_{copy_number:03d}_{timestamp}"
        try:
            folder.mkdir(parents=True, exist_ok=False)
            return folder, copy_number
        except FileExistsError:
            copy_number += 1


def copy_file_atomic(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{destination.name}.", suffix=".tmp", dir=str(destination.parent)
    )
    os.close(descriptor)
    temporary = Path(temporary_name)
    try:
        shutil.copy2(source, temporary)
        replace_with_retry(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)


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


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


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


def absolute_path(value: Any, name: str) -> Path:
    text = str(value or "").strip()
    if not text:
        raise ValueError(f"{name} is required")
    path = Path(text)
    return path if path.is_absolute() else Path.cwd() / path


def finite_float(value: Any, name: str) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a number") from exc
    if not math.isfinite(result):
        raise ValueError(f"{name} must be finite")
    return result


def safe_path_component(value: Any) -> str:
    text = str(value).strip()
    safe = "".join(character if character.isalnum() or character in "._-" else "_" for character in text)
    safe = "_".join(part for part in safe.split("_") if part)
    return safe or "record"


def machine_path_text(path: Path) -> str:
    return str(path).replace("\\", "/")


def utc_now_text() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def truthy(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "y"}
    return bool(value)


def as_dict(value: Any) -> JsonDict:
    return value if isinstance(value, dict) else {}
