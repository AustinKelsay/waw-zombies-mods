"""Nightly (#398): carried Monkey Bombs are thrown on nazi_zombie_prototype and lure the round's zombies. RUN ON THE RIG."""

import _equipment as equipment

SCENARIO = equipment.lure_scenario("prototype")


def run(ctx) -> None:
    equipment.run_lure(ctx, "prototype")
