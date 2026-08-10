# Trusted V13 manual-position provenance

Only the four metadata files in `v13_manual_saved_entry_positions/` are trusted
from migration V13. They are byte-identical copies of the August 4 manual-save
records used for stored poses 1.1, 2.1, 3.1, and 4.1. V13's edited workflow
code is not used as a correctness baseline.

The expected source paths and SHA-256 hashes are recorded in
`package_manifest.json`. `tools/validate_migration_v14.py` verifies each hash
and compares the active tower, camera, Zoom, exposure, and illumination values
in `python_env/cleanroom_data.json` against the bundled metadata.
