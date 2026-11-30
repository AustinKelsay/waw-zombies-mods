"""Every Companion weapon tier hurts zombies on nazi_zombie_prototype (#115)."""

import _companion_tiers

SCENARIO = _companion_tiers.scenario("prototype")


def run(ctx) -> None:
    _companion_tiers.run(ctx, "prototype")
