# Migration V13 migration-back notes

This folder is evidence, not the deployment source of truth. Unlike V12's
`working_run_.../` snapshot, it is **not** a complete point-in-time rollback
of the deployed process root -- it only captures the manual saved position
archive, taken via `SUB_CleanroomManualSavePosition_ReadOnly.xseq` /
`cleanroom_manual_save.py`, at the time V13 was deployed to the machine
process root.

`manual_saved_position_images/` is copied verbatim from the machine's
`python_env/log/manual_saved_position_images/` archive root (the
`archive_root` used by `save_position_image_archive`). Each
`<label>/copy_NNN_<timestamp>/` folder holds the `image.bmp` grabbed at that
save plus a `metadata.json` recording the read-only pose (camera, tower_1,
tower_2, zoom), analog readbacks (illumination, exposure), operator
selection, and `saved_image_sha256`/`source_image_sha256`.

Labels captured as of 2026-08-04T15:44Z:

| Label | Position | Copies | Saved at (UTC) |
|---|---|---|---|
| `1.0` | pickup_b1_side_view | 1 | 14:33:12 |
| `1.1` | pickup_b1_lowered_vacuum | 1 | 14:32:38 |
| `2.1.1` | dual_view_focus | 1 | 15:44:11 |
| `2.4.1` | top_close_zoom_focus_plank | 1 | 15:27:46 |
| `3.0` | pickup_ball_2 | 1 | 14:35:27 |
| `3.1` | pickup_ball_2_vac | 1 | 14:36:47 |
| `4.1.1` | dual_view_focus_ball | 1 | 14:51:58 |
| `4.4.1` | top_close_focus_plank_zoom | 1 | 15:34:49 |
| `4.5.1` | top_close_focus_ball_zoom | 3 | 15:25:03, 15:25:30, 15:35:58 |
| `5.0` | final_position | 2 | 15:03:22, 15:05:14 |

`operational_json/` holds the three root-level manual-save records at the
time of this snapshot: `cleanroom_manual_save_position_input.json`,
`cleanroom_manual_save_position_result.json`, and
`cleanroom_manual_save_position_result_from_yase.json` (the last written by
YASE after the TMPython call returns).

`SHA256SUMS.csv` lists the SHA-256 and byte size of every file under this
folder. Every archived `image.bmp` hash was independently recomputed and
verified to match the `saved_image_sha256` recorded in its sibling
`metadata.json` -- no mismatches found.

This snapshot does not include a `deployed_snapshot/` of the process root,
run-evidence archives, or a renamed final-position image, because -- unlike
V12's `working_run_2026-08-04/` -- it was not taken as part of a validated
complete two-ball run. It only documents the manual-save archive.
