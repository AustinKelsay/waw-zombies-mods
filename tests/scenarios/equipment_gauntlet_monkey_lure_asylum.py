"""Nightly (#398): carried Monkey Bombs are thrown on nazi_zombie_asylum and lure the round's zombies. RUN ON THE RIG."""

import _equipment as equipment

SCENARIO = equipment.lure_scenario("asylum")


def run(ctx) -> None:
    equipment.run_lure(ctx, "asylum")
