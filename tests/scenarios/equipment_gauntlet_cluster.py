"""Nightly: carried Cluster Grenades are held with their count on Der Riese and hit a zombie."""

import _equipment as equipment
from _equipment import CLUSTER, OWNER

SCENARIO = equipment.throw_scenario(
    "cluster", "factory", "A carried Cluster Grenade is thrown and goes off",
    ("gauntlet_bz_gear", f"{OWNER}=cl:3"), ("gauntlet_bz_perm", f"{OWNER}=-|pc|knife"),
)


def run(ctx) -> None:
    with ctx.step("arrive"):
        equipment.arrive(ctx, "cl:3")
        held = equipment.clips(ctx)
        ctx.require("count", held.get(CLUSTER) == 3, str(held))
    with ctx.step("throw"):
        cursor = equipment.throw(ctx, "factory", CLUSTER, hurts=True)
        event = ctx.wait_event("BZ_EVENT", "PAP_CLUSTER_DETONATE", since=cursor, timeout_s=10.0)
        ctx.require("cluster_hit", int(event.fields.get("hits", "0")) > 0, event.raw)
