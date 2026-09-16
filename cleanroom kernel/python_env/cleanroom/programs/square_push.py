"""Vision-guided two-arm experiment using the ordinary kernel interface.

Rough poses below describe the synthetic demonstration fixture only. Fine
travel is bounded, measured from camera pixels after every increment. No
imports of emulator code or access to hidden object position are used.
"""
from cleanroom.runtime.program import Program, capture, choice, command, move
from cleanroom.services.vision.square import measure_frame

ENTRY_ID = "SUB_DemoVisionPushSquare"
CAMERA = {"Camera_X": -38997., "Camera_Y": -45495.75, "Camera_Z": -97694.25, "Zoom": 0.}
PUSH_UM = 1000.
INCREMENT_UM = 200.


def record(p, label):
    path = p.result.get("image_path")
    if not path:
        raise ValueError("Capture receipt did not supply image_path")
    measurement = measure_frame(path)
    p.memory.setdefault("measurements", []).append({"label": label, **measurement})
    p.memory["last_frame"] = measurement
    return measurement


def delta(a, b):
    return [a[0] - b[0], a[1] - b[1]]


def solve(jac, pixels):
    # Camera translation moves a stationary object in the opposite direction.
    a, b = jac[0]
    c, d = jac[1]
    determinant = a * d - b * c
    if abs(determinant) < .001:
        raise ValueError("Camera dither did not establish two independent image directions")
    return [-(d * pixels[0] - b * pixels[1]) / determinant,
            -(-c * pixels[0] + a * pixels[1]) / determinant]


def approach(p, arm):
    frame = p.memory["last_frame"]
    offset = delta(frame["centre_px"], [v / 2 for v in frame["image_size_px"]])
    x, z = solve(p.memory["camera_jacobian_px_per_um"], offset)
    # Coarse fixture regions: each finger starts about 2 mm clear of the square.
    raw_x = x + (1500 if arm == 1 else -1500)
    raw_z = z + (15000 if arm == 1 else -15000)
    p.memory.update(arm=arm, arm_x=raw_x, search_steps=0, push_origin=None)
    return p.sequence([
        move(f"Align_Y{arm}", 20000 if arm == 1 else 30000, speed=10000),
        move(f"Align_X{arm}", raw_x, speed=10000),
        move(f"Align_Z{arm}", raw_z, speed=10000),
        move(f"Align_Y{arm}", 200 if arm == 1 else 10200, speed=3000),
        capture(f"arm{arm}_approach"),
    ], "approached", f"Tower {arm}: rough approach; next movement uses vision")


def advance(p):
    m = p.memory
    arm = m["arm"]
    if m["search_steps"] >= 40:
        raise ValueError("Bounded vision search ended before a verified push; inspect contact geometry")
    m["search_steps"] += 1
    m["arm_x"] += INCREMENT_UM * (1 if arm == 1 else -1)
    return p.sequence([move(f"Align_X{arm}", m["arm_x"], speed=1000,
                            intent="Incremental push verified from the next frame"), capture("push_feedback")],
                      "feedback", f"Tower {arm}: step {m['search_steps']}")


def step(context):
    p = Program(context)
    continuation = p.continue_sequence()
    if continuation:
        return continuation
    m = p.memory

    if p.phase == "start":
        return p.send(choice("Synthetic square experiment: position camera, measure image motion, then push with both towers?",
                             "Start", "Cancel"), "accepted")
    if p.phase == "accepted":
        if p.result.get("selected_index") != 1:
            return p.cancel()
        return p.sequence([
            move("Align_Y1", 30000, speed=10000), move("Align_Y2", 40000, speed=10000),
            # Move the lifted heads outside the central camera field.
            move("Align_Z1", 81000, speed=10000), move("Align_Z2", -80000, speed=10000),
            *(move(axis, target, speed=10000 if axis != "Zoom" else 1000) for axis, target in CAMERA.items()),
            command("set_optics", settings={"cam_12_ExpTime": 1000, "Illu_Coax": .7, "Illu_1": 0, "Illu_2": 0}, settle_ms=200),
            capture("square_start"),
        ], "first_frame", "Rough camera positioning and illumination")
    if p.phase == "first_frame":
        frame = record(p, "initial")
        m["origin"] = frame
        return p.send(choice("Red square detected. Inspect the camera image before measuring pixel scale.",
                             "Measure", "Retake"), "review_initial")
    if p.phase == "review_initial":
        if p.result.get("selected_index") == 2:
            m["retakes"] = m.get("retakes", 0) + 1
            return p.send(capture("square_retake"), "first_frame")
        return p.sequence([move("Camera_X", CAMERA["Camera_X"] + 1000), capture("dither_x")],
                          "dither_x", "Measuring camera X image response")
    if p.phase == "dither_x":
        m["dither_x"] = record(p, "camera_x_plus_1000")
        return p.sequence([move("Camera_X", CAMERA["Camera_X"]),
                           move("Camera_Z", CAMERA["Camera_Z"] + 1000), capture("dither_z")],
                          "dither_z", "Measuring camera Z image response")
    if p.phase == "dither_z":
        z = record(p, "camera_z_plus_1000")
        base = m["origin"]["centre_px"]
        dx, dz = delta(m["dither_x"]["centre_px"], base), delta(z["centre_px"], base)
        m["camera_jacobian_px_per_um"] = [[dx[0] / 1000, dz[0] / 1000], [dx[1] / 1000, dz[1] / 1000]]
        solve(m["camera_jacobian_px_per_um"], [1, 1])
        return p.sequence([move("Camera_Z", CAMERA["Camera_Z"]), capture("calibrated")],
                          "calibrated", "Returning camera after measured dither")
    if p.phase == "calibrated":
        record(p, "calibrated")
        return approach(p, 1)
    if p.phase == "approached":
        arm = m["arm"]
        frame = record(p, f"tower_{arm}_visible")
        if str(arm) not in frame["arms"]:
            raise ValueError(f"Tower {arm} is not visible near the square; refine the rough fixture setup")
        m["before_push"] = frame
        return p.send(choice(f"Tower {arm} and square are visible. Advance in 0.2 mm steps, measuring every frame?",
                             "Push", "Retake"), "review_push")
    if p.phase == "review_push":
        if p.result.get("selected_index") == 2:
            m["retakes"] = m.get("retakes", 0) + 1
            return p.send(capture("approach_retake"), "approached")
        p.phase = "advance"
    if p.phase == "advance":
        return advance(p)
    if p.phase == "feedback":
        arm = m["arm"]
        frame = record(p, f"tower_{arm}_step_{m['search_steps']}")
        previous = m["before_push"]
        if not .65 < frame["area_px"] / previous["area_px"] < 1.35:
            raise ValueError("Square appearance changed too much to trust movement feedback")
        # Observe the far edge, away from the pushing finger's slight occlusion.
        edge = 2 if arm == 1 else 0
        def far_edge(value):
            box = value["box_px"]
            return box[0] + box[edge] if edge else box[0]
        displacement = solve(m["camera_jacobian_px_per_um"], [far_edge(frame) - far_edge(previous), 0])[0]
        directed = displacement * (1 if arm == 1 else -1)
        if directed < -100:
            raise ValueError("Square moved opposite to the expected push direction")
        m["observed_push_um"] = directed
        if directed < PUSH_UM - INCREMENT_UM / 2:
            return advance(p)
        m.setdefault("pushes", []).append({"tower": arm, "measured_um": directed,
                                          "steps": m["search_steps"], "image_sha256": frame["sha256"]})
        return p.sequence([
            move(f"Align_X{arm}", m["arm_x"] - (2000 if arm == 1 else -2000), speed=3000),
            move(f"Align_Y{arm}", 30000 if arm == 1 else 40000, speed=10000),
            move(f"Align_Z{arm}", 81000 if arm == 1 else -80000, speed=10000),
            capture("push_complete"),
        ], "pushed", f"Tower {arm} push measured; withdrawing the head")
    if p.phase == "pushed":
        record(p, f"tower_{m['arm']}_withdrawn")
        if m["arm"] == 1:
            return approach(p, 2)
        return p.send(choice("Both pushes are measured and stored. Review the camera and program memory.",
                             "Finish", "Retake"), "finish")
    if p.phase == "finish":
        if p.result.get("selected_index") == 2:
            m["retakes"] = m.get("retakes", 0) + 1
            return p.send(capture("final_retake"), "final_review")
        return p.done(pushes=m["pushes"], retakes=m.get("retakes", 0),
                      calibration=m["camera_jacobian_px_per_um"], measurements=len(m["measurements"]))
    if p.phase == "final_review":
        record(p, "final_retake")
        return p.send(choice("Final image updated. Finish the experiment?", "Finish", "Retake"), "finish")
    raise ValueError(f"Unknown program phase: {p.phase}")
