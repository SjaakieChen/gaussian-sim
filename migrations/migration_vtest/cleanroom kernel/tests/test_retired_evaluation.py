"""Retirement must remove evaluation dispatch while preserving Optical Alignment."""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "python_env"))
from standard_cleanroom_entries import register_entries
from standard_cleanroom_host import EntryRegistry
from standard_cleanroom_protocol import ProtocolError


def test_evaluation_is_unregistered_and_optical_alignment_stays_callable():
    registry = EntryRegistry()
    register_entries(registry)
    assert callable(registry.get("SUB_CleanroomOpticalAlignment_Guarded"))
    with pytest.raises(ProtocolError):
        registry.get("SUB_CleanroomOpticalOptimizationEvaluation_Guarded")
    for relative in (
        "SUB_cleanroom_manual/SUB_CleanroomOpticalOptimizationEvaluation_Guarded.xseq",
        "programs/optical_evaluation.json",
        "python_env/cleanroom_optical_optimization_evaluation.py",
    ):
        assert not (ROOT / relative).exists()
