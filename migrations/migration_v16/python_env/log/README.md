# Portable cleanroom log layout

This directory is a deliberately tracked skeleton of the machine's
`python_env/log` directory. Runtime JSON, images, TMPython logs, and real run
folders remain ignored by Git.

Keep these relative paths unchanged when this root cleanroom tree is copied
back to the machine:

```text
python_env/log/cleanroom_run_evidence/<run_id>/captures/<capture_id>/revision_###/
python_env/log/manual_saved_position_images/<save_label>/copy_###_<timestamp>/
```

The demo resolves current-contract real run captures first, then current-
contract manual saves, then bundled standard images, and finally explicit
placeholders. Historical evidence without the current root capture contract is
not silently reused.
