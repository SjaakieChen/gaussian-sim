# Autofocus operator controls

The autofocus setup image selects the pixels to score. It is not a request to
assign feature roles or accept placement geometry. Its focused interface keeps
the automatic proposal, allows a replacement rectangle, and presents one
Start autofocus action. Ordinary capture review still has its geometry roles.

**Retake and Autofocus** opens a separate rectangle-selection window, including
when the capture review has no selected shape or automatic proposal. Cancelling
that window returns to the unchanged capture review. Required autofocus also
supports drawing the rectangle directly on its setup image.

Both the required setup image and the separate focus picker also offer
**Skip autofocus - use current focus**. No rectangle or focus scan is required.
This explicitly assumes the current focus is acceptable, records fresh pose
and settings, and reacquires the image for ordinary capture review. Evidence
uses `operator_skipped` and does not claim a measured peak or reuse earlier
autofocus scores. Standalone autofocus accepts the same skip choice and ends
after the current readbacks.

An uncertain focus score no longer forces a retry or abort. The batch-review
window offers **Continue at current position**. The operator can manually adjust
the camera before choosing it. This is an explicit acceptance of the current
position; it does not claim that an optimum was measured.

After that choice the kernel reads all current positions and camera/lighting
settings. It records those fresh readbacks and the operator's decision, then
returns to its caller. Capture review then takes a fresh image at the current
position; standalone autofocus finishes with the operator-acceptance result. This acceptance path
issues no camera/tower movement or lighting write. The usual command/receipt
recovery rules still apply.

The saved autofocus evidence distinguishes `operator_current` acceptance from a
measured optimum and retains the uncertain analysis. The following capture
also records that acceptance. A later requested autofocus starts a new
decision; it does not inherit an earlier override.

These Python modules are shared by the copied emulator installation and the
machine package. The change does not alter TestMaster paths or physical
hardware settings. Emulator and repository verification do not establish a
physical-machine run.

## Emulator continuation and validation

Ordinary source replacement remains forbidden while a program is active. The
original run ended on the old autofocus-required guard before installation.
Its failed session and audit stay immutable. A continuation must be a new,
explicitly linked session under the existing named run, with a new runtime
directory and the actual installed program digest. It resumes by reading the
current settings/pose and taking a fresh image at the failed capture; it must
not repeat entry moves or apply the initial lighting preset. The normal source
digest guards remain in force.

Eight changed source files were installed after the emulator shut down through
its supported shutdown command. The deployment matched all 221 selected source
files and retained backups of both databases and the previous source files in
`yase developer simulator/output/autofocus_controls_20260914`.

Validation passed: 39 autofocus service and command/receipt integration tests,
9 ROI interaction tests, 3 batch-dialog button tests, and all 10 native Combined
regression cases. The UI checks construct real hidden Tk widgets and invoke
the actual buttons. No test claims autofocus found a useful peak in the white
emulator image.

The continuation tool passed four additional tests, including an interruption
after the host database commit and before the emulator database commit. Retrying
that interrupted operation preserves the planned invocation ID; rollback is
refused once any command has been dispatched. A disposable installation using
the real Combined program, host and simulated machine reached the production
review boundary with exactly `snapshot_settings`, `snapshot_pose`,
`capture_frame`, `snapshot_pose`. The proof checked that the live machine and
prior evidence were unchanged.

The new invocation `sim-affc6cfea3fd4d479db25fd129660858` was then installed while
the emulator was stopped and resumed from the browser. It retains named run
`20260914T144142_gpt_ultra_fix`, capture index 7 / `3.1.2R`, and explicitly links
the immutable failed invocation `sim-7ea051bf53d048519c34279e84b0d7ee`.
The live command/receipt history matches the four-command proof; no entry
movement or optics preset was repeated. The native window title is
`Autofocus focus area 3.1.2R`, with a nonzero window handle and `Responding=True`.
The browser reports the production review open and leaves manual positioning
and optical controls available. The operator is handling the native window;
the full physical workflow and live current-position acceptance are not claimed
as completed by this check.

The plan, proof, applied database backups and live command evidence are in
`yase developer simulator/output/autofocus_controls_20260914`. The 51 focused
autofocus/UI tests also passed together, in addition to the 10 Combined cases
and 4 continuation tests.

## Pre-scan skip follow-up

The skip update passed 40 autofocus service/standalone tests, 4 capture
integration/provenance tests, 11 capture UI tests, 5 batch/picker UI tests,
and all 10 Combined regression tests. The Tk suites ran separately because
creating another Tcl interpreter after the capture suite hit the known local
initialization issue; each isolated suite passed. Eight maintenance tests
cover audited interruption and continuation, including failed publication
recovery and refusal to overwrite a newer invocation. Five direct URI guard
checks verified the disposable clone accepts its own SQLite file URI while
rejecting outside paths, traversal and remote database URLs.

Seven changed production files were installed with all 221 selected file
hashes matching. The run was stopped at `4.1.4B` / index 14 and its existing
invocation `sim-affc6cfea3fd4d479db25fd129660858` was archived with the explicit
reason `Interrupted for approved autofocus skip controls update`, retaining
the original source digest and completed reviews. Normal retention archived
700 emulator events and 27 captures before deleting their SQL payloads.
The new invocation `sim-4318b8ed783146eba8b4101bce3a1009` reached the real
review with four read-only/capture commands. The operator then confirmed
closing that native window, which reached the existing autofocus-required
guard. No scan or movement occurred in that continuation.

Plans, source/database backups and command evidence for this update are in
`yase developer simulator/output/autofocus_skip_20260914`. Automatic approval
review blocked deletion of the disposable test directory, so the temporary
clone directories remain; no alternate deletion method was attempted.

The subsequent invocation `sim-850956c07c3a497ba245106792cbd991` reopened the
same capture. At `2026-09-14T14:35:30Z`, the live operator selected Skip.
The saved acceptance is `operator_skipped`, `autofocus_skipped=true`, with
all measured peak fields null. Actions 4 through 9 are exactly pose read,
settings read, settings read, pose read, fresh capture, pose read. There is
no autofocus move or optics write. Camera Y stayed at -44197 um and exposure
at 75005. The same capture then returned to ordinary review with
`autofocus_completed=1` and the explicit skip acceptance attached.
