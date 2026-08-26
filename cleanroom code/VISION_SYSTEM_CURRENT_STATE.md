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
plausible components, and selects the dark laser component. Side R uses
image-adaptive bright segmentation, prefers bright regions bounded by dark
pixels above and below, and reconnects calibrated narrow black splits.

The complete selected region boundary is cyan. Yellow rectangle detection then:

1. slices that cyan region at successive X coordinates;
2. sorts all crossings and treats consecutive crossing pairs independently;
3. tracks each pair across adjacent X coordinates;
4. ranks coherent tracks by calibrated height/size, continuity, vertical
   stability, and rectangularity;
5. rejects rectangle heights at least half the frame;
6. uses the best supported track bounds, including its actual right endpoint.

Yellow cannot overwrite, expand, or redefine cyan.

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

- `4.1.3R` intentionally has no calibrated detector profile. It displays the
  manual ROI path instead of inventing geometry.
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
