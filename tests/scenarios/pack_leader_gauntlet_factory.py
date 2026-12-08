"""#268: Zombie Gauntlet on Der Riese, start round 16: the rescheduled Hellhound Round 17 brings one Pack
Leader (8 x 2,030 = 16,240 solo), the Stage clears on it, and Nacht has no Pack Leader after the Stage
Transition (see ``_pack_leader_gauntlet``)."""

import _pack_leader_gauntlet as plg

SCENARIO = plg.scenario("factory", start_round=16, roguelite=False)


def run(ctx) -> None:
    plg.run(ctx, health="16240")  # 8 x stock round-17 zombie health 2,030
