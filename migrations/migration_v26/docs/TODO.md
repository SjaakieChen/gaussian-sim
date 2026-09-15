# To-do list

- [x] Fix database growth: define when stored data is no longer needed and add deletion or cleanup so the database does not grow indefinitely. Terminal working rows are removed only after verified evidence export; small indexes, shared values and retained evidence remain.
- [x] Verify that changes to parameters, such as focal length, actually take effect and change the relevant behavior or results. Fixed Combined argument forwarding and dialog defaults; numerical tests cover focal length, overhead, both scales and the separate Gaussian model.
- [x] Add a **Move to best position** action to the alignment optimizer alongside the existing start and current position options. The third starting choice restores the last successful optimizer run's verified tower XYZ endpoint, within the current named placement run, and commits a fresh actual start.
- [x] Check light settings for regressions in the combined workflow. All 30 capture recipes and retakes checked; manual changes survive retake/autofocus/skip.
- [x] Allow exposure adjustment to start from the current exposure time instead of forcing it to 1e4, while preserving the exposure-halving behavior. Optimizer startup preserves current exposure; saturation still halves from fresh measurements. Combined's per-view recipes remain configured separately.
- [x] Add **Move to best position only**: restore the verified best position and finish, with no optimization or ROI requirement. Serial moves and fresh readbacks preserve current camera/light settings and saved start/best records.

Verified on 14 September 2026. See [implementation and test evidence](cleanroom%20kernel/docs/TODO_IMPLEMENTATION_2026-09-14.md) and the [updated optimizer walkthrough](ALIGNMENT_OPTIMIZATION.md). These are repository/emulator checks, not new physical-machine commissioning.

## Pending checks

- [ ] Reclaim OneDrive space. [Inventory and account checks](cleanroom%20kernel/docs/ONEDRIVE_SPACE_AUDIT_2026-09-15.md); no bytes reclaimed. Keep Git in place, as requested. Personal online storage is 2.1 GB / 5 GB; the Imperial cloud breakdown requires the user's sign-in and is still unconfirmed.
- [x] Add slower robust optimizer options that scan complete four-axis neighborhoods, independently compare several candidates, try confirmed runners-up, and require two failed scans before refinement. Wide mode adds coarse recovery. **165 targeted checks passed; 18 synthetic comparisons completed.** See [implementation, limits and test evidence](cleanroom%20kernel/docs/ROBUST_OPTIMIZERS_2026-09-15.md). Physical trial remains pending.
- [x] Calculate focal length from editable ball diameter and refractive index (default 1.760). Round half up to whole um for display, storage and placement; 500 um diameter gives 39 um. Preserve historical run values.
- [x] Audit repository optimization motion and fix the saved-start dispatcher: support its existing ten-axis restoration with appropriate velocities, while ordinary optimization remains on Z1/Y1/Z2/Y2. Keep unchanged/partial readbacks diagnostic; add no new motion guards.
- [x] Restore saved tower X as well as Z/Y at optimizer startup, with Ball 1 X/Z, then Ball 2 X/Z, then Y1/Y2. This applies to saved starts, best starts and Move to best position only, including an X-only displacement. Setup shows saved X values; ordinary search remains four-axis. **146 distinct targeted checks passed**, including fractional X transport, legacy saved-state compatibility and restart recovery. See [startup order, compatibility and test evidence](cleanroom%20kernel/docs/FOCAL_LENGTH_AND_YASE_MOTION_2026-09-15.md#startup-order-follow-up). Repository changes only; no new motion guards or physical deployment.
- [x] Clarify optimizer setup as **last run's starting position** and **last successful run's best position**. Show an unavailable saved option disabled with its reason; an invalid saved start/ROI leaves Current and valid Best available. No motion-policy changes.
- [x] Fix optimizer popup/history visibility and navigation. Fit uses the actual window; history pans freely and zooms around the pointer. Current/history plots and final tabs resize, Abort stays visible, and current-cell details scroll. Actual desktop clicks and **36 targeted tests passed**; see [interaction and test evidence](cleanroom%20kernel/docs/OPTIMIZER_HISTORY_UI_2026-09-15.md). The production countdown remains three seconds.
- [ ] Identify the colleague's installed machine version and inspect its requested moves and actual readbacks to investigate the reported lack of tower motion. Current repository/offline checks cannot establish the cause on that unidentified deployment.

See [15 September implementation and verification](cleanroom%20kernel/docs/FOCAL_LENGTH_AND_YASE_MOTION_2026-09-15.md).

Optimizer setup follow-up verified on 15 September 2026: **76 targeted tests passed** (23 current/saved-start and fractional-transport checks; 48 availability, best-start and move-only checks; 5 additional real Tk availability/routing checks). The new regression suites are `cleanroom kernel/tests/test_optimizer_start_availability.py` and `cleanroom kernel/tests/test_optimizer_start_availability_ui.py`. These are repository checks; no physical-machine deployment was performed.

## Final release review — 15 September 2026

- [x] Fix robust candidate shortlisting: noisy nearby non-improvements no longer displace a credible measured winner. Both robust algorithms confirm and follow the winner in the new regression.
- [x] Fix stale shared-memory publication: cancelling, completing or failing an older session preserves newer active-run and calibration references. Deliberate conflicting saves use the existing atomic memory-conflict error path; no motion guard or prompt was added.
- [x] Reconcile retired analysis imports, archived terminal evidence, current exposure, plate pose-readback/Zoom behavior and robust source-provenance tests with the executable code.
- [x] Complete release checks: **920 distinct current test cases passed**, including a broad **912 passed / 6 schema skips**, all **6 schema cases passed separately**, and **121 fresh storage/host checks** covering the final JSON-type comparison update. Repeated and superseded cases are not counted twice.

The matching V26 handoff is [migration_v26](migrations/migration_v26/README.md), with [release verification](migrations/migration_v26/VALIDATION_RESULTS.md), source and package SHA-256 manifests, and an offline validator. It contains current Python/YASE programs and static resources; physical-machine deployment and the colleague's installed-version/missing-motion investigation remain unconfirmed.
