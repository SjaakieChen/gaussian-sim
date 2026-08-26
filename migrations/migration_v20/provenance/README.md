# V20 immutable provenance

`deployed_statement_prototypes_2026-08-04.xml` is the frozen deployed process
prototype snapshot used to validate generated YASE statement names, libraries,
parameter names, types, and directions.

`v13_manual_saved_entry_positions/` retains four immutable metadata records
whose numeric stage/camera settings are the trusted provenance for the stored
entry and calibration positions. The V13 workflow implementation is not used
as a runtime or correctness dependency.

V20 deliberately excludes historical combined-name reviewed images and does
not map them into R/B operational evidence. Detector geometry is frozen in
`python_env/cleanroom_rb_step_profiles_v1.json`; its authority-run identifiers
and hashes document calibration provenance without making the authority image
corpus a machine runtime dependency.
