"""Regressions for defects observed in the September 7 TMPython callbacks."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys

PYTHON_ROOT = Path(__file__).resolve().parents[1] / "python_env"
if str(PYTHON_ROOT) not in sys.path:
    sys.path.insert(0, str(PYTHON_ROOT))

from standard_cleanroom_store import StandardCleanroomStore


def test_store_survives_callbacks_on_other_worker_threads(tmp_path: Path) -> None:
    """One store object must support TMPython's changing callback threads."""
    store = StandardCleanroomStore(tmp_path / "worker-callbacks.sqlite3")
    original, created = store.create_or_get_session(
        entry_id="safe_position", session_id="callback-main", entry_input={}
    )
    assert created

    def callback(index: int) -> str:
        assert store.get_session(original.session_id).session_id == original.session_id
        session, created_here = store.create_or_get_session(
            entry_id="safe_position",
            session_id=f"callback-worker-{index}",
            entry_input={"callback": index},
        )
        assert created_here
        assert store.verify_event_chain(session.session_id)
        return session.session_id

    with ThreadPoolExecutor(max_workers=2) as executor:
        sessions = list(executor.map(callback, range(6)))

    for session_id in sessions:
        assert store.get_session(session_id).session_id == session_id
        assert store.verify_event_chain(session_id)

