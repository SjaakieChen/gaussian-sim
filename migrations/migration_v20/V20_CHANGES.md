# Migration V20 changes - refreshed 2026-08-27

V20 freezes the active cleanroom implementation after the standalone Vision
Lab rebuild, the R/B workflow split, the combined Ball 1 to Ball 2 workflow,
and the post-placement optical-alignment prototype. It supersedes V19 as a
staged package but preserves V18 as the retained recovery predecessor.

## Manual Save contract 2 refresh

- Refreshes V20 to the active Manual Save contract 2 implementation rather
  than leaving the package on the prior archive contract.
- Reads four live camera/light outputs, queries all ten pose axes before one
  CAM_12 grab, queries the same ten axes after it, and records both pose vectors
  and the observed after-minus-before delta in schema-3 archive metadata.
- Preserves SHA-256 verification of the copied BMP and current R/B capture
  provenance. The observed pose delta is diagnostic only; it has no threshold
  and cannot block saving.
- The generated Manual Save XSEQ contains exactly one `Grab`, twenty
  `QueryStage` statements, four `GetAnalogOut` statements, and no `MoveStage`
  or `SetAnalogOut`.
- Synchronizes the runtime module, subprocess bridge, generator, preflight,
  generated XSEQ, and layout placeholder, then reseals the package hashes.

## Capture and vision changes

- Replaces combined recognition captures with 28 operational `R`/`B` capture
  IDs plus visual-only `2.2.1` and `6.2.1`.
- `R` records contain rectangle/line roles only; `B` records contain only the
  matching ball role. Historical combined IDs are not translated into current
  operational evidence.
- Uses the same `cleanroom_rb_vision.py` cyan-to-yellow detector core in the
  cleanroom UI and standalone Vision Recognition Lab.
- Cyan is independent segmentation. Yellow rectangles/circles are supported
  by cyan and cannot redefine it. Detector status/confidence is not a motion or
  submission gate; the editable manual ROI path remains.
- Ships task profiles shared across chips. Expected image geometry is explicit
  calibration and must be replaced for a changed process, Zoom, resolution, or
  chip geometry.
- Starts with an explicit empty `cleanroom_r_b_capture_ids_v2` role-default
  file. Retired combined-name defaults are not mapped; new defaults require
  explicitly reviewed same-name evidence.

## Review and autofocus changes

- Every recognition capture shows unfocused cyan/yellow, runs the existing
  Camera-Y autofocus from yellow or an operator ROI, reacquires, then reopens
  the same R/B UI with freshly calculated cyan/yellow for accepted review.
- Pre-focus review never becomes accepted measurement evidence.
- Paired B inherits Camera X/Z and Zoom from R and introduces no tower setup
  motion. Each R and B may have its own Camera-Y autofocus result.
- Raw R/B pixels are deliberately combined without correcting Camera-Y-induced
  scale or registration differences. This remains a commissioning limitation.
- Autofocus schema is 4 with five-position scans and a 25 um refinement floor,
  as already established in the active predecessor before this package.

## Workflow and movement changes

- Adds `SUB_CleanroomCombinedWorkflow_Guarded.xseq` as the primary sequence:
  Ball 1, Ball 1 park, Ball 2, Ball 2 final placement, Ball 1 final placement,
  final inspection, and run completion.
- Keeps the individual Ball 1, Ball 2, and Final Placement XSEQs as development
  entry points generated from the same blocks.
- Changes pre-fine rectangle viewing clearance from 50 to 100 um.
- Adds exactly one Ball 1 `Align_Z1 +500 um` relative park after `4.1.4B` and
  before Ball 2 entry. It adds no Ball 1 X/Y park and no Ball 2 park.
- Final absolute targets, final Ball 2 then Ball 1 order, stored positions,
  established coordinate signs, camera inspection pose/settings, and all
  other movement formulas remain unchanged. Final Ball 1 placement accounts
  for the earlier park through the normal current-position delta.

## Separate optical-alignment prototype

- Adds `SUB_CleanroomOpticalAlignment_Guarded.xseq` and
  `cleanroom_optical_alignment.py` as a separately started post-placement tool.
- The operator draws the trench/waveguide target box and grating-output box.
- If trench light is missing, ten additional Ball 2 Y levels are sampled at
  1 um intervals from -5 through -1 and +1 through +5 um around the already
  sampled starting pose.
- A selected Y frame is physically revisited and reacquired before Z logic.
  A visible trench point is followed in 1 um Z steps; `+Align_Z2` moves the
  top-view spot upward toward smaller pixel Y. Losing the point restores and
  restarts instead of entering a blind Z search.
- Grating brightness is the median of three fresh-frame luminosity scores.
  Six-axis gradient probes produce a combined proportional update. The step
  begins at 1 um and halves after a non-improving proposal to 0.1 um. There is
  no invented Z or optimizer position box.

## Bugs corrected while sealing V20

- Restored R/B lighting copies for refined side and `8.1.3R` to their verified
  predecessor values.
- Removed the incorrect +/-10 um Y interpretation and arbitrary optical Z and
  optimizer bounds.
- Fixed the uncertain-Y operator path so it returns to the accepted frame's Y
  readback before Z alignment.
- Updated the active validator and Role Setter, which still contained retired
  combined capture IDs despite runtime generation using the R/B contract.
- Replaced the silently ignored V19 role-default source with an explicit empty
  current-contract file.

## Validation and commissioning boundary

V20 is validated by `tools/validate_migration_v20.py`, package tests, active
cleanroom/Vision tests, hash verification, and isolated regeneration. These
checks do not establish physical focus, clearance, signs, controller limits,
illumination tolerance, optical convergence, or machine deployment. Follow
`MACHINE_CONFIGURATION.md` and commission the route under supervision.
