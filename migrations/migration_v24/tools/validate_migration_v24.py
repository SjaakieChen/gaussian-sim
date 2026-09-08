"""Verify the V24 seal; --full also regenerates and tests an isolated package copy."""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1]
SEAL = "file_manifest_sha256.json"
RUNTIME_LOG_FILES = {
    ".gitignore",
    "README.md",
    "manual_saved_position_images/layout_placeholder.json",
}


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def payload_files(root: Path) -> dict[str, Path]:
    files = {}
    for path in root.rglob("*"):
        relative = path.relative_to(root)
        if any(
            part in {"__pycache__", ".pytest", ".pytest_cache"}
            for part in relative.parts
        ):
            continue
        if path.is_file() and relative.as_posix() != SEAL:
            files[relative.as_posix()] = path
    return files


def verify_seal(
    root: Path, *, allow_validation_inputs: bool = False
) -> dict[str, Path]:
    seal = json.loads((root / SEAL).read_text(encoding="utf-8"))
    actual = payload_files(root)
    expected = seal["files"]
    if not set(expected).issubset(actual) or (
        not allow_validation_inputs and set(actual) != set(expected)
    ):
        raise ValueError(
            f"Inventory mismatch: missing={sorted(set(expected) - set(actual))}, extra={sorted(set(actual) - set(expected))}"
        )
    for name in expected:
        path = actual[name]
        if digest(path) != expected[name]:
            raise ValueError(f"SHA-256 mismatch: {name}")
    return actual


def verify_layout(root: Path) -> dict:
    kernel = root / "cleanroom kernel"
    package = json.loads((root / "package_manifest.json").read_text())
    if (
        package["migration"] != "v24"
        or package["deployment_source"] != "cleanroom kernel"
    ):
        raise ValueError("Wrong package identity or deployment source")
    counts = {
        name: len(list((kernel / name).glob("*.xseq")))
        for name in (
            "SUB_cleanroom_manual",
            "SUB_cleanroom_vision_workflow",
            "diagnostics",
        )
    }
    if list(counts.values()) != [10, 4, 1]:
        raise ValueError(f"Unexpected callable/diagnostic inventories: {counts}")
    for name in (
        "cleanroom code",
        "template yase cleanroom",
        "yase developer simulator",
    ):
        if (root / name).exists():
            raise ValueError(f"Obsolete deployment alternative: {name}")
    for retired in (
        "SUB_cleanroom_manual/SUB_CleanroomOpticalOptimizationEvaluation_Guarded.xseq",
        "programs/optical_evaluation.json",
        "python_env/cleanroom_optical_optimization_evaluation.py",
        "python_env/standard_cleanroom_virtual_machine.py",
        "python_env/standard_cleanroom_analysis.py",
        "python_env/hill_climb.py",
    ):
        if (kernel / retired).exists():
            raise ValueError(f"Retired evaluation feature present: {retired}")
    for name in (
        "tests",
        "tools",
        "docs",
        "baseline_manifest.json",
        "OPEN_CLEANROOM_DEMOS.cmd",
    ):
        if (kernel / name).exists():
            raise ValueError(f"Development-only content in machine payload: {name}")
    for path in (kernel / "reference_data").iterdir():
        if path.name.startswith(("historical_", "compiled_program_sources")):
            raise ValueError(
                f"Development-only reference data in machine payload: {path.name}"
            )
    logs = kernel / "python_env/log"
    actual_logs = {
        p.relative_to(logs).as_posix() for p in logs.rglob("*") if p.is_file()
    }
    if actual_logs != RUNTIME_LOG_FILES:
        raise ValueError(
            f"Package contains runtime state or missing log skeleton: {actual_logs}"
        )
    files = payload_files(root)
    parsed = {"python": 0, "json": 0, "xseq": 0}
    for name, path in files.items():
        if path.suffix in {".sqlite", ".sqlite3", ".db", ".log", ".pyc"}:
            raise ValueError(f"Runtime/test artifact in deployment package: {name}")
        if "output" in path.relative_to(root).parts:
            raise ValueError(
                f"Generated emulator session in deployment package: {name}"
            )
        if path.suffix in {".py", ".pyw"}:
            ast.parse(path.read_text(encoding="utf-8-sig"), filename=name)
            parsed["python"] += 1
        elif path.suffix == ".json":
            json.loads(path.read_text(encoding="utf-8-sig"))
            parsed["json"] += 1
        elif path.suffix == ".xseq":
            ET.parse(path)
            parsed["xseq"] += 1
    source = json.loads((root / "source_manifest.json").read_text())
    for row in source["files"]:
        relative = Path(row["path"])
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError("Source manifest contains a non-relative path")
        if digest(root / relative) != row["sha256"]:
            raise ValueError(f"Copied source changed: {relative}")
    return {"counts": counts, "parsed": parsed, "source_files": len(source["files"])}


def run(argv: list[str], cwd: Path) -> str:
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    env.pop("PYTHONPATH", None)
    result = subprocess.run(
        argv,
        cwd=cwd,
        env=env,
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
        timeout=900,
        check=False,
    )
    if result.returncode:
        raise RuntimeError(f"Command failed: {argv}\n{result.stdout}\n{result.stderr}")
    return result.stdout


def full_validation(scratch_root: Path, source_root: Path) -> None:
    scratch_root = scratch_root.resolve()
    if ".pytest" not in scratch_root.parts:
        raise ValueError("Validation scratch must be inside a .pytest directory")
    scratch_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="v24-", dir=scratch_root) as temporary:
        isolated = Path(temporary).resolve()
        if isolated.parent != scratch_root:
            raise ValueError("Isolated validation directory escaped its scratch root")
        stage = isolated / "package"
        for relative, source in payload_files(PACKAGE).items():
            target = stage / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
        shutil.copy2(PACKAGE / SEAL, stage / SEAL)
        source_manifest = json.loads((PACKAGE / "source_manifest.json").read_text())
        # Development inputs are verified and copied only into this disposable
        # validation tree. They are deliberately absent from the machine package.
        for row in source_manifest["validation_inputs"]:
            relative = Path(row["path"])
            if relative.is_absolute() or ".." in relative.parts:
                raise ValueError("Invalid validation input path")
            source = source_root / relative
            if digest(source) != row["sha256"]:
                raise ValueError(f"Validation source differs: {relative}")
            target = stage / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
        kernel = stage / "cleanroom kernel"
        commands = [
            ("compiled programs", "compile_active_xseq_programs.py", ["--check"]),
            ("generated wrappers", "generate_standard_cleanroom_yase.py", ["--check"]),
            ("axis diagnostic", "generate_axis_diagnostic_yase.py", ["--check"]),
            (
                "machine statement and serialized receipt audit",
                "audit_template_yase_contract.py",
                [],
            ),
            ("kernel dependency audit", "audit_kernel_dependencies.py", []),
        ]
        for label, script, arguments in commands:
            output = run(
                [sys.executable, "-B", str(kernel / "tools" / script), *arguments],
                stage,
            )
            print(f"PASS {label}", flush=True)
            if script == "audit_template_yase_contract.py":
                print(output.strip(), flush=True)
        # Actually regenerate all artifacts in isolation, then compare their exact bytes.
        for script in (
            "compile_active_xseq_programs.py",
            "generate_standard_cleanroom_yase.py",
            "generate_axis_diagnostic_yase.py",
        ):
            run([sys.executable, "-B", str(kernel / "tools" / script)], stage)
        verify_seal(stage, allow_validation_inputs=True)
        print("PASS isolated regeneration: package bytes unchanged", flush=True)
        for label, folder in (("kernel", "cleanroom kernel"),):
            temporary_tests = isolated / ".pytest" / label
            temporary_tests.parent.mkdir(parents=True, exist_ok=True)
            output = run(
                [
                    sys.executable,
                    "-B",
                    "-m",
                    "pytest",
                    str(stage / folder / "tests"),
                    "-q",
                    "-o",
                    "addopts=",
                    "-o",
                    "faulthandler_timeout=600",
                    "--durations=10",
                    "--confcutdir",
                    str(stage),
                    "--rootdir",
                    str(stage),
                    "-c",
                    str(stage / "pytest.ini"),
                    "--basetemp",
                    str(temporary_tests),
                ],
                stage,
            )
            print(f"PASS {label} tests\n{output.strip()}", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--full", action="store_true")
    parser.add_argument(
        "--source-root",
        type=Path,
        help="Also compare the snapshot with this working checkout",
    )
    parser.add_argument("--scratch-root", type=Path, default=Path.cwd() / ".pytest/tmp")
    args = parser.parse_args()
    try:
        files = verify_seal(PACKAGE)
        report = verify_layout(PACKAGE)
        if args.source_root:
            source = json.loads((PACKAGE / "source_manifest.json").read_text())
            for row in source["files"]:
                if digest(args.source_root / row["path"]) != row["sha256"]:
                    raise ValueError(f"Working source differs: {row['path']}")
            print("PASS exact working-source identity", flush=True)
        print(json.dumps({"sealed_files": len(files), **report}, indent=2), flush=True)
        if args.full:
            if args.source_root is None:
                raise ValueError(
                    "--full requires --source-root pointing to the working checkout; tests and compiler inputs are not shipped to the machine"
                )
            full_validation(args.scratch_root, args.source_root)
        verify_seal(PACKAGE)
        print(
            "Migration V24 is self-contained and hash-verified. Physical machine commissioning is still required.",
            flush=True,
        )
        return 0
    except (
        OSError,
        ValueError,
        RuntimeError,
        SyntaxError,
        ET.ParseError,
        subprocess.TimeoutExpired,
    ) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
