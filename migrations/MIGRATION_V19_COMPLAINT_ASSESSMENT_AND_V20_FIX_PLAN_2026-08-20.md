# Migration V19 complaint assessment and proposed V20 fix plan

Date: 2026-08-20  
Scope: repository and archived-run analysis only  
Implementation status: **plan only; no complaint fix was implemented by this review**

## Executive judgement

The newest authoritative evidence is dated 2026-08-19. The active V19
deployment snapshot, final operational JSON, and 20-item complaint report are
under `migrations/move back/`; the three completed chip runs and their
operator-saved grating pictures are active read-only reference data under
`cleanroom code/reference_data/vision_lab_authority/`. Together they are the
baseline to preserve for V20.
Do not rebuild from `migrations/migration_v19/` alone: that directory records
the package deployed at 10:24:46, while the move-back snapshot contains the
machine-saved deployment and the later, value-identical complaint 9 rename.

At the time of this assessment, the combined snapshot and chip corpus had
**459** manifest entries and all passed existence, byte-size, and SHA-256
checks. The chip corpus was later moved out of the migration package without
changing its run/image bytes; each location now has its own checksum manifest.

The three archived runs are real successful-run evidence, but they do not show
that every intermediate decision was correct. All three manifests are marked
completed and all three have a later operator-saved picture with light in the
grating. At the same time, the evidence contains two safety-relevant findings:

1. Complaint 12 is confirmed by the deployed UI code: changing the selected
   role does not clear the armed preview/session. Execute can therefore remain
   enabled with stale vision data.
2. At Ball 2 capture `7.1.2`, chip 1 and chip 3 accepted circles of only
   **13.75 px** and **14.25 px** radius. The physical ball in the same view is
   about **300 px** radius (chip 2's reviewed circle is 299.8 px; Ball 1's
   accepted circles are 282-308 px). These are small internal reflections, not
   the ball boundary. Because `7.1.2` is the refined Y anchor, complaint 3 is
   more serious than the wording "fragile detection" suggests.

I would not commission a V20 motion workflow until both of those paths fail
closed.

## Evidence reviewed

- Complaints: `migrations/move back/MIGRATION_V19_COMPLAINTS_2026-08-19.md`.
- Snapshot lineage and restore notes: `migrations/move back/README.md`,
  `PYTHON_RUNTIME.txt`, and `SHA256SUMS.csv`.
- Deployed implementation: `migrations/move back/deployed_snapshot/`.
- Run evidence and `CHIPS.json`:
  `cleanroom code/reference_data/vision_lab_authority/`;
  - chip 1: `20260819T132016_local_p0200_e06aae4c`;
  - chip 3: `20260819T141025_local_p0200_1a6a2ed1`;
  - chip 2: `20260819T145001_local_p0200_ed3e4cb7`.
- Each run's manifest, accepted capture reviews, annotated/raw images,
  checkpoints, final-placement record, and final image.
- Each chip's later manual grating image and metadata.
- Final operational JSON, including the Ball 2 restart snapshot and the last
  autofocus state.
- Root `MACHINE_CONFIGURATION.md` as required for machine-facing analysis.

## What the run evidence establishes

| Operator label | Archived capture records | Completion | Final spacing readback | Later grating picture |
| --- | ---: | --- | ---: | --- |
| chip 1 | 18 | completed at 11:44:09Z | 649.937 um | present |
| chip 3 | 18 | completed at 12:34:26Z | 649.966 um | present |
| chip 2 | 19 | completed at 13:37:47Z | 649.855 um | present |

Chip 2 has 19 capture records because `6.1.1` has revisions 1 and 2. That
matches the documented Ball 2 restart after the ball fell; it is not an
unexplained archive duplication. The index file's expected run-evidence file
counts (76, 76, and 80 in chronological chip 1/chip 3/chip 2 order) match the
actual folders exactly.

The final-placement records show that controller readbacks reached the current
650 um centre-spacing target to within 0.15 um in all three runs. That proves
the recorded stage target was followed. It does **not** prove that 650 um is
the right optical/visibility target, which is the substance of complaint 20.

The evidence also shows that manual correction was genuinely needed:

- chip 2 and chip 3 use a `hand_drawn` lasing edge at `2.1.2`;
- chip 2 uses a hand-drawn Ball 2 circle and lasing edge at `6.1.2`;
- chip 2 uses a hand-drawn 299.8 px Ball 2 circle at `7.1.2`;
- chip 1 and chip 3 accepted implausible 13.75/14.25 px automatic circles at
  `7.1.2`.

The three grating pictures support the operator's statement that the chips
produced light in the grating. They are outcome evidence, not calibrated
measurements of the ball-to-ball gap or proof that every intermediate role was
correct.

## Priority order

### P0 - stop machine use until fixed and checked

- Complaints 11 and 12: stale Preview/Execute state after a role change.
- Complaint 3: reject physically impossible fine-side circles before they can
  become a refined Y anchor.

### P1 - fix in the first V20 implementation pass

- Complaints 10 and 19: safe-position distance/description/order.
- Complaint 13 plus the final-image evidence gap: replay and original final
  inspection need authoritative setting readbacks.
- Complaint 15: correct `3.1.2`/`7.1.2` exposure before detector retuning.
- Complaint 16: make Ball 1 and Ball 2 use the same midpoint-framing contract.
- Complaint 5: remove the unnecessary no-role popup while retaining evidence.
- Complaint 9: carry the already-written, value-identical rename into V20 and
  regenerate all derived artifacts.

### P2 - empirical tuning after the safety/contract fixes

- Complaints 1, 2, and 4: coarse/dual-view ROI anchoring and line detection.
- Complaints 6, 7, and 8: autofocus speed and workflow integration.
- Complaint 14: operator run labels.
- Complaint 17: choose and verify one fine-top auxiliary-light value.
- Complaint 20: choose and verify a smaller middle gap.

Complaint 18 is withdrawn and should cause no entry-height change.

## Complaint-by-complaint interpretation and proposed fix

### 1. Coarse side-view detection is routinely wrong

**Meaning.** At `2.1.2` and `6.1.2`, the saved ROIs and current detector do not
track the moving dual-view content reliably, especially the lasing edge. Focus
quality is part of the failure, but ROI placement and polarity also matter.

**Fix.** Keep operator confirmation. Add a capture-specific registration step
that locates the large trench and laser-rectangle structures, then translates
separate top-half and side-half ROI groups from those anchors. Do not use one
generic "dark rectangle" rule: the archived images show different polarities
between captures. Run line/circle recognition only after a focus-quality gate
passes. If registration is ambiguous, show no automatic proposal and require
manual placement.

**Close when.** On all six archived `2.1.2`/`6.1.2` images, the intended roles
land in the correct half and on the correct physical edges; then repeat on at
least three supervised new chips, with manual correction exceptional rather
than normal.

### 2. `trench_side_left` is offered in the wrong area at `2.1.1`

**Meaning.** The role is a coordinate origin, not a cosmetic overlay. A bad
default shifts every downstream Machine-X measurement based on it.

**Fix.** In the role setter, author a new `2.1.1/trench_side_left` ROI on the
operator-specified top side of the left trench, preserving search direction
`right`. Promote only that role from a hash-verified current image. Do not copy
the Ball 1 ROI blindly to `6.1.1`; review Ball 2 separately. Add an offline
overlay test that checks the promoted ROI stays inside the intended anchor
region after registration.

**Close when.** The default is visually approved on the machine and automatic
line selection succeeds across repeated new `2.1.1` captures without changing
the Machine-X sign/origin convention.

### 3. Fine-side ball-circle detection can accept a reflection

**Meaning.** This is an acceptance-guard defect, not only a weak detector. The
production defaults have no `expected_radius_px`, and the UI chooses a
highest-scoring circle even when its size is physically impossible. The two
13-14 px accepted Ball 2 results are direct evidence.

**Fix.** Require an operator-reviewed `expected_radius_px` for the ball circle
at `3.1.2` and `7.1.2`. Constrain the circle search and final candidate
selection to a reviewed radius band; initially evaluate roughly +/-15 percent
around the reviewed value, then set the actual tolerance from the six archived
images and supervised repeatability. If the calibration is missing or no
candidate is in band, return no proposal and keep Execute disabled. Also add a
geometry sanity check before storing the refined Y anchor so a tiny reflection
cannot pass even if a detector regresses later.

Use the new 100000 exposure from complaint 15 before judging whether any more
circle-algorithm change is needed.

**Close when.** All archived `3.1.2`/`7.1.2` images select the outer ball
boundary or fail closed; the two small-reflection candidates are rejected by
tests; and supervised current-exposure captures pass.

### 4. Dual-view ROIs need physical anchors

**Meaning.** Static pixel ROIs are being asked to survive frame-to-frame
translation in an image containing two different views.

**Fix.** Implement a two-stage detector: (1) find and validate the trench and
laser-rectangle anchor geometry with capture-specific polarity; (2) transform
the subordinate role ROIs and run the existing role detectors. Keep independent
transforms for the direct and mirror halves. Store anchor confidence,
transform, and rejection reason in the review evidence. Use
`large_transition_hough` only if offline tests show it detects the correct
physical boundary; its name alone is not evidence that it is suitable.

**Close when.** Anchor detection is repeatable on all archived coarse dual-view
images and on new machine images under each capture's real lighting preset.

### 5. `2.2.1`/`6.2.1` should capture evidence without a popup

**Meaning.** These captures have no required roles and contribute no new
measurement, but `CAPTURE_FOCUS_POLICY` forces the review UI anyway.

**Fix.** Remove the explicit no-role exception that enables the UI/focus path
for these IDs. Keep the Grab, settings/readbacks, raw image, review/evidence
record, checkpoint, and manifest entry. Create a programmatic no-role accepted
record instead of relying on a human to submit an empty review.

**Close when.** Both captures produce the same evidence inventory and hashes
without launching a Tk subprocess, and Replay still includes their recorded
camera/settings state as intended.

### 6. Autofocus is too slow

**Meaning.** The proposed 5-sample window is plausible, but neither it nor a
50 ms settle delay is yet proven. The last operational autofocus state records
four 7-point windows (28 samples) from 13:35:43Z to 13:36:24Z, about 41 seconds.
Its `run_id` is blank, so it cannot safely be attributed to a particular chip.

**Fix.** Make the odd window size a single source of truth and derive offsets
from it; remove the separate hard-coded 7s and `(-3..3)` tuple. Add 5-point
algorithm tests and replay saved score traces. On the machine, measure
stationary-image focus scores at 200, 150, 100, 75, and 50 ms after motion and
select the shortest delay whose score distribution is equivalent to 200 ms.
Do not adopt 50 ms from arithmetic alone. Time 5- and 7-sample runs on the same
ROI because a narrower 5-point window can add whole recovery windows.

**Close when.** A stated wall-clock budget is met over repeated runs without a
higher missed-peak, uncertain, or wrong-focus rate.

### 7. Autofocus should happen before known focus-dependent detection

**Meaning.** The current workflow makes a failed recognition the normal cue to
start autofocus.

**Fix.** Do not immediately make autofocus unconditional everywhere. First add
a focus-quality precheck for the captures identified in complaints 1-3. When
the laser-only focus score is below a reviewed threshold, run or explicitly
offer autofocus before role detection. Preserve the operator's ability to
cancel and rerun it. Integrate automatically only after complaints 6 and 8 are
verified.

**Close when.** Known focus-dependent captures no longer begin with a routine
failed detection, without adding incorrect-focus events or unacceptable time.

### 8. Dual-view autofocus can focus on the chip instead of the laser

**Meaning.** Tenengrad reports the strongest gradients inside the focus box;
it does not know which object those gradients belong to.

**Fix.** Give `2.1.2`/`6.1.2` a laser-only autofocus ROI/mask derived from the
validated laser anchor. Explicitly exclude the chip half. Until automatic
anchoring is proven, keep operator placement and show a visible warning if the
box overlaps the excluded chip region. Save the focus ROI and anchor provenance
with the autofocus evidence.

**Close when.** Supervised focus sweeps show the chosen peak sharpens the laser
edges, not merely the chip, on wirebonded and non-wirebonded cases.

### 9. Remove obsolete trench-floor arithmetic without moving the machine

**Meaning.** The current `-200 um` approach target is intentional; its old
derivation used dead physical dimensions and misleading trench-top names.

**Fix.** Retain the active-root rename/direct 50 um air-edge offset already
implemented on 2026-08-19. Carry it into V20, regenerate both measurement-plan
copies and every XSEQ, and add a before/after fixture test proving the coarse
and rise-and-clear targets remain `-200` and `-1100 um`. Do not claim it was
machine-run: the three chips used the same numeric positions, but the renamed
code itself was only import-checked.

**Close when.** Generated artifacts contain no removed key/name, numeric move
plans are identical to the deployed values, and the next supervised run records
the new convention.

### 10. The safe-position move still does not separate the balls enough

**Meaning.** The operator needs more than 40000 um in X/Z, but no replacement
distance or verified target coordinate is supplied. Separately, the deployed
confirmation text says 20000 um while the sequence commands 40000 um.

**Fix.** Correct the text immediately and generate it from
`SAFE_POSITION_RELATIVE_MOVES`; never restate distances by hand. Do not invent a
larger number. During supervised calibration, record current position,
requested move, controller limit, actual stop, and the minimum pose that gives
physical clearance. Prefer named absolute per-axis safe targets with an
explicit margin over ever-larger relative moves. A controller-clamped move must
not count as safe merely because the axis stopped; verify the resulting pose is
inside the defined safe zone.

**Close when.** The operator supplies/approves the calibrated safe targets,
displayed text exactly matches the generated commands, and each axis passes a
one-axis-at-a-time supervised check.

### 11. Preview cannot be refreshed after changing role

**Meaning.** `on_role_changed()` clears selection data but calls only
`cancel_in_progress()`, which clears the drag overlay, not the position preview.

**Fix.** Call the position-preview invalidation path on every role change. To
avoid another one-path omission, introduce one method that clears indicators,
discards the pending result, disables Execute, and increments a preview-state
generation. All state-changing actions should call it.

**Close when.** Switching roles removes the old overlay and a new Preview is
visibly recomputed from the current role state.

### 12. Execute remains armed with a stale session

**Meaning.** Same root cause as complaint 11, but this is a motion-safety bug.
`pending_submit_result` survives a role change and Execute remains enabled.

**Fix.** Apply the shared invalidation above. Add defence in depth: bind every
preview to a digest/generation covering source-image hash, capture revision,
confirmed-role shapes, and the relevant fresh machine readbacks. Recompute or
compare that binding at Execute; reject if anything changed, even if a future
UI path forgets to disable the button.

**Close when.** Automated UI-state tests cover role switch, ROI edit, detection
selection, clear, loaded seed, retake, and readback change. On the panel,
changing any of them immediately disables Execute and requires a visibly fresh
Preview. Until then: after changing a role, do not press Execute.

### 13. Replay omits final-inspection lighting

**Meaning.** Ordinary captures replay saved actual settings. The final record
is not a review document, so its final-inspection settings never become replay
events.

**Fix.** Extend the final-placement record and replay parser together. New
records must store requested final settings, actual readbacks, completeness,
and tolerance. Replay should emit validated setting events after the final
camera/zoom pose and before any final grab. For legacy schema-3 V19 records,
use the recorded requested settings only with explicit legacy provenance; do
not describe them as actual readbacks.

**Close when.** Replay plans for all three archived runs include four final
setting operations in the correct order, and a new supervised run proves the
actual readbacks and image are comparable.

### 14. New runs need an operator name

**Meaning.** The immutable run ID is useful for uniqueness but poor for human
selection.

**Fix.** Keep the generated run ID and folder unchanged. Prompt for a separate,
non-empty `operator_run_label` in a true-main-thread subprocess before creating
run state; cancel should create no run. Store the label in active memory,
manifest, checkpoints, final record, and grating/manual-save metadata, and show
`label - timestamp - short ID` in Replay. Keeping the label out of the path
avoids OneDrive/path-length and sanitisation problems.

**Close when.** Labels survive completion, archive/rename, and Replay discovery;
duplicate labels remain distinguishable by immutable ID.

### 15. `3.1.2`/`7.1.2` exposure is too high

**Meaning.** These two steps still request 200000 even though the adjacent
intermediate side captures were corrected to 100000.

**Fix.** Set only `3.1.2` and `7.1.2` to 100000; keep coax and auxiliary lights
unchanged. Preserve the V19 rule that Retake and Autofocus do not reset the
operator's current lighting. Evaluate complaint 3 after this change before
altering the circle detector further.

The evidence supports the trial: chip 1/chip 3 recorded about 199990 at
`7.1.2` and accepted tiny false circles, while chip 2 recorded about 99995 and
used a correct hand-drawn circle. This is correlation, not proof that exposure
alone fixes automatic recognition.

**Close when.** Machine readbacks are near 100000 on the initial capture and
new images show a usable outer ball edge for both balls.

### 16. Ball 1 needs the same midpoint framing as Ball 2

**Meaning.** Ball 2 centres between its ball and rectangle short edge; Ball 1
currently centres on the rectangle alone.

**Fix.** Add `ball_1_top_ball` to `4.1.1` and `4.1.2`, generalise the Ball-2-only
branch and provenance strings for either target, and derive the role name from
the target. Version the fine-XZ capture/anchor contract because the required
roles and framing semantics change. Author Ball 1 defaults from reviewed Ball 1
images; do not mirror Ball 2 pixel coordinates.

Do not rewrite the three archived V19 runs. Decide explicitly whether they
remain replayable under their recorded V19 convention or become vision-only;
they cannot be represented as if they contained the new Ball 1 role.

**Close when.** Both balls retain the ball and rectangle through both zoom
steps, with matching provenance and contract-validation tests.

### 17. `4.1.3` and `8.1.3` use different auxiliary lighting

**Meaning.** The same anchor view is asymmetric: Ball 1 uses Illu 1/2 = 0.0,
Ball 2 uses 0.9. The complaint says they must match but does not state which
value is correct.

**Fix.** Treat 0.0/0.0 as the leading candidate because Ball 1 already uses it
and V19 removed 0.9 one step later, but do not package that choice without
operator confirmation. Capture an A/B pair at 0.0 and 0.9 on the same pose,
compare line visibility/detection, and choose one preset for both captures.

**Close when.** The operator approves the numeric value and both anchor views
produce reliable line measurements under it.

### 18. Withdrawn Ball 2 entry-height complaint

**Meaning.** The ball was absent because it had fallen, not because the 400 um
entry bias was wrong.

**Fix.** No entry-height code change. Keep the withdrawn record so the accepted
asymmetry is not reopened accidentally. Investigating why the ball fell is a
separate mechanical/process task and is not answered by this package.

### 19. Safe-position order must clear Ball 1 before Ball 2

**Meaning.** The deployed order raises both balls before either completes its
lateral retreat. The requested order is explicitly one complete ball at a time.

**Fix.** Reorder to `Align_Y1`, `Align_X1`, `Align_Z1`, then `Align_Y2`,
`Align_X2`, `Align_Z2`. Wait for and validate each readback before issuing the
next move. Generate the operator description from this ordered structure and
implement together with complaint 10.

**Close when.** Generated XSEQ statement order, displayed text, unit tests, and
a supervised slow-speed run all show the exact requested order.

### 20. The 150 um middle surface gap may obstruct the entry view

**Meaning.** Execution is accurate; the selected geometry may be wrong for
visibility. The replacement gap is not supplied.

**Fix.** Obtain an operator-approved middle surface gap `g` from a supervised
visibility trial. Derive all dependent values from one constant:

- centre spacing = `500 + g` um;
- Ball 1 base X remains 289 um if the 39 um source gap is unchanged;
- Ball 2 base X = `289 + 500 + g` um;
- the +50 um final-only offset continues to shift both together;
- update the convention token, diagnostics, measurement plan, and anchor
  compatibility together.

Before moving, verify the source-side and taper-side clearances and collision
envelope as one geometry, not only the camera view. The archived grating images
do not provide a calibrated way to select `g`, so no numeric value should be
invented from them.

**Close when.** The operator supplies the target gap, both balls remain within
the verified physical envelope, the entry point stays visible, and supervised
final placement succeeds with new-version anchors.

## Additional findings from the snapshot

### A. The original final-inspection record also lacks trustworthy lighting evidence

Complaint 13 is written as a Replay defect, but the archived original runs show
a wider gap. Every final record lists requested settings 24955/0.3/0.9/0.9,
but stores no actual lighting readbacks. Chip 2's final image is almost black:
median 2, mean 4.88, and 81.5 percent of pixels are at intensity 5 or below.
For comparison, chip 1 has median 47/mean 46.11 and chip 3 has median 15/mean
31.66.

V20 final inspection should therefore command settings, wait for the verified
settle interval, query and validate actual readbacks, grab, record both requested
and actual values, and reject/retake an unusably dark or saturated image before
marking the run complete. Merely adding the four requested values to Replay is
not enough.

### B. Python runtime documentation conflicts with the newest machine snapshot

Root `MACHINE_CONFIGURATION.md` says the verified environment is Python 3.10.4
and describes a Python 3.10 interpreter section. The newer move-back
`PYTHON_RUNTIME.txt` says the live snapshot interpreter was Python 3.11.0.
This review does not resolve that conflict. Before restoring or commissioning
V20, verify the actual installed TMPython interpreter/bitness and deliberately
update the authoritative machine configuration. Do not infer compatibility
from repository tests.

## Proposed implementation sequence

1. **Seal the baseline.** Keep `migrations/move back/` read-only and start V20
   from an explicit copy of `deployed_snapshot/`. Preserve the 459-row checksum
   result with the work record.
2. **Safety patch.** Fix complaints 11/12 and add the circle-size fail-closed
   guard for complaint 3. Add regression tests before any other UI work.
3. **Deterministic contract fixes.** Implement complaints 5, 9, 13, 14, 15,
   16, and 19; fix the complaint 10 description drift without yet inventing a
   new distance.
4. **Offline evidence evaluation.** Run the changed detectors and Replay plan
   against all three archived chips. Historical evidence must remain immutable.
5. **Resolve operator decisions.** Obtain the safe-position targets/distance,
   correct `4.1.3`/`8.1.3` auxiliary-light value, target final middle gap,
   autofocus time budget, and automatic-autofocus capture list.
6. **Empirical tuning.** Implement and compare complaints 1/2/4 and 6/7/8 using
   captured evidence and supervised measurements, not guessed constants.
7. **Generate and package.** Regenerate all XSEQs and measurement plans, replace
   the two callable SUB directories as complete directories in the package,
   build exact inventory/hash manifests, and preserve rollback.
8. **Commission in gates.** First UI/no-motion checks, then lighting/camera,
   then autofocus timing, then one-axis safe moves, then one ball at a time,
   then one supervised full chip. Repository success is not machine approval.

## Required validation matrix

### Repository and offline

- Unit tests for every preview-invalidating UI mutation and Execute binding.
- Detector tests on all archived `2.1.2`, `6.1.2`, `3.1.2`, and `7.1.2`
  images, including explicit rejection of the 13-14 px reflections.
- Five- and seven-sample peak-scan tests from one shared odd-window setting.
- Replay-plan tests proving final pose and four settings are present, ordered,
  and version/provenance checked.
- Evidence tests proving `2.2.1`/`6.2.1` still save complete capture records
  without a UI.
- Schema/contract tests for new Ball 1 midpoint roles and historical V19 policy.
- Generator-vs-XSEQ tests for safe-move order, distances, display text, TMPython
  `ParamIn`/`ParamOut`, interpreter name, statement prototypes, and forbidden
  legacy fields.
- Full migration inventory, size, hash, XML/JSON parse, Python compile, focused
  tests, and full suite.

### Supervised machine

- Role change always disarms Execute and requires a new visible Preview.
- Initial `3.1.2`/`7.1.2` exposure readback is near 100000; Retake/Autofocus
  still preserves the operator's later setting.
- Final inspection records actual readbacks and rejects/retakes a black image.
- Replay restores the recorded final lighting, not current panel state.
- Autofocus settle timing is measured and laser-only ROI focus is verified.
- Safe moves are checked one axis at a time, then in Ball 1-complete/Ball
  2-complete order, with limits, interlocks, readbacks, and clearance observed.
- The new final gap and midpoint framing are validated with current-version
  captures and a supervised final placement.

## Decisions still required before V20 can be called complete

1. Calibrated safe X/Z target or replacement travel beyond 40000 um.
2. Approved auxiliary lighting for both `4.1.3` and `8.1.3`.
3. Approved middle surface gap replacing 150 um.
4. Autofocus wall-clock target and machine-measured settle delay.
5. Exact captures on which pre-detection autofocus should run automatically.
6. Historical V19 Replay policy after the Ball 1 midpoint contract changes.
7. Verified current Python/TMPython version and bitness for restoration.

Until these are supplied and machine-checked, they should remain explicit
commissioning gates rather than guessed values in a copy-ready package.
