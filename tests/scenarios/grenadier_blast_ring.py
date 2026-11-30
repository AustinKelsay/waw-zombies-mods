"""Grenadier: the owner's frag reaches 2r; a stock frag does not (#133).

Control: a frozen zombie at 380u (stock radius 256, doubled radius 512) keeps its health through one
real frag thrown at the player's own feet. Act: buy Grenadier with real F + click and throw again.
Assert: GRENADIER_BLAST reports radius 256, ring 512 and a ring hit, and the zombie lost health or
died. The exact 2x on zombies inside the stock radius is a co-op / high-round check: a round 1
zombie dies to the stock hit alone.
"""

import _common as common
import _grenadier as gren
from waw_harness import oracles
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="grenadier_blast_ring",
    title="Grenadier: frag ring damage at 380u, none before the buy",
    map_name="nazi_zombie_factory",
    tiers=("nightly",),
    dvars=common.ENHANCED_DVARS,
    launch_cmd="+map",
    fresh_boot=True,
    timeout_s=180.0,
)

STAND = common.FACTORY_OPEN_FLOOR
ZOMBIE_AT = (STAND[0], STAND[1] - 380, STAND[2])


def target(ctx):
    near = [z for z in oracles.parse_ai(ctx.probe("ai")) if abs(z.x - ZOMBIE_AT[0]) <= 16 and abs(z.y - ZOMBIE_AT[1]) <= 16]
    return near[0] if near else None


def run(ctx) -> None:
    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=gren.FUNDS)
        gren.wait_spawn_frags(ctx)
        ctx.send("spawn_zombie_at {} {} {}".format(*ZOMBIE_AT))
        placed = target(ctx)
        ctx.require("zombie_placed", placed is not None, str(ctx.probe("ai")))

    with ctx.step("control_stock_frag"):
        gren.throw_at_feet(ctx, STAND)
        after = target(ctx)
        ctx.require("out_of_stock_range", after is not None and after.health == placed.health, f"{placed} -> {after}")

    with ctx.step("act_buy"):
        ctx.send(f"points {gren.FUNDS}")
        gren.buy(ctx)

    with ctx.step("act_grenadier_frag"):
        cursor = ctx.tail.cursor()
        gren.throw_at_feet(ctx, STAND)
        blast = ctx.wait_event("BZ_EVENT", "GRENADIER_BLAST", since=cursor, timeout_s=4.0)
        common.record(ctx, "blast", blast.fields)
        ctx.require("radii", (blast.fields.get("radius"), blast.fields.get("ring_radius")) == ("256", "512"), blast.raw)
        ctx.require("ring_hit", int(blast.fields.get("ring_hits", "0")) >= 1, blast.raw)
        hit = target(ctx)
        ctx.require("zombie_hurt", hit is None or hit.health < placed.health, f"{placed} -> {hit}")
        ctx.capture("after_ring_hit")
