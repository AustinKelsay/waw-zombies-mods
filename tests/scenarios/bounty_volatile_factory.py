"""A Volatile's death burst breaks Untouchable even when its attacker is gone."""

from dataclasses import replace

import _common as common
import _directive as dv
import _elite as elite
import elite_volatile_factory as volatile

SCENARIO = replace(
    dv.stage_scenario("volatile", "factory", "blitz", prep=12, extra=(("gauntlet_test_bounty", "untouchable"),)),
    id="bounty_volatile_factory",
    title="A Volatile hit forces another attempt at Untouchable on Der Riese",
)


def run(ctx):
    with ctx.step("place_volatile"):
        prep = dv.check_stage(ctx, "blitz")
        common.arrange_solo(ctx, points=500)
        ctx.wait_event("BZ_EVENT", "ROUND_START", since=prep.offset, timeout_s=120)
        ctx.send("fill_powerup_cap")
        volatile.force_volatile(ctx)
        spot = elite.ahead(volatile.FLOOR, volatile.BURST_YAW, volatile.BURST_RANGE)
        ctx.send("move_variant {} {} {} {} 1 270 hold".format(volatile.VOLATILE, *spot))
        bounty = ctx.probe("bounty")
        ctx.require("eligible", bounty["token"] == "BOUNTY 0/1 HITLESS ROUND", str(bounty))

    with ctx.step("take_burst"):
        before = int(ctx.probe("players")["health"])
        cursor = ctx.tail.cursor()
        ctx.send("invuln 0")
        try:
            volatile.shoot_until_dead(ctx, spot, volatile.BURST_YAW)
            burst = ctx.wait_event("BZ_EVENT", "VARIANT", since=cursor, event="burst", timeout_s=20)
            after = int(ctx.probe("players")["health"])
        finally:
            ctx.send("invuln 1")
        ctx.require("burst_hit_player", burst.fields.get("players") == "1", burst.raw)
        ctx.require("burst_damage", before - after == 40, f"{before} -> {after}")
        bounty = ctx.probe("bounty")
        ctx.capture("after_burst")
        ctx.require("retry_next_round", bounty["token"] == "BOUNTY HIT - RETRY NEXT ROUND", str(bounty))
        ctx.require("retry_visible", bounty["token"] in ctx.probe("hud")["status"])
        ctx.require("clean_console", not ctx.tail.fatal_errors(0))
