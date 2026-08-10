# Cleanroom Ball Placement Workflow

This folder is a fresh implementation.  It does not import migration V10
runtime code.

## Operator Entry Points

Run these top-level YASE files from `SUB_cleanroom_vision_workflow`:

1. `SUB_CleanroomStartRun_ReadOnly.xseq`
2. `SUB_CleanroomCalibrateBall1_At_1.1_ReadOnly.xseq`
3. `SUB_CleanroomCalibrateBall2_At_3.1_ReadOnly.xseq`
4. `SUB_CleanroomCameraOnly_To_1.1.xseq`
5. `SUB_CleanroomCameraOnly_To_2.1.xseq`
6. `SUB_CleanroomCameraOnly_To_3.1.xseq`
7. `SUB_CleanroomCameraOnly_To_4.1.xseq`
8. `SUB_CleanroomBall1Workflow_Guarded.xseq`
9. `SUB_CleanroomBall2Workflow_Guarded.xseq`
10. `SUB_CleanroomFinalPlacement_BothBalls_Guarded.xseq`
11. `SUB_CleanroomManualSavePosition_ReadOnly.xseq` (independent manual archive)

The four camera-only files do not move tower axes.

## Independent Manual Position Save

`SUB_CleanroomManualSavePosition_ReadOnly.xseq` is the self-contained port of
the V10 manual saver. It may be run independently and does not require or
modify an active cleanroom run, calibration, anchors, plans, or operational
memory.

It checks that the stages are fiducialed, queries Camera X/Y/Z, both towers'
X/Y/Z, Zoom, exposure, and all three illumination readbacks, then grabs one
`CAM_12` image. The Python popup previews that image and asks for one of the
standard position/capture labels. Save writes the exact image and a metadata
sidecar under:

```text
python_env/log/manual_saved_position_images/<label>/copy_###_<timestamp>/
```

The source and saved image SHA-256 hashes must match. The sequence contains no
`MoveStage` or `SetAnalogOut`; it does not change camera or tower positions,
Zoom, exposure, or illumination. "Read-only" refers to machine state—the tool
does write the requested archive and diagnostic JSON files. Cancel writes no
archive record.

## Run Rule

Run `SUB_CleanroomStartRun_ReadOnly.xseq` before either ball workflow. It
creates and displays a new UUID-based run ID. Ball 1 and ball 2 may then run
in either order under that same active run. Starting another run preserves
calibrations but abandons and clears every prior capture, camera plan,
transition, anchor, workflow status, and capture-history record.

Every operational object carries the active run ID, and every command that
can return a motion target rejects missing, completed, or mismatched run
state. Capture-revision checks remain in force as a second stale-data guard.
Final placement requires both workflow-ready snapshots to match the latest
accepted capture revisions in the active run. Successful final diagnostics
are recorded before the run is marked completed; completed runs cannot drive
another move. Legacy schema memory can contribute calibration records only,
and only when Start Run converts it into a clean current-schema run.

## Calibration Rule

Calibration is only used for the first entry move:

- Ball 1: `target = stored 2.1 + (live 1.1 - stored 1.1)`
- Ball 2: `target = stored 4.1 + (live 3.1 - stored 3.1)`

No later transition uses this calibration offset.

## Side-View Rule

The side view uses raw image coordinates. The code derives its scale and
sign from whichever `trench_top_surface`/`trench_bottom_floor` lines are
actually drawn (a signed pixel-separation calculation), so it does not
depend on which line has the larger pixel-y. On the real machine,
`trench_top_surface` sits visually **below** `trench_bottom_floor` in the
image (a larger pixel-y than the floor line) -- confirmed against the real
machine on 2026-07-31; see `COMMON_MISTAKES.md` item 25.

- `machine_y_um` increases **upward** (a larger `Align_Y` value is
  physically higher) -- confirmed directly against the real machine, not
  derived from image direction.
- scale magnitude comes from the reviewed ball diameter (`500 um / detected
  ball diameter in pixels`); the two trench lines establish only the physical
  direction. `side_y_down_um` is positive from `trench_top_surface` toward
  `trench_bottom_floor` regardless of which line has the larger raw pixel-y.

There is no mirror ROI, mirror region, or mirror-point transform.

## Retake Rule

The review UI retake button does not grab an image itself.  It returns
`retake_requested` to YASE.  YASE then loops back through:

```text
QueryStage before grab -> Grab -> QueryStage after grab -> IMAQWriteFile -> review
```

That means a retaken image also gets fresh tower, camera, and zoom coordinates.
The camera, zoom, exposure, and illumination setup is outside the retake loop,
so a retake issues no movement and changes no settings.

Submit commits the after-grab pose for the exact image being reviewed; it does
not issue a third `QueryStage` at the later button-click time. This deliberately
keeps the saved coordinates synchronized with the accepted image. Do not jog a
camera or tower axis while its review window is open.

## Illumination Rule

The first capture of each independently runnable guarded ball workflow
(`2.1.1` and `4.1.1`) sets `Illu_Coax`, `Illu_1`, and `Illu_2` to `0.9`.
Later captures do not read, validate, or command those illumination lines;
the operator may adjust them manually. Exposure and camera/zoom positioning
remain per-capture setup operations and execute once, before the retake loop.
The standalone `SUB_CleanroomCameraOnly_To_*` entry points also leave all
three illumination lines untouched.

## Position Anchor Rule

Every anchor combines a reviewed image measurement with the raw tower pose
queried for that exact image. Current physical coordinates are always
recomputed from the active anchor and a fresh `QueryStage`, so manual tower
motion after the image is included once rather than ignored or added twice.
Both coarse and fine top anchors use the laser rectangle's right short edge
as X=0 and its short-axis center as Z=0; promotion changes precision only.

- `2.1.1` / `4.1.1` creates coarse X/Z and coarse side-Y anchors.
- `2.2.2` / `4.2.2` promotes Y to the refined side anchor.
- `2.4.1 + 2.5.1` / `4.4.1 + 4.5.1` promotes X/Z to the fine top anchor.

Memory retains the valid coarse candidate as a fallback while making the
more precise candidate active. Re-recording a fine source invalidates only
the dependent fine candidate; final placement still fails closed unless the
active anchors are refined Y and fine X/Z.

## Prediction-Centered Camera Rule

The real review UI uses a two-step submit for captures with a pink movement
preview. The first click calculates and displays the same pink marker(s) as
the local demo. The second click (`Confirm submit`) accepts that prediction
and immediately stores an absolute Camera_X/Camera_Z target alongside the
accepted capture:

- `2.1.1 -> 2.2.2` and `4.1.1 -> 4.2.2`: the unzoomed `X.2.1` confirmation
  uses the top marker's image X and the side marker's image Y. It keeps its
  stored wide camera position; the remembered lateral target is applied once
  as the last setup step before the `X.2.2` side zoom.
- `2.3.1 -> 2.4.1` and `4.3.1 -> 4.4.1`: `X.3.1` requires only the top-view
  ball and top-view laser rectangle. It displays one TOP marker and uses that
  marker's image X **and image Y**; side-ball and trench roles cannot affect or
  block this fine-top camera plan. The remembered target is applied once
  before the fine-top zoom. `X.5.1` preserves the live Camera_X, Camera_Z, and
  Zoom left by `X.4.1`, including any operator lateral/focus adjustment, but
  moves Camera_Y once to `-44996 um`. It then applies exposure.

The configured camera heights and zooms are:

| Capture | Ball 1 Camera_Y | Ball 2 Camera_Y | Zoom behavior |
|---|---:|---:|---|
| Initial wide `2.1.1` / `4.1.1` | `-45996.0` | `-45996.75` | `0` |
| Side wide `2.2.1` / `4.2.1` | `-45996.0` | `-45996.0` | `0` |
| Side refined `2.2.2` / `4.2.2` | `-47597.0` | `-47597.0` | command `4500` |
| Laser-clear wide `2.3.1` / `4.3.1` | `-45996.0` | `-45996.0` | `0` |
| Fine rectangle `2.4.1` / `4.4.1` | `-45395.0` | `-45395.0` | command `4500` |
| Fine ball `2.5.1` / `4.5.1` | `-44996.0` | `-44996.0` | inherit `4500`; no Zoom move |

The image center is `(width/2, height/2)`. Pixel offsets are converted to
camera motion as follows:

```text
target Camera_X = source-image Camera_X + (predicted_x - center_x) * x_um_per_px
target Camera_Z = source-image Camera_Z + (center_y - predicted_y) * z_um_per_px
```

For the initial side-zoom entry, X comes from the top view and Z comes from
the side view. For the later fine-top zoom, both coordinates and both scales
come from the top-view laser frame.

The target is anchored to the camera pose recorded for the exact accepted
source image. A later manual camera jog changes only the fresh move delta; it
does not rebase or double-count the remembered absolute target. Re-recording
the source capture replaces its prediction and target. Camera_Y remains
capture-specific; no height/zoom lookup table is implemented yet. Every
zoomed capture uses `4500 um`. `X.5.1` inherits the live Camera_X, Camera_Z,
and Zoom, then applies only its stored Camera_Y. The complete setup remains
outside the retake loop, so Retake still moves nothing and changes no setting.

Every cleanroom `Zoom` stage move uses an explicit per-sequence velocity of
`1000 um/s`. The sequence does not read or modify the global
`MainVelocity/VelocityZoom` value; it supplies `1000 um/s` directly through
its local Zoom velocity variable to `MoveStage`.

## Accepted-Capture Evidence

Each final accepted Submit, but never Retake, attempts to save a separate
non-operational debug bundle under:

```text
log/cleanroom_run_evidence/<run_id>/captures/<capture_id>/revision_###/
```

The bundle contains the exact copied CAM_12 BMP (`raw_image.bmp`) with source
and copy SHA-256 hashes, a full-resolution `annotated_image.png`, and
`review.json`. The annotation is rendered from the same raw-image-coordinate
overlay snapshot shown by the UI: grey defaults, ROIs, detections, confirmed
role shapes and labels, and pink predictions. The JSON includes the run,
capture, revision, timestamp, before/after camera and tower coordinates, zoom,
camera settings, role and ROI pixel coordinates, sources, and predictions. A
run-level `manifest.json` indexes both history and the latest revision of each
capture.

This archive is debug evidence only; motion and measurement code never reads
it. Operational memory is committed first and links to evidence only by run
ID, capture ID, and revision. An evidence copy, drawing, metadata, or manifest
failure is displayed as a warning while the accepted capture continues.
Operational memory or run-identity failures remain fatal.

## Regeneration

From an extracted `Python_Automation` process root, regenerate the YASE files
and `python_env/cleanroom_data.json` with the machine environment:

```powershell
.\python_env\.venv\Scripts\python.exe -B "tools\generate_cleanroom_yase.py"
```

Run the staging-package validator before deployment using the command in the
V12 `README.md`. Repository tests are deliberately not copied onto the
machine.

## Local Review UI Demo

Open the review UI on the copied standard images with:

```powershell
.\python_env\.venv\Scripts\python.exe -B "tools\demo_cleanroom_review_ui.py" --capture-id 2.1.1
```

The UI has two explicit input modes:

- `ROI detection`: draw or reuse a role ROI, select a detected shape, then confirm it.
- `Hand-draw shape`: draw the role shape directly. Circle drawing starts at the circle center and drags to the edge.

The role dropdown uses operator labels such as `Ball 1 ball - SIDE view` while
the saved JSON still uses the exact role key expected by the workflow.  Use the
`+`, `-`, and `Fit` view controls, mouse-wheel zoom, and right/middle drag to
pan around the image.

## Root Role Setter

List the available standard captures, then open one capture in the same review
UI used by the real cleanroom workflow:

```powershell
.\python_env\.venv\Scripts\python.exe -B "tools\cleanroom_role_setter.py" --list
.\python_env\.venv\Scripts\python.exe -B "tools\cleanroom_role_setter.py" --capture-id 2.1.1
```

For each role, draw the new ROI. Detection runs immediately and the
highest-scoring compatible shape in that ROI is shown in pink only as a check
that the ROI contains the intended object. The detected shape is not confirmed
or saved. Repeat for every role and click `Save role ROIs`.

Only the saved ROI is written to
`reference_data/vision_role_defaults.json` and synchronized into
`python_env/cleanroom_data.json`. In later real reviews, selecting a role
automatically detects inside its saved grey ROI and preselects the most
promising compatible shape for operator confirmation at that later capture.
The role setter is
offline: it does not read or write operational run memory, query TestMaster, or
move a stage. It does not read or modify archived migration folders.

To author defaults from another saved image, pass its exact path:

```powershell
.\python_env\.venv\Scripts\python.exe -B "tools\cleanroom_role_setter.py" --capture-id 2.1.1 --image-path "C:\path\to\image.bmp"
```

## Cleanroom Preflight

Run the read-only deployment checks before copying or running on the machine:

```powershell
.\python_env\.venv\Scripts\python.exe -B "python_env\cleanroom_preflight_check.py"
```

On the machine venv, include the TMPython vendor-package check:

```powershell
.\python_env\.venv\Scripts\python.exe -B "python_env\cleanroom_preflight_check.py" --require-tmpython --require-yase-json-statements
```

If the preflight reports `tmpython_stdout_safety` as unsafe, run:

```powershell
.\python_env\.venv\Scripts\python.exe "python_env\patch_tmpython_stdout.py"
```

Then restart TestMaster so the patched TMPython adapter is loaded.
