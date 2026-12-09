"""Titan health regen on prototype; see _titan_regen."""

import _titan_regen

SCENARIO = _titan_regen.scenario("prototype")


def run(ctx) -> None:
    _titan_regen.run(ctx, "prototype")
