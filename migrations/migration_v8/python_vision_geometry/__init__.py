"""Public Python interface for the Migration V8 reviewed-vision workflow."""

from __future__ import annotations

from typing import Any

__all__ = [
    "initialize_v8_memory",
    "run_v8_vision_workflow",
]


def initialize_v8_memory(*args: Any, **kwargs: Any) -> dict[str, Any]:
    from .v8_offset_workflow import initialize_v8_memory as _initialize_v8_memory

    return _initialize_v8_memory(*args, **kwargs)


def run_v8_vision_workflow(*args: Any, **kwargs: Any) -> dict[str, Any]:
    from .v8_offset_workflow import run_v8_vision_workflow as _run_v8_vision_workflow

    return _run_v8_vision_workflow(*args, **kwargs)
