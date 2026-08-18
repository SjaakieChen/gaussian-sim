"""Open the real cleanroom review UI on hash-verified saved-run images.

All paths are derived from this file.  The launcher has no separate dashboard:
saved-run selection and vision-testing controls live inside the production
review UI's normal right-hand rail.  Nothing here talks to TestMaster or moves
hardware.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
from typing import Any, Sequence


CLEANROOM = Path(__file__).resolve().parents[1]
_parent = CLEANROOM.parent
WORKSPACE = (
    _parent.parent
    if CLEANROOM.name.startswith("migration_v") and _parent.name == "migrations"
    else _parent
)
TOOLS_DIR = CLEANROOM / "tools"
PYTHON_ENV = CLEANROOM / "python_env"
ACTIVE_EVIDENCE_ROOT = PYTHON_ENV / "log" / "cleanroom_run_evidence"
MOVE_BACK_ROOT = WORKSPACE / "migrations" / "move back"
VISION_LAB = PYTHON_ENV / "vision_recognition_lab.py"
SESSION_ROOT = PYTHON_ENV / "log" / "offline_vision_sessions"

sys.path.insert(0, str(TOOLS_DIR))
sys.path.insert(0, str(PYTHON_ENV))

from cleanroom_role_setter import (  # noqa: E402
    discover_evidence_runs,
    read_json_object,
    resolve_latest_capture_source,
)
import demo_cleanroom_review_ui as review_demo  # noqa: E402


JsonDict = dict[str, Any]


def _unique_existing_directories(paths: Sequence[Path]) -> list[Path]:
    result: list[Path] = []
    seen: set[str] = set()
    for raw_path in paths:
        path = raw_path.expanduser().resolve()
        key = str(path).casefold()
        if key in seen or not path.is_dir():
            continue
        seen.add(key)
        result.append(path)
    return result


def default_evidence_roots() -> list[Path]:
    archived = (
        sorted(
            MOVE_BACK_ROOT.glob("saved_runs_*/cleanroom_run_evidence"),
            key=lambda path: path.parent.name,
            reverse=True,
        )
        if MOVE_BACK_ROOT.is_dir()
        else []
    )
    return _unique_existing_directories([ACTIVE_EVIDENCE_ROOT, *archived])


def discover_saved_runs(evidence_roots: Sequence[Path]) -> list[JsonDict]:
    """Discover current runs plus older accepted images for vision-only tests."""

    runs: list[JsonDict] = []
    seen: set[str] = set()
    for evidence_root in _unique_existing_directories(evidence_roots):
        current_run_roots: set[str] = set()
        for run in discover_evidence_runs(evidence_root):
            run_root = Path(run["run_root"]).resolve()
            key = str(run_root).casefold()
            current_run_roots.add(key)
            if key in seen:
                continue
            seen.add(key)
            runs.append({**run, "evidence_root": evidence_root, "current_compatible": True})
        for run_root in evidence_root.iterdir():
            key = str(run_root.resolve()).casefold()
            if not run_root.is_dir() or key in current_run_roots or key in seen:
                continue
            archived = _discover_vision_only_run(evidence_root, run_root)
            if archived is None:
                continue
            seen.add(key)
            runs.append(archived)
    return sorted(
        runs,
        key=lambda run: (
            str(run.get("updated_at_utc") or ""),
            str(run.get("run_id") or ""),
        ),
        reverse=True,
    )


def _discover_vision_only_run(evidence_root: Path, run_root: Path) -> JsonDict | None:
    manifest_path = run_root / "manifest.json"
    if not manifest_path.is_file():
        return None
    try:
        manifest = read_json_object(manifest_path)
        run_id = str(manifest.get("run_id") or "")
        latest = manifest.get("latest_by_capture")
        if (
            str(manifest.get("record_type") or "") != "cleanroom_run_evidence_manifest"
            or not run_id
            or run_id != run_root.name
            or not isinstance(latest, dict)
        ):
            return None
        run = {
            "run_id": run_id,
            "run_root": run_root,
            "manifest": manifest,
            "evidence_root": evidence_root,
        }
        capture_ids = [
            capture_id
            for capture_id in sorted(map(str, latest))
            if _resolve_archived_capture(run, capture_id, verify_hash=False) is not None
        ]
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return None
    if not capture_ids:
        return None
    return {
        **run,
        "run_root": run_root.resolve(),
        "manifest_path": manifest_path.resolve(),
        "evidence_root": evidence_root.resolve(),
        "updated_at_utc": str(manifest.get("updated_at_utc") or ""),
        "capture_ids": capture_ids,
        "capture_count": len(capture_ids),
        "current_compatible": False,
    }


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _resolve_archived_capture(
    run: JsonDict,
    capture_id: str,
    *,
    verify_hash: bool,
) -> JsonDict | None:
    manifest = run.get("manifest")
    latest = manifest.get("latest_by_capture") if isinstance(manifest, dict) else None
    entry = latest.get(capture_id) if isinstance(latest, dict) else None
    if not isinstance(entry, dict):
        return None
    run_id = str(run.get("run_id") or "")
    if str(entry.get("run_id") or "") != run_id or str(entry.get("capture_id") or "") != capture_id:
        return None
    try:
        revision = int(entry.get("revision") or 0)
    except (TypeError, ValueError):
        return None
    if revision <= 0:
        return None
    record_root = Path(run["run_root"]) / "captures" / capture_id / f"revision_{revision:03d}"
    image_path = record_root / "raw_image.bmp"
    review_path = record_root / "review.json"
    if not image_path.is_file() or not review_path.is_file():
        return None
    try:
        review = read_json_object(review_path)
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return None
    if (
        str(review.get("record_type") or "") != "cleanroom_accepted_capture_evidence"
        or str(review.get("run_id") or "") != run_id
        or str(review.get("capture_id") or "") != capture_id
        or int(review.get("revision") or 0) != revision
    ):
        return None
    expected_hash = str(review.get("saved_raw_image_sha256") or "").lower()
    if len(expected_hash) != 64 or any(character not in "0123456789abcdef" for character in expected_hash):
        return None
    if verify_hash and _sha256_file(image_path) != expected_hash:
        raise ValueError(f"raw-image SHA-256 mismatch for archived {run_id} capture {capture_id}")
    return {
        "run_id": run_id,
        "capture_id": capture_id,
        "revision": revision,
        "recorded_at_utc": str(review.get("recorded_at_utc") or entry.get("recorded_at_utc") or ""),
        "image_path": image_path.resolve(),
        "review_path": review_path.resolve(),
        "raw_image_sha256": expected_hash,
    }


def display_path(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(WORKSPACE.resolve()))
    except ValueError:
        return str(path.resolve())


def run_label(run: JsonDict) -> str:
    compatibility = "current" if run.get("current_compatible") else "vision-only archive"
    return (
        f"{run['run_id']} | {run.get('updated_at_utc') or 'time unavailable'} | "
        f"{int(run['capture_count'])} captures | {compatibility} | "
        f"{display_path(Path(run['evidence_root']))}"
    )


def selected_source(run: JsonDict, capture_id: str) -> JsonDict:
    source = (
        resolve_latest_capture_source(run, capture_id, verify_hash=True)
        if run.get("current_compatible")
        else _resolve_archived_capture(run, capture_id, verify_hash=True)
    )
    if source is None:
        raise ValueError(f"Saved run {run['run_id']} capture {capture_id} is incomplete or invalid.")
    return {**source, "evidence_root": Path(run["evidence_root"]).resolve()}


def compact_run_label(run: JsonDict) -> str:
    updated = str(run.get("updated_at_utc") or "time unavailable").replace("T", " ").replace("Z", "")
    compatibility = "current" if run.get("current_compatible") else "vision-only"
    return (
        f"{updated[:16]} | {compatibility} | {int(run['capture_count'])} images | "
        f"{str(run['run_id'])[-8:]}"
    )


def demo_source(run: JsonDict, capture_id: str) -> JsonDict:
    source = selected_source(run, capture_id)
    current = bool(run.get("current_compatible"))
    return {
        **source,
        "source_kind": "run_evidence" if current else "run_evidence_archive",
        "source_label": (
            f"real run {source['run_id']} revision {int(source['revision']):03d}"
            if current
            else (
                f"VISION-ONLY ARCHIVE {source['run_id']} revision {int(source['revision']):03d}; "
                "current production movement/load semantics are disabled"
            )
        ),
        "placeholder": False,
    }


def integrated_demo_catalog(runs: Sequence[JsonDict]) -> dict[str, JsonDict]:
    catalog: dict[str, JsonDict] = {}
    supported = set(review_demo.CAPTURE_ORDER)
    for run in runs:
        sources = {
            capture_id: demo_source(run, capture_id)
            for capture_id in run["capture_ids"]
            if capture_id in supported
        }
        capture_ids = [capture_id for capture_id in review_demo.CAPTURE_ORDER if capture_id in sources]
        if not capture_ids:
            continue
        loaded_request = (
            review_demo.demo_loaded_run_request(
                sources,
                data_path=review_demo.DATA_PATH,
                start_capture_id=capture_ids[0],
            )
            if run.get("current_compatible")
            else None
        )
        catalog[str(run["run_id"])] = {
            "run_id": str(run["run_id"]),
            "label": compact_run_label(run),
            "current_compatible": bool(run.get("current_compatible")),
            "capture_ids": capture_ids,
            "capture_sources": {
                capture_id: review_demo.json_source(source)
                for capture_id, source in sources.items()
            },
            "loaded_run_request": loaded_request,
        }
    return catalog


def _session_paths(run_id: str, capture_id: str) -> tuple[Path, Path]:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    stem = f"{stamp}_{run_id}_{capture_id}"
    return SESSION_ROOT / f"{stem}_rois.json", SESSION_ROOT / f"{stem}_review.json"


def integrated_review_request(
    runs: Sequence[JsonDict],
    *,
    preferred_run_id: str | None = None,
    preferred_capture_id: str | None = None,
) -> tuple[JsonDict, Path]:
    catalog = integrated_demo_catalog(runs)
    if not catalog:
        raise ValueError("No saved-run images can be opened in the cleanroom review UI.")
    run_id = preferred_run_id if preferred_run_id in catalog else next(iter(catalog))
    run = catalog[run_id]
    capture_ids = list(run["capture_ids"])
    capture_id = preferred_capture_id if preferred_capture_id in capture_ids else capture_ids[0]
    sources = {
        capture_key: dict(source)
        for capture_key, source in run["capture_sources"].items()
    }
    request = review_demo.demo_review_request(
        sources,
        start_capture_id=capture_id,
        extra={
            "demo_runs": catalog,
            "selected_demo_run_id": run_id,
            "demo_loaded_run_request": run.get("loaded_run_request"),
            "vision_lab_path": str(VISION_LAB.resolve()),
            "offline_session_dir": str(SESSION_ROOT.resolve()),
        },
    )
    _roi_path, result_path = _session_paths(run_id, capture_id)
    return request, result_path


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Open the real cleanroom review UI on local saved-run images."
    )
    parser.add_argument(
        "--evidence-root",
        type=Path,
        action="append",
        help="Use this cleanroom_run_evidence root (repeatable); otherwise discover working and move-back roots.",
    )
    parser.add_argument("--run-id", help="Initially select this saved run.")
    parser.add_argument("--capture-id", help="Initially select this accepted capture.")
    parser.add_argument("--list", action="store_true", help="List saved runs without opening the UI.")
    parser.add_argument("--limit", type=int, default=0, help="Limit --list output; zero means all runs.")
    parser.add_argument(
        "--check",
        action="store_true",
        help="Build and validate the integrated UI request without opening a window.",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    roots = (
        _unique_existing_directories(args.evidence_root)
        if args.evidence_root
        else default_evidence_roots()
    )
    runs = discover_saved_runs(roots)
    if args.list:
        print("Evidence roots:")
        for root in roots:
            print(f"  {root}")
        selected_runs = runs[: args.limit] if args.limit > 0 else runs
        print(f"Discovered saved runs: {len(runs)}")
        for run in selected_runs:
            print(f"  {run_label(run)}")
            print(f"    captures: {', '.join(map(str, run['capture_ids']))}")
        return 0
    try:
        request, result_path = integrated_review_request(
            runs,
            preferred_run_id=args.run_id,
            preferred_capture_id=args.capture_id,
        )
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
        raise SystemExit(str(exc)) from exc
    if args.check:
        source = request["demo_capture_sources"][request["capture_id"]]
        selected_run = request["demo_runs"][request["selected_demo_run_id"]]
        print(
            json.dumps(
                {
                    "working_folder": str(CLEANROOM.resolve()),
                    "python": sys.executable,
                    "saved_run_count": len(request["demo_runs"]),
                    "run_id": request["selected_demo_run_id"],
                    "current_compatible": bool(selected_run["current_compatible"]),
                    "capture_id": request["capture_id"],
                    "raw_image": source["image_path"],
                    "raw_image_sha256": source["raw_image_sha256"],
                    "review_ui": str(review_demo.REVIEW_UI.resolve()),
                    "result_output": str(result_path.resolve()),
                },
                indent=2,
            )
        )
        return 0
    review_demo.run_review_request(request, result_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
