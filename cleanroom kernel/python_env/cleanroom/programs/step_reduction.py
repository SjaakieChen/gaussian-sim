"""An operator judges each modest relative step; no invented vision score.

Defaults are demonstration policy, not measured hardware limits. All moves use
the fresh current pose, including manual changes while a choice is open.
"""
from cleanroom.runtime.program import Program, choice, command
from cleanroom.operations.camera import camera_pose, snapshot_camera
from cleanroom.operations.review import StepSize, relative_move, positive_number

TITLE = "Try and reduce a step"
DESCRIPTION = "Move from the current pose, judge the result, and keep or reduce spacing within a fixed attempt budget."
DEFAULT_INPUT = {"axis": "Camera_X", "direction": 1, "initial_step_um": 100,
                 "minimum_step_um": 25, "reduction_factor": 0.5,
                 "sample_budget": 4, "speed_um_s": 1000}


def step(context):
    p = Program(context)
    state = p.memory
    if p.phase == "start":
        if set(context.entry_input) - set(DEFAULT_INPUT):
            raise ValueError("Unknown step-experiment argument")
        cfg = state["config"] = {**DEFAULT_INPUT, **context.entry_input}
        if cfg["axis"] not in {"Camera_X", "Camera_Z"} or type(cfg["direction"]) is not int or cfg["direction"] not in {-1, 1}:
            raise ValueError("Choose Camera_X or Camera_Z and a direction of +1 or -1")
        positive_number(cfg["speed_um_s"], "speed_um_s")
        policy = StepSize(cfg["initial_step_um"], cfg["minimum_step_um"], cfg["reduction_factor"], cfg["sample_budget"])
        state.update(step_size=policy.as_dict(), trials=[], question="start")
        maximum = cfg["initial_step_um"] * cfg["sample_budget"]
        return p.send(choice(f"Try up to {cfg['sample_budget']} relative {cfg['axis']} steps? Maximum commanded travel {maximum:g} µm.", "Start", "Cancel"), "answer")
    cfg = state["config"]
    if p.phase == "answer":
        state["answer"] = p.result["selected_index"]
        return p.send(snapshot_camera(), "pose", "Read current axes after the choice")
    if p.phase == "pose":
        state["pose"] = camera_pose(p.result)
        return p.send(command("snapshot_settings"), "settings", "Read current settings after the choice")
    if p.phase == "settings":
        state["settings"] = dict(p.result)
        policy = StepSize.from_state(state["step_size"])
        if state["question"] == "start":
            if state["answer"] != 1:
                return p.cancel()
        else:
            if state["question"] == "comparison" and state["answer"] == 2:
                state["question"] = "reduction"
                return p.send(choice("No supported improvement, or uncertain evidence?",
                                     "Reduce step", "Stop: uncertain"), "answer")
            outcome = ("improved" if state["question"] == "comparison" else
                       "no_improvement" if state["answer"] == 1 else "uncertain")
            policy.record(outcome)
            state["trials"].append({"step_um": state["last_step_um"], "outcome": outcome,
                                    "pose": state["pose"], "settings": state["settings"]})
        if policy.exhausted:
            state["step_size"] = policy.as_dict()
            return p.done(reason=policy.as_dict()["stop_reason"], attempts=len(state["trials"]), pose=state["pose"])
        delta = cfg["direction"] * policy.take()
        state.update(step_size=policy.as_dict(), last_step_um=delta)
        return p.send(relative_move(cfg["axis"], delta, start_um=state["pose"][cfg["axis"]],
                                    speed_um_s=cfg["speed_um_s"]), "moved", f"Try {delta:g} µm")
    if p.phase == "moved":
        state["question"] = "comparison"
        return p.send(choice("Did this step improve what you are examining?", "Improved: keep step", "Reduce or stop"), "answer")
    raise ValueError(f"Unknown step-experiment phase: {p.phase}")
