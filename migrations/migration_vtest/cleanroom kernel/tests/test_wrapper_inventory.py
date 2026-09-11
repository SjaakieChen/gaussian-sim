"""Independent audit follows declared entries, including standalone additions."""
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("plate_wrapper_audit", ROOT / "tools/audit_template_yase_contract.py")
audit = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(audit)


def project(tmp_path, monkeypatch, *, compiled=False):
    monkeypatch.setattr(audit, "TEMPLATE_ROOT", tmp_path)
    (tmp_path / "python_env").mkdir()
    (tmp_path / "SUB_cleanroom_manual").mkdir()
    (tmp_path / "SUB_cleanroom_vision_workflow").mkdir()
    registry = {"schema_version": 1, "entries": [{"entry_id": "SUB_New"}],
                "registration_modules": ["standard_cleanroom_entries"] if compiled else []}
    (tmp_path / "python_env/program_entries.json").write_text(json.dumps(registry))
    (tmp_path / "SUB_cleanroom_manual/SUB_New.xseq").touch()
    if compiled:
        (tmp_path / "python_env/standard_cleanroom_entries.py").write_text(
            "ENTRY_PROGRAMS = {'SUB_Retained': 'internal_name'}\n")
        (tmp_path / "SUB_cleanroom_vision_workflow/SUB_Retained.xseq").touch()
    return tmp_path


@pytest.mark.parametrize("compiled", [False, True])
def test_registered_inventory_has_no_fixed_count(tmp_path, monkeypatch, compiled):
    project(tmp_path, monkeypatch, compiled=compiled)
    assert {p.stem for p in audit._wrapper_paths()} == ({"SUB_New", "SUB_Retained"} if compiled else {"SUB_New"})


@pytest.mark.parametrize("fault", ["extra", "missing", "duplicate"])
def test_missing_unknown_and_duplicate_wrappers_are_rejected(tmp_path, monkeypatch, fault):
    project(tmp_path, monkeypatch)
    if fault == "missing":
        (tmp_path / "SUB_cleanroom_manual/SUB_New.xseq").unlink()
    else:
        (tmp_path / "SUB_cleanroom_vision_workflow" / ("SUB_New.xseq" if fault == "duplicate" else "SUB_Other.xseq")).touch()
    with pytest.raises(audit.AuditFailure, match="inventory differs"):
        audit._wrapper_paths()
