"""End-to-end validation for the self-contained Migration V16 package."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
V16_ROOT = ROOT / "migrations" / "migration_v16"
ACTIVE_ROOT = ROOT / "cleanroom code"
VALIDATOR = V16_ROOT / "tools" / "validate_migration_v16.py"


def test_migration_v16_matches_current_root_behavior_sources():
    runtime_names = {
        path.name
        for path in (V16_ROOT / "python_env").iterdir()
        if path.is_file()
    } - {"cleanroom_data.json", "cleanroom_workflow.py"}
    for name in runtime_names:
        assert (V16_ROOT / "python_env" / name).read_bytes() == (
            ACTIVE_ROOT / "python_env" / name
        ).read_bytes(), name

    v16_workflow = (V16_ROOT / "python_env/cleanroom_workflow.py").read_text(encoding="utf-8")
    active_workflow = (ACTIVE_ROOT / "python_env/cleanroom_workflow.py").read_text(encoding="utf-8")
    assert v16_workflow.replace("V16", "V15") == active_workflow

    for directory in ("SUB_cleanroom_vision_workflow", "SUB_cleanroom_manual"):
        active = {
            path.name: path.read_bytes()
            for path in (ACTIVE_ROOT / directory).glob("*.xseq")
        }
        packaged = {
            path.name: path.read_bytes()
            for path in (V16_ROOT / directory).glob("*.xseq")
        }
        assert packaged == active

    active_data = json.loads((ACTIVE_ROOT / "python_env/cleanroom_data.json").read_text(encoding="utf-8"))
    v16_data = json.loads((V16_ROOT / "python_env/cleanroom_data.json").read_text(encoding="utf-8"))
    v16_data["description"] = v16_data["description"].replace("V16", "V15")
    assert v16_data == active_data


def test_migration_v16_self_contained_validator_passes():
    result = subprocess.run(
        [sys.executable, "-B", str(VALIDATOR)],
        cwd=ROOT,
        text=True,
        capture_output=True,
        timeout=180,
    )
    assert result.returncode == 0, f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    assert "Migration V16 is self-contained" in result.stdout
    assert "Physical machine commissioning is still required." in result.stdout
