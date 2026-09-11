"""Program selection imports only that program, including normal packages."""

import json
from pathlib import Path
import subprocess
import sys
import uuid

import pytest

PYTHON_ENV = Path(__file__).resolve().parents[1] / "python_env"
sys.path.insert(0, str(PYTHON_ENV))

from program_registry import module_source, populate_registry
from standard_cleanroom_host import EntryRegistry


def test_package_program_is_lazy_and_uses_local_relative_imports(tmp_path, monkeypatch):
    package = "pkg_" + uuid.uuid4().hex
    folder = tmp_path / package
    folder.mkdir()
    (folder / "__init__.py").write_text("")
    (folder / "helper.py").write_text("VALUE = 42\n")
    (folder / "main.py").write_text("from .helper import VALUE\ndef advance(context): return VALUE\n")
    (folder / "unselected.py").write_text("raise AssertionError('Unselected application imported')\n")
    (tmp_path / "program_entries.json").write_text(json.dumps({
        "schema_version": 1, "registration_modules": [], "ui_runners": {},
        "entries": [
            {"entry_id": "Local", "module": package + ".main", "function": "advance"},
            {"entry_id": "Other", "module": package + ".unselected"},
        ],
    }))
    monkeypatch.syspath_prepend(str(tmp_path))
    try:
        registry = populate_registry(EntryRegistry(), tmp_path)
        assert registry.ids() == ("Local", "Other")
        assert package not in sys.modules
        assert registry.get("Local")(None) == 42
        assert package + ".unselected" not in sys.modules
        assert registry.get("Local").resolve().__module__ == package + ".main"
    finally:
        for name in list(sys.modules):
            if name == package or name.startswith(package + "."):
                sys.modules.pop(name)


@pytest.mark.parametrize("name", ["../outside", "foo/bar", "foo..bar", "class", ".hidden", "pkg.import", None])
def test_registry_rejects_paths_and_invalid_python_names(tmp_path, name):
    with pytest.raises(ValueError, match="Python module name"):
        module_source(tmp_path, name)


def test_package_entry_can_be_its_init_module(tmp_path):
    package = tmp_path / "myprogram"
    package.mkdir()
    (package / "__init__.py").write_text("def step(context): return None\n")
    assert module_source(tmp_path, "myprogram") == package / "__init__.py"


def test_default_catalog_does_not_import_compiled_or_vision_runtime():
    code = '''
import pathlib, sys
sys.path.insert(0, sys.argv[1])
from standard_cleanroom_host import EntryRegistry
from program_registry import populate_registry
registry = populate_registry(EntryRegistry(), pathlib.Path(sys.argv[1]))
assert 'SUB_CleanroomCameraOnly_To_2.1' in registry.ids()
for name in ('standard_cleanroom_xseq_adapter', 'cleanroom_workflow', 'cv2', 'numpy'):
    assert name not in sys.modules, name
assert registry.get('SUB_CleanroomCameraOnly_To_2.1').uses_compatibility_memory
'''
    child = subprocess.run([sys.executable, "-I", "-B", "-c", code, str(PYTHON_ENV)],
                           capture_output=True, text=True, timeout=30)
    assert child.returncode == 0, child.stdout + child.stderr


@pytest.mark.parametrize("extra", [{}, {"module": "some_program", "function": "step"}])
def test_registry_rejects_json_program_recipe_even_with_python_fallback(tmp_path, extra):
    (tmp_path / "program_entries.json").write_text(json.dumps({
        "schema_version": 1, "entries": [{"entry_id": "SUB_Recipe",
            "recipe": "recipes/removed.json", **extra}]}), encoding="utf-8")
    with pytest.raises(ValueError, match="JSON program recipes are not supported"):
        populate_registry(EntryRegistry(), tmp_path)
