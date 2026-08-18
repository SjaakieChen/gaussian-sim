# Migration V18 behavior changes from frozen V17

This file records behavior differences between `migrations/migration_v17/`
and V18. These changes are intentional. It does not claim physical machine
commissioning.

## Preserved core placement contract

- Final targets remain Ball 1 `(339, 0, 0) um` and Ball 2 `(989, 0, 0) um`.
- Final center spacing remains `650 um`; Ball 2 is placed before Ball 1.
- `final_place_deltas`, `rise_and_clear_deltas`, top-line geometry,
  top-ball measurement, side-center Y, and same-capture ball-to-laser formulas
  retain the V17 sign and reference conventions.
- The final inspection pose remains Camera X/Y/Z
  `-37467.75/-44196.75/-97566.75 um`, Zoom `1000 um`.
- Manual positions 1.0 and 5.0 still route through calibration Y `+20000 um`
  and finish at calibration Y `+5000 um`.

## Intended machine-behavior changes

1. Ball 2 chip entry adds `+400 um` on Machine Y. Ball 1 entry is unchanged.
2. Coarse top scale uses the reviewed `500 um` laser short edge instead of a
   radius inferred from the detected ball.
3. Side recentering targets the midpoint between the reviewed ball and laser
   short edge and uses the fixed `150 um` side-edge scale on both camera axes.
4. Ball 2 fine-top recentering uses the midpoint between `ball_2_top_ball` and
   the laser short-edge center. This replaces V17's extra `+40 pixel` Camera-Z
   correction; the established Camera-X/Camera-Z sign formulas are unchanged.
5. Every capture and retake explicitly commands exposure plus all three
   illumination channels and waits `200 ms`. Autofocus readback waits are also
   `200 ms`. Requested/read-back differences are recorded, not converted into
   a new lighting blocker.
6. Fine-top captures 4.1.1-4.1.3 and 8.1.1-8.1.3 allow autofocus.
7. `ball_2_top_ball` is required at 8.1.1 and 8.1.2. The obsolete
   `trench_left_edge_sideview` role is absent from 3.1.2 and 7.1.2.
8. Final placement now binds completed readback-verified transitions, fresh
   final inspection, image hash, full machine pose, and run-scoped evidence.

## Lighting contract

| Capture IDs | Exposure | Coax | Illu 1 | Illu 2 |
| --- | ---: | ---: | ---: | ---: |
| 2.1.1, 2.1.2, 6.1.1, 6.1.2 | 200000 | 0.05 | 0 | 0 |
| 2.2.1, 6.2.1 | 10990 | 0.9 | 0.9 | 0.9 |
| 3.1.1, 3.1.2, 7.1.1, 7.1.2 | 200000 | 0.2 | 0 | 0 |
| 4.1.1, 4.1.2, 8.1.1, 8.1.2 | 100000 | 0.2 | 0 | 0 |
| 4.1.3 | 200000 | 0.2 | 0 | 0 |
| 8.1.3 | 200000 | 0.2 | 0.9 | 0.9 |
| 4.1.4, 8.1.4 | 75005 | 0.9 | 0.9 | 0.9 |

## Vision and run-evidence changes

- V18 contains 55 promoted ROI defaults: 43 edge ROIs and 12 circle ROIs.
  They remain unconfirmed grey starting ROIs and auto-run only as proposals.
- Production automatic recognition uses `skimage_hough_sized` for edges and
  `blur_tolerant_hough` for circles.
- The explicit cleanroom algorithm list contains only those two production
  algorithms plus `large_transition_hough` and `first_edge_rake_spoke`.
- Rectangle/silhouette authoring and the old experimental recognizers are not
  exposed by the current cleanroom lab.
- The lab can explicitly load hash-verified current-contract saved-run images;
  it does not silently crawl historical run folders on startup.
- Load Run, Resume, and standalone Replay are separate. Replay defaults to an
  explicit `CHOOSE` selector and applies recorded settings after confirmation.

## New manual safe-position sequence

`SUB_CleanroomMoveBothBallsToSafePosition_Guarded.xseq` performs six relative
moves in this exact order, with a readback check after each move:

1. `Align_Y1 +20000 um`
2. `Align_Y2 +20000 um`
3. `Align_X1 -20000 um`
4. `Align_Z1 +20000 um`
5. `Align_X2 +20000 um`
6. `Align_Z2 -20000 um`

It is a manually invoked utility and is not inserted into the main placement
workflow.
