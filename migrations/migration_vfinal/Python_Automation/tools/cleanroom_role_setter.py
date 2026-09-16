"""Author root-cleanroom ROI defaults with the production review UI.

This tool is offline only: it opens saved images, never queries TestMaster,
never moves a stage, and never writes operational cleanroom run memory.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from typing import Any, Sequence


CLEANROOM_ROOT = Path(__file__).resolve().parents[1]
PYTHON_ENV = CLEANROOM_ROOT / "python_env"
REVIEW_UI = PYTHON_ENV / "cleanroom_review_ui.py"
DATA_PATH = PYTHON_ENV / "cleanroom_data.json"
DEFAULTS_PATH = CLEANROOM_ROOT / "reference_data" / "vision_role_defaults.json"
IMAGE_ROOT = CLEANROOM_ROOT / "data" / "standard_images" / "newhead"
EVIDENCE_ROOT = PYTHON_ENV / "log" / "cleanroom_run_evidence"
VISION_LAB_AUTHORITY_ROOT = CLEANROOM_ROOT / "reference_data" / "vision_lab_authority"
RESULT_PATH = CLEANROOM_ROOT / "tools" / "role_setter_result.json"

COMPATIBLE_RUN_SOURCE = "compatible_run_evidence"
VISION_LAB_AUTHORITY_SOURCE = "vision_lab_authority"

sys.path.insert(0, str(PYTHON_ENV))

from cleanroom_workflow import (  # noqa: E402
    CAPTURE_ID_SCHEME,
    CAPTURE_ORDER_BY_TARGET,
    CAPTURE_SPECS,
    ROLE_SPECS,
    SCHEMA_VERSION,
    capture_contract_payload,
)


JsonDict = dict[str, Any]
CAPTURE_ORDER = tuple(
    capture_id
    for target in ("ball_1", "ball_2")
    for capture_id in CAPTURE_ORDER_BY_TARGET[target]
)

# These directions are part of the reviewed outside-to-inside first-edge
# contract.  Do not inherit the drawing tool's generic ``right`` default for
# roles whose physical side is already identified by the role name.
FIRST_EDGE_DIRECTION_BY_ROLE = {
    "laser_top_long_edge_topview": "down",
    "laser_bottom_long_edge_topview": "up",
    "laser_lasing_edge_sideview": "down",
    "laser_air_edge_sideview": "up",
    "laser_short_edge_topview": "right",
    "trench_left_laser_topview": "right",
    "trench_side_right": "left",
    "laser_short_edge_sideview": "left",
}


def role_authoring_sources(sources: dict[str, JsonDict]) -> dict[str, JsonDict]:
    """Keep only captures that define canonical roles for ROI authoring."""

    return {
        capture_id: source
        for capture_id, source in sources.items()
        if ROLE_SPECS.get(capture_id)
    }


def missing_role_defaults(defaults_path: Path = DEFAULTS_PATH) -> dict[str, list[str]]:
    """Report required roles that have no finite, feature-sized canonical ROI."""

    defaults = read_json_object(defaults_path) if defaults_path.is_file() else {}
    capture_defaults = defaults.get("capture_defaults")
    capture_defaults = capture_defaults if isinstance(capture_defaults, dict) else {}
    missing: dict[str, list[str]] = {}
    for capture_id in CAPTURE_ORDER:
        required_roles = ROLE_SPECS.get(capture_id, [])
        existing = capture_defaults.get(capture_id)
        existing = existing if isinstance(existing, dict) else {}
        absent: list[str] = []
        for role in required_roles:
            entry = existing.get(role)
            roi = entry.get("roi") if isinstance(entry, dict) else None
            expected_kind = "circle" if "ball" in role else "edges"
            try:
                coordinates = tuple(float(roi[name]) for name in ("x1", "y1", "x2", "y2"))
            except (KeyError, TypeError, ValueError):
                coordinates = ()
            usable = (
                isinstance(roi, dict)
                and str(roi.get("kind") or "") == expected_kind
                and len(coordinates) == 4
                and all(math.isfinite(value) for value in coordinates)
                and abs(coordinates[2] - coordinates[0]) >= 3.0
                and abs(coordinates[3] - coordinates[1]) >= 3.0
            )
            if not usable:
                absent.append(role)
        if absent:
            missing[capture_id] = absent
    return missing


def read_json_object(path: Path) -> JsonDict:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"JSON root must be an object: {path}")
    return payload


def atomic_write_json(path: Path, payload: JsonDict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        prefix=f".{path.name}.",
        suffix=".tmp",
        dir=str(path.parent),
        delete=False,
    ) as stream:
        stream.write(json.dumps(payload, indent=2, sort_keys=True))
        temporary = Path(stream.name)
    try:
        for attempt in range(5):
            try:
                os.replace(temporary, path)
                return
            except PermissionError:
                if attempt >= 4:
                    raise
                time.sleep(0.05 * (attempt + 1))
    finally:
        temporary.unlink(missing_ok=True)


def preserve_before_image(path: Path) -> Path | None:
    """Create a timestamped, content-addressed copy before canonical mutation."""

    if not path.is_file():
        return None
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()[:12]
    backup_dir = path.parent / "role_default_backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    timestamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    backup_path = backup_dir / f"{path.stem}.before_{timestamp}_{digest}{path.suffix}"
    if not backup_path.exists():
        backup_path.write_bytes(raw)
    return backup_path


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def role_authoring_contract_compatibility(
    recorded_contract: Any,
    current_contract: Any,
) -> str | None:
    """Allow ROI authoring when only the required-role list has changed."""

    if not isinstance(recorded_contract, dict) or not isinstance(current_contract, dict):
        return None
    if recorded_contract == current_contract:
        return "exact_current_contract"
    recorded_acquisition = {
        key: value for key, value in recorded_contract.items() if key != "required_roles"
    }
    current_acquisition = {
        key: value for key, value in current_contract.items() if key != "required_roles"
    }
    if recorded_acquisition != current_acquisition:
        return None
    if not isinstance(recorded_contract.get("required_roles"), list):
        return None
    if not isinstance(current_contract.get("required_roles"), list):
        return None
    return "required_roles_only"


def discover_evidence_runs(evidence_root: Path) -> list[JsonDict]:
    """Return valid run manifests newest-first without trusting stored paths."""

    if not evidence_root.is_dir():
        return []
    runs: list[JsonDict] = []
    for run_root in evidence_root.iterdir():
        if not run_root.is_dir():
            continue
        manifest_path = run_root / "manifest.json"
        if not manifest_path.is_file():
            continue
        try:
            manifest = read_json_object(manifest_path)
            run_id = str(manifest.get("run_id") or "")
            latest = manifest.get("latest_by_capture")
            if int(manifest.get("schema_version") or 0) != SCHEMA_VERSION:
                raise ValueError("unsupported evidence schema")
            if str(manifest.get("record_type") or "") != "cleanroom_run_evidence_manifest":
                raise ValueError("unsupported evidence record type")
            if not run_id or run_id != run_root.name:
                raise ValueError("manifest run_id does not match its folder")
            if not isinstance(latest, dict):
                raise ValueError("manifest latest_by_capture must be an object")
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            continue
        candidate = {
            "run_id": run_id,
            "run_root": run_root,
            "manifest_path": manifest_path,
            "manifest": manifest,
            "source_kind": COMPATIBLE_RUN_SOURCE,
        }
        available_capture_ids = []
        for capture_id in CAPTURE_ORDER:
            if capture_id not in latest:
                continue
            try:
                resolve_latest_capture_source(candidate, capture_id, verify_hash=False)
            except (OSError, ValueError, TypeError, json.JSONDecodeError):
                continue
            available_capture_ids.append(capture_id)
        if not available_capture_ids:
            continue
        runs.append(
            {
                "run_id": run_id,
                "run_root": run_root,
                "manifest_path": manifest_path,
                "manifest": manifest,
                "updated_at_utc": str(manifest.get("updated_at_utc") or ""),
                "capture_ids": available_capture_ids,
                "capture_count": len(available_capture_ids),
                "source_kind": COMPATIBLE_RUN_SOURCE,
            }
        )
    return sorted(
        runs,
        key=lambda item: (str(item.get("updated_at_utc") or ""), str(item["run_id"])),
        reverse=True,
    )


def discover_vision_lab_authority_runs(authority_root: Path) -> list[JsonDict]:
    """Discover the exact three read-only runs exposed by Vision Lab."""

    if not authority_root.is_dir():
        return []

    index_path = authority_root / "CHIPS.json"
    if not index_path.is_file():
        return []
    index = read_json_object(index_path)
    if str(index.get("record_type") or "") != "vision_lab_authority_index":
        raise ValueError(f"invalid Vision Lab authority index record type: {index_path}")
    chips = index.get("chips")
    chip_order = index.get("vision_lab_order")
    if not isinstance(chips, dict) or not isinstance(chip_order, list):
        raise ValueError(f"incomplete Vision Lab authority index: {index_path}")
    chip_order = [str(chip_name) for chip_name in chip_order]
    if len(chip_order) != len(set(chip_order)) or set(chip_order) != set(chips):
        raise ValueError(f"Vision Lab authority index chip order does not match its chip map: {index_path}")

    runs: list[JsonDict] = []
    for chip_name in chip_order:
        chip = chips.get(chip_name)
        if not isinstance(chip, dict):
            raise ValueError(f"invalid Vision Lab authority chip record: {chip_name}")
        expected_run_id = str(chip.get("immutable_run_id") or "")
        if not expected_run_id:
            raise ValueError(f"Vision Lab authority chip has no immutable run ID: {chip_name}")
        evidence_root = authority_root / chip_name / "cleanroom_run_evidence"
        if not evidence_root.is_dir():
            continue

        matching: list[JsonDict] = []
        for run_root in evidence_root.iterdir():
            if not run_root.is_dir():
                continue
            manifest_path = run_root / "manifest.json"
            if not manifest_path.is_file():
                continue
            try:
                manifest = read_json_object(manifest_path)
                latest = manifest.get("latest_by_capture")
                if int(manifest.get("schema_version") or 0) != SCHEMA_VERSION:
                    raise ValueError("unsupported evidence schema")
                if str(manifest.get("record_type") or "") != "cleanroom_run_evidence_manifest":
                    raise ValueError("unsupported evidence record type")
                if str(manifest.get("run_id") or "") != expected_run_id:
                    continue
                if not isinstance(latest, dict) or set(latest) != set(CAPTURE_ORDER):
                    raise ValueError("authority run does not contain the exact current capture set")
            except (OSError, ValueError, TypeError, json.JSONDecodeError):
                continue
            matching.append(
                {
                    "run_id": expected_run_id,
                    "run_root": run_root,
                    "manifest_path": manifest_path,
                    "manifest": manifest,
                    "source_kind": VISION_LAB_AUTHORITY_SOURCE,
                    "source_chip": chip_name,
                }
            )

        if len(matching) != 1:
            continue
        candidate = matching[0]
        try:
            for capture_id in CAPTURE_ORDER:
                resolve_latest_capture_source(candidate, capture_id, verify_hash=False)
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            continue
        runs.append(
            {
                **candidate,
                "updated_at_utc": str(candidate["manifest"].get("updated_at_utc") or ""),
                "capture_ids": list(CAPTURE_ORDER),
                "capture_count": len(CAPTURE_ORDER),
            }
        )
    return runs


def discover_role_setter_runs(
    evidence_root: Path,
    authority_root: Path = VISION_LAB_AUTHORITY_ROOT,
) -> list[JsonDict]:
    """Return compatible live runs plus the exact Vision Lab authority runs."""

    runs = [
        *discover_evidence_runs(evidence_root),
        *discover_vision_lab_authority_runs(authority_root),
    ]
    unique: dict[tuple[str, str], JsonDict] = {}
    for run in runs:
        key = (str(Path(run["run_root"]).resolve()), str(run["run_id"]))
        unique[key] = run
    return sorted(
        unique.values(),
        key=lambda item: (str(item.get("updated_at_utc") or ""), str(item["run_id"])),
        reverse=True,
    )


def evidence_run_label(run: JsonDict) -> str:
    updated = str(run.get("updated_at_utc") or "timestamp unavailable")
    chip_name = str(run.get("source_chip") or "")
    prefix = f"Vision Lab {chip_name}  |  " if chip_name else ""
    return f"{prefix}{run['run_id']}  |  {updated}  |  {int(run['capture_count'])} captures"


def resolve_latest_capture_source(
    run: JsonDict,
    capture_id: str,
    *,
    verify_hash: bool = True,
) -> JsonDict:
    """Resolve and validate one raw capture through the selected local run."""

    if capture_id not in CAPTURE_SPECS:
        raise ValueError(f"unknown capture_id {capture_id}")
    run_id = str(run.get("run_id") or "")
    run_root = Path(run["run_root"])
    manifest = run.get("manifest")
    if not isinstance(manifest, dict) or str(manifest.get("run_id") or "") != run_id:
        raise ValueError("selected run manifest has the wrong run_id")
    source_kind = str(run.get("source_kind") or COMPATIBLE_RUN_SOURCE)
    if source_kind not in {COMPATIBLE_RUN_SOURCE, VISION_LAB_AUTHORITY_SOURCE}:
        raise ValueError(f"selected run has an unsupported source kind: {source_kind}")
    latest = manifest.get("latest_by_capture")
    if not isinstance(latest, dict) or not isinstance(latest.get(capture_id), dict):
        raise ValueError(f"run {run_id} has no accepted {capture_id} capture")
    entry = latest[capture_id]
    if str(entry.get("run_id") or "") != run_id:
        raise ValueError(f"manifest entry for {capture_id} has the wrong run_id")
    if str(entry.get("capture_id") or "") != capture_id:
        raise ValueError(f"manifest entry for {capture_id} has the wrong capture_id")
    try:
        revision = int(entry.get("revision") or 0)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"manifest entry for {capture_id} has an invalid revision") from exc
    if revision <= 0:
        raise ValueError(f"manifest entry for {capture_id} has an invalid revision")

    # Manifest paths are absolute machine paths and may now point at another
    # computer. Reconstruct the immutable record path beneath the selected run.
    record_root = run_root / "captures" / capture_id / f"revision_{revision:03d}"
    raw_image_path = record_root / "raw_image.bmp"
    review_path = record_root / "review.json"
    if not raw_image_path.is_file():
        raise FileNotFoundError(f"missing raw image for {capture_id}: {raw_image_path}")
    if not review_path.is_file():
        raise FileNotFoundError(f"missing review metadata for {capture_id}: {review_path}")
    review = read_json_object(review_path)
    if str(review.get("record_type") or "") != "cleanroom_accepted_capture_evidence":
        raise ValueError(f"review metadata for {capture_id} has the wrong record type")
    if str(review.get("run_id") or "") != run_id:
        raise ValueError(f"review metadata for {capture_id} has the wrong run_id")
    if str(review.get("capture_id") or "") != capture_id:
        raise ValueError(f"review metadata for {capture_id} has the wrong capture_id")
    if int(review.get("revision") or 0) != revision:
        raise ValueError(f"review metadata for {capture_id} has the wrong revision")
    expected_contract = capture_contract_payload(capture_id)
    recorded_contract = entry.get("capture_contract")
    if review.get("capture_contract") != recorded_contract:
        raise ValueError(
            f"manifest and review capture contracts disagree for {capture_id}"
        )
    if source_kind == VISION_LAB_AUTHORITY_SOURCE:
        if not isinstance(recorded_contract, dict):
            raise ValueError(f"authority capture {capture_id} has no capture contract")
        contract_compatibility = VISION_LAB_AUTHORITY_SOURCE
    else:
        contract_compatibility = role_authoring_contract_compatibility(
            recorded_contract,
            expected_contract,
        )
        if contract_compatibility is None:
            raise ValueError(
                f"capture {capture_id} differs from the current acquisition contract beyond required_roles"
            )
    expected_hash = str(review.get("saved_raw_image_sha256") or "").lower()
    if len(expected_hash) != 64 or any(ch not in "0123456789abcdef" for ch in expected_hash):
        raise ValueError(f"review metadata for {capture_id} has an invalid raw-image SHA-256")
    if verify_hash:
        actual_hash = sha256_file(raw_image_path)
        if actual_hash != expected_hash:
            raise ValueError(
                f"raw-image SHA-256 mismatch for {capture_id}: expected {expected_hash}, got {actual_hash}"
            )
    return {
        "run_id": run_id,
        "capture_id": capture_id,
        "revision": revision,
        "recorded_at_utc": str(review.get("recorded_at_utc") or entry.get("recorded_at_utc") or ""),
        "image_path": raw_image_path,
        "review_path": review_path,
        "raw_image_sha256": expected_hash,
        "capture_contract_compatibility": contract_compatibility,
        "source_kind": source_kind,
        "source_chip": str(run.get("source_chip") or ""),
        "recorded_required_roles": list(recorded_contract.get("required_roles") or []),
        "current_required_roles": list(expected_contract.get("required_roles") or []),
    }


def load_validated_capture_sources(run: JsonDict) -> tuple[dict[str, JsonDict], dict[str, str]]:
    sources: dict[str, JsonDict] = {}
    errors: dict[str, str] = {}
    for capture_id in run["capture_ids"]:
        try:
            sources[capture_id] = resolve_latest_capture_source(run, capture_id)
        except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
            errors[capture_id] = str(exc)
    return sources, errors


def choose_evidence_run(runs: list[JsonDict]) -> JsonDict | None:
    """Show the required first-step run chooser."""

    import tkinter as tk
    from tkinter import ttk

    root = tk.Tk()
    root.title("Choose cleanroom evidence run")
    root.geometry("900x170")
    root.resizable(True, False)
    selected: dict[str, JsonDict | None] = {"run": None}
    labels = [evidence_run_label(run) for run in runs]
    by_label = {label: run for label, run in zip(labels, runs)}
    value = tk.StringVar(value=labels[0])
    frame = ttk.Frame(root, padding=14)
    frame.pack(fill="both", expand=True)
    ttk.Label(frame, text="Choose the saved cleanroom run whose raw images will define future ROIs.").pack(
        anchor="w", pady=(0, 10)
    )
    box = ttk.Combobox(frame, textvariable=value, values=labels, state="readonly")
    box.pack(fill="x", pady=(0, 12))

    def accept() -> None:
        selected["run"] = by_label.get(value.get())
        root.destroy()

    buttons = ttk.Frame(frame)
    buttons.pack(fill="x")
    ttk.Button(buttons, text="Open run", command=accept).pack(side="right")
    ttk.Button(buttons, text="Cancel", command=root.destroy).pack(side="right", padx=(0, 8))
    root.protocol("WM_DELETE_WINDOW", root.destroy)
    root.mainloop()
    return selected["run"]


def defaults_from_review_result(
    capture_id: str,
    result: JsonDict,
    *,
    provenance: JsonDict | None = None,
) -> JsonDict:
    if str(result.get("action") or "") != "submitted":
        raise ValueError(f"role setter did not submit {capture_id}: {result.get('action') or '<missing>'}")
    role_rois = result.get("role_rois")
    if not isinstance(role_rois, dict):
        raise ValueError("role-setter result has no role_rois object")

    provenance_fields: JsonDict | None = None
    if provenance:
        run_id = str(provenance.get("run_id") or "")
        source_capture_id = str(provenance.get("capture_id") or "")
        try:
            revision = int(provenance.get("revision") or 0)
        except (TypeError, ValueError) as exc:
            raise ValueError("ROI provenance has an invalid revision") from exc
        raw_hash = str(provenance.get("raw_image_sha256") or "").lower()
        source_kind = str(provenance.get("source_kind") or COMPATIBLE_RUN_SOURCE)
        source_chip = str(provenance.get("source_chip") or "")
        if not run_id:
            raise ValueError("ROI provenance has no run_id")
        if source_capture_id != capture_id:
            raise ValueError("ROI provenance capture_id does not match the saved capture")
        if revision <= 0:
            raise ValueError("ROI provenance has an invalid revision")
        if len(raw_hash) != 64 or any(ch not in "0123456789abcdef" for ch in raw_hash):
            raise ValueError("ROI provenance has an invalid raw-image SHA-256")
        if source_kind not in {COMPATIBLE_RUN_SOURCE, VISION_LAB_AUTHORITY_SOURCE}:
            raise ValueError(f"ROI provenance has an unsupported source kind: {source_kind}")
        if source_kind == VISION_LAB_AUTHORITY_SOURCE and not source_chip:
            raise ValueError("Vision Lab authority ROI provenance has no chip label")
        provenance_fields = {
            "source_run_id": run_id,
            "source_capture_id": capture_id,
            "source_revision": revision,
            "source_raw_image_sha256": raw_hash,
            "source_evidence_kind": source_kind,
            "source_capture_contract_compatibility": str(
                provenance.get("capture_contract_compatibility") or "exact_current_contract"
            ),
        }
        if source_chip:
            provenance_fields["source_chip"] = source_chip

    raw_selected_roles = result.get("selected_roles")
    selected_roles = (
        [str(role) for role in raw_selected_roles]
        if isinstance(raw_selected_roles, list)
        else [str(role) for role in role_rois]
    )
    selected_roles = list(dict.fromkeys(selected_roles))
    if not selected_roles:
        raise ValueError("select at least one role to promote")
    unknown = [role for role in selected_roles if role not in ROLE_SPECS[capture_id]]
    if unknown:
        raise ValueError(f"roles are not valid for {capture_id}: {', '.join(unknown)}")

    capture_defaults: JsonDict = {}
    for role in selected_roles:
        roi = role_rois.get(role)
        if not isinstance(roi, dict):
            raise ValueError(f"role-setter result is missing ROI for {role}")
        expected_kind = (
            "circle"
            if "ball" in role
            else "edges"
        )
        if str(roi.get("kind") or "") != expected_kind:
            raise ValueError(f"ROI for {role} must have kind {expected_kind}")
        try:
            x1, y1, x2, y2 = (float(roi[name]) for name in ("x1", "y1", "x2", "y2"))
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"ROI for {role} has invalid coordinates") from exc
        if not all(math.isfinite(value) for value in (x1, y1, x2, y2)):
            raise ValueError(f"ROI for {role} has non-finite coordinates")
        if abs(x2 - x1) < 3.0 or abs(y2 - y1) < 3.0:
            raise ValueError(f"ROI for {role} is too small")
        canonical_roi = dict(roi)
        if expected_kind == "circle" and canonical_roi.get("expected_radius_px") is not None:
            try:
                expected_radius_px = float(canonical_roi["expected_radius_px"])
            except (TypeError, ValueError) as exc:
                raise ValueError(f"ROI for {role} has an invalid expected_radius_px") from exc
            if not math.isfinite(expected_radius_px) or expected_radius_px < 3.0:
                raise ValueError(f"ROI for {role} expected_radius_px must be finite and at least 3 pixels")
            canonical_roi["expected_radius_px"] = expected_radius_px
        elif expected_kind != "circle":
            canonical_roi.pop("expected_radius_px", None)
        direction = FIRST_EDGE_DIRECTION_BY_ROLE.get(role)
        if direction:
            canonical_roi["orientation"] = direction
        entry = {
            "roi": canonical_roi,
            "source": "cleanroom_role_setter_run_evidence" if provenance else "cleanroom_role_setter_roi",
        }
        if provenance_fields:
            entry.update(provenance_fields)
        capture_defaults[role] = entry
    return capture_defaults


def save_capture_defaults(
    capture_id: str,
    result: JsonDict,
    *,
    defaults_path: Path = DEFAULTS_PATH,
    data_path: Path = DATA_PATH,
    provenance: JsonDict | None = None,
) -> JsonDict:
    data = read_json_object(data_path)
    if int(data.get("schema_version") or 0) != SCHEMA_VERSION:
        raise ValueError(f"cleanroom data schema_version must be {SCHEMA_VERSION}")

    defaults = read_json_object(defaults_path) if defaults_path.is_file() else {"schema_version": 3}
    capture_defaults = defaults.setdefault("capture_defaults", {})
    if not isinstance(capture_defaults, dict):
        raise ValueError("vision role defaults capture_defaults must be an object")
    promoted = defaults_from_review_result(
        capture_id,
        result,
        provenance=provenance,
    )
    existing = capture_defaults.get(capture_id)
    if not isinstance(existing, dict):
        existing = {}
    existing.update(promoted)
    capture_defaults[capture_id] = existing
    defaults["schema_version"] = 3
    defaults["capture_id_scheme"] = CAPTURE_ID_SCHEME
    data["role_defaults"] = defaults
    data["role_default_source"] = "reference_data/vision_role_defaults.json"

    # The canonical reference file is the source used by regeneration. Write
    # it first, then synchronize the currently generated runtime data.
    preserve_before_image(defaults_path)
    atomic_write_json(defaults_path, defaults)
    atomic_write_json(data_path, data)
    return defaults


def clear_capture_default_roles(
    capture_id: str,
    roles: list[str],
    *,
    defaults_path: Path = DEFAULTS_PATH,
    data_path: Path = DATA_PATH,
) -> JsonDict:
    """Explicitly delete named defaults; promotion never implies deletion."""

    if not roles:
        raise ValueError("at least one role is required for explicit clear")
    defaults = read_json_object(defaults_path)
    capture_defaults = defaults.get("capture_defaults")
    if not isinstance(capture_defaults, dict):
        raise ValueError("vision role defaults capture_defaults must be an object")
    existing = capture_defaults.get(capture_id)
    if not isinstance(existing, dict):
        existing = {}
    for role in roles:
        if role not in ROLE_SPECS.get(capture_id, []):
            raise ValueError(f"role {role} is not valid for {capture_id}")
        existing.pop(role, None)
    capture_defaults[capture_id] = existing
    data = read_json_object(data_path)
    data["role_defaults"] = defaults
    preserve_before_image(defaults_path)
    atomic_write_json(defaults_path, defaults)
    atomic_write_json(data_path, data)
    return defaults


def image_path_for_capture(capture_id: str, image_root: Path) -> Path:
    for suffix in (".PNG", ".png", ".BMP", ".bmp"):
        candidate = image_root / f"{capture_id}{suffix}"
        if candidate.is_file():
            return candidate
    return image_root / f"{capture_id}.PNG"


def run_single_image_role_setter(
    capture_id: str,
    image_path: Path,
    *,
    data_path: Path,
    defaults_path: Path,
    result_path: Path,
) -> int:
    if not image_path.is_file():
        raise SystemExit(f"Missing role-setter image: {image_path}")
    if not REVIEW_UI.is_file():
        raise SystemExit(f"Missing production cleanroom review UI: {REVIEW_UI}")
    if not data_path.is_file():
        raise SystemExit(f"Missing cleanroom data: {data_path}")

    result_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="cleanroom_role_setter_") as temp_dir:
        request_path = Path(temp_dir) / "request.json"
        response_path = Path(temp_dir) / "result.json"
        request = {
            "schema_version": SCHEMA_VERSION,
            "command": "role_setter",
            "capture_id": capture_id,
            "image_path": str(image_path),
            "data_path": str(data_path),
            "role_setter_mode": True,
            "demo_mode": False,
        }
        request_path.write_text(json.dumps(request, indent=2), encoding="utf-8")
        subprocess.run([sys.executable, str(REVIEW_UI), str(request_path), str(response_path)], check=True)
        if not response_path.is_file():
            raise SystemExit("Role setter closed without returning a result")
        result = read_json_object(response_path)

    action = str(result.get("action") or "")
    if action == "cancelled":
        print("Role setter cancelled; no defaults were changed.")
        return 1
    if action == "clear_roles":
        roles = [str(role) for role in result.get("selected_roles", [])]
        clear_capture_default_roles(
            capture_id,
            roles,
            defaults_path=defaults_path,
            data_path=data_path,
        )
    else:
        save_capture_defaults(
            capture_id,
            result,
            defaults_path=defaults_path,
            data_path=data_path,
        )
    atomic_write_json(result_path, result)
    if action == "clear_roles":
        print(f"Explicitly cleared {len(roles)} canonical role ROI default(s) for {capture_id}.")
    else:
        print(f"Saved {int(result.get('saved_roi_count') or 0)} selected role ROI(s) for {capture_id}; detections were not saved.")
    print(f"Canonical defaults: {defaults_path}")
    print(f"Runtime cleanroom data synchronized: {data_path}")
    return 0


def run_evidence_role_setter(
    run: JsonDict,
    sources: dict[str, JsonDict],
    *,
    initial_capture_id: str,
    missing_only: bool,
    data_path: Path,
    defaults_path: Path,
    result_path: Path,
) -> int:
    from cleanroom_review_ui import CleanroomReviewApp

    if not data_path.is_file():
        raise SystemExit(f"Missing cleanroom data: {data_path}")
    source = sources[initial_capture_id]
    request_sources = {
        capture_id: {
            key: str(value) if isinstance(value, Path) else value
            for key, value in item.items()
        }
        for capture_id, item in sources.items()
    }

    def save_current_capture(capture_id: str, result: JsonDict) -> JsonDict:
        provenance = sources[capture_id]
        saved = save_capture_defaults(
            capture_id,
            result,
            defaults_path=defaults_path,
            data_path=data_path,
            provenance=provenance,
        )
        result_with_provenance = dict(result)
        result_with_provenance["source_provenance"] = {
            "run_id": provenance["run_id"],
            "capture_id": capture_id,
            "revision": provenance["revision"],
            "raw_image_sha256": provenance["raw_image_sha256"],
            "capture_contract_compatibility": provenance["capture_contract_compatibility"],
            "source_kind": provenance["source_kind"],
            "source_chip": provenance["source_chip"],
        }
        atomic_write_json(result_path, result_with_provenance)
        return saved

    def clear_current_capture(capture_id: str, roles: list[str]) -> JsonDict:
        saved = clear_capture_default_roles(
            capture_id,
            roles,
            defaults_path=defaults_path,
            data_path=data_path,
        )
        atomic_write_json(
            result_path,
            {
                "action": "clear_roles",
                "capture_id": capture_id,
                "selected_roles": list(roles),
                "source_run_id": run["run_id"],
            },
        )
        return saved

    request = {
        "schema_version": SCHEMA_VERSION,
        "command": "role_setter",
        "capture_id": initial_capture_id,
        "image_path": str(source["image_path"]),
        "data_path": str(data_path),
        "role_setter_mode": True,
        "role_setter_session_mode": True,
        "role_setter_run_id": run["run_id"],
        "role_setter_capture_sources": request_sources,
        "role_setter_missing_only": missing_only,
        "demo_mode": False,
    }
    app = CleanroomReviewApp(
        request,
        role_setter_save_callback=save_current_capture,
        role_setter_clear_callback=clear_current_capture,
    )
    app.mainloop()
    saved_capture_ids = list(getattr(app, "role_setter_saved_capture_ids", []))
    if saved_capture_ids:
        print("Saved ROI defaults for: " + ", ".join(saved_capture_ids))
        print(f"Canonical defaults: {defaults_path}")
        print(f"Runtime cleanroom data synchronized: {data_path}")
    else:
        print("Role setter closed; no ROI defaults were changed.")
    return 0


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Draw and save reusable root-cleanroom ROIs using the production review UI."
    )
    parser.add_argument("--capture-id", default=None, choices=sorted(CAPTURE_SPECS))
    parser.add_argument("--image-root", type=Path, default=None)
    parser.add_argument("--image-path", type=Path, default=None)
    parser.add_argument("--evidence-root", type=Path, default=EVIDENCE_ROOT)
    parser.add_argument(
        "--vision-lab-authority-root",
        type=Path,
        default=VISION_LAB_AUTHORITY_ROOT,
        help="Root containing the exact three read-only runs offered by Vision Lab.",
    )
    parser.add_argument("--run-id", default=None)
    parser.add_argument("--defaults-path", type=Path, default=DEFAULTS_PATH)
    parser.add_argument("--data-path", type=Path, default=DATA_PATH)
    parser.add_argument("--result-path", type=Path, default=RESULT_PATH)
    parser.add_argument("--list", action="store_true", help="List discovered evidence runs and captures.")
    parser.add_argument(
        "--list-missing",
        action="store_true",
        help="List required role defaults that are absent or malformed, without opening Tk.",
    )
    parser.add_argument(
        "--missing-only",
        action="store_true",
        help="Open only validated captures that still have missing or malformed canonical role ROIs.",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    missing = missing_role_defaults(args.defaults_path)
    if args.list_missing:
        for capture_id, roles in missing.items():
            print(f"{capture_id}: {len(roles)} missing - {', '.join(roles)}")
        if not missing:
            print("All required canonical role ROI defaults are present and usable.")
        return 0
    if args.list:
        if args.image_root is not None:
            for capture_id in CAPTURE_ORDER:
                image_path = image_path_for_capture(capture_id, args.image_root)
                print(
                    f"{capture_id}: {'ok' if image_path.is_file() else 'missing'}, "
                    f"required roles {len(ROLE_SPECS[capture_id])}"
                )
            return 0
        runs = discover_role_setter_runs(
            args.evidence_root,
            args.vision_lab_authority_root,
        )
        for run in runs:
            print(evidence_run_label(run))
            print("  " + ", ".join(run["capture_ids"]))
        if not runs:
            print(
                "No valid cleanroom evidence runs found under "
                f"{args.evidence_root} or {args.vision_lab_authority_root}"
            )
        return 0

    if args.image_path is not None or args.image_root is not None:
        capture_id = str(args.capture_id or "2.1.1R")
        if not ROLE_SPECS.get(capture_id):
            raise SystemExit(
                f"Capture {capture_id} defines no authorable roles; choose a capture that requires ROIs."
            )
        image_path = args.image_path or image_path_for_capture(capture_id, args.image_root)
        return run_single_image_role_setter(
            capture_id,
            image_path,
            data_path=args.data_path,
            defaults_path=args.defaults_path,
            result_path=args.result_path,
        )

    runs = discover_role_setter_runs(
        args.evidence_root,
        args.vision_lab_authority_root,
    )
    if not runs:
        raise SystemExit(
            "No valid cleanroom evidence runs found under "
            f"{args.evidence_root} or {args.vision_lab_authority_root}"
        )
    if args.run_id:
        selected_run = next((run for run in runs if run["run_id"] == args.run_id), None)
        if selected_run is None:
            raise SystemExit(f"Cleanroom evidence run not found: {args.run_id}")
    else:
        selected_run = choose_evidence_run(runs)
        if selected_run is None:
            print("Role setter cancelled before a run was selected; no defaults were changed.")
            return 1

    validated_sources, errors = load_validated_capture_sources(selected_run)
    for capture_id, error in errors.items():
        print(f"Unavailable {capture_id}: {error}", file=sys.stderr)
    sources = role_authoring_sources(validated_sources)
    if args.missing_only:
        unavailable_missing = sorted(set(missing) - set(sources))
        sources = {
            capture_id: source
            for capture_id, source in sources.items()
            if capture_id in missing
        }
        if not sources:
            if missing:
                raise SystemExit(
                    "Missing defaults exist, but the selected run has no compatible, hash-verified "
                    "source captures for: " + ", ".join(unavailable_missing or sorted(missing))
                )
            print("All required canonical role ROI defaults are present and usable; no UI was opened.")
            return 0
    if not sources:
        raise SystemExit(
            f"Run {selected_run['run_id']} has no readable, hash-verified captures with authorable roles"
        )
    initial_capture_id = str(args.capture_id or next(iter(sources)))
    if initial_capture_id not in sources:
        detail = (
            "capture defines no authorable roles"
            if initial_capture_id in validated_sources and not ROLE_SPECS.get(initial_capture_id)
            else errors.get(initial_capture_id, "capture is absent from the selected run")
        )
        raise SystemExit(f"Cannot open {initial_capture_id} from run {selected_run['run_id']}: {detail}")
    return run_evidence_role_setter(
        selected_run,
        sources,
        initial_capture_id=initial_capture_id,
        missing_only=bool(args.missing_only),
        data_path=args.data_path,
        defaults_path=args.defaults_path,
        result_path=args.result_path,
    )


if __name__ == "__main__":
    raise SystemExit(main())
