"""Nightly: a carried Bouncing Betty goes off on nazi_zombie_asylum, so the map's own mine script runs."""

import _equipment as equipment

SCENARIO = equipment.mine_scenario("asylum")


def run(ctx) -> None:
    equipment.run_mine(ctx, "asylum")
