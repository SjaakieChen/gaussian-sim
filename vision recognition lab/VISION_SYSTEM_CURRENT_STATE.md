# Vision System: Current State, Fragility, and Remaining Work

Status: current source of truth as of 2026-08-26.

This document describes the standalone Vision Recognition Lab and its shared
detector integration in the active cleanroom workflow. The recorded detector
evidence remains offline repository evidence: it does not authorize machine
motion or replace supervised commissioning.

## Status at a glance

| Area | Current state |
|---|---|
| Standalone Lab R/B names and UI | Implemented: 28 separate recognition tasks plus visual-only `2.2.1` and `6.2.1` |
| Standalone rectangle and ball detection | Implemented with frozen profile v3 |
| Authority baseline | 75/75 included unshifted cases pass |
| Visible 3x3 translations | 591/591 pass; 84 additional panels are clipped and reported separately |
| Older-run lighting challenge | 76/81 visually correct (93.8%); five genuine failures remain |
| Active cleanroom R/B name split | Implemented with current-only R/B capture IDs; no historical runtime mapping |
| Active cleanroom R/B autofocus lifecycle | Implemented: visible pre-focus review, Camera-Y autofocus, then fresh post-focus review |
| Active cleanroom 100 um viewing clearance | Implemented for both pre-fine ball-to-rectangle gaps |
| Ball 1 `Align_Z1 +500 um` park | Implemented exactly once after `4.1.4B`; no Ball 1 X/Y park and no Ball 2 park |
| Combined cleanroom workflow | Implemented through Ball 1, park, Ball 2, final placement, and final inspection |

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

`4.1.3R` is shown in the sequence but reports `MISSING_STEP_PROFILE`. All three
available authority captures at that step have positive-area ball/rectangle
overlap, so the Lab does not invent a rectangle calibration from bad evidence.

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

`rb_step_profiles_v3.json` has 27 profiles shared by every chip. A profile can
configure target kind, view, polarity, frame size, zoom, expected rectangle
dimensions or circle radius, observed spread, interruption scale, adaptive
threshold behavior, and ball appearance. The validator rejects chip-specific
keys, absolute pixel windows, quadrant/location preferences, and
rightmost/lowest ordering.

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
splits can divide the overhang. It currently succeeds by detecting a pair of
opposing horizontal edges rather than asking for the largest white blob.

### Cyan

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

### Yellow

Yellow repeats the consecutive-crossing-pair check inside the preserved cyan
band, then refines the right endpoint to the strongest white-to-black
transition near the track end. The search scale comes from expected height and
observed width spread, not an absolute coordinate or endpoint margin.

The coarse side profiles expect a height of about 37 px and width of about
485-486 px with an intentionally broad 175 px observed width spread. All six
coarse-side R cases in the three older good runs were visually correct.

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

### Yellow

1. Fit a least-squares circle to the selected cyan points.
2. Reject radial outliers with a median/MAD cutoff and refit, for up to four
   iterations.
3. Validate expected radius, fit residual, and at least 45 percent visible arc
   support.

An unsupported fit returns `YELLOW_UNSUPPORTED` without deleting cyan.

## Current evidence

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
4. `run 2:3.1.1R`: unrelated upper bright strip returned `OK`; confidence 0.56.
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

## Active cleanroom integration

The active cleanroom and V20 use only the new R/B capture-name contract. R
records contain rectangle line roles; B records contain only the matching ball
role. `2.2.1` and `6.2.1` remain visual-only. Historical combined-name images
are not renamed or mapped into operational evidence.

Every role-bearing R/B capture now follows:

```text
fresh unfocused image -> visible cyan/yellow review -> Camera-Y autofocus
-> fresh focused image -> fresh cyan/yellow review -> accepted role evidence
```

Yellow seeds the existing autofocus ROI when available. If yellow is absent,
the operator can draw or edit the existing ROI; no detector-confidence or
supported-yellow motion gate was added. Pre-focus geometry cannot be submitted
as accepted measurement evidence.

R performs the logical view setup. Its paired B capture inherits Camera X,
Camera Z, and Zoom and adds no tower motion. R and B have independent Camera-Y
autofocus results, images, hashes, revisions, readbacks, and review evidence.
The current development contract deliberately combines raw R/B pixels without
correcting autofocus-induced scale or registration differences; this needs
physical evaluation.

The primary Combined workflow performs Ball 1, the single `Align_Z1 +500 um`
park after `4.1.4B`, Ball 2, existing Ball 2-then-Ball 1 final placement, and
final inspection. Both temporary pre-fine surface gaps are 100 um. Final
targets and all other movement formulas remain unchanged.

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
6. Collect fresh same-name R/B cleanroom runs and evaluate the deliberately
   ignored Camera-Y scale/registration difference between paired images.
7. Commission the combined workflow and separate optical-alignment sequence
   under supervision. Offline tests do not validate physical motion, axis sign,
   limits, interlocks, focus direction, lighting, or timing.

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
