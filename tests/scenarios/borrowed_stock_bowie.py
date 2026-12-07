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
        timing = ctx.wait_trace(trace)
        common.record(ctx, "flourish_timeline", timing)
        ctx.tail.poll()
        handoff = ctx.tail.first_since(cursor, "BZ_EVENT", "SPECIAL_BORROWED_HANDOFF", item="bz_war_club")
        after = wait_current(ctx, before["current"])
        charged = int(ctx.probe("hud")["score"])
        if handoff is not None:
            ctx.require("flourish_saved_real_gun", handoff.fields["primary"] == before["current"], handoff.raw)
            ctx.require("stock_bowie_bought_during_loan", charged == points - STOCK_BOWIE_COST)
        elif charged == points:
            # Retail Bowie (like native PaP) rejects Use while IsSwitchingWeapons().
            # The item can be current while its raise is still considered a switch.
            # Prove this refusal was inert, then prove that a settled Use still buys.
            ctx.require("stock_guard_left_inventory_alone", after["weapons"] == before["weapons"], str(after))
            ctx.require("stock_guard_left_melee_slot_alone", after["melee"] == "war_club", str(after))
            ctx.require("stock_guard_played_no_flourish", "zombie_bowie_flourish@" not in timing["runs"], timing["runs"])
            common.record(ctx, "overlap_result", "stock refused while switching")
            trace = ctx.start_trace("weapon", 80)
            ctx.input.press("f", 0.7)
            timing = ctx.wait_trace(trace)
            common.record(ctx, "settled_buy_timeline", timing)
            after = wait_current(ctx, before["current"])
        else:
            ctx.require("stock_never_charged_twice", charged == points - STOCK_BOWIE_COST)
            common.record(ctx, "overlap_result", "stock accepted after the loan settled")
        ctx.require("flourish_really_ran", "zombie_bowie_flourish@" in timing["runs"], timing["runs"])
        ctx.require("stock_bowie_bought", int(ctx.probe("hud")["score"]) == points - STOCK_BOWIE_COST)
        ctx.require("bowie_replaced_war_club", after["melee"] == "bowie" and after["altmelee"] == "1", str(after))
        ctx.require("inventory_restored", set(before["weapons"].split(",")) == set(after["weapons"].split(",")),
                    f"before={before}; after={after}")
        ctx.capture("after_bowie")
