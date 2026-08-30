# Cleanroom reference data

This directory contains immutable or explicitly promoted inputs needed to
generate the active cleanroom package.

- `vision_role_defaults.json` contains only reviewed defaults using the active
  R/B capture-name contract. Historical combined-name defaults are not mapped.
- `cleanroom_rb_step_profiles_calibration_v3.json` is the frozen, chip-neutral
  detector calibration source used to publish
  `python_env/cleanroom_rb_step_profiles_v1.json`. The side-context entries for
  `2.1.2R`, `3.1.1R`, `6.1.2R`, and `7.1.1R` contain only relational
  trench/surface, slope, interruption, and laser-offset calibration. They do
  not contain absolute image coordinates or crops. At coarse `2.1.2R` and
  `6.1.2R`, the thin U-shaped trench trace inside the white field identifies
  the chip horizon; that horizon is associated with the chip's lower dark edge,
  while cyan covers only the trench-bearing chip trace plus the supported laser.
  The saturated floor/background between the chip and mirror is deliberately
  excluded from cyan.
  A long mirror edge alone is not a semantic chip horizon. Older frames where
  the U horizon is outside the image retain a reduced-confidence edge-pair
  fallback. At intermediate `3.1.1R` and `7.1.1R`, the dedicated cyan-first
  method independently proposes bright lower bands, then requires a long
  chip/trench horizon above each band at an authority-derived height ratio.
  Cyan is constructed from that image-supported horizon, the connected bright
  structure below it, and the independently segmented lower band. Only then can
  yellow select the lower laser rectangle, and it needs at least `0.70` cyan
  support. The large saturated region above the black field and isolated bright
  distractors are excluded. Runtime selection uses no absolute coordinates,
  quadrants, or chip identity.
- The retained review
  `20260827T140900_laser_working:3.1.1R` is preserved for audit but is known to
  identify the wrong structure. It is explicitly excluded from intermediate
  profile provenance, calibration truth, and acceptance geometry. The current
  profiles use the three authority chips only.
- `newhead/` contains read-only reference images. Only same-name images that
  satisfy the active capture contract may become operational standard images.

Changing the process geometry, camera resolution, zoom, or target appearance
requires a newly reviewed calibration profile rather than silent reuse of this
file.
