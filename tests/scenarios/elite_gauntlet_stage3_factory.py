"""#361: Elites in Gauntlet Roguelite Stage 3 on Der Riese (Base Zombies ADR-0015, #106, operator decision 2).

Boots Der Riese as Cycle 1 Stage 3 of a Roguelite Run in progress at the default Stage 3 band (rounds 13-18). The
Stage's first round, 13, is an ordinary round (the Run's Hellhound Round is scheduled after it), and it plans and
promotes one Brute (4 x 1,389 = 5,556 solo) with its line at lane y 150, under the Gauntlet badge.
"""

import _common as common
import _elite_director as ed
import _pack_leader as pl

SCENARIO = ed.gauntlet_scenario(
    "elite_gauntlet_stage3_factory",
    "Gauntlet Roguelite Stage 3 on Der Riese: round 13 promotes one Brute with its HUD line under the badge (#361)",
    ed.DER_RIESE,
    cycle=1,
    stage=3,
    start_round=13,
    target_round=18,
    roguelite=True,
    timeout_s=1200.0,
)

SOLO_ROUND_13_HEALTH = 5556  # 4 x stock round-13 zombie health 1,389


def run(ctx) -> None:
    floor = ed.DER_RIESE
    with ctx.step("arrange"):
        setup = ctx.wait_event("GAUNTLET_EVENT", "HIGH_ROUND_APPLIED", since=0, timeout_s=60)
        common.record(ctx, "high_round", setup.raw)
        ctx.require("stage_3_starts_at_round_13", setup.fields.get("start_round") == "13", setup.raw)
        ctx.require("round_13_is_ordinary", setup.fields.get("next_dog_round") != "13", setup.raw)
        stage = ctx.wait_event("GAUNTLET_EVENT", "STAGE_INIT", since=0, timeout_s=60)
        ctx.require("stage_3", stage.fields.get("stage") == "3", stage.raw)
        common.record(ctx, "stage", stage.raw)
        ed.arrange(ctx, floor)

    with ctx.step("round_13_plans_and_promotes"):
        ctx.send("fill_powerup_cap")
        plan = ed.wait_plan(ctx, ctx.tail.map_cursor(), 13, timeout_s=60.0)
        ed.check_plan(ctx, plan, count=1, mode="gauntlet")
        promotes = ed.wait_promotions(ctx, floor, plan.offset, 13, 1)
        ed.check_promotions(ctx, promotes, health=SOLO_ROUND_13_HEALTH, plan=plan)
        ed.check_readable(ctx, plan.offset, floor, 1, gauntlet=True)
        ed.let_in(ctx)
        ed.capture_elite(ctx, floor, "stage_3_brute")
        pl.no_missing_assets(ctx)
        errors = ctx.tail.fatal_errors(0)
        ctx.require("no_script_errors", not errors, "; ".join(errors[:3]))
