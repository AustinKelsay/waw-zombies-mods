"""Juggernog regen on asylum; see _jugg_regen."""

import _jugg_regen

SCENARIO = _jugg_regen.scenario("asylum")


def run(ctx) -> None:
    _jugg_regen.run(ctx, "asylum")
