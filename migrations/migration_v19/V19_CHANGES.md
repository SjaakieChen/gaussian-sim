# Migration V19 changes - 2026-08-18

V19 is V18 with the eight complaints recorded in
`migrations/move back/MIGRATION_V18_COMPLAINTS_2026-08-18.md` fixed, plus one
operator request: final inspection moves the camera to the position saved by
hand on 2026-08-18 instead of the previous hardcoded pose.

The rollback baseline is `migrations/move back/`, the deployed snapshot of the
successful run `20260818T112209_local_p0200_dac6577c`. This package is
repository-audited only. Nothing here has been run on the machine.

## Complaint fixes

| # | Complaint | Fix |
| --- | --- | --- |
| 1 | Safe move rejected an axis already at its limit | X/Z travel 20000 -> 40000 um; Y unchanged. `validate_relative_stage_readback` replaced by `validate_safe_position_relative_move`, which accepts whatever the axis did, records `clamped_by_controller_limit`, and continues. |
| 2 | Retake and Autofocus reset the operator's lighting | Each capture is split into `L_Capture_<id>_Preset` (four `SetAnalogOut` + 200 ms, entered once) and `L_Capture_<id>_Acquire`. Retake, the post-autofocus recapture, and the autofocus-failure retake re-enter at `_Acquire` through `_Reacquire` and command no lighting. The second preset block at the autofocus start label is gone. |
| 3 | Ball shown as an image scale | The `FIXED scale: ball diameter = 500 um` overlay is removed. The 250 um radius remains a physical clearance value only. |
| 4 | Wrong exposure at `3.1.1` / `7.1.1` | `200000` -> `100000`. |
| 5 | Wrong auxiliary lights at `4.1.4` / `8.1.4` | `Illu_1` and `Illu_2` `0.9` -> `0.0`. |
| 6 | Final Y measured from the air edge | `side_y_down_um` is now measured from `P_lasing_short`. `SIDE_Y_CONVENTION` is `p_lasing_short_origin_air_to_lasing_signed_axis_v3`, so anchors carrying the old convention fail closed. |
| 7 | Final-placement lighting was draft quality | The final inspection grab commands exposure 24955, coax 0.3, Illu 1/2 0.9, taken from the operator's manual save at that pose. Previously it commanded nothing. |
| 8 | Three saved-run operator paths | Guarded Replay is the only one left. Load Run and Resume From Loaded Checkpoint, their Python support, and their offline UI are removed. |

## Final inspection pose

Both the pose and its lighting come from the operator manual save
`final placement top view grating side coarse`, `copy_001_2026-08-18T10_04_55Z`,
image SHA-256 `c8fe58ac...cb2d3be2`. `FINAL_INSPECTION_POSE_PROVENANCE` records
the archive path and hash.

| Axis | V18 | V19 |
| --- | ---: | ---: |
| Camera X | -37467.750 | **-36967.500** |
| Camera Y | -44196.750 | **-45371.250** |
| Camera Z | -97566.750 | **-96066.750** |
| Zoom | 1000.000 | **5000.000** |

## What did not change

Complaint 6 moves the side-Y zero by 150 um, and that coordinate is shared with
two earlier routes. Both were restated against the new zero so their commanded
motion is identical to V18:

| Target | V18 (air origin) | V19 (lasing origin) |
| --- | ---: | ---: |
| `TRENCH_TOP_SIDE_Y_DOWN_UM` | 0 implied | -150.0 |
| coarse-to-trench `2.2.0` / `6.2.0` | -50.0 | -200.0 |
| rise-and-clear `4.1.0` / `8.1.0` | -950.0 | -1100.0 |
| final placement `9.1.0` / `9.2.0` | 0.0 | 0.0 |

Verified by driving the V18 and V19 modules with identical fixtures:
coarse-to-trench, rise-and-clear, chip entry, and all four camera-centering
predictions return bit-identical values. Final placement differs in
`machine_y_um` only, by exactly 150 um, on both balls.

Comparing every generated XSEQ against the `migrations/move back/`
deployed snapshot, 14 of the 16 surviving files have an identical statement mix.
The three that differ are the two ball workflows (lighting split) and final
placement (the new pose and preset).

Unchanged from V18: final X targets 339/989 um, 650 um centre spacing, ball 2
first, 20000 um entry clearance, the 500 um top and 150 um side scales, the
recognizer inventory, and the ROI-default set.

## Commissioning gates

This package must not be deployed until:

1. the complete TestMaster process tree, menus, and process configuration are
   searched for both retired sequence names;
2. the final-placement Y direction is confirmed by a supervised single-axis move
   with readback and image, since V19 places the ball 150 um differently;
3. the safe-position utility is checked one axis at a time, starting with the
   observed `Align_Y1` case, because it now relies entirely on the machine's own
   limits;
4. an operator confirms on the panel that Retake and Autofocus no longer reset
   lighting, and that the final inspection preset yields a usable image;
5. deployment replaces the manual directory completely, so the two retired XSEQs
   cannot survive as leftovers.

`migrations/move back/` remains the rollback target. The saved run stays valid as
replay evidence, but must not be treated as a resume source under the new final-Y
convention.
