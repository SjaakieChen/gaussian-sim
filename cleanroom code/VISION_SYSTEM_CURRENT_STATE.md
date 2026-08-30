# Current Cleanroom Cyan/Yellow Vision System

## Scope and result contract

The cleanroom review UI and standalone Vision Recognition Lab call the same
detector core: `python_env/cleanroom_rb_vision.py`.

For every R or B image the detector returns:

- cyan contours from independent segmentation;
- yellow geometry fitted only from the selected cyan boundary;
- target kind, status, confidence, component-area rank, elapsed time, and
  profile provenance.

Cyan does not depend on yellow. A yellow failure leaves cyan visible. Detector
status/confidence is not a cleanroom motion or submission gate; the operator can
use the existing manual ROI and role review controls.

## R detection

Top R uses image-adaptive dark segmentation over the full frame, reconnects
narrow interruptions using the calibrated interruption scale, enumerates
plausible components, and selects the dark laser component. Refined-side R
retains the existing cyan consecutive-crossing-pair method. Coarse-side
`2.1.2R` and `6.1.2R` retain their trench-relative method. Those methods were
not changed by the intermediate-side rebuild described below.

For the ordinary top/refined-side methods, the complete selected region
boundary is cyan. Yellow rectangle detection then:

1. slices that cyan region at successive X coordinates;
2. sorts all crossings and treats consecutive crossing pairs independently;
3. tracks each pair across adjacent X coordinates;
4. ranks coherent tracks by calibrated height/size, continuity, vertical
   stability, and rectangularity;
5. rejects rectangle heights at least half the frame;
6. uses the best supported track bounds, including its actual right endpoint.

Yellow cannot overwrite, expand, or redefine cyan.

### Intermediate side: cyan first, yellow second

`3.1.1R` and `7.1.1R` use the dedicated
`cyan_first_chip_horizon_side_rectangle_v2` method. Its order is deliberate:

1. Downsample the full frame and independently enumerate adaptive bright-band
   evidence with opposing horizontal edges, calibrated height, continuity,
   dark-below contrast, and a supported right endpoint.
2. For each possible lower band, search above it for a long, nearly horizontal
   positive-gradient chip/trench level. The allowed gap, slope, and interruption
   widths are ratios from the three authority chips, not absolute X/Y windows.
3. Reject a band if no supported chip horizon exists. A saturated upper
   background, isolated bright strip, circle, or mirror edge cannot become cyan
   merely because it is bright.
4. Build cyan from the image-supported chip/trench horizon, connected bright
   structure between that horizon and the lower band, and the independently
   segmented band itself. Yellow pixels are never painted back into cyan after
   selection.
5. Refine the lower band to its image-supported right endpoint. Require at
   least `0.70` of the rectangle to be supported by cyan, then rank surviving
   interpretations by horizon quality, cyan containment, vertical gap, band
   evidence, and authority-derived width fit.

This produces the intended display: cyan follows the upper chip/trench
structure and continues over the supported laser structure, while yellow marks
the lower laser rectangle. Yellow does not select the upper chip level.

The status meanings are unchanged:

- `NO_TRENCH_REFERENCE`: no valid cyan chip/trench relationship was found.
- `NO_YELLOW`: cyan exists but no eligible lower rectangle exists.
- `YELLOW_UNSUPPORTED`: a rectangle exists but has less than `0.70` cyan
  support.
- `OK_AMBIGUOUS`: two distinct structural interpretations score too closely.
- `OK`: one cyan-supported lower rectangle wins.

The public `detect_lab_target()` interface and `LabCyanYellowResult` structure
did not change.

### Intermediate-side evidence, 2026-08-28

The reviewed geometry in
`20260827T140900_laser_working:3.1.1R` is known to mark the wrong structure. The
review files remain immutable audit evidence, but that review is excluded from
profile provenance, calibration truth, and geometry acceptance.

The new profiles are `rb-cyan-first-chip-horizon-2026-08-28-v1` and contain
only the three authority-chip provenance entries. Validation covered eight real
baselines: `3.1.1R` and `7.1.1R` from all three authority chips plus both tasks
from the retained current run. Every baseline was translated through
`dx,dy in {-80, 0, +80}`:

- 8 semantic baseline checks passed;
- 72/72 translated panels returned `OK`;
- every result met the cyan-support threshold;
- top, bottom, and right edges followed the image translation within the
  established profile tolerance; left was checked when visible;
- visual inspection confirmed that current `3.1.1R` selects the lower-left
  laser bar and current `7.1.1R` retains the same intended effect.

The rendered evidence is
[`intermediate_side_3x3_contact_sheet.png`](../vision_lab_output/cyan_first_intermediate_side_2026-08-28_v1/intermediate_side_3x3_contact_sheet.png),
with exact results in
[`diagnostics.json`](../vision_lab_output/cyan_first_intermediate_side_2026-08-28_v1/diagnostics.json).
The same offline run replayed the unchanged coarse methods, six authority
fine-side cases, the full Vision Lab test file, and active cleanroom validation.
This is repository/image evidence only, not physical-machine commissioning.

## B detection

Ball detection does not assume the ball is the largest or second-largest blob.
It enumerates candidates from adaptive intensity masks, gradients, contours,
and watershed-style separation. Candidates are ranked using configured radius,
circularity, visible arc support, contrast, fit residual, and a normalized
appearance-context descriptor. Chip identity and absolute target location are
not inputs.

Cyan traces the selected ball region. Yellow is a robust circle fit to that
cyan boundary and must have plausible configured radius, residual, and visible
arc support. Probe attachments, highlights, blur, partial arcs, and dark side
backgrounds are handled as candidate/fit conditions rather than fixed screen
locations.

### Refined Ball 2 side evidence, 2026-08-28

The retained current `7.1.2B` frame showed a real old-detector failure: Ball 2
was absent from the generated candidate list, so the detector fitted the
saturated upper-left hardware feature. The corrected profile is
`rb-side-ball-sensitive-candidates-2026-08-28-v1` and uses
`radial_gradient_large_sensitive_v2`. It unions Hough candidates from the
ordinary `20` and sensitive `16` accumulator passes before the existing
location-free appearance ranking and full-resolution circle fit.

This is not a positional workaround. `search_prior` remains `none`; there are
no pixel coordinates, crops, quadrants, chip-specific rules, or rightmost
preferences. The second sensitivity only keeps a weak circular boundary from
being discarded before appearance comparison.

Validation covered `7.1.2B` from all three authority chips and the retained
current run, each through `dx,dy in {-80, 0, +80}`. All 36 panels returned
`OK`; the maximum center difference from reviewed/reference geometry was
25.7 px. Every overlay was inspected by eye: cyan follows Ball 2 and yellow
fits the same ball in every panel. Evidence is in
[`ball2_side_all_four_3x3.png`](../vision_lab_output/ball2_side_sensitive_2026-08-28_v2/ball2_side_all_four_3x3.png)
and [`summary.json`](../vision_lab_output/ball2_side_sensitive_2026-08-28_v2/summary.json).
The retained-current six-task replay is
[`current_retained_contact_sheet.png`](../vision_lab_output/current_retained_all_algorithms_2026-08-28_v2/current_retained_contact_sheet.png);
all six shapes were visually checked and remain correct after the Ball 2 change.
This remains offline repository/image evidence, not machine commissioning.

## Profiles and deliberate preferences

Profiles are task-specific but shared across all chips. They record target kind,
view, polarity, expected rectangle dimensions or circle radius and spread,
interruption scale, frame/Zoom context, and provenance. A preference is added
only when the view or target geometry justifies it; there are no chip-specific
overrides and no pixel-coordinate search windows. Full-frame or coarse
half/quadrant-scale context can be documented, but it must not become an
arbitrary crop that rejects daily position error.

Expected physical/image sizes are calibration, not universal truth. A different
chip process, Zoom, resolution, or rectangle/ball geometry needs a new profile
version. Silent profile reuse is unsafe.

## Autofocus use

On the first unfocused image, cyan/yellow is calculated and displayed. Yellow
supplies the initial rectangular autofocus box when available; a yellow circle
is converted to its bounding box. If yellow is absent, the operator can draw or
edit the existing autofocus ROI. The UI then closes only while YASE owns the
Camera-Y scan. A fresh image reopens the same R or B UI and recalculates cyan and
yellow before the actual role review is accepted.

## Current limitations and remaining work

- No new same-name R/B authority run exists yet. Old combined-name images are
  not mapped into operational R/B evidence, so full new-corpus detector scoring
  awaits fresh `...R` and `...B` captures.
- R and B can autofocus to different Camera-Y values. Current calculations
  deliberately combine their raw pixels without scale/registration correction.
  This needs physical evaluation; the present workflow was explicitly asked to
  ignore it during development.
- Ball and rectangle expected sizes remain configuration. They must be
  recalibrated for a changed process rather than hidden in detector code.
- Repository tests cannot establish physical autofocus quality, daily lighting
  tolerance, camera calibration, or stage safety. A supervised machine run is
  still required.

These are visible limitations, not silent fallbacks or new blockers.
