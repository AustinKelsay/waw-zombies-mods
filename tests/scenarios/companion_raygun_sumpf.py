"""The Wonder-tier Companion shows the Ray Gun flash and impact on nazi_zombie_sumpf (#390)."""

import _companion_raygun

SCENARIO = _companion_raygun.scenario("sumpf")


def run(ctx) -> None:
    _companion_raygun.run(ctx, "sumpf")
