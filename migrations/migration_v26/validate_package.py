"""Verify migration bytes and contracts without contacting TestMaster or hardware."""
from __future__ import annotations

import argparse
import ast
import hashlib
import importlib
import json
from pathlib import Path
import sys
import xml.etree.ElementTree as ET


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def validate(runtime=False):
    root = Path(__file__).resolve().parent
    manifest = read_json(root / "file_manifest_sha256.json")
    actual = {p.relative_to(root).as_posix(): p for p in root.rglob("*")
              if p.is_file() and "__pycache__" not in p.parts
              and p != root / "file_manifest_sha256.json"}
    expected = manifest["files"]
    if set(actual) != set(expected):
        raise ValueError(f"File inventory differs: missing={sorted(set(expected)-set(actual))}, extra={sorted(set(actual)-set(expected))}")
    counts = {"python": 0, "xseq": 0, "json": 0}
    for name, path in actual.items():
        raw = path.read_bytes()
        if len(raw) != expected[name]["size_bytes"] or hashlib.sha256(raw).hexdigest() != expected[name]["sha256"]:
            raise ValueError(f"Hash or size mismatch: {name}")
        if path.suffix == ".py":
            ast.parse(raw.decode("utf-8-sig"), filename=name)
            counts["python"] += 1
        elif path.suffix in {".xseq", ".xml"}:
            ET.fromstring(raw)
            counts["xseq"] += path.suffix == ".xseq"
        elif path.suffix == ".json":
            json.loads(raw.decode("utf-8-sig"))
            counts["json"] += 1

    provenance = read_json(root / "source_manifest.json")
    for name, source in provenance["files"].items():
        if expected[name]["sha256"] != source["sha256"] or expected[name]["size_bytes"] != source["size_bytes"]:
            raise ValueError(f"Source provenance mismatch: {name}")

    process = root / "Python_Automation"
    python_env = process / "python_env"
    registrations = read_json(python_env / "program_entries.json")
    entries = registrations["entries"]
    expected_entries = {entry["entry_id"] for entry in entries}
    wrappers = list((process / "SUB_cleanroom_manual").glob("*.xseq")) + list((process / "SUB_cleanroom_vision_workflow").glob("*.xseq"))
    if len(entries) != 15 or len(expected_entries) != len(entries) or len(wrappers) != len(entries) or {p.stem for p in wrappers} != expected_entries:
        raise ValueError("Registered programs and 15 callable wrappers do not match")
    for entry in entries:
        path = python_env / (entry["module"].replace(".", "/") + ".py")
        tree = ast.parse(path.read_text(encoding="utf-8-sig"))
        if not any(isinstance(node, ast.FunctionDef) and node.name == entry["function"] for node in tree.body):
            raise ValueError(f"Missing registered function: {entry['entry_id']}")

    result = {"status": "passed", "sealed_files": len(actual), "registrations": len(entries), **counts}
    if runtime:
        sys.dont_write_bytecode = True
        sys.path.insert(0, str(python_env))
        sys.path.insert(0, str(root / "validation"))
        from program_registry import populate_registry
        from standard_cleanroom_host import EntryRegistry
        registry = populate_registry(EntryRegistry(), python_env)
        for entry in entries:
            module = importlib.import_module(entry["module"])
            if not Path(module.__file__).resolve().is_relative_to(python_env):
                raise ValueError(f"Imported external source: {entry['module']}")
            if not callable(registry.get(entry["entry_id"])):
                raise ValueError(f"Uncallable program: {entry['entry_id']}")
        import audit_template_yase_contract as audit
        audit.TEMPLATE_ROOT = process
        audit_result = audit.audit(root / "validation/deployed_statement_prototypes_2026-09-07.xml")
        result["runtime_imports"] = "passed"
        result["yase_contract"] = audit_result
    print(json.dumps(result, indent=2, sort_keys=True))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", action="store_true", help="Also import the copied runtime and exercise offline YASE round trips; needs runtime dependencies")
    validate(parser.parse_args().runtime)
