"""Companion squad visual capture on nazi_zombie_asylum (#117)."""

import _companion_visuals

SCENARIO = _companion_visuals.scenario("asylum")


def run(ctx) -> None:
    _companion_visuals.run(ctx, "asylum")
