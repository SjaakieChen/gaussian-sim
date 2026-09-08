# V24 validation

Validated on 2026-09-08 using repository Python 3.10.4. No hardware was accessed.

- **266 kernel tests passed** in an isolated tree, including the current Optical
  Alignment optimizer, orderly-abort restoration, and rejected evaluation entry.
- **4 package tests passed**, including changed/missing/extra-file seal failures.
- The retained Optical Alignment cancellation/error test passed with the current
  kernel fixture settings. Its old import path and stale exposure fixture were
  corrected; production optimizer settings and behavior were unchanged.
- All **14 production wrappers** have one normalized kernel body. The independent
  prototype audit checked **28 statement contracts**, **18 axes**, **19 kernel
  numeric presets**, zero external numeric reads, and **159 serialized round trips**.
- All **14 compiled programs**, the wrappers, and the standalone axis diagnostic
  regenerated exactly. Development inputs were supplied from the matching
  checkout into temporary validation storage, not shipped in the machine payload.
- **100 files are SHA-256 sealed**, plus the seal file itself. Of these, **89**
  are exact working-source copies. The inventory parses **28 Python files**,
  **27 JSON files**, and **15 XSEQs** (14 production plus one diagnostic).
- Packaged runtime modules import with the offline virtual machine, analysis
  helpers and unused hill-climb module absent. Application imports and `pip check`
  passed in the repository environment.
- [Optical Alignment identity](provenance/optical_alignment_preserved.json)
  records unchanged SHA-256 values for its runtime, strategies, compiled program,
  retained compiler source and generated YASE across evaluation removal.

The emulator remains local and is excluded from this package. Its earlier local
checks passed 108 Python tests (one skipped) and 6 JavaScript scene tests; these
are additional offline evidence, not deployed software or machine validation.

The first validation attempt reached the former evaluation replay and exceeded
the repository's 120-second per-test timeout. That feature was subsequently
removed at the operator's request. The final 14-entry suite passed, with a
bounded 600-second integration-test timeout and 900-second subprocess limit.

The final machine-only run is recorded in the working checkout at
`.pytest/v24_machine_only_validation_20260908.txt`. To reproduce it:

```powershell
.\.venv\Scripts\python.exe -B migrations/migration_v24/tools/validate_migration_v24.py --full --source-root .
```

Only the `cleanroom kernel` deployment contents belong in the machine process.
The new axes and installed TMPython/camera/log behavior still require machine
checkout. This packaging work does not advance physical commissioning.
