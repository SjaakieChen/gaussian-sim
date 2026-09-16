"""Reusable program operations executed by the production host.

Operations emit the ordinary kernel commands. Images, stage readbacks and
operator answers are their only machine inputs; no simulator state is read.
"""
from __future__ import annotations

from copy import deepcopy
import math
from cleanroom.runtime.program import Program, command, move, choice
from cleanroom.operations.camera import (
    advance_capture,
    camera_pose,
    snapshot_camera,
    image_jacobian,
    center_correction,
    fit_plate,
    track_reviewed_corner,
)
from cleanroom.operations.autofocus import start_autofocus, advance_autofocus
from cleanroom.services.vision.plate import detect_plate_corner
from cleanroom.services.ui.image_review import review_image

CORNERS = ((-50000,-50000,"bottom_left"),(50000,-50000,"bottom_right"),
           (50000,50000,"top_right"),(-50000,50000,"top_left"))
MEMORY_NAME = "calibration.plate.base"
DEFAULTS = {"rough_center_um":[-38997.,-97694.25], "rough_camera_y_um":-45495.75,
            "dither_um":500., "center_tolerance_px":2., "max_center_iterations":5,
            "motion_speed_um_s":10000., "focus_range_um":800.}


def configuration(arguments):
    unknown = set(arguments) - set(DEFAULTS)
    if unknown:
        raise ValueError(f"Unknown plate-calibration arguments: {sorted(unknown)}")
    value = {**DEFAULTS, **arguments}
    center = value["rough_center_um"]
    if not isinstance(center, list) or len(center) != 2:
        raise ValueError("rough_center_um must contain Camera_X and Camera_Z")
    if not all(not isinstance(item,bool) and math.isfinite(float(item)) for item in center):
        raise ValueError("Rough center coordinates must be finite")
    value["rough_center_um"] = list(map(float,center))
    for name in ("rough_camera_y_um","dither_um","center_tolerance_px","motion_speed_um_s","focus_range_um"):
        if isinstance(value[name], bool):
            raise ValueError(f"Invalid {name}")
        value[name] = float(value[name])
        if not math.isfinite(value[name]) or (name != "rough_camera_y_um" and value[name] <= 0):
            raise ValueError(f"Invalid {name}")
    if type(value["max_center_iterations"]) is not int or not 1 <= value["max_center_iterations"] <= 20:
        raise ValueError("max_center_iterations must be an integer from 1 to 20")
    if not 50 <= value["dither_um"] <= 1500 or not 400 <= value["focus_range_um"] <= 3000:
        raise ValueError("Image dither/focus search is outside this program's bounded search envelope")
    return value


def _changed(a,b):
    return any(abs(a[axis]-b[axis]) > 2 for axis in ("Camera_X","Camera_Y","Camera_Z","Zoom"))


def _invalidate(m):
    m.pop("jacobian",None)
    m["center_focus_done"] = False


def _capture(p, after, label):
    m=p.memory
    m["capture_operation"]={}
    m["capture_after"]=after
    m["capture_label"]=label
    p.phase=m["phase"]="capturing"
    return _advance_capture(p)


def _advance_capture(p):
    m=p.memory
    update=advance_capture(m["capture_operation"],p.result,label=m["capture_label"],
                           archive_directory=p.files("frames"))
    if update.get("command"):
        return p.send(update["command"],"capturing",f"Corner {m.get('corner_index',0)+1}: capture and read axes")
    m["frame"]=update["result"]
    m.setdefault("frames",[]).append(deepcopy(m["frame"]))
    p.phase=m["phase"]=m.pop("capture_after")
    return None


def _program(context):
    p=Program(context)
    pending=p.continue_sequence()
    if pending is None and p.phase=="capturing":
        pending=_advance_capture(p)
    return p,pending


def _remember_point(m,found):
    m["reviewed"]=deepcopy(found)
    m["reference_frame"]=deepcopy(m["frame"])
    m["reference_corner"]=deepcopy(found)


def _track(m):
    focus=m.get("focus_result",{})
    focused_here=(focus.get("status")=="focused" and
        abs(m["frame"]["pose"]["Camera_Y"]-focus.get("verified_y_um",float("inf")))<=2 and
        not _changed(m["frame"]["pose"],m.get("focus_end_pose",m["frame"]["pose"])))
    return track_reviewed_corner(m["reference_frame"],m["reference_corner"],m["frame"],
                                 allow_focus_change=focused_here)


def setup(context, parameters):
    p=Program(context); m=p.memory
    m["config"]=configuration({**parameters.get("defaults",{}),**context.entry_input})
    m["memory_name"]=parameters.get("memory_name",MEMORY_NAME)
    m["previous_calibration"]=p.shared(m["memory_name"])
    m.update(corner_index=0,corners=[],reviews=[],review_number=0,frames=[],focus_runs=[])
    return p.done()


def confirm(context, parameters):
    p=Program(context)
    if p.phase=="start":
        return p.send(choice(parameters["text"],parameters.get("accept","Continue"),"Cancel"),"answer")
    return p.done() if p.result.get("selected_index")==1 else p.cancel()


def approach(context, parameters):
    p,pending=_program(context)
    if pending: return pending
    m=p.memory; cfg=m["config"]; index=m["corner_index"]
    if p.phase=="start":
        return p.send(snapshot_camera(),"approach_pose","Read axes before corner approach")
    if p.phase=="approach_pose":
        x,z,_=CORNERS[index]
        m.update(center_iterations=0,center_focus_done=False,final_focus_count=0,focus_uncertain=False)
        m.pop("jacobian",None)
        m.pop("reference_frame",None)
        actions=[move("Camera_Y",cfg["rough_camera_y_um"],speed=3000),
            move("Camera_X",cfg["rough_center_um"][0]+x,speed=cfg["motion_speed_um_s"]),
            move("Camera_Z",cfg["rough_center_um"][1]+z,speed=cfg["motion_speed_um_s"])]
        zoom=m.get("calibration_zoom",0)
        # Encoder jitter near a travel boundary must not become a new target.
        if abs(camera_pose(p.result)["Zoom"]-zoom)>2:
            actions.append(move("Zoom",zoom,speed=1000))
        return p.sequence(actions,"arrived",f"Corner {index+1} of 4: approach")
    return p.done()


def capture(context, parameters):
    p,pending=_program(context)
    if pending: return pending
    if p.phase=="start": return _capture(p,"complete",parameters.get("label","plate"))
    return p.done()


def autofocus(context, parameters):
    p=Program(context); m=p.memory
    final=parameters.get("final",False)
    if p.phase=="start":
        if final and m.get("center_focus_done"):
            return p.done(outcome="ready")
        if final:
            m["final_focus_count"]+=1
            if m["final_focus_count"]>3:
                raise ValueError("Focus and centering did not settle within three final focus checks")
        m.pop("jacobian",None)
        # Always read the current axes before choosing the autofocus range.
        return p.send(snapshot_camera(),"pose","Read camera axes before autofocus")
    if p.phase=="pose":
        m["focus_start_pose"]=camera_pose(p.result)
        number=len(m["focus_runs"])
        m["focus_operation"]=start_autofocus(m["focus_start_pose"]["Camera_Y"],
            half_range_um=m["config"]["focus_range_um"],archive_directory=p.files("focus",f"f{number:03d}"))
        return p.send(command("snapshot_settings"),"settings","Read camera settings before autofocus")
    if p.phase=="settings":
        m["focus_settings"]=deepcopy(p.result)
        p.phase=m["phase"]="focusing"
    if p.phase=="focusing":
        update=advance_autofocus(m["focus_operation"],p.result)
        if update.get("command"):
            return p.send(update["command"],"focusing",f"Corner {m['corner_index']+1}: autofocus")
        m["focus_result"]=update["result"]
        return p.send(snapshot_camera(),"verify_pose","Read camera axes after autofocus")
    if p.phase=="verify_pose":
        m["focus_end_pose"]=camera_pose(p.result)
        return p.send(command("snapshot_settings"),"verify_settings","Verify autofocus settings")
    if p.phase=="verify_settings":
        reason=""
        if m["focus_settings"]!=p.result:
            reason="Exposure or illumination changed during autofocus"
        elif any(abs(m["focus_start_pose"][a]-m["focus_end_pose"][a])>2 for a in ("Camera_X","Camera_Z","Zoom")):
            reason="Camera position or zoom changed during autofocus"
        elif m["focus_result"].get("status")=="focused" and abs(m["focus_end_pose"]["Camera_Y"]-m["focus_result"]["verified_y_um"])>2:
            reason="Camera Y changed after the autofocus verification image"
        if reason:
            m["focus_result"].update(status="uncertain",reason=reason)
        m["focus_runs"].append(deepcopy(m["focus_result"]))
        m["focus_uncertain"]=m["focus_result"]["status"]!="focused"
        if final: m["center_focus_done"]=not m["focus_uncertain"]
        return p.done(outcome="uncertain" if m["focus_uncertain"] else "next")
    raise ValueError(f"Unknown autofocus block phase: {p.phase}")


def review_corner(context, parameters):
    p=Program(context); m=p.memory
    if p.phase=="start":
        if parameters.get("mode")=="track" and m.get("reference_frame") and not m.get("focus_uncertain"):
            found=_track(m)
            if found["status"]=="detected":
                _remember_point(m,found)
                return p.done(outcome="accepted")
        proposal=detect_plate_corner(m["frame"]["image_path"],expected_corner=CORNERS[m["corner_index"]][2])
        if m.get("focus_uncertain"):
            proposal["accept_disabled_reason"]="Focus is uncertain. Use Retake with autofocus or cancel."
        title=f"Plate corner {m['corner_index']+1} of 4"
        if parameters.get("mode")=="track": title+=" - tracking needs review"
        number=m["review_number"]
        answer=review_image(m["frame"]["image_path"],proposal,work_dir=p.files("review",f"r{number:04d}"),title=title)
        m["review_number"]+=1
        m["reviews"].append({"frame":len(m["frames"])-1,**answer})
        m["review_answer"]={**proposal,**answer}
        # Every UI completion passes this readback before any motion decision.
        return p.send(snapshot_camera(),"after_ui_pose","Read axes after operator review")
    if p.phase=="after_ui_pose":
        m["after_ui_pose"]=camera_pose(p.result)
        return p.send(command("snapshot_settings"),"after_ui_settings","Read settings after operator review")
    answer=m.pop("review_answer")
    action=answer["action"]
    changed=_changed(m["after_ui_pose"],m["frame"]["pose"])
    settings_changed=m.get("focus_settings")!=p.result
    if changed or settings_changed:
        _invalidate(m)
    if action=="cancel": return p.cancel("Plate calibration cancelled; existing saved calibration retained")
    if m.get("corners") and abs(m["after_ui_pose"]["Zoom"]-m["calibration_zoom"])>2:
        return p.done(outcome="restart_zoom")
    if action=="autofocus":
        _invalidate(m)
        return p.done(outcome="autofocus")
    if action=="retake" or changed:
        # The next image uses the operator's current position, never an old target.
        return p.done(outcome="retake")
    if m.get("focus_uncertain"):
        return p.done(outcome="autofocus")
    _remember_point(m,answer)
    return p.done(outcome="accepted")


def restart_for_zoom(context, parameters):
    p=Program(context); m=p.memory
    if p.phase=="start":
        return p.send(choice("Zoom changed. Repeat all four corners at the current zoom?",
                             "Repeat corners","Cancel"),"answer")
    if p.phase=="answer":
        if p.result.get("selected_index")!=1:
            return p.cancel("Zoom changed; existing saved calibration retained")
        return p.send(snapshot_camera(),"pose","Read axes after zoom restart choice")
    m["calibration_zoom"]=camera_pose(p.result)["Zoom"]
    m["corners"]=[]
    m["corner_index"]=0
    _invalidate(m)
    return p.done()


def measure_response(context, parameters):
    p,pending=_program(context)
    if pending: return pending
    m=p.memory
    if p.phase=="start":
        if m.get("jacobian") is not None and abs(m["jacobian_pose"]["Zoom"]-m["frame"]["pose"]["Zoom"])<=2 and abs(m["jacobian_pose"]["Camera_Y"]-m["frame"]["pose"]["Camera_Y"])<=2:
            return p.done()
        m["dither_origin"]={"pose":deepcopy(m["frame"]["pose"]),"corner":deepcopy(m["reviewed"]["corner"])}
        pose=m["dither_origin"]["pose"]
        return p.sequence([move("Camera_X",pose["Camera_X"]+m["config"]["dither_um"],speed=1000)],"x_arrived","Measure camera X image response")
    if p.phase in {"x_arrived","z_arrived","restored"}:
        return _capture(p,{"x_arrived":"x_frame","z_arrived":"z_frame","restored":"restored_frame"}[p.phase],"image_response")
    if p.phase in {"x_frame","z_frame","restored_frame"}:
        origin=m["dither_origin"]["pose"]; actual=m["frame"]["pose"]
        axis="Camera_X" if p.phase=="x_frame" else "Camera_Z" if p.phase=="z_frame" else None
        found=_track(m)
        geometry_changed=any(abs(actual[a]-origin[a])>2 for a in actual if a!=axis)
        if geometry_changed or found["status"]!="detected":
            _invalidate(m)
            return p.done(outcome="lost")
        if axis and abs(actual[axis]-origin[axis])<50:
            raise ValueError("Camera dither readback did not establish measurable travel")
        _remember_point(m,found)
        if p.phase=="x_frame":
            m["dither_x"]={"pose":deepcopy(actual),"corner":found["corner"]}
            return p.sequence([move("Camera_X",origin["Camera_X"],speed=1000),move("Camera_Z",origin["Camera_Z"]+m["config"]["dither_um"],speed=1000)],"z_arrived","Measure camera Z image response")
        if p.phase=="z_frame":
            m["jacobian"]=image_jacobian(m["dither_origin"]["corner"],m["dither_x"]["corner"],found["corner"],m["dither_x"]["pose"]["Camera_X"]-origin["Camera_X"],actual["Camera_Z"]-origin["Camera_Z"])
            m["jacobian_pose"]=deepcopy(origin)
            return p.sequence([move("Camera_Z",origin["Camera_Z"],speed=1000)],"restored","Return after image-response measurement")
        return p.done()
    raise ValueError(f"Unknown image response phase: {p.phase}")


def center_corner(context, parameters):
    p,pending=_program(context)
    if pending: return pending
    m=p.memory
    if p.phase!="start": return p.done(outcome="moved")
    correction=center_correction(m["reviewed"]["corner"],m["reviewed"]["image_size"],m["jacobian"],max_distance_um=parameters.get("maximum_correction_um",3000))
    m["correction"]=correction
    if correction["error_px"]<=m["config"]["center_tolerance_px"]:
        return p.done(outcome="centered")
    m["center_iterations"]+=1
    if m["center_iterations"]>m["config"]["max_center_iterations"]:
        raise ValueError("Corner did not converge within the correction budget")
    m["center_focus_done"]=False
    pose=m["frame"]["pose"]
    return p.sequence([move("Camera_X",pose["Camera_X"]+correction["delta_x_um"],speed=1000),
                       move("Camera_Z",pose["Camera_Z"]+correction["delta_z_um"],speed=1000)],"arrived","Center the reviewed corner")


def remember_corner(context, parameters):
    p=Program(context); m=p.memory; frame=m["frame"]; reviewed=m["reviewed"]
    if not m["center_focus_done"] or abs(frame["pose"]["Camera_Y"]-m["focus_result"]["verified_y_um"])>2:
        raise ValueError("Corner needs autofocus at its current position before it can be saved")
    index=m["corner_index"]
    m.setdefault("calibration_zoom",frame["pose"]["Zoom"])
    if abs(frame["pose"]["Zoom"]-m["calibration_zoom"])>2:
        raise ValueError("The four corners must use the same zoom")
    m["corners"].append({"plate_point_um":list(CORNERS[index][:2]),"pose":deepcopy(frame["pose"]),
        "image_path":frame["image_path"],"image_sha256":frame["image_sha256"],"corner_px":reviewed["corner"],
        "outline":reviewed["outline"],"review_source":reviewed["source"],
        "center_error_px":m["correction"]["error_px"],"focus":deepcopy(m["focus_result"])})
    m["corner_index"]+=1
    return p.done(outcome="more" if m["corner_index"]<4 else "complete")


def fit(context, parameters):
    p=Program(context)
    corners=p.memory["corners"]
    zoom=corners[0]["pose"]["Zoom"]
    if any(abs(corner["pose"]["Zoom"]-zoom)>2 for corner in corners):
        raise ValueError("Cannot fit plate corners captured at different zoom settings")
    p.memory["calibration"]=fit_plate(corners)
    p.memory["calibration"]["zoom"]=zoom
    p.memory["calibration"]["center_pose"]["Zoom"]=zoom
    return p.done()


def move_pose(context, parameters):
    p,pending=_program(context)
    if pending: return pending
    if p.phase=="start":
        return p.send(snapshot_camera(),"current_pose","Read axes before restoring measured pose")
    if p.phase=="current_pose":
        pose=p.memory[parameters["record"]][parameters["field"]]
        current=camera_pose(p.result)
        actions=[move(axis,pose[axis],speed=3000 if axis=="Camera_Y" else p.memory["config"]["motion_speed_um_s"])
            for axis in parameters["axes"] if abs(current[axis]-pose[axis])>2]
        if actions:
            return p.sequence(actions,"arrived",parameters.get("text","Move to measured pose"))
    return p.done()


def verify_center(context, parameters):
    p=Program(context); m=p.memory
    actual=m["frame"]["pose"]; target=m["calibration"]["center_pose"]
    if any(abs(actual[axis]-value)>2 for axis,value in target.items()):
        raise ValueError("Final camera readback does not match the measured plate center")
    m["calibration"].update(center_verified_pose=actual,center_image_path=m["frame"]["image_path"],center_image_sha256=m["frame"]["image_sha256"])
    return p.done()


def publish(context, parameters):
    p=Program(context); m=p.memory
    p.publish(m["memory_name"],m[parameters["record"]])
    return p.done(message="Plate calibration saved. Camera is at the measured plate center and fitted focus height.",memory_name=m["memory_name"],center_pose=m["frame"]["pose"],fit_residual_um=m["calibration"]["maximum_fit_residual_um"])
