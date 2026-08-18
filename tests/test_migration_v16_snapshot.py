"""Integrity checks for the retained known-good V16 deployed source snapshot."""

from __future__ import annotations

import csv
import hashlib
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = ROOT / "migrations" / "migration_v16_good_deployment_snapshot"
SOURCE_MANIFEST = SNAPSHOT / "SOURCE_TREE_SHA256SUMS.csv"
ORIGINAL_MANIFEST = SNAPSHOT / "ORIGINAL_DEPLOYED_SHA256SUMS.csv"
METADATA = {
    ".gitattributes",
    "README.md",
    SOURCE_MANIFEST.name,
    ORIGINAL_MANIFEST.name,
}


def read_manifest(path: Path) -> dict[str, tuple[int, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    return {
        row["Path"]: (int(row["Bytes"]), row["SHA256"].lower())
        for row in rows
    }


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def test_v16_snapshot_payload_matches_retained_source_manifest() -> None:
    manifest = read_manifest(SOURCE_MANIFEST)
    actual = {
        path.relative_to(SNAPSHOT).as_posix()
        for path in SNAPSHOT.rglob("*")
        if path.is_file() and path.relative_to(SNAPSHOT).as_posix() not in METADATA
    }
    assert len(manifest) == 76
    assert actual == set(manifest)
    for relative, (expected_size, expected_hash) in manifest.items():
        path = SNAPSHOT / relative
        assert path.stat().st_size == expected_size
        assert sha256(path) == expected_hash


def test_v16_snapshot_retains_original_deployment_hash_evidence() -> None:
    source = read_manifest(SOURCE_MANIFEST)
    original = read_manifest(ORIGINAL_MANIFEST)
    assert set(original) == set(source)
    normalized = {
        relative
        for relative in source
        if source[relative] != original[relative]
    }
    assert len(normalized) == 22
    assert all(Path(relative).suffix.lower() in {".json", ".py", ".xseq"} for relative in normalized)


def test_v16_snapshot_provenance_is_explicit() -> None:
    readme = (SNAPSHOT / "README.md").read_text(encoding="utf-8")
    assert "39f4e78684ffaf65eddcb1365d4fd39d3eaec1a6" in readme
    assert "76 deployment files" in readme
    assert "not authorization for machine motion" in readme
