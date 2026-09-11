# Run storage and retention

Working-folder implementation for complaint 13. Migration packages and retained
run archives were not edited. Lighting settings, autofocus search decisions,
motion commands, manual-save content, and evidence image-retention policies are
unchanged.

## Layout for new kernel invocations

```text
python_env/log/
  standard_cleanroom_state.sqlite3       canonical shared state and receipts
  standard_cleanroom_state.sqlite3-*     SQLite-owned sidecars, when present
  manual_saved_position_images/          existing named manual saves
  manual_save_runtime/<session_id>/      manual-save interchange and diagnostics
  cleanroom_run_evidence/
    <run_id>/
      run_start.json
      captures/...                      existing accepted capture revisions
      final_placement/...               existing completion evidence
      procedures/...                    existing optical / AF evidence
      runtime/<session_id>/
        storage.json                    owner, program and invocation identity
        kernel_status.json              latest command/terminal status
        cleanroom_*.json                 memory, state, inputs, results, review files
        scratch/python_vision_input.bmp  last camera transfer consumed here
        scratch/<temporary UI exchange> automatically removed when UI returns
        logs/tmpython.log[.1-.3]         debug messages emitted inside the adapter
    operation_<session_id>/
      runtime/<session_id>/...           actions with no named-run owner
  _service/tmpython.log[.1-.3]            worker messages outside adapter execution
  _service/tmpython.lock                 cross-worker rotation lock
```

Not every invocation creates every optional file. Run and service log
directories also contain their own rotation lock. A lock file is not evidence
and its existence does not mean a worker is still running.

## Ownership and lifecycle

* A fresh Combined invocation starts in an operation folder while calibration
  prerequisites and the run-name dialog are checked. Once Start Run succeeds,
  that invocation's preflight directory is adopted by the named run. It is a
  checked, same-tree rename into an unused destination, never an overwrite or
  merge of another run. Cancellation before naming retains an operation folder.
* Optical alignment and other entries using current-run memory attach
  to that run, with a **new session directory for every invocation**. Another
  attempt cannot overwrite the preceding attempt's runtime files. Existing
  `procedures/<type>/<procedure_id>` archives continue to retain each procedure.
* The two calibration entries always get independent operation folders. Their
  calibration values travel through canonical SQLite memory into the next run;
  that run retains the resulting memory snapshot in its runtime directory.
* Manual saves retain their existing archive and metadata contract. Their
  interchange lives in `manual_save_runtime`, outside the archive, so a cancelled
  save does not create an apparent saved position.

These operation folders are deliberately kept even when an action is cancelled
or fails. They identify which invocation failed before a named run existed.
They are not implicitly treated as accepted capture runs.

## State and restart

The 13 production callable YASE entries share the same host and universal kernel.
New physical invocation names use a readable program prefix and a short suffix
derived from the session ID, with a maximum of 53 characters. The suffix prevents
simultaneous invocations from selecting the same minute-based directory before
either creates files. Reconstructing the same session gives the same name;
existing recorded ownership keeps its original path on resume. A directory
marker owned by another session is rejected before projections are written.
Their retained program literals such as `log/cleanroom_vision_memory.json`
are **logical compatibility names**, resolved by the adapter at runtime. There
is no new machine-side path variable and no change to the bytecode or movement
syntax. SQLite projection keys retain those names for compatibility.

SQLite remains authoritative for sessions, pending actions, receipts and domain
state. Run ownership is stored in that state and is reused on resume; resuming
an older session does not follow a newer session's current-run pointer. Only
the shared workflow memory and last completion record are handed to a fresh
entry. Old optimizer/review/result projections do not become a new entry's
working files. A missing JSON projection is reconstructed from that session's
canonical revision. Optical passed-state updates retain their existing
checkpoint schedule rather than serializing a second full state on every turn.

The adapter restores/deletes stale projections **only inside its own invocation
directory**. Explicit archive inputs and old flat files are never treated as
owned writable projections. Historical capture layouts and their evidence remain
preserved. The saved-run Replay feature and its `LATEST_COMPLETED` source
selection were retired on September 9; durable host restart and receipt recovery
remain independent of that removed feature.

Accepted captures, measurements, procedure manifests, best/pre-position records
and final-placement evidence retain their existing schemas and locations.
The scratch image is only the last transfer, not a new archive of every AF frame.
Existing AF image-retention limits therefore remain unchanged.

For inspection or export, preserve the whole named run directory. For continuing
a paused invocation, preserve its canonical SQLite database as well: evidence
alone is not a replacement for pending-action/receipt state. Do not remove an
active run, its runtime files or SQLite-owned files while continuing that session.
Removing a finished run's files does not purge its historical SQL records. No
automatic deletion of durable run evidence or SQL history was introduced.

## TMPython debug logs and remaining machine-owned files

When the universal host starts, it replaces existing standard Python file
handlers whose destination is `python_env/log/tmpython_*.log`. The replacement
preserves their formatter, level and filters, leaves other application/console
handlers alone, and requires no change to TMPython.ini or the vendor package.
Installation is repeated idempotently in case the worker recreates its handler.

Messages inside adapter execution go to that invocation's `logs` directory;
messages before/after it go to `_service`. Each sink has a **2 MiB current file
and three backups: at most 8 MiB**, with a 64 KiB limit on an individual verbose
debug record. A file lock serializes append/rotation across worker processes.
Only these debug backups are rotated; canonical state and experiment evidence
are not truncated. Logging failures cannot interrupt receipt persistence.

Two limits are explicit:

1. TestMaster's verified IMAQWriteFile contract still writes relative
   `python_vision_input.bmp` under its process data directory. The emulator uses
   its own equivalent transfer slot. Python copies that image into the owning
   invocation's scratch folder before passing it to domain code. Changing the
   machine's IMAQ destination to an absolute run path previously caused 50003,
   so the transfer slot remains a shared machine-owned scratch exception.
2. A vendor worker can write startup messages before our kernel loads. Existing
   flat logs, including that initial bootstrap file, are left intact; after the
   first host call its matching handler is redirected and bounded. Offline tests
   cover standard logging handlers and cross-process rotation. Actual installed
   TMPython logging must still be checked on the machine; this implementation
   cannot redirect an unrelated native logger or messages emitted before import.

Old run archives, old flat JSON/logs, and currently staged emulator snapshots
were not bulk moved, rewritten or deleted. New sessions use this layout. The
already open emulator session retains its immutable kernel snapshot; create a
new emulator session to exercise the updated kernel.

## Validation

See the companion `audits/run_storage_validation_20260908` outputs for repository
checks: 264 kernel tests, 109 emulator tests, then 16 final follow-up checks
(15 storage tests plus a real Combined first-review cancellation). All passed.
The contract audit confirms 15 identical callable kernel bodies and 159
serialized receipt round trips. A fresh, isolated emulator session completed
the safe-position entry; all 11 changed runtime modules in that session match
the final working source by SHA-256. Its runtime contains no flat JSON outputs.
The retained session is `yase developer simulator/output/run_storage_final_20260908`.

Targeted coverage includes separate runs and repeated invocations,
preflight adoption, recorded-owner restart, projection recovery, historical
source immutability, latest-completed selection, manual cancellation, camera
copy ownership, and bounded log rotation. Validation is offline; no TestMaster
or physical motion was run.

The separate Optical Optimization Evaluation feature was removed later on September 8.
The validation counts above describe the earlier storage implementation; V24 records
the final 14-entry inventory. Optical Alignment remains active.
