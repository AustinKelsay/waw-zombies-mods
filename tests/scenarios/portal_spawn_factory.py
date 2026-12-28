"""A Portal Grenade covering spawn warps a player once until they leave and re-enter."""

import math
from dataclasses import replace

import _common as common
import _pack_leader as pl
import pack_leader_kit_factory as kit

SCENARIO = replace(
    pl.scenario("portal_spawn_factory", "Stay inside a spawn portal, then exit and re-enter", timeout_s=180),
    tiers=(), explicit_only=True,
)


def position(event):
    return tuple(int(event.fields[axis]) for axis in "xyz")


def run(ctx):
    with ctx.step("throw_at_spawn"):
        common.arrange_solo(ctx, points=20000)
        common.buy_from_wall(ctx, "portal_grenade")
        kit.hold_weapon(ctx, kit.PORTAL)
        # Beside the upper platform, on the same floor as the solo warp destination.
        pl.stand(ctx, (120, 99, 1), 180)
        cursor = ctx.tail.cursor()
        opened = kit.fire_until(ctx, "SPECIAL_PORTAL_OPEN", cursor, "face 180 80", tries=1)
        center = position(opened)
        warp = ctx.wait_event("BZ_EVENT", "SPECIAL_PORTAL_TELEPORT", since=cursor, timeout_s=10)
        ctx.require("destination_in_portal", math.dist(center, position(warp)) <= 96, warp.raw)

    with ctx.step("stay_in_portal"):
        # Wait past the 1.5 s per-player lock in engine time.
        pl.wait_game_ms(ctx, 2200)
        player = pl.vec(ctx.probe("players")["origin"])
        ctx.require("still_inside", math.dist(center, player) <= 96, str(player))
        warps = ctx.tail.events_since(cursor, "BZ_EVENT", "SPECIAL_PORTAL_TELEPORT")
        common.record(ctx, "stationary", dict(center=center, player=player, warps=[e.raw for e in warps]))
        ctx.require("one_warp_while_inside", len(warps) == 1, str(len(warps)))

    with ctx.step("exit_and_return"):
        pl.stand(ctx, common.FACTORY_OPEN_FLOOR, 0)
        pl.wait_game_ms(ctx, 250)
        since = ctx.tail.cursor()
        ctx.send("teleport {} {} {} 0 0".format(*center))
        ctx.wait_event("BZ_EVENT", "SPECIAL_PORTAL_TELEPORT", since=since, timeout_s=10)
        ctx.require("two_entries", len(ctx.tail.events_since(cursor, "BZ_EVENT", "SPECIAL_PORTAL_TELEPORT")) == 2)
