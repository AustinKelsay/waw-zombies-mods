"""Walk stock routes in an isolated Stage, using the bridge for aim and readback."""

import math
import time

import _common as common
import _matrix
import _world_state as world
from waw_harness.capture import read_png
from waw_harness.scenarios import Scenario, ScenarioFailure


def scenario(short, order, start_round):
    plan = _matrix.PLANS[short]
    # These routes measure stock Prep. Bargain Bin rolls a 30-second timer and has its own scenarios.
    dvars = dict(world.run_dvars(1, 2, order, ("gauntlet_test_directive", "none")))
    dvars.update(gauntlet_start_round=str(start_round), gauntlet_target_round=str(start_round + 4),
                 gauntlet_total_rounds=str(start_round - 1), gauntlet_player_points="")
    return Scenario(
        id=f"station_progression_{short}",
        title=f"Walk from spawn to Pack-a-Punch on {plan.map_name} with seeded route funds",
        map_name=plan.map_name,
        dvars=tuple(dvars.items()),
        launch_cmd="+map",
        fresh_boot=True,
        timeout_s=360,
        render_timeout_s=0.0,
    )


def start_prep(ctx, plan, floor, funds):
    """Check the Stage's Points Floor, then seed the route's price through the test seam.

    ``floor`` is the live Points Floor for the Stage's start round (``get_points_floor``:
    100 x round, clamped to 500-2,000). The scenario does not rely on it for funds: it
    arranges ``funds`` with ``points`` (``_bzt_agent.gsc``) so the route is affordable.
    """
    prep = ctx.wait_event("GAUNTLET_EVENT", "PREP_PHASE_START", since=0, map=plan.map_name)
    ctx.require("stock_prep_duration", prep.fields["duration"] == "45", prep.raw)
    ctx.wait_build_parity(timeout_s=45)
    ctx.send("invuln 1")
    ctx.send("freeze_ai 1")
    _matrix.require_station_spawns(ctx, plan)
    ctx.require("points_floor", world.score(ctx) == floor, f"expected Points Floor {floor}")
    ctx.send(f"points {funds}")
    ctx.require("route_funds_seeded", world.score(ctx) == funds, f"expected {funds}")
    return prep


def origin(ctx):
    return tuple(int(component) for component in ctx.probe("players")["origin"].split(","))


def stopped_origin(ctx):
    """Don't treat the last movement sample before braking as a Use position."""
    deadline = time.monotonic() + 4
    last, since = None, None
    while time.monotonic() < deadline:
        player = ctx.probe("players")
        point = tuple(map(int, player["origin"].split(",")))
        now = int(player["pose_t_ms"])
        if point != last:
            last, since = point, now
        elif now - since >= 100:
            return point
        time.sleep(0.05)
    ctx.capture("walk_did_not_stop")
    ctx.fail(f"Still moving at {last} after releasing W")


def walk(ctx, *waypoints, tolerance=20, settle=False):
    """Reach each waypoint with W; the bridge only aims and reads the player's position."""
    # Estimate movement per wall second from the previous hold so a slow engine
    # still gets enough input time without overshooting tight landings.
    speed = 110.0
    position = stopped_origin if settle else origin
    px, py, z = position(ctx)
    for x, y, floor in waypoints:
        for _ in range(16):
            dx, dy = x - px, y - py
            distance = math.hypot(dx, dy)
            if distance <= tolerance:
                break
            yaw = round(math.degrees(math.atan2(dy, dx)))
            ctx.send(f"face {yaw}")
            hold_s = min(4.0, max(0.1, (distance - tolerance / 2) / speed))
            ctx.input.press("w", duration_s=hold_s)
            time.sleep(0.18)
            nx, ny, z = position(ctx)
            observed = math.hypot(nx - px, ny - py) / hold_s
            speed = max(30.0, min(195.0, (speed + observed) / 2))
            px, py = nx, ny
        if math.hypot(x - px, y - py) > tolerance:
            ctx.capture("walk_blocked")
            ctx.fail(f"Could not walk to {(x, y, floor)} from {(px, py, z)}")
        ctx.require("walked_to_floor", floor is None or abs(z - floor) <= 14, str((px, py, z)))
        ctx.evidence.steps[-1].data.setdefault("waypoints", []).append(
            {"target": [x, y, floor], "reached": [px, py, z]}
        )


def buy_blocker(ctx, target, yaw):
    """Buy the stock blocker from foot, and check its trigger and exact charge."""
    key = world.target_key(target)
    ctx.require("blocker_starts_closed", world.is_closed(world.closed_keys(ctx.probe("world")), key), str(key))
    before = world.score(ctx)
    ctx.send(f"face {yaw}")
    ctx.refocus()
    ctx.capture(f"blocker_{key[1]}_{key[2]}_approach")
    ctx.input.press("f", duration_s=1.3)
    time.sleep(0.5)
    after = world.score(ctx)
    if before - after != target.cost:
        ctx.capture("blocker_purchase_failed")
    ctx.require("blocker_exact_debit", before - after == target.cost, f"{key}: {before} -> {after}")
    ctx.require("blocker_opened", not world.is_closed(world.closed_keys(ctx.probe("world")), key), str(key))


def visit(ctx, spot, *, yaw=None):
    """Open with the real held Use and wait for the drawn panel before sending Escape."""
    station, menu = spot.station, spot.menu
    ctx.send(f"face {spot.yaw if yaw is None else yaw} 14")
    time.sleep(0.75)
    ctx.capture(f"{station}_approach")
    rect = ctx.input.menu_item_rect(ctx.menu_rects, ctx.window, menu, f"btn_{station}_close")
    region = (round(rect.x0), round(rect.y0), round(rect.x1 - rect.x0), round(rect.y1 - rect.y0))
    before = read_png(ctx.capture(f"{station}_close_control", region=region).path)
    cursor = ctx.tail.cursor()
    ctx.refocus()
    opened = ctx.input.hold_until(
        "f",
        lambda: (ctx.tail.poll(), ctx.tail.first_since(cursor, "BZ_EVENT", "STATION_OPEN", station=station))[1],
        max_s=4.0,
    )
    if opened is None:
        opened = ctx.wait_event("BZ_EVENT", "STATION_OPEN", since=cursor, timeout_s=2.0, station=station)
    ctx.require("opened_by_use", (opened.fields["menu"], opened.fields["source"]) == (menu, "ui"), opened.raw)
    # STATION_OPEN records the server request. Escape before the client draws its panel can pause the game.
    ctx.wait_region_change(region, before, timeout_s=6.0, min_changed=0.65)
    ctx.capture(f"{station}_menu")
    try:
        common.close_station(ctx)
    except ScenarioFailure:
        ctx.capture(f"{station}_close_timeout")
        raise
    return opened
