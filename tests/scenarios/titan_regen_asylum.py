"""Titan health regen on asylum; see _titan_regen."""

import _titan_regen

SCENARIO = _titan_regen.scenario("asylum")


def run(ctx) -> None:
    _titan_regen.run(ctx, "asylum")
