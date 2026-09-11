"""The thirteen retained cleanroom YASE entry adapters.

Each generated XSEQ identifies only its entry.  The durable host passes the
stored state and the latest observation here; the authoritative YASE source
program then yields one closed semantic command or one terminal result.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

def advance(*args, **kwargs):
    """Load YASE interpretation only when a retained entry actually runs."""
    from standard_cleanroom_xseq_adapter import advance as execute

    return execute(*args, **kwargs)

ENTRY_PROGRAMS = {
    "SUB_CleanroomCalibrateBall1_At_1.1_ReadOnly": "calibrate_ball_1",
    "SUB_CleanroomCalibrateBall2_At_5.1_ReadOnly": "calibrate_ball_2",
    "SUB_CleanroomCombinedWorkflow_Guarded": "combined_workflow",
    "SUB_CleanroomOpticalAlignment_Guarded": "optical_alignment",
    "SUB_CleanroomAutofocus_Guarded": "autofocus",
    "SUB_CleanroomCameraOnly_To_1.1": "camera_only_1_1",
    "SUB_CleanroomCameraOnly_To_2.1": "camera_only_2_1",
    "SUB_CleanroomCameraOnly_To_5.1": "camera_only_5_1",
    "SUB_CleanroomCameraOnly_To_6.1": "camera_only_6_1",
    "SUB_CleanroomManualSavePosition_ReadOnly": "manual_save",
    "SUB_CleanroomMoveBothBallsToSafePosition_Guarded": "safe_position",
    "SUB_CleanroomMoveToPosition_1.0": "move_to_1_0",
    "SUB_CleanroomMoveToPosition_5.0": "move_to_5_0",
}


def _handler(program_id: str) -> Callable[[Any], dict[str, Any]]:
    def step(context: Any) -> dict[str, Any]:
        return advance(
            program_id,
            context.domain_state,
            context.entry_input,
            context.observation,
            session_id=context.session_id,
        )

    step.__name__ = f"advance_{program_id}"
    step.uses_compatibility_memory = True
    return step


ENTRY_HANDLERS = {
    entry_id: _handler(program_id) for entry_id, program_id in ENTRY_PROGRAMS.items()
}


def register_entries(registry: Any) -> None:
    for entry_id, handler in ENTRY_HANDLERS.items():
        # Importing this module more than once must not create a second,
        # conflicting closure for an already-populated registry.
        if entry_id not in registry.ids():
            registry.register(entry_id, handler)


__all__ = ["ENTRY_HANDLERS", "ENTRY_PROGRAMS", "register_entries"]
