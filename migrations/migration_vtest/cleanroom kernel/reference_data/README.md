# Experimental standard-cleanroom reference data

This directory is self-contained input and offline evidence for the parallel
`template yase cleanroom` experiment. It does not generate or modify the
operational cleanroom package.

- `cleanroom_optical_optimizer_contract_v12.schema.json` and
  `cleanroom_optical_optimization_evaluation_contract_v4.schema.json` are
  exact copies of the only current active optical contracts. Older numbered
  active schemas are retained only to interpret historical evidence; the
  current entry points reject them.
- `historical_optimizer_frames/20260831T142910_d32d6f12/` contains the two
  exact BMPs and ROI metadata used to verify the score-v3 saturation guard on
  old bright evidence.
- `historical_replay_runs/20260827T140900_laser_working/` is a self-contained
  saved-run fixture used for replay parity.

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
Changing the process geometry, camera resolution, zoom, or target appearance
requires a newly reviewed calibration profile rather than silent reuse of this
input.
