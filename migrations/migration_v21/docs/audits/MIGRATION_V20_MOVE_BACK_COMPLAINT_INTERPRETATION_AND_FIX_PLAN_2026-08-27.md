# Migration V20 move-back complaint interpretation and fix plan

Date: 2026-08-27

Status: planning only. This document does not change Python, generated XSEQs,
the sealed V20 package, TestMaster/YASE configuration, or hardware state.

## Scope and evidence boundary

This review uses the synchronized move-back complaint package as the
authoritative complaint source and traces each complaint into the exact
snapshot now restored under `cleanroom code`:

- `migrations/move back/MIGRATION_V20_COMPLAINTS_2026-08-27.md`
- `migrations/move back/DAILY_SUMMARY_2026-08-27.md`
- the restored Python, generator, generated XSEQs, tests, and curated run
  evidence in the working folder

The package and restored files are repository evidence only. This review was
performed on the local development computer, not on the TestMaster machine.
Static checks and image replay cannot verify travel limits, collision
clearance, coordinate signs, focus repeatability, illumination, camera timing,
or physical motion.

The proposed fixes below therefore fall into three categories:

- **Repository fix:** behavior can be implemented and tested offline without
  choosing a new physical value.
- **Evidence-led fix:** code structure can be prepared offline, but the final
  parameter or decision requires current machine evidence.
- **Commissioning:** regenerated files must be loaded freshly in YASE and
  exercised under supervision before the complaint can be closed.

## Existing project conventions used by this plan

This plan follows the active executable logic rather than treating the
complaint wording as a standalone specification:

- `python_env/cleanroom_workflow.py` owns geometry, transition state, capture
  roles, axis-to-stage mapping, and move plans.
- `tools/generate_cleanroom_yase.py` owns the copy-ready XSEQ structure. Python
  proposes allowlisted absolute targets; YASE performs `MoveStage`, waits for
  completion, queries fresh readbacks, and reports them back to Python.
- A multi-axis transition is anchored once from its initial `QueryStage`
  readback. It is not recalculated as `current + delta` after every axis move.
- `Align_Y` increases physically upward on the verified machine convention.
  Clearance transitions raise Y before lateral X/Z motion. This sign comes
  from direct machine confirmation recorded in `COMMON_MISTAKES.md`, not from
  guessing image orientation.
- In top view, `trench_side_left` is the Machine-X zero used by
  `top_line_frame()`. Positive Align X is image-right and positive Align Z is
  image-up.
- R owns camera/view setup and line geometry. B inherits R's Camera X/Z and
  Zoom, has its own image and ball circle, and adds no tower setup motion.
- Cyan is independently segmented support. Yellow must be fitted from that
  cyan support. Yellow may be explicitly accepted by the operator but is never
  automatic acceptance.
- Image analysis remains advisory until an operator submits reviewed geometry.
  Any image-derived move still uses the existing run, revision, hash, stage,
  move-count, wait, readback, and stale-plan guards.
- The sealed V20 package is not modified by this plan. A later implementation
  belongs in the user-selected active tree unless a package refresh is
  separately requested.

## Operator decisions incorporated after the first draft

- Complaint 4 applies only to the eight final fine R/B captures; it must not
  spread to coarse or intermediate steps.
- Complaint 6 is intentionally ignored and creates no implementation work.
- Complaint 7 has a fixed physical target: after each ball's rise-and-clear
  transition, the top-view gap from the ball's right edge to
  `trench_side_left` is `100 um`.
- Complaint 8 requires both cyan support and a yellow fitted line for the right
  trench edge. It is not merely an extra manual role.
- Complaints 9 and 10 require experimental detector comparison, conservative
  reusable geometry, and visual inspection of every claimed success. A metric
  alone cannot declare success.
- Complaint 14 adds `Align_Y1 +1000 um` physical height to the Ball 1 park and
  retains the existing `Align_Z1 +500 um` park component.
- Complaint 16 may use a compact `Park` label when the full park text does not
  fit, but preview and Execute must still use the same plan.
- Complaint 18 rejects every old active request and persisted-state schema;
  there is no backward-compatible request allowlist.
- Complaint 19 uses only `2.0`, `1.0`, and `0.5 um` optical steps.

## Overall assessment

| Complaint | Restored-snapshot assessment | Main remaining action |
| --- | --- | --- |
| 1 | Not implemented | Put the existing Start Run lifecycle inside Combined Workflow |
| 2 | Functionally implemented | Retain explicit operator acceptance and regression-test it |
| 3 | Partly implemented | Finish live detector calibration and make the button visibly yellow |
| 4 | Not implemented as requested | Add a fine-only automatic two-pass autofocus lifecycle at exactly eight captures |
| 5 | Implemented | Preserve complete R/B and paired-top fail-closed validation |
| 6 | Intentionally ignored | No implementation work |
| 7 | Exact formula change identified | Change rise-and-clear X gap from 50 to 100 um for both balls |
| 8 | Not implemented consistently | Detect right trench as cyan support plus its own yellow fitted edge |
| 9 | Current retained replay is visibly wrong | Run method trials and require by-eye Ball 2 identity approval |
| 10 | Works for one retained frame and fails the other | Trial shared cyan/yellow methods without capture-coordinate overfitting |
| 11 | Not implemented | Move both balls to guarded starts before normal Ball 1 processing |
| 12 | Approved in principle; safety-critical | Apply the literal +10000 um target change and verify resulting limits/readbacks |
| 13 | Partly present | Complete safe Enter-key behavior and move Execute beside acceptance controls |
| 14 | Park requirement now explicit | Add Y1 +1000 um height while retaining Z1 +500 um; test side lighting separately |
| 15 | Not implemented | Change only deliberate workflow-settle pauses from 200 ms to 50 ms |
| 16 | Confirmed defect | Bind Ball 1's last preview and Execute to the same park plan |
| 17 | Existing exhaustive path is good but slow; random first-improvement is weak | Implement adaptive measured direct search with exhaustive fallback |
| 18 | Not implemented | Introduce one strict canonical request/state schema and reject every old envelope/state |
| 19 | Not implemented | Enforce the exact 2.0 -> 1.0 -> 0.5 um schedule in both optimizers |

The first implementation batch should address lifecycle, stale-plan, and
contract safety before detector tuning or convenience work: Complaints 1, 11,
12, 14, 16, and 18. Complaint 12's literal target arithmetic and Complaint 14's
new Y park component must still be checked against the real machine's limits,
clearances, wait duration, and return path before use.

## Complaint-by-complaint fixes

### 1. Start Run at the beginning of Combined Workflow

**Interpretation.** The primary combined entry point must create and retain one
run identity before it can consume calibration or execute either ball. The
standalone Start Run entry point may remain for development and individual
workflows.

**Current trace.** The generated Combined Workflow performs stage checks,
loads velocities, calls `require_active_run`, requires both calibrations, and
then enters Ball 1. It does not execute `start_run_sequence()` or its
`begin_run` lifecycle. A stale prior run can therefore still be the context
required by the combined entry point.

**Recommended fix.** Extract the existing Start Run lifecycle into a reusable
generator block and call that block immediately after the Combined Workflow's
initial stage/velocity checks. Do not create a second, slightly different run
dialog or run-name validator. The returned run identity must be the same one
seen by every later R/B capture, transition, and final-placement record. A
cancelled or invalid run name must exit before any tower or camera move.

**Acceptance checks.** Generated-XSEQ tests should prove that `begin_run`
precedes all calibration requirements and all `MoveStage` operations, that a
cancel cannot fall through, and that Ball 1 and Ball 2 records carry the same
new run ID. Retain a test showing the standalone Start Run XSEQ still works.

### 2. Explicitly accept satisfactory yellow geometry

**Interpretation.** Yellow detection remains advisory until the operator
explicitly accepts it. Acceptance should copy only supported yellow geometry
into the required role set and must preserve any manual corrections.

**Current trace.** `Accept Yellow` exists. Its handler converts a yellow circle
or supported rectangle edges into roles, preserves already confirmed manual
roles, and does not fabricate `trench_side_right` at `6.1.1R`. That matches the
functional complaint.

**Recommended fix.** Keep this behavior and strengthen tests rather than
redesigning it. Cover yellow absent, partially supported geometry, existing
manual roles, the separate right-trench requirement, stale review revisions,
and operator cancellation. Styling belongs to Complaint 3.

**Closure condition.** Verify the action in the actual Combined Workflow UI on
the machine; repository tests alone do not show that the correct control is
visible and enabled in the loaded YASE/TMPython path.

### 3. Coarse/intermediate side rectangle and yellow button styling

**Interpretation.** The rectangle must be found from trench-relative chip
context rather than an unrelated bright strip or mirror edge. The UI control
that accepts yellow should itself be visibly yellow and readable.

**Current trace.** `_trench_relative_side_detection()` now builds chip/trench
context and ranks cyan-supported yellow candidates for `2.1.2R`, `6.1.2R`,
`3.1.1R`, and `7.1.1R`. Retained offline frames pass, but the daily summary
correctly calls live robustness incomplete. The button still uses
`Accept.TButton`, whose configured foreground is green; there is no dedicated
yellow button style.

**Recommended fix.** Keep the trench-relative model, then label current live
failures by cause: wrong U-horizon, floor leakage, mirror-edge substitution,
wrong lower edge, multiple candidate ambiguity, or rectangle-fit failure.
Tune only the responsible gate against all four affected capture IDs plus the
older authority frames. Do not add a fixed crop or screen-coordinate rule.
Create a dedicated theme-safe yellow style with dark readable text and apply it
only to `Accept Yellow`; verify disabled, hover, and focus states remain clear.

**Acceptance checks.** Replay should report both the selected geometry and the
gate-by-gate diagnostics. The false short strip and mirror edge must fail while
valid coarse and intermediate rectangles remain reviewable. Machine trials
must repeat both balls under normal framing and lighting before threshold
changes are promoted.

### 4. Automatic two-pass autofocus for final fine R/B captures

**Interpretation.** This is not the existing optional `Autofocus + Retake`
button. It is deliberately a **fine-only** change. Exactly these captures need
a mandatory two-pass branch:
`3.1.2R`, `3.1.2B`, `4.1.3R`, `4.1.4B`, `7.1.2R`, `7.1.2B`, `8.1.3R`, and
`8.1.4B`.

**Current trace.** The capture policy can request autofocus generically for
role-bearing captures, and the guarded Camera-Y autofocus machinery already
exists. It does not implement the requested hardcoded fine-capture lifecycle
with a first cyan-only, non-submittable focus-ROI review followed by a fresh
final measurement review.

**Recommended fix.** Add one explicit allowlist for the eight IDs and generate
this state machine for them:

1. Acquire and retain a pre-focus image.
2. Open the review UI in `autofocus ROI` mode: cyan only, editable/drawable,
   clearly labelled, and incapable of producing final roles or enabling the
   normal Execute action.
3. After explicit ROI confirmation, close the UI and let YASE own the guarded
   Camera-Y autofocus moves, waits, and readbacks.
4. Reapply no unrelated movement or lighting setup, acquire a fresh image,
   and reopen the ordinary R/B review for final cyan/yellow measurement.
5. Bind both images, ROI revision, autofocus trace, final image hash, capture
   ID, and run ID in the evidence. Only the post-focus roles may feed motion.

Failure or cancellation in the first pass must not silently fall back to an
accepted pre-focus measurement. Tests should also prove that no coarse or
intermediate capture receives the new automatic branch. The ordinary optional
autofocus behavior outside this allowlist remains unchanged.

**Machine evidence required.** Commission Camera-Y sign, range, focus metric,
sampling repeatability, and post-focus scale/geometry separately for R and B.

### 5. Complete paired R/B provenance validation

**Interpretation.** Every camera-centering plan must validate every source it
claims: both R and B records, and both paired-top records where applicable.

**Current trace.** The loader now compares the complete source identities and
the paired-top list, including capture ID, revision, image hash, and run
binding. Malformed or stale provenance fails closed. This is the right fix.

**Recommended fix.** Preserve it and add a parameterized negative-test matrix
that mutates one field at a time in every source position. Avoid a special
case that only protects the originally observed `3.1.1R` transition.

**Closure condition.** Replay the exact stale-plan incident and then execute a
fresh valid plan under supervision. A repository-generated two-move request is
not evidence that the machine followed it correctly.

### 6. Camera-centering preview wording

**Decision.** Ignore this complaint. Make no UI, overlay, label, motion, test,
or documentation change solely for Complaint 6. Existing camera-centering
behavior remains as restored.

### 7. Fine-top separation between ball and left trench

**Interpretation.** After the ball is raised out of the trench, its fine
top-view position must put the ball's **right edge** exactly `100 um` to the
left of the reviewed `trench_side_left` line. This is required for Ball 1 and
Ball 2. It is a physical tower-X target, not a camera crop or a camera-centering
change.

**Current trace.** `top_line_frame()` defines `trench_side_left` as Machine-X
zero. `rise_and_clear_deltas()` currently targets:

```text
ball centre X = -(ball radius + RISE_AND_CLEAR_X_CLEARANCE_UM)
RISE_AND_CLEAR_X_CLEARANCE_UM = 50
```

Therefore the current ball-right-edge-to-trench-left gap is `50 um`. Both
transition `4.1.0` and transition `8.1.0` use this same formula.

**Recommended fix.** Change `RISE_AND_CLEAR_X_CLEARANCE_UM` from `50.0` to
`100.0`. Keep the existing formula, reviewed top-line frame, coarse X anchor,
and rise-and-clear axis order `Y -> X -> Z`. The resulting invariant is:

```text
trench_side_left_x_um - ball_right_edge_x_um = 100 um
ball centre X = -(250 um radius + 100 um gap) = -350 um
```

The `250 um` radius is the existing 500 um ball geometry, not a new estimate.
Do not change `LASER_CLEARANCE_UM = 100`, which is the separate Z clearance from
the laser rectangle. Do not alter final placement targets.

**Acceptance checks.** Unit tests should assert the constant, Ball 1 and Ball 2
transition deltas, the `-350 um` target relative to the reviewed left trench,
and unchanged Y/Z formulas. The review UI should display the measured/predicted
right-edge gap as `100 um`. Commission both `4.1.0` and `8.1.0` under
supervision before relying on the clearance.

### 8. Detect the right trench as a separate measured role

**Interpretation.** `trench_side_right` must have its own cyan detected support
**and** its own yellow fitted edge, visible in the normal cyan/yellow review.
The operator can then accept or correct that edge exactly like other supported
geometry. It cannot be synthesized from a laser rectangle or assumed symmetric
with the left trench.

**Current trace.** The role appears in a limited current role specification,
but the workflow does not consistently establish which top capture owns it or
provide a robust separate cyan-supported detection. `Accept Yellow` correctly
refuses to invent it. The detector result currently has many cyan contours but
only one `yellow` object, whose type is rectangle or circle; it cannot express
a yellow laser rectangle and a separate yellow trench line in the same R image.

**Recommended fix.** Extend the top-R detector result so it can carry multiple
independent cyan-supported features rather than treating the chosen laser
component as the only cyan geometry. For a capture where the right trench is
visible:

1. extend the strict detector result contract to explicit `cyan_features` and
   `yellow_features` collections, including a supported yellow line type and
   role/provenance for each feature;
2. segment the broad dark top-view structure using the existing adaptive,
   full-frame method;
3. trace a coherent right-trench edge from that cyan support;
4. fit a yellow line directly to those supported pixels;
5. return it with role `trench_side_right`, its support/continuity diagnostics,
   and no relationship inferred from the laser rectangle;
6. let `Accept Yellow` accept this specific fitted line without overwriting a
   manually corrected right-trench role.

Partial, clipped, or ambiguous right-trench support must show cyan candidates
but no yellow line. The manual line tool remains available. The implementation
must compare the current `6.1.1R` role specification with Ball 1 counterparts
and assign the role only at top captures where the edge is actually visible;
it must not invent a symmetric line to make the role set complete.

**Machine evidence required.** The retained compact package is not enough to
declare the best capture or tolerances. Acquire representative frames for both
balls and verify that glare or a laser short edge is not mistaken for the
trench.

### 9. Ball 2 side-ball physical identity

**Interpretation.** The practical failure is simpler than the old wording: at
Ball 2 side captures the detector has repeatedly outlined Ball 1 or a bright
rectangular feature instead of the visible Ball 2. We need to try several
general methods, inspect their overlays by eye, and keep only a method that
finds the physical Ball 2 across framing changes.

**Current trace and visual baseline.** On the retained `7.1.2B` raw image,
visual inspection shows the intended Ball 2 as the distinct circular object on
the right. The current detector returns `OK` for a circle centred near
`(397, 334)` with radius about `293 px`, which wraps the left-side bright
structure rather than that right-hand ball. The reviewed annotation marks the
right-hand ball. The current algorithm therefore fails this retained positive
case and Complaint 9 is not closeable.

**Experimental method plan.** Build an offline comparison harness and try, at
minimum, these reusable families:

1. the current adaptive-mask/gradient/contour candidate generator with its
   ranking features exposed;
2. robust circle fitting from edge pixels with explicit visible-arc coverage;
3. Hough-style circle proposals followed by the same robust boundary fit;
4. dark/bright component separation with straight-edge and rectangularity
   rejection;
5. paired-R contextual scoring using the reviewed side rectangle, camera pose,
   run/capture identity, and active Ball 2 tower—not a fixed pixel location;
6. temporal consistency between coarse, intermediate, and fine Ball 2 side
   captures after compensating only with recorded camera/tower readbacks.

Only broad, reusable priors are allowed: frame dimensions, calibrated radius
range, minimum arc fraction, broad clipping/saturation rules, and relational
geometry from reviewed evidence. Do not add a capture-specific X coordinate,
`rightmost object`, `leftmost object`, or chip-specific crop.

**Required visual evaluation.** For every method/candidate, generate a contact
sheet containing the raw frame, cyan mask/contour, yellow fitted circle, all
rejected candidates, and rejection reasons. A human must inspect the original
resolution and record `correct Ball 2`, `Ball 1`, `rectangle`, `ambiguous`, or
`no usable ball`. Numeric IoU/fit scores are secondary; they cannot overrule an
obviously wrong physical identity. Keep training/tuning images separate from a
held-out run/chip set to detect overfitting.

**Acceptance rule.** The selected method must choose Ball 2 on every held-out
valid Ball 2 frame, reject the known Ball 1 and rectangular distractors, remain
stable under framing shifts, and return no yellow circle when ambiguous. The
operator manual-circle path remains the safe fallback.

### 10. Credible intermediate-side cyan should produce consistent yellow

**Interpretation.** Treat this as the rectangle counterpart of Complaint 9:
try several general cyan/yellow approaches, compare them with the project's
other working top/side algorithms, inspect the output by eye, and reject any
solution that succeeds only through capture-specific coordinates.

**Current trace and visual baseline.** Replaying the current restored detector
on retained images gives different outcomes:

- `7.1.1R`: `OK`, cyan support about `0.995`, with yellow bounds approximately
  `(0, 788)-(776, 852)`; visual inspection agrees that the long lower bright
  side rectangle is the intended feature.
- `3.1.1R`: `NO_TRENCH_REFERENCE`, with no cyan or yellow result even though
  the intended long side rectangle is visible and was manually reviewed.

The algorithm is therefore not uniformly working for the equivalent Ball 1
and Ball 2 intermediate-side tasks.

**Implementation outcome, 2026-08-28.** The current `3.1.1R` reviewed geometry
was confirmed to identify the wrong structure. The review remains immutable
audit evidence, but it was removed from profile provenance and is not used as
calibration or acceptance truth.

A dedicated `cyan_first_chip_horizon_side_rectangle_v2` method now applies only
to `3.1.1R` and `7.1.1R`. It independently enumerates bright lower-band
evidence, requires an image-supported chip/trench horizon above the band, builds
cyan from that structural relationship, and only then permits a lower yellow
rectangle with at least `0.70` cyan support. Ranking uses dimensionless
authority-derived height/gap relationships, horizontal support, cyan
containment, endpoint evidence, and width fit. It has no absolute coordinates,
quadrants, or chip-specific runtime rules. Coarse and refined side methods were
left unchanged.

Acceptance used eight real baselines (`3.1.1R` and `7.1.1R` from three authority
chips plus the retained current run) and the complete 3x3 `-80/0/+80` offset
grid. All 72 panels returned `OK`. Visual inspection confirmed that current
`3.1.1R` selects the lower-left laser bar rather than the upper chip structure,
and current `7.1.1R` retains the intended cyan-above/yellow-lower-bar effect.
The contact sheet and diagnostics are stored under
`vision_lab_output/cyan_first_intermediate_side_2026-08-28_v1/`.

Synthetic coverage includes translation, slight slope, interrupted edges,
saturated upper background, upper-strip distractors, a circular distractor, and
multiple valid rectangles. The repaired replay also passed all authority coarse
cases, six authority fine-side cases, 33 Vision Lab tests, 28 adjacent cleanroom
detection tests, and active cleanroom validation. This is active-tree and
offline image evidence only; no migration package or hardware was changed.

**Original experimental method plan (completed).** Use one harness shared with Complaint 9 and
compare:

1. the current trench-pair plus bright-chip-surface association;
2. the generic side bright-component segmentation and consecutive cyan
   crossing-pair tracker already used elsewhere;
3. broad horizontal edge-pair detection followed by continuity,
   rectangularity, and dark-above/dark-below support;
4. a hybrid that uses the U-shaped trench only as contextual ranking evidence,
   not as a mandatory prerequisite when the actual laser rectangle itself has
   strong cyan-supported geometry;
5. multi-scale preprocessing so the same physical structure survives moderate
   blur/exposure changes without a fixed crop.

Normalize tolerances to frame size, expected calibrated feature size, or
measured cyan geometry. Capture IDs may select a documented view/profile, but
must not select pixel coordinates or per-image magic thresholds. Keep the
false short strip, mirror edge, saturated floor, and upper white field as hard
negative examples.

**Required visual evaluation.** Produce raw/cyan/yellow/rejected-candidate
contact sheets for `2.1.2R`, `6.1.2R`, `3.1.1R`, `7.1.1R`, the fine-side R
captures, all retained authority frames, and held-out new machine frames. A
human must confirm that cyan represents the intended contextual structure and
yellow represents the intended laser rectangle—not merely that the reported
status is `OK`. Record module hash, image hash, profile, metrics, and failed
gates so live and offline results are directly comparable.

**Acceptance rule.** One shared or deliberately view-specific method must pass
held-out Ball 1 and Ball 2 images without accepting the known distractors. If
cyan is credible but yellow fails, the UI must name the failed width, height,
continuity, flatness, support, or ambiguity gate. Ambiguous cases stay manual.

### 11. Move both balls to guarded starting positions first

**Interpretation.** Combined Workflow initialization is intentionally
Ball 1 start, then Ball 2 start, then normal Ball 1 workflow followed by normal
Ball 2 workflow. Neither normal workflow may start while the other ball could
still be left in a trench.

**Current trace.** Combined Workflow enters Ball 1's normal statements before
Ball 2's entry transition. It does not perform both entry moves up front.

**Recommended fix.** Split the existing target workflow generator into a
guarded `entry-to-start` block and a `continue-from-start` block. In Combined
Workflow, after the new run and calibration checks from Complaint 1:

1. query and validate current stages;
2. execute the existing guarded Ball 1 entry plan and verify its readback;
3. execute the existing guarded Ball 2 entry plan and verify its readback;
4. only then continue Ball 1 captures/transitions, park Ball 1, continue Ball 2,
   and perform final placement.

Do not duplicate the entry move inside the later normal block. A failure,
cancel, stale calibration, invalid move count, or readback mismatch in either
entry must exit before the first capture.

**Machine evidence required.** Supervise the first execution from plausible
interrupted-run poses and confirm collision clearance and entry ordering. This
plan reuses existing targets; it does not certify them.

### 12. Additional 10,000 um in manual safe-position X and Z

**Interpretation.** The complaint is confined to the manual safe-position
entry point. It must not change automatic workflow targets.

**Current trace.** The manual sequence currently requests relative moves in
this order: `Y1 +20000`, `X1 -40000`, `Z1 +40000`, `Y2 +20000`, `X2 +40000`,
and `Z2 -40000` um. Its validator currently treats any finite readback,
including a controller-clamped short move, as acceptable.

**Approved arithmetic.** Apply literal positive `+10000 um` to each existing X
and Z relative target; Y is unchanged:

| Stage | Current relative request | Planned relative request |
| --- | ---: | ---: |
| `Align_Y1` | `+20000 um` | `+20000 um` |
| `Align_X1` | `-40000 um` | `-30000 um` |
| `Align_Z1` | `+40000 um` | `+50000 um` |
| `Align_Y2` | `+20000 um` | `+20000 um` |
| `Align_X2` | `+40000 um` | `+50000 um` |
| `Align_Z2` | `-40000 um` | `-30000 um` |

This table means arithmetic addition to the signed request, not 10,000 farther
in each axis's previous direction.

**Recommended fix.** Verify the resulting absolute targets against soft limits,
physical limits, clearance, cables, predicted move duration, and return path.
Then:

- update only `SAFE_POSITION_RELATIVE_MOVES` and regenerate the manual XSEQ;
- display the exact per-axis requested delta before confirmation;
- keep Y-first ordering, stage allowlists, one-axis-at-a-time movement,
  `MoveStage` completion waits, and fresh `QueryStage` readbacks;
- strengthen validation so a wrong-direction move, no movement, non-finite
  readback, or unexplained shortfall cannot be reported as successful merely
  because the value is finite;
- distinguish a reviewed controller-limit clamp from an ordinary mismatch and
  include the requested/observed delta in the log.

**Machine gate.** The numeric plan is now explicit, but acceptable clamp
behavior and the resulting absolute coordinates still require supervised
TestMaster verification. A controller-clamped short move must not be called
successful merely because its readback is finite.

### 13. Keyboard-friendly Start Run and review execution

**Interpretation.** Keyboard shortcuts must invoke the same guarded actions as
visible buttons; they must not create an alternative validation path.

**Current trace.** The Start Run subprocess already calls `focus_set()` on the
entry and binds Return to submission, so the observed problem may involve
window activation or the actual loaded runner. The review UI has entry-specific
Return bindings but no reliable top-level binding that selects the currently
valid primary action. Execute remains visually separated from yellow
acceptance controls.

**Recommended fix.** In Start Run, set focus again via `after_idle`, verify the
entry owns focus after the window becomes active, and route Return through the
same `submit()` callback as the button. In review, define one
`invoke_primary_action()` resolver: accept/confirm only when that action is
enabled and valid; otherwise Execute only when a current preview generation is
active; otherwise do nothing. Ignore Return while a multiline/text-edit field
or modal dialog owns it. Move Execute into the yellow/confirmation action group
without changing its stale-preview guard.

**Acceptance checks.** UI tests must cover disabled actions, missing geometry,
stale previews, focus after launch, repeat Return, and manual mouse use. Verify
the behavior through the actual YASE-launched TMPython process on the machine.

### 14. Raise Ball 1 out of Ball 2's side view; evaluate side lighting separately

**Interpretation.** Positive Align Y is physically upward in this project.
Ball 1 should gain `+1000 um` of Y height when parked so it no longer appears as
the distracting ball in Ball 2's side views. The current `Align_Z1 +500 um`
park remains useful top-view separation and is retained.

**Current trace.** Transition `4.2.0` is anchored after accepted `4.1.4B` and
currently creates one absolute target: current `Align_Z1 +500 um`. It explicitly
claims there is no X/Y park motion. The verified movement convention raises Y
before any lateral X/Z move.

**Recommended park fix.** Make `4.2.0` a two-move plan anchored once from the
same fresh pre-park `QueryStage` readback:

1. `Align_Y1 = pre-park Align_Y1 + 1000 um`;
2. `Align_Z1 = pre-park Align_Z1 + 500 um`.

Do not add Align X, do not add the second move relative to the post-Y readback,
and do not create a Ball 2 park. Preserve the normal allowed-stage,
confirmation, duration, wait, readback, persisted-plan, and failure handling.
The later Ball 1 final-placement calculation must continue to use fresh stage
readbacks/anchors so both park components are accounted for exactly once.

**Park acceptance checks.** Tests must assert Y-then-Z order, exactly two moves,
the two pre-park-anchored targets, no X/Ball 2 park, preview/Execute identity,
stale-plan rejection, and unchanged final absolute placement. On the machine,
confirm that +Y is upward, the move clears Ball 1 from Ball 2's coarse and fine
side images, both targets are within limits, and the later return path remains
clear.

**Separate lighting experiment.** Ball 2 coarse-side lighting currently uses
exposure `200000`, coax `0.05`, and both side lights at zero. Test available
side-light channels/intensities as a controlled image set with actual analog
readbacks. Review trench/chip contrast, saturation, glare, false rectangles,
and Complaints 9/10 detector output. No lighting tolerance or motion blocker is
added, and no setting is selected until machine images support it.

### 15. Reduce intended workflow pauses from 200 ms to 50 ms

**Interpretation.** Change deliberate post-setting workflow pauses, not every
occurrence of 200, and not exposure or safety/operation waits.

**Current trace.** `CAPTURE_SETTINGS_SETTLE_DELAY_MS` is 200 and is emitted
after capture/final-inspection settings. The generator also contains 50 ms
autofocus settle delays. `MoveStage` completion, camera exposure, operator UI,
autofocus sampling, and safety timeouts are separate mechanisms.

**Recommended fix.** Classify every generated `Delay` by source constant and
purpose. Change the intended capture/settings settle constant to 50 ms, update
the lighting documentation and validator, regenerate every affected XSEQ, and
assert that no legacy 200 ms workflow-setting delay returns. Add negative
checks proving that exposure values, `MoveStage` waits/readbacks, autofocus
sampling, operator gates, and safety timeouts are unchanged.

**Machine evidence required.** Confirm that settings readbacks and the first
image after a 50 ms settle consistently reflect the commanded exposure and
lights. If not, retain a purpose-specific longer settle backed by measured
evidence rather than a blanket pause.

### 16. Ball 1 last-step preview must show the park plan

**Interpretation.** The preview after `4.1.4B` must describe the immediate
`4.2.0` Ball 1 park, not a later final-placement target.

**Current trace.** The transition map correctly schedules `park_ball_1` after
`4.1.4B`, but `next_position_indicators()` currently maps `4.1.4B` together
with `8.1.4B` to `FINAL_TARGETS_UM`. This is a concrete preview/execute mismatch.

**Recommended fix.** Make the workflow plan object the single source for both
preview and Execute. For `4.1.4B`, construct the preview from the current
readback plus the exact two-axis park plan returned by `4.2.0`. Use the compact
visible label `Park` if `Ball 1 park: Y +1000 um, Z +500 um` does not fit on the
image, while showing the full targets in the status/details area. Bind its
source revision/hash and preview generation. Keep the Ball 2 final preview
separate and show final-placement geometry only in the final-placement
lifecycle. Clear the park preview whenever roles, image revision, run, or plan
source changes.

**Acceptance checks.** A regression test must compare preview destination and
executed target from the same serialized park plan, prove no final target is
shown at `4.1.4B`, and reject a stale park preview.

### 17. Fast and reliable standalone optical maximum search

**Goal.** Find a strong local maximum of measured grating light from the current
post-placement pose without blindly measuring 81 four-dimensional cells on
every iteration. Every acted-on pose and every displayed score remains camera
measured. The machine moves only `Align_Z1`, `Align_Y1`, `Align_Z2`, and
`Align_Y2`; Align X and camera axes are excluded from optimization.

**Current trace.** The exhaustive optimizer is reliable but expensive: each
iteration measures 80 off-centre poses plus a restored centre, with two frames
per score. The additive first-improvement optimizer randomizes the same 80
neighbors and accepts the first MAD-significant gain. It can be fast when a
good candidate appears early, but its time and path are seed-dependent, and an
early small gain can win before a better nearby direction is measured. Both
currently use `1.0 -> ... -> 0.1 um`. The standalone XSEQ also omits the
requested startup-only Zoom `6000` and exposure `10000` override.

**Chosen design: adaptive measured pattern search.** Replace random neighbor
ordering as the primary fast path with a deterministic, evidence-recorded
direct search:

1. Start at the current post-placement pose. Apply only the optical startup
   overrides: guarded Zoom to `6000`, exposure to `10000`, fresh readbacks, and
   no change to Camera X/Y/Z or illumination. Draw one live draggable grating
   ROI.
2. Measure a two-frame baseline at the current accepted centre. Store the
   median score, two-frame MAD, pose readbacks, images, and hashes.
3. At the current step, poll the eight axial neighbors (`+/-` on each of the
   four Z/Y axes). Try the previous successful direction first. A candidate is
   an improvement only when its measured gain exceeds the MAD-derived
   threshold.
4. A very clear candidate may be accepted early only after a second independent
   two-frame confirmation at that candidate. Otherwise finish the eight-point
   poll and choose the best significant measured candidate, not the first.
5. If the axial poll has no clear winner, measure eight coupled directions from
   a deterministic signed orthogonal basis. This covers multi-axis coupling
   without the full 80-cell grid. Every coupled pose is still reached as normal
   one-axis-at-a-time allowlisted YASE moves anchored to one planned pose.
6. When a candidate wins, move/confirm at that exact measured pose, make it the
   new centre, and repeat at the same step. Maintain a global best measured pose
   independent of the last visited pose.
7. When both axial and coupled polls fail, refine to the next step in the exact
   `2.0 -> 1.0 -> 0.5 um` schedule.
8. At `0.5 um`, rescore the current best and strongest challenger. If noise,
   near ties, inconsistent confirmation, repeated boundary wins, or conflicting
   poll directions make the result uncertain, automatically escalate to the
   existing complete measured 81-cell grid around the current best. Also offer
   an operator `Run full 81-cell audit` action at any review.
9. Finish only after moving all four axes through the guarded path to the
   highest confirmed measured pose. Cancel restores the original
   post-placement pose. Closing the final read-only history releases no move.

This is an engineering adaptation of direct-search polling, not a claim that
the repository implements the published algorithms verbatim. Positive-spanning
poll directions are the basis of mesh/direct-search methods, while noisy
variants motivate using statistical evidence instead of accepting raw score
increases ([Audet and Dennis, MADS](https://doi.org/10.1137/040603371);
[Audet et al., Robust-MADS](https://doi.org/10.1007/s11590-017-1226-6)). The
full-grid escalation is retained because a fast local poll cannot guarantee it
has found the best point in an arbitrary non-smooth four-dimensional region.

**Why this balances speed and quality.** The common clear-slope case needs at
most 8 axial candidates, or 16 with the coupled poll, instead of 80. Strong
early improvements can take even fewer. Difficult/noisy/coupled cases pay for
more measurements, up to the exhaustive grid, rather than pretending that a
fast ambiguous answer is reliable.

**State and resume contract.** Persist the accepted centre, global best,
original pose, step-schedule index, poll basis/order, candidate cursor, every
two-frame score/MAD, threshold, confirmations, escalation reason, and actual
readbacks. Do not persist a free arbitrary `current_step_um`; derive it from
the schedule index. Complaint 18's new canonical schema must reject all current
exhaustive and first-improvement state files rather than resuming incompatible
search geometry.

**UI.** Show current/best score, gain, MAD, threshold, step, poll type,
candidate count, accepted direction, best measured pose, and whether exhaustive
fallback was triggered. Plot only measured cells/paths. A model or ordering
heuristic may select what to measure next, but no predicted score may appear as
a measured cell or become a motion target without a real capture.

**Offline acceptance checks.** Use synthetic smooth, coupled, ridge, flat,
multi-peak, drifting, and noisy score surfaces. Compare total captures and
final measured score against the current 81-cell optimizer. Test early clear
gain, weak gain, false noisy gain, coupled-only gain, escalation, all three step
levels, stale-state rejection, abort restoration, best-pose finish, and no
Camera/Align-X movement or sampling-loop `Delay`.

**Machine commissioning.** Reload the regenerated XSEQ rather than using a
stale open YASE copy. First run shadow/read-only score comparison at fixed
poses, then supervised limited polls. Verify stage repeatability at 2.0, 1.0,
and 0.5 um, score drift, move/readback completion, optical startup settings,
cancel restoration, full-grid escalation, and final best-pose power with an
independent final rescore.

### 18. One strict canonical schema

**Interpretation.** Every active YASE/TMPython runtime API should send and
require one current envelope/state schema. This includes workflow, autofocus,
manual save, replay, exhaustive/adaptive optical alignment, subprocess
requests/results, and shared stage-readback calls. Old loaded YASE envelopes
must fail clearly rather than being echoed as compatible.

**Current trace.** Cleanroom uses schema 3, exhaustive optical uses schema 4,
first-improvement uses schema 5, and each optical module accepts older request
versions. The generator also invokes cleanroom schema 3 stage-readback
validation inside optical sequences. This is internally workable but obscures
stale loaded-file diagnosis.

**Recommended fix.** Create one shared runtime-contract module containing the
new canonical schema constant and exact validator, then import it from every
active TMPython-facing module. Keep a separate `record_type` or `workflow_kind`
discriminator for payload-specific fields. Every active request, response,
subprocess request/result, stage-readback validation, and resumable persisted
state must equal the canonical version exactly.

Remove `COMPATIBLE_REQUEST_SCHEMA_VERSIONS` and every branch that accepts,
defaults, echoes, upgrades, or resumes an old schema. Missing, non-integer,
lower, and higher versions all fail with `expected schema N; received ...`.
Old state files are not migrated in place: archive them as evidence if needed,
start a new session, and instruct the operator to close/reopen the regenerated
XSEQ. Regenerate both optical XSEQs and all cleanroom entry points so no
embedded old version remains.

Data-specific meanings such as capture contract, manual-save contract, overlay
snapshot format, and detector-profile format should use explicitly named
fields such as `capture_contract_version` or `format_version`; they must not
masquerade as alternative runtime `schema_version` values. Historical evidence
may remain byte-preserved and inspectable, but it cannot be loaded as current
operational memory, resumed as active state, or passed into a motion-producing
runtime API.

**Acceptance checks.** Scan active source, generated XML, subprocess runners,
JSON templates, validators, and tests for one version. Exercise every API with
the current version and with missing, string, lower, and higher versions; only
the exact integer passes. Test old state refusal, verify stage-readback calls
use the same version, and test the stale-open-XSEQ error message. This is a
breaking contract change and should be released as one atomic
source/generator/XSEQ/test update.

### 19. Optical step schedule 2.0 -> 1.0 -> 0.5 um

**Interpretation.** Every active optical search path—the adaptive primary path
and exhaustive fallback—must use exactly three step levels. At 0.5 um, an
exhausted MAD-insignificant poll/grid means convergence at the best measured
pose.

**Current trace.** Both modules currently start at 1.0 um and allow refinement
to 0.1 um. UI text and first-improvement completion text also reference the
0.1 um minimum.

**Recommended fix.** Define one immutable schedule `(2.0, 1.0, 0.5)` shared by
the adaptive and exhaustive implementations. Persist only a validated schedule
index; do not accept an arbitrary saved floating-point step. Bump the canonical
state schema from Complaint 18, reject all old optical state, update UI labels
and convergence messages, and make the final 0.5 um exhausted-search branch
move through the normal guarded path to the best measured pose.

**Acceptance checks.** Exercise improving, non-improving, coupled-poll, and
exhaustive-fallback paths at every level. Search Python, state, UI text, tests,
and generated XSEQs for active 0.1/0.25/0.125 step assumptions. Hardware
commissioning must confirm that 0.5 um readbacks and score differences are
repeatable enough to support the requested schedule.

## Recommended implementation order

1. **Lock one contract:** Complaint 18 first. Regenerate every caller and reject
   all old requests/state before producing new evidence.
2. **Fix primary lifecycle:** Complaints 1 and 11. Start one new run, move Ball 1
   to start, move Ball 2 to start, then begin normal Ball 1 processing.
3. **Correct deterministic movement plans:** Complaints 7, 14, 16, and 12.
   Implement the 100 um rise-and-clear X gap, two-axis Ball 1 park, matching
   Park preview, and approved safe-position target arithmetic. Commission each
   changed move separately; do not bundle first machine motion.
4. **Build fine-only autofocus:** Complaint 4, while retaining Complaint 5's
   complete R/B and paired-top provenance validation.
5. **Run detector experiments before choosing thresholds:** Complaint 9 Ball 2
   identity and Complaint 10 side rectangle first, then use the evidence to
   finish Complaint 3 and add Complaint 8's cyan/yellow right-trench edge.
6. **Complete operator flow and timing:** Complaints 2, 13, and 15. Complaint 6
   stays untouched.
7. **Replace randomized optical search:** Complaints 17 and 19 after the
   canonical schema exists. Keep the exhaustive grid as automatic/operator
   fallback and commission the fast path and fallback separately.

Changes should be split into reviewable commits/batches. Do not combine a new
physical motion value with detector threshold tuning or UI styling, because a
failed machine trial would then be difficult to attribute and roll back.

## Expected implementation surface

This is the anticipated active-tree change map, not authorization to edit the
files in this planning pass:

| Area | Likely source owners | Complaints |
| --- | --- | --- |
| Shared strict runtime schema | new shared module under `python_env`; every active TMPython class and subprocess runner | 18, then all runtime paths |
| Run and combined orchestration | `python_env/cleanroom_workflow.py`, `tools/generate_cleanroom_yase.py` | 1, 11 |
| Fine-only autofocus state | `cleanroom_workflow.py`, `cleanroom_review_ui.py`, `cleanroom_autofocus.py`, generator | 4, preserve 5 |
| Rise-and-clear and park plans | `cleanroom_workflow.py`, generator descriptions, movement docs | 7, 14, 16 |
| Manual safe position | generator constants/XSEQ plus `validate_safe_position_relative_move()` | 12 |
| Keyboard/review controls | `_cleanroom_run_name_subprocess_runner.py`, `cleanroom_review_ui.py` | 2, 13, 16 |
| Cyan/yellow experiments | `cleanroom_rb_vision.py`, `cleanroom_rb_step_profiles_v1.json`, a new offline comparison/contact-sheet tool | 3, 8, 9, 10 |
| Timing | workflow constants, generator, lighting documentation | 15 |
| Optical search | both optical modules, generator, optical UI/state, shared schema | 17, 19 |
| Generated artifacts | manual and workflow XSEQ directories, regenerated from the selected active source only | all generator-backed fixes |
| Verification | active validator, focused unit tests, generated-XSEQ contract tests, replay/contact-sheet evidence | all |

When source generation changes, regenerate into an isolated directory first,
inspect the XML contract, and only then replace the selected active generated
directories exactly. Do not overlay-copy and leave stale callable XSEQs.

## Verification matrix before closure

### Repository/offline

- Compile all active Python and run environment import plus `pip check`.
- Regenerate into an isolated directory and compare generator output with the
  selected active XSEQs.
- Parse every generated XSEQ and scan stage allowlists, schema values, move
  counts, waits, and Delay purposes.
- Run the active validator and complaint-specific unit/regression tests.
- Replay retained raw images by image hash, capture ID, profile, and detector
  version; store gate diagnostics with the result.
- Generate native-resolution detector contact sheets and record human identity
  judgements; a passing numeric detector status is insufficient for Complaints
  8, 9, and 10.
- Prove stale run, image, revision, R/B pair, paired-top, preview generation,
  and persisted-state inputs fail closed.
- Compare adaptive optical search against exhaustive measured grids on
  synthetic and retained score traces; report capture count and final measured
  score, not only algorithm completion.

### TestMaster/YASE commissioning

- Confirm the current generated files and TMPython registrations are loaded;
  close/reopen stale XSEQs before testing.
- Verify stage names, signs, velocities, travel limits, interlocks, waits, and
  fresh QueryStage readbacks before any changed motion.
- Exercise one supervised step at a time, beginning from known poses with a
  documented abort/recovery path.
- Retain actual camera/light/stage readbacks, raw and annotated images, run ID,
  capture revisions/hashes, autofocus trace, and operator decision.
- Mark a complaint closed only after its explicit acceptance case and relevant
  failure/cancel case pass on the machine.

## Values that remain deliberately unspecified

This plan does not choose the following because the synchronized local evidence
does not prove them:

- detector thresholds, candidate margins, or final top capture ownership for a
  right-trench edge;
- Ball 2 circle/identity thresholds or capture-coordinate shortcuts;
- the acceptable controller clamp policy for the manual safe-position move;
- a Ball 2 side-light channel, intensity, or timing;
- optical noise/escalation thresholds beyond the existing measured MAD basis;
- any new machine travel limit, collision envelope, velocity, or coordinate
  convention.

Those are blockers to parameter deployment, not invitations to infer values
from screenshots or repository constants.
