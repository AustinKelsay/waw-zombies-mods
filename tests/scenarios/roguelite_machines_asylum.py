"""Gauntlet Roguelite on nazi_zombie_asylum: no Perk Station, 3 rolled Perk Machines, Tier 1 + Tier 2 by real Use (see _roguelite.py)."""

import _roguelite as rl

SCENARIO = rl.scenario("machines", "asylum")


def run(ctx) -> None:
    rl.run_machines(ctx, "asylum")
