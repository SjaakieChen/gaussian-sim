from __future__ import annotations

import json
import sys
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
TOOLS = REPOSITORY_ROOT / "cleanroom code" / "tools"
PYTHON_ENV = REPOSITORY_ROOT / "cleanroom code" / "python_env"
sys.path.insert(0, str(TOOLS))
sys.path.insert(0, str(PYTHON_ENV))

import cleanroom_demo_launcher as launcher
import cleanroom_workflow as workflow


def _write_run(
    evidence_root: Path,
    run_id: str,
    *,
    schema_version: int,
    current_contract: bool,
) -> Path:
    capture_id = "2.1.1B"
    revision = 1
    record_root = evidence_root / run_id / "captures" / capture_id / "revision_001"
    record_root.mkdir(parents=True)
    raw_path = record_root / "raw_image.bmp"
    raw_path.write_bytes(b"BM-offline-demo-launcher-test")
    digest = launcher._sha256_file(raw_path)  # pylint: disable=protected-access
    entry = {
        "run_id": run_id,
        "capture_id": capture_id,
        "revision": revision,
        "recorded_at_utc": "2026-08-13T12:00:00Z",
    }
    if current_contract:
        entry["capture_contract"] = workflow.capture_contract_payload(capture_id)
    review = {
        "schema_version": schema_version,
        "record_type": "cleanroom_accepted_capture_evidence",
        **entry,
        "saved_raw_image_sha256": digest,
    }
    (record_root / "review.json").write_text(json.dumps(review), encoding="utf-8")
    (evidence_root / run_id / "manifest.json").write_text(
        json.dumps(
            {
                "schema_version": schema_version,
                "record_type": "cleanroom_run_evidence_manifest",
                "run_id": run_id,
                "updated_at_utc": "2026-08-13T12:00:00Z",
                "captures": [entry],
                "latest_by_capture": {capture_id: entry},
            }
        ),
        encoding="utf-8",
    )
    return raw_path


def test_discovers_current_and_vision_only_archives_and_verifies_images(tmp_path):
    evidence_root = tmp_path / "cleanroom_run_evidence"
    current_raw = _write_run(
        evidence_root,
        "20260813T120000Z_current",
        schema_version=workflow.SCHEMA_VERSION,
        current_contract=True,
    )
    archived_raw = _write_run(
        evidence_root,
        "20260812T120000Z_archived",
        schema_version=2,
        current_contract=False,
    )

    runs = launcher.discover_saved_runs([evidence_root])
    by_id = {run["run_id"]: run for run in runs}
    assert by_id["20260813T120000Z_current"]["current_compatible"] is True
    assert by_id["20260812T120000Z_archived"]["current_compatible"] is False
    assert Path(launcher.selected_source(by_id["20260813T120000Z_current"], "2.1.1B")["image_path"]) == current_raw
    assert Path(launcher.selected_source(by_id["20260812T120000Z_archived"], "2.1.1B")["image_path"]) == archived_raw

    archived_raw.write_bytes(b"BM-corrupt")
    try:
        launcher.selected_source(by_id["20260812T120000Z_archived"], "2.1.1B")
    except ValueError as exc:
        assert "SHA-256 mismatch" in str(exc)
    else:
        raise AssertionError("corrupt archived image was accepted")


def test_integrated_request_uses_real_review_ui_and_absolute_saved_image(tmp_path, monkeypatch):
    evidence_root = tmp_path / "saved_runs_2026-08-13" / "cleanroom_run_evidence"
    raw_path = _write_run(
        evidence_root,
        "20260813T120000Z_current",
        schema_version=workflow.SCHEMA_VERSION,
        current_contract=True,
    )
    _write_run(
        evidence_root,
        "20260812T120000Z_archived",
        schema_version=2,
        current_contract=False,
    )
    monkeypatch.setattr(launcher, "SESSION_ROOT", tmp_path / "sessions")
    runs = launcher.discover_saved_runs([evidence_root])
    request, result_path = launcher.integrated_review_request(
        runs,
        preferred_run_id="20260813T120000Z_current",
        preferred_capture_id="2.1.1B",
    )

    assert request["demo_mode"] is True
    assert request["selected_demo_run_id"] == "20260813T120000Z_current"
    assert Path(request["image_path"]) == raw_path
    assert Path(request["vision_lab_path"]).is_absolute()
    assert Path(request["offline_session_dir"]).is_absolute()
    assert result_path.parent == (tmp_path / "sessions").resolve()
    assert request["demo_runs"]["20260813T120000Z_current"]["current_compatible"] is True
    archived = request["demo_runs"]["20260812T120000Z_archived"]
    assert archived["current_compatible"] is False
    # Load Run was retired; the demo catalog no longer carries a loaded-run model.
    assert "loaded_run_request" not in archived
    assert archived["capture_sources"]["2.1.1B"]["source_kind"] == "run_evidence_archive"
