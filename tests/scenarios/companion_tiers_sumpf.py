"""Every Companion weapon tier hurts zombies on nazi_zombie_sumpf (#115)."""

import _companion_tiers

SCENARIO = _companion_tiers.scenario("sumpf")


def run(ctx) -> None:
    _companion_tiers.run(ctx, "sumpf")
