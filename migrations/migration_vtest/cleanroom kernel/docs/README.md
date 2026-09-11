# Cleanroom kernel: current working architecture

Status: current working codebase, with offline validation and isolated emulator snapshots.

This folder was renamed from the YASE template and now contains the working
cleanroom implementation. The September 7 move-back changes are integrated;
see the [deployment audit](audits/MOVE_BACK_DEPLOYMENT_2026-09-07.md).
It is not a migration package or evidence of physical commissioning.

The latest [axis and dependency audit](audits/KERNEL_AXES_AND_DEPENDENCIES_2026-09-07.md)
documents all 18 axes, kernel-owned velocity presets, and the remaining vendor
dependencies. The 13 retained callable entries and the new plate-calibration
entry use one generated kernel body. Changes
in this working folder do not require synchronizing migration archives.

The current parity record is
[EXPERIMENTAL_PARITY_REBASE_REPORT_2026-09-06.md](EXPERIMENTAL_PARITY_REBASE_REPORT_2026-09-06.md).
The September 4 reports and optimizer addendum are retained as dated history;
their schema-11 fast optimizer is no longer part of the current runtime.

## Architecture

[Program authoring options](NONCODER_PROGRAM_AUTHORING_2026-09-09.md) compares
reusable Python operations, a Python-generating builder and a visual editor.
It separates today's implementation from proposed review/measurement/scan
abstractions; it does not introduce a second deployed program engine.

All production entry points use byte-identical universal XSEQ control bodies after
normalizing sequence metadata and the fixed entry ID:

```text
generated universal XSEQ wrapper
        -> standard_cleanroom_host (schema-1 turn protocol)
        -> SQLite journal and canonical passed state
        -> fixed entry registry
        -> Python step handler or retained XSEQ source adapter
        -> one allowlisted semantic machine command
        -> committed observation and next turn
```

The adapter can emit only the fixed stage, analog-line, camera, wait, capture,
message, and two-choice branches encoded in the universal wrapper. It cannot
invent a stage name, camera ID, analog line, or arbitrary machine command.

The 13 retained workflows are loaded directly from the XSEQ files in
`reference_data/compiled_program_sources`. The adapter parses and validates
those authoritative sources without generating separate JSON program files.
Runtime does not import another source tree. The adapter resolves the
retained programs' `GetNumVar(System/MainVelocity)` instructions through local
kernel constants; generated callable wrappers contain no external numeric reads.

New programs register ordinary Python step handlers. The plate program's
`plate_calibration.py` owns its workflow and calls reusable operations in
`program_blocks.py`. The temporary JSON recipe layer has been removed; no JSON
workflow definition or graphical program editor is shipped. Configuration,
kernel messages and durable data may still use JSON. See
[plate calibration and reusable operations](PLATE_CALIBRATION_AND_BLOCKS_2026-09-09.md).

## Current optical contracts

The template now uses the active optical behavior:

- optimizer session schema 12 and score definition 3;
- strategy implementation 5, with only `adaptive_paired_compass` and
  `balanced_two_radius_compass` selectable;
- three fresh frames per optimizer sample;
- commanded exposure 1000, all three illumination outputs 0, and the XSEQ's
  50 ms post-setting settle;
- current/saved pre-optimization start selection, immutable run pre-position,
  separate saved best position, finalist tournament, fresh endpoint score, and
  final readback at the selected endpoint;
- a three-second motion-free orderly-abort window at each optimizer block
  boundary; timeout continues automatically;
- the separate Optical Optimization Evaluation feature was removed on September
  8; the Optical Alignment optimizer remains active and unchanged.

The four common/differential vectors are a complete coordinate basis for the
four controlled transverse axes. They do not assume the unknown coupling mode
is Gaussian, separable, or aligned with those vectors.

The former `pattern_bracketed_fast` engine, seven legacy strategy IDs, schema-11
contract, and template-only anchor integration have been removed from the
current code and test surface. Historical reports remain explicitly dated so
old evidence can still be interpreted without suggesting those components are
selectable now.

## Durable state

The universal host writes a pending action before returning it to YASE and
commits each observation before calculating another action. Repeated identical
receipts are idempotent; conflicting receipts are rejected. Absolute settings
and endpoint moves are replayed as absolute recovery actions.

The copied schema-12 optimizer retains one small template-only adapter hook:
the host passes its current JSON document directly through SQLite revisions.
Operational JSON state files are compatibility projections, so deleting a
projection during an offline host restart does not discard the canonical
optimizer state. Image bytes and procedure archives remain durable evidence.
No optical decision rule is changed by this hook.

New kernel invocations place their JSON projections beneath
`log/cleanroom_run_evidence/<run_id>/runtime/<session_id>`. Repeated procedures
have separate invocation folders; calibrations get independent
operation folders. Manual archives and the shared SQLite database stay global.
See [Run storage and retention](RUN_STORAGE_2026-09-08.md) for ownership,
recovery, legacy files, the fixed camera transfer slot, and bounded service logs.

## Important paths

| Path | Role |
| --- | --- |
| `baseline_manifest.json` | Immutable September 4 historical source capture; it is not a live-parity assertion. |
| `tools/generate_standard_cleanroom_yase.py` | Canonical generator/checker for retained production wrappers and registered Python entries. |
| `tools/validate_xseq_programs.py` | Validates the retained XSEQ programs directly without generating program files. |
| `reference_data/compiled_program_sources/` | Authoritative retained XSEQ files; the directory name is historical. |
| `python_env/xseq_program_source.py` | Loads and validates the local retained XSEQ sources. |
| `python_env/plate_calibration.py` | Python workflow for four-corner base-plate calibration. |
| `python_env/program_blocks.py` | Shared capture, focus, review, centering and memory operations. |
| `python_env/standard_cleanroom_host.py` | Sole bare TMPython entry and durable turn coordinator. |
| `python_env/standard_cleanroom_protocol.py` | Schema-1 validation and closed-command allowlists. |
| `python_env/standard_cleanroom_kernel_config.json` | Single working configuration for axis names, pose profiles and the 19 captured velocity presets. Regenerate wrappers after edits. |
| `python_env/standard_cleanroom_actions.py` | Validated axis move, absolute/user-offset query and per-axis fiducial-status helpers. |
| `python_env/standard_cleanroom_store.py` | SQLite sessions, revisions, receipts, attempts, and event chain. |
| `python_env/standard_cleanroom_xseq_adapter.py` | Retained-XSEQ interpreter and compatibility-state bridge. |
| `python_env/standard_cleanroom_run_storage.py` | Run ownership, invocation directories, camera copy and UI scratch routing. |
| `python_env/standard_cleanroom_logging.py` | Bounded TMPython debug sinks with run/service separation. |
| `tests/support/standard_cleanroom_virtual_machine.py` | Test-only deterministic protocol executor; never deployed or connected to TestMaster. |
| `reference_data/cleanroom_optical_optimizer_contract_v12.schema.json` | Current optimizer JSON Schema copied from active. |
| `reference_data/historical_optimizer_frames/` | Exact older frames retained to verify that current saturation safeguards reject them as decision inputs. |
| `reference_data/historical_replay_runs/` | Preserved historical images, coordinates and review evidence; the saved-run Replay feature is retired. |

## Offline verification

From the repository root:

```powershell
.\.venv\Scripts\python.exe "cleanroom kernel\tools\generate_standard_cleanroom_yase.py" --check
.\.venv\Scripts\python.exe "cleanroom kernel\tools\validate_xseq_programs.py" --check
.\.venv\Scripts\python.exe "cleanroom kernel\tools\audit_kernel_dependencies.py"
.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider "cleanroom kernel\tests" -q -o faulthandler_timeout=600
```

These checks prove repository regeneration, protocol, persistence, and offline
virtual-machine behavior only. Before any physical use, TestMaster import,
TMPython registration, actual stage/analog mapping, interlocks and limits,
signs, velocities, waits, camera timing, and supervised first motion still
require machine-side commissioning.
