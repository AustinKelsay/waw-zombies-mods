"""Gauntlet Roguelite live checks (Gauntlet ADR-0004). RUN ON THE RIG.

Each ``roguelite_machines_<map>`` boots one Stock Map as a Cycle 1 Stage in Gauntlet Roguelite
(Nacht as a fresh Run, the others as the matching Stage of a Run in progress, as ``_matrix.py``)
and checks:

- no Specialty Perk Station spawns, and the other Stations do;
- the roll (``ROGUELITE_PERKS``) names exactly 3 perks, at most one Apex Perk, and matches the
  3 ``ROGUELITE_MACHINE`` spawns, each on a known candidate spot in its own zone;
- on Verruckt and Der Riese (#392), real Use before the power is on refuses with
  ``status=no_power`` at no charge, under the stock "You must turn on the power first" prompt and a
  ``PERK MACHINES (no power)`` list, and the real power switch unlocks the machine;
- real Use (held F) in front of a Standard Perk's machine buys Tier 1, then Perk Tier 2, at the
  catalog prices, and the perk shows in ``probe perks``;
- a screenshot of every machine.

Each ``roguelite_spot_survey_<map>`` spawns a machine on every candidate spot
(``gauntlet_test_roguelite_spots all``) and photographs each one, for placement review.
"""

from __future__ import annotations

import math
import time

import _common as common
import _matrix
import _world_state as world
import living_stations
from _station_placement import capture_placement, photo_views
from waw_harness.scenarios import Scenario

FUNDS = 40000
# Worked-example Standard Perk prices from the README economy table; Perk Tier 2 is 2x.
STANDARD_PRICE = {"staminup": 2000, "mule_kick": 4000, "ap": 3000, "lightweight": 2500, "brawler": 2500}
APEX = ("double_ammo", "lightweight_heavy", "second_chance", "blast_shield", "grenadier", "lucky")
SPOTS = {
    "prototype": ("n_spawn_west", "n_spawn_south", "n_help_west", "n_upstairs_south", "n_upstairs_north"),
    "asylum": ("a_north_spawn", "a_upstairs_north", "a_upstairs_south", "a_west_hall"),
    "sumpf": ("s_hut_ground", "s_porch", "s_doctor_hut", "s_fishing_hut", "s_storage_hut"),
    "factory": ("f_courtyard", "f_garage", "f_thompson_room", "f_upstairs_west", "f_east_hall", "f_east_lab"),
}
OTHER_STATIONS = {
    "prototype": ["arsenal", "class", "pap"],
    "asylum": ["arsenal", "class", "pap"],
    "sumpf": ["arsenal", "class", "pap"],
    "factory": ["arsenal", "class"],
}
# Maps whose Roguelite machines wait on the stock power switch (#392); Nacht and Shi No Numa are always on.
POWERED_MAPS = ("asylum", "factory")
BUY_STAND_U = 44  # Use reaches 64 units from the machine origin
PHOTO_STAND_U = 90


def roguelite_dvars(short: str, *extra: tuple[str, str]) -> tuple[tuple[str, str], ...]:
    # The baseline price checks need a full-price Stage. Bargain Bin has its own real purchase scenario.
    return _matrix.gauntlet_dvars(short) + (("gauntlet_roguelite", "1"), ("gauntlet_test_directive", "none")) + tuple(extra)


def scenario(kind: str, short: str, *extra: tuple[str, str], tiers: tuple[str, ...] = ("nightly",)) -> Scenario:
    plan = _matrix.PLANS[short]
    return Scenario(
        id=f"roguelite_{kind}_{short}",
        title=f"Gauntlet Roguelite {kind.replace('_', ' ')} on {plan.map_name}",
        map_name=plan.map_name,
        tiers=tiers,
        dvars=roguelite_dvars(short, *extra),
        launch_cmd="+map",
        fresh_boot=True,
        timeout_s=540.0 if kind == "spot_survey" or short == "sumpf" else 300.0,
        render_timeout_s=150.0 if kind == "spot_survey" and short != "sumpf" else (0.0 if short == "sumpf" else None),
    )


def machines(ctx, map_name: str, cursor: int = 0) -> tuple[dict[str, str], list[dict[str, str]]]:
    roll = ctx.wait_event("GAUNTLET_EVENT", "ROGUELITE_PERKS", since=cursor, timeout_s=30.0, map=map_name)
    ctx.tail.poll()
    spawned = [dict(e.fields) for e in ctx.tail.events_since(cursor, "GAUNTLET_EVENT", "ROGUELITE_MACHINE", map=map_name)]
    common.record(ctx, "roll", dict(roll.fields))
    common.record(ctx, "machines", spawned)
    return dict(roll.fields), spawned


def stand(machine: dict[str, str], dist: float) -> tuple[int, int, int, int]:
    """A floor point ``dist`` units in front of the machine, facing it."""
    yaw = int(machine["yaw"])
    rad = math.radians(yaw)
    x = int(machine["x"]) + round(math.cos(rad) * dist)
    y = int(machine["y"]) + round(math.sin(rad) * dist)
    return x, y, int(machine["z"]) + 2, (yaw + 180) % 360


def photograph(ctx, machine: dict[str, str], label: str) -> None:
    x, y, z, yaw = stand(machine, PHOTO_STAND_U)
    ctx.send(f"teleport {x} {y} {z} {yaw} 0")
    time.sleep(0.6)
    common.settle(ctx)
    ctx.capture(label)


def use_machine(ctx, machine: dict[str, str]):
    """Stand in front of the machine, press real F once, return its ``ROGUELITE_BUY`` event."""
    x, y, z, yaw = stand(machine, BUY_STAND_U)
    ctx.send(f"teleport {x} {y} {z} {yaw} 0")
    time.sleep(0.5)
    cursor = ctx.tail.cursor()
    ctx.refocus()
    ctx.input.press("f", 0.3)
    return ctx.wait_event("GAUNTLET_EVENT", "ROGUELITE_BUY", since=cursor, timeout_s=6.0, perk=machine["perk"])


def require_no_perk_station(ctx, short: str) -> None:
    spawns = sorted(e.fields.get("station") for e in ctx.tail.events_since(0, "BZ_EVENT", "STATION_SPAWN"))
    ctx.require("no_perk_station", "perks" not in spawns, str(spawns))
    ctx.require("other_stations_spawned", spawns == OTHER_STATIONS[short], f"expected {OTHER_STATIONS[short]}, got {spawns}")


def require_wall_only(ctx, short: str) -> None:
    motion = ctx.probe("station_motion")
    common.record(ctx, "moving_parts", motion)
    ctx.require("room_hardware", motion.get("fixture") == living_stations.ROOM_VIEWS[short][0], str(motion))
    cabinet = {"perks_lamp", "perks_roll", "perks_travel", "sleeves", "dust", "far_dust", "tap", "flow", "pour"}
    ctx.require("no_orphaned_parts", cabinet.isdisjoint(motion), str(motion))


def require_roll(ctx, short: str, roll: dict[str, str], spawned: list[dict[str, str]]) -> list[str]:
    perks = roll.get("perks", "").split(",")
    ctx.require("three_perks", len(perks) == 3 and len(set(perks)) == 3, roll.get("perks", ""))
    ctx.require("at_most_one_apex", sum(p in APEX for p in perks) <= 1, roll.get("perks", ""))
    ctx.require("roll_matches_machines", [m["perk"] for m in spawned] == perks, str([m["perk"] for m in spawned]))
    spots = [m["spot"] for m in spawned]
    ctx.require("roll_names_the_spots", roll.get("spots", "").split(",") == spots, roll.get("spots", ""))
    ctx.require("known_spots", all(s in SPOTS[short] for s in spots), str(spots))
    ctx.require("distinct_zones", len({m["zone"] for m in spawned}) == 3, str([m["zone"] for m in spawned]))
    ctx.require("models", all(m["model"] in (f"bz_vending_{m['perk']}", "bz_vending_generic") for m in spawned), str(spawned))
    return perks


def rack_pose_ok(row: str, action: str) -> bool:
    """Check first/last facing, intermediate poses, stroke and return to the fixed bracket."""
    try:
        start, end, turns, peak, moving, travel = map(int, row.split(","))
    except ValueError:
        return False
    if action == "off":
        return min(start, end) >= 199 and turns == peak == 0
    if action == "open":
        return start >= 199 and end <= 1 and turns >= 5 and peak == 0
    if max(start, end) > 1 or turns or travel:
        return False
    if action == "vend":
        # One pitch of 7.6 units plus a 0.2-unit overshoot, in tenths of a unit.
        return 75 <= peak <= 79 and 6 <= moving <= 18
    return action == "ready" and peak == 0


def require_racks(ctx, trace, machines, action: str, *, customer: str = "") -> None:
    poses = ctx.wait_trace(trace)
    for machine in machines:
        spot = machine["spot"]
        expected = "ready" if customer and customer != spot else action
        ctx.require(f"{spot}_{expected}", rack_pose_ok(poses.get(spot, ""), expected), str(poses))


def refuse_before_power(ctx, machine: dict[str, str]) -> None:
    """#392: before the switch, a fresh Use is refused with status=no_power and costs nothing."""
    score = int(ctx.probe("hud")["score"])
    refused = use_machine(ctx, machine)
    ctx.capture(f"{machine['perk']}_before_power")
    ctx.require("no_power_refused", (refused.fields.get("category"), refused.fields.get("status")) == ("perk", "no_power"),
                refused.raw)
    ctx.require("no_power_free", refused.fields.get("cost") == "0", refused.raw)
    ctx.require("no_power_no_debit", int(ctx.probe("hud")["score"]) == score, "")
    perks = ctx.probe("perks")
    ctx.require("no_power_not_owned", machine["perk"] not in perks.get("t1", "").split(","), str(perks))
    time.sleep(0.8)  # past the 0.75 s Use cooldown


# #394: maps that load the stock perk bottles; a buy there drinks first (Nacht keeps cha_ching and the blur).
DRINK_MAPS = ("asylum", "sumpf", "factory")
# The stock bottle each Standard Perk machine drinks (bz_get_perk_bottle).
BOTTLE = {"staminup": "doubletap", "mule_kick": "sleight", "ap": "revive", "lightweight": "revive", "brawler": "doubletap",
          "juggernog": "jugg"}


def held_gun(ctx) -> str:
    return ctx.probe("weapons").get("current", "")


def wait_current(ctx, gun: str, timeout_s: float = 4.0) -> dict[str, str]:
    """``probe weapons`` once ``gun`` is in hand (its raise takes a moment), or at the timeout."""
    deadline = time.monotonic() + timeout_s
    weapons = ctx.probe("weapons")
    while weapons.get("current") != gun and time.monotonic() < deadline:
        time.sleep(0.25)
        weapons = ctx.probe("weapons")
    return weapons


def follow_drink(ctx, short: str, perk: str, since: int, gun: str, label: str, *, watch_rack: bool = False):
    """On a bottle map, the drink plays (frame), applies the perk and returns the held gun; on Nacht, none."""
    if short not in DRINK_MAPS:
        time.sleep(0.5)
        ctx.tail.poll()
        ctx.require(f"{label}_no_drink", ctx.tail.first_since(since, "GAUNTLET_EVENT", "PERK_DRINK") is None, "Nacht drank")
        ctx.require(f"{label}_no_bottle", not any("perk_bottle" in w for w in ctx.probe("weapons").get("weapons", "").split(",")), "")
        return
    time.sleep(1.0)  # past the held gun's drop, inside the bottle's raise (2.1-2.8 s): the drink
    trace = ctx.start_trace("vend", 80) if watch_rack else None
    # Probe both before the (slow) frame capture, while the bottle is still up.
    weapons = ctx.probe("weapons")
    perks = ctx.probe("perks")
    ctx.capture_burst(f"{label}_drink", 4, 0.5)  # the gun's drop, then the bottle
    common.record(ctx, f"{label}_mid_drink", weapons)
    ctx.require(f"{label}_bottle_in_hand", f"zombie_perk_bottle_{BOTTLE[perk]}" in weapons.get("weapons", "").split(","), str(weapons))
    ctx.require(f"{label}_held_until_drunk", perk not in perks.get("t1" if label.endswith("1") else "t2", "").split(","), str(perks))
    drink = ctx.wait_event("GAUNTLET_EVENT", "PERK_DRINK", since=since, timeout_s=12.0, perk=perk)
    common.record(ctx, f"{label}_drink_event", dict(drink.fields))
    ctx.require(f"{label}_drink_applied", (drink.fields.get("result"), drink.fields.get("bottle")) ==
                ("applied", f"zombie_perk_bottle_{BOTTLE[perk]}"), drink.raw)
    after = wait_current(ctx, gun)
    ctx.require(f"{label}_gun_restored", after.get("current") == gun, f"{gun} -> {after}")
    ctx.require(f"{label}_bottle_gone", "perk_bottle" not in after.get("weapons", ""), str(after))
    ctx.capture(f"{label}_after_drink")
    return trace


def buy_tiers(ctx, machine: dict[str, str], *, racks=()) -> None:
    perk = machine["perk"]
    short = machine.get("map", "").removeprefix("nazi_zombie_")
    score = int(ctx.probe("hud")["score"])
    gun = held_gun(ctx)

    def buy(label: str):
        # Nacht delivers immediately. Elsewhere the stroke waits until the hand is empty.
        since = ctx.tail.cursor()
        early = ctx.start_trace("vend", 50) if racks and short not in DRINK_MAPS else None
        purchase = use_machine(ctx, machine)
        late = follow_drink(ctx, short, perk, since, gun, label, watch_rack=bool(racks))
        if racks:
            require_racks(ctx, early or late, racks, "vend", customer=machine["spot"])
        return purchase

    first = buy("tier1")
    ctx.capture(f"{perk}_after_tier1")
    ctx.require("tier1_ok", (first.fields.get("category"), first.fields.get("status")) == ("perk", "ok"), first.raw)
    price = STANDARD_PRICE[perk]
    ctx.require("tier1_price", first.fields.get("cost") == str(price), first.raw)
    after = int(ctx.probe("hud")["score"])
    ctx.require("tier1_debit", after == score - price, f"{score} -> {after}")
    perks = ctx.probe("perks")
    ctx.require("tier1_owned", perk in perks.get("t1", "").split(","), str(perks))
    time.sleep(0.6)
    second = buy("tier2")
    ctx.require("tier2_ok", (second.fields.get("category"), second.fields.get("status")) == ("perk_t2", "ok"), second.raw)
    ctx.require("tier2_price", second.fields.get("cost") == str(2 * price), second.raw)
    perks = ctx.probe("perks")
    ctx.require("tier2_owned", perk in perks.get("t2", "").split(","), str(perks))
    ctx.require("tier2_debit", int(ctx.probe("hud")["score"]) == after - 2 * price, "")
    ctx.capture(f"{perk}_after_tier2")


def arrange_room(ctx) -> None:
    # Watch the fade in the empty hut. Waiting out Prep first can leave the
    # camera looking into a crowd on Shi No Numa, even with invulnerability.
    common.arrange_solo(ctx, points=FUNDS, freeze=False)
    cursor = ctx.tail.map_cursor()
    living_stations.require_lit_room(ctx)
    ctx.wait_event("BZ_EVENT", "ROUND_START", since=cursor, timeout_s=180.0)
    ctx.send("freeze_ai 1")


def run_machines(ctx, short: str) -> None:
    plan = _matrix.PLANS[short]
    with ctx.step("arrange_roguelite_stage"):
        stage = ctx.wait_event("GAUNTLET_EVENT", "STAGE_INIT", since=0, timeout_s=30.0, map=plan.map_name)
        common.record(ctx, "stage_init", dict(stage.fields))
        roll, spawned = machines(ctx, plan.map_name)
        arrange_room(ctx)
    with ctx.step("assert_no_perk_station_and_three_machines"):
        require_no_perk_station(ctx, short)
        require_wall_only(ctx, short)
        require_roll(ctx, short, roll, spawned)
        ctx.capture("roguelite_hud")
    with ctx.step("photograph_machines"):
        for m in spawned:
            photograph(ctx, m, f"machine_{m['spot']}_{m['perk']}")
    with ctx.step("buy_tier1_then_tier2"):
        standard = [m for m in spawned if m["perk"] in STANDARD_PRICE]
        ctx.require("a_standard_perk_machine", bool(standard), str(spawned))
        if short in POWERED_MAPS:
            living_stations.require_room_supply(ctx, short, False)
            refused = ctx.start_trace("vend", 50)
            refuse_before_power(ctx, standard[0])
            require_racks(ctx, refused, spawned, "off")
            turning = world.flip_power(ctx, world.PLANS[short], trace=("vend", 80))
            require_racks(ctx, turning, spawned, "open")
            living_stations.require_room_supply(ctx, short, True)
        buy_tiers(ctx, standard[0], racks=spawned)
    with ctx.step("no_script_errors"):
        living_stations.check_station_audio(ctx)
        errors = ctx.tail.fatal_errors(0)
        ctx.require("no_script_errors", not errors, "; ".join(errors[:3]))


def run_survey(ctx, short: str) -> None:
    plan = _matrix.PLANS[short]
    with ctx.step("arrange_survey"):
        ctx.wait_event("GAUNTLET_EVENT", "STAGE_INIT", since=0, timeout_s=30.0, map=plan.map_name)
        roll, spawned = machines(ctx, plan.map_name)
        arrange_room(ctx)
        rejected = [dict(e.fields) for e in ctx.tail.events_since(0, "GAUNTLET_EVENT", "ROGUELITE_SPOT_REJECTED")]
        common.record(ctx, "rejected", rejected)
    with ctx.step("room_with_all_machines"):
        # Occupy even the optional bay beside the fitting. An obstructed
        # fan, lamp, downpipe or gauge must fail the same camera check.
        require_no_perk_station(ctx, short)
        require_wall_only(ctx, short)
        living_stations.film_room(ctx, short, roguelite=True)
        living_stations.check_station_audio(ctx)
    with ctx.step("photograph_every_spot"):
        for m in spawned:
            x, y, z, yaw = (int(m[axis]) for axis in ("x", "y", "z", "yaw"))
            scan = ctx.send(f"wallscan {x} {y} {z}").probe_fields()
            common.record(ctx, m["spot"], scan)
            dists = [int(d) for d in scan["walls"].split(",")]
            for label, dist, angle in photo_views(yaw, dists, 125):
                rad = math.radians(angle)
                px, py = x + round(math.cos(rad) * dist), y + round(math.sin(rad) * dist)
                ctx.send(f"teleport {px} {py} {z + 2} {(angle + 180) % 360} 0")
                time.sleep(0.6)
                capture_placement(ctx, f"spot_{m['spot']}_{label}")
    with ctx.step("assert_every_spot_usable"):
        ctx.require("every_spot_spawned", sorted(m["spot"] for m in spawned) == sorted(SPOTS[short]),
                    f"spawned {[m['spot'] for m in spawned]}, rejected {rejected}")
        ctx.require("no_spot_rejected", not rejected, str(rejected))
        ctx.require("all_walls_flush", all(13 <= int(m["wall"]) <= 17 for m in spawned),
                    str([(m["spot"], m["wall"]) for m in spawned]))
        common.record(ctx, "walls", [(m["spot"], m["wall"], m["yaw"]) for m in spawned])
        errors = ctx.tail.fatal_errors(0)
        ctx.require("no_script_errors", not errors, "; ".join(errors[:3]))
