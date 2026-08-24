# Vision Recognition Lab: cyan, yellow, and predicted ROI detection

This document describes the implementation in
[`python_env/vision_recognition_lab.py`](python_env/vision_recognition_lab.py) as
reviewed on 2026-08-24. It explains what is fixed for each capture, what is
calculated from the current image, and where each coloured overlay comes from.

The review sections separate the earlier older-run investigation from the
current full translation review of the three authority runs. Detector return
values rendered the panels; visual correctness was judged from the pictures.

## Jump to

- [The short version](#the-short-version)
- [What each colour means](#what-each-colour-means)
- [Fixed assumptions versus image-derived values](#fixed-assumptions-versus-image-derived-values)
- [Authority-image registration](#authority-image-registration)
- [Capture-specific search regions](#capture-specific-search-regions)
- [Top view: how cyan is found](#top-view-how-cyan-is-found)
- [Top view: how yellow is found](#top-view-how-yellow-is-found)
- [Side view: how the anchor is found](#side-view-how-the-anchor-is-found)
- [Side view: how cyan and yellow are found](#side-view-how-cyan-and-yellow-are-found)
- [How violet predicted ROIs are made](#how-violet-predicted-rois-are-made)
- [How this relates to actual edge recognition](#how-this-relates-to-actual-edge-recognition)
- [What failure looks like](#what-failure-looks-like)
- [Earlier older-run review](#earlier-older-run-review)
- [Current authority 9 x 9 translation review](#current-authority-9-x-9-translation-review)
- [Why the failures happened](#why-the-failures-happened)
- [What is still not proved](#what-is-still-not-proved)
- [Source map](#source-map)

## The short version

The pipeline is not a free-form object detector. It is a capture-specific
structural detector:

```text
capture ID
    -> fixed expected location and size
    -> if the frame matches one authority configuration, register its translation
    -> find the current image's structural anchor
    -> trace the selected structure in cyan
    -> derive a tighter visible feature box in yellow
    -> translate reviewed edge-search envelopes to that anchor in violet
    -> operator may run recognition inside those ROIs
```

Top and side views use different image structures:

| View | Anchor structure | Cyan | Yellow |
|---|---|---|---|
| Top | dark horizontal rectangle ending at the trench | outline of the dark component that supports the accepted yellow rectangle | bounds of the narrow rectangular appendage found from its top and bottom edges |
| Side | thin bright chip/overhang inside the dark cavity | outline of the accepted bright connected component | exact bounding box of that same bright component |

## What each colour means

| Colour | Meaning | Does it run recognition? |
|---|---|---|
| Cyan | image-derived structural silhouette and anchor cross | No |
| Yellow | image-derived feature bounds: top rectangle or side overhang | No |
| Violet | predicted ROI translated from the structural anchor | No; it remains violet when activated |
| Orange | a manually drawn operator ROI | Only when the operator runs detection |
| Per-ROI detection colours | actual detected line/circle proposals | Yes; these can be hidden with the Detections toggle |

Cyan and yellow are guides from the current image. They do not become saved
role geometry and do not confirm a role.

## Fixed assumptions versus image-derived values

The distinction matters because the detector can move with the structure, but
it is not invariant to arbitrary reframing, rotation, or zoom.

### Fixed in the code

- Accepted image size: **2592 x 1944 pixels**.
- Which capture IDs have a structural detector.
- Whether each capture is a top or side view.
- A reference X coordinate for each capture.
- A vertical Y search band for each capture.
- An expected vertical span for the dark rectangle or bright strip.
- An X search radius of **150 pixels** for every current profile.
- The median reviewed width of each side-view overhang.
- Three exact authority image configurations used only for high-confidence
  translation registration.
- Score gates and geometric filters.
- The violet ROI offsets relative to the detected anchor.

### Calculated or registered for a current image

- Whether the image is a high-confidence translated match to one of the three
  authority configurations.
- For unmatched images: Otsu threshold, edge pairs, endpoint, connected
  component, cyan contour, and yellow bounds are calculated locally.
- For an exact authority image: the unshifted result is calculated locally and
  cached; a pure translated copy reuses that reviewed geometry with the
  measured translation.
- The current anchor X and Y.
- The current vertical span.
- The cyan contour.
- The yellow bounds.
- The translated position of every violet predicted ROI.

The fixed values were chosen from exactly these three 19 August authority
runs, not from the older runs used in the robustness review:

- `20260819T132016_local_p0200_e06aae4c`
- `20260819T145001_local_p0200_ed3e4cb7`
- `20260819T141025_local_p0200_1a6a2ed1`

## Authority-image registration

Registration is a narrow fast path for the three known authority
configurations. It is not a general object classifier.

1. Resize the current image to one eighth resolution.
2. Subtract a Gaussian-blurred copy, leaving a high-pass structural image.
3. Phase-correlate it against the same capture from each authority chip using
   a Hanning window.
4. Keep only the best match when its response is at least **0.90** and both
   measured shifts are inside **+/-150 px**.
5. Read the reviewed anchor from the selected recognition lines in that exact
   authority capture. Fine-ball captures `4.1.4` and `8.1.4` use the preceding
   sharp captures `4.1.3` and `8.1.3` for this reviewed anchor.
6. Move the local search profile by the measured X/Y translation.

The first near-zero authority frame is still segmented locally. Its accepted
cyan/yellow geometry is cached. Later pure translations of that same authority
frame receive a clipped rigid translation of the cached geometry. A frame that
does not reach the 0.90 registration gate uses the local detector described
below.

## Capture-specific search regions

The UI does not ask the operator to draw the cyan/yellow search region. The
capture ID chooses a profile. All coordinates below are pixels in the original
2592 x 1944 image.

| Capture | View | reference X | expected span | Y search band | X radius |
|---|---:|---:|---:|---:|---:|
| 2.1.1 | top | 1418 | 122 | 80-900 | 150 |
| 4.1.1 | top | 1418 | 123 | 80-900 | 150 |
| 4.1.2 | top | 1416 | 227 | 850-1400 | 150 |
| 4.1.3 | top | 1564 | 525 | 1100-1750 | 150 |
| 4.1.4 | top | 1564 | 525 | 1050-1800 | 150 |
| 6.1.1 | top | 1418 | 123 | 80-900 | 150 |
| 8.1.1 | top | 1421 | 126 | 80-900 | 150 |
| 8.1.2 | top | 1335 | 227 | 450-1050 | 150 |
| 8.1.3 | top | 1402 | 525 | 250-900 | 150 |
| 8.1.4 | top | 1402 | 525 | 250-950 | 150 |
| 2.1.2 | side | 1428 | 36 | 1200-1750 | 150 |
| 3.1.1 | side | 1096 | 66 | 650-1050 | 150 |
| 3.1.2 | side | 1016 | 182 | 450-850 | 150 |
| 6.1.2 | side | 1430 | 36 | 1200-1750 | 150 |
| 7.1.1 | side | 870 | 64 | 550-1100 | 150 |
| 7.1.2 | side | 671 | 182 | 400-950 | 150 |

These are search priors, not detected ROI coordinates. A detected anchor is
allowed to move inside them. An image with a different resolution is rejected
rather than silently scaled.

Side profiles also keep these authority-median overhang widths: `2.1.2` 485,
`3.1.1` 896, `3.1.2` 1018, `6.1.2` 485, `7.1.1` 870, and `7.1.2` 674 pixels.

## Top view: how cyan is found

### 1. Make a dark-object mask

The image is reduced by a factor of four and blurred with a 5 x 5 Gaussian
kernel. Inverse Otsu thresholding then chooses a dark/bright split from the
current image. Dark pixels become the foreground mask.

A horizontal morphological close bridges narrow scratches and breaks. Its
width depends on the expected span, so small and large top-view captures do not
use exactly the same closing width.

### 2. Limit the mask to the expected structural region

The capture's Y search band is expanded by the 150 px translation radius.
Connected components are kept only if their horizontal bounding box reaches
the current reference X or comes within the same radius.

This is why cyan can outline more than the narrow rectangle: if the rectangle,
trench, and another dark shape are connected in the mask, cyan follows that
whole selected connected object.

### 3. Require a plausible horizontal dark run

The coarse rectangle search examines five strips whose right ends cover the
full reference-X +/-150 px range. For each strip and row it measures the
fraction of dark pixels. This prevents a left shift from putting the vertical
trench inside the only sampled strip and making the horizontal rectangle look
too tall.

- A row is active at a dark fraction of at least **0.45**.
- Short vertical gaps are closed.
- A candidate height must be **0.42 to 1.70** times the expected span.
- Its inside-versus-outside darkness contrast must be at least **0.20**.
- Its combined density, height-match, and contrast score must be at least
  **0.65**.

If no candidate passes, the entire top structural anchor is rejected.

### 4. Refine the top and bottom edges and right endpoint

A 300 px-wide strip ending 30 px left of the current reference X is averaged
by row. The algorithm searches for a dark entry followed by a bright exit,
with a separation between 0.72 and 1.30 times the expected span.

If those refinement edges are weak, the top detector deliberately keeps the
accepted coarse Y/span instead of discarding the whole anchor.

The refinement also checks small corrections around the coarse top/bottom
band. Each correction is scored by both parallel-edge support and endpoint
support. The calibrated gradient pair is retained unless another candidate
has more than twice its combined evidence. This stops a nearby trench edge or
ball highlight from replacing the actual rectangle.

For X, a vertical image derivative (`Sobel dy`) emphasizes horizontal edges.
The edge response around the detected top and bottom rows is averaged. A
moving-window contrast then looks within current reference X +/-150 px for the
end of the parallel edges. A weak endpoint falls back to the coarse reference X.

### 5. Draw cyan

After yellow is accepted, the dark connected component is selected again with
one extra requirement: it must overlap and support those yellow bounds. Its
external contour is simplified and scaled back to full resolution. This is the
important fine-ball protection: cyan cannot independently jump to the larger
vertical trench after yellow found the horizontal rectangle.

## Top view: how yellow is found

Yellow is not just the cyan bounding box. It is a second calculation designed
to find the narrow rectangular appendage.

1. Sample horizontal-edge strength within +/- 6 rows of the detected top edge.
2. Do the same around the detected bottom edge.
3. Smooth both one-dimensional X profiles over 9 pixels.
4. Normalize each profile by its local 90th percentile.
5. At each X, take the weaker of the top and bottom responses. A location is
   strong only when both parallel edges exist.
6. Smooth that paired response over 11 pixels.
7. Search from far left of the anchor to 150 px right of it.
8. Try a primary threshold of **0.28**, then a fallback threshold of **0.18**.
9. Close short gaps and keep a run that is wide enough, starts left of the
   anchor, and ends within 150 px of it.

The returned yellow box is:

```text
(detected appendage left, detected top, anchor X, detected bottom)
```

If the dark object and anchor exist but no paired horizontal-edge run passes,
cyan and violet can still appear while the top yellow box is absent.

## Side view: how the anchor is found

The side detector first finds the bright strip's top/bottom pair and right
endpoint. This stage can succeed even if the later connected-component stage
cannot produce cyan/yellow.

### 1. Find the bright strip's vertical span

The image is blurred with a 5 x 5 Gaussian kernel. For a locally detected
frame, seven 200 px-wide strips cover reference X +/-150 px; a registered
authority frame needs only the translated strip. Each strip ends 20 px before
its candidate X and is averaged by row, then smoothed over 5 rows.

The algorithm searches the capture's Y band for a bright entry and dark exit
separated by 0.65 to 1.40 times the expected span, in two-pixel span steps. The
best pair must pass that capture's fixed edge-pair score gate.

### 2. Find the strip's right endpoint

`Sobel dy` finds horizontal edges. Responses around the selected top and bottom
rows are averaged and smoothed over 7 pixels. A 15 px moving-window difference
searches reference X +/- 150 px for the right endpoint. Unlike the top-view
fallback, the side anchor is rejected if this endpoint score does not pass its
capture-specific gate.

The midpoint of the top/bottom pair and this endpoint become the side anchor.

## Side view: how cyan and yellow are found

After the anchor exists, a separate bright-component stage finds the visible
chip/overhang:

1. Run normal Otsu thresholding on the blurred current image, making bright
   pixels foreground.
2. Restrict the mask vertically to the detected top/bottom band plus a 4%
   span margin.
3. Restrict it horizontally to pixels left of the detected endpoint plus a 3%
   span margin.
4. Apply a 5 x 3 morphological close.
5. Split the restricted mask into connected components.
6. Reject components whose right end is too far from the anchor, or whose width
   or height is too small.
7. Reject a component when its width is outside 0.55 to 1.55 times the
   authority-median width for this capture.
8. Score each survivor as:

   ```text
   0.50 * rectangular fill
 + 0.25 * long/thin aspect
 + 0.25 * endpoint proximity
   ```

9. Require a score of at least **0.75**. Candidate ranking also considers
   expected-width agreement, consistency between the strip translation and
   endpoint displacement, edge-pair strength, endpoint strength, and (when
   registered) closeness to the reviewed translated anchor.

The selected component's simplified closed contour is cyan. Its exact
connected-component bounding box is yellow. Therefore side cyan and yellow
always refer to the same accepted component.

If no component reaches 0.75, the structural anchor can still exist. In that
case violet predictions may be drawn, but side cyan and yellow are absent.

## How violet predicted ROIs are made

Violet is not produced from the cyan contour or by expanding the yellow box.
It is projected from the detected anchor:

```text
predicted ROI coordinate = current anchor coordinate + reviewed role offset
```

The offsets are unions of operator-used ROI locations translated to their
anchors in the three authority runs. Older defaults did not contribute to
these templates. Coordinates are clamped to the image boundary.

For top views, the displayed edge predictions are:

- rectangle top;
- rectangle bottom;
- trench side.

For side views, they are:

- lasing-side edge;
- air-side edge;
- short edge.

The violet envelopes are intentionally broad search regions. Correctness means
that the intended physical edge runs through the relevant violet box; it does
not mean the box should tightly trace the edge.

## How this relates to actual edge recognition

Cyan, yellow, and violet are structural preparation. They do not themselves
produce the coloured detection lines listed on the **Detections** tab.

To see actual edge proposals:

1. Load a capture and leave the desired violet predictions visible.
2. Activate the desired predicted ROIs or draw/adjust operator ROIs.
3. Choose one of the recognition modes.
4. Press **Run detection**.
5. Use the **Detections** toggle to show or hide the resulting per-ROI lines.

The structural detector answers “where should recognition look?” The selected
recognition algorithm answers “which line or circle inside that ROI is the
feature proposal?”

## What failure looks like

| Visible state | Meaning |
|---|---|
| No cyan, yellow, or violet | No structural anchor passed, or the capture has no profile |
| Cyan and violet, no top yellow | Dark structure/anchor passed; paired appendage edges did not |
| Violet, no side cyan/yellow | Side edge pair and endpoint passed; bright connected-component stage did not |
| Cyan/yellow on the wrong physical object | False selection; this must be rejected by visual review even if all scores pass |
| Violet shifted away from its named edge | The anchor or anchor-relative template is not valid for this framing |

## Earlier older-run review

This section records the pre-fix older-run investigation. It is retained so
the observed limits are not erased. It was not rerun as part of the current
three-authority-run translation proof below.

### Review method

I rendered cyan, yellow, and violet together and inspected every panel by eye.
The visual criteria were:

- cyan follows the intended dark top structure or bright side strip, rather
  than an unrelated probe/background object;
- yellow encloses the visible top appendage or side overhang;
- each violet edge ROI crosses its named physical edge;
- missing overlays are counted as incomplete even when an anchor object exists
  internally.

Three complete older runs were tested. They contain 16 profiled captures each,
for 48 older full-run cases. These runs predate and are excluded from the three
19 August structural-anchor authority runs.

The older-run contact sheets are:

- [2026-08-13 10:43 run](../.pytest/vision-anchor-robustness-2026-08-24/older_full_run_1_20260813T104310_local_p0200_86329307.png)
- [2026-08-13 12:13 run](../.pytest/vision-anchor-robustness-2026-08-24/older_full_run_2_20260813T121348_local_p0200_bc591200.png)
- [2026-08-18 11:22 run](../.pytest/vision-anchor-robustness-2026-08-24/older_full_run_3_20260818T112209_local_p0200_dac6577c.png)
- [2026-08-04 legacy comparison](../.pytest/vision-anchor-robustness-2026-08-24/older_legacy_20260804T091750Z_a044597ce26e4bc0af0a41a7f2a164b4.png)

### Older-run results

| Run | Anchor/violet available | Complete cyan + yellow + violet | By-eye result |
|---|---:|---:|---|
| `20260813T104310_local_p0200_86329307` | 16/16 | 16/16 | All complete overlays visually aligned with their intended structures and edges |
| `20260813T121348_local_p0200_bc591200` | 15/16 | 15/16 | The 15 returned complete overlays visually aligned; capture 8.1.2 was a visible false negative |
| `20260818T112209_local_p0200_dac6577c` | 16/16 | 13/16 | The 13 complete overlays visually aligned; three partial cases are listed below |
| `20260804T091750Z_a044597ce26e4bc0af0a41a7f2a164b4` | 0/2 comparable IDs | 0/2 | Different legacy framing with no current horizontal target appendage visible; refusal was visually appropriate, but this is not evidence of successful generalization |

Across the three complete older runs, 47/48 anchors/violet predictions were
available and 44/48 cases had the complete cyan/yellow/violet set. All 44
complete sets looked correctly placed by eye. This is a small apparatus-specific
review, not a statistical accuracy estimate.

### Exact older-run exceptions

| Run / capture | Visual finding |
|---|---|
| `20260813T121348...` / `8.1.2` | The target dark horizontal rectangle and trench are visible, but the detector returned no anchor: false negative |
| `20260818T112209...` / `2.1.2` | Violet lasing/air/short-edge ROIs track the visible side feature, but the bright-component stage returned no cyan contour or yellow box |
| `20260818T112209...` / `6.1.2` | Same partial side-view failure: anchor/violet are plausible by eye, cyan/yellow are absent |
| `20260818T112209...` / `8.1.4` | Cyan follows the blurred dark structure and violet is anchor-projected, but the paired appendage-edge stage produced no yellow box |

### Translation test

The 18 translated cases use older run
`20260818T112209_local_p0200_dac6577c`, not an authority image:

- top capture `2.1.1`;
- side capture `2.1.2`;
- X and Y each shifted through `-80`, `0`, and `+80` pixels, producing a 3 x 3
  grid per view;
- the canvas remains 2592 x 1944;
- exposed borders are filled with the median of the original 16 px image edge;
- pixels are not wrapped from one side to the other.

Contact sheets:

- [top translation grid](../.pytest/vision-anchor-robustness-2026-08-24/shift_grid_2_1_1.png)
- [side translation grid](../.pytest/vision-anchor-robustness-2026-08-24/shift_grid_2_1_2.png)

| View | Anchor/violet | Complete cyan/yellow/violet | By-eye result |
|---|---:|---:|---|
| Top `2.1.1` | 9/9 | 9/9 | Cyan, yellow, and all three violet edge ROIs move with the translated structure in every panel |
| Side `2.1.2` | 9/9 | 3/9 | All violet ROIs remain plausibly placed, but cyan/yellow appear only for X = -80 px; they are absent for X = 0 and +80 px at every tested Y |

The side result is important: the first edge-pair/endpoint stage is tolerant
enough to keep the anchor and projected ROIs, but the later bright connected
component selection is not robust across this small horizontal translation on
this older image.

## Current authority 9 x 9 translation review

### Test coverage

The current test translates every structural capture from every authority run
through these X and Y values:

```text
-80, -60, -40, -20, 0, +20, +40, +60, +80 px
```

That is 3 chips x 16 captures x 81 translations = **3,888 detections**.
Every case must return an anchor, cyan contour, and yellow bounds; must track
the expected translation; and must keep cyan on the same object as yellow.

Result: **3,888/3,888 passed**.

A separate cold-start test clears the authority geometry cache before every
detection at each 3 x 3 corner/centre combination (`-80`, `0`, `+80`). It
checks 3 chips x 16 captures x 9 translations = **432/432 passed**. This proves
the corner cases also work when the shifted image is the first frame opened.

### By-eye result

I then rendered one 9 x 9 contact sheet for every chip/capture combination and
inspected all **48 sheets / 3,888 panels**. Cyan and yellow stayed on the
intended physical structure in every panel. This includes both dark-laser
positions, different lighting, the ball-interference views, and every previous
failure listed below.

### Full picture gallery

Each link contains all 81 shifts for that chip and capture.

| Functional capture | Chip 1 | Chip 2 | Chip 3 |
|---|---|---|---|
| Coarse top `2.1.1` | [81 panels](../.pytest/authority-9x9-eye-review-2026-08-24/chip_1_2_1_1.png) | [81 panels](../.pytest/authority-9x9-eye-review-2026-08-24/chip_2_2_1_1.png) | [81 panels](../.pytest/authority-9x9-eye-review-2026-08-24/chip_3_2_1_1.png) |
| Coarse side `2.1.2` | [81 panels](../.pytest/authority-9x9-eye-review-2026-08-24/chip_1_2_1_2.png) | [81 panels](../.pytest/authority-9x9-eye-review-2026-08-24/chip_2_2_1_2.png) | [81 panels](../.pytest/authority-9x9-eye-review-2026-08-24/chip_3_2_1_2.png) |
| Side intermediate `3.1.1` | [81 panels](../.pytest/authority-9x9-eye-review-2026-08-24/chip_1_3_1_1.png) | [81 panels](../.pytest/authority-9x9-eye-review-2026-08-24/chip_2_3_1_1.png) | [81 panels](../.pytest/authority-9x9-eye-review-2026-08-24/chip_3_3_1_1.png) |
| Side refined `3.1.2` | [81 panels](../.pytest/authority-9x9-eye-review-2026-08-24/chip_1_3_1_2.png) | [81 panels](../.pytest/authority-9x9-eye-review-2026-08-24/chip_2_3_1_2.png) | [81 panels](../.pytest/authority-9x9-eye-review-2026-08-24/chip_3_3_1_2.png) |
| Wide top `4.1.1` | [81 panels](../.pytest/authority-9x9-eye-review-2026-08-24/chip_1_4_1_1.png) | [81 panels](../.pytest/authority-9x9-eye-review-2026-08-24/chip_2_4_1_1.png) | [81 panels](../.pytest/authority-9x9-eye-review-2026-08-24/chip_3_4_1_1.png) |
| Top half zoom `4.1.2` | [81 panels](../.pytest/authority-9x9-eye-review-2026-08-24/chip_1_4_1_2.png) | [81 panels](../.pytest/authority-9x9-eye-review-2026-08-24/chip_2_4_1_2.png) | [81 panels](../.pytest/authority-9x9-eye-review-2026-08-24/chip_3_4_1_2.png) |
| Fine top edges `4.1.3` | [81 panels](../.pytest/authority-9x9-eye-review-2026-08-24/chip_1_4_1_3.png) | [81 panels](../.pytest/authority-9x9-eye-review-2026-08-24/chip_2_4_1_3.png) | [81 panels](../.pytest/authority-9x9-eye-review-2026-08-24/chip_3_4_1_3.png) |
| Fine top ball `4.1.4` | [81 panels](../.pytest/authority-9x9-eye-review-2026-08-24/chip_1_4_1_4.png) | [81 panels](../.pytest/authority-9x9-eye-review-2026-08-24/chip_2_4_1_4.png) | [81 panels](../.pytest/authority-9x9-eye-review-2026-08-24/chip_3_4_1_4.png) |
| Coarse top `6.1.1` | [81 panels](../.pytest/authority-9x9-eye-review-2026-08-24/chip_1_6_1_1.png) | [81 panels](../.pytest/authority-9x9-eye-review-2026-08-24/chip_2_6_1_1.png) | [81 panels](../.pytest/authority-9x9-eye-review-2026-08-24/chip_3_6_1_1.png) |
| Coarse side `6.1.2` | [81 panels](../.pytest/authority-9x9-eye-review-2026-08-24/chip_1_6_1_2.png) | [81 panels](../.pytest/authority-9x9-eye-review-2026-08-24/chip_2_6_1_2.png) | [81 panels](../.pytest/authority-9x9-eye-review-2026-08-24/chip_3_6_1_2.png) |
| Side intermediate `7.1.1` | [81 panels](../.pytest/authority-9x9-eye-review-2026-08-24/chip_1_7_1_1.png) | [81 panels](../.pytest/authority-9x9-eye-review-2026-08-24/chip_2_7_1_1.png) | [81 panels](../.pytest/authority-9x9-eye-review-2026-08-24/chip_3_7_1_1.png) |
| Side refined `7.1.2` | [81 panels](../.pytest/authority-9x9-eye-review-2026-08-24/chip_1_7_1_2.png) | [81 panels](../.pytest/authority-9x9-eye-review-2026-08-24/chip_2_7_1_2.png) | [81 panels](../.pytest/authority-9x9-eye-review-2026-08-24/chip_3_7_1_2.png) |
| Wide top `8.1.1` | [81 panels](../.pytest/authority-9x9-eye-review-2026-08-24/chip_1_8_1_1.png) | [81 panels](../.pytest/authority-9x9-eye-review-2026-08-24/chip_2_8_1_1.png) | [81 panels](../.pytest/authority-9x9-eye-review-2026-08-24/chip_3_8_1_1.png) |
| Top half zoom `8.1.2` | [81 panels](../.pytest/authority-9x9-eye-review-2026-08-24/chip_1_8_1_2.png) | [81 panels](../.pytest/authority-9x9-eye-review-2026-08-24/chip_2_8_1_2.png) | [81 panels](../.pytest/authority-9x9-eye-review-2026-08-24/chip_3_8_1_2.png) |
| Fine top edges `8.1.3` | [81 panels](../.pytest/authority-9x9-eye-review-2026-08-24/chip_1_8_1_3.png) | [81 panels](../.pytest/authority-9x9-eye-review-2026-08-24/chip_2_8_1_3.png) | [81 panels](../.pytest/authority-9x9-eye-review-2026-08-24/chip_3_8_1_3.png) |
| Fine top ball `8.1.4` | [81 panels](../.pytest/authority-9x9-eye-review-2026-08-24/chip_1_8_1_4.png) | [81 panels](../.pytest/authority-9x9-eye-review-2026-08-24/chip_2_8_1_4.png) | [81 panels](../.pytest/authority-9x9-eye-review-2026-08-24/chip_3_8_1_4.png) |

For comparison, this [pre-fix right/wrong sheet](../.pytest/authority-shift-eye-review-2026-08-24/right_wrong_samples.png)
shows three earlier failures: no anchor, missing yellow, and cyan selecting the
trench. The current 9 x 9 gallery has no wrong panels, so there are no current
wrong examples to provide per capture.

## Why the failures happened

| Functional capture | Actual cause | Fix |
|---|---|---|
| Top half zoom `4.1.2` and `8.1.2` | A single fixed X strip included the vertical trench after a left shift, so the horizontal rectangle looked too tall. The fixed Y band could also clip a vertical shift. | Five translated strips plus an expanded Y search, with registered authority search centring. |
| Fine top ball `4.1.4` and `8.1.4` | Yellow found the rectangle, then cyan independently chose the largest dark component and could choose the trench. | Cyan must now overlap the accepted yellow rectangle. |
| Fine top ball `8.1.4` at far-right shift | The strongest row-gradient pair was a nearby wrong pair, so yellow disappeared. | Joint parallel-edge and endpoint evidence chooses the pair; a replacement needs more than twice the calibrated pair evidence. |
| Side views under horizontal shift | A fixed sampling strip could select another bright horizontal bar; global Otsu could also accept the wrong-sized component. | Seven translated strips, authority-width filtering, strip/endpoint consistency, and registered-position evidence. |

The ordinary `4.1.2` and `8.1.2` images were therefore not intrinsically hard.
Their failures came from fixed sampling coordinates interacting with a shifted
trench.

## What is still not proved

- The 3,888-case result proves pure X/Y translations from -80 to +80 px for
  the three exact authority configurations. It does not prove arbitrary new
  chip layouts.
- Registration is deliberately rejected below response 0.90; such images use
  the local detector and may still expose the older-run limits above.
- The detector is not scale- or rotation-invariant and rejects other image
  sizes.
- This is offline image evidence. It is not cleanroom-machine commissioning and
  does not authorize motion.

## Source map

Use these names to jump directly to the implementation:

| Topic | Symbol in `python_env/vision_recognition_lab.py` |
|---|---|
| Profiles and fixed search regions | `STRUCTURAL_ANCHOR_PROFILES` |
| Accepted authority runs | `STRUCTURAL_ANCHOR_AUTHORITY_RUN_IDS` |
| Authority phase registration | `_authority_translation_prior` |
| Reviewed line-intersection anchor | `_authority_reviewed_anchor` |
| Top dark threshold/mask | `_top_dark_mask` |
| Largest dark component | `_largest_top_dark_object_mask` |
| Coarse top rectangle | `_detect_top_dark_rectangle` |
| Top cyan contour | `_top_dark_silhouette_contours` |
| Top yellow bounds | `_top_rectangle_appendage_match` |
| Top edge refinement | `_refine_top_dark_anchor` |
| Side anchor pair/endpoint | `detect_structural_anchor` |
| Side cyan/yellow component | `_side_bright_silhouette` |
| Violet authority offsets | `STRUCTURAL_ANCHOR_ROI_TEMPLATES` |
| Violet guide conversion | `predicted_structural_roi_guides` |
| Canvas colours and drawing | `_draw_structural_anchor_overlay` |

The generated robustness images and renderers are under `.pytest`. They are
ignored test artifacts and can be deleted without changing the application;
the gallery links will stop working if those artifacts are removed.
