# Migration V26 — current cleanroom kernel

15 September 2026. This folder contains the current working kernel, including
the integer focal-length calculation, optimizer UI and robust algorithms,
saved-position motion changes, autofocus controls and storage fixes.

## What changed

- Ball diameter and refractive index determine the distance from the ball surface:
  `round_half_up(n * D / (4 * (n - 1)) - D / 2)` in micrometres. The default
  `D = 500`, `n = 1.760` produces **39 um**, displayed read-only, saved and used
  in placement. Existing schema-2/3 snapshots retain their values and hashes.
- Saved full-start restoration supports its existing ten axes. Best-position
  starts and **Move to best position only** restore tower axes in order
  **X1, Z1, X2, Z2, Y1, Y2**, using the saved machine positions. This allows
  an X displacement when starting elsewhere. Best startup retains current
  camera and Zoom positions. Ordinary search remains Z1/Y1/Z2/Y2.
- Setup uses **last run** wording and explains unavailable saved choices.
  History and three-second scan popups fit their windows and support pan/zoom.
- Two slower robust optimizers examine full four-axis neighborhoods, repeat
  candidate comparisons and require two failed scans before refining. Wide
  mode adds coarse recovery. The final review fixed noisy weak candidates
  displacing credible improvements from their shortlist.
- Focal length is integer; optimizer movements retain fractional values,
  including 0.25 um. Requested/actual movement differences remain diagnostic.
  These changes add no motion guard, clearance move, pause or confirmation.
- Storage retention, Combined parameter forwarding, current exposure startup,
  and autofocus skip/current-position controls are included as a matching unit.
- Cancelling or finishing an older session no longer republishes its unchanged
  shared run/calibration document over a newer session. A deliberate conflicting
  update uses the existing saved-memory error path instead of silently replacing
  newer data.

## Folder contents

`Python_Automation/` is the process payload: **15 registered Python programs
and 15 corresponding YASE wrappers**, all shared runtime modules and UI
subprocess runners, configuration and the small reference-picture collection.
The pictures preserve reference browsing in the Vision Lab.

`validation/` contains an offline YASE contract checker and captured statement
prototypes. `docs/` contains source documentation snapshots; references in these
snapshots describe the repository layout and historical evidence. This README
describes the V26 copy layout.

There is one process payload and no ZIP. Virtual environments, runtime logs,
databases, saved calibrations/runs, image captures, emulator engine and large
historical datasets are excluded. Existing machine state stays on the machine.

## Verify the package

From this folder, using Python 3.10 or newer:

```powershell
python -I -B validate_package.py
```

This verifies the complete file inventory, sizes, SHA-256 hashes, source
provenance, Python/JSON/XML syntax and matching registered entries/wrappers.
With the runtime dependencies installed, also run:

```powershell
python -I -B validate_package.py --runtime
```

That additionally imports the copied programs and exercises the serialized
YASE dispatch/receipt path against in-memory I/O. It does not contact hardware.
The `-I` option isolates this check from working-directory and `PYTHONPATH`
imports, so it tests the package with the chosen interpreter's dependencies.
See [validation results](VALIDATION_RESULTS.md) for the release checks.

## Install on the existing TestMaster process

1. Finish or stop any active invocation before replacing its code. Retain a
   recoverable copy of the existing process and its state.
2. The destination is `D:\TestMasterData\Process\Python_Automation`.
   Transfer the contents of the supplied `Python_Automation` folder there.
   Preserve the existing `.venv` and `python_env\log` directories; these are
   not supplied by V26. Preserve other machine-owned configuration and data.
3. Replace both callable `SUB_cleanroom_manual` and
   `SUB_cleanroom_vision_workflow` directories exactly. Replace the managed
   `python_env\cleanroom` package as a unit and copy all supplied root Python
   files/configuration together. Remove retired managed Python modules from
   the backed-up older installation rather than retaining an overlaid mix.
   Keep the supplied `reference_data` paths in the same process layout.
4. Use the existing verified interpreter
   `Python_310_PYTHON_AUTOMATION_INTERPRETER` and working directory
   `D:\TestMasterData\Process\Python_Automation\python_env`.
   V26 changes no TMPython interpreter name or global statement registration.
5. Verify dependencies in that interpreter and run the package runtime check.
   `python_env\requirements.txt` lists the scientific Python dependencies;
   vendor TMPython and working Tk/Tcl remain installation prerequisites.
   The existing TMPython stdout patch can be inspected with
   `python_env\patch_tmpython_stdout.py --check` using that interpreter.

The machine must retain its JSON statement registration, system axis-wait
subsequence, stage/velocity/I/O mappings, CAM_12 configuration and camera data
directory. The fixed transfer BMP remains under
`D:\TestMasterData\data\Python_Automation`; it is not a package input.
See [machine configuration snapshot](docs/MACHINE_CONFIGURATION.md).

## Provenance and limits

`source_manifest.json` identifies every copied source file and its exact bytes.
The source is the **current working tree**, including uncommitted implementation
changes. Its baseline Git commit is recorded as context, not as an assertion
that those changes were committed there. `file_manifest_sha256.json` seals
every package file except the manifest itself; `.gitattributes` preserves bytes
when this folder is committed to Git.

This package passed offline checks. It has not been deployed or run on the
physical machine. The reported missing-motion issue on the colleague's
installation remains unconfirmed until that installed version and its run
evidence are identified. Offline tests do not establish physical clearance,
motion accuracy or cleanroom optimizer performance.
