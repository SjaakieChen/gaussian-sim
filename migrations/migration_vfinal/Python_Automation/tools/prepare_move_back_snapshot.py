"""Build and verify a current move-back package without touching the live archive."""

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
from typing import Any, Callable
import xml.etree.ElementTree as ET


JsonDict = dict[str, Any]
EXCLUDED_TREE_NAMES = {
    ".venv",
    "__pycache__",
    ".pytest_cache",
    "vision_benchmark_output",
}
DEFAULT_MIGRATION_ID = "V23"
DEFAULT_COMPLAINTS_FILE = "MIGRATION_V23_COMPLAINTS_2026-09-07.md"
GLOBAL_MACHINE_CONTEXT_FILES = (
    "Hardware.ini",
    "Systemvar.ini",
    "MasterMain.ini",
    "IOPointDB.txt",
    "Sequencer.ini",
    "TMPython.ini",
    "prototypes.xml",
)
MACHINE_CONTEXT_FILES = (
    "IOPointDB.txt",
    "Positioning_ManualPositionAdjustmentMain.vi",
    "Process.ini",
    "Processvar.ini",
    "prototypes.xml",
    "Sequencer.ini",
)
ROOT_DEPLOYMENT_FILES = (
    "MAIN_PROCESS.xseq",
    "measurement_plan.json",
    "OPEN_CLEANROOM_DEMOS.cmd",
    *MACHINE_CONTEXT_FILES,
)
ACTIVE_XSEQ_ROOTS = (
    "SUB_cleanroom_manual",
    "SUB_cleanroom_vision_workflow",
    "SUB_Initializing",
    "SUB_Positioning",
    "SUB_Process",
)
EMULATOR_DESIGN_FILES = (
    "MACHINE_EMULATOR_DESIGN.md",
    "EMULATOR_CALIBRATION_CAPTURE_GUIDE.md",
    "EMULATOR_CONTEXT_IMPORT_CHECKLIST.md",
)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_json(path: Path) -> JsonDict:
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError(f"expected a JSON object: {path}")
    return value


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--workspace", type=Path, default=Path(__file__).resolve().parents[1]
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--primary-run-id", default="")
    parser.add_argument(
        "--selected-evidence-run-id",
        action="append",
        default=[],
        help="Copy this run as selected evidence even when the run is incomplete.",
    )
    parser.add_argument("--snapshot-date", type=date.fromisoformat, required=True)
    parser.add_argument("--complaints-file", type=Path, required=True)
    parser.add_argument("--label", required=True)
    parser.add_argument("--migration-id", default=DEFAULT_MIGRATION_ID)
    return parser.parse_args()


def visible_source_files(
    root: Path, *, include: Callable[[Path], bool] | None = None
) -> list[Path]:
    root = root.resolve()
    if not root.is_dir():
        raise FileNotFoundError(root)
    result: list[Path] = []
    for path in root.rglob("*"):
        relative = path.relative_to(root)
        if any(part in EXCLUDED_TREE_NAMES for part in relative.parts):
            continue
        if path.is_symlink():
            raise ValueError(f"move-back sources must not contain links: {path}")
        if path.is_file() and (include is None or include(path)):
            result.append(path)
    return sorted(result, key=lambda value: value.as_posix().lower())


def run_repository_checks(workspace: Path, migration_id: str) -> JsonDict:
    python = sys.executable
    migration_slug = migration_id.lower()
    commands = {
        "migration_validator": [
            python,
            "-B",
            str(
                workspace
                / f"Migration/migration_{migration_slug}/tools/validate_migration_{migration_slug}.py"
            ),
        ],
        "active_validator": [
            python,
            "-B",
            str(workspace / "tools/validate_active_cleanroom_changes.py"),
        ],
    }
    results: JsonDict = {}
    for name, command in commands.items():
        completed = subprocess.run(
            command,
            cwd=workspace,
            text=True,
            capture_output=True,
        )
        results[name] = {
            "status": "passed" if completed.returncode == 0 else "failed",
            "exit_code": completed.returncode,
            "output": (completed.stdout + completed.stderr).strip(),
        }
    return results


def validate_run_sources(
    workspace: Path, run_id: str
) -> tuple[Path, JsonDict, JsonDict, JsonDict]:
    log_root = workspace / "python_env/log"
    run_root, manifest, final_placement = validate_completed_run_root(workspace, run_id)
    completion = read_json(log_root / "cleanroom_complete_run.json")
    if str(completion.get("run_id") or "") != run_id or completion.get("ok") is not True:
        raise ValueError("selected run is not the current completed run")
    if completion.get("final_placement_evidence_saved") is not True:
        raise ValueError("selected run has no confirmed final-placement evidence")
    return run_root, manifest, completion, final_placement


def validate_completed_run_root(
    workspace: Path, run_id: str
) -> tuple[Path, JsonDict, JsonDict]:
    run_root = workspace / "python_env/log/cleanroom_run_evidence" / run_id
    manifest = read_json(run_root / "manifest.json")
    final_placement = read_json(run_root / "final_placement/final_placement.json")
    if str(manifest.get("run_id") or "") != run_id:
        raise ValueError("selected run manifest has the wrong run_id")
    if str(final_placement.get("run_id") or "") != run_id:
        raise ValueError("final-placement evidence has the wrong run_id")
    if not str(manifest.get("completed_at_utc") or ""):
        raise ValueError("selected run manifest has no completion timestamp")
    if not str(final_placement.get("completed_at_utc") or ""):
        raise ValueError("selected run final placement has no completion timestamp")
    captures = manifest.get("captures")
    if not isinstance(captures, list) or len(captures) != 30:
        raise ValueError("selected completed run must contain exactly 30 capture entries")
    procedures = manifest.get("procedures")
    if not isinstance(procedures, list) or not procedures:
        raise ValueError("selected completed run has no attached procedure evidence")
    return run_root, manifest, final_placement


def validate_selected_evidence_run(workspace: Path, run_id: str) -> tuple[Path, JsonDict]:
    run_root = workspace / "python_env/log/cleanroom_run_evidence" / run_id
    manifest = read_json(run_root / "manifest.json")
    if str(manifest.get("run_id") or "") != run_id:
        raise ValueError("selected evidence manifest has the wrong run_id")
    files = visible_source_files(run_root)
    if not files:
        raise ValueError(f"selected evidence run is empty: {run_id}")
    procedures = manifest.get("procedures")
    if not isinstance(procedures, list) or not procedures:
        raise ValueError(f"selected evidence run has no attached procedures: {run_id}")
    return run_root, manifest


def validate_package_files(output: Path) -> tuple[int, int, int]:
    python_count = 0
    json_count = 0
    xseq_count = 0
    for path in sorted(output.rglob("*"), key=lambda value: value.as_posix().lower()):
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
    return python_count, json_count, xseq_count


def validate_checksum_manifest(output: Path) -> None:
    manifest = output / "SHA256SUMS.csv"
    with manifest.open("r", encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    if not rows:
        raise ValueError("move-back checksum manifest is empty")
    expected_paths = {str(row["RelativePath"]) for row in rows}
    actual_paths = {
        path.relative_to(output).as_posix()
        for path in output.rglob("*")
        if path.is_file() and path.name != "SHA256SUMS.csv"
    }
    if expected_paths != actual_paths:
        raise ValueError("move-back checksum manifest does not cover every package file")
    for row in rows:
        path = output / str(row["RelativePath"])
        if path.stat().st_size != int(str(row["Bytes"])):
            raise ValueError(f"move-back byte count changed: {path}")
        if sha256_file(path) != str(row["SHA256"]):
            raise ValueError(f"move-back SHA-256 changed: {path}")


def write_checksum_manifest(output: Path) -> int:
    rows: list[JsonDict] = []
    for path in sorted(output.rglob("*"), key=lambda value: value.as_posix().lower()):
        if path.is_file() and path.name != "SHA256SUMS.csv":
            rows.append(
                {
                    "RelativePath": path.relative_to(output).as_posix(),
                    "Bytes": path.stat().st_size,
                    "SHA256": sha256_file(path),
                }
            )
    with (output / "SHA256SUMS.csv").open(
        "w", encoding="utf-8", newline=""
    ) as stream:
        writer = csv.DictWriter(
            stream, fieldnames=("RelativePath", "Bytes", "SHA256")
        )
        writer.writeheader()
        writer.writerows(rows)
    validate_checksum_manifest(output)
    return len(rows)


def main() -> int:
    args = parse_args()
    workspace = args.workspace.resolve()
    migration_root = (workspace / "Migration").resolve()
    output = args.output.resolve()
    run_id = str(args.primary_run_id).strip()
    selected_run_ids = tuple(
        dict.fromkeys(str(value).strip() for value in args.selected_evidence_run_id if str(value).strip())
    )
    migration_id = str(args.migration_id).strip().upper()
    label = str(args.label).strip()
    snapshot_date: date = args.snapshot_date
    snapshot_date_text = snapshot_date.isoformat()
    complaints_source = (
        args.complaints_file
        if args.complaints_file.is_absolute()
        else workspace / args.complaints_file
    ).resolve()
    if not label:
        raise ValueError("label must not be empty")
    if migration_id != DEFAULT_MIGRATION_ID:
        raise ValueError(f"this helper currently archives {DEFAULT_MIGRATION_ID}")
    if not run_id and not selected_run_ids:
        raise ValueError("select a completed primary run or at least one evidence run")
    if output.exists():
        raise RuntimeError(f"output already exists: {output}")
    if output.parent != migration_root:
        raise RuntimeError(f"output must be a direct child of {migration_root}")
    if complaints_source.parent != workspace or not complaints_source.is_file():
        raise ValueError("complaints file must be an existing workspace-root file")
    if complaints_source.name != DEFAULT_COMPLAINTS_FILE:
        raise ValueError(f"this move-back package requires {DEFAULT_COMPLAINTS_FILE}")

    run_manifest: JsonDict = {}
    completion: JsonDict = {}
    final_placement: JsonDict = {}
    if run_id:
        _run_root, run_manifest, completion, final_placement = validate_run_sources(
            workspace, run_id
        )
    run_date_prefix = snapshot_date.strftime("%Y%m%d") + "T"
    completed_runs: list[tuple[Path, JsonDict, JsonDict]] = []
    evidence_root = workspace / "python_env/log/cleanroom_run_evidence"
    for candidate in sorted(
        evidence_root.glob(f"{run_date_prefix}*"), key=lambda value: value.name
    ):
        if not candidate.is_dir():
            continue
        try:
            completed_runs.append(validate_completed_run_root(workspace, candidate.name))
        except (FileNotFoundError, ValueError, json.JSONDecodeError):
            continue
    if run_id and run_id not in {value[0].name for value in completed_runs}:
        raise ValueError("today's completed-run set does not contain the primary run")
    selected_runs = [
        validate_selected_evidence_run(workspace, selected_id)
        for selected_id in selected_run_ids
    ]
    repository_checks = run_repository_checks(workspace, migration_id)
    output.mkdir(parents=False)
    records: list[JsonDict] = []

    def copy_file(source: Path, relative: Path | str) -> None:
        source = source.resolve()
        if not source.is_file() or source.is_symlink():
            raise FileNotFoundError(source)
        destination = output / Path(relative)
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
        source_hash = sha256_file(source)
        destination_hash = sha256_file(destination)
        if source_hash != destination_hash or source.stat().st_size != destination.stat().st_size:
            raise RuntimeError(f"copy differs from source: {source} -> {destination}")
        records.append(
            {
                "PackagePath": destination.relative_to(output).as_posix(),
                "SourcePath": str(source),
                "Bytes": destination.stat().st_size,
                "SHA256": destination_hash,
                "SourceLastWriteTime": datetime.fromtimestamp(
                    source.stat().st_mtime
                ).astimezone().isoformat(timespec="seconds"),
            }
        )

    def copy_tree(
        source_root: Path,
        relative_root: Path | str,
        *,
        include: Callable[[Path], bool] | None = None,
    ) -> None:
        source_root = source_root.resolve()
        for source in visible_source_files(source_root, include=include):
            copy_file(source, Path(relative_root) / source.relative_to(source_root))

    deployed = Path("deployed_snapshot")
    copy_tree(
        workspace / "data/standard_images/newhead",
        deployed / "data/standard_images/newhead",
    )
    copy_tree(workspace / "PanelSettings", deployed / "PanelSettings")
    for source in sorted(
        (workspace / "python_env").iterdir(), key=lambda value: value.name.lower()
    ):
        if source.is_file() and source.suffix.lower() in {".py", ".json", ".md", ".txt"}:
            copy_file(source, deployed / "python_env" / source.name)
    copy_tree(workspace / "programs", deployed / "programs")
    copy_tree(workspace / "reference_data", deployed / "reference_data")
    for source_root_name in ACTIVE_XSEQ_ROOTS:
        copy_tree(
            workspace / source_root_name,
            deployed / source_root_name,
            include=lambda path: path.suffix.lower() == ".xseq",
        )
    copy_tree(workspace / "tools", deployed / "tools")
    for name in ROOT_DEPLOYMENT_FILES:
        copy_file(workspace / name, deployed / name)

    restricted_root = Path("restricted_machine_context")
    global_config_root = Path(r"D:\TestMasterData\config")
    for name in GLOBAL_MACHINE_CONTEXT_FILES:
        copy_file(
            global_config_root / name,
            restricted_root / "global_config" / name,
        )
    for name in MACHINE_CONTEXT_FILES:
        copy_file(
            workspace / name,
            restricted_root / "process_config" / name,
        )
    for name in EMULATOR_DESIGN_FILES:
        copy_file(
            workspace / "docs" / name,
            Path("emulator_design_notes") / name,
        )

    saved_root = Path(f"saved_runs_{snapshot_date_text}_working_run")
    for completed_root, _completed_manifest, _completed_final in completed_runs:
        copy_tree(
            completed_root,
            saved_root / "cleanroom_run_evidence" / completed_root.name,
        )
    for selected_root, _selected_manifest in selected_runs:
        copy_tree(
            selected_root,
            saved_root / "selected_run_evidence" / selected_root.name,
        )
    log_root = workspace / "python_env/log"
    for source in sorted(
        log_root.glob("cleanroom_*.json"), key=lambda value: value.name.lower()
    ):
        if source.is_file():
            copy_file(source, saved_root / "operational_json" / source.name)
    copy_tree(
        log_root / "manual_saved_position_images",
        saved_root / "manual_saved_position_images",
    )
    copy_file(complaints_source, complaints_source.name)
    copy_file(workspace / "MOVE_BACK_PROCEDURE.md", "MOVE_BACK_PROCEDURE.md")

    records.sort(key=lambda value: str(value["PackagePath"]).lower())
    with (output / "SOURCE_COPY_MANIFEST.csv").open(
        "w", encoding="utf-8", newline=""
    ) as stream:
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
        f"{migration_id} move-back snapshot Python runtime\n"
        "========================================\n\n"
        f"Snapshot date: {snapshot_date_text}\n"
        f"Interpreter: {sys.version.splitlines()[0]}\n"
        f"Live interpreter path: {sys.executable}\n\n"
        "Installed packages (`pip freeze`):\n"
        f"{pip_result.stdout.strip()}\n\n"
        "The path-bound .venv is intentionally excluded. Recreate it from "
        "deployed_snapshot/python_env/requirements.txt.\n",
        encoding="utf-8",
    )

    primary_procedure_statuses = [
        str(value.get("status") or "")
        for value in run_manifest.get("procedures", [])
        if isinstance(value, dict)
    ]
    completed_run_records = [
        {
            "run_id": completed_root.name,
            "completed_at_utc": completed_manifest.get("completed_at_utc"),
            "capture_count": len(completed_manifest["captures"]),
            "procedure_count": len(completed_manifest["procedures"]),
            "final_placement_completed_at_utc": completed_final.get("completed_at_utc"),
        }
        for completed_root, completed_manifest, completed_final in completed_runs
    ]
    selected_run_records = [
        {
            "run_id": selected_root.name,
            "completed_at_utc": selected_manifest.get("completed_at_utc"),
            "capture_count": len(selected_manifest.get("captures") or []),
            "procedure_count": len(selected_manifest.get("procedures") or []),
            "procedure_statuses": [
                str(value.get("status") or "")
                for value in selected_manifest.get("procedures") or []
                if isinstance(value, dict)
            ],
            "archive_role": "selected commissioning evidence; not ordinary runtime restore state",
        }
        for selected_root, selected_manifest in selected_runs
    ]
    (output / "WORKING_RUN.json").write_text(
        json.dumps(
            {
                "record_type": "move_back_working_run_label",
                "migration": migration_id,
                "snapshot_date": snapshot_date_text,
                "label": label,
                "primary_run_id": run_id or None,
                "completed_runs_on_snapshot_date": completed_run_records,
                "selected_evidence_runs": selected_run_records,
                "capture_count": len(run_manifest.get("captures") or []),
                "procedure_count": len(run_manifest.get("procedures") or []),
                "procedure_statuses": primary_procedure_statuses,
                "completion_record": completion or None,
                "final_placement_record": final_placement or None,
                "complaints_file": complaints_source.name,
                "repository_checks": repository_checks,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    (output / "RESTRICTED_MACHINE_CONTEXT.md").write_text(
        f"""# Restricted machine-context snapshot

Captured for the offline-emulator design on {snapshot_date_text}.

- Machine identity: not independently confirmed during this file-only capture;
  retain the source-file provenance and require operator confirmation.
- Fiducial/home state: not sampled by the snapshot operation.
- Application state: TestMaster remained open, but the active optical optimizer
  was terminal and its committed pre-position restore had passed fresh readback
  verification before packaging began.
- Configuration mutability: the application was not shut down, so the source
  files were copied and then re-hashed; any source change aborts this build.
- Security: this directory is restricted source evidence. In particular,
  `global_config/MasterMain.ini` contains a site-specific stored password. Do
  not distribute the raw directory or import credentials into a portable
  emulator profile.
- Runtime boundary: the raw INIs and vendor prototypes are importer evidence,
  not emulator runtime dependencies. The installed `testmaster-pyexec` package
  and `.venv` are not bundled; their version is recorded in
  `PYTHON_RUNTIME.txt`. `patch_tmpython_stdout.py` remains a real-machine
  migration/deployment tool, not an emulator dependency.

`SOURCE_COPY_MANIFEST.csv` records source path, length, source modification
time, and SHA-256 for every copied file. `SHA256SUMS.csv` seals the resulting
package.
""",
        encoding="utf-8",
    )

    (output / "README.md").write_text(
        f"""# Move-back package - Migration {migration_id} - {snapshot_date_text}

This is a hash-verified recovery snapshot of the active cleanroom deployment
({label}). It includes {len(completed_runs)} fully completed dated run(s) and
{len(selected_runs)} explicitly selected commissioning-evidence run(s).

## Contents

- `deployed_snapshot/` contains the active deployable Python, all active XSEQ,
  compiled compatibility programs, reference data, panel files, tools,
  launchers, and process configuration.
- `restricted_machine_context/` contains the global and process INI/I/O/
  prototype source evidence requested by the emulator import checklist. It is
  local restricted evidence and is not a portable emulator runtime profile.
- `emulator_design_notes/` contains the emulator design, calibration-capture
  guide, and machine-context import checklist.
- `{saved_root.as_posix()}/cleanroom_run_evidence/` contains all completed runs
  dated {snapshot_date_text}: {', '.join(value[0].name for value in completed_runs) or 'none'}.
  Each retains its 30 captures, final placement, and every attached
  optimizer/evaluation procedure, including complete, cancelled, and error
  evidence.
- `{saved_root.as_posix()}/selected_run_evidence/` contains the explicitly
  requested commissioning evidence: {', '.join(value[0].name for value in selected_runs)}.
  These runs may be incomplete and are evidence, not ordinary rollback state.
- `{saved_root.as_posix()}/operational_json/` is a literal snapshot of the live
  `cleanroom_*.json` files. These are recovery context and must not be restored
  into live runtime memory during an ordinary code rollback.
- `{saved_root.as_posix()}/manual_saved_position_images/` contains the complete
  manual-save library used by the active deployment and final-placement records.
- `{complaints_source.name}` is the {migration_id} operator complaint record,
  including the missing 4D history in the three-second popup.
- `RESTRICTED_MACHINE_CONTEXT.md` records the configuration security and import
  boundary.
- `MOVE_BACK_PROCEDURE.md` is the canonical build, replacement, validation, and
  restore runbook.
- `SOURCE_COPY_MANIFEST.csv` records source paths and source-copy hashes.
- `SHA256SUMS.csv` seals every other package file.

## Deliberate exclusions

Runs from other dates, unselected incomplete runs, standalone duplicate
procedure roots, the autofocus corpus, `.venv`, caches, locks, TMPython text
logs, scratch images, live SQLite state, and historical Migration trees are
excluded. Current overwrite-only operational JSON is retained separately as
recovery context.

## Restore boundary

Stop TestMaster/YASE before restoring. Restore deployment files deliberately to
matching relative paths. Do not copy archived operational JSON into live memory
unless runtime-state restoration is explicitly intended. No hardware command
was issued while creating this package. The requested controlled optimizer
stop and verified serial restoration occurred before packaging.
""",
        encoding="utf-8",
    )

    python_count, json_count, xseq_count = validate_package_files(output)
    for record in records:
        source = Path(str(record["SourcePath"]))
        if source.stat().st_size != int(record["Bytes"]):
            raise RuntimeError(f"source changed during move-back packaging: {source}")
        if sha256_file(source) != str(record["SHA256"]):
            raise RuntimeError(f"source changed during move-back packaging: {source}")

    (output / "VALIDATION.md").write_text(
        f"""# Move-back snapshot validation

Validation date: {snapshot_date_text} (Europe/Paris local date)

- Copied and source-hash-verified {len(records)} files.
- Compiled {python_count} Python files in memory.
- Parsed {json_count} JSON files and {xseq_count} XSEQ files.
- Confirmed all {len(completed_runs)} runs dated {snapshot_date_text} have 30
  captures, final-placement evidence, and attached procedures:
{chr(10).join(f'  - `{value[0].name}`: {len(value[1]["procedures"])} procedures' for value in completed_runs) or '  - none'}
- Selected and source-hash-verified {len(selected_runs)} additional evidence run(s):
{chr(10).join(f'  - `{value[0].name}`: {len(value[1].get("procedures") or [])} procedures, {len(value[1].get("captures") or [])} captures' for value in selected_runs)}
- Repository checks are evidence about the captured working tree and do not
  change snapshot integrity. Their exact outputs are below.
- The autofocus corpus, live SQLite state, scratch image, caches, and TMPython
  text logs are deliberately absent.

No stage, camera, illumination, or other hardware command was issued.

Repository-check output:

```text
{json.dumps(repository_checks, indent=2)}
```
""",
        encoding="utf-8",
    )
    checksum_count = write_checksum_manifest(output)

    print(
        json.dumps(
            {
                "output": str(output),
                "migration": migration_id,
                "primary_run_id": run_id or None,
                "source_copy_count": len(records),
                "checksum_count": checksum_count,
                "completed_run_count": len(completed_runs),
                "completed_run_ids": [value[0].name for value in completed_runs],
                "selected_evidence_run_ids": [value[0].name for value in selected_runs],
                "capture_count": sum(len(value[1]["captures"]) for value in completed_runs),
                "procedure_count": sum(len(value[1]["procedures"]) for value in completed_runs),
                "python_files_compiled": python_count,
                "json_files_parsed": json_count,
                "xseq_files_parsed": xseq_count,
                "repository_checks": {
                    name: value["status"] for name, value in repository_checks.items()
                },
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
