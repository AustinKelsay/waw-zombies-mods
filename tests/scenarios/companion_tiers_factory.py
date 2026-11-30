"""Every Companion weapon tier hurts zombies on nazi_zombie_factory (#115)."""

import _companion_tiers

SCENARIO = _companion_tiers.scenario("factory")


def run(ctx) -> None:
    _companion_tiers.run(ctx, "factory")
