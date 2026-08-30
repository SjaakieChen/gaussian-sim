# Universal YASE + Offsite Virtual Machine

This folder demonstrates the intended scalable boundary: one fixed XSEQ owns
machine primitives, while complete workflows are normal Python programs that
run unchanged against TestMaster/YASE or a pure-Python virtual machine.

It is isolated from the active `cleanroom code` tree and migrations. Nothing in
this folder is machine commissioned.

## Contents

- `SUB_UniversalPythonHost.xseq` — generated fixed primitive dispatcher.
- `universal_yase/` — versioned protocol, replay host, VM, synthetic camera,
  generic review UI, and dashboard renderer.
- `universal_yase_host.py` — bare-name TMPython import shim.
- `programs/combined_cleanroom.py` — current new-name R/B Combined workflow,
  including final placement and the one Ball 1 `Align_Z1 +500 um` park.
- `programs/example_minimal.py` — the small author-facing API example.
- `profiles/current_cleanroom_evidence_profile.json` — simulator statistics
  extracted from three recorded runs, with source hashes and explicit unknowns.
- `job_templates/` — selects Python without editing XSEQ.
- `run_simulation.py` — headless full-run driver.
- `run_ui.py` — step/run/pause UI with camera, stages, settings, memory, and
  journal views.
- `API_DESIGN.md` — protocol rationale, determinism rules, recovery semantics,
  and extension policy.
- `protocol_v1.schema.json` and `capabilities/` — the versioned wire contract
  and backend capability declaration.

## Run the Combined workflow offsite

From the repository root:

```powershell
.\.venv\Scripts\python.exe universal_yase_vm\run_simulation.py --reset
.\.venv\Scripts\python.exe universal_yase_vm\run_ui.py
```

The completed demonstration is under
`universal_yase_vm/output/sessions/combined_cleanroom_demo/`, including:

- `vm_dashboard.png`;
- `combined_workflow_contact_sheet.png`;
- all synthetic BMP captures;
- `workflow_state.json` (program journal and memory);
- `machine_state.json` (stages, analog outputs, simulated clock, profile); and
- `events.json` (all primitive executions).

Autofocus samples reuse `_autofocus_sample.bmp`, matching the machine's
working-image pattern. Per-capture pre-focus and accepted images are retained;
the 3-point scan is fully recorded in the journal without multiplying files.

## What the Combined example preserves

- new R/B capture IDs only, with R before B;
- R owns view setup; B introduces no Camera X/Z, Zoom, or tower setup move;
- visible pre-focus cyan/yellow, Camera-Y autofocus, then fresh accepted
  cyan/yellow;
- the two 100 um laser viewing clearances used by the active formulas;
- exactly one Ball 1 relative `Align_Z1 +500 um` park and no Ball 2 park;
- final placement order Ball 2 then Ball 1;
- current final targets and final inspection pose/settings.

The simulator profile is not a machine model in the metrology sense. Its move
errors and stationary grab deltas are seeded from available evidence, while
autofocus scoring and images are deliberately synthetic. Missing physical
limits, collision geometry, backlash, timing, and autofocus distributions are
listed rather than invented.

## Run the simple mock sequence

The smallest visual example is `programs/simple_mock_sequence.py`. It reads
the initial camera state, changes exposure, moves Camera X, acquires an
unfocused rectangle, moves Camera Y to the configured mock focus position,
acquires the focused rectangle, and restores the initial state. The Python
module contains no VM imports; the numerical demonstration values are in
`job_templates/simple_mock_sequence.json`.

Run it to completion and generate its dashboard/contact sheet:

```powershell
.\.venv\Scripts\python.exe universal_yase_vm\run_simulation.py `
  --template universal_yase_vm\job_templates\simple_mock_sequence.json `
  --session-id simple_mock_demo --reset
```

Or start with an empty session and watch/step through it in the UI:

```powershell
.\.venv\Scripts\python.exe universal_yase_vm\run_ui.py `
  --template universal_yase_vm\job_templates\simple_mock_sequence.json `
  --session-id simple_mock_demo --reset
```

Use **Step one primitive** to see one universal command at a time, or
**Run / resume** to finish automatically.
