# TODO implementation and verification — 14 September 2026

This records the check of the five items in the root [TODO list](../../TODO.md).
The production changes live in the shared cleanroom Python package. Offline
tests and emulator checks do not advance physical-machine commissioning.

**Parameter update, 15 September:** the focal-length input and numerical
parameter cases below describe the preceding implementation. New runs accept
diameter and refractive index, display the calculated whole-µm focal length,
and save schema-4 placement values. See the [current focal-length update](FOCAL_LENGTH_AND_YASE_MOTION_2026-09-15.md).
The dated results below remain historical verification evidence.

## Working database cleanup

The existing terminal cleanup was already implemented. It writes and verifies
the final state and command/receipt audit in the run evidence folder before
removing repeated working rows from SQLite. The emulator applies the same
export-before-delete policy to its own event/capture journal. Active work and
failed exports remain recoverable. Small terminal indexes and latest shared
records stay in SQLite; retained results naturally accumulate on disk.

Twenty-two terminal-retention, fresh-cache recovery and emulator-audit tests
passed. They cover success, cancellation, failure, corrupt archives, interrupted
publication and retry without repeating an action. A read-only check of the
last live cancelled invocation, `sim-850956c07c3a497ba245106792cbd991`, also found
zero detailed host rows and zero emulator event/capture rows. Its verified
archives retained ten command/receipt pairs, 35 host events and 41 emulator
events. See [the storage policy](SQL_STATE_AND_RETENTION_2026-09-14.md).

## Run parameters affect the calculations

Combined previously discarded its optional run parameters before calling
Start Run. It now forwards the run name and four supported optical/measurement
parameters. If the operator opens the naming dialog, its fields are seeded with
the supplied values. The accepted values become the immutable named-run
snapshot used by captures, measurements and final placement.

Values typed directly into the Start Run dialog already worked before this
change. The fix covers the optional `Program arguments (JSON)` route and its
dialog defaults; it does not change the focal-length formula or imply that
previous manually entered values were ignored.

Numerical regression cases exercise the actual Combined entry and service
across a SQLite restart, rather than only checking argument dictionaries:

| Change | Verified result with fixed synthetic measurements |
| --- | --- |
| Ball-lens focal length 39 → 59 µm | Ball 1 final X target changes +20 µm; Ball 2 changes −20 µm. |
| Laser overhead 50 → 80 µm | Ball 2 final X changes −30 µm; Ball 1 is unchanged. |
| Top scale reference 500 → 550 µm | The same measured trench span increases by 200 µm. |
| Side scale reference 150 → 165 µm | The same 50-pixel offset changes from −50 to −55 µm. |

Focal length here supplies the final placement surface-gap calculation; it
does not change autofocus scan spacing. The separate alignment-lab Gaussian
model was also checked: editing a lens focal length from 0.05 to 0.1 metres
changes propagated beam radius and transmitted power, and restoring the value
restores those results. All four cleanroom dialog fields are labelled in µm.
Lengths must be finite and positive; overhead may also be zero. Existing
snapshot-digest and mixed-review checks remain enforced.

## Move to best position

Optimizer setup gains a third starting choice, **Move to best position**.
Submitting **Move to best position and optimize** restores only Z1/Y1/Z2/Y2
from the active named run's successfully completed endpoint, then commits fresh
position readbacks as the new attempt's start. Camera, zoom and tower X stay at
their current positions.

The option is unavailable when a valid result is missing. The loader checks
the run identity, final endpoint evidence, positive score, and final target
readback. It rechecks the publication after setup so the requested target cannot
silently change while the dialog is open. Cancellation does not publish a new
best. Earlier attempts retain their evidence.

Fifteen tests passed, including the real hidden Tk widgets, all four absolute
move targets, fresh actual-start commitment, cancellation, an already-reached
best, and missing/corrupt/changed/wrong-run evidence. The settings panel scrolls
while Start and Cancel remain inside the 860-pixel-high window.

## Lighting and current exposure

The optimizer reads the current camera exposure for its initial state and
normalization reference. Its post-setup command turns off all three illumination
channels, waits 50 ms, and leaves exposure untouched. Saturated frames still
halve the smaller of the current commanded and fresh measured exposure and
retry the pending frame. Each valid frame is scored using its own measured
exposure, including when exposure changes between frames.

The recovery floor remains 50 with at most 16 reductions. A valid initial
exposure below that floor is preserved; saturation cannot increase it. Existing
Combined per-view light/exposure recipes remain in place. Autofocus, retake and
skip read current settings rather than resetting the view's recipe mid-review.

Forty-four focused tests passed: all 30 Combined capture recipes with manual
settings preserved on retake, seven exposure initialization/recovery cases, and
seven current-focus/skip cases. Tested initial exposures include 2,400 and
48,000; saturated captures measured at 1,800 and 36,000 request 900 and 18,000,
respectively, without changing the manual illumination settings.

The parameter/pre-start cases passed 15 tests, the richer Combined start/review
checks passed two, and the native Combined regression subset passed nine.
The long scripted full-orchestration comparison was not repeated for this TODO
change; the changed startup and capture paths were exercised directly.

The [optimizer walkthrough](../../ALIGNMENT_OPTIMIZATION.md) describes the
current two-frame, strategy-version-6 workflow and the saved-position choices.

## Final regression checks

The optimizer regression file still contained twelve obsolete expectations
from the previous architecture. It now checks the active four algorithms,
strategy version 6, two-frame samples, diagnostic setting timestamps and the
universal host wrapper. Endpoint publication/crash recovery, immutable image
evidence, cancellation, serial motion, fresh readbacks, score uncertainty and
image-retention checks remain covered. All 36 cases passed.

The two generated measurement plans agree and their static consistency check
passed. Schema 12 accepts positive current exposure and the validated best-start
record; older schemas were preserved. In total, **144 targeted checks passed**:
22 storage, 26 parameter/Combined, 45 lighting/exposure/metadata and 51 optimizer
regression/best-start checks. Native registration checks and the standard YASE
wrapper checker also passed for all 15 entries.

Changed source files pass the whitespace check.

## Standalone emulator update

The emulator was confirmed idle with its previous cancelled invocation fully
archived, then shut down through its supported control endpoint. Nine shared
Python/metadata files were updated after backing up both databases and the
replaced source files. All 221 managed source files matched the repository by
SHA-256 afterward, and all 15 entries resolved using the installation's own
Python interpreter.

After restart, the browser showed **Emulator connected**, the preserved
cancelled invocation, Program 29's ten-turn history, and the existing camera
and illumination state. No new workflow was started. Deployment and verification
records are in
`yase developer simulator/output/todo_implementation_20260914/` at the repository
root. These checks verify the package and restart; the numerical/GUI behavior
above was tested offline, not on physical hardware.

## Follow-up: move to best position only

The setup window now has a separate **Move to best position only** button. It
requires a valid completed best record for the active named run, and needs no
ROI or algorithm selection. The best record is revalidated after the dialog
returns. A stale saved-start ROI does not prevent this independent move-only
action.

After selection, the native optical program reads all ten positions afresh,
restores only Z1/Y1/Z2/Y2 through serial absolute commands and readbacks, and
finishes once all four axes are within the existing 0.2 µm software tolerance.
An already-reached target needs no move; a failed readback stops further motion.
No optimizer session is created, and the saved start/best records remain
unchanged. The initial setup preview is still captured before opening the
dialog. After selection there are only movement/readback commands, with no
image scoring, search, autofocus or camera/light setting writes. The normal
kernel archive retains the requested target and actual final readbacks.

Fifteen move-only backend/kernel tests passed, covering missing/stale selections,
cancellation, unchanged saved evidence (including reused or unreadable old state
files), already-reached targets, wrong/partial readbacks, and restart/duplicate
receipt handling. Seventeen setup-window/service integration tests passed,
including the enabled button without an ROI or algorithm, disabled behavior
without a best record, and actual button placement/callbacks. All 36 existing
optimizer and seven current-exposure cases also passed: **75 distinct checks**.
Native program registration and the scoped whitespace check passed.

The idle standalone emulator was updated with the three changed shared Python
files after database/source backups and a supported shutdown. All 221 managed
source hashes matched and all 15 native entry handlers resolved with its own
interpreter. The restarted browser showed Emulator connected, the existing
cancelled Program 29 and ten-turn history, and preserved exposure/illumination.
No new workflow was started. The follow-up deployment and verification records
are in `yase developer simulator/output/best_move_only_20260914/`.
