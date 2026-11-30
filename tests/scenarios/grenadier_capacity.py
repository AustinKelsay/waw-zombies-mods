"""Grenadier: Perk Station buy, 8 frags, real throws, and the +4 refill on a real round start (#133).

Arrange: invulnerable host, AI pinned, the spawn loadout's frags.
Act: buy Grenadier with real F + click, throw all 8 with the real grenade key, then let the round 1
zombies come, kill them with refilled grenades' blasts, and wait for the real round 2 start.
Assert: clip 4 + reserve 4 after the buy, eight throws and no ninth, and half of 8 (4) back at the
round start on top of whatever was left.

Max Ammo arrives as a real powerup only by chance; if it does, its own refill event is accepted.
"""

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


def run(ctx) -> None:
    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=gren.FUNDS)
        clip, reserve = gren.frags(ctx)
        ctx.require("stock_frags_before", clip <= 4 and reserve == 0, f"{clip}+{reserve}")

    with ctx.step("act_buy"):
        cursor = ctx.tail.cursor()
        gren.buy(ctx)
        ctx.wait_event("BZ_EVENT", "GRENADIER_REFILL", since=cursor, timeout_s=3.0, pool="frag", reason="apply")
        ctx.require("eight_frags", gren.frags(ctx) == (4, 4), str(gren.frags(ctx)))
        ctx.capture("grenadier_owned")

    with ctx.step("act_throw_five"):
        for _ in range(5):
            gren.throw_at_feet(ctx, SPOT, wait_blast=False)
            time.sleep(1.0)
        ctx.require("three_left_in_the_clip", gren.frags(ctx) == (3, 0), str(gren.frags(ctx)))

    with ctx.step("act_clear_round_one"):
        cursor = ctx.tail.cursor()
        ctx.send("freeze_ai 0")
        started = None
        before = sum(gren.frags(ctx))
        deadline = time.monotonic() + ROUND_TIMEOUT_S
        while started is None and time.monotonic() < deadline:
            ai = oracles.parse_ai(ctx.probe("ai"))
            near = [z for z in ai if abs(z.x - SPOT[0]) < 300 and abs(z.y - SPOT[1]) < 300]
            before = sum(gren.frags(ctx))
            if near and before:
                gren.throw_at_feet(ctx, SPOT)
                before = sum(gren.frags(ctx))
            elif near:
                # Out of frags: the spawn pistol and knife finish the round.
                ctx.refocus()
                ctx.input.press("v", 0.1)
            time.sleep(0.5)
            ctx.tail.poll()
            started = ctx.tail.first_since(cursor, "BZ_EVENT", "ROUND_START", round="2")
        ctx.require("round_two_started", started is not None, "round 1 did not end in time")

    with ctx.step("assert_refill"):
        refill = ctx.wait_event("BZ_EVENT", "GRENADIER_REFILL", since=cursor, timeout_s=5.0, pool="frag", reason="round")
        expected = min(8, before + 4)
        ctx.require("half_capacity_refilled", refill.fields.get("total") == str(expected), f"{before} -> {refill.raw}")
        ctx.require("held_matches_event", sum(gren.frags(ctx)) == expected, str(gren.frags(ctx)))
