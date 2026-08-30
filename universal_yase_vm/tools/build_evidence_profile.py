"""Build a read-only simulator profile from checked-in cleanroom evidence."""

from __future__ import annotations

import argparse
import hashlib
import json
import statistics
from pathlib import Path
from typing import Any


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def stats(values: list[float]) -> dict[str, float | int]:
    if not values:
        return {"count": 0}
    ordered_abs = sorted(abs(value) for value in values)
    index_95 = min(len(ordered_abs) - 1, round(0.95 * (len(ordered_abs) - 1)))
    return {
        "count": len(values),
        "mean": statistics.fmean(values),
        "median": statistics.median(values),
        "population_sigma": statistics.pstdev(values) if len(values) > 1 else 0.0,
        "abs_p95": ordered_abs[index_95],
        "max_abs": max(ordered_abs),
    }


def flatten_positions(value: dict[str, Any]) -> dict[str, float]:
    result: dict[str, float] = {}
    for group, axes in value.items():
        if not isinstance(axes, dict):
            continue
        for axis, number in axes.items():
            if isinstance(number, (int, float)):
                result[f"{group}.{axis}"] = float(number)
    return result


def build(repo_root: Path) -> dict[str, Any]:
    evidence_root = repo_root / "cleanroom code" / "python_env" / "log" / "cleanroom_run_evidence"
    active_source = repo_root / "cleanroom code" / "python_env" / "cleanroom_workflow.py"
    runs: list[dict[str, Any]] = []
    move_errors: dict[str, list[float]] = {}
    stationary: dict[str, list[float]] = {}
    setting_differences: dict[str, list[float]] = {}
    daily_offsets: dict[str, list[dict[str, float]]] = {"ball_1": [], "ball_2": []}

    for run_dir in sorted(path for path in evidence_root.iterdir() if path.is_dir() and path.name != "LAPTOP_EMULATION_ONLY"):
        manifest = run_dir / "manifest.json"
        if not manifest.is_file():
            continue
        checkpoints: list[tuple[Path, dict[str, Any]]] = []
        for path in run_dir.glob("**/checkpoint.json"):
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            checkpoints.append((path, payload))
        if not checkpoints:
            continue
        final_path, final_payload = max(
            checkpoints,
            key=lambda item: sum(
                len(value.get("applied_moves", []))
                for value in item[1].get("memory_snapshot", {}).get("transitions", {}).values()
                if isinstance(value, dict)
            ),
        )
        memory = final_payload.get("memory_snapshot", {})
        run_entry = {
            "run_id": run_dir.name,
            "manifest_relative_path": manifest.relative_to(repo_root).as_posix(),
            "manifest_sha256": sha256_file(manifest),
            "statistics_checkpoint_relative_path": final_path.relative_to(repo_root).as_posix(),
        }
        runs.append(run_entry)
        for target, calibration in memory.get("calibrations", {}).items():
            offsets = calibration.get("daily_offset_um", {}) if isinstance(calibration, dict) else {}
            if target in daily_offsets and offsets:
                daily_offsets[target].append({key: float(value) for key, value in offsets.items()})
        for transition in memory.get("transitions", {}).values():
            if not isinstance(transition, dict):
                continue
            for move in transition.get("applied_moves", []):
                if not isinstance(move, dict) or not isinstance(move.get("target_error_um"), (int, float)):
                    continue
                move_errors.setdefault(str(move.get("stage")), []).append(float(move["target_error_um"]))

        for review_path in run_dir.glob("captures/*/revision_*/review.json"):
            try:
                review = json.loads(review_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            before = flatten_positions(review.get("machine_positions_before_grab_um", {}))
            after = flatten_positions(review.get("machine_positions_after_grab_um", {}))
            for key in before.keys() & after.keys():
                stationary.setdefault(key, []).append(after[key] - before[key])
            records = review.get("camera_settings", {}).get("readback_record", {})
            if isinstance(records, dict):
                for key, record in records.items():
                    if isinstance(record, dict) and isinstance(record.get("difference"), (int, float)):
                        setting_differences.setdefault(str(key), []).append(float(record["difference"]))

    return {
        "schema_version": 1,
        "profile_kind": "offsite_simulator_evidence_profile",
        "source_checkout": str(repo_root),
        "active_cleanroom_source": {
            "relative_path": active_source.relative_to(repo_root).as_posix(),
            "sha256": sha256_file(active_source),
        },
        "runs": runs,
        "observed_move_target_error_um_by_stage": {key: stats(values) for key, values in sorted(move_errors.items())},
        "observed_stationary_grab_delta_um_by_axis": {key: stats(values) for key, values in sorted(stationary.items())},
        "observed_setting_difference_by_key": {key: stats(values) for key, values in sorted(setting_differences.items())},
        "observed_daily_offsets_um": daily_offsets,
        "simulation_policy": {
            "move_error": "seeded normal sample using observed mean and population sigma, clipped to observed max_abs",
            "stationary_grab_delta": "seeded normal sample from observed before/after-grab differences",
            "daily_offsets": "seeded whole-vector resample from one of the three recorded runs",
            "setting_differences": "diagnostic only; not sampled because records include operator-retained settings as well as controller readback",
            "values_are_machine_limits": False,
            "values_are_commissioning_evidence": False,
        },
        "unknown_or_unmeasured": [
            "controller hard limits and clamping behavior",
            "backlash by direction and load",
            "thermal drift over a full production day",
            "camera localization and autofocus error distributions",
            "motion timing distributions and controller queue latency",
            "collision geometry",
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--output", type=Path, default=Path(__file__).resolve().parents[1] / "profiles" / "current_cleanroom_evidence_profile.json")
    args = parser.parse_args()
    value = build(args.repo_root.resolve())
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(args.output)


if __name__ == "__main__":
    main()
