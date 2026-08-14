"""Focused regression checks for the active cleanroom autofocus policy."""

from __future__ import annotations

import sys
import unittest
import inspect
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PYTHON_ENV = ROOT / "python_env"
sys.path.insert(0, str(PYTHON_ENV))

import cleanroom_autofocus  # noqa: E402
from cleanroom_focus_metrics import box_shape_from_dict  # noqa: E402
from cleanroom_review_ui import CleanroomReviewApp  # noqa: E402
from peak_scan import BatchPoint, PeakScanController  # noqa: E402


class PeakScanReversalTests(unittest.TestCase):
    @staticmethod
    def _record_window(controller: PeakScanController, scores: tuple[float, ...]):
        targets = controller.targets_um()
        for target, score in zip(targets, scores, strict=True):
            controller.record_step(z_um=target, score=score)
        return controller.finish_batch()

    def test_positive_outside_then_negative_reversal_refines_shared_edge(self) -> None:
        controller = PeakScanController(initial_step_um=10.0)
        controller.start(z_um=100.0)

        outside = self._record_window(controller, (1, 2, 3, 4, 5, 6, 7))
        self.assertEqual(outside.peak_state, "positive outside")
        self.assertEqual(outside.next_anchor_um, 130.0)
        self.assertEqual(controller.targets_um(), (130.0, 150.0, 170.0, 190.0, 210.0, 230.0, 250.0))

        bracketed = self._record_window(controller, (10, 9, 8, 7, 6, 5, 4))
        self.assertEqual(bracketed.peak_state, "edge bracketed")
        self.assertTrue(bracketed.peak_found)
        self.assertEqual(bracketed.next_mode, "centered")
        self.assertEqual(bracketed.next_center_um, 130.0)
        self.assertEqual(bracketed.next_step_um, 50.0)
        self.assertEqual(controller.targets_um(), (-20.0, 30.0, 80.0, 130.0, 180.0, 230.0, 280.0))

    def test_negative_outside_then_positive_reversal_refines_shared_edge(self) -> None:
        controller = PeakScanController(initial_step_um=10.0)
        controller.start(z_um=100.0)

        outside = self._record_window(controller, (7, 6, 5, 4, 3, 2, 1))
        self.assertEqual(outside.peak_state, "negative outside")
        self.assertEqual(outside.next_anchor_um, 70.0)
        self.assertEqual(controller.targets_um(), (70.0, 50.0, 30.0, 10.0, -10.0, -30.0, -50.0))

        bracketed = self._record_window(controller, (10, 9, 8, 7, 6, 5, 4))
        self.assertEqual(bracketed.peak_state, "edge bracketed")
        self.assertTrue(bracketed.peak_found)
        self.assertEqual(bracketed.next_mode, "centered")
        self.assertEqual(bracketed.next_center_um, 70.0)
        self.assertEqual(bracketed.next_step_um, 50.0)
        self.assertEqual(controller.targets_um(), (-80.0, -30.0, 20.0, 70.0, 120.0, 170.0, 220.0))

    def test_directional_far_edge_still_continues_outward(self) -> None:
        controller = PeakScanController(initial_step_um=10.0)
        controller.start(z_um=100.0)
        self._record_window(controller, (1, 2, 3, 4, 5, 6, 7))

        continued = self._record_window(controller, (1, 2, 3, 4, 5, 6, 7))
        self.assertEqual(continued.peak_state, "positive outside")
        self.assertEqual(continued.next_mode, "directional")
        self.assertEqual(continued.next_anchor_um, 250.0)
        self.assertEqual(continued.next_step_um, 20.0)


class AutofocusSeedTests(unittest.TestCase):
    def test_confirmed_role_box_is_reused_as_autofocus_roi(self) -> None:
        app = object.__new__(CleanroomReviewApp)
        app.capture_id = "2.1.1"
        app.required_roles = ["ball_1_gross_ball"]
        app.current_role = lambda: "ball_1_gross_ball"
        app.confirmed = {
            "ball_1_gross_ball": {
                "shape_kind": "circle",
                "shape": {"x": 120.0, "y": 80.0, "radius": 25.0},
                "roi": {
                    "kind": "rectangle",
                    "orientation": "right",
                    "x1": 92.0,
                    "y1": 50.0,
                    "x2": 148.0,
                    "y2": 110.0,
                },
            }
        }
        app.auto_items = []
        app.loaded_seeds = {}
        app.defaults = {}

        roi = app.autofocus_seed_roi()
        self.assertEqual(
            roi,
            {
                "kind": "rectangle",
                "orientation": "right",
                "x1": 92.0,
                "y1": 50.0,
                "x2": 148.0,
                "y2": 110.0,
            },
        )
        shape = box_shape_from_dict(roi)
        self.assertEqual((shape.x1, shape.y1, shape.x2, shape.y2), (92.0, 50.0, 148.0, 110.0))


class AutofocusReviewPolicyTests(unittest.TestCase):
    def test_uncertain_without_measured_peak_blocks_continuation_and_acceptance(self) -> None:
        source = inspect.getsource(cleanroom_autofocus.run_autofocus_dialog_ui)
        uncertain_block = source.split('if peak_state == "uncertain":', 1)[1].split(
            "def on_continue", 1
        )[0]
        self.assertIn('continue_button.configure(state="disabled")', uncertain_block)
        self.assertIn('if peak_state == "uncertain" and peak_found is not True:', uncertain_block)
        self.assertIn('focused_button.configure(state="disabled")', uncertain_block)


if __name__ == "__main__":
    unittest.main()
