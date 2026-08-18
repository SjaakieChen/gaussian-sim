"""Test path setup for the relocated lab source trees."""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any, NoReturn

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
    "test_cleanroom_regressions.py": ("cleanroom",),
    "test_autofocus_logic.py": ("cleanroom",),
    "test_cleanroom_demo_launcher.py": ("cleanroom",),
    "test_cleanroom_capture_settings_and_detection.py": ("cleanroom",),
    "test_vision_recognition_lab.py": ("vision",),
    "test_vision_scoring.py": ("vision",),
    "test_yase_integration.py": ("alignment", "integration"),
}

DEFERRED_TEST_FILES = {
    "test_abcd.py",
    "test_beam.py",
    "test_layout.py",
    "test_plotting.py",
    "test_alignment_lab.py",
    "test_interactive_setup.py",
    "test_vision_recognition_lab.py",
    "test_vision_scoring.py",
    "test_autofocus_lab.py",
    "test_autofocus_prototype.py",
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


@pytest.fixture(autouse=True)
def keep_automated_tk_tests_noninteractive(
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    """Keep ordinary pytest runs hidden and fail fast on interactive Tk calls.

    The GUI smoke tests still create real widgets so they exercise the same Tk
    code, but an automated test must never surface a window or wait for a human.
    Tests explicitly marked ``manual`` are excluded from the normal suite and
    retain Tk's interactive behavior when run deliberately.
    """
    if request.node.get_closest_marker("manual") is not None:
        return

    try:
        import tkinter as tk
        from tkinter import colorchooser, filedialog, messagebox, simpledialog
    except ImportError:
        return

    original_tk_init = tk.Tk.__init__
    original_toplevel_init = tk.Toplevel.__init__

    def hidden_tk_init(root: tk.Tk, *args: Any, **kwargs: Any) -> None:
        original_tk_init(root, *args, **kwargs)
        root.withdraw()

    def hidden_toplevel_init(window: tk.Toplevel, *args: Any, **kwargs: Any) -> None:
        original_toplevel_init(window, *args, **kwargs)
        window.withdraw()

    def reject_interactive_tk(*args: Any, **kwargs: Any) -> NoReturn:
        del args, kwargs
        pytest.fail(
            "automated test attempted an interactive Tk wait or dialog; "
            "mock the interaction or mark the test manual",
            pytrace=False,
        )

    monkeypatch.setattr(tk.Tk, "__init__", hidden_tk_init)
    monkeypatch.setattr(tk.Toplevel, "__init__", hidden_toplevel_init)
    monkeypatch.setattr(tk, "mainloop", reject_interactive_tk)
    monkeypatch.setattr(tk.Misc, "mainloop", reject_interactive_tk)
    monkeypatch.setattr(tk.Misc, "wait_visibility", reject_interactive_tk)
    monkeypatch.setattr(tk.Misc, "wait_window", reject_interactive_tk)
    monkeypatch.setattr(tk.Misc, "wait_variable", reject_interactive_tk)

    for dialog_module in (messagebox, filedialog, simpledialog, colorchooser):
        for name in dir(dialog_module):
            if name.startswith(("ask", "show")):
                monkeypatch.setattr(dialog_module, name, reject_interactive_tk)


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Classify tests without coupling test modules to repository policy.

    Retained package tests cover the frozen V15/V17 bundles and the known-good
    V16 source snapshot, while pytest.ini excludes them from the everyday suite.
    A registered ``test_migration_vN_*.py`` file is classified automatically.
    Parked current files listed in ``DEFERRED_TEST_FILES`` stay in the tree but
    are excluded from the everyday suite during cleanroom machine bring-up.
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
        if filename in DEFERRED_TEST_FILES:
            item.add_marker(pytest.mark.deferred)
