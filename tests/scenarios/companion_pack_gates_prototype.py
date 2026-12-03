"""Live Companion pack acceptance on nazi_zombie_prototype."""

import _companion_pack_gates

SCENARIO = _companion_pack_gates.scenario("prototype")


def run(ctx) -> None:
    _companion_pack_gates.run(ctx, "prototype")
