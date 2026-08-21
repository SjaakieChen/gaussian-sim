# autofocus_prototype

Historical manual-confirm hill-climb autofocus prototype UI.

**Status: standalone, simulated, and not representative of the current
autofocus UI or scan controller** -- kept only as a sandbox for the older
hill-climb experiment without touching the real machine.
Not a `SUB_` folder because it holds Python, not `.xseq` sequences -- see
`cleanroom code/python_env/cleanroom_autofocus.py` for that.

```
python "cleanroom code\autofocus_prototype\autofocus_ui.py"
```

## What it does

1. Shows the current camera frame. Its old circle/ring ROI interaction is
   intentionally retained for this historical experiment. The current
   cleanroom implementation uses a drawn box ROI.
2. **Start Autofocus** records the focus score at the current position as
   the baseline and locks the ROI.
3. **Step** moves the camera by the current step size (100 µm to start),
   retakes the image, and rescores:
   - sharper than the previous reading → keep going the same direction,
     same step size, next time.
   - not sharper → the peak was just crossed: reverse direction and halve
     the step size for the next step.

   Every step needs this explicit click — nothing moves on its own between
   clicks.
4. **Focused — stop here** ends the session. **Save session log** then
   writes the ROI and full step history to `sessions/<timestamp>.json`.

The scoring itself reuses `focus_metrics.py` from the top-level
`autofocus lab` unchanged (annulus-mask Laplacian variance / Tenengrad
around the drawn circle) — see that folder for how the metric was validated
against real captures.

## Why this stays simulated, and where the real one lives

This prototype's `camera_interface.RealCameraInterface` was deliberately
left as a `NotImplementedError` stub: at the time it was written, there was
no known-correct way to issue a real camera move from Python on this rig.
That's since been resolved by reading the real, working `.xseq` files in
`migrations/migration_v17/` — the real move is `MoveStage` on `Camera_Y`,
issued by YASE itself, with Python only computing the target and scoring
the retaken frame.

**The real, machine-targeted implementation is
`cleanroom code/python_env/cleanroom_autofocus.py`**, called from the
generated `SUB_cleanroom_manual/SUB_CleanroomAutofocus_Guarded.xseq`
(built by `tools/generate_cleanroom_yase.py`'s `autofocus_sequence()`). It
uses a box-draw ROI dialog and drives real `QueryStage`/`MoveStage`/`Grab` statements
instead of `camera_interface.SimulatedCameraInterface`.

Its algorithm has since diverged from this prototype's single-step
hill-climb: the real module runs `python_env/peak_scan.py`'s five-position
batch-scan controller instead of `hill_climb.py`'s per-step
reverse-and-halve controller. The real scan is centered on the current
Camera_Y, starts at a 400 um interval, halves the interval after an interior
peak, and expands directionally up to 500 um when the peak is outside the
window, refining down to 25 um. It moves to the unique highest measured sample
and continues automatically; tied or indeterminate results fail closed.
See that module's docstring for what's confirmed vs. what still needs a
supervised first run on the real machine (the `Camera_Y` sign convention).

This folder keeps `camera_interface.SimulatedCameraInterface` around
because it's still useful: it takes one real, already-sharp sample image (the
active `reference_data/newhead/8.1.4.PNG` capture) and applies a
synthetic Gaussian blur that grows with simulated distance from a hidden
"true focus" Z, so the whole hill-climb loop and UI can still be exercised
end-to-end here -- without a rig -- for quick UI iteration. The UI always
labels this mode `[SIMULATED]` in the title bar so it can't be mistaken for
a live reading.

## Files

- `hill_climb.py` — the step-size/direction state machine
  (`HillClimbController`), pure logic with no UI/camera/image dependency.
  Identical to `python_env/hill_climb.py`.
- `camera_interface.py` — `CameraInterface` protocol, the
  `SimulatedCameraInterface` used here, and the `RealCameraInterface` stub
  (superseded by `python_env/cleanroom_autofocus.py`'s real `QueryStage`/
  `MoveStage` calls -- kept here only as the documented reason this
  sandbox stays simulated).
- `autofocus_ui.py` — the Tkinter app tying ROI drawing, the controller,
  and the camera interface together.
- `sessions/` — saved session logs (created on first save; not committed).
