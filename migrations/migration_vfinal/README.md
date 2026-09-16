# Migration vfinal

16 September 2026. Code-only snapshot of the current external
`Imec/cleanroom-python-automation` working folder, copied into this repository's
`cleanroom kernel` working folder.

`Python_Automation/` contains 153 source files: the 15 registered cleanroom
YASE wrappers, their Python runtime, required JSON configuration and source
helper scripts. The external folder's uncommitted Ball 1 laser-overhead change
is included. `source_manifest.json` records the baseline commit and exact
per-file source bytes; the baseline commit alone does not identify this payload.

No evidence, images, logs, saved runs, databases, virtual environments,
historical program JSON, backups or process-wide machine settings are included.
Existing repository development tools and existing reference/state directories
are retained in the working folder. Reference-image browsing and helper scripts
that use external reference material require that material to exist separately.

## Validate

With Python 3.10 or newer, run `python -I -B validate_package.py` from this
folder. Add `--runtime` to import all 15 registered handlers using that
interpreter's installed dependencies. The optional `--source PATH` and
`--working PATH` arguments verify the source and deployed copies byte for byte.
`file_manifest_sha256.json` seals every package file except itself.

## Copy layout

The working repository destination is `cleanroom kernel`. On the established
TestMaster installation, the corresponding process destination is
`D:\TestMasterData\Process\Python_Automation`; copy the contents of the supplied
`Python_Automation` folder into that process while no invocation is active.
Keep the installed virtual environment, `python_env\log`, reference material,
and machine-owned configuration. Replace `python_env\cleanroom`,
`SUB_cleanroom_manual` and `SUB_cleanroom_vision_workflow` as matching units,
preserving a recoverable copy of the previous code.

The interpreter remains `Python_310_PYTHON_AUTOMATION_INTERPRETER`, with working
directory `D:\TestMasterData\Process\Python_Automation\python_env`. This release
does not change global TMPython/YASE configuration. This task deploys files to
the local repository only; it does not run or commission physical hardware.

Source helper scripts are retained as supplied; some are historical utilities
and are not production entry points. The 15 registered Python handlers and
their matching wrappers define the active runtime.

## Validation and source changes

Source, working-copy and package SHA-256 hashes match. Python/JSON/XML syntax,
all 15 handler imports, and the existing YASE contract audit passed. The audit
exercised 159 serialized command/receipt round trips with in-memory I/O. The
source's Compass double-saturation and 100-turn abort validators also passed.
The captured prototype file used by that local audit is not copied into this
package.

The supplied source adds the run's laser overhead to Ball 1's coarse target,
recommends adaptive paired compass, rebases a Compass probe after two saturated
captures at the same readback, and adds an optimizer abort checkpoint at 100
completed measurement turns. It also updates the role-setter directions and
abort-window wording. These changes are copied without modification.

A focused run of the existing diameter/geometry, focal-length, strategy,
robust-optimizer and native standalone/Combined tests finished with **143
passed and 7 failed**. Six failures still expect Ball 1's former coarse target
without the 50 um default laser overhead; one still expects robust neighborhood
to be recommended. The supplied source and existing tests are retained as-is.
The full repository suite and physical hardware were not run.
