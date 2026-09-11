# Cleanroom kernel

This is the current working cleanroom codebase, renamed from the YASE template.
The separate Optical Optimization Evaluation feature was removed on September
8 at the operator's request. Optical Alignment and its optimizer remain active.
The unused saved-run Replay entry was removed on September 9. There are now
13 retained production entries plus the new `SUB_CalibratePlate` program; see
[plate calibration and reusable operations](docs/PLATE_CALIBRATION_AND_BLOCKS_2026-09-09.md),
[the general program interface](docs/GENERAL_PROGRAM_INTERFACE_2026-09-09.md) and
[the removal note](docs/OPTICAL_EVALUATION_REMOVED_2026-09-08.md).
The September 7 move-back fixes are merged into its universal-wrapper and Python
program architecture. See [the deployment audit](docs/audits/MOVE_BACK_DEPLOYMENT_2026-09-07.md)
for backup paths, exact source hashes, selected changes, and archive gaps.

The [axis and dependency audit](docs/audits/KERNEL_AXES_AND_DEPENDENCIES_2026-09-07.md)
covers the 18-axis kernel, yaw/pitch/roll support, per-axis queries, the 19
kernel-owned velocity presets, and the one-kernel inventory of all current
callable entries. Edit presets in
`python_env/standard_cleanroom_kernel_config.json` and regenerate all wrappers
with `tools/generate_standard_cleanroom_yase.py`; audits reject stale constants.

All generated YASE wrappers have 22 named sections using the editor's native Shrink
feature. They open collapsed; double-click a section's **+ / -** symbol to
expand or hide it. These headings only control the display: statement order,
labels, parameters and execution are unchanged. Regeneration preserves the
sections. See [the section format and validation](docs/YASE_EDITOR_SECTIONS.md).

Use the separate [standalone YASE axis test](diagnostics/README.md) to collect
machine-side evidence for the new axes. It defaults to read-only queries and
can test one explicit relative move and a separately confirmed absolute return.

Retained YASE workflows are read directly from their XSEQ sources by the
production adapter. Separate generated JSON programs and the JSON recipe
layer have been removed. The new plate program runs ordinary Python composed
from shared capture, focus, review, centering and memory operations.

Retained workflows keep their runtime JSON state, restart projections and diagnostics under
their own `runtime/<session_id>` directory. See the
[run-storage notes](docs/RUN_STORAGE_2026-09-08.md) for manual-save/SQLite
exceptions, bounded debug logs, and compatibility with older run archives.
Direct Python programs keep their state in SQLite. `Program.files()` provides a
short run-owned directory next to that database, and `Program.shared()` /
`Program.publish()` read and transactionally update named project records.
JSON remains in configuration, command messages and runtime data; it is not
an additional program-definition requirement. Validate retained source files
with `tools/validate_xseq_programs.py --check`; no program files are generated.

The [3D developer emulator](../yase%20developer%20simulator/README.md) stages an
isolated copy of this kernel and checks its actual generated YASE receipts before
launching. It does not connect to hardware. Offline success is not physical
commissioning.

The outer folder is a source template. It is not a machine process path. A
future deployment review must map its contents into the commissioned
`D:/TestMasterData/Process/Python_Automation` layout rather than copying this
outer folder name into TMPython configuration.

Start with [docs/README.md](docs/README.md). The current optical-contract rebase
and remaining intentional differences are recorded in
[docs/EXPERIMENTAL_PARITY_REBASE_REPORT_2026-09-06.md](docs/EXPERIMENTAL_PARITY_REBASE_REPORT_2026-09-06.md).
The September 4 readiness report is preserved as historical evidence of the
superseded schema-11 experiment.
The independent statement-name, parameter, and path review is in
[docs/YASE_CONTRACT_AND_PATH_AUDIT_2026-09-04.md](docs/YASE_CONTRACT_AND_PATH_AUDIT_2026-09-04.md).

The deployable standard/reference images, role setter, offline review launcher,
placeholder map, and Python requirements are retained in this working tree. The
large read-only Vision Lab authority corpus and operational run logs remain
shared development evidence outside this template and outside deployment
packages; they are not machine-runtime inputs.

The single Start Run window also locks the image calibration references for
the whole run: top laser short edge defaults to 500 um and side
lasing-to-air height defaults to 150 um. They are not asked again at each
capture, and changing them does not change ball diameter or placement gaps.

Manual Save also exposes observation-only `simcal_*` choices for collecting
real camera, bare-Tower-head, startup-park, and FOV evidence. The template does
not move to those poses or invent coordinates. See the
[emulator calibration capture guide](docs/EMULATOR_CALIBRATION_CAPTURE_GUIDE.md).
