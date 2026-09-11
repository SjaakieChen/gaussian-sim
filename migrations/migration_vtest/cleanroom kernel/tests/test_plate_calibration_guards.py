"""Real-host checks for program review boundaries and stale-position handling."""
from copy import deepcopy
from pathlib import Path
import sys
import pytest

PYTHON_ENV=Path(__file__).resolve().parents[1]/"python_env"
if str(PYTHON_ENV) not in sys.path: sys.path.insert(0,str(PYTHON_ENV))
import program_blocks as blocks
from program_api import Program
from standard_cleanroom_host import EntryRegistry,StandardCleanroomHost
from standard_cleanroom_kernel_config import STAGE_RESULT_FIELDS
from standard_cleanroom_protocol import ANALOG_RESULT_FIELDS

POSE={"Camera_X":-20000.,"Camera_Y":-44000.,"Camera_Z":7000.,"Zoom":0.}
PROPOSAL={"status":"detected","image_size":[640,480],"expected_corner":"bottom_left",
    "corner":[319.5,239.5],"outline":[[319.5,239.5],[639,239.5],[639,0],[319.5,0]],"source":"detected"}

def settings():
    result={}
    for line,(value_field,time_field) in ANALOG_RESULT_FIELDS.items():
        result[value_field]=1000. if line=="cam_12_ExpTime" else 0.7 if line=="Illu_Coax" else 0.
        result[time_field]=1.
    return result

def receipt(response,result):
    return {"schema_version":1,"entry_id":"ReviewBlock","session_id":response["session_id"],
        "observation":{"session_id":response["session_id"],"turn":response["turn"],
        "action_id":response["action_id"],"attempt":response["attempt"],"outcome":"succeeded","result":result,"error":""}}

def seed():
    return {"phase":"start","corner_index":0,"review_number":0,"reviews":[],"frames":[{}],
        "frame":{"image_path":"fixture.bmp","image_sha256":"fixture","pose":dict(POSE)},
        "focus_settings":settings(),"focus_uncertain":False,"center_focus_done":True,
        "jacobian":[[0.2,0],[0,-0.2]],"config":blocks.configuration({})}

@pytest.mark.parametrize("axis",list(POSE))
@pytest.mark.parametrize("action",["accept","retake","autofocus","cancel"])
def test_every_ui_response_reads_axes_then_settings_before_using_position(tmp_path,monkeypatch,axis,action):
    calls=[]
    monkeypatch.setattr(blocks,"detect_plate_corner",lambda *a,**kw:deepcopy(PROPOSAL))
    def review(*a,**kw):
        calls.append(action)
        return {**deepcopy(PROPOSAL),"action":action}
    monkeypatch.setattr(blocks,"review_image",review)
    def handler(context):
        if not context.domain_state: context.domain_state.update(seed())
        return blocks.review_corner(context,{"mode":"always"})
    registry=EntryRegistry();registry.register("ReviewBlock",handler)
    host=StandardCleanroomHost(tmp_path/"state.sqlite3",registry)
    try:
        first=host.run({"schema_version":1,"entry_id":"ReviewBlock","entry_input":{}})
        assert first["command"]["kind"]=="snapshot_pose"
        moved={**POSE,axis:POSE[axis]+25}
        request=receipt(first,{field:moved.get(stage,0) for stage,field in STAGE_RESULT_FIELDS.items()})
        second=host.run(request)
        assert second["command"]["kind"]=="snapshot_settings"
        duplicate=host.run(request)
        assert duplicate["action_id"]==second["action_id"]
        assert calls==[action]
        result=host.run(receipt(duplicate,settings()))
        assert result["status"]==("cancelled" if action=="cancel" else "done")
        if action!="cancel":
            assert result["summary"]["outcome"]==("autofocus" if action=="autofocus" else "retake")
        state=host._store.get_session(first["session_id"]).domain_state
        assert state["after_ui_pose"]==moved
        assert not state["center_focus_done"]
        assert "jacobian" not in state
        assert "reference_frame" not in state
    finally: host.close()

@pytest.mark.parametrize("arguments",[{"focus_range_um":200},{"dither_um":0},
    {"max_center_iterations":True},{"motion_speed_um_s":0},{"rough_center_um":[1]},{"unexpected":1}])
def test_invalid_program_arguments_stop_before_any_action(tmp_path,arguments):
    from plate_calibration import step
    registry=EntryRegistry();registry.register("Plate",step)
    host=StandardCleanroomHost(tmp_path/"state.sqlite3",registry)
    try:
        result=host.run({"schema_version":1,"entry_id":"Plate","entry_input":arguments})
        assert result["status"]=="error"
        assert host._store.table_counts(result["session_id"])["actions"]==0
        assert host._store.named_memory()=={}
    finally: host.close()

def test_center_proof_rejects_changed_readback_before_publication(tmp_path):
    registry=EntryRegistry()
    def handler(context):
        context.domain_state.update(frame={"pose":dict(POSE)},calibration={"center_pose":{**POSE,"Camera_X":POSE["Camera_X"]+5}})
        return blocks.verify_center(context,{})
    registry.register("Proof",handler)
    host=StandardCleanroomHost(tmp_path/"state.sqlite3",registry)
    try:
        result=host.run({"schema_version":1,"entry_id":"Proof","entry_input":{}})
        assert result["status"]=="error"
        assert "readback" in result["error_message"]
        assert host._store.named_memory()=={}
    finally: host.close()
