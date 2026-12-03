"""Live Companion pack acceptance on nazi_zombie_sumpf."""

import _companion_pack_gates

SCENARIO = _companion_pack_gates.scenario("sumpf")


def run(ctx) -> None:
    _companion_pack_gates.run(ctx, "sumpf")
