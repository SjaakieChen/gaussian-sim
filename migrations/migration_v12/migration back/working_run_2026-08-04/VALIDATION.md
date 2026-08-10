# Snapshot validation

Validation was performed after the snapshot was assembled on 2026-08-04.

## Source-copy integrity

Every copied file in these source mirrors matched its live source by SHA-256:

- 11 cleanroom YASE `.xseq` entry points
- 33 Python source/data/helper files under `python_env`
- 4 root workflow tools
- 12 standard capture images
- 18 reference images/data files
- 2 PanelSettings files
- 53 process-root configuration and YASE files
- 50 accepted-capture run-evidence files across both runs from 2026-08-04
- 39 operational cleanroom JSON files
- 2 original manual-save `1.0` archive files
- `SUB_SYS_AxisWaitFinishList.xseq` and the live `TMPython.ini`

The renamed final-position image has the same SHA-256 as the original manual
save:

`1598c127c8c48ca144c45f363e168acfff7636e25818ceb57a83288f1387bda8`

## Syntax and workflow contracts

- 36 archived Python files parsed successfully without generating bytecode.
- 67 archived JSON files parsed successfully.
- 13 archived XSEQ files parsed successfully, including the 11 cleanroom
  entries, `MAIN_PROCESS.xseq`, and the system wait dependency.
- V12 data synchronization and external-source dependency checks passed.
- All archived TMPython module/class contracts passed.
- Every Ball 1 and Ball 2 Retake loop passed the fresh before/after coordinate,
  image-grab, and no-motion contract checks.
- Isolated Python imports, image detection, top-view camera prediction, and the
  functional Retake/Submit coordinate-persistence regression passed using the
  copied snapshot.
- The copied role-setter and review-UI demo command-line entry points ran
  successfully.

The live YASE files are preserved byte-for-byte as they were saved by YASE,
including YASE-added metadata. They are intentionally not replaced by freshly
regenerated formatting in this rollback snapshot.
