"""Nightly (#398): carried Monkey Bombs are thrown on nazi_zombie_sumpf and lure the round's zombies. RUN ON THE RIG."""

import _equipment as equipment

SCENARIO = equipment.lure_scenario("sumpf")


def run(ctx) -> None:
    equipment.run_lure(ctx, "sumpf")
