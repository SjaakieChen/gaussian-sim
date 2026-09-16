"""Existing geometry records and number/pose validation contracts."""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any

JsonDict = dict[str, Any]

@dataclass(frozen=True)
class Circle:
    x: float
    y: float
    radius: float


@dataclass(frozen=True)
class Line:
    x1: float
    y1: float
    x2: float
    y2: float

    @property
    def x_mid(self) -> float:
        return 0.5 * (self.x1 + self.x2)

    @property
    def y_mid(self) -> float:
        return 0.5 * (self.y1 + self.y2)


@dataclass(frozen=True)
class Rectangle:
    corners: tuple[tuple[float, float], ...]


def as_dict(value: Any) -> JsonDict:
    return value if isinstance(value, dict) else {}


def finite_float(value: Any, label: str) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label} must be a finite number") from exc
    if not math.isfinite(result):
        raise ValueError(f"{label} must be a finite number")
    return result


def exact_integer(value: Any, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{label} must be an exact integer")
    return value


def positive_float(value: Any, label: str) -> float:
    result = finite_float(value, label)
    if result <= 0:
        raise ValueError(f"{label} must be positive")
    return result


def nonnegative_float(value: Any, label: str) -> float:
    result = finite_float(value, label)
    if result < 0:
        raise ValueError(f"{label} must be zero or positive")
    return result


def axis_value(machine_positions: JsonDict, stage: str, axis: str) -> float:
    return finite_float(as_dict(machine_positions.get(stage)).get(axis), f"{stage}.{axis}")
