# Gaussian Sim Repository Guide

This checkout contains the active cleanroom workflow, development vision and
autofocus labs, legacy optical-analysis code, and three retained cleanroom
deployment snapshots. Use the document for the area you are changing instead
of treating historical migration notes as current instructions.

## Active cleanroom

- [Cleanroom workflow overview](cleanroom%20code/README.md) is the operator and
  implementation entry point.
- [Movement and measurement logic](cleanroom%20code/CLEANROOM_MOVEMENT_LOGIC.md)
  owns sequence order, axes, clearances, parking, and final placement formulas.
- [Cyan/yellow detector](cleanroom%20code/VISION_SYSTEM_CURRENT_STATE.md) owns the
  active recognition algorithms, profiles, and limitations.
- [Cleanroom documentation index](cleanroom%20code/docs/README.md) explains the
  active-versus-historical boundary.

## Development and verification

- [Vision Recognition Lab](vision%20recognition%20lab/README.md) documents the
  standalone detector corpus, tuning evidence, and remaining robustness work.
- [Local development](LOCAL_DEVELOPMENT.md) describes the Python environment.
- [Testing](TESTING.md) is the single test-selection and retained-package guide.
- [Machine configuration](MACHINE_CONFIGURATION.md) is mandatory before
  machine-facing YASE, TMPython, or TestMaster work.
- [Common integration mistakes](COMMON_MISTAKES.md) records recurring YASE,
  TMPython, JSON, and image-bridge failures.

## Retained and legacy material

- [Retained migrations](migrations/README.md) documents historical V18/V20 and
  the current V21 deployment package. Active development remains under
  `cleanroom code`.
- [Standard position images](Standard%20position%20images/README.md) and
  [legacy vision geometry](python_vision_geometry/README.md) support the older
  v4 scoring/sequence-memory toolchain; they are not the active cleanroom R/B
  evidence contract.

Repository tests and package validation are offline evidence only. They do not
commission hardware motion, focus, lighting, axis signs, limits, or interlocks.
