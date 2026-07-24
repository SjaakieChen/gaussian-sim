# V8 Position Transition Logic

This document specifies, position by position, how a machine move from one
standard position to the next is computed from the reviewed vision features
recorded at the source position. It is written before any code is added so
the algorithm can be checked before it is implemented. Chaining these moves
into an actual guarded XSEQ/Python workflow is a later step.

## Calibration is per view, not global

The top view (direct camera) and the side/mirror view use **independent**
pixel-to-um scales, calibrated from a different known physical dimension in
each, because the mirror optics are not the same as the direct top optics:

| View | Known reference | Known distance |
| --- | --- | --- |
| Top (gross, dual, fine) | short **right** edge of the reviewed laser rectangle | 500 um |
| Side (mirror) | vertical separation between `trench_top_surface` and `trench_bottom_floor` | 300 um |

Both constants already exist in `measurement_plan.json`
(`physical_constants_um.laser_rectangle_short_edge_um` and
`.trench_top_to_floor_um`) and are used the same way by the existing
`top_ball_measurement()` and `reviewed_trench_geometry()` functions in
`python_vision_geometry/v8_offset_workflow.py`. A scale computed for one view
is **never** reused for the other, and a scale computed at one zoom/capture
is never reused at a different zoom/capture (same `reuse_rule` restriction
already documented in `measurement_plan.json`).

**Divergence from existing code, called out explicitly:** the existing
`selected_rectangle_short_edge()` (in `vision_recognition_lab.py`) picks
whichever of the rectangle's two short edges has its midpoint closest to the
ball — a "ball-proximal edge" rule, used for the *fine* top view where the
ball is right next to the rectangle. The rule specified here is different:
always use the **right** short edge specifically, regardless of where the ball
is, so the calibration scale doesn't shift depending on ball position. This
needs a distinct edge-selection function (e.g. "rightmost midpoint x") rather
than reusing `selected_rectangle_short_edge()` as-is.

## Axis mapping: image pixels are not machine axes

Pixel-space and machine-space use different origins, directions, and (for
the side view) a mirror flip. Always go through this table — never assume
image x/y lines up with machine X/Y/Z directly. This mirrors
`measurement_plan.json`'s `canonical_axes` exactly:

| Image direction | Machine axis | Sign |
| --- | --- | --- |
| image right (+x) | `machine_x_um` (`Align_X`) | +1 |
| image up (-y) | `machine_z_um` (`Align_Z`) | +1 |
| image down (+y) | `machine_z_um` (`Align_Z`) | -1 |
| side/mirror vertical, mirror-corrected | `machine_y_um` (`Align_Y`) | see below |

For the side/mirror view, a raw image y-coordinate must first be corrected
for the mirror flip before it means anything physically:

```
mirror_flipped_y_px = mirror_roi.y2 - full_image_y_px
```

(this is `mirror_point_transform()`, already implemented). After that
correction, increasing `mirror_flipped_y_px` means physically **lower**
(toward the trench floor), and machine `+Y` means **up** — so a pixel-space
increase in mirror-flipped Y corresponds to a **decrease** in `machine_y_um`.
This is the same sign relationship already used by `side_mirror_y_correction()`.

## Step 1 / Step 3: day-to-day arm calibration (prerequisite for everything below)

**Not vision-based** — this is a direct machine-coordinate comparison, no
image processing, no ROI, no role to mark. It's a prerequisite step, run
once per session before any of the `2.x`/`4.x` logic below, because that
logic leans on the *absolute* `machine_positions_um` coordinates already
recorded in `standard_positions.json`, and those can drift slightly day to
day (vacuum tip wear, minor repositioning, etc.).

**Purpose:** `standard_positions.json` already has a recorded `tower_1`/
`tower_2` X/Z coordinate for the position where each ball is picked up. On a
new day, the *actual* position where the vacuum engages the ball may differ
slightly from that recorded default. Since the entire `2.x` chain (steps
`2.1`→`2.5`) relies on `tower_1`'s stored absolute coordinates, and the
entire `4.x` chain relies on `tower_2`'s, any such drift needs to be
measured once and then applied as a constant shift to every absolute target
in that chain — otherwise the stored defaults silently stop matching reality
and every subsequent absolute-coordinate move is off by the same amount.

**Reference capture (vacuum engaged = ball picked up):**

| Ball | Capture | Status |
| --- | --- | --- |
| Ball 1 | `1.1` (`pickup_b1_lowered_vacuum`) | Already has a photo (`1.1.1.PNG`); default `tower_1` = `x: -26223, z: 49998` (from `standard_positions.json`). |
| Ball 2 | `3.1` (`pickup_ball_2_vac`) | **No photo exists yet** — needs a new capture before this can be used, same situation as `2.2.2`/`4.2.2` earlier. Default `tower_2` = `x: 35746, z: -32200`. |

**X/Z only, explicitly not Y:** the height axis (`tower_1.y`/`tower_2.y`,
the vacuum-lowering height) is intentionally excluded from this drift
comparison — it's handled as its own step-specific value, not a
calibration-offset target. Only the top-plane `x`/`z` coordinates are
compared and shifted.

**Calculation:**

1. Read the controller's live `tower_1` (or `tower_2`) `x`/`z` position at
   the moment the vacuum engages — this *is* "the beginning coords" for
   today's session.
2. `offset_x_um = today_actual_tower_x_um - default_tower_x_um` (default
   from `standard_positions.json` at `1.1`/`3.1`).
3. `offset_z_um = today_actual_tower_z_um - default_tower_z_um`.

**Application:** add `(offset_x_um, offset_z_um)` to every stored absolute
`tower_1` X/Z target used throughout the `2.x` chain (or `tower_2` for the
`4.x` chain) before commanding any move to it. This is what lets `2.2`
(→ the whole rest of the `2.x` chain) and `4.2` (→ the whole rest of the
`4.x` chain) actually reach the *physically* correct position, rather than
wherever today's uncalibrated arm would otherwise land relative to the old
recorded default.

This offset is independent of, and doesn't change, any of the
vision-derived math in the `2.1 → 2.2` section below — that logic is already
self-consistent per day because it measures everything live from the
current image. This calibration step is specifically for the *stored
absolute* coordinates that the rest of the chain still depends on.

**Not implemented yet — documentation only, per instruction.** Nothing
added to the setter or any code for this section.

## 2.1 → 2.2 (ball 1). Mirrored for 4.1 → 4.2 (ball 2)

Both moves below are computed from the **one** reviewed `2.1.1` capture — it
is a dual-view image, so the top-view features and the side-view features
come from the same camera pose in the same session. Unlike
`top_ball_measurement()` (which compares two *separate* captures and must
correct for camera movement between them), no camera-compensation term is
needed here.

### Required reviewed features at 2.1.1

| Role | Shape | Used for |
| --- | --- | --- |
| `ball_1_gross_ball` | circle | current ball center, top view |
| `laser_reference` | rectangle | top-view calibration scale (500 um, right short edge) |
| `chip_reference` | line | chip edge position, top view |
| `ball_1_side_ball` | circle | current ball center, side view |
| `trench_top_surface` / `trench_bottom_floor` | line | side-view calibration scale (300 um) and floor reference |

### Step 1 — top view: move ball center to the chip edge (machine X)

1. `um_per_pixel_top = 500 / right_short_edge_length_px` (right edge of the
   reviewed `laser_reference` rectangle in this image — see the divergence
   note above).
2. `delta_px = chip_edge_x_px - ball_center_x_px` (image-x, signed).
3. `delta_machine_x_um = delta_px * um_per_pixel_top` (image-right → `+machine_x_um`,
   sign +1, no flip needed).
4. Commanded move: `Align_X` by `delta_machine_x_um`, so the ball's center
   ends up where the chip edge currently is.

### Step 2 — side view: drop the ball into the trench, 100 um clearance from the floor

This uses a **100 um** intermediate clearance, not the **50 um** final
clearance used much later at the final layout check
(`final_clearance_model_um.ball_surface_to_trench_floor_gap_um`) — this is a
deliberately looser, coarse-stage target that gets tightened at a later
position, not a contradiction of the final spec.

1. Mirror-correct the reviewed `trench_bottom_floor` line and the
   `ball_1_side_ball` circle center via `mirror_point_transform()`.
2. `um_per_pixel_side = 300 / abs(floor_flipped_y_px - top_flipped_y_px)` (same
   formula as `reviewed_trench_geometry()`).
3. `current_gap_center_to_floor_um = (floor_flipped_y_px - ball_flipped_y_px) * um_per_pixel_side`
   (positive while the ball is above the floor).
4. `current_gap_surface_to_floor_um = current_gap_center_to_floor_um - ball_radius_um`
   (`ball_radius_um` = 250, from `physical_constants_um.ball_radius_um`).
5. `required_additional_drop_um = current_gap_surface_to_floor_um - 100`
   (positive → still need to move down further; negative → already closer
   than the 100 um target and needs to come back up).
6. Commanded move: `Align_Y` by `-required_additional_drop_um` (machine `+Y`
   is up, so moving down is a negative `Align_Y` delta).

### Move ordering (safety)

Not yet decided against the physical setup, but flagging it the way
`COMMON_MISTAKES.md` item 12 already does for lateral transitions after a
raise: doing the lateral chip-edge (X) move *before* the vertical drop into
the trench (Y) — i.e. finish Step 1 while the ball is still at its current,
already-cleared height, then do Step 2 last — avoids dragging the ball
sideways while it's already lowered into the trench. This needs confirming
against the real machine before it drives any motion.

## Roles added to the setter for this chain (done)

`chip_reference`, `trench_side_left`, and `trench_side_right` are now real,
selectable roles at the coarse dual-view captures (`2.1.1`/`2.3.1`/`4.1.1`/`4.3.1`),
classified as `line` shapes in `vision_role_setter.py`'s `LINE_ROLES`. They
are vision-detected like everything else (ROI or hand-drawn), the same as
every other role — `chip_reference` is **not** a fixed/known-offset
coordinate; it's measured from the image every time, same as the ball.

## 2.2 → 2.2.2 (camera-only refine-zoom, no ball motion)

Injected between 2.2 and 2.3: while the ball stays exactly where it ended up
after 2.2's 100 um-above-chip move (no motion at all), apply `2.6`'s stored
`camera_settings` (zoom/exposure/illumination — the "side_close_focus_ball"
config, the most zoomed-in side view in the whole chain) and take a picture.
This gives a much more precise side-view image than 2.2's own coarser zoom,
at zero motion cost.

- Capture id: **`2.2.2`** (same position, second picture, different camera
  settings — following the existing `{position_id}.{picture_index}.PNG`
  naming convention). **Added to the setter** (`CAPTURE_FEATURE_ROLE_OPTIONS`,
  `CAPTURE_REVIEW_CONTEXT_LABELS`, and the trench-ruler capture set), same
  three side-view roles as `2.2.1` (`ball_1_side_ball`, `trench_top_surface`,
  `trench_bottom_floor`) — it sorts correctly between `2.2.1` and `2.3.1` in
  the picker automatically, no special-casing needed. **No image exists yet**
  at `Standard position images/v4/newhead/2.2.2.PNG` — this position hasn't
  been physically photographed on the machine yet, so selecting it in the
  setter currently shows "image not found" until that capture is taken.
- Mirrored for ball 2: `4.2.2`, using `4.6.2`'s camera settings — also added
  to the setter the same way.

**This replaces `2.2.1` as the side-view measurement basis going forward.**
From this point on (the Step 1 calculation below, and anything later that
needs a side-view ball/trench measurement before the real final `2.6`),
use `2.2.2`'s reviewed features instead of `2.2.1`'s — the same formulas,
just a fresh, more precise `um_per_pixel_side` and ball/trench pixel
measurement. `2.2.1` is still the capture that proves the ball physically
reached 100 um above the chip right after the 2.1→2.2 move; `2.2.2` is the
higher-precision re-look used for everything after.

## 2.2 → 2.3 (ball 1). Mirrored for 4.2 → 4.3 (ball 2)

Physical note: on the real machine the ball ends up noticeably closer to the
chip edge after the 2.1 → 2.2 move than the reference picture suggests — this
doesn't change the logic, it's just why this transition immediately needs to
move the ball both up and back into clear view rather than continuing further
in either direction.

Unlike 2.1 → 2.2, **`2.2.1` has no top-view capture at all** (side view only,
per the earlier decision that 2.2/4.2 only need the side view). That has a
direct consequence for where each measurement comes from:

| Quantity | Measured fresh, or reused? |
| --- | --- |
| Side-view scale (300 um) and current ball depth | **Fresh, from `2.2.2`** (the refined-zoom picture, see above) — the ball *did* move vertically getting here (Step 2 of 2.1→2.2), so its depth must be re-measured, not assumed, and `2.2.2` is the higher-precision capture to measure it from. |
| Top-view scale (500 um) and ball-to-laser pixel relationship | **Reused from `2.1.1`** — no top-view capture exists at 2.2/2.2.2 to remeasure from, and no machine-Z move happened between 2.1 and 2.2, so the ball's top-view position hasn't changed since it was last measured at 2.1. This is the "view did not change" case. |

### Step 1 (must happen first) — side view: raise the ball to 100 um above the chip

Symmetric to the drop performed in 2.1 → 2.2, just measured against the
*top* surface line instead of the floor line, and in the opposite direction:

1. Mirror-correct the reviewed `trench_top_surface` line and the current
   `ball_1_side_ball` circle center (from `2.2.2`'s own session, the
   refined-zoom picture) via `mirror_point_transform()`.
2. `um_per_pixel_side = 300 / abs(floor_flipped_y_px - top_flipped_y_px)`,
   computed fresh from `2.2.2`'s own trench lines (not reused from 2.1, and
   not from the coarser `2.2.1` either).
3. `current_gap_center_to_top_um = (ball_flipped_y_px - top_flipped_y_px) * um_per_pixel_side`
   (positive while the ball is still below/inside the trench relative to the
   top surface).
4. `current_gap_surface_to_top_um = current_gap_center_to_top_um - ball_radius_um` (250 um).
5. `required_additional_rise_um = 100 - current_gap_surface_to_top_um`
   (positive → still need to rise further; negative → already higher than
   the 100 um target and needs to come back down slightly).
6. Commanded move: `Align_Y` by `+required_additional_rise_um` (machine `+Y`
   is up, so rising is a positive `Align_Y` delta — opposite sign convention
   from the 2.1→2.2 drop, same physical axis).

### Step 2 (after step 1 completes) — top view: move clear of the laser rectangle

1. Reuse `um_per_pixel_top` and the reviewed `laser_reference` rectangle's
   pixel position **from `2.1.1`**, plus the ball's top-view pixel position
   **as last measured at `2.1.1`** (not re-detected at 2.2, since 2.2 has no
   top view and machine-Z hasn't moved since 2.1).
2. Target: ball should end up positioned in the image just above the laser
   rectangle — clear of it (not overlapping/blocking it) but still inside
   the camera's field of view. **Exact clearance value not yet specified** —
   flagging as open, unlike the side-view step which now has a concrete
   100 um target.
3. `delta_px = target_ball_y_px - ball_y_px_at_2.1.1` (image-y, signed).
4. Axis mapping: image down (+y) → `machine_z_um`, sign -1 (per the table
   above). So `delta_machine_z_um = -delta_px * um_per_pixel_top`.
5. Commanded move: `Align_Z` by `delta_machine_z_um`.

### Move ordering (safety)

Same principle as 2.1 → 2.2, just applied to the reverse vertical direction:
finish the side-view **Y** rise out of the trench completely before starting
the top-view **Z** reposition — i.e. never move the ball laterally/toward the
laser while it's still down inside the trench. Still needs confirming
against the real machine before it drives any motion.

## 2.3 → 2.4 → 2.5: camera-only, no ball motion

These two transitions need no vision measurement and no computed move at
all. `2.4` (`top_close_zoom_focus_plank`) and `2.5`
(`top_close_zoom_focus_ball`) are purely camera reconfigurations — zoom,
exposure, and illumination values already recorded in
`standard_positions.json`'s `camera_settings` for each position — applied to
focus on the laser/plank and then the ball in turn. The ball/tower does not
move in either step. No new roles, scales, or axis math are needed here.

## No separate final "2.6" revisit needed

The workflow no longer needs a distinct final motion step out to `2.6`/`4.6.x`
at the end of the chain. `2.2.2`/`4.2.2` already captures the precise,
`2.6`-zoom side view *early* (right after 2.1→2.2, at zero extra motion
cost), so there's nothing left for a final `2.6` visit to provide that isn't
already covered. The `2.6.1`/`4.6.1`/`4.6.2` capture definitions stay in the
setter (their camera settings are still the ones reused by `2.2.2`/`4.2.2`,
and their existing reviewed baselines remain valid reference data) — this is
only about not needing a separate machine move back out to that position at
the end of the sequence anymore.

The sequence ends at `2.5`/`4.5.1` (fine top view, ball only, camera-only
per the `2.3→2.4→2.5` section above).

## Ball 2 chain: 4.1 → 4.2 → 4.2.2 → 4.3 → 4.4 → 4.5

Identical to the ball-1 chain above — same formulas, same axis mapping,
same 500 um / 300 um calibration rules, same move ordering (vertical axis
clears fully before any other-axis move), same capture-id pattern
(`4.1.1`/`4.2.1`/`4.2.2`/`4.3.1`), roles substituted `ball_1_* → ball_2_*` —
**except for one physical difference, called out explicitly below.**

### The one difference: the pickup tube is on the opposite side (top view)

The tool holding ball 2 approaches from the opposite side, in the top view,
compared to the tool holding ball 1 (this is about the top-view pickup
geometry specifically — nothing to do with the thin tether visible in the
side/mirror-view pictures, which is unrelated and present for both balls).

This changes exactly one thing: **which side of the laser rectangle the ball
ends up on** in the `X.2 → X.3` top-view repositioning step (Step 2). For
ball 1, the target is just *above* the rectangle. For ball 2, the
equivalent safe target is just *below* the rectangle — going to the same
side as ball 1 would put ball 2's holding tube where the rectangle is.

### 4.1 → 4.2 (identical formulas to 2.1 → 2.2, roles substituted)

| Role at `4.1.1` | Shape | Used for |
| --- | --- | --- |
| `ball_2_gross_ball` | circle | current ball center, top view |
| `laser_reference` | rectangle | top-view calibration scale (500 um, right short edge) |
| `chip_reference` | line | chip edge position, top view |
| `ball_2_side_ball` | circle | current ball center, side view |
| `trench_top_surface` / `trench_bottom_floor` | line | side-view calibration scale (300 um) and floor reference |

Step 1 (top view, chip-edge X move) and Step 2 (side view, 100 um-above-floor
Y drop) use the exact formulas from `2.1 → 2.2` above, reading from `4.1.1`
instead of `2.1.1`. Move ordering is the same: X move first, Y drop last.

### 4.2 → 4.2.2 (camera-only refine-zoom, no ball motion)

Same as `2.2 → 2.2.2`: apply `4.6.2`'s stored `camera_settings`, ball does
not move, capture `4.2.2`. Already added to the setter (see "Roles added"
section above). `4.2.2` replaces `4.2.1` as the side-view measurement basis
for everything from here on, same as `2.2.2` does for ball 1.

### 4.2 → 4.3 — Step 1 (side view, must happen first): identical to ball 1

Raise the ball to 100 um above the chip, measured fresh from `4.2.2`, using
the exact same formula as `2.2 → 2.3` Step 1 (`trench_top_surface`,
`ball_2_side_ball`, `mirror_point_transform()`, `+required_additional_rise_um`
onto `Align_Y`). No difference from ball 1 here — the tube difference is a
top-view-only concern.

### 4.2 → 4.3 — Step 2 (top view, after step 1): corrected direction

1. Reuse `um_per_pixel_top` and the reviewed `laser_reference` rectangle's
   pixel position **from `4.1.1`**, plus the ball's top-view pixel position
   **as last measured at `4.1.1`** — same reuse rule as ball 1 (no top view
   at `4.2`/`4.2.2`, no machine-Z move since `4.1`).
2. Target: ball should end up positioned in the image just **below** the
   laser rectangle — the mirrored target compared to ball 1's "just above" —
   clear of it but still inside the camera's field of view, so the pickup
   tube (on ball 2's opposite side) doesn't collide with anything near the
   rectangle. **Exact clearance value not yet specified**, same open item as
   ball 1's equivalent step.
3. `delta_px = target_ball_y_px - ball_y_px_at_4.1.1` (image-y, signed) —
   same formula as ball 1; only the target position differs, which the
   formula naturally picks up as an opposite-signed delta without needing
   any change to the axis mapping itself.
4. `delta_machine_z_um = -delta_px * um_per_pixel_top` (same sign convention
   as ball 1 — image down (+y) → `machine_z_um`, sign -1).
5. Commanded move: `Align_Z` by `delta_machine_z_um`.

### 4.3 → 4.4 → 4.5: camera-only, no ball motion

Same as `2.3 → 2.4 → 2.5`: pure camera reconfiguration using
`standard_positions.json`'s stored `camera_settings` for `4.4`
(`top_close_focus_plank_zoom`) and `4.5` (`top_close_focus_ball_zoom`). No
ball/tower motion, no vision measurement, nothing new to compute.

## Not yet covered

Both `2.1 → 2.5` and `4.1 → 4.5` are fully written down, plus the Step
1/Step 3 arm-calibration prerequisite. Remaining open items:

- The two explicitly-flagged unspecified clearance values (how far "just
  above"/"just below" the laser rectangle actually is, in um, for the Step 2
  top-view moves in both chains).
- The safety confirmation on move ordering against the real machine.
- A photo needs to be captured at `3.1` (`pickup_ball_2_vac`) before the
  ball-2 arm-calibration reference can actually be used — it doesn't exist
  yet (only `3.0` has one).
- The arm-calibration section itself is documentation only — nothing has
  been implemented in the setter or anywhere else for it yet.
