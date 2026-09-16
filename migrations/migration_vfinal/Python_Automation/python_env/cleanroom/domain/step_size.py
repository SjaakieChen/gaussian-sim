"""Bounded step-size policy; the caller supplies measurement judgments."""
from __future__ import annotations

from copy import deepcopy
import math

def positive_number(value, name):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
        raise ValueError(f"{name} must be a positive finite number")
    return float(value)


class StepSize:
    """Bounded spacing policy, independent of axis, metric and measurement quality.

    take() reserves one attempt before motion. record() accepts an explicit
    caller judgment: improved, no_improvement, or uncertain. Only a supported
    no_improvement reduces spacing. A trial at the minimum is still allowed.
    from_state()/as_dict() survive the ordinary host's JSON round trips.
    """

    def __init__(self, initial, minimum, factor, budget):
        initial = positive_number(initial, "initial")
        minimum = positive_number(minimum, "minimum")
        factor = positive_number(factor, "factor")
        if minimum > initial or factor >= 1:
            raise ValueError("Step size requires minimum <= initial and 0 < factor < 1")
        if type(budget) is not int or not 1 <= budget <= 10000:
            raise ValueError("Budget must be an integer from 1 to 10000")
        self._state = {"initial": initial, "minimum": minimum, "factor": factor,
                       "budget": budget, "current": initial, "used": 0,
                       "pending": False, "stop_reason": None, "last_outcome": None}

    @classmethod
    def from_state(cls, value):
        policy = cls(value["initial"], value["minimum"], value["factor"], value["budget"])
        if set(value) != set(policy._state):
            raise ValueError("Invalid step-size state fields")
        if type(value["used"]) is not int or not 0 <= value["used"] <= value["budget"]:
            raise ValueError("Invalid consumed attempt budget")
        current = positive_number(value["current"], "current")
        if not value["minimum"] <= current <= value["initial"] or type(value["pending"]) is not bool:
            raise ValueError("Invalid current step or pending state")
        if value["stop_reason"] not in {None, "minimum", "budget", "uncertain"}:
            raise ValueError("Invalid step-size stop reason")
        if value["last_outcome"] not in {None, "improved", "no_improvement", "uncertain"}:
            raise ValueError("Invalid step-size outcome")
        if value["pending"] and (value["used"] == 0 or value["stop_reason"]):
            raise ValueError("Invalid pending attempt")
        policy._state = deepcopy(value)
        return policy

    def as_dict(self):
        return deepcopy(self._state)

    @property
    def exhausted(self):
        return self._state["stop_reason"] is not None

    @property
    def current(self):
        return self._state["current"]

    @property
    def remaining(self):
        return self._state["budget"] - self._state["used"]

    def take(self):
        state = self._state
        if state["pending"]:
            raise ValueError("Record the pending attempt before taking another")
        if self.exhausted or self.remaining <= 0:
            raise ValueError("Step-size policy is exhausted")
        state["used"] += 1
        state["pending"] = True
        return state["current"]

    def record(self, outcome):
        state = self._state
        if not state["pending"]:
            raise ValueError("No reserved attempt to record")
        if outcome not in {"improved", "no_improvement", "uncertain"}:
            raise ValueError("A comparison must report improved, no_improvement, or uncertain")
        state.update(pending=False, last_outcome=outcome)
        if outcome == "uncertain":
            state["stop_reason"] = "uncertain"
        elif outcome == "no_improvement":
            if state["current"] <= state["minimum"]:
                state["stop_reason"] = "minimum"
            else:
                state["current"] = max(state["minimum"], state["current"] * state["factor"])
        if state["stop_reason"] is None and self.remaining == 0:
            state["stop_reason"] = "budget"
        return self.as_dict()
