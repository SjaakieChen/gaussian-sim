# Standalone Vision Recognition Lab

Status: active standalone Lab documentation.

This is the standalone Vision Recognition Lab's source of truth for detector
behavior, frozen data, inspection evidence, fragility, and remaining algorithm
work. The detector core is shared with the cleanroom UI, but workflow and motion
contracts are documented under `../cleanroom code/`.

## Status at a glance

| Area | Current state |
|---|---|
| Standalone Lab R/B names and UI | Implemented: 28 separate recognition tasks plus visual-only `2.2.1` and `6.2.1` |
| Standalone rectangle and ball detection | Implemented with task-specific, versioned profiles; intermediate side uses cyan-first v1 |
| Frozen-v3 authority baseline (historical) | 75/75 included unshifted cases pass |
| Frozen-v3 visible translations (historical) | 591/591 pass; 84 additional panels are clipped and reported separately |
| Intermediate-side cyan-first replay | 8/8 real baselines and 72/72 translated panels pass semantic and geometry checks |
| Refined Ball 2 side replay | 4/4 real baselines and 36/36 translated panels select Ball 2; visually inspected |
| Frozen-v3 older-run lighting challenge (historical) | 76/81 visually correct (93.8%); five genuine failures remain |

## Standalone Lab review sequence

`R` means rectangle and `B` means ball. There is no combined R+B recognition
window in the Lab.

| Historical view | Standalone Lab screens |
|---|---|
| `2.1.1` coarse top | `2.1.1R` then `2.1.1B` |
| `2.1.2` coarse side | `2.1.2R` then `2.1.2B` |
| `2.2.1` wide side confirmation | unchanged, visual-only |
| `3.1.1` intermediate side | `3.1.1R` then `3.1.1B` |
| `3.1.2` refined side | `3.1.2R` then `3.1.2B` |
| `4.1.1` wide top | `4.1.1R` then `4.1.1B` |
| `4.1.2` half-zoom top | `4.1.2R` then `4.1.2B` |
| Ball 1 fine top | `4.1.3R` then `4.1.4B` |
| `6.1.1` coarse top | `6.1.1R` then `6.1.1B` |
| `6.1.2` coarse side | `6.1.2R` then `6.1.2B` |
| `6.2.1` wide side confirmation | unchanged, visual-only |
| `7.1.1` intermediate side | `7.1.1R` then `7.1.1B` |
| `7.1.2` refined side | `7.1.2R` then `7.1.2B` |
| `8.1.1` wide top | `8.1.1R` then `8.1.1B` |
| `8.1.2` half-zoom top | `8.1.2R` then `8.1.2B` |
| Ball 2 fine top | `8.1.3R` then `8.1.4B` |

Historical authority files are not renamed. The standalone Lab maps each
historical capture to its R and/or B screen in memory while retaining the same
path, run, revision, and SHA-256. Old combined saved ROIs are not inherited by
the virtual R/B screens.

`4.1.3R` has an explicit equivalent-transfer profile. The three overlapping
authority captures remain diagnostic rather than independent calibration truth.

## Data and configuration

The public Lab API is:

```python
detect_lab_target(image, task_id) -> LabCyanYellowResult
```

The frozen manifest `rb_curated_dataset_v3.json` references 48 immutable
authority images as 84 possible chip/task cases. It includes 75 reviewable,
non-overlapping cases and retains nine overlap cases as diagnostic-only.
Eligibility was frozen before detector tuning; a detection failure cannot be
removed from the dataset to make the score pass.

The active `cleanroom_rb_step_profiles_v1.json` has 28 profiles shared by every
chip. Profiles have explicit method-specific versions; they are not all forced
to the original authority-v3 version. A profile can configure target kind,
view, polarity, frame size, zoom, expected rectangle dimensions or circle
radius, observed spread, interruption scale, adaptive threshold behavior, and
ball appearance. The validator rejects chip-specific keys, absolute pixel
windows, quadrant/location preferences, and rightmost/lowest ordering.

These profile values are process calibration, not universal vision constants.
A changed chip geometry, zoom, camera resolution, ball size, or optical process
requires a new reviewed profile version.

## Meaning of cyan and yellow

- Cyan is the selected segmented target region or measured target boundary.
- Yellow is the rectangle or circle fitted from the selected cyan evidence.
- Yellow never redraws, expands, or replaces cyan.
- If cyan exists but the fit is unsupported, cyan remains and yellow is absent.

There is one important limitation. Geometry does not alter the cyan pixels, but
expected geometry helps choose which candidate becomes cyan. That is necessary
because the intended rectangle or ball is often not the largest component.
Consequently, cyan is independent from the final yellow drawing, but target
selection is not geometry-blind.

## Top-view rectangle recognition

### Cyan

1. Downsample the complete frame to one-eighth resolution and blur it.
2. Generate several image-adaptive dark masks using Otsu and image-spread-based
   thresholds.
3. Reconnect horizontal interruptions only within the profile's calibrated gap
   scale.
4. Enumerate plausible connected dark components across the full frame.
5. Trace each component's real external contour.
6. Select the component containing the strongest supported rectangle
   edge-pair continuum. Ranking uses geometry and local image evidence, not X/Y
   location, chip identity, or component-area rank.

### Yellow

1. Slice the selected cyan region at successive X positions.
2. Sort every vertical cyan crossing at each slice.
3. Evaluate consecutive crossing pairs separately. The algorithm never
   combines only the global topmost and bottommost edges.
4. Track compatible pairs across adjacent X positions.
5. Rank tracks by calibrated height and width where available, support,
   continuity, vertical stability, and rectangularity.
6. Reject support below 70 percent and any height at least half the image.
7. Extend the right edge to the structural end of the rectangle. The detector
   follows surviving cyan long edges and uses the sustained vertical-grating
   transition; at fine zoom it prefers agreeing cyan edge ends or a supported
   cyan corner.

This final endpoint step is why yellow reaches the rectangle edge instead of
stopping at an internal line or where one cyan edge is locally occluded.

## Side-view rectangle recognition

This is the hardest-looking view because the desired rectangle is a thin white
overhang, the open background can be brighter and larger, and narrow black
splits can divide the overhang. The active implementation deliberately uses
different methods for coarse, intermediate, and refined side tasks.

### Coarse and refined side

1. Downsample the full image to quarter resolution.
2. Compute adaptive bright segmentation and image gradients.
3. At each X, enumerate opposing vertical-gradient edges separated by the
   profile's expected overhang height.
4. Track compatible edge pairs across X and reconnect only calibrated narrow
   interruptions.
5. Rank the tracks by horizontal continuity, expected width, edge strength,
   endpoint evidence, and dark material immediately below the candidate.
6. Reconstruct the selected bright band and trace it as cyan.

The dark-below test is relative to each candidate. It is not a hardcoded image
location. It prevents a large open white background from winning.

### Yellow for coarse and refined side

Yellow repeats the consecutive-crossing-pair check inside the preserved cyan
band, then refines the right endpoint to the strongest white-to-black
transition near the track end. The search scale comes from expected height and
observed width spread, not an absolute coordinate or endpoint margin.

The coarse side profiles expect a height of about 37 px and width of about
485-486 px with an intentionally broad 175 px observed width spread. All six
coarse-side R cases in the three older good runs were visually correct.

### Intermediate side: `3.1.1R` and `7.1.1R`

The intermediate method is cyan-first rather than yellow-first:

1. Enumerate full-frame adaptive bright bands with opposing horizontal edges,
   profile-derived height, horizontal continuity, dark-below evidence, and a
   supported right endpoint.
2. Before accepting any band, find a long, nearly horizontal chip/trench level
   above it at the calibrated dimensionless offset.
3. Build cyan from that horizon, its connected bright structure, and the
   independently segmented lower band. The saturated upper background and
   isolated bright distractors are rejected by structural support rather than a
   hardcoded crop.
4. Refine the lower laser rectangle and require at least `0.70` containment in
   cyan.
5. Rank interpretations using horizon support, cyan containment, vertical
   relationship, band evidence, and authority-derived width fit. Absolute
   coordinates, quadrants, chip identity, and per-capture rules are forbidden.

The intended overlay is therefore literal: cyan follows the upper chip/trench
structure and its supported laser structure; yellow marks the lower laser bar.
Yellow never creates or repairs cyan after candidate selection.

The known-wrong retained review
`20260827T140900_laser_working:3.1.1R` remains immutable audit evidence but is
excluded from profile provenance and acceptance geometry.

## Ball recognition

### Cyan

1. Compute quarter-resolution CLAHE, blurred grayscale, adaptive intensity,
   and Sobel gradients once per image.
2. Enumerate full-frame center candidates from foreground distance-transform
   maxima and, for configured views, Hough circles.
3. Compare radius, radial contrast, and visible gradient-arc support.
4. Compare a translation-independent local appearance descriptor containing
   4x4-cell HOG plus radial intensity statistics against the task profile.
5. Refine the best eight candidates at full resolution using 160 radial
   gradient searches, reject the weakest 20 percent of rays, and recenter for
   three iterations.
6. Draw those measured outer-boundary points as cyan.

The detector does not assume the ball is the largest, second-largest, rightmost,
lowest, or inside a preferred quadrant.

`7.1.2B` uses the versioned
`radial_gradient_large_sensitive_v2` candidate method. It unions the ordinary
and sensitive Hough candidate sets before the same appearance ranking and
full-resolution boundary fit. The two accumulator sensitivities are algorithm
settings, not screen coordinates. Its profile still has `search_prior: none`:
there is no pixel window, crop, quadrant, chip identity, or right-side rule.

### Yellow

1. Fit a least-squares circle to the selected cyan points.
2. Reject radial outliers with a median/MAD cutoff and refit, for up to four
   iterations.
3. Validate expected radius, fit residual, and at least 45 percent visible arc
   support.

An unsupported fit returns `YELLOW_UNSUPPORTED` without deleting cyan.

## Current evidence

### Cyan-first intermediate-side rebuild, 2026-08-28

Eight real baselines were evaluated: both intermediate tasks from the three
authority chips plus the retained current run. Each was translated through the
3x3 `-80/0/+80` offset grid. All 72 panels returned `OK`, met cyan support, and
tracked the translated top, bottom, and right edges within profile tolerance.
The left edge was checked only when observable. Visual inspection confirmed the
semantics before the geometry score: current `3.1.1R` uses the lower-left laser
bar, while current `7.1.1R` retains the intended cyan-over-yellow effect.

Evidence:

- [72-panel contact sheet](../vision_lab_output/cyan_first_intermediate_side_2026-08-28_v1/intermediate_side_3x3_contact_sheet.png)
- [Machine-readable diagnostics](../vision_lab_output/cyan_first_intermediate_side_2026-08-28_v1/diagnostics.json)

This is offline image validation. It does not establish daily machine lighting,
camera calibration, stage behavior, or unattended acceptance.

### Refined Ball 2 side correction, 2026-08-28

The retained current `7.1.2B` frame exposed a genuine semantic failure: the
old single-sensitivity candidate pass omitted Ball 2 and fitted the saturated
upper-left hardware feature. Lowering the Hough sensitivity alone found Ball 2
but destabilized one translated fit because OpenCV peak suppression replaced a
useful seed. The final method unions the ordinary `20` and sensitive `16`
candidate passes, then lets the existing location-free appearance descriptor
and circle fit choose between them.

The three immutable authority images and the retained current frame were each
translated through the 3x3 `-80/0/+80` grid. All 36 panels returned `OK`; the
maximum center difference from the reviewed/reference circle was 25.7 px.
Visual inspection of every panel confirmed that cyan follows Ball 2 and yellow
fits that same ball, including the offset that exposed the single-threshold
instability. The saturated upper-left feature is no longer selected.

Evidence:

- [36-panel Ball 2 contact sheet](../vision_lab_output/ball2_side_sensitive_2026-08-28_v2/ball2_side_all_four_3x3.png)
- [Machine-readable Ball 2 diagnostics](../vision_lab_output/ball2_side_sensitive_2026-08-28_v2/summary.json)
- [Retained-current all-algorithm contact sheet](../vision_lab_output/current_retained_all_algorithms_2026-08-28_v2/current_retained_contact_sheet.png)

This correction is offline active-tree evidence only. It performed no camera
acquisition, stage motion, or TestMaster commissioning.

### Frozen authority set

- 75/75 included unshifted cases pass.
- The 3x3 test uses only `dx,dy = -80, 0, +80`: 591 fully visible panels pass,
  84 clipped panels are reported separately, and there are no fully visible
  failures.
- Authority SHA-256 values remained unchanged.
- The last recorded targeted result was 31 Vision Lab tests plus 14 scoring
  tests passing.

Evidence directories:

```text
vision_lab_output/rb_verified_baselines_2026-08-25_v6_edge_fixed_dataset_v3
vision_lab_output/rb_cyan_yellow_2026-08-25_v12_edge_fixed_dataset_v3_3x3
```

These rendered galleries are local inspection artifacts and are not committed
as part of the detector source.

### Independent older-run lighting challenge

Frozen profile v3 was applied without tuning to three completed, reviewed runs
from 13 and 18 August. The source images differ from the authority set and span
materially different exposures and illumination states.

- 76/81 scored cases are visually correct: 93.8 percent.
- Rectangle: 35/39 correct; ball: 41/42 correct.
- The three overlapping `4.1.3R` captures remain diagnostic-only.
- Source hashes remained unchanged.

The five visually confirmed failures are:

1. `run 1:3.1.2R`: very dark side image; cyan exists but no supported yellow.
2. `run 1:4.1.1R`: wrong upper rectangle returned `OK`; confidence 0.06.
3. `run 2:2.1.1R`: heavily saturated image suppresses the usable dark band.
4. `run 2:3.1.1R`: unrelated upper bright strip returned `OK`; confidence 0.56
   under the historical frozen-v3 challenge. That older challenge has not been
   rescored as part of the eight-baseline cyan-first acceptance grid.
5. `run 3:8.1.2B`: circular rectangle feature returned `OK` instead of the
   ball; confidence 0.26.

The exact runs, galleries, and visual verdict are preserved in:

```text
vision_lab_output/rb_older_good_runs_frozen_v3_2026-08-25_v1/VISUAL_INSPECTION.md
```

## What remains fragile

| Fragility | Consequence |
|---|---|
| Saturated or very dark frames | Real edge pairs can disappear before candidate scoring. |
| Geometrically similar bright/dark distractors | A wrong strip or hardware feature can satisfy the profile and even return `OK`. |
| Ball appearance changes | Probe attachment, highlight, contamination, or focus changes can make a circular rectangle feature look more likely than the ball. |
| Uncalibrated confidence | Correct low-confidence and wrong moderate-confidence cases coexist; confidence cannot yet be used as a reliable automatic accept gate. |
| Reduced-resolution search | Small details and interruption widths are quantized at 4x or 8x scale. |
| Texture-dependent top endpoint | A process without the current vertical grating transition needs a different endpoint profile or method. |
| Ambiguous side endpoint | Multiple or weak white-to-black transitions can move the right edge. |
| Geometry-assisted cyan selection | Yellow never changes cyan, but expected rectangle size participates in choosing the cyan candidate. |
| Narrow authority diversity | Three chips from one authority acquisition do not cover every day, focus, lighting, contamination, or positioning state. |

The present result is useful for reviewed Lab operation, not ready for
unattended machine acceptance. In particular, three of five older-run failures
returned `OK`, so operator review is still required.

## Cleanroom integration boundary

The active UI calls the shared detector core, but this Lab document does not
own capture sequencing, autofocus motion, clearances, parking, or final
placement. Use the active [cleanroom workflow](../cleanroom%20code/README.md),
[vision integration](../cleanroom%20code/VISION_SYSTEM_CURRENT_STATE.md), and
[movement logic](../cleanroom%20code/CLEANROOM_MOVEMENT_LOGIC.md) for those
contracts. Immutable migration-package documentation describes only its sealed
snapshot.

## Remaining development and validation

1. Collect non-overlapping, reviewed `4.1.3R` images and create its missing
   profile from evidence.
2. Address the five older-run failure mechanisms without introducing chip,
   absolute-location, quadrant, or daily-position biases.
3. Calibrate confidence against a larger independent dataset and explicitly
   test silent-wrong rejection.
4. Add reviewed runs from more days, lighting states, autofocus results,
   contamination states, and realistic process-position errors.
5. Reduce typical rectangle latency while preserving p95 behavior.

## Status values

| Status | Meaning |
|---|---|
| `OK` | Cyan exists and yellow passes the configured support checks. |
| `NO_CYAN` | No plausible target region or boundary was selected. |
| `MISSING_STEP_PROFILE` | No reviewed calibration exists for the task. |
| `PROFILE_MISMATCH` | The input frame is incompatible with the profile. |
| `NO_YELLOW` | Cyan exists but no geometry fit was constructed. |
| `YELLOW_UNSUPPORTED` | A fit exists but its geometry, residual, or cyan support is insufficient. |

## Source and evidence map

| Purpose | Path |
|---|---|
| Standalone detector and UI adapter | `vision recognition lab/lab_vision_logic.py` |
| Standalone launch wrapper | `vision recognition lab/vision_recognition_lab.py` |
| Frozen dataset | `vision recognition lab/rb_curated_dataset_v3.json` |
| Frozen profiles | `vision recognition lab/rb_step_profiles_v3.json` |
| Dataset builder | `vision recognition lab/build_rb_curated_dataset.py` |
| Baseline renderer | `vision recognition lab/render_rb_verified_baselines.py` |
| 3x3 gallery renderer | `vision recognition lab/render_rb_cyan_yellow_galleries.py` |
| Older-run evaluator | `vision recognition lab/evaluate_older_good_runs.py` |
| Shared cleanroom detector core | `cleanroom code/python_env/cleanroom_rb_vision.py` |
| Active combined cleanroom workflow | `cleanroom code/python_env/cleanroom_workflow.py` |

This document supersedes the removed historical detector note, planning-only
autofocus note, dated handoff, and short duplicate dataset note. Machine-readable
manifests and rendered inspection evidence are retained because they are not
stale narrative documentation.
