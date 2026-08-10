# Cleanroom Ball Placement Workflow

This folder is a fresh implementation.  It does not import migration V10
runtime code.

Repository audit status (2026-08-07): the active Python/YASE tree is packaged
as migration V14 after local generation, XML/statement-contract checks, and
tests.  This is not a claim of machine commissioning.  The intermediate
`X.2.2`/`X.3.2` camera settings, autofocus direction, installed TMPython
package/patch, global `Sequencer.ini`, controller limits/interlocks, and the
complete guarded physical route still require supervised machine verification.

The stored 1.1, 2.1, 3.1, and 4.1 poses are trusted data from the August 4
manual-save metadata preserved under `migrations/migration_v13/migration back`.
Only those manual-save coordinates/settings are treated as authoritative; the
subsequently edited V13 workflow code is not a baseline.  Migration V14 carries
byte-identical copies of the four source metadata files and their SHA-256
hashes so the provenance check is self-contained.

The later 2.4/2.5/4.4/4.5 Camera_Y, zoom, and exposure values remain
provisional seeds for supervised tuning; they are not part of that trusted
four-record entry-pose provenance.

For the verified step-by-step map of what moves where, which memory keys are
written and read, when values are computed, and which reference shapes/edges
are used, see [`CLEANROOM_MOVEMENT_LOGIC.md`](CLEANROOM_MOVEMENT_LOGIC.md).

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

The four camera-only files do not move tower axes.

Manually-invoked utilities live apart from the vision workflow, in
`SUB_cleanroom_manual`:

1. `SUB_CleanroomManualSavePosition_ReadOnly.xseq` (independent manual archive)
2. `SUB_CleanroomMoveToPosition_1.0.xseq` (hardcoded tower+camera approach to pickup 1.0)
3. `SUB_CleanroomMoveToPosition_3.0.xseq` (hardcoded tower+camera approach to pickup 3.0)
4. `SUB_CleanroomAutofocus_Guarded.xseq` (5-step batch-scan autofocus on Camera_Y)

Only the manual saver and guarded autofocus utility are included in migration
V14. The active development tree still retains the 1.0/3.0 MoveToPosition
helpers for reference, but V14 deliberately excludes them because those two
saved poses are outside the user-approved 1.1/2.1/3.1/4.1 provenance set; do
not copy them to the machine as part of V14.

The MoveToPosition helpers raise the active tower Y by 10000 µm, move camera
and tower X/Z to the latest manual-saved 1.0 / 3.0 coords, then lower Y and set
exposure.

The autofocus circle dialog includes a scored-band control in full-resolution
pixels. Its value is the half-width of the ring sampled on both sides of the
drawn circle edge; the inner and outer rings update live. The selected width
is validated against the circle radius and then held fixed for every image in
that autofocus session.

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

The dropdown also includes `5.0 - final_position` for archiving the final
camera, tower, Zoom, exposure, illumination, and image state.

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

For Python-proposed tower moves, YASE independently checks the action/count
contract, restricts returned stage names to the active tower, and presents an
`Abort` / `Move` dialog before every move. Python-proposed Camera_X/Camera_Z
centering is restricted to exactly two fixed-stage targets and also requires a
separate confirmation for each target. All moves use absolute mode, the named
velocity, the established site axis-finish subsequence, and a timeout check.

Final placement always completes `ball_2_final` before starting
`ball_1_final`, reducing the collision risk as the two balls approach their
closely spaced optical-axis targets. Each ball still moves X, then Z, then Y,
and TestMaster waits for every axis to finish before continuing.

## Calibration Rule

Calibration is only used for the first entry move:

- Ball 1: `target = stored 2.1 + (live 1.1 - stored 1.1)`
- Ball 2: `target = stored 4.1 + (live 3.1 - stored 3.1)`

Both entries use this four-move clearance path:

1. Raise `Align_Y` to `stored 2.1/4.1 entry Y + daily Y offset + 20000 um`.
   This makes the later descent exactly `20000 um` into the offset-adjusted
   trusted entry coordinate.
2. Move `Align_Z` to the offset-adjusted `2.1` / `4.1` target.
3. Move `Align_X` to the offset-adjusted `2.1` / `4.1` target.
4. Lower `Align_Y` to the offset-adjusted `2.1` / `4.1` target.

Each `MoveStage` is followed by TestMaster's axis-finish wait and timeout
check. No maximum-distance check is added to these standard entry moves.
No later transition uses this calibration offset. Each ball can create only
one calibrated entry plan in an active run; a repeat request is rejected
instead of recreating the plan or reusing the offset. Starting a new run
clears that run-scoped entry marker.

Before creating the plan, Python also compares the active tower's fresh X/Y/Z
readback with the live pickup pose recorded during calibration. All three axes
must be within `1 um`; otherwise entry fails closed as an unknown or partially
moved start. This is why the first Y target is both a well-defined rise from
the calibrated pickup and exactly `20000 um` above the corrected entry target.

The absence of a repository-defined maximum here is deliberate: the machine's
actual axis limits and interlocks are site configuration, and this repository
does not invent substitutes. The operator must review the displayed absolute
target, and commissioning must verify controller limits/interlocks before
motion is approved.

## Side-View Rule

The side view uses raw image coordinates. The code derives its scale and
sign from the `laser_rectangle_sideview` role's lower long edge (resting on
the trench surface) and the `trench_bottom_floor` line (a signed
pixel-separation calculation), so it does not depend on which one has the
larger pixel-y. On the real machine, the rectangle's lower long edge sits
visually **below** `trench_bottom_floor` in the image (a larger pixel-y than
the floor line) -- confirmed against the real machine on 2026-07-31; see
`COMMON_MISTAKES.md` item 25.

- `machine_y_um` increases **upward** (a larger `Align_Y` value is
  physically higher) -- confirmed directly against the real machine, not
  derived from image direction.
- scale magnitude comes from the `laser_rectangle_sideview` rectangle's own
  known short edge (`150 um / detected short-edge length in pixels`) -- a
  manufactured-reference calibration, not the detected ball's radius (which
  the side view used before this was introduced) and not the trench line
  separation; both were found less reliable for *scale* specifically (see
  `COMMON_MISTAKES.md` item 25). `side_y_down_um` is positive from the
  rectangle's lower long edge toward `trench_bottom_floor` regardless of
  which one has the larger raw pixel-y. The rectangle's long-edge pixel
  length is used only internally to tell it apart from the short edge; it is
  not a distance from any reference boundary, so it is not tracked or
  exposed as an "overhang" -- there is no reference edge yet to measure one
  from.

There is no mirror ROI, mirror region, or mirror-point transform.

## Retake Rule

The review UI retake button does not grab an image itself.  It returns
`retake_requested` to YASE.  YASE then loops back through:

```text
QueryStage before grab -> Grab -> QueryStage after grab -> IMAQWriteFile -> review
```

That means a retaken image also gets fresh tower, camera, and zoom coordinates.
The camera, zoom, exposure, and illumination setup is outside the retake loop,
followed by one `500 ms` YASE `Delay` immediately before the capture-loop
label and first image grab. This gives the initial camera/light settings time
to settle. Retake jumps directly to the label, so it has no delay, issues no
movement, and changes no settings.

Submit commits the after-grab pose for the exact image being reviewed; it does
not issue a third `QueryStage` at the later button-click time. If the operator
jogs a camera or tower axis while the review window is open, they must choose
Retake so YASE queries the new pose and grabs the image that will be submitted.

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
- `2.2.3` / `4.2.3` (the final side zoom, reached via the intermediate
  `2.2.2` / `4.2.2` zoom) promotes Y to the refined side anchor.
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
accepted capture.

Both the side and top branches now zoom in over **two** camera-centering
hops instead of one, so an operator can recognize-and-recenter at an
intermediate zoom before committing to the final zoom -- a single large jump
from the wide view amplified small measurement errors. `2.2.2`/`4.2.2` and
`2.3.2`/`4.3.2` are the new intermediate captures; `2.2.3`/`4.2.3` and
`2.4.1`/`4.4.1` are unchanged in role as the final zoom of each branch (only
`2.4.1`/`4.4.1`'s camera-centering *source* moved, from `2.3.1`/`4.3.1`
directly to the new `2.3.2`/`4.3.2`).

`2.2.1` and `4.2.1` deliberately have no pink next-position marker and close
on the first valid Submit. Their next workflow action changes only the camera
position/zoom for the intermediate `2.2.2` / `4.2.2`; the ball-movement
preview (about to rise out of the trench) is shown on the *final* side
capture (`2.2.3` / `4.2.3`) immediately before the actual tower transition.

- `2.1.1 -> 2.2.2` and `4.1.1 -> 4.2.2` (unchanged): the unzoomed `X.2.1`
  confirmation uses the top marker's image X and the side marker's image Y.
  It keeps its stored wide camera position; the remembered lateral target is
  applied once as the last setup step before the intermediate `X.2.2` side
  zoom.
- `2.2.2 -> 2.2.3` and `4.2.2 -> 4.2.3` (new): `X.2.2` requires only the side
  ball and the `laser_rectangle_sideview`/`trench_bottom_floor` roles -- it
  has no top-view information to derive a geometric target from, so it simply
  recenters the camera on the side ball's own just-detected pixel position.
  The scale is isotropic, taken from the same `laser_rectangle_sideview`
  short-edge calibration used for the Y-anchor (150 um / detected pixel
  height), applied to both Camera_X and Camera_Z.
- `2.3.1 -> 2.3.2` and `4.3.1 -> 4.3.2` (new), then `2.3.2 -> 2.4.1` and
  `4.3.2 -> 4.4.1` (source changed from `X.3.1`): both hops reuse the same
  top-view formula. `X.3.1`/`X.3.2` require only the top-view ball and
  top-view laser rectangle. Each displays one TOP marker and uses that
  marker's image X **and image Y**; side-ball and trench roles cannot affect
  or block this fine-top camera plan. The remembered target is applied once
  before each zoom. `X.5.1` preserves the live Camera_X, Camera_Z, and Zoom
  left by `X.4.1`, including any operator lateral/focus adjustment, but moves
  Camera_Y once to `-44196.75 um`. It then applies exposure.

The configured camera heights and zooms are:

| Capture | Ball 1 Camera_Y | Ball 2 Camera_Y | Zoom behavior |
|---|---:|---:|---|
| Initial wide `2.1.1` / `4.1.1` | `-45495.75` | `-45996.75` | `0` |
| Side wide `2.2.1` / `4.2.1` | `-45996.0` | `-45996.0` | `0` |
| Side intermediate `2.2.2` / `4.2.2` | `-47798.0` | `-47798.0` | command `2000` (provisional) |
| Side refined `2.2.3` / `4.2.3` | `-47798.0` | `-47798.0` | command `4500` |
| Laser-clear wide `2.3.1` / `4.3.1` | `-45095.0` | `-45095.0` | `0` |
| Top half zoom `2.3.2` / `4.3.2` | `-44997.0` | `-44997.0` | command `2000` (provisional) |
| Fine rectangle `2.4.1` / `4.4.1` | `-44997.0` | `-44997.0` | command `4000` |
| Fine ball `2.5.1` / `4.5.1` | `-44196.75` | `-44196.75` | inherit `4000`; no Zoom move |

Both refined side captures (`2.2.3` and `4.2.3`) use the shared exposure
`101010`. The two intermediate captures (`2.2.2`/`4.2.2` and `2.3.2`/`4.3.2`)
share a provisional exposure of `10990` (the baseline unzoomed default) --
**no real hardware measurement exists yet at this zoom level**; both the
Camera_Y and exposure values for these four captures need on-machine
re-tuning once they are first exercised for real. The exposure is applied
once during capture setup, before the retake loop; Retake does not reapply
it or change any other setting.

The image center is `(width/2, height/2)`. Pixel offsets are converted to
camera motion as follows:

```text
target Camera_X = source-image Camera_X + (predicted_x - center_x) * x_um_per_px
target Camera_Z = source-image Camera_Z + (center_y - predicted_y) * z_um_per_px
```

For the initial side-zoom entry, X comes from the top view and Z comes from
the side view. For the side-recenter hop, both coordinates and both scales
come from the side ball's own detected position and the side laser-rectangle
scale. For the top-view hops, both coordinates and both scales come from the
top-view laser frame.

The target is anchored to the camera pose recorded for the exact accepted
source image. A later manual camera jog changes only the fresh move delta; it
does not rebase or double-count the remembered absolute target. Re-recording
the source capture replaces its prediction and target. Camera_Y remains
capture-specific; no height/zoom lookup table is implemented yet. The
intermediate side/top-half captures (`X.2.2`/`X.3.2`) use `2000 um`
(provisional); the refined side capture (`X.2.3`) uses `4500 um`; the fine
rectangle and fine ball captures (`X.4.1`/`X.5.1`) use `4000 um`. `X.5.1`
inherits the live Camera_X, Camera_Z, and Zoom, then applies only its stored
Camera_Y. The complete setup remains outside the retake loop, so Retake still
moves nothing and changes no setting.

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

Regenerate the YASE files and `python_env/cleanroom_data.json` with:

```powershell
.\.venv\Scripts\python.exe "cleanroom code\tools\generate_cleanroom_yase.py"
```

Run the focused validation with:

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_cleanroom_workflow.py -q
```

## Local Review UI Demo

Open the review UI on the copied standard images with:

```powershell
.\.venv\Scripts\python.exe -B "cleanroom code\tools\demo_cleanroom_review_ui.py" --capture-id 2.1.1
```

The UI has two explicit input modes:

- `ROI detection`: draw or reuse a role ROI, select a detected shape, then confirm it.
- `Hand-draw shape`: draw the role shape directly. Circle drawing starts at the circle center and drags to the edge.

The role dropdown uses operator labels such as `Ball 1 ball - SIDE view` while
the saved JSON still uses the exact role key expected by the workflow.  Use the
`+`, `-`, and `Fit` view controls, mouse-wheel zoom, and right/middle drag to
pan around the image.

## Root Role Setter

The default role-setter flow reads accepted raw images from the same relative
evidence location used on the machine:

```text
python_env/log/cleanroom_run_evidence/<run_id>/
```

List the discovered runs or start the graphical run chooser:

```powershell
.\.venv\Scripts\python.exe -B "cleanroom code\tools\cleanroom_role_setter.py" --list
.\.venv\Scripts\python.exe -B "cleanroom code\tools\cleanroom_role_setter.py"
```

The first window asks which run to use. The role-setter window then provides a
capture dropdown containing every readable, SHA-256-verified latest capture in
that run. It reconstructs each local
`captures/<capture_id>/revision_###/raw_image.bmp` path instead of using stale
absolute machine paths stored in the manifest. Corrupt or incomplete captures
are reported and excluded.

For each role, draw the new ROI. Detection runs immediately and the
highest-scoring compatible shape in that ROI is shown in pink only as a check
that the ROI contains the intended object. The detected shape is not confirmed
or saved. Repeat for every role and click `Save this capture's ROIs`. That
capture is written immediately while the window remains open for another
capture. Switching captures or finishing prompts before discarding unsaved ROI
changes.

Only the saved ROI is written to
`reference_data/vision_role_defaults.json` and synchronized into
`python_env/cleanroom_data.json`. In later real reviews, selecting a role
automatically detects inside its saved grey ROI and preselects the most
promising compatible shape for operator confirmation at that later capture.
Each saved ROI also records the non-operational source run ID, capture ID,
revision, and raw-image SHA-256 for auditing.
The role setter is
offline: it does not read or write operational run memory, query TestMaster, or
move a stage. It does not read or modify archived migration folders.

Use `--run-id` to bypass the chooser, `--capture-id` to choose the first capture,
or `--evidence-root` to inspect another machine-style evidence root. To use a
single image without a run archive, pass its exact path; this retains the
legacy one-capture mode without run provenance:

```powershell
.\.venv\Scripts\python.exe -B "cleanroom code\tools\cleanroom_role_setter.py" --capture-id 2.1.1 --image-path "C:\path\to\image.bmp"
```

## Cleanroom Preflight

Run the read-only deployment checks before copying or running on the machine:

```powershell
.\.venv\Scripts\python.exe -B "cleanroom code\python_env\cleanroom_preflight_check.py"
```

On the machine venv, include the TMPython vendor-package check:

```powershell
.\.venv\Scripts\python.exe -B cleanroom_preflight_check.py --require-tmpython --require-yase-json-statements
```

If the preflight reports `tmpython_stdout_safety` as unsafe, run:

```powershell
.\.venv\Scripts\python.exe patch_tmpython_stdout.py
```

Then restart TestMaster so the patched TMPython adapter is loaded.
