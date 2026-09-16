"""Build a reproducible Markdown/PNG report from retained optimizer evidence."""

from __future__ import annotations

import argparse
import csv
import json
import math
import shutil
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import cv2
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402


CLEANROOM_ROOT = Path(__file__).resolve().parents[1]
PYTHON_ENV = CLEANROOM_ROOT / "python_env"
DEFAULT_RUN_ROOT = (
    PYTHON_ENV
    / "log"
    / "cleanroom_run_evidence"
    / "20260831T141736_ball_1_fix"
)
DEFAULT_OUTPUT = (
    CLEANROOM_ROOT / "reports" / "optical_optimizer_data_2026-09-01"
)
DEFAULT_EVIDENCE_ROOT = PYTHON_ENV / "log" / "cleanroom_run_evidence"
DEFAULT_TIMING_OUTPUT = CLEANROOM_ROOT / "reports" / "optical_optimization_timings"
sys.path.insert(0, str(PYTHON_ENV))

import cleanroom_optical_strategies as strategies  # noqa: E402


JsonDict = dict[str, Any]
SPECS_BY_ID = {str(value["id"]): value for value in strategies.algorithm_specs()}


def as_dict(value: Any) -> JsonDict:
    return value if isinstance(value, dict) else {}


def load_json(path: Path) -> JsonDict:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise TypeError(f"expected a JSON object in {path}")
    return value


def parse_timestamp(value: Any) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError(f"timestamp has no timezone: {text}")
    return parsed.astimezone(timezone.utc)


def timing_record(state: JsonDict) -> JsonDict:
    started = parse_timestamp(state.get("started_at_utc"))
    completed_text = state.get("completed_at_utc")
    terminal_text = completed_text or state.get("failed_at_utc")
    ended = parse_timestamp(terminal_text)
    explicit = state.get("duration_seconds")
    if explicit is not None:
        duration = max(0.0, float(explicit))
        source = "explicit_duration_seconds"
    elif started is not None and ended is not None:
        duration = max(0.0, (ended - started).total_seconds())
        source = "started_to_completed" if completed_text else "started_to_failed"
    else:
        duration = None
        source = "unavailable_missing_terminal_timestamp"
    return {
        "started_at_utc": state.get("started_at_utc"),
        "completed_at_utc": completed_text,
        "failed_at_utc": state.get("failed_at_utc"),
        "duration_seconds": duration,
        "duration_source": source,
    }


def format_duration(value: Any) -> str:
    if value is None:
        return "unavailable"
    total = max(0, int(round(float(value))))
    hours, remainder = divmod(total, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}"


def session_path(folder: Path) -> Path:
    current = folder / "session.json"
    return current if current.is_file() else folder / "legacy_session.json"


def recommendation_actions(state: JsonDict) -> Counter[str]:
    actions: Counter[str] = Counter()
    for value in list(state.get("decision_history") or []):
        decision = as_dict(value)
        recommendation = as_dict(decision.get("recommendation")) or decision
        action = str(recommendation.get("action") or "")
        if action:
            actions[action] += 1
    return actions


def session_record(folder: Path) -> JsonDict:
    path = session_path(folder)
    state = load_json(path)
    samples = [
        as_dict(value)
        for value in list(state.get("samples") or [])
        if as_dict(value).get("grating_score") is not None
    ]
    scores = [float(value["grating_score"]) for value in samples]
    algorithm_id = str(as_dict(state.get("selection")).get("algorithm_id") or "unknown")
    first = scores[0] if scores else None
    observed = max(scores) if scores else None
    confirmed = state.get("best_confirmed_score")
    if confirmed is None:
        confirmed = as_dict(load_json(folder / "best_position_score.json").get("best_confirmed")).get(
            "score"
        ) if (folder / "best_position_score.json").is_file() else None
    actions = recommendation_actions(state)
    timing = timing_record(state)
    return {
        "folder": folder,
        "session_path": path,
        "state": state,
        "session_id": folder.name,
        "schema_version": state.get("schema_version"),
        "algorithm_id": algorithm_id,
        "status": state.get("status"),
        "phase": state.get("phase"),
        "run_id": state.get("run_id") or folder.parents[2].name,
        **timing,
        "samples": samples,
        "scores": scores,
        "sample_count": len(scores),
        "first_score": first,
        "best_observed_score": observed,
        "best_confirmed_score": None if confirmed is None else float(confirmed),
        "absolute_confirmed_gain": (
            None if first is None or confirmed is None else float(confirmed) - first
        ),
        "relative_confirmed_gain_percent": (
            None
            if first in (None, 0.0) or confirmed is None
            else 100.0 * (float(confirmed) - first) / abs(first)
        ),
        "steps": sorted(
            {
                float(as_dict(value.get("meta")).get("step_um"))
                for value in samples
                if as_dict(value.get("meta")).get("step_um") is not None
            },
            reverse=True,
        ),
        "actions": actions,
    }


def complete_representatives(records: list[JsonDict]) -> dict[str, JsonDict]:
    result: dict[str, JsonDict] = {}
    for record in records:
        if str(record["status"]) != "complete":
            continue
        algorithm_id = str(record["algorithm_id"])
        existing = result.get(algorithm_id)
        if existing is None or int(record["sample_count"]) > int(existing["sample_count"]):
            result[algorithm_id] = record
    return result


def save_score_traces(records: list[JsonDict], output: Path) -> None:
    colors = {
        "hybrid_pattern_quadratic": "#7e57c2",
        "pattern_eager": "#ef5350",
        "pattern_confidence": "#42a5f5",
    }
    fig, axes = plt.subplots(3, 1, figsize=(12, 11), sharex=False)
    for axis, algorithm_id in zip(
        axes,
        ("hybrid_pattern_quadratic", "pattern_eager", "pattern_confidence"),
        strict=True,
    ):
        matches = [value for value in records if value["algorithm_id"] == algorithm_id]
        for record in matches:
            scores = np.asarray(record["scores"], dtype=float)
            if not scores.size:
                continue
            alpha = 1.0 if record["status"] == "complete" else 0.5
            label = f"{record['session_id']} ({record['status']})"
            axis.plot(np.arange(1, len(scores) + 1), scores, color=colors[algorithm_id], alpha=alpha, linewidth=1.2, label=label)
            axis.plot(np.arange(1, len(scores) + 1), np.maximum.accumulate(scores), color="#111111", alpha=alpha, linewidth=1.0, linestyle="--")
        axis.set_title(str(SPECS_BY_ID[algorithm_id]["display_name"]))
        axis.set_ylabel("Measured score")
        axis.grid(alpha=0.22)
        axis.legend(fontsize=7, loc="best")
    axes[-1].set_xlabel("Measured sample number")
    fig.suptitle("Retained optimizer score traces (solid) and running best (dashed)")
    fig.tight_layout()
    fig.savefig(output, dpi=170)
    plt.close(fig)


def save_gain_efficiency(representatives: dict[str, JsonDict], output: Path) -> None:
    ordered = [
        value
        for algorithm_id in ("hybrid_pattern_quadratic", "pattern_eager", "pattern_confidence")
        if (value := representatives.get(algorithm_id)) is not None
    ]
    labels = [str(SPECS_BY_ID[str(value["algorithm_id"])]["display_name"]) for value in ordered]
    gains = [float(value["absolute_confirmed_gain"] or 0.0) for value in ordered]
    samples = [int(value["sample_count"]) for value in ordered]
    x = np.arange(len(ordered))
    fig, axis_gain = plt.subplots(figsize=(11, 5.8))
    bars = axis_gain.bar(x - 0.18, gains, width=0.36, color="#42a5f5", label="Confirmed score gain")
    axis_samples = axis_gain.twinx()
    axis_samples.bar(x + 0.18, samples, width=0.36, color="#ffb74d", label="Measured samples")
    axis_gain.set_xticks(x, labels, rotation=12, ha="right")
    axis_gain.set_ylabel("Confirmed score minus first measured score")
    axis_samples.set_ylabel("Samples")
    axis_gain.grid(axis="y", alpha=0.22)
    for bar, value in zip(bars, gains, strict=True):
        axis_gain.text(bar.get_x() + bar.get_width() / 2, bar.get_height(), f"{value:+.5f}", ha="center", va="bottom", fontsize=8)
    fig.legend(loc="upper right", bbox_to_anchor=(0.95, 0.95))
    fig.suptitle("Within-session gain and measurement cost (completed runs only)")
    fig.tight_layout()
    fig.savefig(output, dpi=170)
    plt.close(fig)


def save_stage_paths(representatives: dict[str, JsonDict], output: Path) -> None:
    stages = ("Align_Z1", "Align_Y1", "Align_Z2", "Align_Y2")
    colors = {"Align_Z1": "#ef5350", "Align_Y1": "#42a5f5", "Align_Z2": "#ab47bc", "Align_Y2": "#66bb6a"}
    ordered = [
        value
        for algorithm_id in ("hybrid_pattern_quadratic", "pattern_eager", "pattern_confidence")
        if (value := representatives.get(algorithm_id)) is not None
    ]
    fig, axes = plt.subplots(len(ordered), 1, figsize=(12, 9.5), sharex=False)
    if len(ordered) == 1:
        axes = [axes]
    for axis, record in zip(axes, ordered, strict=True):
        origin = as_dict(record["state"].get("optimizer_origin_pose"))
        for stage in stages:
            path = [
                float(as_dict(sample.get("measured_pose")).get(stage, math.nan)) - float(origin.get(stage, 0.0))
                for sample in record["samples"]
            ]
            axis.plot(np.arange(1, len(path) + 1), path, label=stage, color=colors[stage], linewidth=1.0)
        axis.set_title(str(SPECS_BY_ID[str(record["algorithm_id"])]["display_name"]))
        axis.set_ylabel("Offset (um)")
        axis.grid(alpha=0.22)
        axis.legend(ncol=4, fontsize=8)
    axes[-1].set_xlabel("Measured sample number")
    fig.suptitle("Measured four-stage trajectories relative to each session start")
    fig.tight_layout()
    fig.savefig(output, dpi=170)
    plt.close(fig)


def read_image(path: Path) -> np.ndarray:
    image = cv2.imread(str(path), cv2.IMREAD_COLOR)
    if image is None:
        raise FileNotFoundError(f"could not read retained optimizer image {path}")
    return cv2.cvtColor(image, cv2.COLOR_BGR2RGB)


def save_representative_images(representatives: dict[str, JsonDict], output: Path) -> None:
    ordered = [
        value
        for algorithm_id in ("hybrid_pattern_quadratic", "pattern_eager", "pattern_confidence")
        if (value := representatives.get(algorithm_id)) is not None
    ]
    fig, axes = plt.subplots(len(ordered), 2, figsize=(12, 4.4 * len(ordered)))
    if len(ordered) == 1:
        axes = np.asarray([axes])
    for row, record in enumerate(ordered):
        for column, role in enumerate(("initial", "final")):
            path = Path(record["folder"]) / "images" / f"{role}.bmp"
            axes[row, column].imshow(read_image(path))
            axes[row, column].axis("off")
            title = str(SPECS_BY_ID[str(record["algorithm_id"])]["display_name"])
            score_text = (
                f"first score {float(record['first_score']):.6g}"
                if role == "initial"
                else f"confirmed best {float(record['best_confirmed_score']):.6g}"
            )
            axes[row, column].set_title(f"{title}\n{role.title()} retained image - {score_text}")
    fig.suptitle("Retained boundary images for completed optimizer runs")
    fig.tight_layout()
    fig.savefig(output, dpi=150)
    plt.close(fig)


def fmt(value: Any, digits: int = 6) -> str:
    return "n/a" if value is None else f"{float(value):.{digits}g}"


def markdown_table(records: list[JsonDict]) -> list[str]:
    lines = [
        "| Session | Algorithm | Schema | Outcome | Duration | Samples | First | Best observed | Best confirmed | Confirmed gain | Decisions |",
        "| --- | --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |",
    ]
    for value in records:
        decisions = ", ".join(f"{key} {count}" for key, count in sorted(value["actions"].items())) or "none recorded"
        lines.append(
            "| "
            + " | ".join(
                [
                    str(value["session_id"]),
                    str(value["algorithm_id"]),
                    str(value["schema_version"]),
                    str(value["status"]),
                    format_duration(value["duration_seconds"]),
                    str(value["sample_count"]),
                    fmt(value["first_score"]),
                    fmt(value["best_observed_score"]),
                    fmt(value["best_confirmed_score"]),
                    fmt(value["absolute_confirmed_gain"]),
                    decisions,
                ]
            )
            + " |"
        )
    return lines


def build_all_run_timing_report(evidence_root: Path, output: Path) -> Path:
    folders = sorted(
        {
            folder
            for procedure_type in ("optical_optimization", "optical_first_improvement")
            for folder in evidence_root.glob(f"*/procedures/{procedure_type}/*")
            if folder.is_dir() and session_path(folder).is_file()
        }
    )
    records = [session_record(folder) for folder in folders]
    rows = [
        {
            "run_id": value["run_id"],
            "session_id": value["session_id"],
            "algorithm_id": value["algorithm_id"],
            "status": value["status"],
            "started_at_utc": value["started_at_utc"],
            "completed_at_utc": value["completed_at_utc"],
            "failed_at_utc": value["failed_at_utc"],
            "duration_seconds": value["duration_seconds"],
            "duration_hms": format_duration(value["duration_seconds"]),
            "duration_source": value["duration_source"],
            "sample_count": value["sample_count"],
            "session_path": str(value["session_path"]),
        }
        for value in records
    ]
    output.mkdir(parents=True, exist_ok=True)
    generated_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    payload = {
        "record_type": "cleanroom_optical_optimization_timing_summary",
        "generated_at_utc": generated_at,
        "evidence_root": str(evidence_root),
        "session_count": len(rows),
        "sessions_with_duration": sum(value["duration_seconds"] is not None for value in rows),
        "sessions_without_duration": sum(value["duration_seconds"] is None for value in rows),
        "sessions": rows,
    }
    json_path = output / "optical_optimization_timings.json"
    json_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    csv_path = output / "optical_optimization_timings.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]) if rows else ["run_id"])
        writer.writeheader()
        writer.writerows(rows)
    markdown_path = output / "OPTICAL_OPTIMIZATION_TIMINGS.md"
    lines = [
        "# Optical optimization timings",
        "",
        f"Generated `{generated_at}` from `{evidence_root}`.",
        "",
        f"Sessions: **{len(rows)}**; duration available: **{payload['sessions_with_duration']}**; unavailable: **{payload['sessions_without_duration']}**.",
        "",
        "| Run | Session | Algorithm | Status | Duration | Samples | Timing source |",
        "| --- | --- | --- | --- | ---: | ---: | --- |",
    ]
    for value in rows:
        lines.append(
            "| "
            + " | ".join(
                [
                    str(value["run_id"]),
                    str(value["session_id"]),
                    str(value["algorithm_id"]),
                    str(value["status"]),
                    str(value["duration_hms"]),
                    str(value["sample_count"]),
                    str(value["duration_source"]),
                ]
            )
            + " |"
        )
    lines.extend(
        [
            "",
            "Durations are wall-clock time from optimizer session start to completion or recorded failure. An unavailable duration is left blank in the machine-readable files; it is never estimated from file modification times.",
        ]
    )
    markdown_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return markdown_path


def actual_evidence_text(algorithm_id: str, values: list[JsonDict]) -> str:
    if not values:
        return "No retained run in this dataset."
    complete = [value for value in values if value["status"] == "complete"]
    outcomes = Counter(str(value["status"]) for value in values)
    outcome_text = ", ".join(f"{count} {name}" for name, count in sorted(outcomes.items()))
    run_label = "run" if len(values) == 1 else "runs"
    if not complete:
        return f"{len(values)} retained {run_label}: {outcome_text}; no completed run."
    representative = max(complete, key=lambda value: int(value["sample_count"]))
    return (
        f"{len(values)} retained {run_label}: {outcome_text}. Completed representative used "
        f"{representative['sample_count']} samples and changed the confirmed score by "
        f"{float(representative['absolute_confirmed_gain'] or 0.0):+.6g} "
        f"({float(representative['relative_confirmed_gain_percent'] or 0.0):+.1f}%)."
    )


def copy_evaluation_plots(run_root: Path, output: Path) -> list[str]:
    source_root = run_root / "procedures" / "optical_optimization_evaluation"
    copied = []
    for source in sorted(source_root.glob("*/reports/*.png")):
        target = output / f"evaluation_{source.name}"
        shutil.copy2(source, target)
        copied.append(target.name)
    return copied


def build_report(run_root: Path, output: Path) -> Path:
    procedure_root = run_root / "procedures" / "optical_optimization"
    records = [session_record(folder) for folder in sorted(procedure_root.iterdir()) if folder.is_dir()]
    representatives = complete_representatives(records)
    output.mkdir(parents=True, exist_ok=True)
    save_score_traces(records, output / "optimizer_score_traces.png")
    save_gain_efficiency(representatives, output / "optimizer_gain_and_cost.png")
    save_stage_paths(representatives, output / "optimizer_stage_paths.png")
    save_representative_images(representatives, output / "optimizer_retained_images.png")
    evaluation_plots = copy_evaluation_plots(run_root, output)

    by_algorithm = {
        algorithm_id: [value for value in records if value["algorithm_id"] == algorithm_id]
        for algorithm_id in strategies.ALGORITHM_ORDER
    }
    lines = [
        "# Optical optimizer data report",
        "",
        "Generated from retained run `20260831T141736_ball_1_fix` on 2026-09-01.",
        "",
        "## Executive findings",
        "",
        "- The dataset contains six optimizer sessions: four hybrid pattern/quadratic attempts, one eager-pattern run, and one confidence-guarded run.",
        "- Three sessions completed: the legacy hybrid run, eager pattern, and confidence-guarded pattern. The remaining hybrid sessions were cancelled twice and ended in error once.",
        "- The completed hybrid session produced the largest within-session confirmed gain, but it started from a much lower score, used schema 7, and has no retained lighting readbacks. It is not a controlled head-to-head winner.",
        "- Among current schema-8 completed sessions, eager pattern reached the higher absolute confirmed score; confidence guarded used almost the same number of samples from a different starting alignment. Absolute cross-session scores must not be treated as an algorithm-only comparison.",
        "- The score is a camera-derived local high-pass residual fraction, not calibrated optical power.",
        "",
        "## Recorded runs",
        "",
        *markdown_table(records),
        "",
        "![Measured score traces](optimizer_score_traces.png)",
        "",
        "![Within-session gain and cost](optimizer_gain_and_cost.png)",
        "",
        "![Measured stage paths](optimizer_stage_paths.png)",
        "",
        "## How each available algorithm works",
        "",
        "| Algorithm | Mechanism | Probe pattern | Decision/refinement behavior | Evidence in this dataset |",
        "| --- | --- | --- | --- | --- |",
    ]
    for spec in strategies.algorithm_specs():
        algorithm_id = str(spec["id"])
        lines.append(
            "| "
            + " | ".join(
                [
                    f"{spec['display_name']} (`{algorithm_id}`)",
                    str(spec["summary"]),
                    str(spec["probe_summary"]),
                    str(spec["decision_summary"]),
                    actual_evidence_text(algorithm_id, by_algorithm[algorithm_id]),
                ]
            )
            + " |"
        )
    lines.extend(
        [
            "",
            "## Representative retained camera images",
            "",
            "The left image is the first retained frame and the right image is the final retained frame for each completed algorithm run. These pictures show what was scored; they do not by themselves establish causal algorithm superiority.",
            "",
            "![Retained initial and final images](optimizer_retained_images.png)",
            "",
            "## Evaluator context",
            "",
            "The retained profile evaluator session was cancelled after 129 placements and 387 frames. It contains Z-common, Z-differential, and Y-common reports; Y-differential was not completed. Its combined plot is therefore partial.",
            "",
        ]
    )
    for name in evaluation_plots:
        lines.append(f"![{name}]({name})")
        lines.append("")
    lines.extend(
        [
            "## Interpretation limits",
            "",
            "- Sessions began from different machine poses and score baselines; the data are observational, not randomized paired trials.",
            "- The hybrid representative is imported schema-7 evidence and lacks retained lighting readbacks. Current schema-8 runs record the newer contract.",
            "- Cancelled/error sessions still describe probe behavior but cannot be used as completed convergence evidence.",
            "- Four algorithms (`full_grid_81`, `spsa`, `quadratic_trust`, and `bayesian_trust`) have no retained real run here. Their table entries describe implemented behavior only.",
            "- All replay and report generation is offline and read-only; it does not authorize or execute motion.",
            "",
            "## UI replay source",
            "",
            "The active UI replay uses the completed current-schema eager session `20260831T142910_d32d6f12` because it contains all three step sizes and 115 measured samples. The replay request is built with `cleanroom code/tools/replay_optical_optimizer_ui.py` and calls the active review renderer without dispatching an optimizer command.",
            "",
            "## Live UI inspection disposition",
            "",
            "The retained eager session was opened in the active Tk renderer before and after the geometry change. In the final current-block view, measured squares occupy complete Ball 1 grid cells without inter-cell gutters, adaptive coordinates share their nearest display cell while retaining exact values in hover evidence, and only panel outlines separate adjacent Ball 2 panels. In compact history, 1.0, 0.5, and 0.25 um samples use correspondingly scaled square widths; later samples may still obscure earlier samples by design.",
        ]
    )
    report = output / "OPTICAL_OPTIMIZER_DATA_REPORT_2026-09-01.md"
    report.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return report


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-root", type=Path, default=DEFAULT_RUN_ROOT)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--all-run-timings", action="store_true")
    parser.add_argument("--evidence-root", type=Path, default=DEFAULT_EVIDENCE_ROOT)
    parser.add_argument("--timing-output", type=Path, default=DEFAULT_TIMING_OUTPUT)
    args = parser.parse_args()
    if args.all_run_timings:
        report = build_all_run_timing_report(
            args.evidence_root.resolve(),
            args.timing_output.resolve(),
        )
    else:
        report = build_report(args.run_root.resolve(), args.output.resolve())
    print(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
