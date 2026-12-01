"""Nightly: carried Monkey Bombs are thrown on Der Riese, so the map's own throw watcher runs."""

import _equipment as equipment
from _equipment import MONKEY, OWNER

SCENARIO = equipment.throw_scenario("monkey", "factory", "A carried Monkey Bomb is thrown and goes off", ("gauntlet_bz_gear", f"{OWNER}=mk:2"))


def run(ctx) -> None:
    with ctx.step("arrive"):
        equipment.arrive(ctx, "mk:2")
    with ctx.step("throw"):
        equipment.throw(ctx, "factory", MONKEY, hurts=True)
