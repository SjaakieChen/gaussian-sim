# Migration V14 complaints - 2026-08-07

This file records operator complaints and requested behavior changes for
Migration V14. It is a requirements log only; entries here do not authorize
code changes.

## Complaints

1. Do not show a YASE popup for every motion.
2. Update the vision UI button presentation and available controls:
   - Make **Accept selected ROI shape** green.
   - Make **Retake** blue.
   - Make **Cancel** red and position it farther away from the other action
     buttons to reduce accidental clicks.
   - Remove **Detect** because detection is automatic.
   - Remove **Run ROI**.
3. Starting a fresh run must allow the Ball 1 workflow to be used again from
   the tower's current position. Requiring the tower to be within `1 um` of
   the previously calibrated `1.1` pickup pose is unintended and blocks
   experimentation.
   - Resolved today: a fresh run now accepts the current tower pose while
     retaining the guarded Y-to-clearance, Z, X, final-Y route. A second entry
     request within the same active run is still rejected.
4. For a hand-drawn rectangle, pressing **Draw** must not remove points that
   have already been placed.
5. The autofocus step sizes are too large when autofocus starts near an
   already well-focused position. It can jump across the focus peak, then
   search in both directions without recognizing that the peak was already
   crossed. Use smaller or adaptive initial steps near focus so the peak can
   be identified without this oscillation.
6. The preview shown after the half-zoom step is wrong or misleading. The next
   operation moves only the camera for the full side zoom, but the preview
   shows the ball as though a ball movement will occur. That step should show
   the camera-only recenter/zoom behavior instead of a ball-position preview.
7. The fine Machine Z calculation is using the coarse-ball circle as its
   scaling object. It should use the appropriate fine top-view rectangle or
   fine side-view rectangle as the scaling reference instead.
8. Required positioning utilities are missing:
   - There is no YASE sequence for moving to a calibration position.
   - There are no camera-to-position YASE files for positions `1.0` and `3.0`.
9. Outside the ball-pickup step, set the illumination values to:
   - `Illu_1 = 0`
   - `Illu_2 = 0`
   - `Illu_Coax = 0.05`
   Do not apply these values during ball pickup; ball pickup requires its own
   illumination settings.
10. For the Ball 2 fine side-view position, move Ball 2 `150 um` to the right
    of the laser rectangle.
11. For measurements of the black material/features, replace the current coax
    and exposure settings with a high-illumination measurement setup:
    - `Illu_Coax = 0.2`
    - `exposure = 2e5` (`200000`)
    The purpose is to strongly illuminate the view so the black features can
    be measured reliably.
12. The Ball 2 fine top camera centering/zoom missed the top edge of the laser
    rectangle. Review the centering target and framing so the full required
    top edge remains visible in the fine top view.

## End-of-day reminder

- When the operator says they are finishing for today, migrate today's
  calibration positions back. Do not perform this action before the operator
  explicitly confirms they are finishing.
- Rename the standard positions so multi-focus positions are clearly and
  consistently identified.
- Review and remove unnecessary required UI recognition shapes for each step.
  In particular, verify whether the trench floor and rectangle should be
  required during the half-zoom step.
- Implement the required overhang behavior and include it in the workflow
  review before the next migration is approved.

## Preview finding

- The preview calculation was accurate for the accepted `2.1.1` snapshot,
  but the displayed preview was no longer current because the camera input
  image had changed.
- The predicted motion completed within `0.213 um` on X, `0.199 um` on Z,
  and `0.030 um` on Y, equivalent to at most about `0.052` preview pixels.
- Refresh the preview before treating it as representative of the current
  camera frame.
