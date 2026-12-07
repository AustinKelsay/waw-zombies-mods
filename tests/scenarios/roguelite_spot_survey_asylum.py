"""Gauntlet Roguelite placement survey on nazi_zombie_asylum: a Perk Machine on every candidate spot, photographed (see _roguelite.py)."""

import _roguelite as rl

SCENARIO = rl.scenario("spot_survey", "asylum", ("gauntlet_test_roguelite_spots", "all"))


def run(ctx) -> None:
    rl.run_survey(ctx, "asylum")
