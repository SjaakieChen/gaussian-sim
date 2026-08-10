# Migration V14 consolidated operator requirements - 2026-08-10

## Status and authority

This document consolidates the operator's August 7 complaints, the returned
machine-run evidence, and the operator's August 10 clarifications into one
implementation specification.

This is a requirements document only. It does **not** authorize or claim any
Python, YASE, generated-XSEQ, machine-configuration, or migration-package
change. Migration V14 must not be declared ready merely because the returned
Ball 1 and Ball 2 run completed.

Implementation is to target the active `cleanroom code/` tree when the
operator later authorizes implementation. Existing migration folders are
historical snapshots and do **not** have to be kept synchronized with the
active tree, copied forward, or edited in place. Do not perform broad edits
across `migrations/migration_v*` merely to make their files match.

Migration V14 remains a valuable reference because it worked partially on the
real machine: it documents the machine-facing layout, TMPython/YASE wiring,
known statement/configuration choices, workflow structure, and behavior that
was capable of completing a Ball 1 + Ball 2 run. Treat it as evidence of what
is configured and what *kind of works*, not as proof that its geometry,
autofocus, UI behavior, naming, or every source file is correct. When V14 and
the returned machine evidence disagree with the active implementation, inspect
the exact behavior and provenance rather than synchronizing folders by
default.

The implementation must preserve the verified machine interface documented in
the repository-root `MACHINE_CONFIGURATION.md`. In particular, it must keep the
installed TMPython interpreter, `ParamIn`/`ParamOut` field names, registered
JSON statements, camera image bridge, subprocess-owned Python GUIs, stage
allowlists, finite-number checks, move-count checks, fiducial checks, velocity
checks, timeouts, controller limits, interlocks, and post-move readback checks.

The operator has explicitly changed one prior safety-interface decision: the
cleanroom workflow must contain **no YASE modal confirmation popups**. This
removes YASE confirmations; it does not remove the independent validation and
fail-closed checks listed above.

## 1. Non-negotiable movement behavior

### 1.1 Fresh-run entry

- A newly started run accepts the active tower's fresh current X/Y/Z pose. It
  must not require the tower to be within 1 um of the calibration pickup pose.
- Each ball may create its calibrated entry plan once per active run. A second
  request for the same ball in that run is rejected.
- The daily calibration offset is calculated from the trusted manual-saved
  calibration position and applied exactly once to the trusted hardcoded chip
  entry position.
- The stored coordinate provenance remains:
  - New `1.1` is the exact trusted legacy `1.1` Ball 1 calibration pose;
    Ball 1 chip entry is the trusted legacy `2.1` pose.
  - New `5.1` is the exact trusted legacy `3.1` Ball 2 calibration pose;
    Ball 2 chip entry is the trusted legacy `4.1` pose.
  - New `1.0` has the legacy `1.0` purpose: the Ball 1 approach position
    5000 um above new `1.1` on tower Y.
  - New `5.0` has the legacy `3.0` purpose: the Ball 2 approach position
    5000 um above new `5.1` on tower Y.
- Edited V13 workflow logic is not a correctness baseline. Only the trusted
  manual-saved position coordinates are inherited from it.
- Entry motion remains an absolute, guarded route:
  1. Move active tower Y to `offset_adjusted_entry_y + 20000 um`.
  2. Move active tower Z to `stored_entry_z + daily_offset_z`.
  3. Move active tower X to `stored_entry_x + daily_offset_x`.
  4. Move active tower Y to `stored_entry_y + daily_offset_y`.
- The fourth move is therefore exactly `-20000 um` from the planned clearance
  target. The first move is not necessarily `+20000 um` from the arbitrary
  current pose; it is the delta required to reach that absolute clearance.

### 1.2 Trench and raised-clearance meanings

- Ball diameter remains 500 um and radius remains 250 um for physical
  clearance/target geometry.
- A requested 700 um clearance above the trench applies to the nearest ball
  surface. The center is therefore 950 um above the trench top.
- In the signed `side_y_down` frame, above the surface is negative, so that
  center target is `-(700 + 250) = -950 um`.
- Because machine Y increases upward while `side_y_down` increases downward,
  the later `-950 um` machine-Y final motion is the downward motion from the
  raised position to the final target plane.
- Ball 2's fine side target is a **150 um surface gap to the right of the laser
  rectangle**. With a 250 um ball radius, the desired ball center is 400 um to
  the right of the referenced rectangle edge. The radius is permitted in this
  clearance formula; it must not be used as a pixel-scale reference once a
  fine rectangle measurement exists.

## 2. Remove every YASE modal popup

- Remove every generated `DisplayExtdSelectionDialog` from all cleanroom YASE
  files, including:
  - calibrated entry moves;
  - tower transitions;
  - returned Camera_X/Camera_Z recentering moves;
  - final placement;
  - manual calibration-clearance movers;
  - autofocus movement.
- Do not replace the per-axis dialogs with a per-transition dialog. There are
  to be zero YASE motion-confirmation modals.
- Python review/autofocus windows are not YASE modals and remain available.
- An operator still deliberately starts the appropriate YASE sequence. After
  it starts, validated movements execute without modal YASE confirmation.
- Invalid schema, unexpected action, wrong stage, wrong move count, non-finite
  target, out-of-limit target, missing fiducial, timeout, controller error,
  stale evidence, or failed post-move readback must still stop the sequence.
- Status and error logging may remain, provided it does not create a YASE modal
  popup.

## 3. New workflow position naming

### 3.1 Naming rule

Canonical workflow identifiers use `x.y.z`:

- `x` changes when the workflow's purpose changes.
- `y` changes for each meaningful completed tower-pose transition within that
  purpose. The internal safe axis sequence of one transition does not create a
  new `y` for every individual axis.
- `z` changes for camera-only positioning, zoom, focus, or image-acquisition
  states while the tower remains at the same `x.y` pose.
- `z = 0` is reserved for motion-only/manual states with no review capture.
- Retakes are revisions of the same canonical capture, not new position IDs.
- Variable-length autofocus samples are child evidence records of the active
  `x.y.z` focus operation, with explicit window and sample indices. They do not
  force later fixed workflow captures to be renumbered.

### 3.2 Canonical phase allocation

| x | Purpose |
|---:|---|
| 1 | Ball 1 calibration and calibrated transfer toward the chip |
| 2 | Ball 1 coarse dual view and tower movement to the chip edge/trench |
| 3 | Ball 1 fine side view |
| 4 | Ball 1 fine top view |
| 5 | Ball 2 calibration and calibrated transfer toward the chip |
| 6 | Ball 2 coarse dual view and tower movement to the chip edge/trench |
| 7 | Ball 2 fine side view |
| 8 | Ball 2 fine top view |
| 9 | Shared final placement and run completion |

### 3.3 Required canonical steps

| New ID | Meaning | Legacy source/rough equivalent |
|---|---|---|
| `1.0` | Manual Ball 1 calibration-clearance approach, tower Y = new `1.1` Y + 5000 um | legacy `1.0` purpose |
| `1.1.1` | Record Ball 1 calibration at the exact new `1.1` pose | exact legacy `1.1` calibration pose |
| `1.2.0` | Ball 1 calibrated entry transition to the chip | legacy entry toward `2.1` |
| `2.1.1` | Ball 1 coarse dual-view capture | legacy `2.1.1` |
| `2.2.0` | Ball 1 coarse tower move to trench/chip edge | legacy `2.1_to_2.2` |
| `2.2.1` | Ball 1 wide side visual confirmation | legacy `2.2.1` |
| `3.1.1` | Ball 1 intermediate/half-zoom side capture | legacy `2.2.2` |
| `3.1.2` | Ball 1 refined side geometry capture | legacy `2.2.3` |
| `4.1.0` | Ball 1 rise-and-clear tower transition | legacy `2.2_to_2.3` |
| `4.1.1` | Ball 1 wide top framing capture | legacy `2.3.1` |
| `4.1.2` | Ball 1 half-zoom top capture | legacy `2.3.2` |
| `4.1.3` | Ball 1 fine top rectangle capture | legacy `2.4.1` |
| `4.1.4` | Ball 1 fine top ball capture | legacy `2.5.1` |
| `5.0` | Manual Ball 2 calibration-clearance approach, tower Y = new `5.1` Y + 5000 um | legacy `3.0` purpose |
| `5.1.1` | Record Ball 2 calibration at the exact new `5.1` pose | exact legacy `3.1` calibration pose |
| `5.2.0` | Ball 2 calibrated entry transition to the chip | legacy entry toward `4.1` |
| `6.1.1` | Ball 2 coarse dual-view capture | legacy `4.1.1` |
| `6.2.0` | Ball 2 coarse tower move to trench/chip edge | legacy `4.1_to_4.2` |
| `6.2.1` | Ball 2 wide side visual confirmation | legacy `4.2.1` |
| `7.1.1` | Ball 2 intermediate/half-zoom side capture | legacy `4.2.2` |
| `7.1.2` | Ball 2 refined side geometry capture | legacy `4.2.3` |
| `8.1.0` | Ball 2 rise-and-clear tower transition | legacy `4.2_to_4.3` |
| `8.1.1` | Ball 2 wide top framing capture | legacy `4.3.1` |
| `8.1.2` | Ball 2 half-zoom top capture | legacy `4.3.2` |
| `8.1.3` | Ball 2 fine top rectangle capture | legacy `4.4.1` |
| `8.1.4` | Ball 2 fine top ball capture | legacy `4.5.1` |
| `9.1.0` | Final Ball 2 tower placement | legacy `ball_2_final` |
| `9.2.0` | Final Ball 1 tower placement | legacy `ball_1_final` |
| `9.3.0` | Record final residuals and complete the run | legacy completion stage |

The old Ball 2 manual mover name `3.0` is removed rather than retained as an
alias. The new canonical manual mover is `5.0`.

## 4. Manual calibration-clearance movers

Create two manually invoked YASE utilities:

- `SUB_CleanroomMoveToPosition_1.0.xseq` for Ball 1.
- `SUB_CleanroomMoveToPosition_5.0.xseq` for Ball 2.

The new names preserve the old position meanings while moving Ball 2 into the
new `x = 5` numbering family:

- New `1.1` is the exact legacy `1.1` Ball 1 calibration position.
- New `5.1` is the exact legacy `3.1` Ball 2 calibration position.
- New `1.0` corresponds to legacy `1.0`: the approach position defined from
  new `1.1` with `+5000 um` on the active tower Y.
- New `5.0` corresponds to legacy `3.0`: the approach position defined from
  new `5.1` with `+5000 um` on the active tower Y.
- Active tower X and Z equal the saved calibration X and Z.
- Active tower Y equals `saved_calibration_y + 5000 um`.
- Camera X/Y/Z and Zoom equal the saved calibration camera values exactly.
  The `+5000 um` adjustment applies only to the active tower Y, never to a
  camera axis.
- The utility stops 5000 um above the saved tower calibration Y. It does not
  automatically descend the final 5000 um or record calibration.
- Move the active tower to the +5000 um Y clearance before lateral tower Z/X
  motion. Move camera axes to their saved absolute targets without adding the
  tower clearance offset.
- Keep exposure/zoom associated with the trusted saved camera pose;
  illumination remains operator-controlled unless a later capture explicitly
  sets it.
- Apply the same fiducial, allowlist, limit, velocity, timeout, and readback
  guards as other machine moves, but show no YASE modal.

## 5. Seven-position centered autofocus

### 5.1 Scoring and ROI

- Keep the existing autofocus image scorer and its Tenengrad-based focus score.
- Keep the Python UI that lets the operator draw the ball circle and adjust the
  scored annulus/ring half-width.
- Lock the chosen ROI and ring width for the autofocus session.
- Initial sample spacing is `400 um` on Camera_Y.
- Maximum sample spacing is `500 um`.
- A scan decision is made only after all seven move/capture measurements have
  been collected. Do not interrupt the window with operator prompts.

### 5.2 Centered window

For center `C` and spacing `s`, score exactly seven commanded Camera_Y
move/capture targets:

```text
C - 3s, C - 2s, C - s, C, C + s, C + 2s, C + 3s
```

The scan traverses from the negative edge to the positive edge: move first to
`C - 3s`, capture/score, then make six `+s` move/captures through `C + 3s`.
At the initial `400 um` spacing the first reposition is therefore `-1200 um`.
This edge-to-edge traversal is the recorded default because it gives seven
unique move/captures with the least total travel; it must be highlighted in
the pre-move status/log and checked against Camera_Y limits before movement.

### 5.3 Peak decision

- Use the highest **measured discrete score**; do not invent an interpolated
  focus coordinate outside the measured positions.
- An in-window peak is a unique best point that is not either endpoint and has
  lower-scoring immediate neighbours.
- When an in-window peak is found:
  1. Move Camera_Y to that measured best position.
  2. Set that position as the next center.
  3. Halve the spacing.
  4. Notify the operator in the Python autofocus review UI.
  5. If the operator continues, run another centered seven-position window.
- There is no automatic minimum-spacing stop in this requirement. The operator
  ends autofocus with the Python `Focused` action after reviewing a complete
  window. Autofocus must end with Camera_Y at the chosen measured best point,
  not wherever the seventh scan capture happened.

### 5.4 Peak outside the window

- A unique best score at `C - 3s` means the peak lies in the negative
  Camera_Y direction. A unique best at `C + 3s` means it lies in the positive
  direction.
- Treat that result as an out-of-window recovery, including when it occurs
  after a smaller centered rescan around a prior peak.
- Double the spacing and cap it at `500 um`:

```text
next_spacing = min(2 * current_spacing, 500 um)
```

- `last_peak` means the most recent valid interior best position. Before any
  interior peak has existed, use the current window's starting center as the
  recovery anchor.
- From `last_peak`, scan seven points in the detected direction using offsets
  `0, 1s, 2s, 3s, 4s, 5s, 6s`, where the sign of `s` is the detected direction.
- If the directional window finds a valid interior peak, move to it and return
  to the centered, half-spacing rule.
- If its far endpoint remains best, move the recovery anchor to that endpoint
  and continue in the same direction at the current spacing, still capped at
  500 um, only after operator continuation from the Python review UI.
- Ties, multiple peaks, non-finite scores, missing images, or noisy patterns
  without one defensible peak are `uncertain`, not out-of-window. Move to the
  highest already-measured valid point if unique; otherwise make no automatic
  best-point choice. Notify the operator and fail closed or retake/rescan.

### 5.5 Operator notification and evidence

- After each seven-point analysis and best-point move, open the Python review
  UI once with all seven positions, scores, selected best, center, spacing,
  peak state (`interior`, `negative outside`, `positive outside`, or
  `uncertain`), and next proposed scan rule.
- The Python UI offers `Continue scanning`, `Focused - stop here`, and a safe
  cancel/abort action. These are Python UI actions, not YASE dialogs.
- Persist every raw frame, score, absolute Camera_Y readback, window index,
  sample index, step size, scan mode, selected peak, and operator decision.
- Query Camera_Y after each move and reject a sample whose readback does not
  match its absolute target within the configured tolerance.

### 5.6 Review-UI `Autofocus + Retake` integration

- Add an `Autofocus + Retake` button in the Python capture-review UI directly
  beside the existing blue `Retake` button.
- Show/enable the button only for review captures that contain a ball suitable
  for autofocus. Do not offer it for rectangle-only, trench-only, calibration,
  or other non-ball captures.
- Clicking the button does not submit or accept the current review and must not
  move Camera_Y immediately. It first opens the existing single-autofocus
  Python setup window using the current review image.
- That setup window must visibly show:
  - the ball image;
  - the selected/detected ball circle and its detection radius;
  - the inner and outer scored-ring boundaries around the circle;
  - the existing editable full-resolution pixel half-width for the scored
    ring/band;
  - the existing zoom/pan/reset-view controls; and
  - explicit `Start Autofocus` and `Cancel` actions.
- Seed the circle from the current accepted/selected ball detection when one is
  valid. The operator can redraw/correct the circle radius and edit the scored
  pixel width before starting.
- Only clicking `Start Autofocus` in this setup window locks the circle/ring
  settings and starts the seven-position autofocus defined above for Camera_Y
  only.
- Cancelling this initial setup window performs no motion and returns to the
  unchanged capture-review UI; it does not trigger a retake because the camera
  frame is still current.
- Autofocus must preserve Camera_X, Camera_Z, Zoom, exposure, and illumination.
  Only Camera_Y may change during the focus scan and final move to the selected
  best focus position.
- After the operator chooses `Focused - stop here`, leave Camera_Y at the
  selected measured best position and automatically perform a retake of the
  same canonical capture ID.
- The retake must use a fresh stage/settings query, a fresh camera grab, and a
  newly opened/refreshed review UI. It must not reuse the pre-autofocus image,
  detections, preview, or focus score.
- Treat the result as a retake/revision of the same workflow capture, not as a
  new tower position or a newly accepted capture. Nothing is committed to
  operational workflow memory until the fresh post-autofocus image is reviewed
  and submitted normally.
- If autofocus moves Camera_Y and is then cancelled, fails, or returns an
  uncertain result, the pre-autofocus frame is stale. Attempt a fresh retake at
  the actual resulting Camera_Y position before allowing review to continue.
  If that retake fails, disable submission and fail closed with the error in
  the Python UI/log.
- This complete action uses Python review/autofocus windows and ordinary YASE
  control flow. It must not introduce a YASE modal popup.

## 6. Side-view three-line rectangle and overhang

### 6.1 Required detected geometry

Replace the monolithic side-view rectangle requirement with three individually
identified rectangle-edge lines:

1. `laser_side_top_edge`: the upper horizontal rectangle edge.
2. `laser_side_surface_edge`: the lower horizontal rectangle edge, which is
   also the trench-surface line.
3. `laser_side_end_edge`: the vertical rectangle end edge shown by the blue
   line/red endpoint dots in the operator image.

Add one independent line:

4. `trench_left_edge_sideview`: the trench's left side-view edge, extended to
   intersect `laser_side_surface_edge`.

Automatic line detection runs when the review UI opens. The operator selects
and accepts detected lines; manual drawing remains a fallback.

### 6.2 Intersection definitions

```text
P_top       = intersection(laser_side_end_edge, laser_side_top_edge)
P_surface   = intersection(laser_side_end_edge, laser_side_surface_edge)
P_trench    = intersection(trench_left_edge_sideview,
                           extended laser_side_surface_edge)
```

- `P_top` and `P_surface` are the endpoints of the known 150 um rectangle
  height.
- The overhang segment is the surface-line segment from `P_surface` to
  `P_trench`.
- The overhang is not the rectangle's long-edge length and must never be
  inferred from that length.

### 6.3 Scale calculations

```text
side_height_scale_um_per_px = 150 um / distance(P_top, P_surface)
side_z_scale_um_per_px      = entered_overhang_um /
                              distance_along_surface(P_surface, P_trench)
```

- The 150 um edge supplies side-view height/Y scale.
- The overhang segment supplies the side-view scale/reference needed for
  Machine Z distance.
- Do not assume the vertical 150 um scale is isotropic for the horizontal
  overhang/Machine-Z direction.
- Preserve signed line directions explicitly. Derive the sign from labeled
  physical roles and the verified camera/machine mapping, never from arbitrary
  point-click order or raw image ordering.

### 6.4 Overhang UI and persistence

- The first Python review UI in each ball workflow that needs overhang opens a
  numeric field labelled `Overhang (um)` with default value `50`.
- The value must be finite and greater than zero.
- The operator may change it before accepting the refined side geometry.
- Save the accepted value with that ball's accepted refined-side capture
  revision (`3.1.2` for Ball 1, `7.1.2` for Ball 2).
- Reuse it downstream for that ball. A retake/revision of the refined geometry
  invalidates downstream distances and requires the value/geometry to be
  accepted again.
- Show both computed intersection dots and the overhang segment on the review
  overlay so the operator can verify the intended endpoints.

### 6.5 Geometry rejection

Fail closed and require correction/retake when:

- a required line is missing or duplicated ambiguously;
- a required intersection is parallel, non-finite, or outside the accepted
  image/extension policy;
- either physical calibration segment has zero or negligible pixel length;
- top/surface/end labels are inconsistent;
- `P_trench` is on the wrong directed side of `P_surface`;
- the entered overhang is invalid;
- the derived signed axes contradict the accepted physical-role convention.

## 7. Scaling precedence and Machine Z

- Coarse dual-view calculations may use the known 500 um ball diameter only
  before an appropriate fine rectangle image exists.
- Once refined side geometry is accepted, all downstream side-view physical
  distances use the three-line rectangle and overhang scales. The ball circle
  remains a measured center/target, not a scale object.
- Once a fine top rectangle is accepted, all downstream top-view Machine X/Z
  distances use its detected rectangle edges and known 500 um short edge. The
  fine top ball circle is never used to calculate um/pixel.
- Using a 250 um radius in a physical surface-clearance target is permitted and
  is distinct from using the detected ball diameter as image scale.
- Persist scale provenance with every derived distance: source capture ID and
  revision, source roles/lines, physical reference length, pixel length,
  signed axis, and final um/pixel value.
- Downstream motion must reject a coarse or ball-derived scale when a required
  refined/fine rectangle source should exist but is missing or stale.
- Fine Machine Z combines:
  1. fine top rectangle-edge scale/orientation;
  2. the refined side trench/rectangle overhang reference;
  3. fresh camera and tower readbacks;
  4. the measured ball center as a position only.

## 8. Required UI and role cleanup

### 8.1 Button behavior

- Accepted selected ROI/detected shape action: green.
- Retake: blue.
- Add `Autofocus + Retake` directly beside `Retake` on ball-review steps. It
  runs Camera_Y autofocus, moves to the measured best focus, and then takes a
  fresh image for the same review step.
- Cancel: red and spatially separated from acceptance/retake.
- Remove `Detect in saved ROI`/`Detect` because detection is automatic.
- Remove `Run ROI detection`/`Run ROI`.
- Automatic detection runs for the current role/ROI when the UI opens or the
  role changes.
- Pressing/selecting hand-draw mode again must not erase already placed line or
  rectangle points. Only explicit clear, cancel, role change, capture change,
  or retake may discard an incomplete drawing.

### 8.2 Minimum required roles after cleanup

Only require a role when its accepted measurement has an operational
downstream consumer.

| New capture | Required roles/data |
|---|---|
| `2.1.1` | Ball 1 gross top center, top laser reference, chip reference, Ball 1 relevant trench wall only, Ball 1 side center, side top/surface/end lines |
| `6.1.1` | Ball 2 gross top center, top laser reference, chip reference, Ball 2 relevant trench wall only, Ball 2 side center, side top/surface/end lines |
| `2.2.1`, `6.2.1` | No mandatory drawn measurement roles; retain only the wide visual-confirmation image if that review step remains useful |
| `3.1.1`, `7.1.1` | Side ball center and only the rectangle-edge lines needed for camera recenter/scale; no trench-bottom line |
| `3.1.2`, `7.1.2` | Side ball center, side top/surface/end lines, trench-left side-view edge, editable overhang value |
| `4.1.1`, `4.1.2`, `8.1.1`, `8.1.2` | Top rectangle edges needed for camera framing; do not require a gross-ball circle solely to draw a ball-shaped preview |
| `4.1.3`, `8.1.3` | Fine top rectangle edges only |
| `4.1.4`, `8.1.4` | Fine top ball center/circle only; circle is position/ROI, not scale |

Specific removals:

- Remove `trench_bottom_floor` from all required-role sets. Its former
  direction-only purpose is replaced by explicitly labeled rectangle and
  trench lines.
- Remove the opposite, unused top-view trench wall from each coarse capture:
  Ball 1 needs its placement wall only; Ball 2 needs its placement wall only.
- Remove all three mandatory shapes from the wide side-confirm captures because
  the current dataflow does not consume them.
- Replace `laser_rectangle_sideview` as one four-corner object with the three
  labeled side line roles.
- Remove top gross-ball roles from camera-only top-framing captures when they
  are used only to size a preview marker.
- Keep a role if subsequent movement, scale, anchor, evidence validation, or
  operator-requested geometry actually consumes it.

## 9. Camera-only previews and freshness

- A preview for a camera-only recenter/zoom must be visibly labelled and drawn
  as camera/frame movement. It must not use a ball-position target symbol that
  implies the tower or ball will move.
- Preserve the useful prediction of where the feature will appear after the
  camera move, but distinguish `predicted feature in next camera frame` from a
  physical ball target.
- Bind every preview to the exact image hash, capture revision, camera
  readbacks, zoom, and accepted roles used to calculate it.
- Clear/recompute the preview whenever the image, camera pose, zoom, ROI,
  accepted shape, or capture revision changes.
- Never present a stale preview as representative of the current camera frame.

## 10. Ball 2 fine-top 40-pixel framing correction

- Apply this correction to Ball 2 fine-top framing only.
- After the normal camera centering/zoom calculation for `8.1.3` is complete,
  add one extra camera-up move equal to 40 image pixels converted to um using
  the accepted top rectangle scale from `8.1.2`.
- Express the correction in image space first, then convert it through the same
  verified Camera_Z sign convention used by camera centering. Do not hardcode a
  micrometre value.
- The intended image effect is to shift the scene downward by 40 pixels so the
  complete laser rectangle top edge and the ball/target region are both in
  view.
- Camera_X is unchanged by this correction.
- Preserve the corrected Camera_X/Camera_Z/Zoom pose through both `8.1.3` and
  `8.1.4`, apart from the planned Camera_Y focus change.
- Reject the move if the source rectangle scale is missing, stale, non-finite,
  or not derived from the accepted rectangle edges.

## 11. Black-feature camera settings

- Whenever the operational measurement being accepted is a black
  rectangle/trench feature, use:

```text
Illu_Coax = 0.2
exposure  = 200000
```

- Apply these settings to the side/top rectangle and trench-edge measurement
  captures that actually produce geometry.
- Do not blindly apply them to ball-only focus/center captures; those retain
  their separately validated ball imaging settings.
- Record actual settings and readbacks with each accepted capture so a scale is
  never reused across an unrecorded optics/settings change.

## 12. Data and failure contracts

- Python continues to propose/describe measurements and targets. YASE remains
  responsible for machine-side field extraction, stage allowlisting, limits,
  interlocks, moves, waits, and readbacks.
- Removing modals does not permit a malformed or stale Python response to
  proceed.
- Every run-scoped record carries the active run ID and source capture
  revisions.
- Retaking or revising a source capture invalidates all dependent camera plans,
  geometry, anchors, autofocus conclusions, transition plans, readiness, and
  final placement evidence.
- Persist both physical values and provenance. Do not persist only a final
  delta with no way to identify its image, lines, scale, or sign convention.
- Keep the returned August 7 run and complaint files immutable as evidence.

## 13. Acceptance tests before V14 approval

### 13.1 Static/YASE checks

- Generated cleanroom XSEQ files contain zero
  `DisplayExtdSelectionDialog` statements.
- No forbidden/nonexistent interpreter names, path tokens, TMPython parameter
  names, modules, classes, or YASE statements are introduced.
- Every machine move retains allowlist, finite target, bounds, velocity,
  fiducial, timeout, action/move-count, and post-move readback validation.
- New canonical names are consistent across Python specs, generator output,
  evidence paths, documentation, invalidation logic, and tests. No active
  `3.0` Ball 2 manual-move alias remains.

### 13.2 Autofocus tests

- Verify exact seven targets around a center at 400 um spacing.
- Verify analysis happens only after seven valid move/captures.
- Interior peaks at each of the five non-endpoint positions move to the exact
  measured point and halve spacing.
- Peaks at either endpoint select the correct direction, double spacing, and
  cap it at 500 um.
- A peak outside a smaller rescan restarts from the recorded `last_peak` in the
  correct direction.
- Directional windows recover to centered half-spacing scans when an interior
  peak is found.
- Ties, flat scores, multiple maxima, missing images, non-finite scores, stale
  state, limit violations, and readback mismatches fail closed.
- `Focused` always leaves Camera_Y at the chosen measured best position.
- Ring-width changes affect scoring and are saved with autofocus evidence.
- The review-UI `Autofocus + Retake` button appears only for eligible ball
  captures and is positioned beside `Retake`.
- Clicking it first opens the existing single-autofocus setup UI with the ball,
  detected/editable circle radius, scored-ring overlay, and editable pixel
  half-width; no motion occurs until `Start Autofocus` is pressed.
- Cancelling the setup UI returns to the unchanged current review with no
  movement or retake.
- Starting it does not submit the current capture, changes only Camera_Y,
  finishes at the selected measured best position, and automatically retakes
  the same canonical capture.
- The post-autofocus review uses a fresh image/readback and contains no stale
  detections or preview from the pre-autofocus frame.
- Cancellation, uncertain focus, autofocus failure, or retake failure after
  Camera_Y movement cannot leave the stale pre-autofocus image submittable.

### 13.3 Geometry and role tests

- Test the four-line intersection geometry with synthetic normal, rotated,
  mirrored, noisy, nearly parallel, missing-line, and wrong-side cases.
- Verify the two red-dot rectangle endpoints produce the 150 um height scale.
- Verify the rectangle-end-to-trench intersection segment produces the entered
  overhang scale and Machine-Z distance.
- Verify changing the input from 50 um changes only overhang-derived results
  and is recorded in provenance.
- Verify no downstream fine measurement uses detected ball diameter for scale.
- Verify ball radius remains available for explicit physical clearance
  formulas.
- Verify removed roles are neither required by validation nor silently read by
  a downstream calculation.
- Re-run calculations against the returned August 7 images, including the
  operator's annotated side-view geometry, without allowing image ordering to
  choose physical sign.

### 13.4 Movement and framing tests

- Verify fresh-run entry from an arbitrary current tower pose and rejection of
  a second same-run entry request.
- Verify offset-adjusted legacy `2.1`/`4.1` targets, Y/Z/X/Y ordering, absolute
  +20000 um clearance target, and exact -20000 um final descent.
- Verify Ball 2 has a 150 um rectangle-edge-to-ball-surface fine-side gap.
- Verify new `1.1`/`5.1` equal the exact legacy `1.1`/`3.1` calibration poses.
- Verify new `1.0`/`5.0` retain the legacy `1.0`/`3.0` approach meaning and
  stop with tower Y exactly 5000 um above new `1.1`/`5.1`, while tower X/Z and
  all camera axes have no added offset.
- Verify Ball 2's extra fine-top Camera_Z move is exactly the accepted
  rectangle scale times 40 pixels with the intended image direction.
- Verify the complete Ball 2 rectangle top edge and ball/target region are
  visible after the correction.
- Verify camera-only previews cannot be confused with ball/tower moves and
  cannot survive a changed frame or camera pose.

### 13.5 Commissioning boundary

Repository tests, XML parsing, image replay, and static sequence inspection are
not physical commissioning. V14's partial machine success should be used to
guide configuration and compatibility checks, but it is not approval of the
new requirements. Before the active cleanroom implementation is approved for
machine use, copy its exact reviewed deployment set to the machine,
close/reopen YASE to verify the saved on-disk sequences, confirm installed
statement/configuration compatibility, run read-only/shadow geometry checks on
fresh images, then execute a controlled machine checkout with interlocks and
limits active. Preserve the resulting source images, settings, readbacks,
JSON, generated XSEQ hashes, and run memory. Historical migration folders do
not need to be modified as part of that deployment.

## 14. Completion definition

The revised active cleanroom workflow is ready for deployment only when all
requirements above are implemented in the active tree, all repository
acceptance tests pass, generated YASE contains no modal dialogs or invented
statements, all scale provenance is rectangle/overhang based after fine
acquisition, and a new machine run confirms the motion, focus, geometry, UI,
framing, and evidence behavior. Byte consistency with historical migration
folders is not required, and those folders do not need to be edited. The
August 7 V14 run remains a useful partially working machine reference, but it
is not approval for this revised behavior.
