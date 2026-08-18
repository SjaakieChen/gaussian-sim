# V18 provenance

`v13_manual_saved_entry_positions/` contains byte-identical August 4 manual
save metadata. Only their recorded positions and settings are trusted from
V13; edited V13 workflow code is not used as a correctness baseline.

Active position mapping:

- legacy `1.1` -> active `1.1` (Ball 1 calibration)
- legacy `2.1` -> active `2.1` (Ball 1 chip entry)
- legacy `3.1` -> active `5.1` (Ball 2 calibration)
- legacy `4.1` -> active `6.1` (Ball 2 chip entry)

`deployed_statement_prototypes_2026-08-04.xml` is a byte-identical copy of the
deployed process `prototypes.xml` captured in the verified 2026-08-04 working
snapshot. The V18 validator compares every generated YASE statement's name,
library, parameter name, type, and direction against this independent file.

`reviewed_coarse_source_images/2.1.1.bmp` and `6.1.1.bmp` are byte-identical
returned-run raw images for active coarse captures 2.1.1 and 6.1.1 (legacy
4.1.1). They are retained as immutable historical provenance. V18 does not
reconstruct defaults from these V13 images; its 55 active schema-3 ROI defaults
come from explicitly promoted, compatible reviewed run evidence recorded in
`reference_data/vision_role_defaults.json`.

Expected hashes are fixed in `package_manifest.json` and checked by
`tools/validate_migration_v18.py`.
