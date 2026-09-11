"""Replay the current score-v3 analysis on exact historical camera fixtures.

The fixtures were copied read-only from retained operational evidence when the
experimental folder was created.  They are not runtime optimizer inputs; their
exact SHA-256 values keep this regression tied to the reviewed source frames.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import cv2
import pytest

STANDARD_ROOT = Path(__file__).resolve().parents[1]
PYTHON_ROOT = STANDARD_ROOT / "python_env"
if str(PYTHON_ROOT) not in sys.path:
    sys.path.insert(0, str(PYTHON_ROOT))

import cleanroom_optical_alignment as optical

HISTORICAL_SESSION = (
    STANDARD_ROOT
    / "reference_data"
    / "historical_optimizer_frames"
    / "20260831T142910_d32d6f12"
)
ROI = {
    "grating_spot_roi": {
        "x1": 1728.0,
        "x2": 2000.0,
        "y1": 1546.0,
        "y2": 1729.0,
    }
}
FRAME_EXPECTATIONS = {
    "initial.bmp": {
        "sha256": "786c77df886d6c88da92172744972579a113f38860b871452e990d683cb55ae6",
        "positive_highpass_fraction_diagnostic": 0.02547536739100976,
        "signed_signal_per_exposure": 1396.177,
        "saturated_fraction": 0.06368531018964962,
    },
    "final.bmp": {
        "sha256": "527a277153570e5103d17065fd30d69d6ca6767666f58ff9f31963585fdae99b",
        "positive_highpass_fraction_diagnostic": 0.026698233084217295,
        "signed_signal_per_exposure": 1561.635,
        "saturated_fraction": 0.06979267116682739,
    },
}


@pytest.mark.parametrize("filename", tuple(FRAME_EXPECTATIONS))
def test_score_v3_replays_and_rejects_saturated_historical_frame(
    filename: str,
) -> None:
    expected = FRAME_EXPECTATIONS[filename]
    path = HISTORICAL_SESSION / filename
    assert path.is_file()
    assert hashlib.sha256(path.read_bytes()).hexdigest() == expected["sha256"]
    image = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
    assert image is not None

    result = optical.analyze_optical_frame(image, ROI, camera_exposure=1000.0)
    assert result["score_definition_version"] == 3
    assert result["primary_score_id"] == "roi_integrated_signal_counts_per_exposure"
    assert result["grating_score"] is None
    assert result["measurement_valid"] is False
    assert result["invalid_reasons"] == ["saturated_roi_pixels"]
    assert result["signed_integrated_signal_counts"] / 1000.0 == pytest.approx(
        expected["signed_signal_per_exposure"], abs=1e-12
    )
    assert result["grating_detection"][
        "positive_highpass_fraction_diagnostic"
    ] == pytest.approx(expected["positive_highpass_fraction_diagnostic"], abs=1e-12)
    assert result["grating_detection"]["saturated_fraction"] == pytest.approx(
        expected["saturated_fraction"], abs=1e-12
    )
    # The historical bright frames remain useful diagnostics, but schema 12
    # will not let saturated pixels choose an optimizer move.
    assert result["grating_detection"]["presence"] == "present"


def test_historical_frames_share_one_roi_digest_but_are_not_cross_session_evidence() -> (
    None
):
    manifest = json.loads((HISTORICAL_SESSION / "manifest.json").read_text())
    assert manifest["runtime_input"] is False
    assert manifest["source_run_id"] == "20260831T141736_ball_1_fix"
    assert manifest["frames"] == {
        filename: {"sha256": expected["sha256"]}
        for filename, expected in FRAME_EXPECTATIONS.items()
    }
    assert (
        optical.roi_sha256(ROI)
        == manifest["roi_sha256"]
        == "a10e49dff49d1185c96f4ac5c72d3be7206bea123120c192d4cfd7986382191d"
    )
    assert (
        FRAME_EXPECTATIONS["final.bmp"]["positive_highpass_fraction_diagnostic"]
        > FRAME_EXPECTATIONS["initial.bmp"]["positive_highpass_fraction_diagnostic"]
    )
