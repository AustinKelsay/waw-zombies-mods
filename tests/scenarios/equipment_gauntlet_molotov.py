"""Nightly: carried Molotovs are held with their count on Nacht and burn a zombie."""

import time

import _equipment as equipment
from _equipment import MOLOTOV, OWNER

SCENARIO = equipment.throw_scenario("molotov", "prototype", "A carried Molotov is thrown and burns", ("gauntlet_bz_gear", f"{OWNER}=mo:3"))


def run(ctx) -> None:
    with ctx.step("arrive"):
        equipment.arrive(ctx, "mo:3")
        held = equipment.clips(ctx)
        ctx.require("count", held.get(MOLOTOV) == 3, str(held))
        # On Nacht a spawned test zombie dies by itself within about 4 s, and stock has no drop counter
        # before the first round (no zombies exist in Prep in play). Rolling a drop far away sets it.
        ctx.send("roll_drops 1 4000 4000 1")
        time.sleep(1.5)
    with ctx.step("throw"):
        equipment.throw(ctx, "prototype", MOLOTOV, hurts=True)
