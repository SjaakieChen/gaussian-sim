# SQL state, run evidence, and end-of-session cleanup

This change separates the data needed to resume active work from the results
needed after that work finishes. SQLite is the working cache. Files retain the
completed results and audit trail. An archive must be written and verified
before its corresponding SQL working data can be removed.

This is repository and emulator validation. It does not change the verified
TestMaster paths or establish physical-machine commissioning.

## Combined before Start Run

Combined's first machine request reads the fiducial status. It then checks both
saved ball calibrations using the canonical memory loaded from SQLite. The
measurement service receives a detached in-memory copy; it does not create or
read a `cleanroom_vision_memory.json` projection during this preflight.

The run-name dialog still runs in its own Tkinter subprocess. Its small
`request.json` and `result.json` exchange uses an operating-system temporary
directory. The directory is removed when the dialog call returns. These files
carry the dialog's defaults and submitted values, not camera images or new
measurements.

While the preflight checks and dialog are active, there is no operation/run
folder, `storage.json`, or `kernel_status.json` for this Combined invocation.
Cancelling preserves the preceding cleanroom memory and requests no motion or
capture. Once cancellation is terminal, the host can archive that invocation's
small command/receipt audit under `cleanroom_run_evidence/operations`; it creates
no named cleanroom run or vision-memory projection.

After a valid name and placement parameters are submitted, Combined creates the
named run folder and writes `run_start.json`. It creates its runtime directory
inside that folder and writes the first memory projection there. Existing ball
calibrations are copied into the new run; previous run-scoped capture and
transition data are cleared from the new run's working memory. No directory is
moved or deleted during this binding.

This layout applies to new Combined invocations. An already-bound older
invocation continues to resolve its existing directory. An older invocation
which has not yet bound a run must be restarted with the current source.

## What SQLite contains while a program is active

| Table | Purpose |
| --- | --- |
| `sessions` | Current program state, input, status, UI, summary and error; the state needed to resume the invocation. |
| `actions` | Every issued command, its payload/hash, dispatch count, handling status and recovery policy. |
| `observations` | Command receipts, observed results, attempts, outcomes and receipt hashes. |
| `revisions` | Per-turn copies of working state used for active inspection and recovery. |
| `shared_domain_state` | Latest shared cleanroom handoff and named values published through `Program.publish` and read through `Program.shared`, such as calibrations and saved anchors. |
| `artifacts` | Evidence paths, hashes and metadata. Camera image pixels are stored in files, not in this table. |
| `events` | Ordered, hash-linked program lifecycle and command/receipt events. |

The shared compatibility handoff for the built-in cleanroom workflows contains
the current `cleanroom_vision_memory.json` document and completion record. Other
temporary compatibility projections are local working data. Custom standard
programs can retain their own named shared values; cleanup must not discard
them merely because their names are unfamiliar.

## What happens at done, cancelled, or error

`StandardCleanroomStore.finish_session` commits the final program outcome through
an archive-first sequence. The archive contains the complete final session
state/input/UI/summary, every command and receipt, artifact metadata, and the
original ordered event audit. Repeated per-turn working-state bodies are
replaced with compact identity/phase/source metadata and an explicit pruning
marker; the original state hashes remain available. Historical intermediate
working memory is no longer a retained result.

1. The host builds the terminal archive while holding its SQL transaction.
2. It writes a compressed JSON file through a temporary sibling, flushes it,
   replaces the destination atomically and verifies the bytes against SHA-256.
3. It publishes and reads back the durable archive catalog under a file lock.
4. Only after successful publication does it delete this session's SQL actions,
   observations, revisions, artifacts and events. Its full SQL session state is
   replaced with a small terminal index pointing to the verified archive.

The normal paths relative to `python_env/log` are:

```text
cleanroom_run_evidence/<run_id>/kernel_sessions/<session_id>.json.gz
cleanroom_run_evidence/operations/<session_id>/kernel_session.json.gz
cleanroom_run_evidence/kernel_archive/catalog.json
```

A session attached to a named run uses the first path. Independent calibration,
manual, generic programs, and cancelled pre-start invocations use the second.
Existing captured images are referenced by their evidence metadata; archive
creation does not duplicate their pixels.

If file publication fails, the terminal result and its working records remain
in SQL for a later archive attempt. That failure does not rerun machine actions
or change a successful result into an instruction to repeat the program.
`archive_terminal_sessions()` retries completed sessions; active and paused
sessions retain their complete SQL recovery data.

The terminal index retains identity and outcome status so late or duplicate
receipts can return the archived final result without executing the handler
again. The index is durable metadata, not a second copy of the full run state.

## Recovering shared data with a fresh database

Each terminal archive retains the shared values most recently published by its
source session. The catalog tracks the newest revision for every shared key.
Older completed sessions cannot overwrite newer published values; conflicting
values at the same revision are rejected.

When a store is opened, it reads the neighboring catalog and reconstructs any
missing terminal indexes and latest shared records from verified archives. A
fresh database in the same directory can therefore recover completed sessions,
ball calibrations, the cleanroom completion handoff and arbitrary named
`Program.publish` values. It does not reconstruct unfinished execution from
terminal archives: active work still requires its SQL cache.

Archive checksums and ownership must be valid. Missing or corrupted evidence
must fail recovery rather than silently substituting empty calibration data or
pretending an archived invocation is new. Existing newer SQL shared revisions
are preserved.

## Files and cleanup boundaries

Named-run files contain images, reviewed geometry, measurements, the final
result, and the command/receipt audit needed for later inspection. Latest shared
values also have a durable file representation so a fresh SQLite cache can
recover calibrations and published records.

Per-dialog exchange directories are temporary and are removed after use.
The current camera-transfer scratch file is a last-frame copy, bounded to one
file per invocation. Named-run runtime JSON and that scratch copy are not swept
from disk by the SQL cleanup. Existing image and manual-save archives are not
deleted.

SQLite keeps the small terminal indexes and latest shared records. Those
indexes still grow with the number of retained invocations; the repeated
full-state/command copies are removed from SQL after archiving. SQLite can
reuse pages freed by deleting or replacing working data. Its file
size therefore need not shrink immediately after cleanup. Repeated `VACUUM`
during program execution is not the storage policy. Durable evidence and audit
files continue to grow as more runs are retained; cleaning the working database
does not mean discarding those results.

## The emulator's separate database

The standalone emulator also has `state/sessions/machine/simulation.sqlite3`.
This database is separate from the production kernel store. It keeps the
current simulated machine pose/world checkpoint and the active journal used to
resume simulated execution.

At startup and at terminal completion, its journal exports eligible completed
invocations' `simulator_events` and capture metadata to verified compressed
archives under `evidence/simulator_sessions` beside the emulator database.
The original event chain is checked before export and original event hashes
remain in the archive. Only after verification are those SQL event/capture
rows removed. Small `simulator_event_archives` indexes retain the file hashes
and event-chain endpoints.

The live machine checkpoint stays in `simulator_meta`. Effect-count entries
for verified archived actions are removed; active action identities remain.
New historical events keep the position/settings/world information needed to
inspect that point in the run, without copying the cumulative restart cache
into every event. An automatic export failure retains the SQL history and
records a pending retention error for later retry.

History readers load selected production and emulator archives into temporary
in-memory SQL tables for inspection. They do not copy that archived history
back into the persistent databases. A compact revision explicitly says that
its per-turn working memory was cleared; the final result and command/receipt
audit remain inspectable from their archives.

## Validation

The dedicated pre-start tests cover calibration/fiducial rejection, Start Run
cancellation, detached canonical-memory reads, refusal to import stale JSON,
OS-temporary dialog cleanup, named-folder creation without `rename` or `rmdir`,
and preservation of standalone file-based measurement calls.

The native Combined/reference sequence tests preserve the same command order,
first-review cancellation, retake behavior, velocity guard and pending-command
resume behavior. Their retained statement interpreter delegates only the
changed pre-start storage handoff to the current service; the reference program
sequence remains unchanged. Scripted vision decisions in those tests establish
orchestration, not physical optical behavior.

Host-level recovery tests create a separate, previously nonexistent database
beside the evidence, recover the newest named publication, and submit old final
receipts without re-entering the program. Corrupt-archive recovery is rejected.
All fifteen registered program handlers resolve in an isolated Python process
with the archive module installed.

The final archive implementation passed all ten Combined regression cases:
six startup/review/velocity scenarios, three wrapper/park/pending-receipt checks,
and the full scripted orchestration comparison. The three focused checks
completed in 13.45 seconds. The full scripted case initially exceeded the
existing 120-second per-test limit; rerunning only that case, unprofiled with
`-o faulthandler_timeout=600`, passed in 152.47 seconds. This validates the final
sequence and storage behavior without claiming performance parity.

## Final release review: overlapping session handoffs, 15 September

An older session previously republished its complete compatibility document
on every turn, including cancellation. If another session had since published
a new active run or calibration, the older session could silently replace it.

The host now retains a copy of the compatibility document supplied to the
handler. An unchanged document is not republished. A deliberate change is
published only against that original value; a conflicting newer publication
uses the existing `MemoryConflict` error path. The SQL transaction rolls back
the attempted command and shared writes together. Handler exceptions and
conflict finalization retain session evidence without publishing their
possibly modified compatibility documents.

This changes neither motion order nor motion-readback policy and adds no
operator confirmation. Existing saved sessions and direct legacy store callers
derive the comparison baseline from their existing state; there is no new
required saved-session field. New regression coverage checks an older passive,
cancelled, completed or failed session against a newer running session, valid
updates, conflicting updates, restart compatibility and atomic rollback.

Terminal integration checks now load completed optimizer state and command
history through the verified archive instead of expecting deleted working SQL
rows to remain. Release-wide results accompany migration V26.
