# Migration V12 migration-back notes

This folder records errors and lessons found while checking migration V12.
It is investigation evidence, not the deployment source of truth.

- `ERROR_2.3.1_TO_2.4.1_CAMERA_CENTERING.md` documents the major
  camera-centering error between captures 2.3.1 and 2.4.1, its effect on the
  workflow, the implemented top-view-only correction, and the remaining
  guarded hardware verification.
- `working_run_2026-08-04/` is the complete point-in-time rollback snapshot
  prepared after the successful two-ball run and final placement on
  2026-08-04. It includes the saved YASE files, Python/runtime sources,
  supporting data and configuration, both run-evidence archives from the
  day, operational JSON, and the renamed final-position image originally
  saved under manual label `1.0`.
