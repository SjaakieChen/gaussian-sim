# Autofocus Prototype

Historical manual-confirm hill-climb autofocus UI.

**Status: standalone, simulated, and not representative of the current
autofocus UI or scan controller.** It remains only as a sandbox for the older
hill-climb experiment. The active machine-facing implementation is
`../python_env/cleanroom_autofocus.py`.

```powershell
python "cleanroom code\autofocus_prototype\autofocus_ui.py"
```

## Prototype behavior

1. It displays a camera frame and keeps the old circle/ring ROI interaction.
   The active cleanroom UI uses a drawn box ROI.
2. **Start Autofocus** records the current focus score and locks the ROI.
3. Each explicit **Step** moves the simulated camera by the current step size
   (100 um initially), reacquires, and rescores. Improvement continues in the
   same direction; a worse score reverses direction and halves the next step.
4. **Focused -- stop here** ends the session. **Save session log** writes the
   ROI and step history to `sessions/<timestamp>.json`.

Scoring reuses `focus_metrics.py` from the top-level `autofocus lab`: an
annulus-mask Laplacian-variance/Tenengrad measure around the drawn circle.

## Boundary from the active autofocus

`camera_interface.RealCameraInterface` intentionally remains a
`NotImplementedError` stub. This prototype never moves the rig. The active
generated `SUB_cleanroom_manual/SUB_CleanroomAutofocus_Guarded.xseq` issues
YASE `QueryStage`, `MoveStage`, and `Grab` statements for `Camera_Y`; Python
only computes targets and scores reacquired frames.

The active controller in `../python_env/peak_scan.py` uses a five-position
batch scan, not this prototype's single-step reverse-and-halve loop. It starts
with a 400 um interval, refines after an interior peak, can expand directionally
up to 500 um, and stops refining at 25 um. A tied or indeterminate result fails
closed. Camera-Y sign and physical focus behavior still require supervised
machine commissioning.

The simulator uses a real sharp sample image and applies synthetic Gaussian
blur with distance from a hidden focus point. Its title always includes
`[SIMULATED]`.

## Files

- `hill_climb.py`: pure step-size/direction state machine.
- `camera_interface.py`: interface, simulator, and deliberately unimplemented
  real-camera stub.
- `autofocus_ui.py`: Tk UI joining ROI drawing, controller, and simulator.
- `sessions/`: locally saved logs, created on first save and not committed.
