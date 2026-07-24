"""Public Python interface for the Migration V9 reviewed-vision workflow."""

from __future__ import annotations

from typing import Any

__all__ = [
    "initialize_v9_memory",
    "run_v9_vision_workflow",
]


def initialize_v9_memory(*args: Any, **kwargs: Any) -> dict[str, Any]:
    from .v9_offset_workflow import initialize_v9_memory as _initialize_v9_memory

    return _initialize_v9_memory(*args, **kwargs)


def run_v9_vision_workflow(*args: Any, **kwargs: Any) -> dict[str, Any]:
    from .v9_offset_workflow import run_v9_vision_workflow as _run_v9_vision_workflow

    return _run_v9_vision_workflow(*args, **kwargs)
