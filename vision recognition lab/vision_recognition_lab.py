"""Cleanroom-only launcher for the active vision recognition lab.

The implementation lives beside the deployed cleanroom workflow so the
standalone development launcher and the machine-facing UI cannot drift into
different picture sources, ROI types, or detector registries.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path


_ACTIVE_MODULE_NAME = "_cleanroom_active_vision_recognition_lab"
_ACTIVE_MODULE_PATH = (
    Path(__file__).resolve().parents[1]
    / "cleanroom code"
    / "python_env"
    / "vision_recognition_lab.py"
)

active_python_dir = str(_ACTIVE_MODULE_PATH.parent)
if active_python_dir not in sys.path:
    sys.path.insert(0, active_python_dir)

_active_module = sys.modules.get(_ACTIVE_MODULE_NAME)
if _active_module is None:
    _active_spec = importlib.util.spec_from_file_location(_ACTIVE_MODULE_NAME, _ACTIVE_MODULE_PATH)
    if _active_spec is None or _active_spec.loader is None:
        raise ImportError(f"cannot load active cleanroom Vision Lab from {_ACTIVE_MODULE_PATH}")
    _active_module = importlib.util.module_from_spec(_active_spec)
    sys.modules[_ACTIVE_MODULE_NAME] = _active_module
    _active_spec.loader.exec_module(_active_module)

# Root-lab experiments are installed only when this standalone launcher is
# used.  The cleanroom and migration modules remain unchanged on disk and when
# imported directly.
_LAB_MODULE_DIRECTORY = str(Path(__file__).resolve().parent)
if _LAB_MODULE_DIRECTORY not in sys.path:
    sys.path.insert(0, _LAB_MODULE_DIRECTORY)
from lab_vision_logic import install_root_lab_vision_logic


install_root_lab_vision_logic(_active_module)

__all__ = tuple(name for name in dir(_active_module) if not name.startswith("__"))
globals().update({name: getattr(_active_module, name) for name in __all__})


if __name__ == "__main__":
    _active_module.main()
