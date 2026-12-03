"""Live Companion pack acceptance on nazi_zombie_factory."""

import _companion_pack_gates

SCENARIO = _companion_pack_gates.scenario("factory")


def run(ctx) -> None:
    _companion_pack_gates.run(ctx, "factory")
