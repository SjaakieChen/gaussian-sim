"""Build and verify a recoverable snapshot of the active cleanroom deployment.

The destination must not already exist.  This tool never changes the active
tree or the existing ``Migration/move back`` package; callers can inspect the
new package before swapping it into place.
"""

from __future__ import annotations

import argparse
import csv
from datetime import date, datetime
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tokenize
import xml.etree.ElementTree as ET


RUNTIME_FILES = (
    "_cleanroom_autofocus_subprocess_runner.py",
    "_cleanroom_manual_save_subprocess_runner.py",
    "_cleanroom_replay_selector_subprocess_runner.py",
    "cleanroom_autofocus.py",
    "cleanroom_data.json",
    "cleanroom_detection_support.py",
    "cleanroom_focus_metrics.py",
    "cleanroom_manual_save.py",
    "cleanroom_optical_alignment.py",
    "cleanroom_optical_strategies.py",
    "cleanroom_preflight_check.py",
    "cleanroom_review_ui.py",
    "cleanroom_run_replay.py",
    "cleanroom_workflow.py",
    "hill_climb.py",
    "patch_tmpython_stdout.py",
    "peak_scan.py",
    "requirements.txt",
    "vision_recognition_lab.py",
)
RETIRED_SUB_FOLDERS = (
    "SUB_alignment_solving",
    "SUB_default_positioning",
    "SUB_Testing",
    "SUB_vision_recognition",
)
ROOT_COMPLAINT_FILES = (
    "MIGRATION_V14_COMPLAINTS_2026-08-07.md",
    "MIGRATION_V15_COMPLAINTS_2026-08-11.md",
    "MIGRATION_V16_COMPLAINTS_2026-08-12.md",
    "MIGRATION_V17_COMPLAINTS_2026-08-13.md",
    "MIGRATION_V18_COMPLAINTS_2026-08-18.md",
)
PYTHON_DOC_FILES = (
    "CLEANROOM_LIGHTING_REGIME.md",
    "CLEANROOM_WORKFLOW.md",
    "COMMON_MISTAKES.md",
    "MACHINE_CONFIGURATION.md",
    "README.md",
)
MACHINE_CONTEXT_FILES = (
    "Positioning_ManualPositionAdjustmentMain.vi",
    "Process.ini",
    "prototypes.xml",
    "Sequencer.ini",
)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--snapshot-date",
        type=date.fromisoformat,
        default=date.today(),
        help="local calendar date whose run evidence and manual saves are packaged (YYYY-MM-DD)",
    )
    parser.add_argument("--label", default="Working Run", help="operator-facing label for the saved run package")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    workspace = args.workspace.resolve()
    migration_root = (workspace / "Migration").resolve()
    output = args.output.resolve()
    snapshot_date: date = args.snapshot_date
    snapshot_date_text = snapshot_date.isoformat()
    snapshot_date_compact = snapshot_date.strftime("%Y%m%d")
    run_label = str(args.label).strip()
    if not run_label:
        raise ValueError("label must not be empty")
    saved_root_name = f"saved_runs_{snapshot_date_text}_working_run"
    if output.exists():
        raise RuntimeError(f"output already exists: {output}")
    if output.parent != migration_root:
        raise RuntimeError(f"output must be a direct child of {migration_root}")
    output.mkdir(parents=False)

    log_root = workspace / "python_env/log"
    evidence_source = log_root / "cleanroom_run_evidence"
    run_sources = sorted(
        (
            path
            for path in evidence_source.iterdir()
            if path.is_dir() and path.name.startswith(snapshot_date_compact)
        ),
        key=lambda item: item.name.lower(),
    )
    if not run_sources:
        raise RuntimeError(f"no run-evidence directories found for {snapshot_date_text}")
    manual_root = log_root / "manual_saved_position_images"

    def modified_on_snapshot_date(path: Path) -> bool:
        return datetime.fromtimestamp(path.stat().st_mtime).astimezone().date() == snapshot_date

    manual_sources = sorted(
        (path for path in manual_root.rglob("*") if path.is_file() and modified_on_snapshot_date(path)),
        key=lambda item: item.as_posix().lower(),
    )
    operational_sources = sorted(
        (
            path
            for path in log_root.glob("cleanroom_*.json")
            if path.is_file() and modified_on_snapshot_date(path)
        ),
        key=lambda item: item.name.lower(),
    )

    records: list[dict[str, object]] = []

    def copy_file(source: Path, relative: str) -> None:
        source = source.resolve()
        if not source.is_file():
            raise FileNotFoundError(source)
        destination = output / Path(relative)
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
        source_hash = sha256_file(source)
        destination_hash = sha256_file(destination)
        if source_hash != destination_hash or source.stat().st_size != destination.stat().st_size:
            raise RuntimeError(f"copy does not match source: {source} -> {destination}")
        records.append(
            {
                "PackagePath": destination.relative_to(output).as_posix(),
                "SourcePath": str(source),
                "Bytes": destination.stat().st_size,
                "SHA256": destination_hash,
                "SourceBytes": source.stat().st_size,
                "SourceSHA256": source_hash,
                "SourceLastWriteTime": datetime.fromtimestamp(source.stat().st_mtime).astimezone().isoformat(timespec="seconds"),
                "CopyMatchesSource": True,
            }
        )

    def copy_tree(source_root: Path, relative_root: str, pattern: str = "*") -> None:
        source_root = source_root.resolve()
        if not source_root.is_dir():
            raise FileNotFoundError(source_root)
        for source in sorted(source_root.rglob(pattern), key=lambda item: item.as_posix().lower()):
            if source.is_file():
                relative = Path(relative_root) / source.relative_to(source_root)
                copy_file(source, relative.as_posix())

    copy_tree(workspace / "data/standard_images/newhead", "deployed_snapshot/data/standard_images/newhead")
    copy_tree(workspace / "PanelSettings", "deployed_snapshot/PanelSettings")
    for name in RUNTIME_FILES:
        copy_file(workspace / "python_env" / name, f"deployed_snapshot/python_env/{name}")
    for source in manual_sources:
        relative = source.relative_to(manual_root)
        copy_file(source, (Path("deployed_snapshot/python_env/log/manual_saved_position_images") / relative).as_posix())
    copy_tree(workspace / "reference_data", "deployed_snapshot/reference_data")
    copy_tree(workspace / "SUB_cleanroom_manual", "deployed_snapshot/SUB_cleanroom_manual", "*.xseq")
    copy_tree(
        workspace / "SUB_cleanroom_vision_workflow",
        "deployed_snapshot/SUB_cleanroom_vision_workflow",
        "*.xseq",
    )
    copy_tree(workspace / "tools", "deployed_snapshot/tools")
    copy_file(workspace / "measurement_plan.json", "deployed_snapshot/measurement_plan.json")

    for name in MACHINE_CONTEXT_FILES:
        copy_file(workspace / name, f"machine_context/{name}")
    copy_file(
        Path("D:/TestMasterData/System/SUB_SYS_AxisWaitFinishList.xseq"),
        "machine_dependencies/System/SUB_SYS_AxisWaitFinishList.xseq",
    )

    for name in PYTHON_DOC_FILES:
        copy_file(workspace / "python_env" / name, f"md_files/python_env/{name}")
    for name in ROOT_COMPLAINT_FILES:
        copy_file(workspace / name, f"md_files/root/{name}")
    copy_file(
        workspace / "MIGRATION_V18_COMPLAINTS_2026-08-18.md",
        "MIGRATION_V18_COMPLAINTS_2026-08-18.md",
    )

    for run_source in run_sources:
        copy_tree(
            run_source,
            f"{saved_root_name}/cleanroom_run_evidence/{run_source.name}",
        )
    for source in operational_sources:
        copy_file(source, f"{saved_root_name}/operational_json/{source.name}")
    for source in manual_sources:
        relative = source.relative_to(manual_root)
        copy_file(source, (Path(saved_root_name) / "manual_saved_position_images" / relative).as_posix())

    for folder in RETIRED_SUB_FOLDERS:
        active_source = workspace / folder
        archived_source = workspace / "Migration/move back/retired_user_subs" / folder
        retired_source = active_source if active_source.is_dir() else archived_source
        if retired_source.is_dir():
            copy_tree(retired_source, f"retired_user_subs/{folder}")

    records.sort(key=lambda item: str(item["PackagePath"]).lower())
    manifest_path = output / "SOURCE_COPY_MANIFEST.csv"
    with manifest_path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=tuple(records[0]))
        writer.writeheader()
        writer.writerows(records)

    pip_result = subprocess.run(
        [sys.executable, "-m", "pip", "freeze"],
        text=True,
        capture_output=True,
        check=True,
    )
    (output / "PYTHON_RUNTIME.txt").write_text(
        "Active move-back snapshot Python runtime\n"
        "========================================\n\n"
        f"Snapshot date: {snapshot_date_text}\n"
        f"Interpreter: {sys.version.splitlines()[0]}\n"
        f"Live interpreter path: {sys.executable}\n\n"
        "Installed packages (`pip freeze`):\n"
        f"{pip_result.stdout.strip()}\n\n"
        "The virtual environment is not copied because it is path-bound. Recreate it, install\n"
        "deployed_snapshot/python_env/requirements.txt plus the archived testmaster-pyexec\n"
        "version, and run patch_tmpython_stdout.py before using TMPython.\n",
        encoding="utf-8",
    )

    run_directories = len(run_sources)
    run_files = sum(1 for source in run_sources for path in source.rglob("*") if path.is_file())
    run_ids = [source.name for source in run_sources]
    primary_run_id = run_ids[-1]
    manual_position_records = []
    for metadata_path in (path for path in manual_sources if path.name == "metadata.json"):
        metadata = json.loads(metadata_path.read_text(encoding="utf-8-sig"))
        manual_position_records.append(
            {
                "label": metadata.get("position_label") or metadata.get("save_label"),
                "saved_at_utc": metadata.get("saved_at_utc"),
                "relative_folder": metadata_path.parent.relative_to(manual_root).as_posix(),
                "machine_positions_um": metadata.get("machine_positions_um"),
                "camera_settings": metadata.get("camera_settings"),
            }
        )
    completion_path = log_root / "cleanroom_complete_run.json"
    completion = json.loads(completion_path.read_text(encoding="utf-8-sig")) if completion_path.is_file() else {}
    working_run_record = {
        "record_type": "move_back_working_run_label",
        "snapshot_date": snapshot_date_text,
        "label": run_label,
        "operator_assessment": "very successful",
        "primary_run_id": primary_run_id,
        "included_run_ids": run_ids,
        "completed": bool(completion.get("ok")) and completion.get("run_id") == primary_run_id,
        "completion_record": completion,
        "manual_saved_positions": manual_position_records,
        "complaints_file": "MIGRATION_V18_COMPLAINTS_2026-08-18.md",
    }
    (output / "WORKING_RUN.json").write_text(
        json.dumps(working_run_record, indent=2) + "\n",
        encoding="utf-8",
    )

    manual_xseq_count = len(list((workspace / "SUB_cleanroom_manual").glob("*.xseq")))
    workflow_xseq_count = len(list((workspace / "SUB_cleanroom_vision_workflow").glob("*.xseq")))
    package_readme = f"""# Move-back package - {run_label} - {snapshot_date_text}

This is a verified point-in-time recovery snapshot of today's active cleanroom
deployment, saved positions, and saved-run evidence. The operator identified
the completed run as **{run_label}** after a very successful machine run. The
immutable source run ID remains `{primary_run_id}` for replay compatibility.

The snapshot records the active Migration V18 state as it existed today. The
included complaints are known follow-up issues and are not marked as fixed.

## Contents

- `deployed_snapshot/` contains {manual_xseq_count} manual XSEQs (including replay), {workflow_xseq_count} workflow
  XSEQs, the active cleanroom runtime/data, tools, images, and panel settings.
- `{saved_root_name}/` preserves {run_directories} run-evidence directory
  ({run_files} files), today's operational JSON, and {len(manual_position_records)}
  manual saved position with its image and machine/settings metadata.
- `WORKING_RUN.json` maps the operator label to the immutable run ID and lists
  the included manual position records.
- `MIGRATION_V18_COMPLAINTS_2026-08-18.md` records today's complaints.
- `machine_context/` and `machine_dependencies/` preserve the associated native
  configuration and axis-wait dependency as context. Restore them only when
  intentionally in scope.
- `SOURCE_COPY_MANIFEST.csv` maps every copied file to its source and hash.
- `SHA256SUMS.csv` hashes every package file except itself.
- `VALIDATION.md` records the software checks. No hardware movement was issued.

## Restore guidance

Stop TestMaster/YASE first. Restore the two cleanroom SUB folders as complete
directories, then restore the selected deployed snapshot files to matching
relative paths. Do not restore saved run JSON into live operational memory
during an ordinary code rollback. Recreate the path-bound Python environment
as described in `PYTHON_RUNTIME.txt` and run preflight before commissioning.

## Deliberate exclusions

The path-bound `.venv`, locks, caches, TMPython text logs, historical Migration
trees, and the multi-gigabyte `cleanroom_autofocus_evidence` image corpus are
excluded. Historical run evidence and manual saves from dates other than
{snapshot_date_text} are also excluded from this date-scoped package.
"""
    (output / "README.md").write_text(package_readme, encoding="utf-8")

    python_count = 0
    json_count = 0
    xseq_count = 0
    for path in sorted(output.rglob("*")):
        if not path.is_file():
            continue
        suffix = path.suffix.lower()
        if suffix == ".py":
            with tokenize.open(path) as stream:
                compile(stream.read(), str(path), "exec")
            python_count += 1
        elif suffix == ".json":
            json.loads(path.read_text(encoding="utf-8-sig"))
            json_count += 1
        elif suffix == ".xseq":
            ET.parse(path)
            xseq_count += 1

    for record in records:
        package_path = output / str(record["PackagePath"])
        source_path = Path(str(record["SourcePath"]))
        if sha256_file(package_path) != record["SHA256"]:
            raise RuntimeError(f"source/copy changed during snapshot validation: {package_path}")
        # Operational evidence can legitimately be rewritten while this
        # read-only snapshot is being assembled. copy_file already proved an
        # exact source match immediately after every copy; final sealing only
        # re-reads nonvolatile deployment/configuration sources.
        if not str(record["PackagePath"]).startswith(f"{saved_root_name}/"):
            if sha256_file(source_path) != record["SourceSHA256"]:
                raise RuntimeError(f"nonvolatile source changed during snapshot validation: {source_path}")

    validation = f"""# Move-back snapshot validation

Validation date: {snapshot_date_text} (Europe/Paris local time)

- {len(records)} copied files matched their live sources by size and SHA-256.
- Parsed {xseq_count} XSEQ files and {json_count} JSON files.
- Compiled {python_count} Python source files in memory without writing bytecode.
- Preserved {run_directories} run-evidence directories containing {run_files} files.
- Preserved {len(manual_position_records)} manual saved position records from today.
- Excluded `.venv`, lock/cache files, historical Migration trees, and the large
  autofocus image corpus.
- The active preflight and canonical Migration V18 validator are run separately
  after this staged package is sealed.

No stage, camera, illumination, or other hardware command was issued.
"""
    (output / "VALIDATION.md").write_text(validation, encoding="utf-8")

    checksum_rows: list[dict[str, object]] = []
    for path in sorted(output.rglob("*"), key=lambda item: item.as_posix().lower()):
        if path.is_file() and path.name != "SHA256SUMS.csv":
            checksum_rows.append(
                {
                    "Path": path.relative_to(output).as_posix(),
                    "Bytes": path.stat().st_size,
                    "SHA256": sha256_file(path),
                }
            )
    checksums_path = output / "SHA256SUMS.csv"
    with checksums_path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=("Path", "Bytes", "SHA256"))
        writer.writeheader()
        writer.writerows(checksum_rows)
    for row in checksum_rows:
        path = output / str(row["Path"])
        if path.stat().st_size != row["Bytes"] or sha256_file(path) != row["SHA256"]:
            raise RuntimeError(f"final checksum verification failed: {path}")

    print(
        json.dumps(
            {
                "output": str(output),
                "source_copy_count": len(records),
                "package_file_count": sum(1 for path in output.rglob("*") if path.is_file()),
                "label": run_label,
                "primary_run_id": primary_run_id,
                "run_directories": run_directories,
                "run_files": run_files,
                "manual_saved_positions": len(manual_position_records),
                "xseq_files_parsed": xseq_count,
                "json_files_parsed": json_count,
                "python_files_compiled": python_count,
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
