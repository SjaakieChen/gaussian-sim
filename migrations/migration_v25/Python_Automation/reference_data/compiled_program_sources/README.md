# Authoritative retained YASE sources

The production loader reads **13 active XSEQ sources** directly from this
directory. Their explicit inventory is `PROGRAM_SOURCES` in
`python_env/xseq_program_source.py`. The parsed statements are ordinary Python
objects in memory; there are no generated JSON program files or a development
compiler step.

The current directory audit found 14 XSEQ files: the 13 registered sources and
the retired `SUB_CleanroomOpticalOptimizationEvaluation_Guarded.xseq`, which is
not registered or executed. A retained file's presence does not make it a
callable entry. `provenance.json` records the earlier source recovery and
hashes; it is historical provenance rather than the active program inventory.

These retained definitions are not the callable universal wrappers. Keep them
in this reference directory when deploying the kernel; do not overlay them
onto its active `SUB_cleanroom_*` wrapper directories. The wrappers dispatch
through the Python host, and its adapter interprets the selected retained
source using the ordinary closed command protocol.

After editing a retained workflow, validate the actual XSEQ sources from the
repository root:

```powershell
.\.venv\Scripts\python.exe "cleanroom kernel\tools\validate_xseq_programs.py" --check
```

This validator writes no program files and does not depend on migration
directories. New Python workflows register their step function and use the
same semantic commands; the plate calibration composes reusable Python
operations without an additional program-definition format.
