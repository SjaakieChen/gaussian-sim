"""Review and remember a handdrawn line using the shared capture operation."""
from cleanroom.runtime.program import Program
from cleanroom.operations.review import advance_review

TITLE = "Draw and remember a line"
DESCRIPTION = "The same review operation, configured for a line instead of a rectangle."
DEFAULT_INPUT = {"geometry": "line", "memory_name": "authoring.line",
                 "autofocus_half_range_um": None, "max_reviews": 12}


def step(context):
    p = Program(context)
    state = p.memory
    if "config" not in state:
        if set(context.entry_input) - set(DEFAULT_INPUT):
            raise ValueError("Unknown line-review argument")
        state["config"] = {**DEFAULT_INPUT, **context.entry_input}
        p.shared(state["config"]["memory_name"])
        state["review"] = {}
    config = state["config"]
    update = advance_review(state["review"], p.result,
        archive_directory=p.files("frames"), review_directory=p.files("review"),
        geometry=config["geometry"], title="Draw and remember a line",
        autofocus_half_range_um=config["autofocus_half_range_um"],
        max_reviews=config["max_reviews"])
    if update.get("command"):
        return p.send(update["command"], "review", "Capture and review a line")
    result = update["result"]
    if result["status"] == "cancelled":
        return p.cancel("Review cancelled; the saved line is unchanged")
    p.publish(config["memory_name"], result)
    return p.done(saved=config["memory_name"], geometry=result["review"]["geometry"])
from cleanroom.operations.camera import snapshot_camera, camera_pose
from cleanroom.operations.review import relative_move

def prepare_move(p):
    return p.send(snapshot_camera(), "move_ready")

def move_after_read(p, axis, distance_um, speed_um_s):
    pose = camera_pose(p.result)
    action = relative_move(
        axis, distance_um, start_um=pose[axis],
        speed_um_s=speed_um_s)
    return p.send(action, "move_done")
