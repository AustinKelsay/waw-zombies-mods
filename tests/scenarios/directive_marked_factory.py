"""#428. A real player kill of the extra Elite in round 8 on Der Riese."""

import _directive as dv
import _elite_director as ed

SCENARIO = dv.stage_scenario("marked", "factory", "marked", start=8, prep=20)


def run(ctx):
    with ctx.step("early_elite"):
        prep = dv.check_stage(ctx, "marked")
        ed.arrange(ctx, ed.DER_RIESE)
        plan = ed.wait_plan(ctx, prep.offset, 8)
        ed.check_plan(ctx, plan, count=1, mode="gauntlet")
        ctx.send("fill_powerup_cap")
        ed.wait_promotions(ctx, ed.DER_RIESE, prep.offset, 8, 1)
        ctx.capture("marked_elite")
    with ctx.step("elite_bounty"):
        rewards = ed.kill_elites(ctx, ed.DER_RIESE, ctx.tail.cursor())
        ctx.require("player_kill_pays_400", len(rewards) == 1 and rewards[0].fields["points"] == "400"
                    and rewards[0].fields["killer_kind"] == "player", str([e.raw for e in rewards]))
