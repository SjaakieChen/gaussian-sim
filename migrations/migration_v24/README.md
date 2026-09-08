# Migration V24

V24 freezes the current working **cleanroom kernel** as one deployment, with
its 14 shared-kernel YASE entries, compiled programs, Python runtime, reference
images, and separate axis diagnostic. The emulator stays in the working
repository and is not part of this machine migration.

Read [MACHINE_SETUP.md](MACHINE_SETUP.md) for installation and fresh SQL state,
[V24_CHANGES.md](V24_CHANGES.md) for scope and remaining uncertainties, and
[VALIDATION_RESULTS.md](VALIDATION_RESULTS.md) for recorded offline checks.

Copy the contents of `cleanroom kernel` to the existing process layout at
`D:\TestMasterData\Process\Python_Automation`. `programs` must remain beside
`python_env`. The outer package and kernel folder names are not machine paths.
Replace both callable XSEQ directories exactly so old entries cannot survive.

The deployment folder contains only files intended for the machine. Emulator
code, tests, compiler inputs, historical regression fixtures, development tools,
runtime databases, live logs and virtual environments are excluded. Package-root
instructions, provenance and integrity tools support installation; copy only
the `cleanroom kernel` contents into the machine process.

From the repository root:

```powershell
.\.venv\Scripts\python.exe -B migrations/migration_v24/tools/validate_migration_v24.py --full --source-root .
```

For a standalone copy, omit both `--full` and `--source-root`. Default validation
checks the entire SHA-256 seal, machine inventory, syntax and source snapshot.
Full offline validation requires `--source-root` pointing to the matching working
checkout. The validator verifies the hashes of the development inputs recorded
in `source_manifest.json`, brings them into a temporary `.pytest/tmp` tree,
regenerates all YASE and compiled programs, and runs the kernel tests there.
Those development inputs are never added to the migration or machine payload.
Runtime dependencies are in `cleanroom kernel/python_env/requirements.txt`;
offline kernel tests additionally require pytest and Pillow.

The seal records exact bytes, including uncommitted source changes. These
checks are offline validation; the new axes and installed TMPython behavior
still require machine checkout.
