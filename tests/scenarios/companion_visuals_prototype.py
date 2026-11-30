"""Companion squad visual capture on nazi_zombie_prototype (#117)."""

import _companion_visuals

SCENARIO = _companion_visuals.scenario("prototype")


def run(ctx) -> None:
    _companion_visuals.run(ctx, "prototype")
