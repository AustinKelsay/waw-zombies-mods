"""#237: a stock Bowie flourish must remember the gun, not the War Club viewmodel."""

import time

import _common as common
from _assassin_melee import STOCK_BOWIE_STAND, STOCK_BOWIE_COST
from _borrowed_weapons import wait_current
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="borrowed_stock_bowie",
    title="#237: stock Bowie buy during a War Club swing restores the real gun",
    map_name="nazi_zombie_factory",
    tiers=("pr", "nightly"),
    dvars=common.ENHANCED_DVARS,
    launch_cmd="+map",
    fresh_boot=True,
    timeout_s=180,
)


def run(ctx):
    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=30000)
        ctx.send("give_weapon zombie_thompson")
        wait_current(ctx, "zombie_thompson")
        common.buy_from_wall(ctx, "war_club")
        ctx.send("teleport {} {} {} 270 -10".format(*STOCK_BOWIE_STAND))
        time.sleep(0.8)
        before = ctx.probe("weapons")
        points = int(ctx.probe("hud")["score"])

    with ctx.step("real_stock_bowie_purchase_during_loan"):
        cursor = ctx.tail.cursor()
        trace = ctx.start_trace("weapon", 80)
        ctx.refocus()
        ctx.input.press("v", 0.10)
        ctx.wait_event("BZT", "WEAPON_CHANGE", since=cursor, seq=str(trace.seq),
                       weapon="bz_war_club", timeout_s=5)
        ctx.input.press("f", 0.18)
        handoff = ctx.wait_event("BZ_EVENT", "SPECIAL_BORROWED_HANDOFF", since=cursor,
                                 item="bz_war_club", timeout_s=5)
        ctx.require("stock_flourish_captured_loan", handoff.fields["current"] == "bz_war_club", handoff.raw)
        ctx.require("flourish_saved_real_gun", handoff.fields["primary"] == before["current"], handoff.raw)
        timing = ctx.wait_trace(trace)
        common.record(ctx, "flourish_timeline", timing)
        after = wait_current(ctx, before["current"])
        ctx.require("flourish_really_ran", "zombie_bowie_flourish@" in timing["runs"], timing["runs"])
        ctx.require("stock_bowie_bought", int(ctx.probe("hud")["score"]) == points - STOCK_BOWIE_COST)
        ctx.require("bowie_replaced_war_club", after["melee"] == "bowie" and after["altmelee"] == "1", str(after))
        ctx.require("inventory_restored", set(before["weapons"].split(",")) == set(after["weapons"].split(",")),
                    f"before={before}; after={after}")
        ctx.capture("after_bowie")
