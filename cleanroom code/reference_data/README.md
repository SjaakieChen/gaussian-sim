# Cleanroom reference data

This directory contains immutable or explicitly promoted inputs needed to
generate the active cleanroom package.

- `vision_role_defaults.json` contains only reviewed defaults using the active
  R/B capture-name contract. Historical combined-name defaults are not mapped.
- `cleanroom_rb_step_profiles_calibration_v3.json` is the frozen, chip-neutral
  detector calibration source used to publish
  `python_env/cleanroom_rb_step_profiles_v1.json`.
- `newhead/` contains read-only reference images. Only same-name images that
  satisfy the active capture contract may become operational standard images.

Changing the process geometry, camera resolution, zoom, or target appearance
requires a newly reviewed calibration profile rather than silent reuse of this
file.
