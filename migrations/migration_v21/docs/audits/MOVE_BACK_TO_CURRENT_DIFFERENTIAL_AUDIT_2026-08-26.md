# Move-Back Snapshot to Current Cleanroom Audit

Date: 2026-08-26

Historical status: this comparison records the review performed before V20 was
sealed. The local `migrations/move back` snapshot described below was later
replaced by a newer recovery snapshot. V20 is now a retained historical
package. Use the active cleanroom documents and hash-sealed V21 package for the
current state; do not treat this audit as a restore procedure. In particular,
the six-axis, schema-4, 0.1 um optical optimizer described later in this dated
record was retired and is not the V21 optical contract.

## Scope and baseline

This audit compares the active `cleanroom code` tree with the latest restored
baseline at `migrations/move back/deployed_snapshot`. The migration tree was
used read-only and was not modified.

- The baseline `SHA256SUMS.csv` contains 220 entries; every recorded size and
  SHA-256 matches (`220/220`, zero missing or changed).
- Direct relative-path inventory: 31 baseline files remain byte-identical, 28
  baseline files differ, and 47 baseline paths have no active counterpart.
  The absent paths are predominantly retired combined-name standard images,
  old benchmark output, and snapshot-only validation material. New R/B,
  combined-workflow, detector, and optical-alignment files have no baseline
  counterpart.
- `git status --short -- migrations` is empty.
- Repository checks are not evidence that machine files were deployed or that
  physical motion, focus, lighting, or signs were commissioned.

## Outcome

The intended workflow changes are internally consistent after the corrections
listed below. Stored positions, established coordinate conversions, final
absolute placement, final placement order, and existing move/wait/readback
conventions remain intact. No detector-confidence, supported-yellow, identity,
or R/B pose-matching motion gate was introduced.

Four defects were found and corrected during this audit:

1. R/B lighting copies for `3.1.2`, `7.1.2`, and `8.1.3R` had drifted from the
   corresponding move-back presets. They now match exactly.
2. The new optical program had interpreted the requested 10 um Y scan as
   `-10...+10 um`, and had invented fixed Z and optimizer position boxes. It now
   samples ten additional 1 um levels at `-5...-1,+1...+5 um` around the
   already sampled starting pose, follows a visible trench point in Z, and has
   no invented optimizer position box.
3. If the automatic Y scan was uncertain and the operator accepted its
   strongest frame, the state machine could start Z logic without returning to
   that frame's Y position. It now moves back to that exact `Align_Y2` readback
   and reacquires before any Z correction.
4. A generator helper/comment still described a B-only autofocus capture and
   implied the wrong inherited camera axes. The helper and comment now describe
   the general R/B review capture and the actual rule: B inherits Camera X/Z
   and Zoom; only Camera Y may move through autofocus.

## Intended current differences

| Area | Move-back snapshot | Current active cleanroom |
| --- | --- | --- |
| Capture contract | version 4, combined capture IDs | version 6, `cleanroom_r_b_capture_ids_v2` |
| Active-run contract | implicit older run identity | explicit version 3 named-run identity |
| Recognition steps | combined roles in a capture | 28 R/B review IDs plus `2.2.1` and `6.2.1` visual-only |
| Main workflow | separate Ball 1, Ball 2, final placement entry points | those development entry points plus Combined Workflow containing Ball 1, park, Ball 2, and final placement |
| Pre-fine viewing gap | 50 um | 100 um |
| Ball 1 park | none | exactly one relative `Align_Z1 +500 um` after `4.1.4B` |
| Detector | historical mixed recognition | shared independent cyan segmentation followed by yellow rectangle/circle fitting |
| Autofocus sampling | seven Camera-Y positions, schema 3, 50 um minimum step | five positions, schema 4, 25 um minimum step |
| Top camera centering | older mixed references | ball/laser-short-edge midpoint for both Ball 1 and Ball 2 chains |
| Post-placement optical alignment | absent | separate operator-reviewed six-axis alignment entry point |

The five-position autofocus and midpoint camera-centering rules were already in
commit `c046140`; they are current conventions rather than accidental changes
from the uncommitted R/B work.

## Picture, naming, and review lifecycle

- Operational captures use only the new names. Historical combined IDs are not
  virtually mapped into new accepted R/B evidence.
- Each R/B recognition step grabs an unfocused frame, shows cyan/yellow in the
  visible review UI, lets the operator start or cancel autofocus, closes while
  YASE owns Camera-Y motion, then grabs a fresh focused frame and reopens the
  same R/B review UI.
- The unfocused preview cannot become accepted measurement evidence.
- R records contain rectangle/line roles only. B records contain the matching
  ball role only. `2.2.1` and `6.2.1` remain hashed visual evidence without a
  role-review popup.
- R performs the logical view setup. Its paired B performs no Camera X/Z, Zoom,
  or tower setup motion. B may obtain a different Camera-Y autofocus result.
- R and B revisions and image hashes are both bound into downstream anchors.
  Their pixels are currently combined without compensating for differing
  Camera-Y focus/scale. This is a deliberate development assumption and still
  needs physical evaluation.
- Deleted combined-name standard images are not silently reused. Current-name
  captures without a real standard remain explicitly unavailable rather than
  inheriting an old picture.
- The detector result is advisory in the cleanroom UI. Missing yellow keeps
  cyan visible and leaves the existing editable manual ROI path available.

## Memory and evidence

- The checked-in `cleanroom_vision_memory.json` has schema 3, contains only the
  two calibrations, and has no active run or captures. It cannot supply current
  R/B motion evidence.
- A new named run records active-run contract 3, capture contract 6, and the new
  capture-ID scheme. Starting it clears run-scoped capture/transition state but
  preserves Ball 1 and Ball 2 calibrations.
- Old or incompatible run/capture contracts are rejected before their evidence
  is reused. This is contract compatibility, not a detector-quality gate.
- Accepted captures retain source image hash, review revision/hash, fresh stage
  readbacks, settings readbacks, and autofocus evidence. Retakes invalidate the
  same downstream dependencies as before.

## Movement and calculation invariants

- The ten stored position IDs and all stored numeric values are exactly equal
  to the move-back snapshot.
- Entry order remains Y-clearance, Z, X, Y-final. Coarse transition remains
  X, Z, Y. Rise/clearance remains Y, X, Z. Final placement remains X, Z, Y.
- Side geometry still uses the lasing/short intersection as `side_y_down=0`,
  with Machine Y opposite image-down, and the reviewed lasing-to-air separation
  as the 150 um scale.
- Top geometry still uses the reviewed 500 um laser reference separation and
  the left reference as Machine-X/source zero. Coarse Z still aligns the ball
  center to the reviewed laser bottom line.
- Synthetic old/current formula replay produced identical coarse moves for
  both balls. The only rise differences are the intended extra 50 um clearance:
  Ball 1 Z increases by 50 um and Ball 2 Z decreases by 50 um.
- Ball 1 park creates one Z-only relative move. There is no Ball 1 X/Y park and
  no Ball 2 park.
- Final placement remains Ball 2 (`9.1.0`) then Ball 1 (`9.2.0`). The final
  absolute targets, 650 um center spacing, camera pose, lighting, and completion
  logic are unchanged. Regression replay proves the earlier +500 um park
  reduces the later Ball 1 relative Z delta by 500 um while leaving its final
  absolute target unchanged.

## Guard and blocker audit

No new detector-confidence, object-identity, supported-yellow, or paired-pose
blocker exists in the active workflow/generator. Current validation conditions
are limited to these categories:

- existing stage fiducial, velocity, wait, move-count, stage allowlist, and
  readback patterns;
- active run and capture-contract compatibility;
- required reviewed R/B records before a formula can consume them;
- stale preview/revision invalidation;
- the visual-only no-review contract;
- basic named-run validity/collision handling;
- a sanity check on the requested +500 um park target.

The optical entry point has no detector-confidence gate and no arbitrary
position box. It does retain the six-axis stage allowlist, move/wait/readback
ownership in YASE, and editable operator review. Those are mechanism/safety
boundaries, not new image-quality blockers.

## Optical alignment after correction

The separate optical sequence starts from the current post-placement pose. The
operator draws a trench/waveguide target box and a grating-output box.

1. Three fresh frames are scored at the current pose.
2. If trench light is absent, ten additional Ball 2 Y levels are measured at
   1 um intervals over a centered 10 um span. The brightest present level wins;
   uncertain evidence is shown to the operator.
3. The machine returns to the selected Y level and reacquires. A visible trench
   point is then followed with 1 um `Align_Z2` moves until its image Y lies in
   the drawn target box. Top-view sign is explicit: `+Align_Z2` moves the spot
   up, toward smaller pixel Y. Losing the point restores/restarts the cycle.
4. Grating light is checked and explicitly reviewed. If absent, the cycle
   restores/restarts.
5. The optimizer measures the median score of three fresh frames, probes `+/-`
   along all six ball axes, constructs the six-component gradient, and proposes
   all six coordinates together. The largest component moves one current step;
   other axes move proportionally. The step starts at 1 um and halves after a
   non-improving proposal to a 0.1 um minimum. Each iteration freshly rebases
   at the current best and ends in visible operator review.

The luminosity score is the mean positive grayscale excess above the ROI's
local border median. Presence additionally uses a background-subtracted compact
bright component and robust local-noise significance. Presence selects/reviews
the workflow branch; the continuous luminosity score drives the gradient.

## Validation completed

- Generated every active XSEQ from source.
- Preflight passed XML parsing, labels/gotos, exact statement prototypes,
  TMPython fields, JSON paths, generated stage allowlists, and image bridges for
  every workflow and manual entry point.
- Active cleanroom/vision default suite: `193 passed, 6 deselected`.
- Explicit normally ignored Vision Lab and scoring suite: `45 passed`.
- Move-back SHA verification: `220/220` passed.
- R/B lighting-to-historical-capture mapping: zero mismatches.
- `git diff --check`: no whitespace errors; only Windows LF-to-CRLF warnings.

Preflight warnings are environmental: the laptop lacks the vendor
`tmpython.statement` package and the machine's
`D:/TestMasterData/config/Sequencer.ini`. These prevent claiming machine
deployment validation but do not indicate a repository contract failure.

## Still requiring supervised commissioning

- Confirm all physical signs and travel behavior on the machine, especially
  top-view `+Z -> image up`, before allowing unattended optical iterations.
- Confirm the 100 um viewing clearance and the Ball 1 +500 um park are physically
  safe with real tools and controller limits.
- Acquire real same-name R/B runs and evaluate autofocus-induced scale changes
  between paired R and B images.
- Commission optical ROI visibility, illumination stability, presence scoring,
  useful Y-scan coverage, Z convergence, and six-axis step response on hardware.

No offline image, replay, hash, test, or generated-XSEQ result substitutes for
those supervised checks.
