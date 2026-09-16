"""Capture the current camera view and retain its measured pose and settings."""
from cleanroom.operations.top_view_capture import advance_top_view_capture
from cleanroom.runtime.program import Program

TITLE = "Capture and inspect"
DESCRIPTION = "A runnable starting point that retains the current camera frame and machine readbacks."
DEFAULT_INPUT = {}


def step(context):
    """Capture and inspect through ordinary Python and the existing host."""
    program = Program(context)
    if context.entry_input:
        raise ValueError("Capture and inspect takes no program arguments")
    memory = program.memory
    # Continue an already-saved invocation without retaining a recipe executor.
    previous = memory.pop("block_program", None)
    if previous is not None and "capture" not in memory:
        memory["capture"] = previous.get("op", {})
        if previous.get("pc") == 1:
            memory["capture"] = {"capture_phase": "done", "frame": previous["outputs"]["frame1"]}
    state = memory.setdefault("capture", {})
    update = advance_top_view_capture(
        state, program.result, archive_directory=program.files("frames"), capture_id="frame1",
    )
    if update.get("command"):
        return program.send(update["command"], "capture", "Capture and inspect the top view")
    frame = update["result"]
    frame.update(frame_id="frame1_r0", generation=0, capture_index=0, label="Top view")
    memory["outputs"] = {"frame1": frame}
    return program.done(program="capture_top_view", outputs=memory["outputs"])
