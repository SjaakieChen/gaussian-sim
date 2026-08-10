"""Public Python interface for the Migration V10 reviewed-vision workflow."""

from __future__ import annotations

from typing import Any

__all__ = [
    "initialize_v10_memory",
    "run_v10_vision_workflow",
]


def initialize_v10_memory(*args: Any, **kwargs: Any) -> dict[str, Any]:
    from .v10_offset_workflow import initialize_v10_memory as _initialize_v10_memory

    return _initialize_v10_memory(*args, **kwargs)


def run_v10_vision_workflow(*args: Any, **kwargs: Any) -> dict[str, Any]:
    from .v10_offset_workflow import run_v10_vision_workflow as _run_v10_vision_workflow

    return _run_v10_vision_workflow(*args, **kwargs)
