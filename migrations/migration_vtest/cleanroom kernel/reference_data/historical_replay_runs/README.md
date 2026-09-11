# Historical saved-run replay fixture

`20260827T140900_laser_working` is an exact, read-only fixture copied from the
retained operational run with the same ID. It exists only to exercise the
experimental saved-run replay offline without making the parallel folder
depend on files beneath `cleanroom code`.

The fixture contains 28 files. Its deterministic tree digest is
`76368d86f499b91cd1f67ba06d14cde713d306245d94bbf0d9aff141c87f45b2`, computed
by sorting POSIX-style relative paths and hashing each line as
`<relative-path>\t<file-sha256>\n` with SHA-256.

This is validation evidence, not a machine input default and not permission to
replay or move hardware.
