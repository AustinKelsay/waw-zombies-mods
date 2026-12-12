"""#427. Buy a discounted Roguelite perk on Shi No Numa during the shortened Prep Phase."""

import _common as common
import _directive as dv
import _roguelite as rogue

SCENARIO = dv.stage_scenario("bargain", "sumpf", "bargain_bin", rogue=True, prep=0)


def run(ctx):
    with ctx.step("short_prep"):
        prep = dv.check_stage(ctx, "bargain_bin")
        ctx.require("thirty_seconds", prep.fields["duration"] == "30", prep.raw)
        common.arrange_solo(ctx, points=dv.FUNDS)
    with ctx.step("discounted_machine"):
        _, machines = rogue.machines(ctx, SCENARIO.map_name)
        machine = next(m for m in machines if m["perk"] in rogue.STANDARD_PRICE)
        price = rogue.STANDARD_PRICE[machine["perk"]] * 3 // 4
        x, y, z, yaw = rogue.stand(machine, rogue.BUY_STAND_U)
        ctx.send(f"teleport {x} {y} {z} {yaw} 0")
        common.settle(ctx)
        ctx.capture("machine_prompt")
        buy = rogue.use_machine(ctx, machine)
        common.record(ctx, "machine_buy", buy.raw)
        ctx.require("charged_quote", buy.fields["status"] == "ok" and int(buy.fields["cost"]) == price
                    and int(buy.fields["score"]) == dv.FUNDS - price, buy.raw)
