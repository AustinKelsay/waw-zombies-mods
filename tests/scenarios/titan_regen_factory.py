"""Titan health regen on factory; see _titan_regen."""

import _titan_regen

SCENARIO = _titan_regen.scenario("factory")


def run(ctx) -> None:
    _titan_regen.run(ctx, "factory")
