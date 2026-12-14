"""Live collision and rear IFF checks for the attached Companion field-relay pack."""

from __future__ import annotations

import math
import statistics
import time

import _common as common
import _companion_tiers
import _companion_visuals as visuals
import _matrix
from waw_harness import oracles
from waw_harness.capture import read_png, region_variance
from waw_harness.scenarios import Scenario, ScenarioFailure

# Squad centre and viewing direction in an outdoor lane on each map.
FOG_LANES = {
    "prototype": ((840, -235, 24), 90),
    "asylum": ((-100, 120, 72), 180),
    "sumpf": ((11050, 390, -670), 90),
    "factory": ((-40, -620, 1), 270),
}
# Player origin at the start of the open collision lane.
COLLISION_LANES = {"prototype": ((-40, 205, 1), 90), "factory": ((-40, -260, 1), 90)}
DISTANCES = (250, 500, 750)
SQUAD_OFFSETS = (0, -44, 44)
EYE_HEIGHT = 60
PACK_HEIGHT = 46
# Distinct marks in the foggy captures are still measurable at about 1.7:1.
# Require a small patch at 500u and record the art target independently.
DETECTABLE_CONTRAST = 1.5
TARGET_CONTRAST = 3.0
# A rear capture whose acceptance reading misses is re-staged and taken again, once (#195). The thresholds
# are unchanged: every attempt is recorded, and only a reading that passes them counts.
CAPTURE_ATTEMPTS = 2
POSE_ATTEMPTS = 3
NEAR_PIXELS = tuple((dx, dy) for dy in range(-3, 4) for dx in range(-3, 4) if 2 <= math.hypot(dx, dy) <= 3)


def scenario(short: str) -> Scenario:
    dvars = common.ENHANCED_DVARS
    if short == "sumpf":
        # Some exterior camera stands leave every spawn volume. Keep the map in Prep Phase
        # so its stock round spawner never tries to select from an empty list.
        # A random Bargain Bin changes both Prep length and the hire price.
        dvars = _matrix.gauntlet_dvars(short) + (
            ("gauntlet_test_prep_duration", "420"), ("gauntlet_test_directive", "none"),
        )
    return Scenario(
        id=f"companion_pack_gates_{short}",
        title=f"Companion pack acceptance on {_matrix.PLANS[short].map_name}",
        map_name=_matrix.PLANS[short].map_name,
        tiers=("nightly",),
        # #356: the crosshair can cover the 500u marker in the pack-gate frames.
        dvars=dvars + (("cg_drawCrosshair", "0"),),
        launch_cmd="+map",
        fresh_boot=True,
        timeout_s=660.0 if short == "sumpf" else 240.0,
        render_timeout_s=0.0 if short == "sumpf" else None,
    )


def offset(origin, yaw: int, forward: int, side: int = 0):
    angle = math.radians(yaw)
    dx, dy = math.cos(angle), math.sin(angle)
    return round(origin[0] + dx * forward - dy * side), round(origin[1] + dy * forward + dx * side), origin[2]


def stage(ctx, slot, pos):
    ctx.send("stage_companion {} {} {} {}".format(slot, *pos))


def camera_at(ctx, stand, yaw, pitch):
    ctx.send("teleport {} {} {} {} {}".format(*stand, yaw, pitch))
    # The capture lane starts above terrain. At low frame rates the player can
    # still be falling when the first probe returns.
    previous = None
    for _ in range(8):
        time.sleep(0.3)
        origin = oracles.parse_vec(ctx.probe("players")["origin"])
        if origin == previous:
            return origin
        previous = origin
    ctx.fail(f"Player origin kept moving after teleport to {stand}, last at {previous}")


def face_squad(ctx, yaw, slots):
    """Turn the staged Companions to ``yaw`` and confirm it in the probe before a rear capture (#195).

    A Companion caught facing the camera hides its rear pack, so a capture taken on a stale pose reads
    as a missing IFF. Re-sends the turn until every listed slot reports the heading; returns the pose.
    """
    pose = {}
    for _ in range(POSE_ATTEMPTS):
        ctx.send(f"face_companions {yaw}")
        time.sleep(0.3)
        pose = ctx.probe("companions")
        if all(int(pose[f"c{slot}"].split("/")[2]) % 360 == yaw % 360 for slot in slots):
            return pose
    return pose


def settled_capture(ctx, label):
    """Capture once two consecutive grabs of the client area match: the frame pipeline lags a
    teleport or a re-stage by a few hundred ms, so an early grab can still show the old pose (#195)."""
    try:
        ctx.wait_region_stable(ctx.client_region(), timeout_s=3.0)
    except ScenarioFailure as exc:
        common.record(ctx, f"{label}_unsettled", str(exc))
    return ctx.capture(label)


def rgb_luminance(pixel):
    def linear(channel):
        srgb = channel / 255
        return srgb / 12.92 if srgb <= 0.04045 else ((srgb + 0.055) / 1.055) ** 2.4

    return sum(linear(channel) * weight for channel, weight in zip(pixel, (0.2126, 0.7152, 0.0722)))


def yellow_chroma(pixel):
    r, g, b = pixel[:3]
    return min(r, g) - b


def measure_iff(frame, control, x, y, radius):
    """Measure locally yellow strokes in the projected pack window against adjacent pixels."""
    pixels = {}
    for py in range(y - radius, y + radius + 1):
        for px in range(x - radius, x + radius + 1):
            pix = frame.pixel(px, py)
            r, g, _ = pix[:3]
            # Nacht's red and green channels can both clip. Local chroma separates the
            # emissive strokes from Verrückt's broadly yellow lighting and cloth. The noFog IFF
            # renders at its true #ffb020 (r - g = 79), so the window reaches into amber.
            if not (min(r, g) >= 110 and -12 <= r - g <= 110 and yellow_chroma(pix) >= 29):
                continue
            if sum(abs(a - b) for a, b in zip(pix[:3], control.pixel(px, py)[:3])) < 45:
                continue
            local = statistics.median(yellow_chroma(frame.pixel(px + dx, py + dy)) for dx, dy in NEAR_PIXELS)
            if yellow_chroma(pix) - local >= 20:
                pixels[px, py] = pix
    if not pixels:
        return {"amber_px": 0, "contrast": None, "bbox": None}
    surround = {
        (px + dx, py + dy)
        for px, py in pixels
        for dx, dy in NEAR_PIXELS
    } - pixels.keys()
    fg = statistics.median(map(rgb_luminance, pixels.values()))
    bg = statistics.median(rgb_luminance(frame.pixel(px, py)) for px, py in surround)
    xs, ys = zip(*pixels)
    return {"amber_px": len(pixels), "contrast": round((max(fg, bg) + 0.05) / (min(fg, bg) + 0.05), 2),
            "bbox": [min(xs), min(ys), max(xs), max(ys)],
            "median_rgb": [round(statistics.median(values)) for values in zip(*pixels.values())][:3]}


def capture_fog(ctx, short):
    target, yaw = FOG_LANES[short]
    parking = offset(target, yaw, 0, 300)
    readings = []
    with ctx.step("fog_legibility"):
        common.record(ctx, "rear_iff", readings)
        positions = []
        for side in SQUAD_OFFSETS:
            x, y, z = offset(target, yaw, 0, side)
            positions.append(camera_at(ctx, (x, y, z + 22), yaw, 0))
        for distance in DISTANCES:
            # Look around the near fence and brush at Shi No Numa's far mark.
            heading = 114 if short == "sumpf" and distance == 750 else yaw
            stand = offset(target, heading, -distance)
            if short == "asylum" and distance == 500:
                # The central stand can slide forward on the steps while settling.
                # Centre the camera on the staged squad's depth to keep all three near 500u.
                xs = [pos[0] for pos in positions]
                stand = (stand[0] + round((min(xs) + max(xs)) / 2 - target[0]), *stand[1:])
            height = stand[2] + 110 if short == "factory" and distance == 750 else stand[2] + 20
            camera = camera_at(ctx, (*stand[:2], height), heading, 0)
            if short == "sumpf" and distance == DISTANCES[0]:
                # The stock intro can stay black at spawn or stop halfway
                # through the fade if AI is frozen before the camera moves.
                visuals.wait_for_picture(ctx, timeout_s=360.0)
                time.sleep(2.0)
                ctx.send("freeze_ai 1")
            pitch = round(math.degrees(math.atan2(camera[2] + EYE_HEIGHT - positions[0][2] - PACK_HEIGHT, distance)))
            ctx.send(f"face {heading} {pitch}")
            for slot in range(visuals.SQUAD):
                stage(ctx, slot, offset(parking, yaw, 0, slot * 32))
            time.sleep(0.65)
            control = read_png(ctx.capture(f"fog_{distance}u_empty").path)
            retries = []
            for attempt in range(CAPTURE_ATTEMPTS):
                if attempt and short == "asylum":
                    # One courtyard dust burst can obscure both back-to-back
                    # exposures. Keep the same stand, poses and visibility bar.
                    time.sleep(5.0)
                for slot, pos in enumerate(positions):
                    stage(ctx, slot, pos)
                time.sleep(0.5)
                pose = face_squad(ctx, heading, range(visuals.SQUAD))
                label = f"fog_{distance}u_back" + (f"_retry{attempt}" if attempt else "")
                frame = read_png(settled_capture(ctx, label).path)
                marks = rear_marks(frame, control, pose, camera, heading, distance, positions[0][2])
                if distance != 500 or iff_detectable(marks, yaw):
                    break
                retries.append(marks)
            readings.append({"nominal_distance": distance, "camera": camera, "yaw": heading, "pitch": pitch,
                             "packs": marks, "earlier_attempts": retries})
        at_500 = readings[1]["packs"]
        ctx.require("rear_iff_detectable_at_500u", iff_detectable(at_500, yaw),
                    f"500u readings {at_500}; earlier attempts {readings[1]['earlier_attempts']}; "
                    f"detection floor {DETECTABLE_CONTRAST}:1; art target {TARGET_CONTRAST}:1")


def rear_marks(frame, control, pose, camera, heading, distance, squad_z):
    """One IFF reading per Companion, projected from its probed origin into the frame."""
    focal = frame.height * 0.71  # 1280x720 cg_fov 90, measured against the squad's spacing
    marks = []
    direction = math.radians(heading)
    for slot in range(visuals.SQUAD):
        _, origin, facing, model, _, _ = pose[f"c{slot}"].split("/")
        origin = oracles.parse_vec(origin)
        lateral = (origin[1] - camera[1]) * math.cos(direction) - (origin[0] - camera[0]) * math.sin(direction)
        x = round(frame.width / 2 - lateral * focal / distance)
        y = round(frame.height / 2 + (squad_z - origin[2]) * focal / distance)
        reading = measure_iff(frame, control, x, y, max(8, round(15 * focal / distance)))
        marks.append(dict(reading, hits_art_target=(reading["contrast"] or 0) >= TARGET_CONTRAST,
                          model=model, origin=origin, yaw=int(facing),
                          distance=round(math.dist(camera, origin), 1)))
    return marks


def iff_detectable(marks, yaw):
    """The 500u acceptance bar: every pack shows an amber patch over the detection floor, from behind."""
    return all(
        m["amber_px"] >= 4 and (m["contrast"] or 0) >= DETECTABLE_CONTRAST
        and abs(m["distance"] - 500) <= 12 and m["yaw"] % 360 == yaw
        for m in marks
    )


def clip(ctx):
    weapons = ctx.probe("weapons")
    weapon = weapons["current"]
    clips = dict(pair.split(":") for pair in weapons["clips"].split(","))
    return weapon, int(clips[weapon])


def zombie_health(ctx, target):
    zombies = oracles.parse_ai(ctx.probe("ai"))
    matches = [z.health for z in zombies if math.dist((z.x, z.y, z.z), target) <= 8]
    ctx.require("one_zombie_on_shot_line", len(matches) == 1, str(zombies))
    return matches[0]


def companion_health(ctx):
    rows = ctx.probe("companions")
    return [int(rows[f"c{slot}"].rsplit("/", 1)[1]) for slot in range(visuals.SQUAD)]


def plate_at_center(box, width, height):
    # The 12u plate extends 3u beyond each edge of the 6u chevrons.
    # The rear face is about 61u from the camera in this setup.
    x, y = width // 2, height // 2
    plate_border_px = round(3 * height * 0.71 / 61)
    return (box is not None and box[0] - plate_border_px <= x <= box[2] + plate_border_px
            and box[1] + 5 <= y <= box[3] + 8)


def capture_plate(ctx, label, reference):
    """Let the breathing animation return to the fixed camera mark before the test starts.

    Keep every attempted pose. The original empty view is only a staging
    aid. The final check still uses the matching empty control below.
    """
    deadline = time.monotonic() + 5
    poses = []
    while True:
        name = f"{label}_pose{len(poses)}" if poses else label
        capture = ctx.capture(name, fast_png=True)
        frame = read_png(capture.path)
        box = measure_iff(frame, reference, frame.width // 2, frame.height // 2, 55)["bbox"]
        poses.append({"frame": name, "bbox": box})
        if plate_at_center(box, frame.width, frame.height):
            common.record(ctx, "plate_poses", poses)
            return capture
        if time.monotonic() >= deadline:
            common.record(ctx, "plate_poses", poses)
            ctx.fail(f"Pack never returned to the center of the frame: {poses}")
        time.sleep(0.12)


def shoot(ctx, label, stand, yaw, pitch, target, reference=None):
    camera_at(ctx, stand, yaw, pitch)
    _companion_tiers._place(ctx, target)
    before_clip = clip(ctx)
    before_companions = companion_health(ctx)
    before_zombie = zombie_health(ctx, target)
    name = f"shoot_{label}_before"
    frame = ctx.capture(name) if reference is None else capture_plate(ctx, name, reference)
    ctx.refocus()
    # X11 button 3 sends the right mouse button (WaW's MOUSE2).
    with ctx.input.hold_button(3):
        time.sleep(0.6)
        with ctx.input.hold_button(1):
            time.sleep(0.24)
    time.sleep(0.55)
    ctx.capture(f"shoot_{label}_after")
    return frame, {
        "zombie_before": before_zombie, "zombie_after": zombie_health(ctx, target),
        "companions_before": before_companions, "companions_after": companion_health(ctx),
        "clip_before": before_clip, "clip_after": clip(ctx),
    }


def shoot_through(ctx, short):
    stand, yaw = COLLISION_LANES[short]
    actor = offset(stand, yaw, 72)
    parking = offset(stand, yaw, -56)
    with ctx.step("shoot_through"):
        for slot in range(visuals.SQUAD):
            stage(ctx, slot, offset(parking, yaw, 0, slot * 32))
        pitch = 13
        camera_at(ctx, stand, yaw, pitch)
        empty = read_png(ctx.capture("aim_empty").path)
        stage(ctx, 0, actor)
        misses = []
        for attempt in range(CAPTURE_ATTEMPTS):
            pose = face_squad(ctx, yaw, (0,))
            frame = read_png(settled_capture(ctx, "aim_pack" + (f"_retry{attempt}" if attempt else "")).path)
            x, y = frame.width // 2, frame.height // 2
            box = measure_iff(frame, empty, x, y, 115)["bbox"]
            if box is not None:
                break
            misses.append(pose.get("c0"))
        common.record(ctx, "aim_pack_attempts", {"misses": misses, "bbox": box})
        ctx.require("rear_pack_visible_for_aim", box is not None, f"{box}; poses on missed captures {misses}")
        focal = frame.height * 0.71
        # The alert idle leans sideways and back while the target is staged.
        # Aim midway between the neutral spine and the measured pose. The
        # actual shot frame below still has to show the plate on the aim line.
        dx = (box[0] + box[2]) / 2 - x
        dy = (box[1] + box[3]) / 2 - y
        shot_yaw = yaw - round(math.degrees(math.atan2(dx / 2, focal)))
        pitch += round(math.degrees(math.atan2(dy / 2, focal)))
        target = offset(stand, shot_yaw, 112)
        pack_frame, through = shoot(ctx, "through", stand, shot_yaw, pitch, target, reference=empty)
        stage(ctx, 0, parking)
        empty_frame, control = shoot(ctx, "control", stand, shot_yaw, pitch, target)
        pack = read_png(pack_frame.path)
        empty = read_png(empty_frame.path)
        x, y = pack.width // 2, pack.height // 2
        alignment = measure_iff(pack, empty, x, y, 55)
        common.record(ctx, "pack_on_aim_line", alignment)
        common.record(ctx, "shot", {"control": control, "through": through, "companion": actor, "target": target,
                                   "yaw": shot_yaw, "pitch": pitch})
        box = alignment["bbox"]
        ctx.require("aim_crosses_rear_pack", plate_at_center(box, pack.width, pack.height),
                    f"crosshair {(x, y)}, amber bounds {box}")
        for label, shot in (("control", control), ("through", through)):
            weapon, count = shot["clip_before"]
            ctx.require(f"{label}_one_live_round", weapon == "zombie_colt" and shot["clip_after"] == (weapon, count - 1), str(shot))
            ctx.require(f"{label}_zombie_hit", shot["zombie_before"] == _companion_tiers.ZOMBIE_HEALTH
                        and shot["zombie_after"] < shot["zombie_before"], str(shot))
        ctx.require("shot_did_not_hurt_companions", through["companions_after"] == through["companions_before"], str(through))


def walk_through(ctx, short):
    stand, yaw = COLLISION_LANES[short]
    actor = offset(stand, yaw, 72)
    with ctx.step("walk_through"):
        ctx.send("spawn_zombie_at {} {} {}".format(*offset(stand, yaw, -40, 48)))
        stage(ctx, 0, offset(stand, yaw, -56))
        camera_at(ctx, stand, yaw, 0)
        ctx.refocus()
        ctx.input.press("w", 1.7)
        control = oracles.parse_vec(ctx.probe("players")["origin"])
        time.sleep(0.7)  # let the player's velocity decay before resetting the stand
        stage(ctx, 0, actor)
        ctx.send(f"face_companions {yaw}")
        start = camera_at(ctx, stand, yaw, 0)
        before = ctx.probe("companions")["c0"]
        ctx.capture("walk_before")
        ctx.refocus()
        ctx.input.press("w", 1.7)
        end = oracles.parse_vec(ctx.probe("players")["origin"])
        after = ctx.probe("companions")["c0"]
        ctx.capture("walk_after")
        angle = math.radians(yaw)

        def along(pos):
            return (pos[0] - actor[0]) * math.cos(angle) + (pos[1] - actor[1]) * math.sin(angle)

        past = along(end)
        lateral = -(end[0] - actor[0]) * math.sin(angle) + (end[1] - actor[1]) * math.cos(angle)
        common.record(ctx, "walk", {"start": start, "end": end, "companion": actor, "control_end": control,
                                     "past": round(past, 1), "control_past": round(along(control), 1),
                                     "lateral": round(lateral, 1)})
        ctx.require("walk_control_clears_lane", along(control) >= 24, f"{start} -> {control}, actor at {actor}")
        actual_actor = oracles.parse_vec(before.split("/")[1])
        ctx.require("walk_crossed_stationary_companion", before == after and actual_actor == actor
                    and math.dist(start, stand) <= 10 and past >= 24 and abs(lateral) <= 8,
                    f"{start} -> {end}; companion at {actual_actor}; {past:.1f}u past")


def open_squad(ctx, spots):
    """Wait for the hire button to reach the screen before the first real click."""
    common.open_station(ctx, "arsenal", spots=spots)
    rect = ctx.input.menu_item_rect(ctx.menu_rects, ctx.window, spots["arsenal"].menu, "btn_companion_hire")
    region = (round(rect.x0), round(rect.y0), round(rect.x1 - rect.x0), round(rect.y1 - rect.y0))
    # On Verrückt the Station can report open during the end of the intro.
    # Preserve the actual button and never double-click a delayed purchase.
    common.settle(ctx, region, strict=False)
    button = common.capture_region_image(ctx, "hire_button", region)
    variance = region_variance(button)
    common.record(ctx, "hire_button_variance", round(variance, 1))
    ctx.require("hire_button_drawn", variance > 5.0, f"button variance {variance:.1f}")


def run(ctx, short: str) -> None:
    plan = _matrix.PLANS[short]
    spots = plan.stations
    with ctx.step("hire_squad"):
        _matrix.require_companions_gate(ctx, plan, "1")
        common.arrange_solo(ctx, points=visuals.FUNDS, freeze=short != "sumpf")
        if short == "sumpf":
            ctx.wait_event("GAUNTLET_EVENT", "PREP_PHASE_START", since=ctx.start_cursor, map=plan.map_name)
        elif short == "asylum":
            # STATION_OPEN can arrive while the introduction still owns input.
            ctx.wait_event("BZ_EVENT", "ROUND_START", since=ctx.tail.map_cursor(), timeout_s=120)
        open_squad(ctx, spots)
        for _ in range(visuals.SQUAD):
            event = common.click_item(ctx, "arsenal", "btn_companion_hire", "hire", spots=spots)
            ctx.require("hired", (event.fields.get("status"), event.fields.get("cost")) ==
                        ("ok", str(visuals.HIRE_PRICE)), event.raw)
        common.close_station(ctx)
        squad = visuals.parse_companions(ctx.probe("companions"))
        ctx.require("map_bodies", tuple(c.model for c in squad) == visuals.MODELS[short], str(squad))

    gates = [capture_fog]
    if short in COLLISION_LANES:
        gates += [shoot_through, walk_through]
    # Complete the independent gates and retain their evidence on the same boot.
    failures = []
    for gate in gates:
        try:
            gate(ctx, short)
        except ScenarioFailure as exc:
            failures.append(str(exc))
    if failures:
        raise ScenarioFailure(" | ".join(failures))
