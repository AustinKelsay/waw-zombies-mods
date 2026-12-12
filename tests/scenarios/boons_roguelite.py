"""Resume a saved offer in Roguelite and verify Survivor changes the real health cap."""
from dataclasses import replace
import time

import _common as common
import _directive as dv

SCENARIO = replace(
    dv.stage_scenario("boons", "factory", "", rogue=True, start=21, prep=45, stage=5, cycle=2,
                      extra=(("gauntlet_boons", "n_wavetest=1|1|0|0HEA"),)),
    id="boons_roguelite", title="Roguelite Prep restores an offer and applies Survivor",
)


def run(ctx):
    with ctx.step("resume_offer"):
        offer = ctx.wait_event("GAUNTLET_EVENT", "BOON", since=0, timeout_s=60, event="offer")
        ctx.require("saved_choices", offer.fields["offer"] == "0HEA", offer.raw)
        time.sleep(1.5)
        ctx.capture("boon_choices_roguelite")
        x, y, w, h = ctx.client_region()
        ctx.refocus()
        ctx.input.click(x + w // 2, y + round(h * 215 / 480))
        picked = ctx.wait_event("GAUNTLET_EVENT", "BOON", since=offer.offset, timeout_s=10, event="picked")
        ctx.require("selected_survivor", picked.fields["owned"] == "0H", picked.raw)
    with ctx.step("survivor_health"):
        state = ctx.probe("players")
        common.record(ctx, "survivor", state)
        ctx.require("survivor_max", state["maxhealth"] == state["health"] == "110", str(state))
