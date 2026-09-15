"""Load program registrations from the deployed project's local manifest.

New programs need one step(context) function and one manifest entry.  Neither
the host nor emulator needs to import an application-specific name.
"""
from __future__ import annotations

import importlib
import json
import keyword
from pathlib import Path
import sys


def module_source(root: Path, name: str) -> Path:
    """Resolve a normal local module/package without importing application code."""
    if (not isinstance(name, str) or not name or
            any(not part.isidentifier() or keyword.iskeyword(part) for part in name.split("."))):
        raise ValueError(f"Expected a Python module name: {name!r}")
    root = Path(root).resolve()
    parts = name.split(".")
    for count in range(1, len(parts)):
        if not (root.joinpath(*parts[:count]) / "__init__.py").is_file():
            raise ModuleNotFoundError(f"Missing local Python package for {name!r}")
    base = root.joinpath(*parts)
    candidates = (base.with_suffix(".py"), base / "__init__.py")
    for candidate in candidates:
        if candidate.is_file():
            path = candidate.resolve()
            if not path.is_relative_to(root):
                raise ValueError(f"Program module {name} is outside its deployment")
            return path
    raise ModuleNotFoundError(f"Missing deployed Python module {name!r}")


def _local_module(root: Path, name: str):
    expected = module_source(root, name)
    # Reject already-loaded foreign modules before executing any new code.
    # Each host invocation owns one deployment, just like its Python process.
    for count in range(1, len(name.split(".")) + 1):
        prefix = ".".join(name.split(".")[:count])
        existing = sys.modules.get(prefix)
        if existing is not None:
            origin = getattr(existing, "__file__", None)
            if not origin or Path(origin).resolve() != module_source(root, prefix):
                raise ValueError(f"Program module {prefix} was loaded outside its deployment")
    root_text = str(root)
    if not sys.path or sys.path[0] != root_text:
        sys.path.insert(0, root_text)
    module = importlib.import_module(name)
    if Path(module.__file__).resolve() != expected:
        raise ValueError(f"Program module {name} was loaded outside its deployment")
    return module


class RegisteredProgram:
    """A manifest entry whose imports are deferred until that program runs."""

    def __init__(self, root: Path, module: str, function: str):
        self.root, self.module, self.function = root, module, function
        self.source = module_source(root, module)
        self.__name__ = function

    def resolve(self):
        handler = getattr(_local_module(self.root, self.module), self.function)
        if not callable(handler):
            raise TypeError(f"Program function {self.module}.{self.function} must be callable")
        return handler

    def __call__(self, context):
        return self.resolve()(context)

    @property
    def uses_compatibility_memory(self):
        """Expose the existing host handoff flag on a lazily loaded program."""
        return bool(getattr(self.resolve(), "uses_compatibility_memory", False))


def populate_registry(registry, root: Path):
    root = Path(root).resolve()
    path = root / "program_entries.json"
    if not path.is_file():
        raise ValueError(f"Missing program registry: {path}")
    manifest = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(manifest, dict) or manifest.get("schema_version") != 1:
        raise ValueError("Unsupported program registry schema")
    registration_modules = manifest.get("registration_modules", [])
    entries = manifest.get("entries", [])
    if not isinstance(registration_modules, list) or not isinstance(entries, list):
        raise ValueError("Program registry registration_modules and entries must be lists")
    for name in registration_modules:
        module = _local_module(root, name)
        module.register_entries(registry)
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("entry_id"), str):
            raise ValueError("Each program registry entry must have an entry_id string")
        if "recipe" in entry:
            raise ValueError("JSON program recipes are not supported; register a Python module")
        name = entry.get("function", "step")
        if not isinstance(name, str) or not name.isidentifier() or keyword.iskeyword(name):
            raise ValueError("Program function must be an identifier")
        registry.register(entry["entry_id"], RegisteredProgram(root, entry.get("module"), name))
    return registry
