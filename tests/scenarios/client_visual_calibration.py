"""Live red/green calibration of the #123 / #131 oracles on the host's own view.

The paired scenario (``coop_client_visuals``) needs a second licensed machine; this one proves
on any rig that its oracles tell good from bad against real engine frames:

- Hellhound gait: a real dog running the courtyard lane passes; the same dog xmodel sliding
  along it as an un-animated ``script_model`` (exactly the #123 bind-pose glide) fails.
- Elemental FX: real Acid and Cryo shots classify as acid / cryo; swapping them, or a view that
  drew nothing, fails the paired check.
"""

import math
import time

import _common as common
import _visuals as visuals
from waw_harness import oracles
from waw_harness.capture import read_png
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="client_visual_calibration",
    title="Gait and elemental FX oracles: green on real engine frames, red on a bind-pose glide and swapped FX",
    map_name="nazi_zombie_factory",
    tiers=("nightly",),
    dvars=common.ENHANCED_DVARS,
    launch_cmd="+map",
    fresh_boot=True,
    timeout_s=260.0,
)

BURSTS = 2
# The first spawn can spend over a second outside the lane on a software
# renderer. Keep recording past its entrance for both controls. The grader
# still needs three consecutive, fully visible silhouettes at the same spacing.
CALIBRATION_FRAMES = visuals.GAIT_FRAMES + 4


def finish_run(ctx, label, goal):
    """Let the live dog finish its path before teleporting it for another take.

    The frame burst ends as it leaves the picture. A second command can
    reuse the same goal while the actor is still running there. The end
    of the lane climbs a ramp, so check horizontal distance only.
    """
    track = []
    common.record(ctx, label + "_arrival", track)
    for _ in range(20):
        dog = ctx.probe("ai").get("dog")
        pos = oracles.parse_vec(dog.split("/")[0])[:2] if dog else None
        previous = track[-1] if track else None
        track.append(pos)
        if (pos is not None and previous is not None
                and math.dist(pos, goal[:2]) <= 32 and math.dist(previous, pos) <= 2):
            return
        time.sleep(0.1)
    ctx.fail(f"{label} did not settle at the end of the lane: {track}")


def burst(ctx, label: str, command: str, background):
    ctx.send(command)
    frames = ctx.capture_burst(label, CALIBRATION_FRAMES, visuals.GAIT_INTERVAL_S)
    check = visuals.grade_gait([(f.t_mono_start, read_png(f.path)) for f in frames], background)
    common.record(ctx, label, check.as_dict())
    return check


def shoot(ctx, element: str):
    """(baseline, peak frame) of a few real left-click shots."""
    weapon = visuals.ELEMENTS[element]
    ctx.send(f"give_weapon {weapon}")
    time.sleep(2.5)  # raise animation
    x, y, z = visuals.FX_STAND
    ctx.send(f"teleport {x} {y} {z} {visuals.yaw_to(visuals.FX_STAND, visuals.FX_TARGET)} 0")
    time.sleep(1.2)
    ctx.require(f"holding_{element}", ctx.probe("weapons").get("current") == weapon, weapon)
    baseline = read_png(ctx.capture(f"{element}_baseline").path)
    cursor = ctx.tail.cursor()
    cx, cy, w, h = ctx.client_region()
    frames = []
    for shot in range(visuals.FX_SHOTS):
        ctx.refocus()
        ctx.input.click(cx + w // 2, cy + h // 2)
        frames += [read_png(ctx.capture(f"{element}_shot{shot}_{i}").path) for i in range(visuals.FX_FRAMES_PER_SHOT)]
    ctx.wait_event("BZ_EVENT", visuals.ELEMENT_EVENT[element], since=cursor, timeout_s=3.0)
    time.sleep(visuals.FX_CLEAR_S)
    return baseline, visuals.peak_fx_frame(element, baseline, frames)


def run(ctx) -> None:
    lane = visuals.FACTORY_LANE
    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=500, freeze=False)
        time.sleep(visuals.INTRO_S)

    with ctx.step("gait_running_dog_is_green"):
        checks = []
        for camera, spot in (("host", lane.camera), ("observer", lane.observer_camera)):
            ctx.send("teleport {} {} {} {} {}".format(*spot))
            time.sleep(1.5)
            view = read_png(ctx.capture(f"lane_background_{camera}").path)
            for i in range(BURSTS):
                label = f"running_{camera}_{i}"
                checks.append(burst(ctx, label, lane.spawn_command(), view))
                finish_run(ctx, label, lane.goal)
        ctx.require("running_dog_animates", all(c.ok for c in checks), "; ".join(f"{c.score:.3f} {c.reason}" for c in checks))

    with ctx.step("gait_bind_pose_glide_is_red"):
        ctx.send("freeze_ai 1")
        ctx.send("spawn_dog_at -200 -900 1 0")  # park the live dog out of view
        glides = []
        for camera, spot in (("host", lane.camera), ("observer", lane.observer_camera)):
            ctx.send("teleport {} {} {} {} {}".format(*spot))
            time.sleep(1.5)
            view = read_png(ctx.capture(f"glide_background_{camera}").path)
            glides += [burst(ctx, f"glide_{camera}_{i}", lane.glide_command(), view) for i in range(BURSTS)]
        ctx.send("glide_dog_model 0 0 0 0 0 0 0 0")
        ctx.require("glide_was_graded", all(c.moved and c.changes for c in glides), "; ".join(c.reason for c in glides))
        ctx.require("bind_pose_glide_fails", not any(c.ok for c in glides), "; ".join(f"{c.score:.3f}" for c in glides))

    with ctx.step("elemental_fx"):
        acid, cryo = shoot(ctx, "acid"), shoot(ctx, "cryo")
        for element, good, bad in (("acid", acid, cryo), ("cryo", cryo, acid)):
            same = visuals.grade_fx(element, good, good)
            common.record(ctx, f"{element}_signature", same.as_dict())
            ctx.require(f"{element}_signature_matches", same.ok, same.reason)
            swapped = visuals.grade_fx(element, good, bad)
            ctx.require(f"{element}_swapped_client_fails", not swapped.ok, swapped.reason)
            missing = visuals.grade_fx(element, good, (good[0], good[0]))
            ctx.require(f"{element}_missing_client_fails", not missing.ok, missing.reason)
