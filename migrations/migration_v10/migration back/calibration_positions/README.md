Improved tower calibration coordinates for the 1.1->2.1 and 3.1->4.1 entry
moves, replacing the old rough/un-measured values previously in
`standard_positions_v10/standard_positions.json`.

Source of the accurate numbers: real machine-measured positions recorded in
`Migration/migration_v9/migration back/v9_saved_position_images/` (the
`1.1`, `2.1.1`, `3.1`, `4.1.1` copies) - the same source
`saved_position_references.json` already derives its entry-move deltas from.

## What changed in `standard_positions.json`

| Position | Axis | Old (rough estimate) | New (measured) |
| --- | --- | --- | --- |
| 1.1 tower_1 | x, y, z | -26223, 11710, 49998 | -26622.934515, 11510.003081, 49498.059037 |
| 2.1 tower_1 | x, y, z | 5331, 13290, 12998 | 5031.218077, 12589.984344, 12398.191008 |
| 3.1 tower_2 | x, y, z | 35740, 11099, -32200 | 35499.979257, 11000.004967, -34300.015785 |
| 4.1 tower_2 | x, y, z | 940, 13000, -13140 | 700.021298, 12499.981967, -14999.997627 |

Only these tower axes changed - camera-axis values and positions 1.0/3.0 were
left alone (no measured data existed for 1.0/3.0 in the migration-back
snapshot, and the request was specifically scoped to the 1.1->2 / 3.1->4
entry step).

## Files in this folder

- `standard_positions.json` - full standard-position file as corrected, for
  reference/diffing against whatever it becomes later.
- `saved_position_references.json` - the computed 1.1->2.1.1 and 3.1->4.1.1
  tower deltas that `next_saved_entry_reference_move()` actually reads at
  runtime. Already matched the accurate numbers above before this session
  touched anything - it's included here so both pieces (the standard-position
  baseline and the delta actually driving the entry move) are visible
  side by side.
