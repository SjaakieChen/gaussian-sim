"""Capture at the current pose, draw a feature, and save only accepted evidence."""
from cleanroom.runtime.program import Program
from cleanroom.operations.review import advance_review

TITLE = "Draw and remember"
DESCRIPTION = "Capture the current camera image, handdraw a rectangle or line, then save its measured pose and settings."
DEFAULT_INPUT = {"geometry": "rectangle", "memory_name": "authoring.review",
                 "autofocus_half_range_um": None, "max_reviews": 12}


def step(context):
    p = Program(context)
    state = p.memory
    if "config" not in state:
        if set(context.entry_input) - set(DEFAULT_INPUT):
            raise ValueError("Unknown draw-and-remember argument")
        state["config"] = {**DEFAULT_INPUT, **context.entry_input}
        # Observe the shared revision before review, so a concurrent save conflicts.
        p.shared(state["config"]["memory_name"])
        state["review"] = {}
    config = state["config"]
    update = advance_review(state["review"], p.result,
        archive_directory=p.files("frames"), review_directory=p.files("review"),
        geometry=config["geometry"], title="Draw and remember",
        autofocus_half_range_um=config["autofocus_half_range_um"],
        max_reviews=config["max_reviews"])
    # Later: pass detector=my_pixel_detector. Acceptance still belongs to the user.
    if update.get("command"):
        return p.send(update["command"], "review", "Capture and review a feature")
    result = update["result"]
    if result["status"] == "cancelled":
        return p.cancel("Review cancelled; the existing saved feature is unchanged")
    p.publish(config["memory_name"], result)
    return p.done(saved=config["memory_name"], geometry=result["review"]["geometry"])
