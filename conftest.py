"""Test path setup for the relocated lab source trees."""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest


ALIGNMENT_LAB_ROOT = Path(__file__).resolve().parent / "alignment lab"
if ALIGNMENT_LAB_ROOT.exists():
    sys.path.insert(0, str(ALIGNMENT_LAB_ROOT))

VISION_RECOGNITION_LAB_ROOT = Path(__file__).resolve().parent / "vision recognition lab"
if VISION_RECOGNITION_LAB_ROOT.exists():
    sys.path.insert(0, str(VISION_RECOGNITION_LAB_ROOT))


MIGRATION_TEST_FILE = re.compile(r"^test_migration_v(?P<version>\d+)_.*\.py$")

CURRENT_SUITE_MARKERS = {
    "test_abcd.py": ("core",),
    "test_beam.py": ("core",),
    "test_layout.py": ("core",),
    "test_plotting.py": ("core",),
    "test_alignment_lab.py": ("alignment",),
    "test_interactive_setup.py": ("alignment",),
    "test_cleanroom_workflow.py": ("cleanroom",),
    "test_cleanroom_autofocus.py": ("cleanroom",),
    "test_cleanroom_complaint_fixes.py": ("cleanroom",),
    "test_vision_recognition_lab.py": ("vision",),
    "test_vision_scoring.py": ("vision",),
    "test_yase_integration.py": ("alignment", "integration"),
}

MIGRATION_CATEGORY_SUFFIXES = {
    "_cleanroom_runtime_check.py": "migration_runtime",
    "_alignment_solving.py": "migration_motion",
    "_staged_ball_placement.py": "migration_motion",
    "_default_positioning.py": "migration_motion",
    "_transition_math.py": "migration_motion",
    "_vision_recognition.py": "migration_vision",
    "_vision_geometry.py": "migration_vision",
    "_vision_review_ui.py": "migration_vision",
    "_vision_role_setter.py": "migration_vision",
    "_standard_workflow_simulator.py": "migration_workflow",
    "_yase_vision_workflow.py": "migration_workflow",
}


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Classify tests without coupling test modules to repository policy.

    Retained package tests cover the frozen V15/V16/V17 bundles, while
    pytest.ini excludes them from the everyday suite.
    A registered ``test_migration_vN_*.py`` file is classified automatically.
    """

    for item in items:
        filename = Path(str(item.path)).name
        migration_match = MIGRATION_TEST_FILE.match(filename)
        if migration_match:
            version_marker = f"migration_v{migration_match.group('version')}"
            item.add_marker(pytest.mark.migration)
            item.add_marker(getattr(pytest.mark, version_marker))
            category_marker = next(
                (
                    marker_name
                    for suffix, marker_name in MIGRATION_CATEGORY_SUFFIXES.items()
                    if filename.endswith(suffix)
                ),
                "migration_other",
            )
            item.add_marker(getattr(pytest.mark, category_marker))
            continue

        item.add_marker(pytest.mark.current)
        for marker_name in CURRENT_SUITE_MARKERS.get(filename, ()):
            item.add_marker(getattr(pytest.mark, marker_name))
