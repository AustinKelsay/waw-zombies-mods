"""The Wonder-tier Companion shows the Ray Gun flash and impact on nazi_zombie_factory (#390)."""

import _companion_raygun

SCENARIO = _companion_raygun.scenario("factory")


def run(ctx) -> None:
    _companion_raygun.run(ctx, "factory")
