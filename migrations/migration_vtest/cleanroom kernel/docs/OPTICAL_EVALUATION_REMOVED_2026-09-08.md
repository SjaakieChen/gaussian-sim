# Optical Optimization Evaluation removed

The operator requested removal of the separate evaluation YASE because it has
not worked in machine use. This is `SUB_CleanroomOpticalOptimizationEvaluation_Guarded`,
the fixed common/differential profiling procedure, not Optical Alignment.

Removed from the working kernel: its callable XSEQ, runtime Python module,
compiled program, registry/compiler/generator entries, current compiler input,
evaluation schema files, evaluation-only tests, and emulator menu description.
The former evaluation replay test is retired with the feature. Dated audit
records and the September 7 historical compiler-source snapshot remain history.

**Optical Alignment stays active.** Its runtime Python, optimizer strategies,
compiled program, retained source XSEQ and generated callable XSEQ are checked
against the pre-removal V24 snapshot for exact identity. Its cancellation and
failure tests remain; only their evaluation-specific portion was removed.

At that removal there were 14 production entries (4 workflow and 10 manual), plus the
separate read-only-by-default axis diagnostic. V24 packages this inventory.
The package validator rejects the retired evaluation files and tests assert
that the old entry cannot dispatch through the current registry.

The later September 9 saved-run Replay retirement reduces the current inventory
to 13 production entries. See [the general program interface](GENERAL_PROGRAM_INTERFACE_2026-09-09.md).
