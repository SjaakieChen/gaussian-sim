"""Production Python workflow recovery uses host receipts and durable files.

Only operator responses and corner proposals are substituted in these focused
control-flow tests. Pixel correspondence has its own image-based test suite.
"""
from copy import deepcopy
import hashlib
from pathlib import Path
import sys

import numpy as np
from PIL import Image
import pytest

PYTHON_ENV = Path(__file__).resolve().parents[1] / "python_env"
if str(PYTHON_ENV) not in sys.path:
    sys.path.insert(0, str(PYTHON_ENV))

import program_blocks as blocks
from plate_calibration import step
from program_api import Program
from standard_cleanroom_host import EntryRegistry, StandardCleanroomHost
from standard_cleanroom_kernel_config import STAGE_RESULT_FIELDS
from standard_cleanroom_protocol import ANALOG_RESULT_FIELDS

ENTRY = "SUB_CalibratePlate"
POSE = {"Camera_X": -12100.125, "Camera_Y": -44000., "Camera_Z": 70500.75, "Zoom": 0.}
PREVIOUS = {"operator_accepted": "existing calibration"}


def settings(**changes):
    values = {"cam_12_ExpTime": 1000., "Illu_Coax": .7, "Illu_1": .3, "Illu_2": .2, **changes}
    return {field: values[name] if field == pair[0] else 1.
            for name, pair in ANALOG_RESULT_FIELDS.items() for field in pair}


def readback(pose):
    return {field: pose.get(axis, 0.) for axis, field in STAGE_RESULT_FIELDS.items()}


def receipt(envelope, result):
    return {"schema_version": 1, "entry_id": ENTRY, "session_id": envelope["session_id"],
            "observation": {"session_id": envelope["session_id"], "turn": envelope["turn"],
                            "action_id": envelope["action_id"], "attempt": envelope["attempt"],
                            "outcome": "succeeded", "result": result, "error": ""}}


def initial_state(tmp_path):
    pixels = np.full((96, 128), 25, dtype=np.uint8)
    pixels[:48, 70:] = 180
    image = tmp_path / "retained.png"
    Image.fromarray(pixels).save(image)
    frame = {"image_path": str(image), "image_sha256": hashlib.sha256(image.read_bytes()).hexdigest(),
             "pose": dict(POSE), "before": dict(POSE)}
    point = {"status": "detected", "image_size": [128, 96], "corner": [70., 47.5],
             "outline": [[70., 47.5], [127., 47.5], [127., 0.], [70., 0.]],
             "expected_corner": "bottom_left", "source": "manual"}
    return {"phase": "start", "config": blocks.configuration({}), "corner_index": 0,
            "frame": frame, "frames": [deepcopy(frame)], "reviewed": deepcopy(point),
            "reference_frame": deepcopy(frame), "reference_corner": deepcopy(point),
            "review_number": 0, "reviews": [], "corners": [],
            "memory_name": blocks.MEMORY_NAME, "center_iterations": 0,
            "center_focus_done": True, "final_focus_count": 1, "focus_uncertain": False,
            "focus_runs": [], "focus_settings": settings(),
            "focus_start_pose": dict(POSE), "focus_end_pose": dict(POSE),
            "focus_result": {"status": "focused", "verified_y_um": POSE["Camera_Y"]},
            "jacobian": [[.2, 0.], [0., -.2]], "jacobian_pose": dict(POSE)}


def host_for(tmp_path, state, node):
    seed = deepcopy(state)
    seed["workflow_step"] = node
    registry = EntryRegistry()

    def seed_previous(ctx):
        p = Program(ctx)
        p.publish(blocks.MEMORY_NAME, PREVIOUS)
        return p.done()

    def handler(ctx):
        if not ctx.domain_state:
            ctx.domain_state.update(deepcopy(seed))
        return step(ctx)

    registry.register("SeedPrevious", seed_previous)
    registry.register(ENTRY, handler)
    database = tmp_path / "state.sqlite3"
    host = StandardCleanroomHost(database, registry)
    assert host.run({"schema_version": 1, "entry_id": "SeedPrevious", "entry_input": {}})["status"] == "done"
    return host, registry, database


def start(host):
    return host.run({"schema_version": 1, "entry_id": ENTRY, "entry_input": {}})


def unchanged(host):
    assert host._store.named_memory()[blocks.MEMORY_NAME] == {"revision": 1, "value": PREVIOUS}


def fake_review(monkeypatch, state, action):
    calls = []
    monkeypatch.setattr(blocks, "detect_plate_corner", lambda *a, **k: deepcopy(state["reviewed"]))

    def review(image, proposal, **kwargs):
        calls.append({"image": image, "proposal": proposal, **kwargs})
        return {**deepcopy(state["reviewed"]), "action": action}

    monkeypatch.setattr(blocks, "review_image", review)
    return calls


@pytest.mark.parametrize("action", ["accept", "retake", "autofocus", "cancel"])
@pytest.mark.parametrize("axis", list(POSE))
def test_every_ui_action_reads_axes_and_settings_after_manual_reposition(tmp_path, monkeypatch, action, axis):
    state = initial_state(tmp_path)
    calls = fake_review(monkeypatch, state, action)
    host, _, _ = host_for(tmp_path, state, "review")
    try:
        first = start(host)
        assert len(calls) == 1
        assert first["command"]["kind"] == "snapshot_pose"
        moved = {**POSE, axis: POSE[axis] + 75}
        second = host.run(receipt(first, readback(moved)))
        assert second["command"]["kind"] == "snapshot_settings"
        following = host.run(receipt(second, settings()))
        saved = host._store.get_session(first["session_id"]).domain_state
        assert saved["after_ui_pose"] == moved
        assert saved["center_focus_done"] is False
        assert "jacobian" not in saved
        unchanged(host)
        if action == "cancel":
            assert following["status"] == "cancelled"
            assert following["command"] == {}
            return
        # The first next step is a fresh query, never a move to the old pose.
        assert following["command"]["kind"] == "snapshot_pose", following
        assert saved["workflow_step"] == ("focus" if action == "autofocus" else "capture_review")
        next_reply = host.run(receipt(following, readback(moved)))
        if action == "autofocus":
            assert next_reply["command"]["kind"] == "snapshot_settings"
            saved = host._store.get_session(first["session_id"]).domain_state
            assert saved["focus_operation"]["center_y_um"] == moved["Camera_Y"]
            assert saved["focus_start_pose"] == moved
        else:
            assert next_reply["command"]["kind"] == "capture_frame"
    finally:
        host.close()


@pytest.mark.parametrize("line, value", [("Illu_1", .9), ("Illu_2", .9), ("Illu_Coax", .1), ("cam_12_ExpTime", 35.)])
@pytest.mark.parametrize("action", ["accept", "retake", "autofocus"])
def test_operator_light_changes_invalidate_focus_without_resetting_user_settings(tmp_path, monkeypatch, action, line, value):
    state = initial_state(tmp_path)
    fake_review(monkeypatch, state, action)
    host, _, _ = host_for(tmp_path, state, "review")
    try:
        first = start(host)
        second = host.run(receipt(first, readback(POSE)))
        changed_settings = settings(**{line: value})
        following = host.run(receipt(second, changed_settings))
        saved = host._store.get_session(first["session_id"]).domain_state
        assert saved["center_focus_done"] is False
        assert "jacobian" not in saved
        assert following["status"] == "command", following
        assert following["command"]["kind"] != "set_analog"
        assert following["command"]["kind"] in {"snapshot_pose", "move_stage"}
        unchanged(host)
    finally:
        host.close()


@pytest.mark.parametrize("phase, axis", [("x_frame", "Camera_Z"), ("x_frame", "Camera_Y"),
    ("z_frame", "Camera_X"), ("z_frame", "Zoom"), ("restored_frame", "Camera_X")])
def test_stale_dither_geometry_returns_to_review_without_restoring_old_position(tmp_path, monkeypatch, phase, axis):
    state = initial_state(tmp_path)
    state.update(phase=phase, dither_origin={"pose": dict(POSE), "corner": [70., 47.5]})
    state["frame"]["pose"][axis] += 100
    calls = fake_review(monkeypatch, state, "retake")
    monkeypatch.setattr(blocks, "_track", lambda m: deepcopy(state["reviewed"]))
    host, _, _ = host_for(tmp_path, state, "measure")
    try:
        response = start(host)
        assert response["status"] == "command", response
        assert response["command"]["kind"] == "snapshot_pose"
        assert len(calls) == 1
        saved = host._store.get_session(response["session_id"]).domain_state
        assert saved["workflow_step"] == "review"
        assert saved["phase"] == "after_ui_pose"
        assert saved["center_focus_done"] is False and "jacobian" not in saved
        unchanged(host)
    finally:
        host.close()


def test_lost_dither_feature_returns_to_review_without_guessing_motion(tmp_path, monkeypatch):
    state = initial_state(tmp_path)
    state.update(phase="x_frame", dither_origin={"pose": dict(POSE), "corner": [70., 47.5]})
    state["frame"]["pose"]["Camera_X"] += 500
    calls = fake_review(monkeypatch, state, "accept")
    monkeypatch.setattr(blocks, "_track", lambda m: {"status": "ambiguous", "corner": None})
    host, _, _ = host_for(tmp_path, state, "measure")
    try:
        response = start(host)
        assert response["command"]["kind"] == "snapshot_pose"
        assert len(calls) == 1
        unchanged(host)
    finally:
        host.close()


@pytest.mark.parametrize("change", ["Camera_X", "Camera_Y", "Camera_Z", "Zoom", "illumination"])
def test_manual_changes_during_autofocus_invalidate_final_focus(tmp_path, change):
    state = initial_state(tmp_path)
    # Enter verify_pose through the block's own query instead of injecting a
    # result outside the host receipt contract.
    state["phase"] = "focusing"
    state["focus_operation"] = {"operation": "autofocus", "schema_version": 1,
        "phase": "done", "result": deepcopy(state["focus_result"])}
    host, _, _ = host_for(tmp_path, state, "final_focus")
    try:
        first = start(host)
        assert first["command"]["kind"] == "snapshot_pose"
        changed_pose = dict(POSE)
        if change != "illumination":
            changed_pose[change] += 100
        second = host.run(receipt(first, readback(changed_pose)))
        assert second["command"]["kind"] == "snapshot_settings"
        third = host.run(receipt(second, settings(Illu_1=.8) if change == "illumination" else settings()))
        assert third["command"]["kind"] == "snapshot_pose", third
        saved = host._store.get_session(first["session_id"]).domain_state
        assert saved["focus_result"]["status"] == "uncertain"
        assert saved["focus_uncertain"] is True and saved["center_focus_done"] is False
        assert saved["workflow_step"] == "capture_review"
        unchanged(host)
    finally:
        host.close()


@pytest.mark.parametrize("failure", ["degenerate", "outlier", "center_mismatch", "center_zoom_mismatch"])
def test_bad_fit_or_final_readback_cannot_replace_previous_calibration(tmp_path, failure):
    state = initial_state(tmp_path)
    for x, z, _ in blocks.CORNERS:
        pose = {"Camera_X": -38997. + x, "Camera_Z": -97694.25 + z,
                "Camera_Y": -45000. + .01*x - .02*z, "Zoom": 0.}
        state["corners"].append({"plate_point_um": [x, z], "pose": pose})
    node = "fit"
    if failure == "degenerate":
        for corner in state["corners"]:
            corner["pose"]["Camera_X"] = 0.
    elif failure == "outlier":
        state["corners"][3]["pose"]["Camera_Y"] += 1000.
    else:
        node = "verify_center"
        axis = "Zoom" if failure == "center_zoom_mismatch" else "Camera_X"
        state["calibration"] = {"center_pose": {**POSE, axis: POSE[axis]+3}}
    host, registry, database = host_for(tmp_path, state, node)
    try:
        response = start(host)
        assert response["status"] == "error", response
        assert response["command"] == {}
        assert host._store.pending_action(response["session_id"]) is None
        unchanged(host)
        host.close()
        host = StandardCleanroomHost(database, registry)
        unchanged(host)
        repeated = host.run({"schema_version": 1, "entry_id": ENTRY, "session_id": response["session_id"]})
        assert repeated["status"] == "error"
    finally:
        host.close()


def test_capture_receipt_retry_and_host_restart_never_duplicate_or_replace_archived_frame(tmp_path):
    state = initial_state(tmp_path)
    scratch = tmp_path / "camera.bmp"
    Image.new("L", (128, 96), 75).save(scratch)
    original = scratch.read_bytes()
    host, registry, database = host_for(tmp_path, state, "capture_initial")
    try:
        first = start(host)
        capture = host.run(receipt(first, readback(POSE)))
        assert capture["command"]["kind"] == "capture_frame"
        captured_request = receipt(capture, {"image_path": str(scratch), "sha256": hashlib.sha256(original).hexdigest()})
        after_image = host.run(captured_request)
        assert after_image["command"]["kind"] == "snapshot_pose"
        saved = host._store.get_session(first["session_id"]).domain_state
        path = Path(saved["capture_operation"]["image_path"])
        assert path.read_bytes() == original
        assert len(list(path.parent.iterdir())) == 1
        host.close()
        host = StandardCleanroomHost(database, registry)
        # A duplicate receipt returns the already-issued query. It neither
        # rereads the reused scratch file nor creates a second archived copy.
        Image.new("L", (128, 96), 230).save(scratch)
        recovered = host.run(captured_request)
        assert recovered["action_id"] == after_image["action_id"]
        assert recovered["command"] == after_image["command"]
        assert recovered["attempt"] >= after_image["attempt"]  # repeat-safe readback
        assert len(list(path.parent.iterdir())) == 1
        next_action = host.run(receipt(recovered, readback(POSE)))
        assert next_action["command"]["kind"] == "snapshot_pose"  # autofocus start
        saved = host._store.get_session(first["session_id"]).domain_state
        assert saved["frame"]["image_path"] == str(path)
        assert path.read_bytes() == original
        unchanged(host)
    finally:
        host.close()


@pytest.mark.parametrize("action", ["accept", "retake", "autofocus"])
@pytest.mark.parametrize("answer", [1, 2], ids=["repeat_corners", "cancel"])
def test_later_zoom_change_offers_explicit_repeat_and_requeries_before_restart(tmp_path, monkeypatch, action, answer):
    state = initial_state(tmp_path)
    state.update(corner_index=1, calibration_zoom=0., corners=[{"pose": dict(POSE)}])
    fake_review(monkeypatch, state, action)
    host, _, _ = host_for(tmp_path, state, "review")
    try:
        initial = start(host)
        current = {**POSE, "Zoom": 1500.}
        settings_query = host.run(receipt(initial, readback(current)))
        choice = host.run(receipt(settings_query, settings()))
        assert choice["command"]["kind"] == "choice", choice
        assert choice["command"]["payload"]["option_1"] == "Repeat corners"
        before_choice = host._store.get_session(initial["session_id"]).domain_state
        assert len(before_choice["corners"]) == 1
        assert before_choice["workflow_step"] == "restart_zoom"
        following = host.run(receipt(choice, {"selected_index": answer}))
        unchanged(host)
        if answer == 2:
            assert following["status"] == "cancelled"
            assert following["command"] == {}
            return
        assert following["command"]["kind"] == "snapshot_pose"
        # The choice dialog is also a possible manual-positioning interval.
        current = {**current, "Zoom": 1800.}
        approach = host.run(receipt(following, readback(current)))
        saved = host._store.get_session(initial["session_id"]).domain_state
        assert saved["corners"] == [] and saved["corner_index"] == 0
        assert saved["calibration_zoom"] == 1800.
        assert saved["center_focus_done"] is False
        commands = []
        for _ in range(4):
            assert approach["command"]["kind"] == "move_stage"
            commands.append(deepcopy(approach["command"]["payload"]))
            if commands[-1]["stage"] == "Zoom":
                break
            approach = host.run(receipt(approach, {"position_um": commands[-1]["target_um"]}))
        assert commands[-1]["stage"] == "Zoom"
        assert commands[-1]["target_um"] == 1800.
        unchanged(host)
    finally:
        host.close()


def test_first_saved_corner_sets_zoom_for_subsequent_approaches(tmp_path):
    state = initial_state(tmp_path)
    state["frame"]["pose"]["Zoom"] = 750.
    state["correction"] = {"error_px": .5}
    host, _, _ = host_for(tmp_path, state, "remember")
    try:
        first = start(host)
        assert first["command"]["kind"] == "move_stage"
        saved = host._store.get_session(first["session_id"]).domain_state
        assert saved["calibration_zoom"] == 750.
        assert len(saved["corners"]) == 1 and saved["corners"][0]["pose"]["Zoom"] == 750.
        current = first
        for _ in range(4):
            payload = current["command"]["payload"]
            if payload["stage"] == "Zoom":
                assert payload["target_um"] == 750.
                break
            current = host.run(receipt(current, {"position_um": payload["target_um"]}))
        else:
            pytest.fail("Next corner approach did not apply the calibrated zoom")
        unchanged(host)
    finally:
        host.close()


@pytest.mark.parametrize("mixed", [True, False])
def test_fit_requires_one_zoom_and_keeps_it_in_center_pose(tmp_path, mixed):
    state = initial_state(tmp_path)
    for x, z, _ in blocks.CORNERS:
        state["corners"].append({"plate_point_um": [x, z], "pose": {
            "Camera_X": -38997.+x, "Camera_Z": -97694.25+z,
            "Camera_Y": -45000.+.01*x-.02*z, "Zoom": 750.}})
    if mixed:
        state["corners"][2]["pose"]["Zoom"] = 1800.
    host, _, _ = host_for(tmp_path, state, "fit")
    try:
        response = start(host)
        unchanged(host)
        if mixed:
            assert response["status"] == "error"
            assert "different zoom" in response["error_message"]
            assert response["command"] == {}
        else:
            assert response["command"]["kind"] == "move_stage"
            saved = host._store.get_session(response["session_id"]).domain_state
            assert saved["calibration"]["zoom"] == 750.
            assert saved["calibration"]["center_pose"]["Zoom"] == 750.
    finally:
        host.close()
