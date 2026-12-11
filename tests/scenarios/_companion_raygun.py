"""The Wonder-tier Companion looks like a Ray Gun on one stock map (#390).

A Wonder Companion is staged on its calibrated firing lane (``_companion_tiers.FIRING_LANES``) beside the
player's camera, with a held target down the lane. Each logged shot's barrel and aim point are projected
into the frames: a Ray Gun shot lights the barrel and the impact green, and a negative control with combat
paused does not. Sound is not captured: the console only proves the Ray Gun aliases resolve.
"""

from __future__ import annotations

import math
import time

import _common as common
import _companion_tiers as tiers
import _matrix
from waw_harness import capture, oracles
from waw_harness.scenarios import Scenario, ScenarioFailure

WONDER_BUYS = (("hire", 5000), ("upgrade_1", 3000), ("upgrade_1", 5000), ("upgrade_1", 10000))
# The Companion stands this far down the lane and to the side of the camera, so its barrel and the target
# are both inside cg_fov 90.
COMPANION_AHEAD = 30
COMPANION_SIDE = 30
PITCH = 4
BURST = (56, 0.055)
# A pixel is "Ray Gun green" when green clearly leads and it is brighter than the paused control.
GREEN_MIN = 110
GREEN_LEAD = 40
GREEN_RISE = 40
# The flash sits on the barrel; the impact burst blooms around and behind the target's body (first rig
# run, Der Riese: up to 1,589 barrel and 5,132 impact pixels, against 0 and 22 in the paused control,
# where the 22 are a HUD ring beside the target).
BARREL_WINDOW = 28
IMPACT_WINDOW = 60
MIN_GREEN_PIXELS = 150
# Console lines that would mean a Ray Gun alias or effect did not resolve.
# Shi No Numa can still be in its intro with no zombie to place after the four quick purchases.
TARGET_WAIT_S = 60.0
MISSING = ("missing soundalias", "unknown sound", "couldn't find", "could not load", "cannot find")


def scenario(short: str) -> Scenario:
    plan = _matrix.PLANS[short]
    return Scenario(
        id=f"companion_raygun_{short}",
        title=f"Wonder-tier Companion shows the Ray Gun flash and impact on {plan.map_name}",
        map_name=plan.map_name,
        tiers=("nightly",),
        dvars=common.ENHANCED_DVARS + (("bz_test_companion_fire_log", "1"),),
        launch_cmd="+map",
        fresh_boot=True,
        timeout_s=300.0,
        render_timeout_s=0.0 if short == "sumpf" else None,
    )


def _world_vec(value: str) -> tuple[float, ...]:
    return tuple(float(component) for component in value.strip("()").split(","))


def _project(point, eye, yaw, pitch, image):
    """The Enhanced cg_fov 90 projection uses the engine's 4:3 reference width."""
    y, p = math.radians(yaw), math.radians(pitch)
    forward = (math.cos(p) * math.cos(y), math.cos(p) * math.sin(y), -math.sin(p))
    right = (math.sin(y), -math.cos(y), 0)
    up = (math.sin(p) * math.cos(y), math.sin(p) * math.sin(y), math.cos(p))
    delta = tuple(v - origin for v, origin in zip(point, eye))
    depth = sum(a * b for a, b in zip(delta, forward))
    if depth <= 1:
        return None
    focal = image.height * 2 / 3
    return (round(image.width / 2 + focal * sum(a * b for a, b in zip(delta, right)) / depth),
            round(image.height / 2 - focal * sum(a * b for a, b in zip(delta, up)) / depth))


def green_pixels(image, control, centre, window: int) -> int:
    """Ray Gun green pixels around ``centre`` that the paused control frame does not have."""
    if centre is None:
        return 0
    cx, cy = centre
    count = 0
    for y in range(max(0, cy - window), min(image.height, cy + window + 1)):
        for x in range(max(0, cx - window), min(image.width, cx + window + 1)):
            red, green, blue = image.pixel(x, y)[:3]
            if green >= GREEN_MIN and green - max(red, blue) >= GREEN_LEAD and green - control.pixel(x, y)[1] >= GREEN_RISE:
                count += 1
    return count


def _place_target(ctx, target) -> None:
    deadline = time.monotonic() + TARGET_WAIT_S
    while True:
        try:
            tiers._place(ctx, target, mode="firing_target")
            return
        except ScenarioFailure as exc:
            if "no_zombie" not in str(exc) or time.monotonic() > deadline:
                raise
            time.sleep(2.0)


def _lane(short: str):
    """Camera spot, its yaw down the lane, the Companion's spot and the target's spot."""
    (x, y, z), facing = tiers.FIRING_LANES[short]
    yaw = math.radians(facing)
    # _companion_tiers holds its target this way down the lane from the stand.
    down = (-math.cos(yaw), -math.sin(yaw))
    side = (-down[1], down[0])
    comp = (round(x + COMPANION_AHEAD * down[0] + COMPANION_SIDE * side[0]),
            round(y + COMPANION_AHEAD * down[1] + COMPANION_SIDE * side[1]), z)
    target = (round(x + tiers.TARGET_DISTANCE * down[0]), round(y + tiers.TARGET_DISTANCE * down[1]), z)
    view_yaw = round(math.degrees(math.atan2(down[1], down[0])))
    return (x, y, z), view_yaw, comp, target


def run(ctx, short: str) -> None:
    plan = _matrix.PLANS[short]
    camera, view_yaw, comp, target = _lane(short)
    with ctx.step("hire_wonder"):
        boot = ctx.tail.map_cursor()
        common.arrange_solo(ctx, points=tiers.FUNDS)
        for item, price in WONDER_BUYS:
            tiers._buy(ctx, item, price, plan.stations)

    with ctx.step("stage"):
        point = "stage_companion 0 {} {} {}".format(*comp)
        ctx.send(point)
        # Stand on the lane first: Shi No Numa only spawns zombies in the zones around the player.
        ctx.send("teleport {} {} {} {} {}".format(*camera, view_yaw, PITCH))
        _place_target(ctx, target)
        time.sleep(0.3)
        player = ctx.probe("players")
        eye = oracles.parse_vec(player["eye"])
        yaw, pitch = int(player["yaw"]), int(player["pitch"])
        control = capture.read_png(ctx.capture(f"{short}_raygun_control").path)
        negative = capture.read_png(ctx.capture(f"{short}_raygun_no_shots").path)

    with ctx.step("fire"):
        cursor = ctx.tail.cursor()
        ctx.send(f"{point} fire")
        first = ctx.wait_event("BZ_EVENT", "COMPANION_FIRE", since=cursor, timeout_s=15.0, held="ray_gun")
        frames = ctx.capture_burst(f"{short}_raygun", *BURST)
        ctx.send(point)
        ctx.tail.poll()
        shots = [e.fields for e in ctx.tail.events_since(cursor, "BZ_EVENT", "COMPANION_FIRE", held="ray_gun")]
        impacts = ctx.tail.events_since(cursor, "BZ_EVENT", "COMPANION_IMPACT", id=first.fields["id"])
        common.record(ctx, "shots", len(shots))
        common.record(ctx, "impacts", len(impacts))
        common.record(ctx, "shot_ms", [int(s["ms"]) for s in shots])
        ctx.require("shots_from_the_barrel", any(s["muzzle"] == "tag_flash" for s in shots), str(shots[:1]))
        gaps = [int(b["ms"]) - int(a["ms"]) for a, b in zip(shots, shots[1:])]
        ctx.require("ray_gun_shot_gap", tiers.RAY_GUN_SHOT_MS in gaps, str(gaps))
        ctx.require("impacts_logged", len(impacts) >= 1, str(len(impacts)))

    with ctx.step("assert_ray_gun_fx"):
        muzzles = {_project(_world_vec(s["muzzle_pos"]), eye, yaw, pitch, control) for s in shots}
        aims = {_project(_world_vec(s["aim_pos"]), eye, yaw, pitch, control) for s in shots}
        muzzles.discard(None)
        aims.discard(None)
        common.record(ctx, "projected", {"muzzles": sorted(muzzles), "aims": sorted(aims)})
        ctx.require("barrel_and_target_in_view", bool(muzzles) and bool(aims), "projected behind the camera")

        def best(image, points, window) -> int:
            return max((green_pixels(image, control, p, window) for p in points), default=0)

        quiet = (best(negative, muzzles, BARREL_WINDOW), best(negative, aims, IMPACT_WINDOW))
        common.record(ctx, "negative_control_green", {"barrel": quiet[0], "impact": quiet[1]})
        ctx.require("negative_control_is_not_green", max(quiet) < MIN_GREEN_PIXELS, str(quiet))
        flash = impact = (0, "")
        for frame in frames:
            image = capture.read_png(frame.path)
            flash = max(flash, (best(image, muzzles, BARREL_WINDOW), frame.label))
            impact = max(impact, (best(image, aims, IMPACT_WINDOW), frame.label))
        common.record(ctx, "ray_gun_flash", {"green": flash[0], "frame": flash[1]})
        common.record(ctx, "ray_gun_impact", {"green": impact[0], "frame": impact[1]})
        ctx.require("green_flash_at_the_barrel", flash[0] >= MIN_GREEN_PIXELS, str(flash))
        ctx.require("green_impact_at_the_target", impact[0] >= MIN_GREEN_PIXELS, str(impact))
        text = ctx.tail.slice(boot).lower()
        bad = [line for line in text.splitlines()
               if ("rgun" in line or "raygun" in line) and any(word in line for word in MISSING)]
        ctx.require("ray_gun_aliases_and_fx_resolve", not bad, str(bad[:3]))
