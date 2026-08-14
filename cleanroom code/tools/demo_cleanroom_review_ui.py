"""Open the production cleanroom review UI with portable offline sources.

The source order is deliberately fail-closed and migration-friendly:

1. newest hash-verified run evidence carrying the current root capture contract;
2. newest hash-verified manual save carrying the same contract;
3. the bundled canonical standard image;
4. an explicitly labelled placeholder mapped to a related bundled image.

This tool never queries TestMaster, grabs CAM_12, moves a stage, or writes
operational cleanroom memory. Placeholder images are UI practice only.
"""

from __future__ import annotations

import argparse
from copy import deepcopy
import json
import subprocess
import sys
from pathlib import Path
from typing import Any


CLEANROOM = Path(__file__).resolve().parents[1]
TOOLS_DIR = CLEANROOM / "tools"
PYTHON_ENV = CLEANROOM / "python_env"
DATA_PATH = PYTHON_ENV / "cleanroom_data.json"
IMAGE_DIR = CLEANROOM / "data" / "standard_images" / "newhead"
EVIDENCE_ROOT = PYTHON_ENV / "log" / "cleanroom_run_evidence"
MANUAL_ARCHIVE_ROOT = PYTHON_ENV / "log" / "manual_saved_position_images"
PLACEHOLDER_MANIFEST = TOOLS_DIR / "demo_capture_placeholders.json"
RESULT_PATH = TOOLS_DIR / "demo_review_result.json"
REVIEW_UI = PYTHON_ENV / "cleanroom_review_ui.py"
LOADED_RUN_UI = PYTHON_ENV / "cleanroom_loaded_run_ui.py"
IMAGE_SUFFIXES = (".PNG", ".png", ".BMP", ".bmp")

sys.path.insert(0, str(TOOLS_DIR))
sys.path.insert(0, str(PYTHON_ENV))

from cleanroom_role_setter import (  # noqa: E402
    discover_evidence_runs,
    read_json_object,
    resolve_latest_capture_source,
    sha256_file,
)
from cleanroom_workflow import (  # noqa: E402
    CAPTURE_ORDER_BY_TARGET,
    CAPTURE_SPECS,
    ROLE_SPECS,
    SCHEMA_VERSION,
    capture_camera_pose,
    capture_contract_payload,
    capture_settings,
    normalize_machine_positions,
    stored_position,
)


JsonDict = dict[str, Any]
CAPTURE_ORDER = tuple(
    capture_id
    for target in ("ball_1", "ball_2")
    for capture_id in CAPTURE_ORDER_BY_TARGET[target]
)


def image_for_capture(root: Path, capture_id: str) -> Path | None:
    for suffix in IMAGE_SUFFIXES:
        candidate = root / f"{capture_id}{suffix}"
        if candidate.is_file():
            return candidate
    return None


def load_placeholder_map(path: Path = PLACEHOLDER_MANIFEST) -> dict[str, JsonDict]:
    payload = read_json_object(path)
    if int(payload.get("schema_version") or 0) != 1:
        raise ValueError(f"unsupported demo placeholder schema: {path}")
    if str(payload.get("record_type") or "") != "cleanroom_demo_placeholder_manifest":
        raise ValueError(f"unsupported demo placeholder record type: {path}")
    raw = payload.get("placeholders")
    if not isinstance(raw, dict):
        raise ValueError("demo placeholder manifest must contain an object named placeholders")
    result: dict[str, JsonDict] = {}
    for capture_id, entry in raw.items():
        if capture_id not in CAPTURE_SPECS or not isinstance(entry, dict):
            raise ValueError(f"invalid placeholder entry for {capture_id}")
        source_capture_id = str(entry.get("source_capture_id") or "")
        if source_capture_id not in CAPTURE_SPECS or source_capture_id == capture_id:
            raise ValueError(f"invalid placeholder source for {capture_id}")
        result[capture_id] = dict(entry)
    return result


def _run_source(
    capture_id: str,
    evidence_root: Path,
    run_id: str | None = None,
) -> JsonDict | None:
    for run in discover_evidence_runs(evidence_root):
        if run_id is not None and str(run["run_id"]) != run_id:
            continue
        if capture_id not in run["capture_ids"]:
            continue
        try:
            source = resolve_latest_capture_source(run, capture_id)
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            # A partial OneDrive copy or corrupt newest revision must not make
            # every offline demo unusable. Continue to an older verified run,
            # then to the documented manual/standard/placeholder fallbacks.
            continue
        return {
            **source,
            "source_kind": "run_evidence",
            "source_label": (
                f"real run {source['run_id']} revision {int(source['revision']):03d}"
            ),
            "placeholder": False,
        }
    return None


def _manual_source(capture_id: str, archive_root: Path) -> JsonDict | None:
    label_root = archive_root / capture_id
    if not label_root.is_dir():
        return None
    expected_contract = capture_contract_payload(capture_id)
    for folder in sorted(
        (entry for entry in label_root.iterdir() if entry.is_dir()),
        key=lambda entry: entry.name,
        reverse=True,
    ):
        metadata_path = folder / "metadata.json"
        if not metadata_path.is_file():
            continue
        try:
            metadata = read_json_object(metadata_path)
            if str(metadata.get("record_type") or "") != "cleanroom_manual_saved_position_image":
                raise ValueError("wrong manual-save record type")
            if str(metadata.get("save_label") or "") != capture_id:
                raise ValueError("wrong manual-save label")
            if metadata.get("capture_contract") != expected_contract:
                raise ValueError("manual save has no current root capture contract")
            images = sorted(
                path
                for path in folder.iterdir()
                if path.is_file() and path.stem == "image" and path.suffix in IMAGE_SUFFIXES
            )
            if len(images) != 1:
                raise ValueError("manual-save folder must contain exactly one image")
            expected_hash = str(metadata.get("saved_image_sha256") or "").lower()
            if len(expected_hash) != 64 or any(ch not in "0123456789abcdef" for ch in expected_hash):
                raise ValueError("manual-save metadata has an invalid image SHA-256")
            actual_hash = sha256_file(images[0])
            if actual_hash != expected_hash:
                raise ValueError("manual-save image SHA-256 mismatch")
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            continue
        return {
            "capture_id": capture_id,
            "copy_number": int(metadata.get("copy_number") or 0),
            "recorded_at_utc": str(metadata.get("saved_at_utc") or ""),
            "image_path": images[0],
            "metadata_path": metadata_path,
            "raw_image_sha256": expected_hash,
            "source_kind": "manual_save",
            "source_label": (
                f"manual save copy {int(metadata.get('copy_number') or 0):03d}"
            ),
            "placeholder": False,
        }
    return None


def resolve_demo_source(
    capture_id: str,
    *,
    evidence_root: Path = EVIDENCE_ROOT,
    run_id: str | None = None,
    manual_archive_root: Path = MANUAL_ARCHIVE_ROOT,
    image_root: Path = IMAGE_DIR,
    placeholders: dict[str, JsonDict] | None = None,
) -> JsonDict | None:
    """Resolve one current demo image without trusting archived absolute paths."""

    if capture_id not in CAPTURE_SPECS:
        raise ValueError(f"unknown capture_id {capture_id}")
    source = _run_source(capture_id, evidence_root, run_id)
    if source is not None:
        return source
    source = _manual_source(capture_id, manual_archive_root)
    if source is not None:
        return source
    image_path = image_for_capture(image_root, capture_id)
    if image_path is not None:
        return {
            "capture_id": capture_id,
            "image_path": image_path,
            "source_kind": "bundled_standard",
            "source_label": "bundled canonical standard image",
            "placeholder": False,
        }
    placeholder_map = placeholders if placeholders is not None else load_placeholder_map()
    entry = placeholder_map.get(capture_id)
    if not entry:
        return None
    source_capture_id = str(entry["source_capture_id"])
    placeholder_image = image_for_capture(image_root, source_capture_id)
    if placeholder_image is None:
        return None
    reason = str(entry.get("reason") or "the exact capture has not been saved yet")
    return {
        "capture_id": capture_id,
        "image_path": placeholder_image,
        "source_kind": "placeholder",
        "source_label": f"PLACEHOLDER from {source_capture_id}",
        "placeholder": True,
        "placeholder_source_capture_id": source_capture_id,
        "warning": (
            f"PLACEHOLDER ONLY: {capture_id} is displaying {source_capture_id} because {reason}. "
            "Practice the UI, but do not treat its measurements or preview as capture evidence."
        ),
    }


def resolve_demo_sources(**paths: Any) -> dict[str, JsonDict]:
    placeholders = load_placeholder_map(paths.get("placeholder_manifest", PLACEHOLDER_MANIFEST))
    sources: dict[str, JsonDict] = {}
    for capture_id in CAPTURE_ORDER:
        source = resolve_demo_source(
            capture_id,
            evidence_root=paths.get("evidence_root", EVIDENCE_ROOT),
            run_id=paths.get("run_id"),
            manual_archive_root=paths.get("manual_archive_root", MANUAL_ARCHIVE_ROOT),
            image_root=paths.get("image_root", IMAGE_DIR),
            placeholders=placeholders,
        )
        if source is not None:
            sources[capture_id] = source
    return sources


def ordered_demo_capture_ids(sources: dict[str, JsonDict] | None = None) -> list[str]:
    available = sources if sources is not None else resolve_demo_sources()
    return [capture_id for capture_id in CAPTURE_ORDER if capture_id in available]


def json_source(source: JsonDict) -> JsonDict:
    return {
        key: str(value) if isinstance(value, Path) else value
        for key, value in source.items()
    }


def demo_start_pose(data: JsonDict) -> JsonDict:
    """Build one complete, read-only starting pose for route previews."""

    ball_1_pickup = deepcopy(stored_position(data, "1.1")["machine_positions_um"])
    ball_2_pickup = stored_position(data, "5.1")["machine_positions_um"]
    ball_1_pickup["tower_2"] = deepcopy(ball_2_pickup["tower_2"])
    return normalize_machine_positions(ball_1_pickup)


def demo_capture_pose(data: JsonDict, capture_id: str, start_pose: JsonDict) -> JsonDict:
    """Compose the canonical camera/Zoom and active-arm pose for one demo capture."""

    spec = CAPTURE_SPECS[capture_id]
    target = str(spec["target"])
    active_tower = "tower_1" if target == "ball_1" else "tower_2"
    position = stored_position(data, str(spec["position_id"]))
    position_axes = position["machine_positions_um"]
    pose = deepcopy(start_pose)
    pose["camera"] = capture_camera_pose(data, capture_id)
    pose["zoom"] = {"zoom_um": float(capture_settings(data, capture_id)["zoom_um"])}
    if active_tower in position_axes:
        pose[active_tower] = deepcopy(position_axes[active_tower])
    else:
        entry_position_id = "2.1" if target == "ball_1" else "6.1"
        pose[active_tower] = deepcopy(
            stored_position(data, entry_position_id)["machine_positions_um"][active_tower]
        )
    return normalize_machine_positions(pose)


def demo_loaded_run_request(
    sources: dict[str, JsonDict],
    *,
    data_path: Path = DATA_PATH,
    start_capture_id: str = "2.1.1",
) -> JsonDict:
    """Describe a complete no-motion run using current root data and demo images."""

    data = read_json_object(data_path)
    if int(data.get("schema_version") or 0) != SCHEMA_VERSION:
        raise ValueError("cleanroom demo data schema_version mismatch")
    start_pose = demo_start_pose(data)
    all_defaults = data.get("role_defaults", {}).get("capture_defaults", {})
    if not isinstance(all_defaults, dict):
        raise ValueError("cleanroom demo role defaults must be an object")
    records: dict[str, JsonDict] = {}
    for capture_id in ordered_demo_capture_ids(sources):
        source = sources[capture_id]
        settings = capture_settings(data, capture_id)
        commanded_settings = {
            key: float(settings[key])
            for key in ("exposure", "Illu_Coax", "Illu_1", "Illu_2")
        }
        validation = {
            key: {
                "requested_setpoint": value,
                "recorded_actual": value,
                "difference": 0.0,
                "recorded_actual_is_authoritative": True,
            }
            for key, value in commanded_settings.items()
        }
        image_path = Path(str(source["image_path"]))
        loaded_role_seeds: JsonDict = {}
        review_path = Path(str(source.get("review_path") or ""))
        if review_path.is_file():
            review = read_json_object(review_path)
            review_session = review.get("review_session")
            if isinstance(review_session, dict) and isinstance(
                review_session.get("selected_recognition"), dict
            ):
                loaded_role_seeds = deepcopy(review_session["selected_recognition"])
        records[capture_id] = {
            "capture_id": capture_id,
            "revision": int(source.get("revision") or 1),
            "target": CAPTURE_SPECS[capture_id]["target"],
            "view": CAPTURE_SPECS[capture_id]["view"],
            "image_path": str(image_path),
            "raw_image_sha256": str(source.get("raw_image_sha256") or sha256_file(image_path)),
            "source_kind": str(source.get("source_kind") or "demo"),
            "source_label": str(source.get("source_label") or "offline demo source"),
            "placeholder": bool(source.get("placeholder")),
            "pose": demo_capture_pose(data, capture_id, start_pose),
            "pose_provenance": (
                f"canonical stored position {CAPTURE_SPECS[capture_id]['position_id']}"
                if (
                    "tower_1" if CAPTURE_SPECS[capture_id]["target"] == "ball_1" else "tower_2"
                )
                in stored_position(
                    data, str(CAPTURE_SPECS[capture_id]["position_id"])
                )["machine_positions_um"]
                else (
                    "camera/Zoom are canonical; active-arm coordinates use the entry pose only to demonstrate the UI. "
                    "A real loaded run supplies its recorded vision-derived arm pose."
                )
            ),
            "settings": commanded_settings,
            "recorded_setting_validation": validation,
            "default_rois": deepcopy(all_defaults.get(capture_id, {})),
            "loaded_role_seeds": loaded_role_seeds,
            "checkpoint_complete": True,
        }
    if start_capture_id not in records and records:
        start_capture_id = next(iter(records))
    return {
        "schema_version": SCHEMA_VERSION,
        "demo_mode": True,
        "demo_run_id": "OFFLINE_DEMO_CURRENT_ROOT",
        "demo_notice": (
            "Offline emulation assembled from current root coordinates/settings and resolved demo images. "
            "It is not run evidence and cannot authorize motion."
        ),
        "start_capture_id": start_capture_id,
        "machine_positions_um": start_pose,
        "demo_records": records,
        "role_defaults": deepcopy(all_defaults),
    }


def demo_review_request(
    sources: dict[str, JsonDict],
    *,
    start_capture_id: str,
    image_root: Path = IMAGE_DIR,
    extra: JsonDict | None = None,
) -> JsonDict:
    source = sources.get(start_capture_id)
    if source is None:
        raise ValueError(f"No local demo source for {start_capture_id}")
    loaded_request = demo_loaded_run_request(
        sources,
        data_path=DATA_PATH,
        start_capture_id=start_capture_id,
    )
    request: JsonDict = {
        "schema_version": SCHEMA_VERSION,
        "command": "record_capture",
        "capture_id": start_capture_id,
        "image_path": str(source["image_path"]),
        "data_path": str(DATA_PATH),
        "memory_path": str(TOOLS_DIR / "demo_memory_not_used.json"),
        "demo_mode": True,
        "demo_image_dir": str(image_root),
        "demo_capture_ids": ordered_demo_capture_ids(sources),
        "demo_capture_sources": {
            capture_id: json_source(item) for capture_id, item in sources.items()
        },
        "demo_loaded_run_request": loaded_request,
        "loaded_run_ui_path": str(LOADED_RUN_UI),
        "camera_settings": {
            "source": str(source.get("source_label") or "offline saved image"),
            "demo_only": True,
        },
    }
    if extra:
        request.update(deepcopy(extra))
    return request


def run_review_request(request: JsonDict, result_path: Path) -> None:
    if not REVIEW_UI.is_file():
        raise FileNotFoundError(f"Missing review UI: {REVIEW_UI}")
    result_path.parent.mkdir(parents=True, exist_ok=True)
    result_path.unlink(missing_ok=True)
    request_path = result_path.with_suffix(".request.json")
    request_path.write_text(json.dumps(request, indent=2), encoding="utf-8")
    subprocess.run([sys.executable, str(REVIEW_UI), str(request_path), str(result_path)], check=True)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Open the production cleanroom review UI with real-save-first local sources."
    )
    parser.add_argument("--capture-id", default="2.1.1", choices=sorted(CAPTURE_SPECS))
    parser.add_argument("--list", action="store_true", help="List each capture and its resolved source.")
    parser.add_argument("--evidence-root", type=Path, default=EVIDENCE_ROOT)
    parser.add_argument(
        "--run-id",
        help="Use this exact saved run beneath --evidence-root instead of the newest compatible run.",
    )
    parser.add_argument("--manual-archive-root", type=Path, default=MANUAL_ARCHIVE_ROOT)
    parser.add_argument("--image-root", type=Path, default=IMAGE_DIR)
    parser.add_argument("--placeholder-manifest", type=Path, default=PLACEHOLDER_MANIFEST)
    parser.add_argument("--result-path", type=Path, default=RESULT_PATH)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.run_id:
        available_run_ids = {
            str(run["run_id"]) for run in discover_evidence_runs(args.evidence_root)
        }
        if args.run_id not in available_run_ids:
            raise SystemExit(
                f"Run {args.run_id!r} is not a compatible saved run beneath {args.evidence_root}"
            )
    sources = resolve_demo_sources(
        evidence_root=args.evidence_root,
        run_id=args.run_id,
        manual_archive_root=args.manual_archive_root,
        image_root=args.image_root,
        placeholder_manifest=args.placeholder_manifest,
    )
    if args.list:
        for capture_id in CAPTURE_ORDER:
            source = sources.get(capture_id)
            if source is None:
                print(f"{capture_id}: unavailable, required roles {len(ROLE_SPECS[capture_id])}")
                continue
            detail = str(source["source_label"])
            print(f"{capture_id}: {source['source_kind']} ({detail}), required roles {len(ROLE_SPECS[capture_id])}")
        return 0

    if not DATA_PATH.is_file():
        raise SystemExit(f"Missing cleanroom data file: {DATA_PATH}")
    request = demo_review_request(sources, start_capture_id=args.capture_id, image_root=args.image_root)
    run_review_request(request, args.result_path)
    print(f"Review result written to {args.result_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
