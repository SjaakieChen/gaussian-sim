from __future__ import annotations

from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
V18 = ROOT / "migrations" / "migration_v18"
VALIDATOR = V18 / "tools" / "validate_migration_v18.py"


def test_migration_v18_self_contained_validator_passes() -> None:
    result = subprocess.run(
        [sys.executable, "-B", str(VALIDATOR)],
        cwd=ROOT,
        text=True,
        capture_output=True,
        timeout=180,
    )
    assert result.returncode == 0, result.stdout + "\n" + result.stderr
    assert "Migration V18 is self-contained" in result.stdout
    assert "Physical machine commissioning is still required" in result.stdout


def test_migration_v18_has_no_other_migration_source_dependency() -> None:
    source_files = [*V18.joinpath("python_env").glob("*.py"), *V18.joinpath("tools").glob("*.py")]
    assert source_files
    for path in source_files:
        source = path.read_text(encoding="utf-8")
        assert "from migrations" not in source, path
        assert "import migrations" not in source, path
        assert "migration_v17" not in source, path
