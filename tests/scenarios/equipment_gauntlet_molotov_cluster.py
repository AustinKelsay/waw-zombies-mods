"""Nightly: carried Molotovs and Cluster Grenades are held with their counts on Nacht and go off."""

import time

import _equipment as equipment
from _equipment import CLUSTER, MOLOTOV, OWNER

SCENARIO = equipment.throw_scenario(
    "molotov_cluster", "prototype", "Carried Molotovs and Cluster Grenades are thrown and go off",
    ("gauntlet_bz_gear", f"{OWNER}=mo:3,cl:3"), ("gauntlet_bz_perm", f"{OWNER}=-|pc|knife"),
)


def run(ctx) -> None:
    with ctx.step("arrive"):
        equipment.arrive(ctx, "mo:3", "cl:3")
        held = equipment.clips(ctx)
        ctx.require("counts", (held.get(MOLOTOV), held.get(CLUSTER)) == (3, 3), str(held))
        # A Molotov burns the zombie to death, and stock has no drop counter before the first round (no
        # zombies exist in Prep in play). Rolling a drop far away sets the counter.
        ctx.send("roll_drops 1 4000 4000 1")
        time.sleep(1.5)
    with ctx.step("throw_molotov"):
        equipment.throw(ctx, "prototype", MOLOTOV, hurts=True)
    with ctx.step("throw_cluster"):
        cursor = equipment.throw(ctx, "prototype", CLUSTER, hurts=True)
        event = ctx.wait_event("BZ_EVENT", "PAP_CLUSTER_DETONATE", since=cursor, timeout_s=10.0)
        ctx.require("cluster_hit", int(event.fields.get("hits", "0")) > 0, event.raw)
