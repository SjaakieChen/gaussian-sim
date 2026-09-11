# General program interface

The universal YASE kernel handles the machine command protocol, observations and
errors. It no longer declares any saved-run Replay setting. Its single optional
callable input is `Program arguments (JSON)`, default `{}`, bound to
`s_EntryInputJson`. The wrapper inserts that JSON value as the host's `entry_input`
object, without quoting it as a second JSON string. The host validates the object;
each program owns the meaning and validation of its own argument fields.

Programs without arguments need no extra settings. There is no `CHOOSE` sentinel,
source selector, replay move limit or final-placement option in the kernel.
The generated wrapper still identifies its entry with `s_EntryId` and uses the
existing TMPython `ParamIn` / `ParamOut` contract. YASE continues to execute all
machine commands. Python does not gain direct hardware access.

## Custom wrappers

The inventory contains 13 retained compiled entries plus `SUB_CalibratePlate`.
Direct Python registrations in `program_entries.json` automatically join normal
wrapper generation. A separate example can also use the same kernel:

```powershell
python "cleanroom kernel/tools/generate_standard_cleanroom_yase.py" `
  --entry-id SUB_DemoVisionPushSquare `
  --output "my-program/SUB_DemoVisionPushSquare.xseq"
```

The equivalent Python API is `generate_wrapper(entry_id, output_path, check=False)`.
The output filename must match the entry ID. `--check` can also validate that
custom output. With no custom-entry arguments, generation and checking cover
all registered wrappers (currently 14 in the source project). Native ISO-8859-1 serialization, CRLF, captured
statement help and editor history/folds use the same renderer in both paths.

## Registration, state and verified example

`python_env/program_entries.json` maps an entry ID to a local Python module and
step function. The host and emulator use that same deployed manifest. Optional
`program_api.Program` helpers provide a JSON-backed phase, command queue, memory
and receipt result without adding another machine-execution path. Direct Python
entries do not require their own compiled program JSON.

Module names may be ordinary local packages, for example `plate.calibration`
with `plate/__init__.py` and `plate/calibration.py` inside `python_env`. Manifest
entries are listed without importing their application code; only the selected
handler is imported when the host runs it. Existing registration hooks remain
available, and the retained cleanroom hook delays loading its compiled adapter
until a retained compiled entry executes. Missing source files and invalid names
are reported when loading the registry; function/import errors belong to the
selected program's execution.

A copied direct-Python-only project can omit `programs/` entirely. Staging,
deployment and execution use its local `program_entries.json`; the old compiled
manifest is required only when retaining compiled entries. Any compiled manifest
that is present still receives the existing content and statement-count checks.

State survives reopening the same invocation. Starting a separate invocation
does not inherit its arbitrary program memory. Programs can explicitly share
named JSON records with `Program.shared(name)` and `Program.publish(name, value)`.
Publication commits atomically with the next command or completion decision.
Concurrent changes reject the stale writer; duplicate receipts do not repeat a
write. Cancellation and failure leave existing shared records unchanged.
Direct programs do not load the retained compiled workflow's compatibility state.
`Program.files()` provides short run-owned artifact paths relative to the owning
database, without hardcoded machine drive letters or a global image-review file.

The isolated [square-push example](../examples/square_push/README.md) passed its
real-host integration test twice: 102 turns, 39 captures, one Retake and
15 increments per arm, with image-measured pushes of 997.639 um and 1001.432 um.
The 112 kernel checks using offline TestMaster doubles and 22
experimental/readiness checks passed, as did all 94 frontend `*.test.js` tests.
Live standalone Run 51 also completed successfully, including choice dismissal,
Show choice, Retake, both pushes, Finish and a browser refresh during execution.
Its session ID is `sim-25320af40f124934a5e991b4ef0e0787`. Stopping and restarting
the installed emulator preserved exact positions, outputs, world state, active
run/phase/status, SQLite program memory/summary and all 39 captures. Timeline
navigation across runs, turns and steps kept the selected step stable and
left the live machine state unchanged. The retained standalone report is
`evidence/square_ui_run51_20260909/report.json`.

Seven negative-vision checks passed for blank, ambiguous, edge-clipped and
malformed capture data. The real host records a durable error with no further
command or pending action, preserving stages, settings and world state.
Host reopening and a duplicate receipt keep that error without issuing a move.
Completed-run restart does not establish mid-push interruption or lost-receipt
recovery after physical contact; those remain distinct future scenarios.

The tested standalone compatibility interpreter is Python 3.11.11, not exact
3.11.0. The example's camera Jacobian belongs to its measured camera pose and
zoom; changing either can invalidate it. Retake alone does not recalibrate.
Only exposure was manually changed in the live exercise so far. The synthetic
contact model and these tests establish software behavior, not physical
calibration, machine collision protection or hardware commissioning.

## Retired feature and retained evidence

Removed executable artifacts:

- `python_env/cleanroom_run_replay.py`
- `python_env/_cleanroom_replay_selector_subprocess_runner.py`
- `programs/replay_saved_run.json` and its current manifest entry
- `SUB_cleanroom_manual/SUB_CleanroomReplaySavedRun_Guarded.xseq`
- the corresponding retained direct-XSEQ compiler input and provenance entry
- replay-specific tests, registry entry and preflight exceptions

Historical scientific images, saved coordinates, review evidence, dated audit
reports and the immutable September 4 baseline manifest remain intact. The
historical fixture hash test remains. These records do not make Replay an
available program. Generic pending-action recovery, repeated receipt handling,
and emulator timeline inspection are separate functions and remain supported.

This is an offline architecture change. It adds no physical calibration evidence
and changes no machine path, interpreter setting or hardware limit.
