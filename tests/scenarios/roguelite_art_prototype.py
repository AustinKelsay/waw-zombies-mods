"""Compare every playable Perk Machine at the same distance and light on Nacht."""

import time

import _common as common
import _roguelite as rl
import bz_vending_reskin as vending

# Survey mode precaches the entire playable pool. The generic fallback is atlas-only in this review.
SCENARIO = rl.scenario("art", "prototype", ("gauntlet_test_roguelite_spots", "all"))


def run(ctx) -> None:
    with ctx.step("arrange"):
        ctx.wait_event("GAUNTLET_EVENT", "STAGE_INIT", since=0, timeout_s=30, map=SCENARIO.map_name)
        common.arrange_solo(ctx, points=50000)
        common.stand_at(ctx, (-40, 250, 1), 0, 9)
    for spec in vending.VENDING_MACHINE_SPECS:
        if spec.perk_id == vending.GENERIC_PERK_ID:
            continue
        name = vending.vending_xmodel_name(spec.perk_id)
        with ctx.step(name):
            # Front points down -Y in the stock model's local axes.
            ctx.send(f"show_model {name} 60 250 1 270")
            time.sleep(0.7)
            ctx.capture(name)
            ctx.send("show_model clear")
