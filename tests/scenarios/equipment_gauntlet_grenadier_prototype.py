"""Nightly: Grenadier fills every carried grenade type to its doubled cap on arrival."""

import _equipment as equipment
from _equipment import MOLOTOV, OWNER

SCENARIO = equipment.throw_scenario(
    "grenadier_prototype", "prototype", "Grenadier holds double of each carried grenade type",
    ("gauntlet_bz_gear", f"{OWNER}=mo:1"), ("gauntlet_bz_perks", f"{OWNER}=-|-|gr"),
)
POOLS = (("molotov", MOLOTOV, 8),)


def run(ctx) -> None:
    with ctx.step("arrive"):
        equipment.arrive(ctx)
    with ctx.step("doubled"):
        for pool, weapon, cap in POOLS:
            total = equipment.grenade_total(ctx, pool, weapon)
            ctx.require(f"{pool}_doubled", total == cap, f"{total} of {cap}: {ctx.probe('weapons')}")
