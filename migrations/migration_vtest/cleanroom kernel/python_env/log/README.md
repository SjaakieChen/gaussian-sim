# Experimental runtime log

`standard_cleanroom_state.sqlite3` is created here on first use and is the
canonical experimental runtime state. Existing-style JSON and image evidence
under this directory are compatibility projections or artifacts derived from
committed state.

Runtime files are intentionally ignored. Tests use isolated temporary log
roots; nothing in this directory is deployed to the operational cleanroom.
The tracked `manual_saved_position_images/layout_placeholder.json` is only a
schema/layout manifest; it contains no captured evidence.
