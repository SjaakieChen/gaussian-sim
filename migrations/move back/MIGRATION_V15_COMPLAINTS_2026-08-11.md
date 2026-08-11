# Migration V15 complaints - 2026-08-11

This file records operator complaints and requested behavior changes for
Migration V15. It is a requirements log only; entries here do not authorize
code changes.

## Complaints

1. The manual moves to positions `1.0` and `5.0` must also apply the correct
   illumination and camera exposure settings for the destination position.
   Motion alone is insufficient; after either move, `Illu_1`, `Illu_2`,
   `Illu_Coax`, and exposure must match the corresponding position contract.
2. The manual moves to positions `1.0` and `5.0` do not include a guarded
   elevation/clearance move before travel. This creates a collision path and
   has caused the moving assembly to hit the mirror. Both moves must raise to
   a verified safe clearance before any collision-risk travel, then approach
   the destination in a guarded axis order.
3. The final positions reached by the manual moves to `1.0` and `5.0` are
   slightly too high. Their target heights must be reviewed and lowered by an
   appropriate verified amount without removing the required collision-safe
   clearance during travel.
4. Default ROIs were not implemented in the machine-run UI. For each capture,
   the UI must load and display the configured default ROIs so the operator
   can review and adjust them instead of having to create every ROI manually.
   - Addressed for static configured defaults in the active runtime today: the
     machine-run review UI now loads and displays each capture's configured
     `role_defaults.capture_defaults`. The source also contains an offline
     evidence-run loader for the role setter, but its operator-facing use and
     end-to-end promotion into workflow defaults still need verification and
     refinement; see complaint 25.
5. `Laser rectangle - TOP view` remains a machine-run UI option alongside
   `Laser top edge - SIDE view`, `Laser surface edge - SIDE view`, and
   `Laser end edge - SIDE view`, making the required input ambiguous. These
   roles are not interchangeable: the rectangle is a top-view ROI, while the
   three edges are separate side-view line ROIs. The UI must show only the
   roles appropriate to the current capture and clearly identify every role
   that is required. In particular, the current `2.1.1` and `6.1.1` contracts
   combine both top-view and side-view laser roles in the same capture and
   must be reviewed.
6. The first step of the ball workflow must explicitly set `Illu_Coax` to
   `0.05`. The workflow must apply and verify this illumination value before
   capturing or reviewing the first-step image.
7. Both the top-view and side-view laser geometry must use explicitly labeled
   line ROIs. The top view must not depend on a single laser rectangle ROI;
   it should use the required laser edge lines so the physical reference
   edges and dimensions are selected directly and consistently in both views.
8. Replace the top-view laser rectangle ROI with separate top and bottom
   rectangle-line ROIs. The rectangle's short edge must not be a directly
   recognized UI shape because it blends into the trench and cannot be
   selected reliably. Instead, select the left trench line in the top view,
   intersect it with the top and bottom rectangle lines, and use the distance
   between those two intersection points as the rectangle's short dimension.
9. Calculate the required geometry intersections using the extension of each
   selected line, not only the finite line segment drawn in the UI. Operators
   may select accurate visible portions that do not physically reach one
   another; their extended lines should still produce the correct
   intersections. The calculation must continue to reject parallel,
   near-parallel, or otherwise invalid line geometry.
10. Rename the side-view laser roles to match the physical features:
    - Rename `Laser top edge` to `Laser lasing edge`.
    - Rename `Laser surface edge` to `Laser air edge`.
    - Rename `Laser end edge` to `Laser short edge`.
    The laser air edge appears lower in the camera image but is physically
    higher. This is therefore not only a UI-label change: physical down must
    be defined from the laser air edge toward the laser lasing edge, even when
    that direction points upward in image pixels. Review and correct the
    side-Y sign convention, geometry calculations, previews, and guarded
    motion before relying on side-view measurements.
11. Earlier today, autofocus oscillation was still present in V15. When
    autofocus starts near an already focused position, its search can continue
    stepping across the focus peak and oscillating instead of recognizing and
    converging on the best measured position. The autofocus search and
    convergence logic must be corrected and verified on the machine.
    - Addressed in the active runtime today: an outside-window scan now starts
      from the measured outer edge. If the following directional window
      immediately reverses, the shared edge is treated as a bracketed peak and
      the next scan is centered there with half the spacing instead of
      expanding back in the opposite direction. Automated positive- and
      negative-direction regression checks pass; supervised machine
      verification is still required.
12. Before a copied YASE/XSEQ file can be run on the machine, the operator must
    press `Ctrl+S` in YASE. YASE then resaves the file using a non-UTF-8
    encoding. This is expected machine behavior and the resulting file still
    runs correctly, so it must not be treated as corruption or a deployment
    failure. Repository/preflight tooling should tolerate the YASE-resaved
    encoding while continuing to validate the file content.
13. An autofocus result classified as `UNCERTAIN`, including a window with
    multiple local score peaks, previously disabled both `Continue scanning`
    and `Focused -- stop here`. `Focused -- stop here` must remain enabled so
    the operator can accept the displayed measured-best focus when the image
    is visibly focused. Uncertainty may block automatic continuation, but it
    must not block an explicit operator decision to stop at the selected best
    measured position. Keep the uncertainty warning and measured scores
    visible while allowing that operator action.
    - Addressed in the active runtime today: uncertain results still disable
      `Continue scanning`, while `Focused -- stop here` remains enabled for
      explicit operator acceptance. Supervised machine verification is still
      required.
14. The workflow should eventually provide automated autofocus for both the
    top-view and side-view optical paths. To support independent focus control,
    split each combined dual-view capture into separate top-view and side-view
    steps. Each step should capture, autofocus, retake, review, and record its
    own image and focus evidence before the workflow continues.
15. When an operation is attempted without first starting a new run, failing
    closed is correct, but YASE currently displays only the generic message
    `Python returned ok=false or an unsupported cleanroom action.` The operator
    error must display the specific cause returned by Python, such as `No
    active run; start a new run first`, while preserving the same fail-closed
    behavior. Other Python failures should likewise surface their actionable
    cause instead of being collapsed into the generic message.
16. A hand-drawn ball circle could not be used to start autofocus reliably
    earlier today. `Autofocus + Retake` should not depend on an automatically
    detected and accepted circle. Clicking it should open the autofocus setup
    UI and allow the operator to draw or adjust the autofocus circle and scored
    ring directly before starting the focus scan. An existing valid circle may
    be offered as the initial suggestion, but it must not prevent manual ROI
    selection or replacement.
    From the operator's perspective, hand-drawn top-view and side-view ball
    circles appear to be stored or retrieved differently: the coarse top
    circle can seed autofocus, while the coarse side circle cannot. It is not
    clear why these accepted circles behave differently. Verify whether the
    difference is in storage, role lookup, or selection priority, document it,
    and make autofocus ROI handling consistent and explicit for both views.
    - Partially addressed in the active runtime today: an eligible accepted or
      hand-drawn circle is now converted to the persisted circle-ROI schema
      expected by autofocus, and the resulting autofocus workflow has operated
      successfully. The remaining issue is that autofocus still requires a
      seed ball role instead of allowing a new ROI to be drawn from scratch;
      combined dual-view captures also prefer the gross/top ball role before
      the side-ball role, so the operator cannot explicitly choose between them.
17. The transition to capture `2.2.1` moved Ball 1 physically upward when it
    should have moved downward, even though the displayed prediction appeared
    physically correct to the operator. Review the side-view sign conversion
    from preview geometry to the commanded Ball 1 Machine Y target and verify
    it against the real machine before this transition is used again. In the observed run,
    `Align_Y1` was commanded from approximately `12100.012 um` to
    `13043.124 um` (`+943.112 um`), which is physically upward. The saved roles
    placed `Laser top edge` on the upper image line and `Laser surface edge` on
    the lower image line; this exposes the conflict between the current role
    names and the code's assumption that `top -> surface` is physical down.
18. The preview for the transition to `2.2.1` said `camera only`, but the
    executed transition clearly moved Ball 1. The preview must accurately and
    unambiguously identify every moving assembly and axis. A tower/ball move
    must never be labeled or colored as camera-only motion. The current preview
    payload actually names `3.1.1` as its destination even though it is shown
    before the intervening `2.2.0` Ball 1 tower move and the `2.2.1` capture;
    this sequencing and scope must be explicit in the UI.
19. Capture `2.2.1` does not offer `Autofocus + Retake`. This is also true for
    the mirrored Ball 2 side-confirm capture `6.2.1`, because both currently
    have empty recognition-role contracts. A side confirmation must allow the
    operator to autofocus and retake, including drawing/selecting the focus ROI
    when no ball-circle role is required by the capture. Audit the remaining
    capture steps so autofocus availability follows the optical need rather
    than being an accidental consequence of whether the step stores a ball
    recognition role.
20. At capture `2.2.1`, the illumination state was wrong and appeared to have
    been set to the wrong amount. The source audit shows that the generated
    `2.2.1` block itself commands exposure but only reads illumination; it
    inherits the illumination established earlier. The preceding `2.1.1`
    block currently commands `Illu_Coax = 0.2`, which conflicts with the
    required first-step value of `0.05` in complaint 6. The UI preview must
    disclose both newly commanded and inherited illumination values, and the
    workflow must establish the correct value at its actual source.
21. Hard-code and validate the invariant that determines which laser long edge
    is above the other. In image coordinates, where pixel Y increases downward,
    the `laser lasing edge` must be the upper line (smaller pixel Y) and the
    `laser air edge` must be the lower line (larger pixel Y). In physical
    coordinates the ordering is inverted by the side-view optics: the air edge
    is physically higher than the lasing edge. This relationship must be
    explicit and certain in one canonical coordinate conversion, with invalid
    or reversed assignments rejected before any movement is calculated.
22. The current autofocus implementation works very well. Preserve its
    scan-and-score behavior and, in the next iteration, extend the same
    autofocus workflow to the other objects of interest. Add shape-appropriate
    focus regions and scoring masks for lines, rectangles, and any other
    required recognition shapes while retaining the successful adaptive scan,
    review, and measured-best repositioning algorithm.
23. During the half-zoom side-view ball review, the operator considers the
    trench UI selections redundant and they should not be requested or
    displayed. The current code does consume the trench line in `3.1.2` and
    `7.1.2` to define the overhang scale and refined side Machine Z anchor, so
    this is a requested workflow redesign rather than an unused UI field:
    remove that dependency or move the required trench calibration to a step
    where its purpose is explicit.
24. The refined side-view overhang geometry has both a side-validation error
    and a signed-axis error. In the real image, the laser rectangle extends
    leftward from `P_surface`, and the correctly selected `P_trench` is on that
    left/overhang side. The current validator rejects this correct arrangement,
    while the migrated defaults seed `P_trench` on the opposite, right-hand
    side. Accept and seed the real left-hand trench position. Separately, the
    physical positive direction is `P_trench -> P_surface` (rightward, physical
    `+X`), but the code currently declares `P_surface -> P_trench` as positive
    `side_machine_z_um`. Reverse that signed-axis definition and verify how it
    maps to increasing/decreasing `Align_Z` before allowing any derived move.
    The overhang scale magnitude (`overhang_um / pixel_distance`) is positive
    and is not itself the source of the left/right reversal.
25. Make historical-run ROI reuse a supported, operator-accessible role-setter
    workflow. The current source already discovers run evidence/log folders,
    validates and loads accepted captures, offers a run chooser, and can write
    role defaults into both the canonical defaults file and active cleanroom
    data. Preserve that implementation, expose and document how to launch it,
    verify it end to end with real logged runs, and allow the operator to choose
    which individual accepted ROIs are promoted rather than requiring an
    all-or-nothing capture replacement. The machine-run cleanroom workflow must
    then display and use the promoted defaults. Preserve run/capture/revision
    provenance and validate capture ID, role, image dimensions, and coordinate
    frame so stale or incompatible ROIs are never promoted silently.
