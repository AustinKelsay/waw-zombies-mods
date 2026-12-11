"""Stock Juggernog Tier 1 and Tier 2 through real Use, on the two powered map types."""
from __future__ import annotations

import math
import time

import _common as common
import _roguelite as rl
import _world_state as world
from waw_harness.scenarios import Scenario

FUNDS = 20000
FACTORY_STAND = (671, -1464, 93, 90)
# Hut entrances and the outer blocker that leads to them (SW, NE, NW, SE).
HUT_DOORS = (
    ((7968, -1043, -619), (9533, 260, -606)),
    ((11320, 3299, -599), (10701, 1355, -608)),
    ((8315, 3028, -603), (9554, 1270, -626)),
    ((12236, -1083, -584), (10732, 272, -607)),
)


def scenario(short: str, mode: str) -> Scenario:
    return Scenario(
        id=f"stock_tier2_{mode}_{short}",
        title=f"Stock Juggernog Tier 1 then Tier 2 on {short} ({mode})",
        map_name=f"nazi_zombie_{short}",
        tiers=("nightly",),
        dvars=common.ENHANCED_DVARS if mode == "enhanced" else rl.roguelite_dvars(short),
        launch_cmd="+map",
        fresh_boot=True,
        timeout_s=480.0,
        render_timeout_s=0.0 if short == "sumpf" else None,
    )


def stock(ctx, label: str):
    info = ctx.probe("stock_jugg")
    common.record(ctx, label, info)
    ctx.require("stock_machine_present", info.get("origin", "-") != "-", str(info))
    return info


def position(info):
    return tuple(map(int, info["origin"].split(",")))


def open_double_door(ctx, door, label):
    # A bought Shi No Numa double-door trigger disappears.
    state = ctx.probe("world")
    for d in common.oracles.parse_debris_list(state["ddoor_list"]):
        if abs(d.x - door[0]) <= 4 and abs(d.y - door[1]) <= 4:
            world.open_blocker(ctx, world.Target("ddoor", door, d.cost), label)
            return True
    return False


def power_on(ctx, short):
    if short in ("factory", "asylum"):
        world.flip_power(ctx, world.PLANS[short])
        # Verrueckt powers its machines about 6 s after the switch (stock juggernog_on).
        deadline = time.monotonic() + 20
        while ctx.probe("stock_jugg").get("powered") != "1" and time.monotonic() < deadline:
            time.sleep(1)
        return
    # The first outer gate actually rolls/relocates vending machines. The first
    # inner hut can swap Juggernog for Speed Cola, and the lottery animation
    # delays the power notification by 4.5 game seconds. Follow live trigger
    # positions, not the unrandomized map fixture.
    open_double_door(ctx, HUT_DOORS[0][1], "initial_outer_gate")
    for attempt in range(4):
        info = stock(ctx, f"juggernog_location_{attempt}")
        if info["powered"] == "1":
            return
        origin = position(info)
        hut, outer = min(HUT_DOORS, key=lambda pair: math.hypot(pair[0][0] - origin[0], pair[0][1] - origin[1]))
        open_double_door(ctx, outer, f"outer_gate_{attempt}")
        opened = open_double_door(ctx, hut, f"juggernog_hut_{attempt}")
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            info = ctx.probe("stock_jugg")
            if info["powered"] == "1":
                return
            time.sleep(1)
        ctx.require("hut_lottery_progress", opened, f"still unpowered after opening hut: {info}")
    ctx.require("juggernog_hut_powered", False, "opened all candidate Juggernog huts without power")


def native_juggernog(ctx):
    """If a native buy has begun, wait for the bottle and the Tier 1 state sync."""
    def owned(perks):
        return "specialty_armorvest" in perks.get("stock", "").split(",")

    bottle = "zombie_perk_bottle_jugg" in ctx.probe("weapons").get("weapons", "").split(",")
    # Read ownership after inventory: the drink can finish between the probes.
    perks = ctx.probe("perks")
    if not bottle and not owned(perks):
        return None
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if owned(perks) and "juggernog" in perks.get("t1", "").split(","):
            return perks
        time.sleep(0.5)
        perks = ctx.probe("perks")
    ctx.require("native_drink_complete", False, str(perks))


def run(ctx, short):
    with ctx.step("arrange_and_power"):
        common.arrange_solo(ctx, points=FUNDS)
        info = stock(ctx, "before_power")
        ctx.require("stock_unpowered", info["powered"] == "0", str(info))
        power_on(ctx, short)
        powered = stock(ctx, "after_power")
        ctx.require("stock_powered", powered["powered"] == "1", str(powered))

    with ctx.step("buy_stock_tier1"):
        known = (FACTORY_STAND,) if short == "factory" else ()
        stands = world.stands_around(position(powered), known)
        before = world.score(ctx)
        for stand in stands:
            # A previous stand may have started a native drink without its
            # score/HUD update appearing yet. Never send another Use until
            # we know that the native perk is not already being purchased.
            perks = native_juggernog(ctx)
            if perks is not None:
                break
            x, y, z, yaw = stand
            ctx.send(f"teleport {x} {y} {z} {yaw} 5")
            time.sleep(0.7)
            perks = native_juggernog(ctx)
            if perks is not None:
                break
            ctx.refocus()
            ctx.input.press("f", 1.3)
            time.sleep(1.0)
            perks = native_juggernog(ctx)
            if perks is not None:
                break
        else:
            ctx.require("native_tier1_owned", False, "no stand bought stock Juggernog")
        ctx.require("tier1_without_tier2", "juggernog" in perks.get("t1", "").split(",") and
                    "juggernog" not in perks.get("t2", "").split(","), str(perks))
        native_debit = before - world.score(ctx)
        if short != "factory":
            # #356: on Shi No Numa the perk can register before stock's score/HUD debit; poll about 2 s.
            deadline = time.monotonic() + 2.0
            while native_debit < 2500 and time.monotonic() < deadline:
                time.sleep(0.25)
                native_debit = before - world.score(ctx)
        common.record(ctx, "native_tier1_purchase", {"player": ctx.probe("stock_jugg")["player"], "debit": native_debit, "perks": perks})
        ctx.require("native_tier1_debit", native_debit == 2500 if short == "factory" else native_debit >= 2500,
                    str(native_debit))
        ctx.capture("tier1_owned")

    with ctx.step("buy_stock_tier2"):
        info = stock(ctx, "tier2_offer")
        if "Juggernog II [5000]" not in info.get("prompt", ""):
            # A native trigger can also be used from its side. Find the mod's
            # shared facing/line-of-sight prompt without making another purchase.
            for x, y, z, yaw in stands:
                ctx.send(f"teleport {x} {y} {z} {yaw} 5")
                time.sleep(0.7)
                info = stock(ctx, "tier2_approach")
                if "Juggernog II [5000]" in info.get("prompt", ""):
                    break
        ctx.require("tier2_price_hint", "Juggernog II [5000]" in info.get("prompt", ""), str(info))
        ctx.capture("tier2_offer")
        before_t2 = world.score(ctx)
        gun = rl.held_gun(ctx)
        cursor = ctx.tail.cursor()
        ctx.refocus()
        ctx.input.press("f", 0.3)
        buy = ctx.wait_event("GAUNTLET_EVENT", "ROGUELITE_BUY", since=cursor, timeout_s=10,
                             perk="juggernog", category="perk_t2", machine="stock")
        ctx.require("tier2_purchase", buy.fields["status"] == "ok" and buy.fields["cost"] == "5000", buy.raw)
        # #394: the machine's own Juggernog bottle first, then Juggernog II and the same gun.
        rl.follow_drink(ctx, short, "juggernog", cursor, gun, "tier2")
        ctx.require("tier2_exact_debit", world.score(ctx) == before_t2 - 5000, str(before_t2))
        perks = ctx.probe("perks")
        ctx.require("tier2_owned", "juggernog" in perks.get("t2", "").split(","), str(perks))
        ctx.require("no_repeat_offer", stock(ctx, "after_tier2").get("prompt") == "-", "Tier 2 already owned")
        ctx.capture("tier2_owned")
        ctx.require("no_script_errors", not ctx.tail.fatal_errors(0), str(ctx.tail.fatal_errors(0)))
