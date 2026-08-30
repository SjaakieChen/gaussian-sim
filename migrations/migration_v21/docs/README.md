# Cleanroom Documentation Map

The active cleanroom documentation is intentionally separated by ownership:

- [Workflow overview](../README.md): operator entry points, R/B names, review
  lifecycle, evidence contract, and validation commands.
- [Movement and measurement logic](../CLEANROOM_MOVEMENT_LOGIC.md): sequence
  order, motion ownership, clearances, Ball 1 park, coordinate formulas, final
  placement, and the separate optical-alignment sequence.
- [Cyan/yellow vision](../VISION_SYSTEM_CURRENT_STATE.md): segmentation,
  rectangle/circle fitting, profiles, autofocus ROI use, and detector
  limitations.
- [Lighting regime](../python_env/CLEANROOM_LIGHTING_REGIME.md): requested
  capture presets, settle time, and actual-readback policy.

These documents should remain separate. Combining them would blur the boundary
between image interpretation and machine movement, while copying their details
into multiple files would create competing sources of truth.

## Historical audits

The [audits](audits/) directory contains dated comparisons and completed review
records. They explain how a state was reached but do not override the active
documents above.

- [Move-back to current differential audit, 2026-08-26](audits/MOVE_BACK_TO_CURRENT_DIFFERENTIAL_AUDIT_2026-08-26.md)
- [V20 move-back complaint interpretation and implementation record,
  2026-08-27 to 2026-08-28](audits/MIGRATION_V20_MOVE_BACK_COMPLAINT_INTERPRETATION_AND_FIX_PLAN_2026-08-27.md):
  preserves the complaint before-state and records the completed cyan-first
  intermediate-side implementation and offline acceptance evidence.

The `migration back/` tree and retained migration packages are point-in-time
archives. Their embedded READMEs describe those snapshots only. The unused
unreferenced `tools/prepare_move_back_snapshot.py` is a legacy V18-era packaging
helper, not the procedure for producing or updating a sealed migration package,
including V21.
