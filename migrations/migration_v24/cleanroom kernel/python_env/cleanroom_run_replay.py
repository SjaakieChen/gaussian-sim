"""Standalone saved-run motion and camera-setting replay for TMPython/YASE.

This module is deliberately independent from ``cleanroom_workflow``.  It only
reads saved JSON evidence and writes its own replay-state JSON.  It never
changes operational memory, capture evidence, calibration data, or workflow
source files.

The companion XSEQ calls ``prepare``, then repeatedly requests one recorded
absolute stage target or authoritative camera-setting readback and
acknowledges its fresh readback.  The Python side does not connect to hardware;
YASE remains the only component that can move a stage or change an analog
camera/illumination setting.

Run-source values accepted by ``prepare``:

* ``CHOOSE`` opens the read-only Tk run selector in its own subprocess;
* ``LATEST_COMPLETED``: resolve the run id recorded by
  ``cleanroom_complete_run.json``;
* a saved run id under ``cleanroom_run_evidence``;
* a run-evidence directory;
* a checkpoint JSON or an archived ``cleanroom_vision_memory.json``.

Final placement is replayed only when the saved source actually contains
recorded ``9.1.0``/``9.2.0`` applied moves.  A v17 final-placement record also
adds its hash-verified final inspection camera/Zoom snapshot after those tower
moves.  Missing final coordinates are reported and never guessed.

When a saved source contains the normal Ball 1/Ball 2 workflow, replay first
uses the complete recorded ``1.2.0`` and ``5.2.0`` entry readbacks to raise
both towers, move both laterally while raised, and lower both to their entry
poses.  The original entry transitions are then omitted from chronological
replay so neither entry path is executed twice.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Iterable

try:  # pragma: no cover - exercised only inside TMPython.
    from tmpython.statement import TMPythonStatementJ
except Exception:  # pragma: no cover - local repository validation fallback.

    class TMPythonStatementJ:  # type: ignore[no-redef]
        pass


JsonDict = dict[str, Any]
SCHEMA_VERSION = 1
FINAL_PLACEMENT_RECORD_SCHEMA_VERSION = 3
POSITION_TOLERANCE_UM = 1.0
CONSECUTIVE_TARGET_DEDUP_TOLERANCE_UM = 0.001
LATEST_COMPLETED = "LATEST_COMPLETED"
CHOOSE = "CHOOSE"
DEFAULT_EVIDENCE_ROOT = Path(__file__).resolve().parent / "log" / "cleanroom_run_evidence"
DEFAULT_LIVE_LOG_DIR = Path(__file__).resolve().parent / "log"
DEFAULT_STATE_PATH = DEFAULT_LIVE_LOG_DIR / "cleanroom_run_replay_state.json"
FINAL_TRANSITION_IDS = ("9.1.0", "9.2.0")
ENTRY_TRANSITION_IDS = ("1.2.0", "5.2.0")
ENTRY_STAGE_ORDER = {
    "1.2.0": ("Align_Y1", "Align_Z1", "Align_X1", "Align_Y1"),
    "5.2.0": ("Align_Y2", "Align_Z2", "Align_X2", "Align_Y2"),
}
SETTING_CHANNEL_BY_KEY = {
    "exposure": "cam_12_ExpTime",
    "Illu_Coax": "Illu_Coax",
    "Illu_1": "Illu_1",
    "Illu_2": "Illu_2",
}

STAGE_SNAPSHOT_PATHS: tuple[tuple[str, str, str], ...] = (
    ("Camera_X", "camera", "machine_x_um"),
    ("Camera_Z", "camera", "machine_z_um"),
    ("Camera_Y", "camera", "machine_y_um"),
    ("Zoom", "zoom", "zoom_um"),
)
ALLOWED_STAGES = frozenset(
    {
        "Camera_X",
        "Camera_Y",
        "Camera_Z",
        "Zoom",
        "Align_X1",
        "Align_Y1",
        "Align_Z1",
        "Align_X2",
        "Align_Y2",
        "Align_Z2",
    }
)
ALLOWED_REPLAY_TARGETS = ALLOWED_STAGES | frozenset(SETTING_CHANNEL_BY_KEY.values())


class CleanroomRunReplayStep(TMPythonStatementJ):
    """TMPython boundary used only by the standalone replay XSEQ."""

    def run(self, params_in: JsonDict) -> JsonDict:
        try:
            return dispatch(dict(params_in or {}))
        except Exception as exc:  # pragma: no cover - fail-closed machine boundary.
            return {
                "schema_version": SCHEMA_VERSION,
                "ok": False,
                "action": "replay_failed",
                "status": f"CleanroomRunReplayStep failed: {exc}",
                "move_count": 0,
            }


def dispatch(params: JsonDict) -> JsonDict:
    require_schema(params)
    command = required_text(params, "command")
    if command == "select_run":
        return select_run(params)
    if command == "prepare":
        return prepare_replay(params)
    if command == "next_move":
        return next_replay_move(params)
    if command == "record_move":
        return record_replay_move(params)
    raise ValueError(f"unsupported replay command {command!r}")


def prepare_replay(params: JsonDict) -> JsonDict:
    evidence_root = resolve_path(params.get("evidence_root"), DEFAULT_EVIDENCE_ROOT)
    live_log_dir = resolve_path(params.get("live_log_dir"), DEFAULT_LIVE_LOG_DIR)
    state_path = resolve_path(params.get("replay_state_path"), DEFAULT_STATE_PATH)
    run_source = required_text(params, "run_source")
    include_final = truthy(params.get("include_final_placement", True))
    max_moves = positive_int(params.get("max_moves", 500), "max_moves")

    if run_source.upper() == CHOOSE:
        selection = select_run(
            {
                **params,
                "evidence_root": str(evidence_root),
                "live_log_dir": str(live_log_dir),
            }
        )
        if selection["action"] == "replay_selection_cancelled":
            return selection
        run_source = required_text(selection, "run_source")

    source = resolve_run_source(run_source, evidence_root, live_log_dir)
    plan = build_replay_plan(source, include_final_placement=include_final)
    moves = list(plan["moves"])
    if not moves:
        raise ValueError(f"saved run {plan['run_id']} contains no replayable recorded positions")
    if len(moves) > max_moves:
        raise ValueError(
            f"saved run produced {len(moves)} moves, exceeding max_moves={max_moves}"
        )

    state: JsonDict = {
        "schema_version": SCHEMA_VERSION,
        "record_type": "cleanroom_run_replay_state",
        "source_read_only": True,
        "run_id": plan["run_id"],
        "source_path": str(source),
        "source_files": plan["source_files"],
        "source_digest_sha256": plan["source_digest_sha256"],
        "include_final_placement_requested": include_final,
        "final_placement_transition_ids": plan["final_placement_transition_ids"],
        "final_placement_complete": plan["final_placement_complete"],
        "collision_safe_entry_initialization": plan["collision_safe_entry_initialization"],
        "camera_setting_operation_count": plan["camera_setting_operation_count"],
        "moves": moves,
        "next_index": 0,
        "applied_moves": [],
        "status": "prepared",
    }
    write_json_atomic(state_path, state)
    final_note = final_placement_note(plan, include_final)
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "replay_prepared",
        "status": (
            f"Ready to replay saved run {plan['run_id']} with {plan['stage_move_count']} absolute "
            f"stage moves and {plan['camera_setting_operation_count']} recorded camera/lighting "
            f"setting changes. Both balls are initialized at their recorded entry poses before "
            f"Ball 1 workflow replay. "
            f"{final_note} Source evidence is read-only. Choose Replay to start or Abort."
        ),
        "move_count": 0,
        "total_moves": len(moves),
        "stage_move_count": plan["stage_move_count"],
        "camera_setting_operation_count": plan["camera_setting_operation_count"],
        "collision_safe_entry_initialization": plan["collision_safe_entry_initialization"],
        "run_id": plan["run_id"],
        "final_placement_complete": plan["final_placement_complete"],
        "final_placement_transition_ids": plan["final_placement_transition_ids"],
        "replay_state_path": str(state_path),
    }


def select_run(params: JsonDict) -> JsonDict:
    """Choose one validated saved run without creating replay state or motion."""

    evidence_root = resolve_path(params.get("evidence_root"), DEFAULT_EVIDENCE_ROOT)
    live_log_dir = resolve_path(params.get("live_log_dir"), DEFAULT_LIVE_LOG_DIR)
    candidates = discover_validated_replay_runs(evidence_root)
    if not candidates:
        raise ValueError(f"no validated replay runs were found under {evidence_root}")

    selection = params.get("selection_result")
    if not isinstance(selection, dict):
        selection = open_replay_run_selector(candidates, live_log_dir=live_log_dir)
    if selection.get("cancelled") is True:
        return {
            "schema_version": SCHEMA_VERSION,
            "ok": True,
            "action": "replay_selection_cancelled",
            "status": "Saved-run replay selection was cancelled; no replay state was created and no motion was requested.",
            "move_count": 0,
            "cancelled": True,
        }

    selected_run_id = required_text(selection, "run_id")
    candidate_by_id = {str(candidate["run_id"]): candidate for candidate in candidates}
    selected = candidate_by_id.get(selected_run_id)
    if selected is None:
        raise ValueError(f"selected run {selected_run_id!r} is not in the validated candidate list")
    if selection.get("confirmed") is not True:
        raise ValueError("the selected replay run was not explicitly confirmed")
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "replay_run_selected",
        "status": f"Selected and confirmed saved run {selected_run_id}; no motion has been requested.",
        "move_count": 0,
        "cancelled": False,
        "run_id": selected_run_id,
        "run_source": str(selected["path"]),
        "selected_candidate": dict(selected),
    }


def discover_validated_replay_runs(evidence_root: Path) -> list[JsonDict]:
    """Return replayable run directories newest-first, excluding invalid evidence."""

    if not evidence_root.is_dir():
        return []
    candidates: list[JsonDict] = []
    for run_dir in evidence_root.iterdir():
        if not run_dir.is_dir():
            continue
        try:
            plan = build_replay_plan(run_dir, include_final_placement=True)
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            continue
        recorded_times = [
            str(move.get("recorded_at_utc") or "")
            for move in plan["moves"]
            if str(move.get("recorded_at_utc") or "")
            and not str(move.get("recorded_at_utc") or "").startswith("9999-")
        ]
        candidates.append(
            {
                "run_id": str(plan["run_id"]),
                "path": str(run_dir.resolve()),
                "modified_time_ns": int(run_dir.stat().st_mtime_ns),
                "latest_recorded_at_utc": max(recorded_times, default=""),
                "stage_move_count": int(plan["stage_move_count"]),
                "camera_setting_operation_count": int(plan["camera_setting_operation_count"]),
                "final_placement_complete": bool(plan["final_placement_complete"]),
                "source_digest_sha256": str(plan["source_digest_sha256"]),
            }
        )
    return sorted(
        candidates,
        key=lambda candidate: (
            str(candidate["latest_recorded_at_utc"]),
            int(candidate["modified_time_ns"]),
            str(candidate["run_id"]),
        ),
        reverse=True,
    )


def open_replay_run_selector(candidates: list[JsonDict], *, live_log_dir: Path) -> JsonDict:
    """Launch the Tk selector on a true GUI main thread in a subprocess."""

    live_log_dir.mkdir(parents=True, exist_ok=True)
    runner = Path(__file__).resolve().with_name("_cleanroom_replay_selector_subprocess_runner.py")
    if not runner.is_file():
        raise FileNotFoundError(f"replay selector subprocess runner is missing: {runner}")
    with tempfile.TemporaryDirectory(prefix="cleanroom_replay_selector_", dir=str(live_log_dir)) as temp_dir:
        request_path = Path(temp_dir) / "request.json"
        result_path = Path(temp_dir) / "result.json"
        write_json_atomic(request_path, {"candidates": candidates})
        subprocess.run(
            [sys.executable, str(runner), str(request_path), str(result_path)],
            check=True,
        )
        envelope = load_json_object(result_path)
    if envelope.get("ok") is not True:
        raise RuntimeError(str(envelope.get("error") or "replay selector failed"))
    result = envelope.get("result")
    if not isinstance(result, dict):
        raise ValueError("replay selector returned an invalid result")
    return result


def run_replay_selector_ui(request: JsonDict) -> JsonDict:
    """Render the explicit newest-first selector; this function has no motion API."""

    import tkinter as tk
    from tkinter import messagebox, ttk

    raw_candidates = request.get("candidates")
    if not isinstance(raw_candidates, list) or not raw_candidates:
        raise ValueError("the replay selector requires at least one validated candidate")
    candidates = [dict(item) for item in raw_candidates if isinstance(item, dict)]
    if not candidates:
        raise ValueError("the replay selector candidate list is invalid")

    root = tk.Tk()
    root.title("Choose validated cleanroom run to replay - no motion")
    root.geometry("980x520")
    result: JsonDict = {"cancelled": True}

    outer = ttk.Frame(root, padding=12)
    outer.pack(fill="both", expand=True)
    ttk.Label(
        outer,
        text=(
            "Validated saved runs are listed newest first. Selecting a row is read-only. "
            "Confirm selection only chooses replay evidence; YASE asks separately before the first move."
        ),
        wraplength=930,
    ).pack(anchor="w", pady=(0, 10))
    columns = ("run_id", "stage_moves", "settings", "final")
    tree = ttk.Treeview(outer, columns=columns, show="headings", selectmode="browse")
    tree.heading("run_id", text="Run ID (newest first)")
    tree.heading("stage_moves", text="Stage moves")
    tree.heading("settings", text="Setting operations")
    tree.heading("final", text="Final placement")
    tree.column("run_id", width=520, anchor="w")
    tree.column("stage_moves", width=100, anchor="center")
    tree.column("settings", width=120, anchor="center")
    tree.column("final", width=120, anchor="center")
    tree.pack(fill="both", expand=True)
    candidate_by_item: dict[str, JsonDict] = {}
    for index, candidate in enumerate(candidates):
        item_id = tree.insert(
            "",
            "end",
            values=(
                candidate.get("run_id", ""),
                candidate.get("stage_move_count", 0),
                candidate.get("camera_setting_operation_count", 0),
                "complete" if candidate.get("final_placement_complete") else "not recorded",
            ),
        )
        candidate_by_item[item_id] = candidate

    status = tk.StringVar(value="Select one validated run. Nothing is selected by default.")
    ttk.Label(outer, textvariable=status, wraplength=930).pack(anchor="w", pady=8)
    actions = ttk.Frame(outer)
    actions.pack(fill="x")

    confirm_button: ttk.Button

    def selected_candidate() -> JsonDict | None:
        selection = tree.selection()
        return candidate_by_item.get(selection[0]) if len(selection) == 1 else None

    def on_select(_event: Any = None) -> None:
        candidate = selected_candidate()
        confirm_button.configure(state="normal" if candidate else "disabled")
        if candidate:
            status.set(f"Selected {candidate['run_id']}. Press Confirm selection, then confirm once more.")

    def confirm() -> None:
        candidate = selected_candidate()
        if candidate is None:
            return
        run_id = str(candidate["run_id"])
        if not messagebox.askyesno(
            "Confirm replay source",
            f"Use validated saved run {run_id} as the replay source?\n\nThis selector does not move hardware.",
            parent=root,
            default=messagebox.NO,
        ):
            return
        result.clear()
        result.update({"cancelled": False, "confirmed": True, "run_id": run_id})
        root.destroy()

    def cancel() -> None:
        result.clear()
        result.update({"cancelled": True})
        root.destroy()

    confirm_button = ttk.Button(actions, text="Confirm selection", command=confirm, state="disabled")
    confirm_button.pack(side="left", fill="x", expand=True)
    ttk.Button(actions, text="Cancel - no motion", command=cancel).pack(
        side="left", fill="x", expand=True, padx=(8, 0)
    )
    tree.bind("<<TreeviewSelect>>", on_select)
    root.protocol("WM_DELETE_WINDOW", cancel)
    root.bind("<Escape>", lambda _event: cancel())
    root.lift()
    root.attributes("-topmost", True)
    root.after(200, lambda: root.attributes("-topmost", False))
    root.mainloop()
    return result


def next_replay_move(params: JsonDict) -> JsonDict:
    state_path = resolve_path(params.get("replay_state_path"), DEFAULT_STATE_PATH)
    state = load_replay_state(state_path)
    moves = require_list(state.get("moves"), "moves")
    index = nonnegative_int(state.get("next_index", 0), "next_index")
    if index >= len(moves):
        state["status"] = "complete"
        write_json_atomic(state_path, state)
        return {
            "schema_version": SCHEMA_VERSION,
            "ok": True,
            "action": "replay_complete",
            "status": f"Saved run {state['run_id']} replay complete ({len(moves)} moves).",
            "move_count": 0,
            "run_id": state["run_id"],
            "total_moves": len(moves),
        }

    move = require_dict(moves[index], f"moves[{index}]")
    stage = required_text(move, "stage")
    if stage not in ALLOWED_REPLAY_TARGETS:
        raise ValueError(f"replay plan contains unsupported stage or setting channel {stage!r}")
    target_um = finite_float(move.get("target_um"), f"moves[{index}].target_um")
    operation_kind = str(move.get("operation_kind") or "stage_move")
    operation_label = "setting" if operation_kind == "camera_setting" else "move"
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "replay_move_requested",
        "status": (
            f"Replay {operation_label} {index + 1}/{len(moves)}: {stage} -> {target_um:.6f}; "
            f"{move.get('label', 'saved position')}"
        ),
        "move_count": 1,
        "stage1": stage,
        "target1_um": target_um,
        "move_index": index,
        "total_moves": len(moves),
        "run_id": state["run_id"],
        "operation_kind": operation_kind,
        "source_kind": move.get("source_kind"),
        "source_recorded_at_utc": move.get("recorded_at_utc"),
    }


def record_replay_move(params: JsonDict) -> JsonDict:
    state_path = resolve_path(params.get("replay_state_path"), DEFAULT_STATE_PATH)
    state = load_replay_state(state_path)
    moves = require_list(state.get("moves"), "moves")
    index = nonnegative_int(state.get("next_index", 0), "next_index")
    if index >= len(moves):
        raise ValueError("no replay move is pending")
    move = require_dict(moves[index], f"moves[{index}]")
    expected_stage = required_text(move, "stage")
    supplied_stage = required_text(params, "stage")
    if supplied_stage != expected_stage:
        raise ValueError(
            f"stale replay acknowledgement: expected {expected_stage}, got {supplied_stage}"
        )
    expected_target = finite_float(move.get("target_um"), "expected target")
    supplied_target = finite_float(params.get("expected_target_um"), "expected_target_um")
    if not math.isclose(supplied_target, expected_target, abs_tol=1e-6):
        raise ValueError(
            f"stale replay target for {expected_stage}: expected {expected_target:.6f}, "
            f"got {supplied_target:.6f}"
        )
    readback = finite_float(params.get("readback_um"), "readback_um")
    error = readback - expected_target
    operation_kind = str(move.get("operation_kind") or "stage_move")
    readback_enforced = operation_kind == "stage_move"
    tolerance = POSITION_TOLERANCE_UM if readback_enforced else None
    if readback_enforced and abs(error) > POSITION_TOLERANCE_UM:
        raise ValueError(
            f"{expected_stage} replay readback error {error:+.6f} um exceeds "
            f"{POSITION_TOLERANCE_UM:.6f} um"
        )

    applied = require_list(state.setdefault("applied_moves", []), "applied_moves")
    applied.append(
        {
            "move_index": index,
            "stage": expected_stage,
            "expected_target_um": expected_target,
            "readback_um": readback,
            "target_error_um": error,
            "tolerance": tolerance,
            "readback_enforced": readback_enforced,
            "operation_kind": operation_kind,
            "source_kind": move.get("source_kind"),
            "source_recorded_at_utc": move.get("recorded_at_utc"),
        }
    )
    state["applied_moves"] = applied
    state["next_index"] = index + 1
    state["status"] = "complete" if index + 1 >= len(moves) else "running"
    write_json_atomic(state_path, state)
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "replay_move_recorded",
        "status": (
            f"Recorded replay {operation_kind} {index + 1}/{len(moves)}: {expected_stage} "
            f"readback {readback:.6f}."
        ),
        "move_count": 0,
        "next_index": index + 1,
        "total_moves": len(moves),
        "run_id": state["run_id"],
    }


def build_replay_plan(source: Path, *, include_final_placement: bool = True) -> JsonDict:
    documents = load_source_documents(source)
    run_id = determine_run_id(documents, source)
    events: list[JsonDict] = []
    source_files: dict[str, str] = {}
    final_ids: set[str] = set()
    workflow_replay = source_contains_workflow(documents, run_id)
    entry_events = collision_safe_entry_events(documents, run_id) if workflow_replay else []
    skipped_transition_ids = set(ENTRY_TRANSITION_IDS) if entry_events else set()
    events.extend(entry_events)

    for path, document in documents:
        source_files[str(path)] = sha256_file(path)
        if str(document.get("run_id") or "") not in ("", run_id):
            continue
        final_record_events, final_image_path = final_placement_record_events(
            document,
            path,
            run_id,
            include_final_placement=include_final_placement,
            final_ids=final_ids,
        )
        events.extend(final_record_events)
        if final_image_path is not None:
            source_files[str(final_image_path)] = sha256_file(final_image_path)
        memory = memory_from_document(document)
        if memory:
            events.extend(
                transition_move_events(
                    memory,
                    run_id,
                    include_final_placement=include_final_placement,
                    final_ids=final_ids,
                    skipped_transition_ids=skipped_transition_ids,
                )
            )
        if is_review_document(document):
            events.extend(capture_camera_events(document, run_id))
            events.extend(capture_setting_events(document, run_id))
        events.extend(
            explicit_final_pose_events(
                document,
                run_id,
                include_final_placement=include_final_placement,
                final_ids=final_ids,
            )
        )

    moves = chronological_unique_moves(events)
    if not moves:
        raise ValueError(f"no replayable positions found for run {run_id} in {source}")
    source_digest = hashlib.sha256(
        "".join(f"{path}\0{digest}\n" for path, digest in sorted(source_files.items())).encode("utf-8")
    ).hexdigest()
    return {
        "schema_version": SCHEMA_VERSION,
        "run_id": run_id,
        "source_path": str(source),
        "source_files": source_files,
        "source_digest_sha256": source_digest,
        "moves": moves,
        "stage_move_count": sum(item.get("operation_kind") == "stage_move" for item in moves),
        "camera_setting_operation_count": sum(
            item.get("operation_kind") == "camera_setting" for item in moves
        ),
        "collision_safe_entry_initialization": bool(entry_events),
        "final_placement_transition_ids": sorted(final_ids),
        "final_placement_complete": set(FINAL_TRANSITION_IDS).issubset(final_ids),
    }


def transition_move_events(
    memory: JsonDict,
    run_id: str,
    *,
    include_final_placement: bool,
    final_ids: set[str],
    skipped_transition_ids: set[str] | None = None,
) -> list[JsonDict]:
    transitions = memory.get("transitions")
    if not isinstance(transitions, dict):
        return []
    result: list[JsonDict] = []
    skipped = skipped_transition_ids or set()
    for transition_id, raw_transition in transitions.items():
        if not isinstance(raw_transition, dict):
            continue
        if str(raw_transition.get("run_id") or "") not in ("", run_id):
            continue
        if str(transition_id) in skipped:
            continue
        is_final = str(transition_id) in FINAL_TRANSITION_IDS
        if is_final and not include_final_placement:
            continue
        applied_moves = raw_transition.get("applied_moves")
        if not isinstance(applied_moves, list):
            continue
        transition_had_move = False
        for order, raw_move in enumerate(applied_moves):
            if not isinstance(raw_move, dict):
                continue
            stage = str(raw_move.get("stage") or "")
            if stage not in ALLOWED_STAGES:
                raise ValueError(
                    f"saved transition {transition_id} contains unsupported stage {stage!r}"
                )
            target = raw_move.get("observed_target_um", raw_move.get("expected_target_um"))
            result.append(
                move_event(
                    stage=stage,
                    target_um=target,
                    recorded_at=raw_move.get("recorded_at_utc") or raw_transition.get("completed_at_utc"),
                    source_kind="recorded_applied_move",
                    label=f"transition {transition_id} recorded move {order + 1}",
                    source_order=order,
                    final_placement=is_final,
                )
            )
            transition_had_move = True
        planned_moves = raw_transition.get("planned_moves")
        complete_readbacks = (
            str(raw_transition.get("status") or "") == "complete"
            and isinstance(planned_moves, list)
            and bool(planned_moves)
            and len(applied_moves) == len(planned_moves)
        )
        if is_final and transition_had_move and complete_readbacks:
            final_ids.add(str(transition_id))
    return result


def source_contains_workflow(
    documents: list[tuple[Path, JsonDict]], run_id: str
) -> bool:
    """Return whether replay includes ordinary workflow rather than final-only evidence."""

    for _path, document in documents:
        if is_review_document(document) and str(document.get("run_id") or "") == run_id:
            return True
        memory = memory_from_document(document)
        transitions = memory.get("transitions") if isinstance(memory, dict) else None
        if not isinstance(transitions, dict):
            continue
        for transition_id, transition in transitions.items():
            if str(transition_id) in (*ENTRY_TRANSITION_IDS, *FINAL_TRANSITION_IDS):
                continue
            if isinstance(transition, dict) and str(transition.get("run_id") or "") in ("", run_id):
                return True
    return False


def collision_safe_entry_events(
    documents: list[tuple[Path, JsonDict]], run_id: str
) -> list[JsonDict]:
    """Reorder exact recorded entry targets so both towers start safely."""

    complete: dict[str, JsonDict] = {}
    for _path, document in documents:
        memory = memory_from_document(document)
        transitions = memory.get("transitions") if isinstance(memory, dict) else None
        if not isinstance(transitions, dict):
            continue
        for transition_id in ENTRY_TRANSITION_IDS:
            candidate = transitions.get(transition_id)
            if not isinstance(candidate, dict):
                continue
            if str(candidate.get("run_id") or "") not in ("", run_id):
                continue
            planned = candidate.get("planned_moves")
            applied = candidate.get("applied_moves")
            if (
                str(candidate.get("status") or "") == "complete"
                and isinstance(planned, list)
                and isinstance(applied, list)
                and len(planned) == 4
                and len(applied) == 4
            ):
                complete[transition_id] = candidate
    missing = [transition_id for transition_id in ENTRY_TRANSITION_IDS if transition_id not in complete]
    if missing:
        raise ValueError(
            "workflow replay requires complete recorded entry transitions for both balls; "
            f"missing {', '.join(missing)}"
        )

    applied_by_transition: dict[str, list[JsonDict]] = {}
    for transition_id in ENTRY_TRANSITION_IDS:
        transition = complete[transition_id]
        applied = [require_dict(item, f"{transition_id}.applied_moves") for item in transition["applied_moves"]]
        actual_stage_order = tuple(required_text(item, "stage") for item in applied)
        if actual_stage_order != ENTRY_STAGE_ORDER[transition_id]:
            raise ValueError(
                f"entry transition {transition_id} stage order changed: {actual_stage_order}"
            )
        applied_by_transition[transition_id] = applied

    # Raise both towers before either lateral move.  Then place each tower's Z
    # and X while both remain raised, and only then lower both to entry Y.
    safe_order = (
        ("1.2.0", 0),
        ("5.2.0", 0),
        ("1.2.0", 1),
        ("1.2.0", 2),
        ("5.2.0", 1),
        ("5.2.0", 2),
        ("1.2.0", 3),
        ("5.2.0", 3),
    )
    result: list[JsonDict] = []
    for source_order, (transition_id, move_index) in enumerate(safe_order):
        applied = applied_by_transition[transition_id][move_index]
        result.append(
            move_event(
                stage=required_text(applied, "stage"),
                target_um=applied.get("observed_target_um", applied.get("expected_target_um")),
                recorded_at="0001-01-01T00:00:00Z",
                source_kind="collision_safe_entry_initialization",
                label=(
                    f"recorded transition {transition_id} move {move_index + 1}; "
                    "both towers initialized before Ball 1 replay"
                ),
                source_order=source_order,
                final_placement=False,
            )
        )
    return result


def capture_camera_events(document: JsonDict, run_id: str) -> list[JsonDict]:
    if str(document.get("run_id") or "") != run_id:
        return []
    positions = document.get("machine_positions_after_grab_um")
    if not isinstance(positions, dict):
        positions = document.get("machine_positions_before_grab_um")
    if not isinstance(positions, dict):
        return []
    capture_id = str(document.get("capture_id") or "unknown")
    revision = int(document.get("revision") or 0)
    recorded_at = document.get("recorded_at_utc")
    result: list[JsonDict] = []
    for order, (stage, group, axis) in enumerate(STAGE_SNAPSHOT_PATHS):
        group_values = positions.get(group)
        if not isinstance(group_values, dict) or axis not in group_values:
            continue
        result.append(
            move_event(
                stage=stage,
                target_um=group_values[axis],
                recorded_at=recorded_at,
                source_kind="accepted_capture_camera_snapshot",
                label=f"capture {capture_id} revision {revision} {stage}",
                source_order=100 + order,
                final_placement=False,
            )
        )
    return result


def capture_setting_events(document: JsonDict, run_id: str) -> list[JsonDict]:
    """Replay authoritative setting readbacks saved with an accepted capture."""

    if str(document.get("run_id") or "") != run_id:
        return []
    camera_settings = document.get("camera_settings")
    if not isinstance(camera_settings, dict):
        raise ValueError(f"capture {document.get('capture_id')} has no saved camera settings")
    actual = camera_settings.get("actual_readbacks")
    if camera_settings.get("actual_readback_complete") is not True or not isinstance(actual, dict):
        raise ValueError(
            f"capture {document.get('capture_id')} lacks complete authoritative setting readbacks"
        )
    capture_id = str(document.get("capture_id") or "unknown")
    revision = int(document.get("revision") or 0)
    recorded_at = document.get("recorded_at_utc")
    result: list[JsonDict] = []
    for order, (key, channel) in enumerate(SETTING_CHANNEL_BY_KEY.items()):
        result.append(
            move_event(
                stage=channel,
                target_um=actual.get(key),
                recorded_at=recorded_at,
                source_kind="accepted_capture_setting_readback",
                label=f"capture {capture_id} revision {revision} actual {key}",
                source_order=200 + order,
                final_placement=False,
                operation_kind="camera_setting",
                metadata={"setting_key": key, "requested_setpoint": camera_settings.get(key)},
            )
        )
    return result


def final_placement_record_events(
    document: JsonDict,
    document_path: Path,
    run_id: str,
    *,
    include_final_placement: bool,
    final_ids: set[str],
) -> tuple[list[JsonDict], Path | None]:
    """Validate and replay the atomic final-placement record written by v17."""

    if str(document.get("record_type") or "") != "cleanroom_run_final_placement":
        return [], None
    if str(document.get("run_id") or "") != run_id:
        return [], None
    if exact_integer(document.get("schema_version"), "final-placement schema_version") != FINAL_PLACEMENT_RECORD_SCHEMA_VERSION:
        raise ValueError(
            "final-placement record schema_version must exactly match "
            f"{FINAL_PLACEMENT_RECORD_SCHEMA_VERSION}"
        )

    final_image = document_path.parent / "final_image.bmp"
    if not final_image.is_file():
        configured_image = Path(required_text(document, "saved_final_image_path"))
        if configured_image.is_file():
            final_image = configured_image
    if not final_image.is_file():
        raise ValueError(f"final-placement record is missing its saved final image: {final_image}")
    expected_image_hash = required_text(document, "saved_final_image_sha256")
    actual_image_hash = sha256_file(final_image)
    if actual_image_hash != expected_image_hash:
        raise ValueError("saved final image hash does not match the final-placement record")
    if required_text(document, "source_image_sha256") != expected_image_hash:
        raise ValueError("final-placement source and saved image hashes do not match")

    transitions = document.get("final_transitions")
    if not isinstance(transitions, dict):
        raise ValueError("final-placement record is missing final_transitions")
    transition_order = document.get("final_transition_order")
    if transition_order != list(FINAL_TRANSITION_IDS):
        raise ValueError(
            f"final-placement transition order must be {list(FINAL_TRANSITION_IDS)}, got {transition_order!r}"
        )
    for transition_id in FINAL_TRANSITION_IDS:
        transition = transitions.get(transition_id)
        if not isinstance(transition, dict):
            raise ValueError(f"final-placement record is missing transition {transition_id}")
        if str(transition.get("run_id") or "") != run_id:
            raise ValueError(f"final-placement transition {transition_id} belongs to a different run")
        planned = transition.get("planned_moves")
        applied = transition.get("applied_moves")
        if (
            str(transition.get("status") or "") != "complete"
            or not isinstance(planned, list)
            or not planned
            or not isinstance(applied, list)
            or len(applied) != len(planned)
        ):
            raise ValueError(f"final-placement transition {transition_id} lacks complete move readbacks")

    if not include_final_placement:
        return [], final_image
    events = transition_move_events(
        {"transitions": transitions},
        run_id,
        include_final_placement=True,
        final_ids=final_ids,
    )
    positions = document.get("machine_positions_at_final_image_um")
    if not isinstance(positions, dict):
        positions = document.get("machine_positions_um")
    if not isinstance(positions, dict):
        raise ValueError("final-placement record is missing final inspection machine positions")
    recorded_at = document.get("recorded_at_utc") or document.get("completed_at_utc")
    for order, (stage, group, axis) in enumerate(STAGE_SNAPSHOT_PATHS):
        group_values = positions.get(group)
        if not isinstance(group_values, dict) or axis not in group_values:
            raise ValueError(f"final-placement record is missing {group}.{axis}")
        events.append(
            move_event(
                stage=stage,
                target_um=group_values[axis],
                recorded_at=recorded_at,
                source_kind="final_inspection_camera_snapshot",
                label=f"final inspection {stage}",
                source_order=1000 + order,
                final_placement=True,
            )
        )
    settings = document.get("final_inspection_settings")
    if not isinstance(settings, dict):
        diagnostics = document.get("final_diagnostics")
        settings = (
            diagnostics.get("final_inspection_settings")
            if isinstance(diagnostics, dict)
            else None
        )
    if not isinstance(settings, dict):
        raise ValueError(
            "final-placement record is missing final_inspection_settings; "
            "final replay settings will not be guessed"
        )
    for order, (key, channel) in enumerate(SETTING_CHANNEL_BY_KEY.items()):
        if key not in settings:
            raise ValueError(f"final-placement record is missing final inspection setting {key}")
        events.append(
            move_event(
                stage=channel,
                target_um=settings[key],
                recorded_at=recorded_at,
                source_kind="final_inspection_setting_preset",
                label=f"final inspection preset {key}",
                source_order=1100 + order,
                final_placement=True,
                operation_kind="camera_setting",
                metadata={"setting_key": key, "requested_setpoint": settings[key]},
            )
        )
    return events, final_image


def explicit_final_pose_events(
    document: JsonDict,
    run_id: str,
    *,
    include_final_placement: bool,
    final_ids: set[str],
) -> list[JsonDict]:
    """Read an optional future/archive final-pose record without guessing one."""

    if not include_final_placement or str(document.get("run_id") or "") != run_id:
        return []
    if str(document.get("record_type") or "") not in {
        "cleanroom_run_final_pose",
        "cleanroom_run_replay_final_pose",
    }:
        return []
    positions = document.get("machine_positions_um")
    if not isinstance(positions, dict):
        raise ValueError("explicit final-pose record is missing machine_positions_um")
    result: list[JsonDict] = []
    mappings = (
        ("Align_X1", "tower_1", "machine_x_um"),
        ("Align_Z1", "tower_1", "machine_z_um"),
        ("Align_Y1", "tower_1", "machine_y_um"),
        ("Align_X2", "tower_2", "machine_x_um"),
        ("Align_Z2", "tower_2", "machine_z_um"),
        ("Align_Y2", "tower_2", "machine_y_um"),
    )
    for order, (stage, group, axis) in enumerate(mappings):
        group_values = positions.get(group)
        if not isinstance(group_values, dict) or axis not in group_values:
            raise ValueError(f"explicit final-pose record is missing {group}.{axis}")
        result.append(
            move_event(
                stage=stage,
                target_um=group_values[axis],
                recorded_at=document.get("recorded_at_utc"),
                source_kind="explicit_final_pose",
                label=f"explicit final pose {stage}",
                source_order=order,
                final_placement=True,
            )
        )
    final_ids.update(FINAL_TRANSITION_IDS)
    return result


def move_event(
    *,
    stage: str,
    target_um: Any,
    recorded_at: Any,
    source_kind: str,
    label: str,
    source_order: int,
    final_placement: bool,
    operation_kind: str = "stage_move",
    metadata: JsonDict | None = None,
) -> JsonDict:
    if operation_kind not in {"stage_move", "camera_setting"}:
        raise ValueError(f"unsupported replay operation kind {operation_kind!r}")
    event = {
        "stage": stage,
        "target_um": finite_float(target_um, f"{label}.target_um"),
        "recorded_at_utc": str(recorded_at or "9999-12-31T23:59:59Z"),
        "source_kind": source_kind,
        "label": label,
        "source_order": int(source_order),
        "final_placement": bool(final_placement),
        "operation_kind": operation_kind,
    }
    if metadata:
        event.update(metadata)
    return event


def chronological_unique_moves(events: Iterable[JsonDict]) -> list[JsonDict]:
    unique: dict[tuple[str, str, str, float], JsonDict] = {}
    for event in events:
        identity = (
            str(event["recorded_at_utc"]),
            str(event["source_kind"]),
            str(event["stage"]),
            round(float(event["target_um"]), 9),
        )
        unique.setdefault(identity, event)
    ordered = sorted(
        unique.values(),
        key=lambda item: (
            str(item["recorded_at_utc"]),
            int(item.get("source_order") or 0),
            str(item["stage"]),
        ),
    )
    result: list[JsonDict] = []
    last_target_by_stage: dict[str, float] = {}
    for item in ordered:
        stage = str(item["stage"])
        target = float(item["target_um"])
        if item.get("operation_kind") == "stage_move":
            previous = last_target_by_stage.get(stage)
            if previous is not None and math.isclose(
                previous,
                target,
                abs_tol=CONSECUTIVE_TARGET_DEDUP_TOLERANCE_UM,
            ):
                continue
            last_target_by_stage[stage] = target
        clean = dict(item)
        clean.pop("source_order", None)
        clean["move_index"] = len(result)
        result.append(clean)
    return result


def resolve_run_source(run_source: str, evidence_root: Path, live_log_dir: Path) -> Path:
    if run_source.upper() == LATEST_COMPLETED:
        # New runs retain their completion result inside their own invocation.
        # Historical flat completion files remain read-only candidates.
        candidates = list(evidence_root.glob("*/runtime/*/cleanroom_complete_run.json"))
        legacy = live_log_dir / "cleanroom_complete_run.json"
        if legacy.is_file():
            candidates.append(legacy)
        completed_records = []
        for completed_path in candidates:
            completed = load_json_object(completed_path)
            if completed.get("ok") is True and completed.get("action") == "run_completed":
                candidate_id = required_text(completed, "run_id")
                candidate_root = (evidence_root / candidate_id).resolve()
                candidate_root.relative_to(evidence_root.resolve())
                if candidate_root.is_dir():
                    completed_records.append((str(completed.get("completed_at_utc") or ""), candidate_id, completed))
        if not completed_records:
            raise ValueError(f"no completed run record exists below {evidence_root}")
        completed = max(completed_records, key=lambda item: item[:2])[2]
        run_id = required_text(completed, "run_id")
        source = evidence_root / run_id
    else:
        candidate = Path(run_source).expanduser()
        source = candidate if candidate.exists() else evidence_root / run_source
    source = source.resolve()
    if not source.exists():
        raise ValueError(f"saved run source does not exist: {source}")
    if not source.is_dir() and not source.is_file():
        raise ValueError(f"saved run source is not a file or directory: {source}")
    return source


def load_source_documents(source: Path) -> list[tuple[Path, JsonDict]]:
    if source.is_file():
        document = load_json_object(source)
        # A checkpoint/review path is a selector for its whole saved run, not
        # permission to silently omit the other recorded positions.
        run_id = str(document.get("run_id") or "").strip()
        if run_id:
            for parent in source.parents:
                if parent.name == run_id and (parent / "captures").is_dir():
                    return load_source_documents(parent)
        return [(source, document)]
    candidates = sorted(
        {
            *source.glob("captures/*/revision_*/checkpoint.json"),
            *source.glob("captures/*/revision_*/review.json"),
            *source.glob("final_placement/*.json"),
            *source.glob("*final*pose*.json"),
            *(path for path in source.glob("*.json") if "memory" in path.name.lower()),
        }
    )
    if not candidates:
        raise ValueError(f"saved run directory contains no checkpoint or review JSON: {source}")
    documents: list[tuple[Path, JsonDict]] = []
    for path in candidates:
        try:
            documents.append((path, load_json_object(path)))
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            raise ValueError(f"cannot read saved run JSON {path}: {exc}") from exc
    return documents


def determine_run_id(documents: list[tuple[Path, JsonDict]], source: Path) -> str:
    run_ids: set[str] = set()
    for _path, document in documents:
        direct = str(document.get("run_id") or "").strip()
        if direct:
            run_ids.add(direct)
        memory = memory_from_document(document)
        active_run = memory.get("active_run") if isinstance(memory, dict) else None
        if isinstance(active_run, dict) and str(active_run.get("run_id") or "").strip():
            run_ids.add(str(active_run["run_id"]).strip())
    if len(run_ids) != 1:
        raise ValueError(
            f"saved run source must resolve to exactly one run id; found {sorted(run_ids)} in {source}"
        )
    return next(iter(run_ids))


def memory_from_document(document: JsonDict) -> JsonDict:
    snapshot = document.get("memory_snapshot")
    if isinstance(snapshot, dict):
        return snapshot
    if isinstance(document.get("active_run"), dict):
        return document
    return {}


def is_review_document(document: JsonDict) -> bool:
    return (
        document.get("record_type") == "cleanroom_capture_review"
        or "review_session" in document
    )


def load_replay_state(path: Path) -> JsonDict:
    state = load_json_object(path)
    if exact_integer(state.get("schema_version"), "replay-state schema_version") != SCHEMA_VERSION:
        raise ValueError(f"unsupported replay-state schema in {path}")
    if state.get("record_type") != "cleanroom_run_replay_state":
        raise ValueError(f"{path} is not a cleanroom replay-state file")
    return state


def final_placement_note(plan: JsonDict, include_final: bool) -> str:
    if not include_final:
        return "Final placement was disabled by the sequence parameter."
    ids = list(plan.get("final_placement_transition_ids") or [])
    if plan.get("final_placement_complete"):
        return "Recorded Ball 2 and Ball 1 final-placement moves are included."
    if ids:
        return (
            f"Only partial recorded final placement is available ({', '.join(ids)}); "
            "missing coordinates were not guessed."
        )
    return (
        "This saved evidence has no recorded absolute final-placement moves, so final "
        "placement is not included and no coordinates were guessed."
    )


def require_schema(params: JsonDict) -> None:
    if exact_integer(params.get("schema_version"), "schema_version") != SCHEMA_VERSION:
        raise ValueError(
            f"unsupported schema_version {params.get('schema_version')!r}; expected {SCHEMA_VERSION}"
        )


def required_text(values: JsonDict, key: str) -> str:
    value = str(values.get(key) or "").strip()
    if not value:
        raise ValueError(f"{key} is required")
    return value


def finite_float(value: Any, label: str) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label} must be numeric") from exc
    if not math.isfinite(result):
        raise ValueError(f"{label} must be finite")
    return result


def exact_integer(value: Any, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{label} must be an exact integer")
    return value


def positive_int(value: Any, label: str) -> int:
    result = int(finite_float(value, label))
    if result <= 0:
        raise ValueError(f"{label} must be positive")
    return result


def nonnegative_int(value: Any, label: str) -> int:
    result = int(finite_float(value, label))
    if result < 0:
        raise ValueError(f"{label} must be nonnegative")
    return result


def truthy(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() not in {"", "0", "false", "no", "off"}
    return bool(value)


def require_dict(value: Any, label: str) -> JsonDict:
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be an object")
    return value


def require_list(value: Any, label: str) -> list[Any]:
    if not isinstance(value, list):
        raise ValueError(f"{label} must be a list")
    return value


def resolve_path(value: Any, default: Path) -> Path:
    text = str(value or "").strip()
    return (Path(text).expanduser() if text else default).resolve()


def load_json_object(path: Path) -> JsonDict:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"JSON root in {path} must be an object")
    return value


def write_json_atomic(path: Path, value: JsonDict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.",
        suffix=".tmp",
        dir=str(path.parent),
        text=True,
    )
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(value, stream, indent=2, sort_keys=True)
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


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def inspect_command(run_source: str, evidence_root: Path, live_log_dir: Path) -> int:
    if run_source.upper() == CHOOSE:
        selection = select_run(
            {
                "schema_version": SCHEMA_VERSION,
                "evidence_root": str(evidence_root.resolve()),
                "live_log_dir": str(live_log_dir.resolve()),
            }
        )
        if selection["action"] == "replay_selection_cancelled":
            print(selection["status"])
            return 0
        run_source = required_text(selection, "run_source")
    source = resolve_run_source(run_source, evidence_root.resolve(), live_log_dir.resolve())
    plan = build_replay_plan(source, include_final_placement=True)
    print(json.dumps(plan, indent=2, sort_keys=True))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Inspect a saved cleanroom run replay plan without moving hardware.")
    parser.add_argument("run_source", nargs="?", default=CHOOSE)
    parser.add_argument("--evidence-root", type=Path, default=DEFAULT_EVIDENCE_ROOT)
    parser.add_argument("--live-log-dir", type=Path, default=DEFAULT_LIVE_LOG_DIR)
    args = parser.parse_args()
    return inspect_command(args.run_source, args.evidence_root, args.live_log_dir)


if __name__ == "__main__":
    raise SystemExit(main())
