"""#268: Gauntlet Roguelite on Shi No Numa, start round 9: Shi No Numa now honours compute_next_dog_round,
so Hellhound Round 10 comes on schedule with one Pack Leader (8 x 1,045 = 8,360 solo), the Stage clears
on it, and Nacht has no Pack Leader after the Stage Transition (see ``_pack_leader_gauntlet``)."""

import _pack_leader_gauntlet as plg

SCENARIO = plg.scenario("sumpf", start_round=9, roguelite=True)


def run(ctx) -> None:
    plg.run(ctx, health="8360")  # 8 x stock round-10 zombie health 1,045
