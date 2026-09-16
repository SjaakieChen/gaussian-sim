"""Native workflow-review popup launchers over the existing file boundary."""
from __future__ import annotations

from copy import deepcopy as deepcopy_json
import json
from pathlib import Path
import subprocess
import sys
from typing import Any
from standard_cleanroom_run_storage import temporary_directory
from cleanroom.domain.contracts import as_dict
from cleanroom.services.paths import python_root

JsonDict = dict[str, Any]

def open_review_ui(params: JsonDict) -> JsonDict:
    runner = python_root() / "cleanroom_review_ui.py"
    if not runner.is_file():
        raise ValueError("cleanroom_review_ui.py is missing and no review_session was supplied")
    payload = deepcopy_json(params)
    with temporary_directory(prefix="cleanroom_review_") as temp_dir:
        request_path = Path(temp_dir) / "request.json"
        result_path = Path(temp_dir) / "result.json"
        payload["result_path"] = str(result_path)
        request_path.write_text(json.dumps(payload), encoding="utf-8")
        subprocess.run([sys.executable, str(runner), str(request_path), str(result_path)], check=True)
        if not result_path.is_file():
            raise ValueError("review UI exited without writing a result")
        return json.loads(result_path.read_text(encoding="utf-8"))


def open_final_inspection_ui(*, image_path: str, camera_pose_um: JsonDict) -> JsonDict:
    runner = python_root() / "cleanroom_review_ui.py"
    with temporary_directory(prefix="cleanroom_final_inspection_") as temp_dir:
        request_path = Path(temp_dir) / "request.json"
        result_path = Path(temp_dir) / "result.json"
        request_path.write_text(
            json.dumps(
                {
                    "mode": "final_inspection",
                    "image_path": image_path,
                    "camera_pose_um": camera_pose_um,
                }
            ),
            encoding="utf-8",
        )
        subprocess.run([sys.executable, str(runner), str(request_path), str(result_path)], check=True)
        if not result_path.is_file():
            raise ValueError("final-inspection UI exited without writing a result")
        return as_dict(json.loads(result_path.read_text(encoding="utf-8")))
