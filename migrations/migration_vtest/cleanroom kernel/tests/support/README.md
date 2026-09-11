# Kernel test support

`standard_cleanroom_virtual_machine.py` is a deterministic protocol test double.
Kernel `tests/conftest.py` exposes it only when running this test suite. It is
deliberately absent from deployed `python_env` and is not another machine emulator.

Its source was recovered from commit `8928c2f`, at the historical path
`migrations/migration_v23/template yase cleanroom/python_env/standard_cleanroom_virtual_machine.py`.
The recovered bytes had SHA-256
`e83ec2985d02e44e0839d053848a3814d65e2ce616edfc3d87c47fcb1dd8a11a`.

The test copy now reads the current canonical axes, capture profiles and velocity
presets. Failure injection obeys the already-existing receipt tests: before-effect
failures change no state, after-effect failures apply the operation, and an
indeterminate outcome requires the test to explicitly choose whether the effect
happened. Identity and fault options are validated before effects occur.

The helper proves host persistence, receipt recovery and command/result shapes.
It does not model camera geometry, physics, dynamics, calibration, collision
safety or TestMaster itself. Real generated-XSEQ round trips are independently
checked by `tools/offline_kernel_conformance.py`; the interactive emulator remains
the separate emulator project.
