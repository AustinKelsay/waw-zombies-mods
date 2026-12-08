"""Titan health regen on sumpf; see _titan_regen."""

import _titan_regen

SCENARIO = _titan_regen.scenario("sumpf")


def run(ctx) -> None:
    _titan_regen.run(ctx, "sumpf")
