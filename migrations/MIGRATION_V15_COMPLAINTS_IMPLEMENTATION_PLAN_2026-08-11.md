# Migration V15 complaints - approved implementation plan

Date: 2026-08-11

Status: **implemented in root `cleanroom code/`; repository validation passed;
physical machine commissioning remains required**

## Purpose

This plan translates the 25 operator complaints in
`move back/MIGRATION_V15_COMPLAINTS_2026-08-11.md` into a safe implementation,
validation, deployment, and commissioning sequence. It is intended for review
before any root `cleanroom code/` Python, generated XSEQ, configuration, or
machine change is made. This work will not create a V16 migration package.

## Confirmed implementation contract

The following decisions supersede older alternatives and questions elsewhere in
the complaint history:

1. Implement only in the root `cleanroom code/` tree. Do not create V16 and do
   not edit V15 or the returned deployment snapshot in place.
2. This is a clean schema break. Only runs produced by the updated root capture,
   geometry, settings, and evidence contract may be loaded for motion, ROI
   promotion, or workflow resumption. V15 and returned runs remain immutable
   historical evidence and receive no backward-compatibility converter.
3. Split the initial combined coarse capture top-first:
   - `2.1.1` and `6.1.1` are the coarse-top review records;
   - `2.1.2` and `6.1.2` are the coarse-side review records;
   - both records occur before `2.2.0`/`6.2.0` at the existing tower/optical
     pose;
   - the split adds no tower, Camera_X, Camera_Z, or Zoom movement. Only the
     popup-confirmed autofocus loop may move Camera_Y.
4. Before the first coarse-top capture/review for either ball, command exposure
   `200000`, `Illu_Coax = 0.05`, `Illu_1 = 0`, and `Illu_2 = 0`. The coarse-side
   step inherits those verified settings unless the canonical capture contract
   explicitly says otherwise.
5. Replace the top-view rectangle ROI with top and bottom long-edge lines plus
   the selected left trench/reference line. The intersection-to-intersection
   separation is a known physical 500 um. The left trench/reference line is
   Machine X/source zero, and final X targets 289 um and 989 um are measured
   from that line.
6. In the side view, the physical air-to-lasing short dimension is 150 um.
   Increasing `Align_Y1`/`Align_Y2` is physically upward. Positive side Machine
   Z is `P_trench -> P_surface` and maps to increasing `Align_Z1`/`Align_Z2`.
7. Keep the trench selection in the half-zoom side review because refined Z
   depends on it. Show an operator-editable overhang value defaulting to 50 um
   and bind the accepted value to the selected trench geometry and evidence.
8. For manual moves `1.0` and `5.0`, set `Y_final = Y_calibration`, first reach
   and verify `Y_final + 20000 um`, complete all other axis travel while
   elevated, and descend exactly 20000 um to `Y_final`. Both destinations
   command `Illu_1 = 0.9`, `Illu_2 = 0.9`, `Illu_Coax = 0.9`, and exposure
   `10000`. After every explicit setting command, settle for 500 ms and require
   illumination readbacks within +/-0.001 and exposure within +/-1 device unit.
9. For every loaded-position move, restore the complete recorded Camera_X/Y/Z
   and Zoom pose plus only the selected ball's active arm X/Y/Z. Leave the
   inactive arm untouched. Use this approved universal order:
   active-arm elevation and verification; Camera_X; Camera_Z; Zoom; Camera_Y;
   active-arm Z; active-arm X; final active-arm Y; apply settings; final pose and
   setting verification. If current active-arm Y is already above
   `Y_loaded + 20000 um`, retain the higher current Y until the final descent.
10. **Load Run** itself is read-only. **Move to loaded position** is a separate,
    previewed and operator-confirmed guarded action. Restore recorded command
    setpoints as commands; recorded actual readbacks are comparison evidence,
    never new command values.
11. **Resume from here** creates a new run ID with immutable `parent_run_id`,
    source capture/revision/hash, verified restored pose/settings, and imported
    prerequisite references. Resumption is allowed only from a completed
    capture checkpoint, never midway through a transition. The selected capture
    must be freshly grabbed and reviewed under the new run; loaded lines are
    blue editable seeds until accepted. Only that new accepted capture becomes
    current evidence, after which execution continues with the following step.
    Cancelling or failing verification cannot advance the child run and cannot
    modify the parent run.
12. Preserve circle-only autofocus, the editable 45 px default annulus, and the
    seven-sample Camera_Y scan core. Multiple local peaks with one unique highest
    measured sample are `FOCUSED`, retain the diagnostic, disable further
    automatic continuation, and still require `Focused -- stop here`. Ties,
    incomplete scans, and cases without a defensible measured target remain
    uncertain and fail closed.
13. Do not add automatic autofocus between half zoom and final zoom because
    those captures do not share a confirmed circle ROI in one coordinate frame.

## My current understanding

1. `cleanroom code/` is intended to remain the editable source tree. Its Python
   proposes measurements and absolute targets; generated YASE validates the
   response, applies guarded moves, queries actual positions, and records the
   readbacks.
2. `migration_v15/` is a repository-tested staged package. It is not physically
   commissioned and must not be treated as the corrected answer to the new
   complaints.
3. `move back/deployed_snapshot/` is the exact partially working deployment
   returned from the 2026-08-11 machine session. It is evidence and a rollback
   source, not a clean implementation baseline.
4. The returned deployed snapshot contains three useful changes that are newer
   than both `cleanroom code/` and `migration_v15/`:
   - an outside-window autofocus scan starts at the measured outer edge and an
     immediate reversal refines the shared edge;
   - an `UNCERTAIN` autofocus result disables automatic continuation but retains
     explicit operator acceptance of the measured-best point;
   - an accepted/hand-drawn review circle is converted to the circle-ROI schema
     consumed by autofocus.
   These must be deliberately ported into the editable source and normal test
   suite; copying the whole deployed snapshot back would also copy known unsafe
   behavior.
5. The current capture contract still combines top and side roles in `2.1.1`
   and `6.1.1`, still uses a top-view `laser_reference` rectangle, and still
   names the side lines `top`, `surface`, and `end`. Those contracts conflict
   with complaints 5, 7, 8, 10, 14, and 21.
6. Current `2.2.1` and `6.2.1` have no required recognition roles. Autofocus
   availability is inferred from the presence of a ball role, so those side
   confirmations cannot autofocus even though they optically need it.
7. The line-intersection calculation already solves the infinite mathematical
   lines, but side geometry then rejects intersections beyond a 25% segment
   extension. That extra policy conflicts with complaint 9.
8. Current V15 manual moves `1.0` and `5.0` first move the active tower to the
   corresponding saved calibration Y plus 5000 um, then move camera
   X/Z/Zoom/Y, then tower Z/X. They only set exposure and never perform a
   separate final descent. V15 therefore uses `calibration Y + 5000 um` as both
   its travel height and final approach height. It is not currently
   `calibration Y + 10000 um`.
9. The V14 reference-only `1.0`/`3.0` helpers used a different contract: raise
   the active tower 10000 um above their old manually saved final target, move
   laterally, then lower to that target. Those movers were deliberately excluded
   from the V14 deployable package because their final-pose provenance was not
   approved. That temporary V14 raise must not be confused with V15's final
   offset from the trusted `1.1`/`5.1` calibration position.
10. The first coarse-top capture/review step of each ball workflow must
    explicitly command `Illu_Coax = 0.05`, `Illu_1 = 0`, `Illu_2 = 0`, and
    exposure `= 200000` (`2e5`) before capture. Current generated source instead
    commands `Illu_Coax = 0.2` for the first black-geometry capture. Returned
    evidence recorded requested `0.2` and actual readback `0.05`; the new command
    setpoints are clear, but the expected readback tolerances and settle interval
    still require a separate machine contract.
11. The current preview from `2.1.1` describes a later Camera_X/Camera_Z move
    toward `3.1.1` as camera-only, while the generated sequence immediately
    performs tower transition `2.2.0` and captures `2.2.1` first. The displayed
    geometry is not necessarily wrong, but its timing and motion ownership are
    wrong and unsafe to communicate.
12. Current side Y defines physical down as `P_top -> P_surface`. The requested
    physical convention instead makes the air edge physically above the lasing
    edge even though it appears lower in image pixels. The conversion therefore
    needs one canonical, explicitly validated transform rather than role-name
    inference scattered through previews and moves.
13. Current refined side Z defines positive from `P_surface -> P_trench` and
    rejects a trench point on the laser's real left/overhang side. Complaint 24
    requires the opposite signed axis: positive from `P_trench -> P_surface`,
    now confirmed to map to increasing `Align_Z1`/`Align_Z2`.
14. Current role-setter code can discover hash-verified runs and save one whole
    capture's role set with provenance. It is not documented in the main
    operator workflow and it requires all roles for the capture; it does not
    yet support selecting individual roles for promotion.
15. Current preflight reads every XSEQ as UTF-8 before XML validation. Seven
    returned YASE-saved files are Windows-1252 and parse correctly when decoded
    accordingly, so this is a tooling defect rather than proof of corruption.
16. The Phase 3 split is a contract/UI/evidence split, not authorization for new
    tower motion. Newly numbered `x.x.?` actions are circle-popup autofocus and
    retake actions at an existing pose; their only permitted stage motion is
    guarded `Camera_Y` autofocus.
17. The current half-zoom/final-zoom chains do not share one reusable autofocus
    circle. The top pairs `4.1.2 -> 4.1.3` and `8.1.2 -> 8.1.3` use rectangle
    recognition ROIs, not circles. The side pairs `3.1.1 -> 3.1.2` and
    `7.1.1 -> 7.1.2` have separate capture-specific ball circles at different
    zoom scales and image coordinates. Therefore this plan does not add an
    automatic autofocus before every final-zoom capture.
18. The current scan analyzer labels a seven-sample window `uncertain` when it
    contains multiple local peaks even though an earlier check has already
    established one unique highest measured sample. The required operator
    meaning is now `FOCUSED`: leave Camera_Y at that unique measured-best point,
    show `FOCUSED` rather than `UNCERTAIN`, and preserve the multiple-local-peaks
    diagnostic in evidence. Equal-best ties or the absence of a defensible
    measured target remain genuinely uncertain and fail closed.
19. Accepted-capture evidence already contains the run/capture/
    revision identity, raw-image hash, accepted UI roles, exact post-grab machine
    pose, camera/Zoom coordinates, commanded camera settings, and actual setting
    readbacks. It is currently marked `operational_use: false`. The requested
    **Load Run** system must validate evidence created under the new contract
    before it may restore a UI or propose a move. Old V15/returned runs have no
    motion, promotion, or resume compatibility path.
20. **Move to loaded position** restores the selected record's complete camera
    pose/Zoom plus the selected ball's active `Align_*` arm pose. The inactive
    arm remains untouched. Before any camera, Zoom, or active-arm X/Z travel,
    the active arm must reach and verify the confirmed standard clearance of
    `recorded target Y + 20000 um`; its recorded Y target is approached last.
    The approved intervening order is Camera_X, Camera_Z, Zoom, Camera_Y,
    active-arm Z, and active-arm X.
21. A loaded run is resumable only by forking it. After the loaded pose/settings
    are restored and verified, **Resume from here** creates a new run ID linked
    to the immutable parent and requires a fresh reviewed checkpoint capture
    before any later workflow step is treated as eligible.

## Compatible move-back fixes to preserve and integrate

The returned `move back/deployed_snapshot/` must be audited as a source of
machine-exercised fixes as well as a record of complaints. A returned change
should be incorporated when it is compatible with the approved new contract,
can be traced to editable source, and receives repository regression coverage.
It must not be lost merely because other behavior in the same snapshot is
unsafe.

The following returned/shared fixes are already known and should be carried
forward:

1. **Autofocus shared-edge convergence:** preserve the returned `peak_scan.py`
   behavior that starts an outside-window directional scan from the measured
   outer edge. If the next window immediately reverses at that shared edge,
   classify the peak as bracketed and start a centered refinement there with
   half spacing. Retain both positive- and negative-direction regression tests.
2. **Multiple local peaks means focused:** extend the returned autofocus review
   fix. When the seven scores contain multiple local peaks but have one unique
   highest measured sample, classify the outcome as `focused`, move/leave
   Camera_Y at that exact measured-best point, show `FOCUSED` in the UI/status,
   and retain `multiple_local_peaks` as diagnostic evidence rather than an
   operator-facing uncertainty. Disable further automatic continuation and
   leave `Focused -- stop here` enabled for operator confirmation. For other
   uncertain outcomes with a unique measured best, preserve the returned ability
   to accept that point explicitly. Ties or cases without a defensible
   measured-best position must still fail closed and must not invent a target.
3. **Accepted/hand-drawn circle schema conversion:** preserve the returned UI
   fix that converts the review circle's center/radius representation into the
   persisted circle-ROI box schema consumed by autofocus. Extend it so the
   setup dialog may start without a seed and so the operator can explicitly
   confirm, adjust, or newly draw the focus circle.
4. **Configured default ROIs in the machine review UI:** preserve the existing
   behavior that loads capture-specific `role_defaults.capture_defaults`,
   displays them grey, and requires explicit review before they become yellow
   confirmed roles or can unlock Execute. Adapt rather than discard it when
   roles and split capture IDs change.
5. **Historical-run discovery and provenance validation:** preserve the
   existing newest-first evidence-run discovery, manifest/capture/revision
   checks, raw-image SHA-256 verification, run chooser, and synchronized write
   to canonical defaults plus active cleanroom data. Extend this implementation
   to per-role promotion instead of replacing it.
6. **Autofocus scan-and-score core:** preserve the seven measured Camera_Y
   samples, editable ring, exact measured-best repositioning, full evidence,
   stale-frame retake rule, and Camera_Y-only YASE movement boundary. Any
   non-circle focus masks considered in later work must reuse this core
   rather than introducing a second motion policy.

Before implementation, perform a complete semantic three-way comparison of
overlapping files in `cleanroom code/`, `migration_v15/`, and
`move back/deployed_snapshot/`. Classify every difference as one of:

- **compatible bug fix:** port it into editable source and add a focused test;
- **already present:** retain it and add/keep coverage so the redesign cannot
  regress it;
- **YASE save/encoding-only difference:** preserve it as an exact-byte validator
  fixture, but regenerate root XSEQ from the reviewed generator;
- **known conflicting behavior:** do not port it; name the complaint and the
  replacement design that supersedes it;
- **runtime evidence only:** archive it as provenance and never copy it into
  executable source.

Known conflicting behavior includes unsafe/unclear `1.0` and `5.0` travel,
ambiguous old side-role signs, the incorrect overhang side/Z convention, mixed
top/side capture contracts, misleading camera-only preview timing, the old
illumination policy, exposure-only manual settings, seed-required autofocus,
all-or-nothing ROI promotion, and UTF-8-only preflight handling. No whole-tree
copy from the returned snapshot is permitted.

## Safety and scope boundaries

- Preserve `move back/` byte-for-byte as returned evidence. Do not regenerate,
  normalize, or use it as a writable source tree.
- Preserve `migration_v15/` as the V15 staged baseline. Implement only in the
  root `cleanroom code/` tree. Do not create or populate `migration_v16/` or any
  other new migration package as part of this work.
- Trust the authorized V13 manual-coordinate evidence only for the four mapped
  positions `1.1 -> 1.1`, `2.1 -> 2.1`, `3.1 -> 5.1`, and `4.1.1 -> 6.1`.
  Historical V13 workflow logic remains untrusted.
- Keep Python proposal-only. YASE must retain stage allowlists, exact move-count
  checks, positive-velocity checks, synchronous absolute moves, post-move
  `QueryStage`, readback validation, and failure returns.
- Use only the verified TMPython contract:
  `Python_310_PYTHON_AUTOMATION_INTERPRETER`, bare deployed module names, and
  `ParamIn`/`ParamOut`.
- Repository tests and XML validation are not physical
  commissioning. No derived Ball 1 Y or refined Z movement should be enabled on
  the machine until the sign-specific supervised checks below pass.

## Proposed implementation sequence

### Phase 0 - freeze evidence and establish the editable baseline

1. Record hashes for the affected root `cleanroom code/` files,
   `migration_v15/`, and the returned deployed snapshot. Exclude runtime logs,
   bytecode, and editor lock files from the implementation scope.
2. Treat the root `cleanroom code/` tree as the only writable implementation
   target. Do not build a V16 package and do not edit V15 in place.
3. Run the semantic three-way comparison described above and produce a merge
   ledger for every returned difference. Port every compatible bug fix into
   `cleanroom code/`, preserve behavior already present, and add equivalent
   repository tests. Start with the known autofocus convergence,
   multiple-local-peaks-to-focused classification, remaining uncertain
   acceptance, and circle-schema changes.
4. Do not copy returned generated XSEQ files into the source tree. Treat
   encoding-only YASE saves as validator fixtures and regenerate root XSEQ
   later from the reviewed generator.
5. Establish a complaint-to-test traceability table so every complaint has an
   owner, automated checks where possible, and a separately named machine gate.

Exit condition: one agreed editable source baseline, immutable V15/return
evidence, a reviewed disposition for every returned difference, and no
unexplained source-versus-deployment differences.

### Phase 1 - replace duplicated capture policy with one canonical contract

1. Define each capture in one canonical model containing:
   - capture ID, target, position, view, and sequence order;
   - required recognition roles;
   - optional autofocus regions, independent of recognition roles;
   - commanded settings, inherited settings, expected readbacks, tolerances,
     and provenance;
   - the immediate next action, its moving assembly/axes, and any later camera
     plan produced from the same capture.
2. Generate `ROLE_SPECS`, `CAPTURE_SPECS`, capture order, camera-centering maps,
   UI labels, data JSON, measurement plan, and relevant preflight expectations
   from that contract instead of maintaining partially duplicated tables.
3. Because capture roles and capture IDs will change, bump the capture contract
   version and ID scheme. This is an intentional clean break: old run evidence,
   old defaults, and old operational memory must fail closed for Load Run
   motion, ROI promotion, and resumption. Do not build an old-to-new converter.
4. Add an explicit workflow/geometry schema version to saved previews,
   transitions, autofocus evidence, and promoted ROI provenance so an old
   `cleanroom_vision_memory.json` cannot be resumed under new sign conventions.

Exit condition: one reviewable contract determines Python, UI, generated YASE,
data, documentation, and validation expectations.

### Phase 2 - redesign top-view and side-view capture roles

#### Top view

1. Retire `laser_reference` as a directly recognized rectangle.
2. Introduce explicitly labeled top-view line roles for the rectangle's top
   long edge, bottom long edge, and the agreed trench/reference line.
3. Intersect the extensions of the trench/reference line with the two rectangle
   lines and use the distance between those points as the short-dimension pixel
   scale using the confirmed physical short dimension of 500 um. Retain
   near-parallel, degenerate, non-finite, implausible-scale, and image-bounds
   checks.
4. Replace `rectangle_frame()` and all consumers with a line-derived frame. The
   selected left trench/reference line is the confirmed physical Machine X and
   laser-source origin. Measure final Ball 1/2 X targets 289/989 um from that
   line and define the Machine Z axis from the ordered long-edge geometry.
5. Update top predictions, fine X/Z anchors, final ball-to-laser measurements,
   overlays, saved defaults, recognition routing, and tests to consume only the
   new line roles.

#### Side view

1. Replace the ambiguous roles with:
   - `laser_lasing_edge_sideview`;
   - `laser_air_edge_sideview`;
   - `laser_short_edge_sideview`.
2. Enforce the fixed camera-image invariant before computing motion:
   the lasing edge has smaller pixel Y than the air edge. Reject swapped or
   ambiguous assignments.
3. Define physical down once as the vector from the air-edge intersection to
   the lasing-edge intersection. Store that unit vector and the physical scale
   using the confirmed 150 um air-to-lasing short dimension. Every preview and
   Machine Y calculation must call this canonical conversion. Increasing
   `Align_Y1`/`Align_Y2` is physically upward.
4. Continue intersecting infinite lines, but remove the arbitrary requirement
   that the hit be within 25% of both drawn segments. Keep angle separation,
   finite-value, plausible-scale, and bounded-image-extension checks.
5. For overhang/refined Z, accept the real left-hand trench placement. Define
   positive side Machine Z from `P_trench -> P_surface`, not the reverse, and
   map it to increasing `Align_Z1`/`Align_Z2` as confirmed. Document and test
   both physical and machine-axis signs explicitly.
6. Keep the trench selection in the half-zoom side review. Add an
   operator-editable physical overhang field defaulting to 50 um and bind the
   accepted numeric value, selected line/intersection geometry, image hash, and
   pose to the refined-Z evidence. Reject non-positive, non-finite, or
   implausible values rather than silently using the default.

Exit condition: top and side geometry each have one named coordinate frame,
one sign convention, fail-closed validation, and no dependency on retired role
names.

### Phase 3 - split review contracts without introducing tower motion

1. Split each current dual-view capture top-first. Keep `2.1.1`/`6.1.1` as the
   coarse-top records and add `2.1.2`/`6.1.2` as the coarse-side records. Execute
   both before `2.2.0`/`6.2.0` at the already defined optical pose. This split
   must not add, duplicate, or reorder any `Align_X*`, `Align_Y*`, or `Align_Z*`
   tower move. Existing approved tower transitions remain the only tower motion
   in the workflow.
2. Give the two coarse steps separate focus targets, source images, review UIs,
   measurement panels, and scale calculations:
   - the **coarse top** step focuses on its top-view circle and shows only the
     top-view ball/reference lines, top measurements, and top scale;
   - the **coarse side** step focuses on its side-view circle and shows only the
     side ball plus lasing/air/short-edge roles, side measurements, and side
     scale.
   The side UI must not display or require top-view roles, measurements, scale,
   or controls, and the top UI must not display or require side-view equivalents.
   The UI must never offer both role sets merely because their old numeric
   capture ID was shared.
3. Any newly numbered `x.x.?` substep introduced by this split is, for this
   root implementation, an autofocus-and-retake action at the existing
   tower/optical pose.
   Its only permitted stage motion is the guarded autofocus loop on `Camera_Y`.
   It must not move either tower or introduce new Camera_X, Camera_Z, or Zoom
   motion.
4. Before any such autofocus action, open the focus-region UI. Autofocus is
   circle-only for this root implementation: show an existing/default circle as
   an editable
   suggestion when available, or let the operator draw a new circle when it is
   missing. Require explicit confirmation of the circle before enabling the
   Camera_Y scan; cancellation produces no motion.
5. After each coarse autofocus, retake and bind that view's review/measurement
   to its own fresh image hash and Camera_Y readback. Never reuse the pre-focus
   frame or the other coarse view's differently focused frame.
6. Before `2.1.1`/`6.1.1`, command and verify exposure `200000`,
   `Illu_Coax = 0.05`, `Illu_1 = 0`, and `Illu_2 = 0`. The following
   `2.1.2`/`6.1.2` side step inherits that verified setting state and records
   the inheritance provenance; it does not reapply settings inside a retake
   loop.
7. Implement the added side step as a specialized live-pose
   autofocus/retake/review block. It must not call the normal capture setup that
   restores stored Camera_X, Camera_Z, Zoom, or Camera_Y before the popup; only
   the confirmed autofocus loop may change Camera_Y.
8. Rebind the existing camera-centering and tower-transition dependencies to the
   independently accepted top and side records without creating a new physical
   move. A transition must name both source revisions/hashes when it combines a
   top X/Z measurement with a side Y measurement.
9. Revisit invalidation: retaking either source must invalidate every combined
   prediction, transition, and anchor derived from the pair.
10. Update capture order, stored positions/settings, image filenames,
   placeholders, manual-save labels, demo ordering, evidence manifests, role
   defaults, documentation, generated XSEQ, and root preflight inventories.

Exit condition: every review record has one optical view and can be invalidated
independently without leaving a mixed stale transition; generated split-step
sequences contain no tower motion and no new camera motion beyond guarded
`Camera_Y` autofocus.

### Phase 4 - correct settings and the `1.0`/`5.0` manual moves

1. Separate three concepts for each manual destination:
   - arbitrary starting pose;
   - current V15 target `Y_v15 = Y_calibration + 5000 um`;
   - corrected final approach `Y_final = Y_v15 - 5000 um = Y_calibration`;
   - transit-clearance Y, fixed as `Y_final + 20000 um`.
   The active tower must first move vertically to `Y_final + 20000 um` and its
   readback must be validated before any collision-risk camera, tower X, or
   tower Z travel.
2. After the camera and active-tower X/Z targets are reached and validated while
   held at clearance, lower the active tower by exactly 20000 um to `Y_final`.
   Query and validate every moved axis after each synchronous absolute move.
   Do not combine this final descent with any lateral movement.
3. Apply all four destination settings (`Illu_1`, `Illu_2`, `Illu_Coax`, and
   exposure). For both `1.0` and `5.0`, the confirmed values are
   `Illu_1 = 0.9`, `Illu_2 = 0.9`, `Illu_Coax = 0.9`, and exposure `= 10000`
   (`1e4`). Wait 500 ms, read all settings back, require illumination within
   +/-0.001 and exposure within +/-1 device unit, and fail closed if that
   setpoint/readback contract is not met.
4. Make the status text state the exact order, `Y_final`,
   `Y_clearance = Y_final + 20000 um`, active tower, camera moves, exact final
   20000 um descent, and settings. Add preflight checks that reject a manual
   move with exposure-only setup, lateral travel before verified clearance, or
   a final Y move whose start/end delta is not exactly -20000 um under the
   confirmed positive-Y-is-up machine convention.
5. For workflow captures, replace the current implicit illumination rule with
   an explicit per-capture policy. Before the first capture/review step of each
   ball workflow (currently `2.1.1` and `6.1.1`, or their approved split-step
   replacements), explicitly command `Illu_Coax = 0.05`, `Illu_1 = 0`,
   `Illu_2 = 0`, and exposure `= 200000` (`2e5`), wait 500 ms, query all four
   values, require illumination within +/-0.001 and exposure within +/-1 device
   unit, and fail closed before capture if verification fails. The coarse-side
   split step inherits this verified state.
   Later captures must say whether they command new values or inherit previously
   verified values.
6. Persist requested setpoints, actual readbacks, tolerances, and the source of
   any inherited setting in capture evidence. The UI must display these as
   separate fields; it must not show the configuration value as though it were
   the actual machine state.

Exit condition: manual travel cannot move laterally below `Y_final + 20000 um`,
the final descent is an independently validated 20000 um vertical move, manual
destinations restore their complete setting contract, and every capture can
explain its commanded and inherited settings.

### Phase 5 - repair preview semantics and Python error reporting

1. Replace the single undifferentiated next-position overlay with an ordered
   preview model. For the current Ball 1 coarse flow, the equivalent display
   must say, in order:
   - after accepting the source capture, Ball 1 tower transition `2.2.0` moves
     `Align_X1`, then `Align_Z1`, then `Align_Y1`;
   - the next image is side-confirm capture `2.2.1`;
   - only later, before the appropriate zoomed side capture, Camera_X/Camera_Z
     execute the separately stored camera-centering plan.
2. Give tower/ball, camera-only, settings-only, capture, autofocus, and
   no-motion review actions different labels and visual encodings. A blue
   camera frame may never stand in for a tower target.
3. Bind an activated preview to the ordered action IDs, source capture
   revisions/hashes, roles, settings/readbacks, and current machine pose used in
   the proposal. Any change invalidates Execute.
4. Parse Python's returned `status` before branching to the common error path.
   On `ok=false`, display and return that actionable status (for example, no
   active run) while retaining a generic fallback only for missing/malformed
   output. Do the same for autofocus and other Python-backed entry points.
5. Keep raw JSON in the evidence files for diagnosis, but make the operator
   status concise and specific.

Exit condition: the operator can identify exactly what moves after Execute and
why a rejected action failed.

### Phase 6 - deliver circle-only autofocus without changing the proven scan core

1. First port and lock down all compatible returned autofocus fixes in the
   editable source. Add positive- and negative-direction shared-edge tests,
   multiple-local-peaks-focused tests, remaining uncertain operator-acceptance
   tests, review-circle ROI-schema tests, and regressions proving that:
   - multiple local peaks plus one unique highest sample produces `FOCUSED`,
     selects that exact measured sample, and retains the diagnostic in evidence;
   - an equal-best tie does not become focused and produces no invented target;
   - no later UI refactor disables `Focused -- stop here` for an acceptably
     measured uncertain result.
2. Decouple `Autofocus + Retake` availability from required recognition roles.
   Give `2.2.1`, `6.2.1`, and every newly split optical step an explicit focus
   policy.
3. Always open the autofocus setup popup before a new split-step autofocus run.
   If a compatible accepted/default circle exists, display it as an editable
   suggestion; otherwise let the operator draw a fresh circle. Require explicit
   confirmation even for a suggested circle and never silently choose a
   recognition role as the focus target.
4. Store focus circles separately from recognition roles, with capture, view,
   image hash, dimensions, coordinate frame, circle geometry, annulus setting,
   and scoring-mask provenance.
5. Use only the existing editable circle-annulus scoring mask in this root work.
   Defer line, rectangle-edge, and other shape-specific autofocus masks to a
   later separately reviewed increment. Line ROIs used for recognition geometry
   do not become autofocus regions automatically.
6. Keep the seven-sample adaptive `PeakScanController`, exact measured-best
   repositioning, evidence, and YASE `Camera_Y`-only motion loop unchanged. Add
   generator/preflight assertions that every new autofocus substep contains no
   `Align_*`, Camera_X, Camera_Z, or Zoom move.
7. Do not automatically insert autofocus between a half-zoom centering capture
   and its final-zoom capture. The current pairs do not carry the same circle in
   the same image coordinate frame: the top pairs use rectangles, and the side
   pairs store distinct circles at different zoom scales. A future zoom-to-zoom
   autofocus feature would require an explicit ROI reprojection/reconfirmation
   contract and is outside this implementation plan.

Exit condition: focus need, operator-confirmed circle, and recognition roles are
independent; every new focus move remains `Camera_Y`-only, uses the preserved
measured scan policy, and introduces no tower transition.

### Phase 7 - add Load Run, forked resumption, recorded-position navigation, and ROI promotion

1. Add a **Load Run** entry point to the production operator UI using the
   existing newest-first run discovery and validation code. Loading a run is a
   read-only, no-motion action.
2. Show run ID/date, capture IDs, revisions, raw-image hashes, dimensions,
   capture-contract/schema version, completion state, and a clear compatibility
   result. Only runs created under the updated contract are operationally
   compatible. Reject a missing/hash-mismatched or older-schema run for motion,
   ROI promotion, and resumption; do not create a V15 converter or silently
   reinterpret old combined-view roles.
3. Restore the selected run's accepted circles/lines and annotated images so the
   operator can use that run's UI geometry without redrawing it. Mark every
   loaded overlay blue and label it with its source run/capture/revision; do not
   show it as yellow current-session review. Loaded lines may be used with their
   exact archived image and loaded-run calculations. During an explicit resume
   checkpoint review they may also be copied onto the fresh image as blue,
   editable seeds, but they remain unaccepted until the operator confirms or
   adjusts them. Keep loaded seeds separate from current-run evidence and
   canonical defaults.
4. Add a position chooser listing every compatible recorded capture/position in
   the loaded run. For the selected position show:
   - exact `machine_positions_after_grab_um` for camera, Zoom, and recorded
     tower axes;
   - recorded command setpoints for `Illu_1`, `Illu_2`, `Illu_Coax`, and
     exposure;
   - actual setting readbacks and whether the record is complete;
   - current-to-recorded deltas for every axis that would move.
5. Selecting a position only activates a preview. It must not change settings or
   move anything. A separate **Move to loaded position** action must show the
   exact moving assemblies, clearance Y, axis order, targets, settings,
   provenance, and current readbacks, then require explicit operator
   confirmation.
6. For a selected record, target the recorded Camera_X/Camera_Y/Camera_Z/Zoom
   pose and only the target ball's recorded active-arm X/Y/Z pose. Never move or
   restore the inactive arm from the historical record.
7. Apply this elevation-first invariant to every loaded-position move:
   - let `Y_loaded` be the recorded active-arm final Y and use
     `Y_required_clearance = Y_loaded + 20000 um`;
   - freshly query the current active-arm Y;
   - if current Y is below the required clearance, raise to the required
     clearance; if it is already higher, remain at the higher current Y rather
     than descending before lateral travel;
   - query and validate the elevated Y before moving Camera_X/Camera_Y/Camera_Z,
     Zoom, or active-arm X/Z;
   - while holding the arm elevated, move in the approved universal order:
     Camera_X, Camera_Z, Zoom, Camera_Y, active-arm Z, then active-arm X;
   - lower active-arm Y to `Y_loaded` only after all other axes are committed,
     apply the recorded command settings, then query and validate the complete
     final pose and setting readbacks.
8. Python may only validate the loaded record and propose the target/settings.
   Generated YASE must freshly query the machine, enforce stage allowlists,
   limits, fiducials, interlocks, positive velocities, exact move counts,
   the approved universal collision order, synchronous waits, and post-move
   readback checks. The new Load Run YASE block must support the full guarded
   route explicitly; it must not reuse the existing four-move, active-arm-only
   returned-transition loop.
9. Restore the run's recorded command setpoints rather than feeding recorded
   analog readbacks back in as commands. Before taking a new image, query and
   compare the new readbacks against the approved loaded-run setting contract.
   Disable Move when commanded settings, actual readbacks, or tolerances needed
   by the contract are missing.
10. Keep **Load Run**, **Move to loaded position**, and **Resume from here** as
    three separate actions. Loading never moves. Moving never changes workflow
    completion state. Resuming is enabled only after the selected loaded pose
    and settings have been restored and verified.
11. On **Resume from here**, create a new child run ID rather than modifying or
    reactivating the source run. Store immutable `parent_run_id`, source
    capture/revision/hash, schema/contract identity, restored pose/settings
    verification, the chosen continuation point, and explicit references to
    imported prerequisite evidence. Never relabel parent evidence as though it
    were captured by the child run.
12. Permit resumption only from a completed accepted-capture checkpoint. Reject
    a source state that is midway through a transition, has ambiguous applied
    moves, lacks a complete prerequisite closure, or no longer matches the
    latest source revision.
13. After creating the child run, grab a fresh image at the selected checkpoint
    and open review with the parent run's lines/circles as blue editable seeds.
    Require the operator to accept or adjust them. Only the newly accepted
    child-run capture becomes current evidence; only then may execution continue
    with the following workflow step. Cancellation, hash failure, pose/settings
    mismatch, or review failure leaves the parent immutable and the child unable
    to advance.
14. Preserve the complaint-25 default-promotion workflow as a separate action.
   Allow the operator to promote selected compatible roles only; merge them into
   canonical defaults without replacing unselected roles, preserve provenance,
   create a recoverable before-image, and keep promoted defaults grey until they
   are explicitly reviewed in a future run.

Exit condition: the operator can load and inspect one verified new-contract run,
reuse its UI geometry, preview any compatible recorded position, and request a
separately confirmed elevation-first guarded move of the camera/Zoom and active
arm with that run's settings. The inactive arm remains untouched and loading
alone never moves the machine. The operator may then fork a traceable child run,
freshly review the selected checkpoint, and continue only after that new
evidence is accepted.

### Phase 8 - make validators accept YASE saves without weakening content checks

1. Add one XSEQ loader that reads bytes, recognizes supported YASE output
   encodings (UTF-8 and the observed Windows-1252/compatible declaration), and
   returns decoded text plus parsed XML.
2. Use the same decoded content for forbidden-term checks, semantic JSON text,
   label/goto checks, and XML parsing. Do not transcode deployed evidence just
   to make the validator pass.
3. Add fixtures for generator output and exact YASE-resaved output. Assert that
   they produce the same semantic statement contracts while malformed bytes,
   malformed XML, forbidden statements, and unknown prototypes still fail.
4. Update the root `cleanroom code/` preflight/validation tests. Report the
   detected encoding as evidence, not as a warning when it is an accepted YASE
   save. Do not create or modify a migration-package validator.

Exit condition: Ctrl+S-resaved XSEQ files validate directly from their exact
bytes without relaxing semantic or prototype validation.

### Phase 9 - regenerate and test the root tree, then commission in separate gates

#### Repository gate

1. Unit-test line extension, near-parallel rejection, pixel-order invariants,
   side Y and side Z signs, top frame construction, stale-schema rejection,
   Load Run validation/no-motion behavior, recorded-position previews,
   active-arm-only restoration, elevation-before-lateral ordering,
   exact universal axis order, forked resume provenance, mid-transition resume
   rejection, mandatory fresh checkpoint review, partial ROI promotion,
   autofocus policies/masks, settings inheritance, and detailed Python error
   propagation.
2. Add regression data based on the returned machine evidence, including the
   dangerous positive `Align_Y1` case. Encode the now-confirmed positive-Y-is-up
   and positive-side-Z-is-increasing-Align_Z laws, while retaining supervised
   commissioning as a separate machine gate.
3. Regenerate data and XSEQ only from the reviewed generator. Parse all JSON and
   XSEQ files and compare every statement signature with the deployed
   `prototypes.xml` snapshot and the official TestMaster statement contracts.
4. Run focused tests, full repository tests, Ruff, root preflight, deterministic
   root generation checks, and semantic comparison of files with generated
   timestamps.
5. Keep a recoverable before-image of every affected root `cleanroom code/` file
   while editing. Keep V15 and the 2026-08-11 move-back evidence unchanged. Do
   not assemble a new migration package.

#### Machine configuration gate - read-only/no motion

1. Verify the real TMPython interpreter/working directory, installed modules,
   process variables, deployed prototypes, and global JSON statement path in
   the actual `Sequencer.ini`.
2. Open and Ctrl+S every new XSEQ in YASE, then run the exact-byte preflight on
   the saved files.
3. Verify stage names, velocities, absolute limits, fiducials, interlocks,
   protective rooms, synchronous waits, and post-move query behavior.
4. Exercise run start, Load Run, missing/incompatible-run errors, loaded UI
   geometry, recorded-position previews, UI roles/defaults, role promotion,
   child-run creation, incomplete-transition resume rejection, mandatory fresh
   checkpoint review, capture/retake, settings readback, and preview ordering
   without authorizing physical or derived tower motion.

#### Supervised physical commissioning gate

1. Commission settings and camera-only behavior first.
2. Commission `1.0` and `5.0` separately from arbitrary safe start poses,
   confirming transit clearance before lateral travel and final approach
   height afterward.
3. Commission the confirmed side camera pixel ordering and positive-Y-is-up
   mapping with a small, bounded, independently observed move. Then dry-run the
   full side calculation and compare predicted versus expected physical
   direction before enabling the transition.
4. Commission the confirmed left-overhang geometry and mapping from positive
   `P_trench -> P_surface` side Z to increasing `Align_Z` the same way.
5. Commission Load Run moves one approved position/motion class at a time from
   known safe starts, proving settings and post-move position readbacks before
   enabling that class in the operator UI.
6. Commission circle autofocus independently for each optical step, checking
   limits around the full seven-position Camera_Y window and proving from the
   generated sequence/readbacks that no tower, Camera_X, Camera_Z, or Zoom move
   occurs.
7. Only after those gates pass, run Ball 1 and Ball 2 guarded workflows one
   phase at a time and review every planned move/readback. Final placement
   remains a separate final authorization.

Exit condition: repository-tested, YASE-saved, machine-config-verified, and
physically commissioned statuses are recorded separately. No status may imply
a later gate has passed.

## Complaint-to-work mapping

| Complaint | Planned disposition | Gate |
| --- | --- | --- |
| 1 | For manual `1.0`/`5.0`, command `Illu_1=0.9`, `Illu_2=0.9`, `Illu_Coax=0.9`, and exposure `10000`; settle 500 ms and verify +/-0.001 illumination and +/-1 exposure tolerances | Phases 4, 9 |
| 2 | Raise to final Y + 20000 um, verify before lateral travel, then descend exactly 20000 um | Phases 4, 9 |
| 3 | Lower V15's current final active-tower Y by 5000 um, making `Y_final = Y_calibration` | Phases 4, 9 |
| 4 | Preserve default-ROI loading; add machine UI and promotion verification | Phases 0, 7, 9 |
| 5 | View-specific roles only; split combined captures | Phases 1-3 |
| 6 | At each ball workflow's first top capture/review step, command `Illu_Coax=0.05`, `Illu_1=0`, `Illu_2=0`, and exposure `200000`; settle 500 ms and verify the confirmed tolerances | Phases 4, 9 |
| 7 | Use labeled line roles in both views | Phase 2 |
| 8 | Replace top rectangle with 500 um line-derived geometry using the left trench/reference line as Machine-X zero | Phase 2 |
| 9 | Use infinite-line intersections with robust validity bounds | Phase 2 |
| 10 | Rename side roles and centralize physical-down conversion | Phase 2 |
| 11 | Port returned edge-bracketing fix and machine-verify | Phases 0, 6, 9 |
| 12 | Decode/validate exact YASE-resaved bytes | Phase 8 |
| 13 | Classify multiple local peaks with one unique highest sample as `FOCUSED`; retain fail-closed handling for ties/no target and explicit acceptance for other measured uncertain outcomes | Phases 0, 6 |
| 14 | Split top/side review and evidence contracts; new substeps are circle-popup autofocus/retake with Camera_Y-only motion and no new tower moves | Phase 3 |
| 15 | Propagate Python `status` into YASE error message | Phase 5 |
| 16 | Optional/manual autofocus region plus explicit seed choice | Phase 6 |
| 17 | Encode and commission the confirmed positive-Y-is-up side conversion | Phases 2, 9 |
| 18 | Ordered preview of immediate tower move and later camera plan | Phase 5 |
| 19 | Autofocus policy independent of recognition-role list | Phase 6 |
| 20 | Show commanded, inherited, and actual illumination separately | Phase 4 |
| 21 | Enforce lasing-above-air pixel invariant and inverted physical order | Phase 2 |
| 22 | Deliver operator-confirmed circle autofocus now; defer non-circle focus masks while preserving the scan core | Phase 6 |
| 23 | Keep half-zoom trench calibration with an operator-entered overhang defaulting to 50 um | Phases 2-3 |
| 24 | Accept left overhang and map positive `P_trench -> P_surface` side Z to increasing `Align_Z` | Phases 2, 9 |
| 25 | Add Load Run, universal elevation-first pose/settings restoration, forked child-run resume with mandatory fresh checkpoint review, and separate per-role default promotion | Phase 7 + Phase 9 |

## Confirmed decisions and remaining clarifications

All geometry, axis-sign, split-step, motion-order, Load Run, and resume design
questions are resolved in the **Confirmed implementation contract** near the
top of this document. In particular:

- top scale is 500 um; side air-to-lasing scale is 150 um;
- the top-view left trench/reference line is Machine-X/source zero;
- the half-zoom trench input remains, with editable overhang default 50 um;
- increasing Align Y is physically upward, and positive side Z maps to
  increasing Align Z;
- the top-first split uses `2.1.1`/`6.1.1`, followed by
  `2.1.2`/`6.1.2`, with Camera_Y-only autofocus and no new tower motion;
- Load Run supports a traceable fork into a new child run and requires a fresh
  reviewed checkpoint capture before continuation;
- no backward compatibility with V15 or returned run evidence is required.

### Confirmed setting readback contract

- After explicit setting commands, wait 500 ms.
- Require each illumination readback within +/-0.001 of its command setpoint.
- Require exposure readback within +/-1 device unit of its command setpoint.
- Apply this fail-closed contract to the first coarse-top settings, manual
  `1.0`/`5.0`, and replayed Load Run settings before the corresponding capture
  or continuation is enabled.

### Adopted non-motion UI defaults

- Keep the existing editable autofocus annulus half-width default of 45 px.
- Load the latest accepted revision by default while showing its exact revision
  and hash.
- Partial ROI promotion merges only selected compatible roles. Unselected
  defaults remain untouched; deletion requires a separate **Clear** action and
  explicit confirmation.
- Loaded-run command setpoints are replayed as commands. Recorded actual
  readbacks are provenance/comparison values only.

## Fail-closed rules

- Do not reuse V15 capture evidence/defaults under the new split contract.
- Do not reuse a circle ROI across a zoom change or add automatic final-zoom
  autofocus without a reviewed coordinate-frame conversion.
- Do not classify equal-best ties, invalid/incomplete samples, or cases without
  a defensible measured target as `FOCUSED`.
- Do not treat loading a run as motion authorization, move the inactive arm,
  travel laterally before verified elevation, resume midway through a
  transition, or treat parent-run evidence as child-run evidence.
- Do not use archived analog readback values as new setting commands.
- Do not create V16, edit V15/the returned snapshot in place, or call
  repository-tested root code machine-commissioned.

## Approval point

All planning clarifications are now answered. Implementation still requires
separate explicit authorization; this planning document does not authorize it.
When authorized, the first change should be baseline/schema/test work, not
machine motion. Physical movement remains behind the separate supervised
commissioning gate.
