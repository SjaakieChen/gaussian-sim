# Migration V12 error: 2.4.1 zooms the side-view ball

Date recorded: 2026-08-04  
Status: corrected in root and V12 code; guarded hardware verification pending  
Severity: major / stop-work for the affected workflow  
Affected path: Ball 1 capture 2.3.1 -> camera centering -> capture 2.4.1

## Summary

Capture 2.3.1 should use only the Ball 1 **top-view ball** and the **top-view
laser rectangle**. It does not need the side-view ball, the trench top/floor,
the trench side edges, or the chip edge.

Before the correction, V12 treated 2.3.1 as a dual top-and-side capture. After
the operator submitted it, the code combined a top-view X coordinate with a
side-view Y coordinate and converted that artificial point into Camera_X and
Camera_Z moves. Capture 2.4.1 then applied its `4500 um` zoom at that
dynamically moved camera pose. The observed result was that 2.4.1 zoomed onto
the side-view ball instead of the intended top-view ball/laser region.

The software correction is implemented. Do not allow final placement until a
guarded machine trial confirms that 2.4.1 and 2.5.1 now show the intended
top-view region.

## Expected behavior

- 2.3.1 asks the operator to confirm only:
  - Ball 1 ball in the top view.
  - Laser rectangle in the top view.
- The camera-centering target for 2.4.1 is calculated entirely in the top-view
  coordinate system.
- 2.4.1 zooms into the intended top-view ball/laser region.
- Side-view ball and trench geometry from earlier side captures must not choose
  the 2.4.1 Camera_Z target.

## Original V12 behavior

### 1. Capture 2.3.1 requires the wrong roles

`python_env/cleanroom_workflow.py` defines eight required roles for 2.3.1:

```text
ball_1_gross_ball
laser_reference
chip_reference
trench_side_left
trench_side_right
ball_1_side_ball
trench_top_surface
trench_bottom_floor
```

`validate_reviewed_capture()` refuses to accept the capture unless all roles
in this list are confirmed. The same oversized list is exported to
`python_env/cleanroom_data.json`, so this is active review/validation behavior,
not only stale documentation or unused ROI data.

For the intended 2.3.1 purpose, the necessary roles are the top-view ball
(`ball_1_gross_ball` in the current naming) and top-view laser rectangle
(`laser_reference`).

### 2. The centering calculation deliberately uses the side view

`CAMERA_CENTERING_DESTINATION_BY_SOURCE` maps `2.3.1` to `2.4.1`.
`record_capture()` therefore calls `dual_view_camera_prediction()` when 2.3.1
is submitted and stores a camera-centering plan for 2.4.1.

For this path, `dual_view_camera_prediction()` calculates a top-view prediction
from the laser rectangle, but then builds the actual camera target as:

```text
predicted_ball_center_px.x = top_prediction_px.x
predicted_ball_center_px.y = side_prediction_px.y
```

The side Y depends on all three unnecessary side-view inputs:
`ball_1_side_ball`, `trench_top_surface`, and `trench_bottom_floor`.

`build_camera_centering_plan()` converts this mixed-view Y into a Camera_Z
delta. `next_camera_center_move()` returns real Camera_X and Camera_Z stage
moves. The generated YASE sequence applies those moves immediately before the
2.4.1 camera setup and zoom.

This explains the observed failure: the side view is not merely drawn in the
review UI; it actively selects the vertical camera-centering target used by
the zoom.

### 3. Reproduction with the bundled V12 2.3.1 defaults

Using the V12 role defaults and the bundled `2592 x 1944` 2.3.1 image, the
pre-fix code returned:

```text
image center Y:             972.000 px
top-view prediction Y:       71.709 px
side-view prediction Y:    1459.343 px
Y actually used by plan:   1459.343 px
resulting Camera_Z delta: -1998.649 um
```

The large separation between the top and side predictions makes the defect
unambiguous. The camera plan uses the side-view Y even though 2.4.1 is defined
as `fine_top_laser` and its stored position is named
`top_close_zoom_focus_plank`.

## Is this only a camera-focus error?

No. The original defect had two parts in executable logic:

1. **Capture-validation logic error:** 2.3.1 requires side/trench roles that
   should not be required.
2. **Camera-motion logic error:** those roles are used to calculate and command
   Camera_Z before 2.4.1 zooms.

The fixed `2.4.1` zoom value itself is not the root cause. The zoom is `4500
um`, but the workflow first moves Camera_X/Camera_Z to the mixed top-X/side-Y
target and then zooms there.

The main tower-placement geometry is separate from 2.3.1:

- Coarse X/Z and Y anchors come from 2.1.1.
- Refined Y comes from 2.2.2.
- The 2.2 -> 2.3 tower transition reads 2.1.1 and 2.2.2, not 2.3.1.
- Fine X/Z is formed from the laser rectangle captured at 2.4.1 and the
  top-view ball captured at 2.5.1.
- Final placement requires refined Y plus fine X/Z.

Therefore, the reviewed code does **not** directly feed the erroneous 2.3.1
side/trench measurements into the tower-placement formulas. This is good
separation, but it does not make the defect safe. A wrongly centered 2.4.1 can
miss or misidentify the laser rectangle; 2.5.1 also preserves the Camera_X,
Camera_Z, and zoom left by 2.4.1. If bad 2.4.1/2.5.1 observations are accepted,
they become the fine X/Z anchor used by final tower movement.

The correct conclusion is:

- The underlying final-placement formulas do not appear to contain this same
  top/side mix-up.
- The defect is still an operational logic error, not a harmless focus-only
  display problem.
- Downstream measurement and movement cannot be trusted until the required
  top-view captures are obtained and confirmed correctly.

## Likely root cause

The initial wide capture 2.1.1 intentionally supports both top and side
geometry. V12 reused that dual-view centering design for 2.3.1 -> 2.4.1 even
though this later zoom transition must remain in the top-view coordinate
system. The duplicate role list and the shared `dual_view_camera_prediction()`
branch are consistent with an incorrect reuse of the earlier capture pattern.

## Ball 2 had the same error

The pre-fix implementation was symmetric:

- 4.3.1 requires the corresponding Ball 2 top, side, and trench roles.
- `4.3.1 -> 4.4.1` uses the same mixed top-X/side-Y prediction.
- 4.4.1 applies the same `4500 um` zoom pattern.

The implemented correction therefore covers both Ball 1 and Ball 2. Both paths
remain subject to guarded hardware verification.

## Implemented correction and verification

Completed in software:

1. 2.3.1 now requires only `ball_1_gross_ball` and `laser_reference`; 4.3.1
   has the equivalent Ball 2 requirements.
2. X.3.1 -> X.4.1 centering now uses the top-view prediction's X and Y. It
   does not read a side ball or trench geometry.
3. The UI shows one TOP prediction for X.3.1 and does not run the side-trench
   detector for that capture.
4. Regression checks prove that the Camera_Z delta is calculated from the
   top-view prediction Y and that the initial X.1.1 dual-view behavior remains
   unchanged.
5. `cleanroom_data.json` and `measurement_plan.json` were regenerated in both
   the deployed root and V12 staging package. Existing YASE-resaved XSEQ files
   were left untouched because their control flow did not need to change.
6. Camera_Y remains `-45395 um` at X.4.1 and `-44996 um` at X.5.1. Zoom remains
   `4500 um` for both captures.
7. The full V12 validator, including isolated regeneration, passes.

Still required on hardware:

1. Perform a guarded, staged Ball 1 run and confirm that 2.3.1 asks only for
   the top ball and laser rectangle.
2. Confirm that 2.4.1 zooms onto the intended top-view ball/laser region.
3. Confirm that 2.5.1 retains that lateral top-view position while applying
   its existing Camera_Y focus height.
4. Repeat the same checks for 4.3.1 -> 4.4.1 -> 4.5.1 before final placement.

## Code locations reviewed

- `python_env/cleanroom_workflow.py`
  - `ROLE_SPECS`
  - `CAPTURE_SPECS`
  - `CAMERA_CENTERING_DESTINATION_BY_SOURCE`
  - `record_capture()`
  - `validate_reviewed_capture()`
  - `dual_view_camera_prediction()`
  - `build_camera_centering_plan()`
  - `next_camera_center_move()`
  - position-anchor and final-placement functions
- `python_env/cleanroom_review_ui.py`
  - side-view capture classification
  - dual-view prediction preview and submit path
- `tools/generate_cleanroom_yase.py`
  - 2.4.1 camera-centering moves applied before camera setup/zoom
- `python_env/cleanroom_data.json`
  - synchronized role requirements, defaults, camera poses, and zoom settings
- `data/standard_images/newhead/2.3.1.PNG`
- `data/standard_images/newhead/2.4.1.PNG`

This report documents the confirmed error, implemented software correction,
and automated verification. It does not claim physical machine validation.
