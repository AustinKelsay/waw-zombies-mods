"""Grenadier: Perk Station buy, 8 frags, real throws, and the +4 refill on a real round start (#133).

Arrange: invulnerable host, AI pinned, the spawn loadout's frags.
Act: buy Grenadier with real F + click, throw five with the real grenade key, then let the round 1
zombies come, knife them, and wait for the real round 2 start.
Assert: clip 4 + reserve 4 after the buy, each throw costs one and the reserve empties first, and
half of 8 (4) comes back at the round start on top of the three left.

No frag is thrown after the fifth, so the count before the refill cannot move while the round ends.
Throwing the rest, and an empty pool, is covered offline. Max Ammo arrives as a real powerup only by
chance; if it does, its own refill event is accepted.
"""

import math
import time

import _common as common
import _grenadier as gren
from waw_harness import oracles
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="grenadier_capacity",
    title="Grenadier: Station buy, 8 frags, real throws, +4 frags on a real round start",
    map_name="nazi_zombie_factory",
    tiers=("nightly",),
    dvars=common.ENHANCED_DVARS,
    launch_cmd="+map",
    fresh_boot=True,
    timeout_s=420.0,
)

SPOT = common.FACTORY_OPEN_FLOOR
ROUND_TIMEOUT_S = 240.0
KNIFE_RANGE = 90.0


def run(ctx) -> None:
    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=gren.FUNDS)
        clip, reserve = gren.wait_spawn_frags(ctx)
        ctx.require("stock_frags_before", clip <= 4 and reserve == 0, f"{clip}+{reserve}")

    with ctx.step("act_buy"):
        cursor = ctx.tail.cursor()
        gren.buy(ctx)
        ctx.wait_event("BZ_EVENT", "GRENADIER_REFILL", since=cursor, timeout_s=3.0, pool="frag", reason="apply")
        ctx.require("eight_frags", gren.frags(ctx) == (4, 4), str(gren.frags(ctx)))
        ctx.capture("grenadier_owned")

    with ctx.step("act_throw_five"):
        for _ in range(5):
            gren.throw_at_feet(ctx, SPOT)  # a press inside the fuse throws the live frag back
        ctx.require("three_left_in_the_clip", gren.frags(ctx) == (3, 0), str(gren.frags(ctx)))

    with ctx.step("act_clear_round_one"):
        cursor = ctx.tail.cursor()
        ctx.send("freeze_ai 0")
        started = None
        deadline = time.monotonic() + ROUND_TIMEOUT_S
        while started is None and time.monotonic() < deadline:
            near = [z for z in oracles.parse_ai(ctx.probe("ai")) if math.hypot(z.x - SPOT[0], z.y - SPOT[1]) < KNIFE_RANGE]
            if near:
                z = min(near, key=lambda z: math.hypot(z.x - SPOT[0], z.y - SPOT[1]))
                yaw = math.degrees(math.atan2(z.y - SPOT[1], z.x - SPOT[0]))
                ctx.send("teleport {} {} {} {:.0f} 0".format(*SPOT, yaw))
                ctx.refocus()
                ctx.input.press("v", 0.1)
            time.sleep(0.5)
            ctx.tail.poll()
            started = ctx.tail.first_since(cursor, "BZ_EVENT", "ROUND_START", round="2")
        ctx.require("round_two_started", started is not None, "round 1 did not end in time")

    with ctx.step("assert_refill"):
        refill = ctx.wait_event("BZ_EVENT", "GRENADIER_REFILL", since=cursor, timeout_s=5.0, pool="frag", reason="round")
        # Nothing is thrown after the fifth, so only a Max Ammo can have changed the three left.
        max_ammo = ctx.tail.first_since(cursor, "BZ_EVENT", "GRENADIER_REFILL", pool="frag", reason="max_ammo")
        expected = 7 if max_ammo is None or max_ammo.offset > refill.offset else 8
        ctx.require("half_capacity_refilled", refill.fields.get("total") == str(expected), refill.raw)
        held = sum(gren.frags(ctx))
        ctx.require("held_matches_event", held == (expected if max_ammo is None else 8), str(held))
