# Vision Lab authority runs

This is the active, read-only reference corpus shared by Cleanroom Vision Lab
and `cleanroom code/tools/cleanroom_role_setter.py`. It is reference data, not
operational run memory and not migration payload.

The three exact run IDs and chip labels are recorded in `CHIPS.json`. Each
`chip_N/` folder contains the preserved run evidence and the later manual
grating image for that chip. Run folder names retain their `chip_N_` prefix;
the immutable `run_id` inside every manifest and review record is unchanged.

The role setter may use these raw images as an operator-editable ROI authoring
source. It validates run/capture/revision identity and the saved raw-image
SHA-256 before opening a capture. Because this historical authority corpus is
not evidence of the current acquisition contract, its provenance is recorded
as `vision_lab_authority`; using it never confirms a role, changes a run, or
authorizes machine motion.

The large image/run folders are intentionally local and ignored by Git. This
README and `CHIPS.json` are tracked metadata; the tracked `SHA256SUMS.csv`
inventories and protects all 238 ignored corpus files when they are present.
