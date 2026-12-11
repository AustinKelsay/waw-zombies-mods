"""The Wonder-tier Companion shows the Ray Gun flash and impact on nazi_zombie_asylum (#390)."""

import _companion_raygun

SCENARIO = _companion_raygun.scenario("asylum")


def run(ctx) -> None:
    _companion_raygun.run(ctx, "asylum")
