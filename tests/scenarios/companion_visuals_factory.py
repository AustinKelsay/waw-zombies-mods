"""Companion squad visual capture on nazi_zombie_factory (#117)."""

import _companion_visuals

SCENARIO = _companion_visuals.scenario("factory")


def run(ctx) -> None:
    _companion_visuals.run(ctx, "factory")
