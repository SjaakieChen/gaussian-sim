"""Calibrate the base plate through the ordinary production command/receipt host.

This Python file owns the workflow. Shared operations own capture, autofocus,
review, centering and storage; YASE executes their machine commands.
"""
from dataclasses import replace
from cleanroom.operations import plate as blocks
from cleanroom.operations.plate import CORNERS, DEFAULTS, MEMORY_NAME, configuration
from cleanroom.services.vision.plate import detect_plate_corner

ENTRY_ID = "SUB_CalibratePlate"


def step(context):
    state = context.domain_state
    state.setdefault("workflow_step", "setup")
    for _ in range(64):
        current = state["workflow_step"]
        if current == 'setup':
            decision = blocks.setup(context, {})
            next_step = 'confirm'
        elif current == 'confirm':
            decision = blocks.confirm(context, {'text': 'Calibrate the four corners of the 100 x 100 mm base plate, then move to its measured center?', 'accept': 'Start'})
            next_step = 'approach'
        elif current == 'approach':
            decision = blocks.approach(context, {})
            next_step = 'capture_initial'
        elif current == 'capture_initial':
            decision = blocks.capture(context, {'label': 'rough_corner'})
            next_step = 'focus'
        elif current == 'focus':
            decision = blocks.autofocus(context, {})
            next_step = {'next': 'capture_focused', 'uncertain': 'capture_review'}.get((decision.summary or {}).get("outcome", "next"))
            if decision.status == "done" and next_step is None:
                raise ValueError(f"Unexpected outcome from {current}")
        elif current == 'capture_focused':
            decision = blocks.capture(context, {'label': 'focused_corner'})
            next_step = 'review'
        elif current == 'review':
            decision = blocks.review_corner(context, {'mode': 'always'})
            next_step = {'accepted': 'measure', 'retake': 'capture_review', 'autofocus': 'focus', 'restart_zoom': 'restart_zoom'}.get((decision.summary or {}).get("outcome", "next"))
            if decision.status == "done" and next_step is None:
                raise ValueError(f"Unexpected outcome from {current}")
        elif current == 'capture_review':
            decision = blocks.capture(context, {'label': 'retake'})
            next_step = 'review'
        elif current == 'restart_zoom':
            decision = blocks.restart_for_zoom(context, {})
            next_step = 'approach'
        elif current == 'measure':
            decision = blocks.measure_response(context, {})
            next_step = {'next': 'center', 'lost': 'review'}.get((decision.summary or {}).get("outcome", "next"))
            if decision.status == "done" and next_step is None:
                raise ValueError(f"Unexpected outcome from {current}")
        elif current == 'center':
            decision = blocks.center_corner(context, {'maximum_correction_um': 3000})
            next_step = {'moved': 'capture_tracking', 'centered': 'final_focus'}.get((decision.summary or {}).get("outcome", "next"))
            if decision.status == "done" and next_step is None:
                raise ValueError(f"Unexpected outcome from {current}")
        elif current == 'capture_tracking':
            decision = blocks.capture(context, {'label': 'verify_corner'})
            next_step = 'track'
        elif current == 'track':
            decision = blocks.review_corner(context, {'mode': 'track'})
            next_step = {'accepted': 'measure', 'retake': 'capture_review', 'autofocus': 'focus', 'restart_zoom': 'restart_zoom'}.get((decision.summary or {}).get("outcome", "next"))
            if decision.status == "done" and next_step is None:
                raise ValueError(f"Unexpected outcome from {current}")
        elif current == 'final_focus':
            decision = blocks.autofocus(context, {'final': True})
            next_step = {'next': 'capture_tracking', 'ready': 'remember', 'uncertain': 'capture_review'}.get((decision.summary or {}).get("outcome", "next"))
            if decision.status == "done" and next_step is None:
                raise ValueError(f"Unexpected outcome from {current}")
        elif current == 'remember':
            decision = blocks.remember_corner(context, {})
            next_step = {'more': 'approach', 'complete': 'fit'}.get((decision.summary or {}).get("outcome", "next"))
            if decision.status == "done" and next_step is None:
                raise ValueError(f"Unexpected outcome from {current}")
        elif current == 'fit':
            decision = blocks.fit(context, {})
            next_step = 'move_center'
        elif current == 'move_center':
            decision = blocks.move_pose(context, {'record': 'calibration', 'field': 'center_pose', 'axes': ['Camera_X', 'Camera_Z', 'Camera_Y', 'Zoom'], 'text': 'Move to measured plate center'})
            next_step = 'capture_center'
        elif current == 'capture_center':
            decision = blocks.capture(context, {'label': 'plate_center_proof'})
            next_step = 'verify_center'
        elif current == 'verify_center':
            decision = blocks.verify_center(context, {})
            next_step = 'publish'
        elif current == 'publish':
            decision = blocks.publish(context, {'record': 'calibration'})
            next_step = None
        else:
            raise ValueError(f"Unknown plate workflow step: {current}")
        if decision.status != "done" or next_step is None:
            return decision
        if decision.memory_writes:
            raise ValueError("Only the final plate publish step may commit shared memory")
        state = decision.domain_state
        state["workflow_step"] = next_step
        state["phase"] = "start"
        state.pop("_sequence", None)
        # A receipt belongs to the operation that requested it, not its successor.
        context = replace(context, domain_state=state, observation=None)
    raise ValueError("Plate workflow exceeded its internal step budget")
