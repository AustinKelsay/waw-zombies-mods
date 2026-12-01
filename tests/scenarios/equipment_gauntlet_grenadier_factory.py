"""Nightly: Grenadier fills every carried grenade type to its doubled cap on arrival."""

import _equipment as equipment
from _equipment import CLUSTER, MONKEY, OWNER

SCENARIO = equipment.throw_scenario(
    "grenadier_factory", "factory", "Grenadier holds double of each carried grenade type",
    ("gauntlet_bz_gear", f"{OWNER}=mk:1,cl:1"), ("gauntlet_bz_perks", f"{OWNER}=-|-|gr"), ("gauntlet_bz_perm", f"{OWNER}=-|pc|knife"),
)
POOLS = (("monkey", MONKEY, 6), ("cluster", CLUSTER, 8))


def run(ctx) -> None:
    with ctx.step("arrive"):
        equipment.arrive(ctx)
    with ctx.step("doubled"):
        for pool, weapon, cap in POOLS:
            total = equipment.grenade_total(ctx, pool, weapon)
            ctx.require(f"{pool}_doubled", total == cap, f"{total} of {cap}: {ctx.probe('weapons')}")
