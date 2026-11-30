"""Companion squad visual capture on nazi_zombie_sumpf (#117)."""

import _companion_visuals

SCENARIO = _companion_visuals.scenario("sumpf")


def run(ctx) -> None:
    _companion_visuals.run(ctx, "sumpf")
