"""Spend a round from the reserve and magazine before buying Tier I on Nacht."""

import _common as common
import _elite as elite
import _matrix
import _pack_leader as pack
from pap_perks_gauntlet_carryover import reserves
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="pap_refill_prototype",
    title="Pack-a-Punch refills the starting Colt without replacing it on Nacht",
    map_name="nazi_zombie_prototype",
    tiers=("nightly",),
    dvars=common.ENHANCED_DVARS,
    launch_cmd="+map",
    fresh_boot=True,
)


def ammo(ctx):
    weapons = ctx.probe("weapons")
    gun = "zombie_colt"
    ctx.require("colt_drawn", weapons.get("current") == gun, str(weapons))
    clip = next(int(row.split(":")[1]) for row in weapons["clips"].split(",") if row.startswith(gun + ":"))
    return clip, reserves(weapons)[gun][0]


def run(ctx):
    with ctx.step("spend_ammo"):
        common.arrange_solo(ctx, points=5000)
        common.stand_at(ctx, (40, 400, 1), yaw=90, pitch=65)
        ctx.refocus()
        common.settle(ctx)
        clip, reserve = ammo(ctx)
        ctx.require("full_starting_magazine", clip == 8, str(clip))
        ctx.require("spent_first_round", elite.fire(ctx, ads=False))
        # The counter fills before the reload animation releases the trigger.
        pack.reload(ctx)
        ctx.require("spent_second_round", elite.fire(ctx, ads=False))
        before = ammo(ctx)
        ctx.require("both_pools_spent", before == (clip - 1, reserve - 1), str(before))
        ctx.capture("before")
    with ctx.step("upgrade_colt"):
        cursor = ctx.tail.cursor()
        common.buy_from_station(ctx, "pap", "btn_pap_single", "single_pap", cost=5000, spots=_matrix.NACHT.stations)
        ctx.wait_event("BZ_EVENT", "PAP_SINGLE_UPGRADE", since=cursor, weapon="zombie_colt", mode="scripted")
        after = ammo(ctx)
        ctx.capture("after")
        ctx.check("reserve_refilled", after[1] == 80, str(after))
        ctx.require("magazine_refilled", after[0] == clip, str(after))
        ctx.require("clean_console", not ctx.tail.fatal_errors(0))
