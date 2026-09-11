"""Load kernel-only test support without adding it to deployed python_env."""

import sys
from pathlib import Path

SUPPORT = Path(__file__).resolve().parent / "support"
sys.path.insert(0, str(SUPPORT))
