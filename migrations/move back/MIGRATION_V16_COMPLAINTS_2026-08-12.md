# Migration V16 complaints - 2026-08-12

This file records operator complaints, requested behavior, confirmed causes,
and verified root-deployment status for Migration V16. Recording a complaint
does not by itself authorize or mark a code change as deployed.

## Deployment status

Current root deployment status as of `17:14`:

- **Fixed in the deployed version:** complaints **3, 4, 5, 6, 7, 8, 9, 13,
  14, 16, 18, 23, and 24**.
- **Partially fixed in the deployed version:** complaint **17**. The
  refined-side scale overlay is fixed; applying the same UI format to every
  other scaling distance remains open.
- **Not fixed yet:** complaints **1, 2, 10, 11, 12, 15, 19, 20, 21, 22, 25,
  26, 27, 28, 29, and 30**, plus the workflow-wide UI standardization in
  complaint **17**.

This status must be updated whenever another complaint is deployed and
verified; recording a complaint alone does not mark it fixed.

### Deployment history referenced by this log

- `10:50`: Migration V16 was deployed to root and its package/root preflight
  passed. Rollback snapshot: `pre_v16_20260812_105008`.
- `11:14`: the incompatible active schema-2 memory was archived and fresh
  schema-3 memory was initialized; historical run evidence was preserved.
- `11:35`: complaints 5, 6, and 7 were hotfixed and verified in root. Rollback
  snapshot: `pre_v16_hotfix_20260812_113549`.
- `11:54`: complaints 4, 8, and 9 were hotfixed and verified in root. Rollback
  snapshot: `pre_v16_hotfix_20260812_115428`.
- `12:22`: the calculation portion of complaint 13 was hotfixed and verified
  in root. Rollback snapshot: `pre_v16_hotfix_20260812_122202`. No Preview UI
  code was changed.
- `12:27`: complaint 14 was hotfixed and verified in root. Rollback snapshot:
  `pre_v16_hotfix_20260812_122651`.
- `14:15`: complaint 16's side-Y correction and affected-run block were
  hotfixed and verified in root. Rollback snapshot:
  `pre_v16_hotfix_20260812_141450`.
- `14:35`: complaint 13's remaining Preview-point request and complaint 17's
  refined-side scale overlay were hotfixed and verified in root. Rollback
  snapshot: `pre_v16_hotfix_20260812_143439`.
- `14:57`: complaint 18's canonical top-view Machine-X correction and
  old-run guard were hotfixed and verified in root. Rollback snapshot:
  `pre_v16_hotfix_20260812_145029`.
- `15:58`: complaint 23's first refined-side-Z sign hotfix was deployed. That
  diagnosis and fix were superseded at `17:14`, because a side view cannot
  measure Machine Z at all.
- `16:10`: complaint 24's first final-only `+50 um` Machine-X offset was
  deployed with `339/1039 um` targets. The Ball 2 target and 700 um center
  spacing were superseded at `17:14` by the confirmed `339/989 um` layout.
- `17:14`: complaints 23 and 24 were corrected and verified in root only. Fine
  and coarse Machine Z now come exclusively from top-view anchors; the
  pre-fine surface clearance is 50 um (`+550/-550 um` centers), and the final
  Machine-X centers are `339/989 um`. Capture contract version 4 rejects the
  invalid older convention. Per operator instruction, Migration V16 was not
  synchronized. No hardware movement was performed.
- No physical autofocus scan or full machine route was run as part of the
  software verification. Those operations still require supervised machine
  execution.

## Complaints

1. The Tower 1 (`T1`) manual move to position `1.0` finishes too low and the
   tower hits the floor. Treat the current move as unsafe and do not use it
   again until the final height and guarded approach have been reviewed,
   corrected, and verified under supervision.
2. The Tower 2 (`T2`) manual move to position `5.0` appears to have the same
   problem: its final position is too low and may hit the floor. The suspected
   correction is to set the final height `5000 um` higher than its current
   target. Verify that offset and the complete guarded approach under
   supervision before applying it or using the move again.
3. At `11:10:01.216`, V16 reported: `cleanroom memory schema_version 2 is
   incompatible with schema 3; no legacy import or converter is supported`.
   The deployment preserved the existing V15 schema-2 operational memory, so
   V16 failed closed as designed but could not start cleanly. The V16
   deployment or start-run procedure must safely archive the incompatible
   memory and initialize fresh schema-3 memory without converting or altering
   the legacy run evidence.
   - Root cause confirmed: retaining an old schema-2 memory file at the active
     V16 memory path causes an immediate compatibility error and blocks the
     start of a new V16 run.
   - Resolved today at `11:14`: the schema-2 memory was archived at
     `python_env/log/legacy_schema2_archive/20260812T111001/cleanroom_vision_memory.json`
     with SHA-256
     `8c6759ddf0b406971d016a7e37670486fa2cd2b48a86e24e96902c23ea567a9b`.
     Fresh empty schema-3 memory was initialized at the active path. All five
     historical run-evidence folders were left unchanged, and an isolated
     `begin_run` plus active-run check passed. The live memory intentionally
     has no active run; the operator must start a new run and repeat V16 daily
     calibration rather than importing the V15 calibration state.
4. **Autofocus + Retake** only retakes the image and does not perform an
   autofocus scan. The action must run the guarded Camera Y autofocus process,
   score the focus samples, reposition to the accepted best-focus location,
   and then retake the image. A plain retake must not be presented as a
   completed autofocus operation.
   - Root cause confirmed: the autofocus setup Python UI opens and succeeds,
     but generated YASE then sends workflow `schema_version 3` to the autofocus
     scan protocol, which accepts `schema_version 2`. The scanner rejects the
     request before proposing its first Camera Y target, and the error path
     falls back to retake behavior.
   - Resolved and deployed to root at `11:54`: every generated autofocus
     request and autofocus response check now uses the scanner's schema-2
     protocol; schema 3 remains limited to workflow/run evidence. A root
     non-motion smoke test accepted the same setup inputs and produced the
     autofocus scan-loop action. The physical Camera Y scan still requires the
     normal supervised machine run.
5. The role **Laser left Machine-X reference - TOP view** is confusing and
   duplicates the physical **Trench left - TOP view** line. Use one canonical
   **Trench left - TOP view** role for that line, including its use as Machine
   X zero. Do not ask the operator to select the same physical line separately
   as both `laser_left_reference_topview` and `trench_side_left`; update the
   labels, role contracts, stored evidence, geometry lookup, and previews to
   use the single clearly named trench-left role.
   - Root cause confirmed: the V16 role contract retained two identifiers and
     labels for the same physical top-view reference line, so the UI requested
     that line twice and made its Machine X meaning unclear.
   - Resolved and deployed to root at `11:35`: the obsolete duplicate role was
     removed from runtime role contracts, labels, geometry lookup, previews,
     generated data, and affected XSEQs. The canonical label is **Trench left -
     TOP view (Machine X zero)**.
6. At `11:21:37.288`, capture `2.1.1` failed because exposure readback
   `199990` differed from the commanded/inherited setpoint `200000` by
   `-10`, exceeding the configured tolerance of `1`. Exposure and illumination
   may be adjusted manually by the operator, so camera-setting differences
   must not abort capture, calibration, load, or resume. Require finite
   readbacks, preserve the requested setpoints for provenance, and record the
   actual readbacks as the authoritative settings used for that image and for
   later restoration. Do not apply pass/fail tolerances to camera settings.
   - Root cause confirmed: camera-setting verification treated exposure and
     illumination like commanded motion axes and applied an absolute tolerance
     of `1`, so an intentional or normal readback difference incorrectly
     aborted capture.
   - Resolved and deployed to root at `11:35`: exposure and illumination now
     require finite readbacks but never reject a difference from the requested
     setpoint. A root smoke test accepted exposure `199990` against requested
     `200000` and marked the actual value authoritative.
7. The operator also asked whether position tolerances compare hardware
   positions with calculated or stored targets and requested their removal if
   so. The current stage check compares each fresh post-command readback with
   the absolute target just commanded by YASE. Removing that check would allow
   the sequence to continue after an incomplete or failed move, so this request
   is not implemented as a blanket removal. Manual positioning must instead be
   supported by explicitly querying and adopting the operator-approved current
   position as a new anchor while retaining post-command motion verification.
   - Clarified by the operator: positions may be changed manually during the
     Python UI phase. After **Retake**, the replacement capture must use fresh
     `QueryStage -> Grab -> QueryStage` readbacks and **Execute** must accept
     those measured positions without comparing them with old, calculated, or
     hardcoded positions. A position mismatch may block only when YASE has
     commanded a move to an absolute coordinate, waited for it to finish, and
     the following fresh readback shows that the stage did not reach that
     commanded coordinate.
   - Root cause/rule confirmed: operator-approved capture pose and
     post-command motion verification are different cases. A capture must adopt
     its fresh measured pose; only a YASE command to an absolute coordinate may
     be followed by a blocking comparison with that commanded target.
   - Confirmed and deployed at `11:35`: generated captures adopt the fresh
     before/after-grab readbacks. Generated moves retain the blocking order
     `MoveStage -> wait -> QueryStage -> validate commanded target`; the V16
     validator now enforces that order for every generated move. A root smoke
     test confirmed that a missed commanded target is still rejected.
8. The default ROI covers the full image, which makes recognition and the
   review UI lag. Full-image detection is incorrect and must not be used—not
   as a default, operator option, or fallback. Detection must run only inside
   a smaller feature-specific ROI. If no valid ROI exists, require the
   operator to define one before detection instead of scanning the full image.
   - Root cause confirmed: when no saved ROI existed, the operational review UI
     synthesized a box spanning the complete image and automatically ran it at
     startup and on role/capture changes. That both scanned the wrong area and
     caused the lag.
   - Resolved and deployed to root at `11:54`: operational review starts with
     no default ROIs, does not auto-detect at startup or on role/capture change,
     and rejects an ROI that covers the full image. Detection begins only after
     the operator draws a smaller feature-specific ROI. Root source and helper
     smoke checks passed.
9. Capture `2.1.2` displays **Preview unavailable: capture 2.1.2 requires its
   accepted paired coarse-top session** even though `2.1.1` is already accepted
   in the active run. The review UI fails to pass that stored paired top session
   into the coarse-side preview calculation, so Preview and Execute are
   incorrectly blocked. Supply the exact accepted same-run `2.1.1` session and
   provenance to the `2.1.2` preview; apply the equivalent fix to the Ball 2
   `6.1.1 -> 6.1.2` pair.
   - Root cause confirmed: active memory contained the accepted paired top
     record, but `record_capture` opened the side-review UI without placing that
     session in the UI request; the preview therefore had no top geometry.
   - Resolved and deployed to root at `11:54`: the workflow now loads the exact
     accepted paired top record from active memory and passes its session, run
     ID, capture ID, revision, and image hash into the side-review UI. Root
     non-motion preview smokes passed for both `2.1.1 -> 2.1.2` and
     `6.1.1 -> 6.1.2`.
10. **Retake** should preserve the roles already recognized and confirmed for
    the capture instead of making the operator recognize them again. The
    replacement image must still be treated as a new image: preserved roles
    should remain available for review and adjustment, and must not bypass the
    normal Preview/Execute validation against the retaken image.
    - Not implemented. This entry records the requested behavior only.
11. The review UI is missing the movement preview for the move to capture
    `2.2.1`. Before Execute can be enabled, the UI should display the proposed
    destination and movement derived from the accepted source capture so the
    operator can review it.
    - Not implemented. This entry records the missing preview only.
12. The camera half-zoom review/preview screen should visibly indicate the
    proposed camera movement. For the applicable half-zoom steps (`4.1.2` and
    `8.1.2`), show which camera axes will change and their current-to-target
    displacement before Execute is enabled.
    - Not implemented. This entry records the missing movement indication only.
13. Fine-side capture `3.1.2` rejects the operator's correct lines with
    **P_trench is on the laser side of P_air, not the overhang side** because
    the V16 calculation constructs the wrong intersection and signed segments.
    The required construction is:
    - `P_lasing_trench = lasing edge intersect trench edge`;
    - `P_lasing_short = lasing edge intersect short edge`;
    - `P_air_short = air edge intersect short edge`;
    - overhang: `P_lasing_trench -> P_lasing_short` using the entered overhang;
    - 150 um height: `P_lasing_short -> P_air_short`.
    The Preview screen should also show these three named intersection points
    so the operator can verify the construction before Execute.
    - Root cause confirmed: V16 incorrectly constructed `P_trench` as the
      intersection of the **air edge** and trench edge, then used the resulting
      `P_trench -> P_air` segment and a reversed `P_air -> P_lasing` height
      direction. The wrong air/trench construction also fed the misleading
      side-of-line rejection popup.
    - Calculation resolved and deployed to root at `12:22`: the runtime now
      constructs exactly `P_lasing_trench`, `P_lasing_short`, and
      `P_air_short`; measures overhang from `P_lasing_trench` to
      `P_lasing_short`; and measures the 150 um height from `P_lasing_short` to
      `P_air_short` as an unsigned calibration distance. The incorrect
      air/trench intersection and its popup check were removed. A root
      non-motion test verified the three exact points and corrected overhang
      axis; the shared side-Y sign was subsequently restored under complaint
      16. The complete staged V16 validator and root preflight passed.
    - Preview portion resolved and deployed to root at `14:35`: the UI now
      displays the exact names `P_lasing_trench`, `P_lasing_short`, and
      `P_air_short`, together with the two scale-reference segments described
      in complaint 17.
14. Cleanroom run names should use the machine's local date and time instead
    of UTC ("standard time"). The run-folder name shown to the operator must
    correspond to local wall-clock time. Keep explicit UTC fields in the
    evidence records where they are useful for unambiguous audit timestamps;
    this complaint is specifically about the human-facing run ID/folder name.
    - Root cause confirmed: `new_run_id()` explicitly formatted
      `datetime.now(timezone.utc)` and appended `Z`, so the operator-facing run
      and evidence-folder name was two hours behind the local machine clock on
      this deployment date.
    - Resolved and deployed to root at `12:27`: new run and resumed child-run
      IDs now use the machine's local wall-clock timestamp and a filename-safe
      encoded UTC offset, for example
      `20260812T122703_local_p0200_bb6a1901`. The random suffix still prevents
      collisions. Explicit evidence fields named `_utc` remain UTC so audit
      timestamps are unambiguous.
    - The staged V16 validator, a root run-ID smoke test, folder-name safety
      check, and the root preflight all passed. The smoke test generated an ID
      only; it did not start a run or move hardware.
15. Autofocus is now working reliably enough that its extra user confirmation
    before continuing can be removed. When the scan produces a valid, unique
    accepted best-focus result, the workflow should continue automatically;
    uncertain results, invalid scores, ties, or scan failures must continue to
    stop for operator review rather than being accepted automatically.
    - Before removing the confirmation, evaluate and add an appropriate delay
      for the configured exposure time if needed, so each autofocus image is
      captured only after the camera has had sufficient time for that exposure
      and any required post-move settling. The delay should be derived from or
      safely cover the actual exposure setting, not be an unexplained fixed
      wait.
    - Not implemented. This entry records the requested behavior and the
      exposure-delay consideration only.
16. The `2.1.2 -> 2.2.1` Ball 1 transition moved the ball upward instead of
    downward. In run `20260812T140303_local_p0200_5dde652d`, transition `2.2.0`
    commanded `Align_Y1` from approximately `13300.009 um` to
    `15001.533 um`, a `+1701.523 um` upward move. Stop using this run for
    further motion.
    - Root cause confirmed: the `12:22` complaint-13 hotfix correctly changed
      the fine-side trench intersection, but it also incorrectly reversed the
      shared side-Y signed axis and moved its origin from `P_air_short` to
      `P_lasing_short`. That shared frame feeds the coarse `2.1.2 -> 2.2.1`
      calculation and the corresponding Ball 2 route.
    - Required correction: retain the three correct intersection points and
      fine-side overhang calculation, restore the previously verified side-Y
      sign/origin, add transition-level downward-direction regression tests,
      and reject the affected active run so its bad stored Y anchor cannot be
      reused.
    - Resolved and deployed to root at `14:15`: the unsigned 150 um distance
      still uses `P_lasing_short` and `P_air_short`, but the shared signed
      side-Y axis and projection origin are restored to the previously verified
      `P_air_short -> P_lasing_short` mapping. The corrected
      `P_lasing_trench -> P_lasing_short` overhang geometry remains deployed.
    - The runtime now stamps new runs and Y anchors with the corrected side-Y
      convention and rejects an active run or anchor without that marker. This
      deliberately blocks affected run
      `20260812T140303_local_p0200_5dde652d`; its evidence file was not edited.
      Start a fresh run and repeat its captures.
    - A regression now exercises the complete coarse transition and requires
      `2.1.2 -> 2.2.1` to produce a negative Align_Y delta. An offline replay
      of the affected run's actual saved images/measurements changed the result
      from the erroneous `+1701.523 um` to the corrected `-1451.465 um`, with a
      corrected target near `11848.544 um` from the original transition pose.
      The full staged V16 validator, root smoke tests, and root preflight passed.
      No physical move was made during verification.
17. The refined-side Preview draws a misleading red diagonal from
    `P_lasing_trench` to `P_air_short` and does not display its line label. It
    should instead show the two scale references actually used by the
    calculation:
    - `P_lasing_trench -> P_lasing_short`: the **USER INPUT** overhang, showing
      the entered value and its `50 um` default;
    - `P_lasing_short -> P_air_short`: the **FIXED** hardcoded `150 um` side
      height reference.
    The three intersection points should use those exact names. The two scale
    lines should be visually distinct and their labels must be visible on the
    image.
    - Future UI request: apply this same format to every scaling distance in
      the workflow. Each Preview should identify the two endpoints, numerical
      distance and units, and whether the value came from user input or a fixed
      workflow constant, so it is always clear which reference supplies a
      calculation's pixel-to-micrometre scale.
    - Root cause confirmed: the Preview helper retained the obsolete
      `P_trench -> P_air` diagonal from the pre-correction geometry and assigned
      it a label, but the drawing path discarded geometry-line labels entirely.
    - Refined-side Preview resolved and deployed to root at `14:35`: red now
      marks `P_lasing_trench -> P_lasing_short` and visibly states
      **USER INPUT scale: overhang = [entered value] um (default 50 um)**. Cyan
      marks `P_lasing_short -> P_air_short` and visibly states
      **FIXED scale: side height = 150 um**. The obsolete diagonal is removed.
      Overlay metadata also records `scale_source` and `physical_distance_um`.
    - The staged V16 validator, root overlay smoke test, and root preflight
      passed. This was a single-file review-UI deployment; calculation and
      motion code were unchanged and no hardware moved.
    - Still open: implement this endpoint/value/units/source UI format for all
      other workflow scaling distances.
18. The move into Ball 1 capture `4.1.1` travelled in the correct leftward
    direction but far too much. The ball should finish with its surface `50 um`
    left of the reviewed **Trench left - TOP view (Machine X zero)** line; its
    center target is therefore `-300 um` (`-250 um` radius minus `50 um`
    clearance). In run `20260812T141618_local_p0200_a227e072`, the ball instead
    appeared far to the left of the rectangle. Do not continue motion from this
    run.
    - Root cause confirmed: the accepted `2.1.1` top and bottom Hough lines both
      happened to store their endpoints right-to-left. `top_line_frame()` used
      that arbitrary endpoint order as signed positive Machine X, so the ball
      center was stored as approximately `+1132 um` instead of `-1132 um` from
      trench-left zero. The coarse calculation then added a normal image-right
      pixel delta to that image-left-positive coordinate and stored a target of
      approximately `+2649 um` instead of the intended `+400 um`. The later
      `-300 um` clear target therefore commanded `-2949.374 um`; the direction
      was correct, but the distance was about `2264 um` too large. Hardware
      readbacks show the stage reached the erroneous commanded target.
    - Resolved and deployed to root at `14:57`: positive Machine Z is now
      constructed only from the named `P_bottom -> P_top` direction. Positive
      Machine X is its clockwise image-plane normal, matching image-right and
      increasing `Align_X`. Top/bottom lines validate the frame but their
      endpoint order cannot select its sign. The coarse X target is now written
      directly in this canonical machine frame (`+400 um` for Ball 1) instead
      of adding raw screen-X arithmetic to a separately signed coordinate.
    - The top-X convention is versioned in new runs, X/Z anchors, top frames,
      and capture contract 3. Existing affected run
      `20260812T141618_local_p0200_a227e072` is deliberately rejected; start a
      fresh run and repeat its captures. Old accepted-run evidence also fails
      the new capture contract instead of being silently reinterpreted.
    - Offline replay of the exact saved `2.1.1` shapes now measures
      `-1132.196 um`, targets coarse X at exactly `+400 um`, and calculates the
      later clear move as approximately `-685.293 um` from the observed
      pre-`4.1.0` pose, rather than `-2949.374 um`. A regression reverses every
      combination of the top, bottom, and trench-line endpoints; all eight
      produce the identical signed coordinate. The complete staged V16
      validator and root preflight passed. No physical move was made during
      verification.
19. Autofocus should be available for the rectangle and intermediate top-view
    steps, including `4.1.1`, half-zoom `4.1.2`, and fine-rectangle `4.1.3`,
    with the equivalent support in `8.1.1`, `8.1.2`, and `8.1.3`. Autofocus can
    score a user-selected object/ROI and should not require the capture's role
    contract to contain a ball circle.
    - Root cause confirmed: `CAPTURE_FOCUS_POLICY` currently enables autofocus
      primarily when a capture contains a role ending in `_gross_ball`,
      `_side_ball`, or `_top_ball`; the review UI's seed helper also searches
      specifically for one of those ball roles. The rectangle-only captures
      therefore show **Retake** but not **Autofocus + Retake**.
    - Not implemented. This entry records the requested generic autofocus ROI
      support for the rectangle and intermediate steps only; complaint 18's
      Machine-X calculation fix did not alter autofocus behavior.
20. Ball-edge focus is no longer the appropriate focus target for the side-view
    measurement captures. The laser is now the side measurement reference: its
    lasing, air, short, and trench-intersection geometry supplies the distances
    used by the calculation. Autofocus should therefore optimize sharpness on
    the laser feature/edge being measured, rather than scoring the ball-edge
    annulus. A sharply focused ball does not establish that the laser edges used
    for the side measurement are sharply resolved.
    - The autofocus ROI for these side captures should be selectable around the
      relevant laser geometry or derived from its confirmed roles. It must not
      require a ball-circle role or silently fall back to the ball edge.
    - Not implemented. This is separate from complaint 19: complaint 19 requests
      availability of autofocus on rectangle/intermediate steps; this complaint
      changes which feature the side-measurement autofocus should score.
21. The final movement Preview is currently attached to the fine top-rectangle
    review (`4.1.3` for Ball 1 and `8.1.3` for Ball 2), but the corresponding
    movement does not occur until after the fine top-circle capture (`4.1.4`
    and `8.1.4`). Show and approve that movement Preview after the fine-circle
    review instead, so the preview is presented at the capture that immediately
    precedes execution and can incorporate the accepted circle result. Remove
    the premature final-movement Preview from the fine-rectangle review.
    - Not implemented. This entry records the requested Preview sequencing
      change for both balls only.
22. Autofocus should not stop merely because one seven-sample window contains
    multiple local peaks. Select the measured Camera Y sample with the maximum
    focus score, use that position as the center of the next scan window, and
    continue narrowing the step size until the sampling resolution reaches
    `50 um`. Only then should autofocus stop on the maximum measured sample and
    continue the capture workflow. The `multiple_local_peaks` diagnostic must
    therefore not by itself force operator acceptance or disable continued
    scanning before the `50 um` resolution is reached.
    - Not implemented. This entry records the requested maximum-peak selection
      and `50 um` autofocus refinement rule only.
23. Machine Z was calculated from the wrong camera plane. The first attempted
    repair treated the problem as a side-Z/raw-`Align_Z` sign inversion, but a
    side view contains Machine X and Machine Y; it cannot measure Machine Z.
    That `15:58` sign hotfix is superseded and must not be used.
    - Corrected root cause: Ball 2 transition `8.1.0` fabricated Machine Z from
      horizontal refined-side geometry, and both final fine anchors combined a
      top-view X value with a side-derived Z value. Changing the transform sign
      could only invert an invalid coordinate source; it could not make that
      side coordinate represent Machine Z.
    - Resolved in root at `17:14`: side view supplies refined Machine Y only.
      Its overhang geometry remains available in the review overlay for
      inspection, but is explicitly marked as not used for tower motion.
    - Pre-fine X/Z now comes from the coarse top captures `2.1.1` and `6.1.1`.
      The top-view rectangle midpoint is `Z = 0` and its edges are `+250/-250
      um`. With a 250 um ball radius and 50 um surface clearance, Ball 1 targets
      `+550 um` and Ball 2 targets `-550 um`.
    - Final fine X/Z is top-view-only: Ball 1 uses `4.1.3 + 4.1.4`; Ball 2 uses
      `8.1.3 + 8.1.4`. Each anchor stores `zero_machine_z_um = captured Align_Z
      - measured top-view Z`, and later tracking uses fresh `Align_Z -
      zero_machine_z_um`, so manual movement after capture is included exactly
      once. All side-Z conversions and `zero_raw_align_z_um` were removed.
    - Today's accepted top captures replay to approximately `+596.118 um` for
      Ball 1 and `-567.515 um` for Ball 2. Reversing top-line endpoints does not
      change their signs, and changing refined-side horizontal/overhang geometry
      cannot change a Machine-Z command.
    - Capture contract version 4 and a versioned top-only X/Z anchor convention
      reject existing runs and anchors made under the invalid side-derived Z
      convention. A fresh run and fresh captures are required. The memory schema
      remains version 3. This repair was deployed to root only by operator
      request; Migration V16 was not synchronized. No hardware move was made.
24. Use a `39/150/39 + 50 um` final Machine-X spacing plan. The `+50 um` is the
    final-only overhang-avoidance shift; Ball 2 must not receive an additional
    50 um that would push it toward the opposite wall.
    - Corrected layout: unshifted centers are `289/939 um`; applying the one
      final-only `+50 um` shift gives exact final centers `339/989 um`.
    - The center spacing is `650 um`, so two 500 um-diameter balls have `150 um`
      between their surfaces. The source-side clearance is `39 + 50 = 89 um`,
      and the opposite-wall clearance remains `39 um`.
    - The previous `339/1039 um` deployment and 700 um center spacing are
      superseded. Their Ball 2 target incorrectly retained the old 200 um
      inter-ball surface gap while also shifting both centers.
    - Resolved in root at `17:14`. Only final Machine X changed; earlier X
      positioning, all Machine Y/Z calculations, camera positioning, and final
      movement order are unaffected. New runs carry the new final-X convention;
      existing runs fail closed and require fresh captures. Migration V16 was
      not synchronized, and no hardware move was made.
25. **Accept selected detection** should automatically advance the role
    selector to the next required role in the current capture's defined role
    order and open its drop-down, so the operator can continue immediately.
    For example, after accepting the side-view ball, the UI should select/open
    **Laser lasing edge - SIDE view** instead of requiring a separate manual
    click on that role.
    - This is a quality-of-life navigation change only. It must not
      automatically run detection, accept geometry, skip an already required
      role, or change the role contract/order.
    - If no required role remains, keep the current accepted-role state and do
      not wrap back to the first role. Manual role selection must remain
      available at all times.
    - Not implemented. This entry records the requested post-accept role
      advancement/drop-down behavior only.
26. The preview-only UI popup immediately before capture `3.1.1` is
    unnecessary. It interrupts the workflow without collecting a new
    measurement or operator input beyond acknowledging a camera-movement
    preview.
    - Remove this standalone popup or fold any essential movement indication
      into the normal preceding review/transition UI, so proceeding to `3.1.1`
      does not require an extra preview-only interaction.
    - Do not remove the underlying guarded camera movement, its calculated
      target, or its post-move readback verification; this complaint concerns
      only the redundant standalone popup.
    - Not implemented. This entry currently applies specifically to the popup
      immediately before `3.1.1`; equivalent steps can be reviewed separately.
27. Ball 2's close-zoom side-view camera framing may miss or crop the ball.
    The Camera Z position finder should target the midpoint between the
    relevant laser-edge reference position and the detected Ball 2 center, so
    both the laser measurement geometry and ball remain inside the close-zoom
    frame.
    - Calculate this target from the accepted laser-edge geometry and accepted
      ball-center detection at the source capture. Do not center Camera Z on
      only the laser edge or only the ball.
    - The movement preview should show the resulting predicted close-zoom frame
      before execution, allowing the operator to verify that both features fit.
    - This complaint concerns Camera Z framing for the Ball 2 close side view;
      it does not request a tower movement or a change to the measured
      laser/ball geometry itself.
    - Not implemented. The exact relevant laser-edge reference used for the
      midpoint must follow the side-view measurement contract rather than an
      arbitrary image boundary.
28. The autofocus scoring ROI should be a rectangular box instead of the
    current annulus/donut. The operator should be able to see a clear boxed
    region representing exactly which image pixels contribute to the focus
    score.
    - Replace the donut-shaped inner/outer-radius mask with a rectangular ROI
      for both autofocus scoring and its review overlay; the displayed box and
      scored pixel region must match exactly.
    - Keep the ROI centered on the selected autofocus target unless a later UI
      requirement explicitly allows the operator to reposition or resize it.
    - Not implemented. This entry records the requested autofocus ROI shape
      change only; current autofocus behavior remains unchanged.
29. Final ball positioning should also move the camera and Zoom to the
    operator-specified final inspection pose shown in the adjustment panel's
    rightmost value column:
    - `Camera_X = -37467.750 um`
    - `Camera_Y = -44196.750 um`
    - `Camera_Z = -97566.750 um`
    - `Zoom = 1000.000 um`
    - Apply this as a guarded absolute camera/Zoom move associated with final
      ball positioning. It must not alter either ball's calculated final
      Machine X/Y/Z target.
    - The final-placement UI should preview or clearly report this camera pose,
      and execution must use fresh post-move readbacks before presenting the
      final inspection view.
    - Not implemented. This entry records the requested final inspection camera
      pose only; current final-placement camera behavior remains unchanged.
30. Manual Save Position has not been migrated to schema version 3. The root
    YASE sequence sends `schema_version = 3`, but `cleanroom_manual_save.py`
    still declares and requires schema version 2, so the operation fails before
    opening/saving the archive.
    - Confirmed failure from today's root execution: `unsupported
      schema_version 3; expected 2`. Both the Python result and YASE-copied
      result report `manual_save_position_failed`, `move_count = 0`, and
      `operational_memory_updated = false`.
    - Migrate the manual-save request, success, cancellation, failure, metadata,
      and saved-record contract to schema version 3 together. Update its YASE
      response validation and regression coverage so request and response
      versions cannot drift independently.
    - Preserve the tool's read-only/no-movement behavior and do not reinterpret
      existing schema-2 manual-save archives as schema 3 without an explicit
      migration policy.
    - Not implemented. Current Manual Save Position remains blocked by this
      schema mismatch.
