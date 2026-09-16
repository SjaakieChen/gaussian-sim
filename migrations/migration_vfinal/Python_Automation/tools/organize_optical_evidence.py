"""Organize legacy optical evidence and remove redundant camera-frame files.

The migration is deliberately metadata-first.  Every legacy session keeps its
JSON/CSV/events/reports and a frame inventory, while only the chronologically
first and last camera images are retained.  Run assignment is inferred from
the latest same-day run-folder timestamp preceding the session start.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
LOG_ROOT = ROOT / "python_env" / "log"
RUNS_ROOT = LOG_ROOT / "cleanroom_run_evidence"
LEGACY_ROOTS = (
    LOG_ROOT / "cleanroom_optical_alignment",
    LOG_ROOT / "cleanroom_optical_optimization_evaluation",
    LOG_ROOT / "cleanroom_optical_first_improvement",
)
# All currently discoverable run folders and legacy sessions are from August
# 2026, when Europe/Paris is CEST (UTC+02:00).  Use the explicit offset because
# the machine Python installation does not bundle the IANA tzdata package.
LOCAL_ZONE = timezone(timedelta(hours=2), name="Europe/Paris_CEST")
RUN_ID_TIMESTAMP_LENGTH = 15
MAX_RUN_ASSIGNMENT_GAP = timedelta(hours=8)
ACTIVE_WRITE_GRACE = timedelta(hours=1)


JsonDict = dict[str, Any]


def parse_timestamp(value: Any) -> datetime:
    text = str(value or "").strip()
    if not text:
        raise ValueError("timestamp is missing")
    return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(timezone.utc)


def run_started_at(run_id: str) -> datetime:
    local = datetime.strptime(run_id[:RUN_ID_TIMESTAMP_LENGTH], "%Y%m%dT%H%M%S")
    return local.replace(tzinfo=LOCAL_ZONE).astimezone(timezone.utc)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def write_json_atomic(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", delete=False, dir=path.parent, suffix=".tmp"
    ) as handle:
        json.dump(payload, handle, indent=2, sort_keys=True)
        handle.write("\n")
        temporary = Path(handle.name)
    os.replace(temporary, path)


def is_within(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
    except ValueError:
        return False
    return True


def procedure_type(state: JsonDict) -> str:
    record_type = str(state.get("record_type") or "")
    if "evaluation" in record_type:
        return "optical_optimization_evaluation"
    if "first_improvement" in record_type:
        return "optical_first_improvement"
    return "optical_optimization"


def run_candidates() -> list[tuple[datetime, Path]]:
    values = []
    for folder in RUNS_ROOT.iterdir():
        if not folder.is_dir():
            continue
        try:
            values.append((run_started_at(folder.name), folder.resolve()))
        except (ValueError, IndexError):
            continue
    return sorted(values)


def infer_run(session_started: datetime, candidates: list[tuple[datetime, Path]]) -> tuple[Path, float]:
    same_day = [
        (started, folder)
        for started, folder in candidates
        if started.astimezone(LOCAL_ZONE).date()
        == session_started.astimezone(LOCAL_ZONE).date()
        and started <= session_started
    ]
    if not same_day:
        raise ValueError(f"no preceding same-day run exists for {session_started.isoformat()}")
    started, folder = max(same_day, key=lambda value: value[0])
    gap = session_started - started
    if gap > MAX_RUN_ASSIGNMENT_GAP:
        raise ValueError(
            f"nearest preceding run {folder.name} is {gap} before the session, above the mapping limit"
        )
    return folder, gap.total_seconds()


def frame_metadata_records(value: Any) -> list[JsonDict]:
    records: list[JsonDict] = []
    if isinstance(value, dict):
        if value.get("source_image_sha256") and value.get("recorded_at_utc"):
            records.append(value)
        for child in value.values():
            records.extend(frame_metadata_records(child))
    elif isinstance(value, list):
        for child in value:
            records.extend(frame_metadata_records(child))
    return records


def frame_inventory(frame_dir: Path, state: JsonDict) -> list[JsonDict]:
    metadata_by_name = {
        Path(str(record.get("saved_image_path") or "")).name: record
        for record in frame_metadata_records(state)
        if record.get("saved_image_path")
    }
    result = []
    for path in sorted(value for value in frame_dir.iterdir() if value.is_file()):
        record = metadata_by_name.get(path.name, {})
        result.append(
            {
                "file_name": path.name,
                "size_bytes": path.stat().st_size,
                "recorded_at_utc": record.get("recorded_at_utc"),
                "source_image_sha256": record.get("source_image_sha256"),
                "saved_image_sha256": record.get("saved_image_sha256"),
                "camera_id": record.get("camera_id"),
                "analog_readbacks": record.get("analog_readbacks"),
                "machine_positions_um": record.get("machine_positions_um"),
                "analysis": record.get("analysis"),
            }
        )
    return result


def legacy_best_position_score(state: JsonDict, run_id: str, procedure_id: str) -> JsonDict:
    confirmed_pose = state.get("best_confirmed_pose") or state.get("best_pose")
    confirmed_score = (
        state.get("best_confirmed_score")
        if state.get("best_confirmed_score") is not None
        else state.get("best_score")
    )
    observed_pose = state.get("best_observed_pose") or state.get("best_pose")
    observed_score = (
        state.get("best_observed_score")
        if state.get("best_observed_score") is not None
        else state.get("best_score")
    )
    samples = [value for value in list(state.get("samples") or []) if isinstance(value, dict)]
    closest_sample = None
    if samples and observed_score is not None:
        def sample_score(value: JsonDict) -> float:
            for key in ("grating_score", "score", "median_score"):
                if value.get(key) is not None:
                    return float(value[key])
            return float("-inf")

        scored = [value for value in samples if sample_score(value) != float("-inf")]
        if scored:
            closest_sample = min(
                scored,
                key=lambda value: abs(sample_score(value) - float(observed_score)),
            )
    readbacks = []
    for frame in frame_metadata_records(closest_sample or {}):
        analog = frame.get("analog_readbacks")
        if isinstance(analog, dict) and analog:
            readbacks.append(analog)
    configuration = state.get("configuration") if isinstance(state.get("configuration"), dict) else {}
    commanded = configuration.get("commanded_camera_settings")
    return {
        "schema_version": 1,
        "record_type": "cleanroom_legacy_optical_best_position_score",
        "run_id": run_id,
        "procedure_id": procedure_id,
        "source_schema_version": state.get("schema_version"),
        "procedure_status": state.get("status"),
        "completed_at_utc": state.get("completed_at_utc"),
        "score_definition_version": configuration.get("score_definition_version"),
        "primary_score_id": configuration.get("primary_score_id"),
        "best_confirmed": {"position_um": confirmed_pose, "score": confirmed_score},
        "best_observed": {"position_um": observed_pose, "score": observed_score},
        "lighting_settings": {
            "commanded_camera_settings": commanded,
            "measured_frame_readbacks": readbacks,
            "availability": "recorded" if commanded or readbacks else "not_recorded_by_legacy_schema",
        },
        "final_pose_verification": state.get("final_pose_verification"),
    }


def copy_metadata(source: Path, destination: Path) -> None:
    destination.mkdir(parents=True, exist_ok=False)
    for child in source.iterdir():
        if child.name == "frames":
            continue
        target_name = {
            "session.json": "legacy_session.json",
            "manifest.json": "legacy_manifest.json",
        }.get(child.name, child.name)
        target = destination / target_name
        if child.is_dir():
            shutil.copytree(child, target)
        elif child.is_file():
            shutil.copy2(child, target)


def retain_boundary_images(
    frame_files: list[Path], destination: Path
) -> list[JsonDict]:
    if not frame_files:
        return []
    image_dir = destination / "images"
    image_dir.mkdir(parents=True, exist_ok=True)
    selected = [("initial", frame_files[0]), ("final", frame_files[-1])]
    retained = []
    for role, source in selected:
        suffix = source.suffix.lower() or ".bmp"
        target = image_dir / f"{role}{suffix}"
        shutil.copy2(source, target)
        source_hash = sha256_file(source)
        target_hash = sha256_file(target)
        if source_hash != target_hash:
            raise ValueError(f"retained {role} image did not verify for {source}")
        retained.append(
            {
                "role": role,
                "original_file_name": source.name,
                "path": str(target),
                "sha256": target_hash,
                "size_bytes": target.stat().st_size,
            }
        )
    return retained


def delete_frame_files(frame_files: list[Path], allowed_frame_dir: Path) -> tuple[int, int]:
    deleted_count = 0
    deleted_bytes = 0
    allowed = allowed_frame_dir.resolve()
    for path in frame_files:
        resolved = path.resolve()
        if resolved.parent != allowed or not is_within(resolved, LOG_ROOT):
            raise ValueError(f"refusing to delete frame outside the verified evidence folder: {resolved}")
        size = resolved.stat().st_size
        resolved.unlink()
        deleted_count += 1
        deleted_bytes += size
    return deleted_count, deleted_bytes


def update_run_manifest(run_root: Path, entry: JsonDict) -> None:
    path = run_root / "manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if str(manifest.get("run_id") or "") != run_root.name:
        raise ValueError(f"run manifest ID does not match {run_root}")
    procedures = manifest.setdefault("procedures", [])
    if not isinstance(procedures, list):
        raise ValueError(f"procedures is malformed in {path}")
    existing_index = next(
        (
            index
            for index, value in enumerate(procedures)
            if str(value.get("procedure_id") or "") == str(entry["procedure_id"])
        ),
        None,
    )
    if existing_index is None:
        procedures.append(entry)
    else:
        procedures[existing_index] = entry
    latest = manifest.setdefault("latest_by_procedure_type", {})
    current = latest.get(entry["procedure_type"]) if isinstance(latest, dict) else None
    current_started = str((current or {}).get("started_at_utc") or "")
    if not current_started or current_started <= str(entry.get("started_at_utc") or ""):
        latest[entry["procedure_type"]] = entry
    manifest["updated_at_utc"] = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    write_json_atomic(path, manifest)


def migrate_legacy_session(
    session_path: Path,
    candidates: list[tuple[datetime, Path]],
    *,
    apply: bool,
    only_run_id: str | None = None,
) -> JsonDict:
    source = session_path.parent.resolve()
    if not any(is_within(source, root) for root in LEGACY_ROOTS):
        raise ValueError(f"legacy session is outside an allowed root: {source}")
    state = json.loads(session_path.read_text(encoding="utf-8"))
    session_id = str(state.get("session_id") or source.name)
    started = parse_timestamp(state.get("started_at_utc"))
    run_root, gap_seconds = infer_run(started, candidates)
    kind = procedure_type(state)
    destination = run_root / "procedures" / kind / session_id
    if only_run_id and run_root.name != only_run_id:
        return {
            "action": "skip_run_filter",
            "session_id": session_id,
            "run_id": run_root.name,
        }
    frame_dir = source / "frames"
    frame_files = sorted(value for value in frame_dir.iterdir() if value.is_file()) if frame_dir.is_dir() else []
    inventory = frame_inventory(frame_dir, state) if frame_dir.is_dir() else []
    original_status = str(state.get("status") or "unknown")
    source_age = datetime.now(timezone.utc) - datetime.fromtimestamp(
        session_path.stat().st_mtime, tz=timezone.utc
    )
    effective_status = (
        "abandoned"
        if original_status == "running" and source_age > ACTIVE_WRITE_GRACE
        else original_status
    )
    if original_status == "running" and effective_status == "running":
        return {"action": "skip_live", "session_id": session_id, "source": str(source)}
    plan = {
        "action": "migrate_legacy",
        "session_id": session_id,
        "procedure_type": kind,
        "source": str(source),
        "destination": str(destination),
        "run_id": run_root.name,
        "mapping_gap_seconds": gap_seconds,
        "frame_count": len(frame_files),
        "frame_bytes": sum(value.stat().st_size for value in frame_files),
        "effective_status": effective_status,
    }
    if not apply:
        return plan
    if destination.exists():
        return {**plan, "action": "skip_existing_destination"}

    copy_metadata(source, destination)
    retained = retain_boundary_images(frame_files, destination)
    write_json_atomic(destination / "tables" / "legacy_frame_inventory.json", inventory)
    migration = {
        "schema_version": 1,
        "record_type": "cleanroom_legacy_optical_evidence_import",
        "run_id": run_root.name,
        "procedure_id": session_id,
        "procedure_type": kind,
        "source_record_type": state.get("record_type"),
        "source_schema_version": state.get("schema_version"),
        "source_status": original_status,
        "effective_status": effective_status,
        "started_at_utc": state.get("started_at_utc"),
        "completed_at_utc": state.get("completed_at_utc"),
        "imported_at_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "timestamp_mapping": {
            "method": "latest preceding same-day run-folder timestamp in Europe/Paris",
            "gap_seconds": gap_seconds,
            "source_folder": str(source),
        },
        "frame_retention": {
            "policy": "metadata_for_every_frame_plus_initial_and_final_snapshots",
            "original_frame_count": len(frame_files),
            "original_frame_bytes": sum(value.stat().st_size for value in frame_files),
            "retained_images": retained,
            "inventory": str(destination / "tables" / "legacy_frame_inventory.json"),
        },
    }
    write_json_atomic(destination / "manifest.json", migration)
    best_record = None
    if kind in {"optical_optimization", "optical_first_improvement"}:
        best_record = legacy_best_position_score(state, run_root.name, session_id)
        write_json_atomic(destination / "best_position_score.json", best_record)
        migration["best_position_score"] = best_record
        migration["files"] = {
            "best_position_score": str(destination / "best_position_score.json")
        }
        write_json_atomic(destination / "manifest.json", migration)
    entry = {
        "schema_version": 3,
        "record_type": "cleanroom_run_procedure_entry",
        "run_id": run_root.name,
        "procedure_type": kind,
        "procedure_id": session_id,
        "status": effective_status,
        "phase": state.get("phase"),
        "started_at_utc": state.get("started_at_utc"),
        "completed_at_utc": state.get("completed_at_utc"),
        "folder": str(destination),
        "session_path": str(destination / "legacy_session.json"),
        "manifest_path": str(destination / "manifest.json"),
        "legacy_import": True,
        "source_schema_version": state.get("schema_version"),
        "frame_count": len(frame_files),
        "retained_image_count": len(retained),
        "best_position_um": (best_record or {}).get("best_confirmed", {}).get(
            "position_um"
        ),
        "best_score": (best_record or {}).get("best_confirmed", {}).get("score"),
        "best_position_score_path": str(destination / "best_position_score.json")
        if best_record
        else None,
    }
    update_run_manifest(run_root, entry)
    deleted_count, deleted_bytes = delete_frame_files(frame_files, frame_dir)
    migration["frame_retention"]["deleted_frame_count"] = deleted_count
    migration["frame_retention"]["deleted_frame_bytes"] = deleted_bytes
    write_json_atomic(destination / "manifest.json", migration)
    write_json_atomic(
        source / "migrated_to_run.json",
        {
            "record_type": "cleanroom_optical_evidence_migration_pointer",
            "run_id": run_root.name,
            "procedure_id": session_id,
            "destination": str(destination),
            "frame_files_deleted_after_boundary_snapshot_retention": deleted_count,
        },
    )
    return {**plan, "deleted_frame_count": deleted_count, "deleted_frame_bytes": deleted_bytes}


def refresh_imported_best_records(run_id: str) -> int:
    run_root = RUNS_ROOT / run_id
    if not run_root.is_dir():
        return 0
    run_manifest_path = run_root / "manifest.json"
    run_manifest = json.loads(run_manifest_path.read_text(encoding="utf-8"))
    procedures = run_manifest.get("procedures")
    if not isinstance(procedures, list):
        raise ValueError(f"procedures is malformed in {run_manifest_path}")
    updated = 0
    for kind in ("optical_optimization", "optical_first_improvement"):
        procedure_root = run_root / "procedures" / kind
        if not procedure_root.is_dir():
            continue
        for session_path in procedure_root.glob("*/legacy_session.json"):
            state = json.loads(session_path.read_text(encoding="utf-8"))
            procedure_id = str(state.get("session_id") or session_path.parent.name)
            record = legacy_best_position_score(state, run_id, procedure_id)
            output = session_path.parent / "best_position_score.json"
            write_json_atomic(output, record)
            manifest_path = session_path.parent / "manifest.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["best_position_score"] = record
            manifest.setdefault("files", {})["best_position_score"] = str(output)
            write_json_atomic(manifest_path, manifest)
            for entry in procedures:
                if str(entry.get("procedure_id") or "") == procedure_id:
                    entry["best_position_um"] = record["best_confirmed"]["position_um"]
                    entry["best_score"] = record["best_confirmed"]["score"]
                    entry["best_position_score_path"] = str(output)
                    break
            updated += 1
    if updated:
        write_json_atomic(run_manifest_path, run_manifest)
    return updated


def backfill_terminal_run_scoped_best_records(run_id: str) -> int:
    run_root = RUNS_ROOT / run_id
    procedure_root = run_root / "procedures" / "optical_optimization"
    if not procedure_root.is_dir():
        return 0
    run_manifest_path = run_root / "manifest.json"
    run_manifest = json.loads(run_manifest_path.read_text(encoding="utf-8"))
    procedures = run_manifest.get("procedures")
    if not isinstance(procedures, list):
        raise ValueError(f"procedures is malformed in {run_manifest_path}")
    updated = 0
    for session_path in procedure_root.glob("*/session.json"):
        state = json.loads(session_path.read_text(encoding="utf-8"))
        if str(state.get("status") or "") == "running":
            continue
        output = session_path.parent / "best_position_score.json"
        if output.is_file():
            continue
        procedure_id = str(state.get("procedure_id") or state.get("session_id") or session_path.parent.name)
        record = legacy_best_position_score(state, run_id, procedure_id)
        record["record_type"] = "cleanroom_optical_best_position_score_backfill"
        write_json_atomic(output, record)
        manifest_path = session_path.parent / "manifest.json"
        if manifest_path.is_file():
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["best_position_score"] = record
            manifest.setdefault("files", {})["best_position_score"] = str(output)
            write_json_atomic(manifest_path, manifest)
        for entry in procedures:
            if str(entry.get("procedure_id") or "") == procedure_id:
                entry["best_position_um"] = record["best_confirmed"]["position_um"]
                entry["best_score"] = record["best_confirmed"]["score"]
                entry["best_position_score_path"] = str(output)
                break
        updated += 1
    if updated:
        write_json_atomic(run_manifest_path, run_manifest)
    return updated


def prune_run_scoped_session(
    session_path: Path, *, apply: bool, only_run_id: str | None = None
) -> JsonDict:
    folder = session_path.parent.resolve()
    if not is_within(folder, RUNS_ROOT):
        raise ValueError(f"run-scoped session is outside the run evidence root: {folder}")
    state = json.loads(session_path.read_text(encoding="utf-8"))
    session_id = str(state.get("session_id") or folder.name)
    run_id = folder.relative_to(RUNS_ROOT.resolve()).parts[0]
    if only_run_id and run_id != only_run_id:
        return {"action": "skip_run_filter", "session_id": session_id, "run_id": run_id}
    if str(state.get("status") or "") == "running":
        return {"action": "skip_live", "session_id": session_id, "source": str(folder)}
    frame_dir = folder / "frames"
    frame_files = sorted(value for value in frame_dir.iterdir() if value.is_file()) if frame_dir.is_dir() else []
    plan = {
        "action": "prune_run_scoped",
        "session_id": session_id,
        "source": str(folder),
        "frame_count": len(frame_files),
        "frame_bytes": sum(value.stat().st_size for value in frame_files),
    }
    if not apply or not frame_files:
        return plan
    inventory = frame_inventory(frame_dir, state)
    retained = retain_boundary_images(frame_files, folder)
    write_json_atomic(folder / "tables" / "frame_inventory_before_pruning.json", inventory)
    deleted_count, deleted_bytes = delete_frame_files(frame_files, frame_dir)
    cleanup = {
        "schema_version": 1,
        "record_type": "cleanroom_optical_frame_retention_cleanup",
        "policy": "metadata_for_every_frame_plus_initial_and_final_snapshots",
        "procedure_id": session_id,
        "cleaned_at_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "deleted_frame_count": deleted_count,
        "deleted_frame_bytes": deleted_bytes,
        "retained_images": retained,
    }
    write_json_atomic(folder / "image_retention_cleanup.json", cleanup)
    manifest_path = folder / "manifest.json"
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["image_retention_cleanup"] = cleanup
        write_json_atomic(manifest_path, manifest)
    return {**plan, "deleted_frame_count": deleted_count, "deleted_frame_bytes": deleted_bytes}


def execute(
    *,
    apply: bool,
    only_run_id: str | None = None,
    prune_only: bool = False,
) -> JsonDict:
    candidates = run_candidates()
    results = []
    if not prune_only:
        for root in LEGACY_ROOTS:
            if not root.is_dir():
                continue
            for session_path in sorted(root.glob("*/session.json")):
                results.append(
                    migrate_legacy_session(
                        session_path,
                        candidates,
                        apply=apply,
                        only_run_id=only_run_id,
                    )
                )
    for session_path in sorted(RUNS_ROOT.glob("*/procedures/*/*/session.json")):
        results.append(
            prune_run_scoped_session(
                session_path,
                apply=apply,
                only_run_id=only_run_id,
            )
        )
    refreshed_best_records = (
        refresh_imported_best_records(only_run_id)
        if apply and only_run_id
        else 0
    )
    backfilled_run_scoped_best_records = (
        backfill_terminal_run_scoped_best_records(only_run_id)
        if apply and only_run_id
        else 0
    )
    return {
        "mode": "apply" if apply else "dry_run",
        "results": results,
        "frame_count": sum(int(value.get("frame_count") or 0) for value in results),
        "frame_bytes": sum(int(value.get("frame_bytes") or 0) for value in results),
        "deleted_frame_count": sum(
            int(value.get("deleted_frame_count") or 0) for value in results
        ),
        "deleted_frame_bytes": sum(
            int(value.get("deleted_frame_bytes") or 0) for value in results
        ),
        "refreshed_best_position_score_records": refreshed_best_records,
        "backfilled_run_scoped_best_position_score_records": (
            backfilled_run_scoped_best_records
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--apply",
        action="store_true",
        help="perform verified copies, run-manifest updates, and intermediate-frame deletion",
    )
    parser.add_argument(
        "--run-id",
        help="limit migration and cleanup to one exact run ID",
    )
    parser.add_argument(
        "--prune-only",
        action="store_true",
        help="prune terminal run-scoped session frames without importing legacy sessions",
    )
    args = parser.parse_args()
    print(
        json.dumps(
            execute(
                apply=args.apply,
                only_run_id=args.run_id,
                prune_only=args.prune_only,
            ),
            indent=2,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
