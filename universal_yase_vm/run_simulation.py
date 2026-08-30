"""Run any universal Python job against the offsite virtual machine."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO_ROOT = ROOT.parent
sys.path.insert(0, str(ROOT))

from universal_yase.host import atomic_write_json
from universal_yase.virtual_machine import VirtualMachine


def prepare_job(template_path: Path, *, session_id: str, reset: bool) -> Path:
    template = json.loads(template_path.read_text(encoding="utf-8"))
    session_root = (ROOT / "output" / "sessions").resolve()
    session_dir = (session_root / session_id).resolve()
    if session_dir.parent != session_root:
        raise ValueError("session_id must be one path component")
    if reset and session_dir.exists():
        shutil.rmtree(session_dir)
    job = dict(template)
    job["session_id"] = session_id
    job["session_root"] = str(session_root)
    program_input = dict(job.get("program_input") or {})
    program_input["image_output_dir"] = str(session_dir / "frames")
    job["program_input"] = program_input
    job_path = ROOT / "output" / "jobs" / f"{session_id}.json"
    atomic_write_json(job_path, job)
    return job_path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--template", type=Path, default=ROOT / "job_templates" / "combined_cleanroom.json")
    parser.add_argument("--profile", type=Path, default=ROOT / "profiles" / "current_cleanroom_evidence_profile.json")
    parser.add_argument("--session-id", default="combined_cleanroom_demo")
    parser.add_argument("--seed", type=int, default=20260826)
    parser.add_argument("--reset", action="store_true")
    args = parser.parse_args()

    job_path = prepare_job(args.template.resolve(), session_id=args.session_id, reset=args.reset)
    vm = VirtualMachine(job_path=job_path, profile_path=args.profile.resolve(), seed=args.seed)
    result = vm.run()
    summary = {
        "status": result.get("status"),
        "session_id": args.session_id,
        "action_count": len(vm.events),
        "simulated_time_ms": vm.machine_state.get("simulated_time_ms"),
        "session_dir": str(vm.session_dir),
        "dashboard": str(vm.dashboard_path),
        "contact_sheet": str(vm.contact_sheet_path),
        "workflow_state": str(vm.host.state_path),
        "machine_state": str(vm.machine_path),
        "summary": result.get("summary", {}),
        "error": result.get("error", ""),
    }
    summary_path = vm.session_dir / "simulation_summary.json"
    summary["simulation_summary"] = str(summary_path)
    atomic_write_json(summary_path, summary)
    print(json.dumps(summary, indent=2))
    return 0 if result.get("status") == "done" else 1


if __name__ == "__main__":
    raise SystemExit(main())
