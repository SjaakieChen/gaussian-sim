# Vision sequence-memory compatibility

This small package is retained because the standalone
`vision recognition lab` still imports its sequence-memory API when the
operator uses **Save v5**. It was moved out of the retired
`migrations/migration_v5` snapshot so removing old migration bundles does not
silently break that lab action.

It is development-side, read-only geometry and persistence code. It does not
move hardware and is not part of the copy-ready cleanroom runtime.
