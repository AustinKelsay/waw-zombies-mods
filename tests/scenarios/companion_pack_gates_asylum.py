"""Live Companion pack acceptance on nazi_zombie_asylum."""

import _companion_pack_gates

SCENARIO = _companion_pack_gates.scenario("asylum")


def run(ctx) -> None:
    _companion_pack_gates.run(ctx, "asylum")
