# Offline YASE conformance review - 7 September 2026

This records the earlier move-back and numeric-formatting work. The subsequent
[axis and dependency extension](audits/KERNEL_AXES_AND_DEPENDENCIES_2026-09-07.md)
expands coverage to 159 serialized round trips, adds explicit user-offset
queries, and replaces System/MainVelocity reads with kernel-owned constants.

The kernel now checks the actual generated XSEQ dispatch and JSON receipt path
in addition to the Python command protocol. This directly addresses the class
of error that reached today's cleanroom runs: the dictionary emulator returned
Python integers correctly while YASE formatted the same values as decimal JSON
numbers.

## What changed

| Finding | Correction and evidence |
| --- | --- |
| Move receipt `wait_timeout_ms` was formatted as a decimal JSON number. | Ported the September 7 fix into the active generator and regenerated all 15 wrappers. |
| Delay receipt `milliseconds` had the same defect. | Same correction, with a regression that changes the real XML formatter back to nine decimal places and verifies rejection. |
| Choice receipt `selected_index` also used the same decimal formatter. | Fixed this additional defect; both choice branches now serialize JSON integer 1 or 2 and pass the strict receipt validator. |
| The compatibility adapter accepted a `MoveStage` with no wait or a wait for another axis. | It now requires the supported `No sync` move followed immediately by the matching system axis-wait statement, before yielding a move. It does not silently repair unsupported asynchronous source sequences. |
| Four consecutive optical-axis queries were incorrectly labeled `single_stage`. | They now produce `stage_list` with the existing `optical_4` profile. |
| Query mode and system-variable source were discarded by the adapter. | Unsupported user-offset queries and reads outside `System/MainVelocity` fail explicitly. |
| Missing input variables silently became numeric zero or empty text. | The adapter reports the uninitialized variable. This is an offline correctness check, not a claim that every vendor default is modeled. |
| Fractional, nonfinite or out-of-range integer parameters could be truncated. | Compiled I32/U32 values are checked before conversion; the host and developer emulator reject delay/settle values exceeding the actual U32 type range. This is a data-type restriction, not a newly invented physical machine limit. |
| Finite input operands could overflow when computing a relative endpoint or motion duration. | The host and emulator reject nonfinite computed values before a simulated effect is applied. |

`tools/offline_kernel_conformance.py` reads the serialized XML and interprets
its closed statement subset with in-memory stage and I/O values. It follows
the real conditional skips and Goto labels, applies move/wait/query order,
formats numeric JSON through each actual `SetStrNum` precision, and submits
the resulting parsed receipt to the active strict protocol validator.
It does not import the generator as its source of truth. The existing
`tools/audit_template_yase_contract.py` also verifies the statement signatures
against `reference_data/deployed_statement_prototypes_2026-09-07.xml`, proves
that all 15 wrappers have the same executable body, and runs this new check.
The normal emulator launch runs this audit on its staged runtime before starting.

## Validation completed by this review

- 65 serialized-XSEQ command round trips passed: every one of the ten stage
  names in absolute and relative mode, successful and failed-after-effect move
  receipts, stage snapshots, system variables, settings, optics, capture, three
  integer delays, message and both choice branches.
- 23 new kernel regression tests passed. They deliberately corrupt formatter
  precision, wait presence/axis, move mode, query mode, output binding, and a
  Goto label; malformed XML behavior is rejected rather than reported as a
  successful semantic command.
- 71 focused tests passed in 5.33 seconds: the 23 regressions plus the existing
  protocol/store/host and generated-wrapper suites.
- Seven new developer-emulator numeric-domain tests passed in 0.17 seconds.
- Independent wrapper/prototype audit passed: 15 wrappers, 28 statement
  contracts, ten fixed stages, four analog lines, fixed `CAM_12`, and fixed
  `python_vision_input.bmp`.
- One earlier rich-workflow test run reached the repository's 120-second test
  timeout in the optical evaluator after five tests passed. It produced no
  assertion failure before that timeout. The broader integration run uses a
  larger test timeout and is reported separately in the main handoff.

Re-run the focused checks from the repository root in PowerShell:

```powershell
.venv\Scripts\python.exe 'cleanroom kernel\tools\audit_template_yase_contract.py'
.venv\Scripts\python.exe -m pytest 'cleanroom kernel\tests\test_xseq_execution_conformance.py' 'cleanroom kernel\tests\test_protocol_store_host.py' 'cleanroom kernel\tests\test_universal_yase.py' -q --basetemp=.pytest_tmp_xseq_review
.venv\Scripts\python.exe -m pytest 'yase developer simulator\tests\test_wire_numeric_domains.py' -q --basetemp=.pytest_tmp_wire_review
```

## Evidence and limits

Today's original defects and timing are recorded in
`migrations/move back/MIGRATION_V23_COMPLAINTS_2026-09-07.md`, items 5 and 6.
Official statement behavior was checked in the local
`testmaster documentation/TestMaster Documentation 2020.1.10 (1).pdf`:
pages 1019-1020 for move synchronization and absolute/user-offset queries,
1049-1050 for string concatenation and decimal formatting, and 887 for the
actual `IO::SetAnalogOut` signature. The deployed prototype remains the exact
parameter-spelling authority where the older PDF uses presentation labels.

The new probe models only the closed kernel statement subset. It is not a
complete TestMaster interpreter and does not load vendor LabVIEW VIs. Seeded
stage/I/O values are explicit test fixtures. It does not certify Windows
locale behavior, installed statement libraries, machine signs, fiducials,
acceleration, collision geometry, interlocks, real camera or lighting timing,
or numeric readback accuracy. Its timeout branch is an injected statement
result; it does not infer the system subsequence's physical timeout.
No hardware motion or commissioning was performed.

## Final fault-effect correction

The small `standard_cleanroom_virtual_machine.OfflineVirtualMachine` still
applied a command even when asked to return `failed_before_effect`. This was
the concrete defect already described in the imported emulator design notes.
Its `execute()` method now distinguishes the four supported outcomes:

- `succeeded` and `failed_after_effect` apply the simulated action once.
- `failed_before_effect` preserves positions, settings, setting timestamps,
  capture counts, external capture hooks and effect counters. It returns no
  fabricated readback.
- `indeterminate` requires an explicit Boolean `apply_effect` scenario input;
  the trace records that choice while the receipt retains its uncertain
  outcome. There is no inferred answer to whether the effect occurred.

Unknown outcomes, contradictory effect flags, non-Boolean scenario flags,
unknown commands and malformed receipt identity are rejected before effects.
Failure receipts carry the typed `recoverable` Boolean, and the success path
retains its existing result fields.

Validation after this final bounded change: **69 tests passed in 3.87 seconds**,
including **24 new fault-effect regressions** and existing protocol/store/host
restart, lost-receipt and composite-capture checks. The preceding complete
kernel run passed **118 tests**, and the developer emulator passed **91 tests**;
those broader runs preceded this small VM fault-only change. The focused run
covers its unchanged successful execution path as well as every changed fault
outcome. The browser walkthrough also completed the full 22-command demo,
including an explicit operator choice. These are offline results.

```powershell
.venv\Scripts\python.exe -m pytest 'cleanroom kernel\tests\test_offline_vm_fault_effects.py' 'cleanroom kernel\tests\test_protocol_store_host.py' 'cleanroom kernel\tests\test_composite_capture.py' -q --basetemp=.pytest_tmp_vm_fault_review
```
