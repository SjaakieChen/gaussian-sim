from __future__ import annotations

import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
PYTHON_ENV = ROOT / "cleanroom code" / "python_env"
sys.path.insert(0, str(PYTHON_ENV))

import cleanroom_optical_alignment as optical  # noqa: E402
import cleanroom_optical_strategies as strategies  # noqa: E402


def positions(z1: float, y1: float, z2: float, y2: float) -> dict[str, object]:
    return {
        "camera": {"machine_x_um": 0.0, "machine_y_um": 0.0, "machine_z_um": 0.0},
        "tower_1": {"machine_x_um": 100.0, "machine_y_um": y1, "machine_z_um": z1},
        "tower_2": {"machine_x_um": 200.0, "machine_y_um": y2, "machine_z_um": z2},
        "zoom": {"zoom_um": 0.0},
    }


def sample(
    sequence: int,
    *,
    z1: float,
    y1: float,
    z2: float,
    y2: float,
    score: float,
    step: float,
    block: int,
    offset: list[float],
) -> dict[str, object]:
    return {
        "grating_score": score,
        "grating_score_mad": 0.001,
        "machine_positions_um": positions(z1, y1, z2, y2),
        "measured_pose": {
            "Align_Z1": z1,
            "Align_Y1": y1,
            "Align_Z2": z2,
            "Align_Y2": y2,
        },
        "purpose": "optimizer_measurement",
        "meta": {
            "block_serial": block,
            "block_kind": "test",
            "step_um": step,
            "measurement_request": {
                "role": f"probe-{sequence}",
                "offset": offset,
                "movement_class": strategies.classify_offset(offset),
            },
        },
    }


def state_with_samples(values: list[dict[str, object]]) -> dict[str, object]:
    origin_positions = positions(10.0, 20.0, 30.0, 40.0)
    pose = optical.stage_pose(origin_positions)
    return {
        "selection": {"algorithm_id": "pattern_eager"},
        "strategy_state": strategies.new_strategy_state("pattern_eager", "plots"),
        "optimizer_origin_pose": pose,
        "samples": values,
        "active_block": {"serial": max((int(value["meta"]["block_serial"]) for value in values), default=0)},
        "pending_recommendation": {},
    }


def test_sparse_continuous_heatmap_contains_only_measured_points() -> None:
    values = [
        sample(1, z1=10.0, y1=20.0, z2=30.0, y2=40.0, score=0.2, step=1.0, block=1, offset=[0, 0, 0, 0]),
        sample(2, z1=10.37, y1=19.82, z2=30.61, y2=39.55, score=0.7, step=0.5, block=2, offset=[0.74, -0.36, 1.0, -0.9]),
        sample(3, z1=10.11, y1=20.07, z2=30.18, y2=39.91, score=0.9, step=0.25, block=2, offset=[0.44, 0.28, 0.72, -0.36]),
    ]
    data = optical.visualization_data(state_with_samples(values))
    assert len(data["visits"]) == len(values)
    assert len(data["draw_cells"]) == len(values)
    assert sorted(visit["z1_um"] for visit in data["visits"]) == pytest.approx([0.0, 0.11, 0.37])
    assert not any("interpol" in key.lower() for key in data)


def test_overlay_draws_coarse_first_and_later_fine_samples_on_top() -> None:
    values = [
        sample(1, z1=10.0, y1=20.0, z2=30.0, y2=40.0, score=0.2, step=1.0, block=1, offset=[0, 0, 0, 0]),
        sample(2, z1=10.0, y1=20.0, z2=30.0, y2=40.0, score=0.8, step=0.25, block=2, offset=[0, 0, 0, 0]),
        sample(3, z1=10.0, y1=20.0, z2=30.0, y2=40.0, score=0.9, step=0.25, block=2, offset=[0, 0, 0, 0]),
    ]
    overlay = optical.history_overlay_plot_data(state_with_samples(values))
    assert [cell["sequence"] for cell in overlay["draw_cells"]] == [1, 2, 3]
    assert overlay["draw_cells"][-1]["score"] == 0.9


def test_machine_z_y_slices_and_compact_4d_projection_use_correct_axes() -> None:
    values = [
        sample(1, z1=11.0, y1=18.0, z2=33.0, y2=36.0, score=0.6, step=1.0, block=1, offset=[1, -1, 1, -1]),
    ]
    visit = optical.visualization_data(state_with_samples(values))["visits"][0]
    assert visit["z1_um"] == 1.0
    assert visit["y1_um"] == -2.0
    assert visit["z2_um"] == 3.0
    assert visit["y2_um"] == -4.0
    assert visit["projected_x_um"] == 10.0  # 3*Z2 + Z1
    assert visit["projected_y_um"] == -14.0  # 3*Y2 + Y1


def test_probe_classification_is_exposed_in_current_block() -> None:
    offsets = ([1, 0, 0, 0], [1, 0, 1, 0], [1, 0, -1, 0], [1, 1, 1, 0], [1, 1, 1, 1])
    values = [
        sample(index, z1=10 + index, y1=20, z2=30, y2=40, score=index / 10, step=1.0, block=1, offset=list(offset))
        for index, offset in enumerate(offsets, start=1)
    ]
    counts = optical.visualization_data(state_with_samples(values))["movement_class_counts"]
    assert counts == {
        "single_axis": 1,
        "pure_z_common_pair": 1,
        "pure_z_differential_pair": 1,
        "three_axis": 1,
        "four_axis": 1,
    }
