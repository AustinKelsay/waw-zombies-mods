"""Complete Close Quarters through ordinary player kills, with Double Points active for the payout."""
from dataclasses import replace
import time

import _common as common
import _directive as dv
import _elite as el
import _pack_leader as pl

SCENARIO = replace(dv.stage_scenario("close_quarters", "factory", "blitz", prep=110,
                                   extra=(("gauntlet_test_bounty", "close_quarters"),)),
                   id="bounty_close_quarters_factory")


def run(ctx):
    with ctx.step("shared_goal"):
        dv.check_stage(ctx, "blitz")
        common.arrange_solo(ctx, points=10000)
        start = ctx.probe("bounty")
        ctx.require("solo_target", start["id"] == "close_quarters" and start["target"] == "15", str(start))
        pl.stand(ctx, el.FLOOR, el.KNIFE_YAW)
        ctx.send("fill_powerup_cap")
        cursor = ctx.tail.cursor()
    with ctx.step("melee_kills"):
        count = 0
        doubled = False
        for _ in range(30):
            if count == 14 and not doubled:
                status = ctx.probe("hud")["status"]
                ctx.require("last_kill_token", "BOUNTY 14/15 MELEE KILLS" in status, status)
                pl.grab_powerup(ctx, "double_points")
                doubled = True
            ctx.send("spawn_zombie_at {} {} {} target0 1".format(*el.KNIFE_TARGET))
            ctx.send("freeze_ai 1")
            pl.stand(ctx, el.FLOOR, el.KNIFE_YAW)
            ctx.refocus()
            ctx.input.press("v", 0.15)
            time.sleep(1.1)
            probe = ctx.probe("bounty")
            progress = int(probe["progress"])
            ctx.require("one_per_kill", count <= progress <= count + 1, str(probe))
            if progress == 2 and count != 2:
                ctx.require("progress_token", "BOUNTY 2/15 MELEE KILLS" in ctx.probe("hud")["status"], str(probe))
                ctx.capture("progress")
            count = progress
            if count == 15:
                break
        ctx.require("completed", count == 15, str(probe))
    with ctx.step("flat_reward"):
        done = ctx.wait_event("GAUNTLET_EVENT", "BOUNTY_COMPLETE", since=cursor)
        paid = ctx.tail.events_since(cursor, "GAUNTLET_EVENT", "BOUNTY_PAID")
        ctx.require("flat_reward", [p.fields["amount"] for p in paid] == ["1500"], str(paid))
        ctx.require("max_ammo", done.fields["ammo"] == "1", done.raw)
        ctx.require("done_token", "BOUNTY DONE +1500" in ctx.probe("hud")["status"], str(probe))
        ctx.capture("paid")
