"""Standalone Vision Lab adapter for the deployable cleanroom R/B core."""

from __future__ import annotations

import sys
from pathlib import Path

_ACTIVE_PYTHON_ENV = Path(__file__).resolve().parents[1] / "cleanroom code" / "python_env"
if str(_ACTIVE_PYTHON_ENV) not in sys.path:
    sys.path.insert(0, str(_ACTIVE_PYTHON_ENV))

from cleanroom_rb_vision import *  # noqa: F401,F403,E402
