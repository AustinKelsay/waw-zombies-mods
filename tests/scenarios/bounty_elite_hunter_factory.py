"""A Marked Elite in round eight counts once toward Elite Hunter even with a separate kill bonus."""
from dataclasses import replace

import _directive as dv
import _elite_director as ed

SCENARIO = replace(dv.stage_scenario("elite_hunter", "factory", "marked", start=8, prep=20,
                                    extra=(("gauntlet_test_bounty", "elite_hunter"),)),
                   id="bounty_elite_hunter_factory")


def run(ctx):
    with ctx.step("early_elite"):
        prep = dv.check_stage(ctx, "marked")
        ed.arrange(ctx, ed.DER_RIESE)
        plan = ed.wait_plan(ctx, prep.offset, 8)
        ed.check_plan(ctx, plan, count=1, mode="gauntlet")
        ctx.send("fill_powerup_cap")
        ed.wait_promotions(ctx, ed.DER_RIESE, prep.offset, 8, 1)
    with ctx.step("single_credit"):
        rewards = ed.kill_elites(ctx, ed.DER_RIESE, ctx.tail.cursor())
        ctx.require("player_kill", len(rewards) == 1 and rewards[0].fields["points"] == "400"
                    and rewards[0].fields["killer_kind"] == "player", str([e.raw for e in rewards]))
        probe = ctx.probe("bounty")
        ctx.require("one_elite", probe["id"] == "elite_hunter" and probe["progress"] == "1", str(probe))
        ctx.require("counter", "BOUNTY 1/3 ELITES" in ctx.probe("hud")["status"], str(probe))
        ctx.capture("elite_progress")
