# Emulator calibration captures

This is a read-only data-collection checklist for
`SUB_cleanroom_manual/SUB_CleanroomManualSavePosition_ReadOnly.xseq`.

Only the Manual Save sequence is read-only; the manual positioning needed
before it is real hardware motion. Use the normal supervised collision/safety
procedure you already use to establish each physical pose. Then run Manual
Save, choose the exact name below, inspect the captured image, and save it. If
the image does not match the definition, cancel, reposition, and run Manual
Save again.

## Shared definitions

- Image left, right, top, and bottom always mean the fixed `CAM_12`
  `Rotation=0` image orientation. They do not mean a positive or negative
  machine axis.
- Image center means the camera-frame center/crosshair.
- The Tower reference point is the center of the bare tool head, with no ball
  held.
- Plate-edge midpoint means the middle of that physical plate edge, not a
  corner.
- Plate-surface focus plane means the same focused top-surface plane in every
  camera and Tower registration capture.
- The other Tower stays at the recorded startup park pose while one Tower is
  being registered.

## Capture names

### Startup reference

| Manual Save name | Physical pose |
| --- | --- |
| `simcal_operator_designated_startup_park_pose` | Using the supervised machine procedure you actually use, establish the pose you want the emulator to treat as its startup/park reference. Without jogging any stage afterward, run Manual Save immediately. This records the operator-designated pose; it does not certify or command it. |

### Camera relative to the plate

Keep both Towers at the startup park pose. Use Zoom 0, focus on the plate top
surface, and put the named landmark at image center.

| Manual Save name | Landmark placed at image center |
| --- | --- |
| `simcal_camera_plate_center` | Physical plate center |
| `simcal_camera_plate_image_left_edge_midpoint` | Midpoint of the plate edge at image left |
| `simcal_camera_plate_image_right_edge_midpoint` | Midpoint of the plate edge at image right |
| `simcal_camera_plate_image_top_edge_midpoint` | Midpoint of the plate edge at image top |
| `simcal_camera_plate_image_bottom_edge_midpoint` | Midpoint of the plate edge at image bottom |

### Tower 1 bare tool head

Keep Tower 2 at the startup park pose. Center the same named plate landmark in
CAM_12 at Zoom 0, then place the center of Tower 1's bare tool head at image
center and in the plate-surface focus plane.

The Tower Y value is a rough height reference established by you; the 2D
camera image cannot independently prove vertical coincidence with the plate.

| Manual Save name | Shared plate landmark |
| --- | --- |
| `simcal_tower1_bare_tool_head_plate_image_left_edge_midpoint` | Image-left edge midpoint |
| `simcal_tower1_bare_tool_head_plate_image_right_edge_midpoint` | Image-right edge midpoint |
| `simcal_tower1_bare_tool_head_plate_image_top_edge_midpoint` | Image-top edge midpoint |
| `simcal_tower1_bare_tool_head_plate_image_bottom_edge_midpoint` | Image-bottom edge midpoint |

### Tower 2 bare tool head

Keep Tower 1 at the startup park pose. Center the same named plate landmark in
CAM_12 at Zoom 0, then place the center of Tower 2's bare tool head at image
center and in the plate-surface focus plane.

The Tower Y value is a rough height reference established by you; the 2D
camera image cannot independently prove vertical coincidence with the plate.

| Manual Save name | Shared plate landmark |
| --- | --- |
| `simcal_tower2_bare_tool_head_plate_image_left_edge_midpoint` | Image-left edge midpoint |
| `simcal_tower2_bare_tool_head_plate_image_right_edge_midpoint` | Image-right edge midpoint |
| `simcal_tower2_bare_tool_head_plate_image_top_edge_midpoint` | Image-top edge midpoint |
| `simcal_tower2_bare_tool_head_plate_image_bottom_edge_midpoint` | Image-bottom edge midpoint |

### Camera field of view

Use the same physical reference ball and the same physical optical plane for
all five captures. At each named Zoom, focus and center the complete circular
outline in CAM_12. The whole outline must be visible. If it is cropped, cancel
that save and report which Zoom was cropped.

| Manual Save name | Intended manual Zoom |
| --- | ---: |
| `simcal_fov_reference_ball_zoom_um_0` | 0 um |
| `simcal_fov_reference_ball_zoom_um_2000` | 2000 um |
| `simcal_fov_reference_ball_zoom_um_4000` | 4000 um |
| `simcal_fov_reference_ball_zoom_um_4500` | 4500 um |
| `simcal_fov_reference_ball_zoom_um_6000` | 6000 um |

The project currently has a nominal ball diameter of 500 um, but that value is
not silently accepted as calibration truth. When returning the captures,
confirm the actual diameter of the reference ball. This is separate from the
editable 500 um top-laser scale used by the vision workflow. Also state whether
the reference ball was on the plate or on another known plane.

## What to return

Return each complete `copy_###_<timestamp>` directory, including both
`metadata.json` and `image.bmp`. Also state:

- the actual reference-ball diameter;
- which physical ball was used for all FOV images;
- where that ball sat relative to the plate surface;
- whether any image was cropped or unclear;
- whether any Tower could not reach a requested edge midpoint.

Collect and return the 19 folders as one set. Do not mix repeats from another
day or a changed machine/fiducial setup into the same set; their timestamps are
recorded, but this first collector does not yet assign a shared set ID.

The metadata already contains before-and-after readbacks for Camera X/Y/Z,
Tower 1 X/Y/Z, Tower 2 X/Y/Z, Zoom, exposure, and all three illumination
outputs. No numeric calibration is applied to the emulator until these real
archives are reviewed together.
