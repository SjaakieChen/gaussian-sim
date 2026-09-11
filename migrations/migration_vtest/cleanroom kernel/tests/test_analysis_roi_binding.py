from __future__ import annotations

import sys
from pathlib import Path

import pytest

PYTHON_ROOT = Path(__file__).resolve().parents[1] / "python_env"
if str(PYTHON_ROOT) not in sys.path:
    sys.path.insert(0, str(PYTHON_ROOT))

from standard_cleanroom_analysis import (
    IncomparableROIError,
    compare_score_records,
    group_by_roi_digest,
)


def test_raw_scores_with_different_roi_definitions_cannot_be_compared() -> None:
    with pytest.raises(IncomparableROIError, match="ROI digests differ"):
        compare_score_records(
            {"score": 0.1, "roi_sha256": "a" * 64},
            {"score": 0.2, "roi_sha256": "b" * 64},
        )


def test_same_roi_comparison_records_settings_mismatch_without_blocking_analysis() -> (
    None
):
    result = compare_score_records(
        {
            "score": 0.1,
            "roi_sha256": "a" * 64,
            "actual_settings": {"camera_exposure": 1000.0},
        },
        {
            "score": 0.2,
            "roi_sha256": "a" * 64,
            "actual_settings": {"camera_exposure": 900.0},
        },
    )
    assert result["delta"] == pytest.approx(0.1)
    assert result["actual_settings_match"] is False
    assert result["settings_difference_is_diagnostic"] is True


def test_analysis_partitions_sessions_by_roi_digest() -> None:
    groups = group_by_roi_digest(
        [
            {"score": 1.0, "roi_sha256": "a" * 64},
            {"score": 2.0, "roi_sha256": "b" * 64},
            {"score": 3.0, "roi_sha256": "a" * 64},
        ]
    )
    assert [record["score"] for record in groups["a" * 64]] == [1.0, 3.0]
    assert [record["score"] for record in groups["b" * 64]] == [2.0]
