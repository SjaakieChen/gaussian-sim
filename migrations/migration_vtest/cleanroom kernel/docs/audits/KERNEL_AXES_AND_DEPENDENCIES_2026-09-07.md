# Kernel axis, action and configuration audit - 2026-09-07

All **15 callable cleanroom entry XSEQs share one executable kernel body**.
The only executable difference is their fixed entry ID. The kernel now covers
all 18 stage identifiers in the captured installed prototypes, including both
towers' yaw, pitch and roll. Generated callable XSEQs perform **zero external
numeric-variable reads**. Changes are in the working kernel and its developer
emulator; no migration was edited or synchronized.

The reproducible per-file inventory, hashes, variable references and prototype
check are in [the JSON audit](KERNEL_AXES_AND_DEPENDENCIES_2026-09-07.json).

## Axis support and authoring

| Group | Exact identifiers | Supported actions |
| --- | --- | --- |
| Camera | `Camera_X`, `Camera_Y`, `Camera_Z` | Absolute/relative move, matching completion wait, absolute readback, user-offset query, per-axis fiducial query |
| Tower 1 | `Align_X1`, `Align_Y1`, `Align_Z1`, `Align_Yaw1`, `Align_Pitch1`, `Align_Roll1` | Same |
| Tower 2 | `Align_X2`, `Align_Y2`, `Align_Z2`, `Align_Yaw2`, `Align_Pitch2`, `Align_Roll2` | Same |
| Zoom | `Zoom` | Same |
| Virtual cursors | `CursorX`, `CursorY` | Same protocol/dispatcher coverage; these are configured cursor devices, not extra mechanical axes |

Moves retain the existing `No sync -> SUB_SYS_AxisWaitFinishList -> Timeout
branch -> fresh absolute QueryStage` sequence. A relative move's absolute
endpoint is persisted before execution; retry after a lost receipt sends that
endpoint, never the relative delta again. Rotation values receive no new scaling.

The new `all_axes` snapshot contains all 18 axes. Existing `all_10` and
`optical_4` snapshots/captures keep their original ordered sets. Manual Save
therefore still queries the same ten stages; adding rotary support does not
silently expand its evidence contract or introduce rotary moves into a workflow.

The vendor calls all MoveStage numeric fields `[um]` and `[um/s]`, including
rotary stages. The retained driver scaling does **not** establish an independently
verified degrees/radians conversion. The kernel labels rotary/cursor metadata
`testmaster_native` and preserves those numbers verbatim. Existing wire field
names such as `target_um` are the installed ABI, not a claim that yaw is a length.
The 3D view still has no calibrated rotary pivot or native-unit-to-angle mapping.

Use [the typed helpers](../../python_env/standard_cleanroom_actions.py) when
writing a Python entry, rather than manually assembling a movement payload:

```python
from standard_cleanroom_actions import move_axis, query_axis, check_axis_fiducialed

readback = query_axis("Align_Yaw1")
offset = query_axis("Align_Yaw1", mode="user_offset")
fiducial = check_axis_fiducialed("Align_Yaw1")  # read-only; does not home

# Illustrative syntax only: values are native TestMaster units, not degrees.
command = move_axis("Align_Yaw1", target=-0.125, mode="relative",
                    start=2.75, velocity_preset="VelocityRotMedium")
# Existing entry handlers can return:
# EntryDecision.command_next(command.kind, command.payload, domain_state=state)
```

Relative `start` must be a fresh absolute readback. The helper requires either
an explicit velocity or a named kernel preset and rejects unknown axes, modes,
presets and ambiguous speed inputs before dispatch. No new action is executed
merely by installing the expanded kernel.

## Configuration removed from machine-variable storage

The retained September 7 `Systemvar.ini` supplied these exact values:

| Existing workflow setting | Retained value | Current source |
| --- | ---: | --- |
| `VelocityCameraMedium` | 5000 um/s | Kernel JSON, emitted as a numeric XSEQ literal |
| `VelocityAlignMedium` | 3000 um/s | Kernel JSON, emitted as a numeric XSEQ literal |
| `VelocityRotMedium` | 1000 native units/s | Same; available for new rotary actions |

All 19 recorded `MainVelocity` presets are retained in
[`standard_cleanroom_kernel_config.json`](../../python_env/standard_cleanroom_kernel_config.json),
alongside the axis registry and pose profiles. The validated loader is shared
by the generator, protocol, compatibility adapter and small offline VM. The
developer emulator uses the same configuration, staged into each new session.
Its code manifest includes the configuration JSON, so changing it in a saved
snapshot is detected on resume. Explicit emulator speed overrides remain
scenario inputs; previously stored values are retained on resume.

The source workflows contain 16 relevant `GetNumVar` statements: nine camera
medium references and seven alignment medium references. The compatibility
adapter translates those retained instructions into `kernel_numeric` requests.
The callable wrapper resolves each request with `Standard::set` and a literal
from the kernel JSON. It never calls VariableIO or opens Systemvar.ini. Unknown
variable names/scopes still fail rather than falling back to another source.
The compiled direct control programs and their source hashes remain unchanged.
Existing developer programs may still request the semantic `system_numeric`
profile: validation canonicalizes it to `kernel_numeric` before generating a
wire command. This compatibility spelling never restores machine-variable I/O.

An already running emulator keeps its original staged kernel. Launch a new
session to exercise this extension; old session snapshots are not rewritten.

This preserves the values recorded on September 7. It does not claim a fresh
read of the machine's settings today. Exposure/illumination readbacks, stage
positions and fiducial flags remain live observations; substituting constants
for those would change workflow functionality.

The source configuration SHA-256 is
`6809dfbd3b484799ac3b14c778e173a69f0a76c6407e4e2f103d960320c9a9e9`.
Only numeric velocity entries were extracted. Raw site configuration and
credentials were not copied into the runtime.

To change a preset, edit that one kernel JSON file, regenerate all wrappers,
and run the contract audit. Deploy the resulting kernel as one coherent set.
New simulator sessions now default to captured camera/alignment values
5000/3000 instead of the previous illustrative 1000/1000 timing defaults.

## Remaining TestMaster dependencies

| Dependency | Why retained |
| --- | --- |
| Hardware identifiers, installed drivers, scaling, limits and interlocks | These define and protect the actual machine. Moving workflow presets into the kernel does not replace device commissioning. |
| `SUB_SYS_AxisWaitFinishList` and its `Timeout` result | Existing completion/error behavior. The archive has its prototype, but not its implementation; rewriting it would require assumptions about completion and timeout semantics. |
| `wait_timeout_ms = 0` in compatibility actions | Existing marker for the helper-owned, unexposed timeout. A nonzero wire value remains timing provenance; this work does not pretend it programs the helper's timeout. |
| TMPython interpreter registration and JSON statement library registration | Required installed vendor services; names and paths remain those in MACHINE_CONFIGURATION.md. |
| `CAM_12`, analog-line mappings and the verified image output path | Hardware identity and actual acquisition/readback behavior. |

There is no additional Process/System numeric, Boolean or string variable I/O
in the 15 callable wrappers. Local YASE variables and the helper's shared
`Timeout` output remain; those are not replaced by guessed constants.

## Other actions found in the official manuals

The exact signatures were checked against the captured installed prototype,
because the PDF occasionally uses presentation labels that differ from the
installed parameter spelling.

| Action | Manual evidence | Disposition |
| --- | --- | --- |
| `StageCheckFiducialed` | TestMaster p.1022, section 5.63.12 | Added as read-only `axis_fiducial_status` for every registered axis. |
| `QueryStage` with `User offset` | p.1020, section 5.63.8 | Added as `single_stage_offset`, separately from absolute readback. |
| `GetDigIn`, `GetDigOut`, `GetAnalogIn` | pp.881-883, sections 5.37.2-5 | Useful next additions for vacuum/interlock/sensor observations, with explicit line allowlists and cache lifetime/timestamp fields. No line purpose is assumed from its name alone. |
| `SetDigOut` | p.888, section 5.37.14 | Candidate for explicit valve/shutter actions after identifying the intended output lines and active polarity. Not added as an unrestricted generic I/O writer. |
| `GetTimer` / `IfTimeout` | p.1040, section 5.64.29 | Candidate for kernel-owned timed polling. The manual describes the multi-sequencer behavior; replacing the existing motion waiter is a separate behavior change. |
| `Fiducial`, `FiducialMulti` | pp.1018-1019, sections 5.63.4-5 | Available explicit homing actions; not automatically inserted into ordinary workflows. The per-axis status check added here never homes. |
| `SetStageControl`, `SetStageLimit` | pp.1020-1021, sections 5.63.9-10 | Available, but enabling/disabling control or changing limits modifies machine behavior; retained outside this preset-removal change. |
| `GoToPosition`, `ChangePositionSet`, `ActivateRoom` | pp.1017-1019 | Depend on configured machine position/room sets, so they would reintroduce the editable external configuration the user wants to minimize. |
| `WaitDigIn` | pp.891-892, section 5.37.22 | Manual warns it interrupts parallel sequences while waiting; do not add it as an interchangeable generic delay. |

There is no `StopStage` primitive in the captured Stage-library inventory.
No guessed stop API or generic arbitrary-statement escape hatch was added.

Sources: [TestMaster 2020.1.10](../../../testmaster%20documentation/TestMaster%20Documentation%202020.1.10%20%281%29.pdf)
and [YASE September 2018](../../../testmaster%20documentation/Yase_TM_HB_Sep_2018.pdf).
YASE pp.39-42 explain prototype import and editor auto-correction; the offline
audit checks the on-disk signatures rather than relying on auto-correction.
TestMaster pp.1137-1138 document GetNumVar's Process/System/Path dependencies.

## Scope of the one-kernel finding

| XSEQ group | Count | Same callable kernel? |
| --- | ---: | --- |
| Working `SUB_cleanroom_manual` and `SUB_cleanroom_vision_workflow` | 15 | Yes; one normalized executable-body hash |
| Working `diagnostics/SUB_TestAxisActions_Standalone.xseq` | 1 | Separate direct diagnostic added afterward for physical axis testing; see [its guide](../../diagnostics/README.md) |
| `reference_data/compiled_program_sources` | 15 | Direct historical compiler inputs, not deployment entry points |
| `reference_data/compiled_program_sources_2026-09-07` | 15 | Historical reference copies, not runtime entry points |
| Repository `universal_yase_vm/SUB_UniversalPythonHost.xseq` | 1 | Separate earlier demonstration kernel; current cleanroom/emulator code does not import it |

Thus **all current callable cleanroom files agree**, but it would be inaccurate
to say every `.xseq` anywhere in the repository has the same implementation.
Historical input files and the independent demonstration were left intact.
The standalone diagnostic is intentionally outside the production kernel and
does not add a sixteenth production entry or change the compiled programs.

## Verification

The independent prototype audit passes for all 15 wrappers, 18 axes, 19 kernel
presets and 28 installed statement signatures. The actual serialized XSEQ probe
passes 159 command/receipt round trips, including both movement modes and the
timeout path for every axis. Additional tests cover false per-axis fiducial
responses, user-offset separation, fractional rotary recovery, malformed
configuration and unchanged ten-axis composite captures.

Final verification:

- **173 kernel tests passed**, including the full optical evaluation and saved-run
  replay workflows (272.63 seconds).
- **109 emulator tests passed**, including native motion/query/state restoration
  for all 18 axes, recovery, GUI controls and isolated snapshots (49.92 seconds).
- Generated wrappers and all 15 retained compiled programs pass regeneration
  checks. The source-control bytecode and source hashes remain unchanged.
- A fresh staged session, `kernel_axes_20260907_release`, passed startup checks
  and completed all **22 actions** of the all-command demonstration using a
  fresh Python interpreter for every turn. It returned both towers to their
  original demonstration corners and ended with `status=done`.

Logs and the compact fresh-session result are retained in
[kernel_axis_validation_20260907](kernel_axis_validation_20260907/).
All verification is offline; no TestMaster hardware was operated. The vendor
TMPython package is absent locally, so startup explicitly records its fallback
base class as a limitation rather than treating it as vendor-runtime validation.

Reproduce from the repository root:

```powershell
& '.venv/Scripts/python.exe' 'cleanroom kernel/tools/generate_standard_cleanroom_yase.py' --check
& '.venv/Scripts/python.exe' 'cleanroom kernel/tools/compile_active_xseq_programs.py' --check
& '.venv/Scripts/python.exe' 'cleanroom kernel/tools/audit_kernel_dependencies.py'
& '.venv/Scripts/python.exe' -m pytest 'cleanroom kernel/tests' -q -o faulthandler_timeout=600 --basetemp .pytest_kernel_axis_review
& '.venv/Scripts/python.exe' -m pytest 'yase developer simulator/tests' -q --basetemp .pytest_simulator_axis_review
```
