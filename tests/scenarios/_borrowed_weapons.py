"""#237: stock weapon grants while a Melee Slot viewmodel is actually held.

The read-only F11 trace emits a transition beacon as soon as GetCurrentWeapon
reports the item. Real V and F do the swing and purchase; no purchase via the
bridge. A handoff with current=item is required, not merely a successful buy.
"""

import time

import _common as common
import _matrix
from waw_harness.scenarios import Scenario

NACHT = "nazi_zombie_prototype"
WALL_GUN = "kar98k"
BOX_GUN = "tesla_gun"
BOX_STAND = (-118, 754, 1)
ITEMS = {
    "war_club": "bz_war_club",
    "blade_boomerang": "bz_blade_boomerang",
}


def scenario(item, cap):
    return Scenario(
        id=f"borrowed_{item}_grants",
        title=f"#237: {item} held during stock wall and Mystery Box grants at {cap} primaries",
        map_name=NACHT,
        tiers=("pr", "nightly"),
        dvars=common.ENHANCED_DVARS + (("bz_test_box_force", BOX_GUN),),
        launch_cmd="+map",
        fresh_boot=True,
        timeout_s=360,
    )


def wait_current(ctx, gun):
    deadline = time.monotonic() + 6
    while time.monotonic() < deadline:
        state = ctx.probe("weapons")
        if state["current"] == gun:
            return state
        time.sleep(0.1)
    ctx.require("arranged_current_gun", False, str(state))


def buy_during_loan(ctx, item, cap, new_gun, *, box=False):
    model = ITEMS[item]
    before = ctx.probe("weapons")
    old = before["current"]
    owned = set(before["weapons"].split(","))
    ctx.require("at_primary_limit", int(before["primaries"]) == cap, str(before))
    ctx.require("not_owned_yet", new_gun not in owned and model not in owned, str(before))
    cursor = ctx.tail.cursor()
    trace = ctx.start_trace("weapon", 60)
    ctx.refocus()
    ctx.input.press("v", 0.10)
    ctx.wait_event("BZT", "WEAPON_CHANGE", since=cursor, seq=str(trace.seq),
                   weapon=model, timeout_s=5)
    ctx.input.press("f", 0.18)
    handoff = ctx.wait_event("BZ_EVENT", "SPECIAL_BORROWED_HANDOFF", since=cursor,
                             item=model, timeout_s=6)
    ctx.require("purchase_inside_current_item_window", handoff.fields["current"] == model, handoff.raw)
    ctx.require("replaces_the_previous_primary", handoff.fields["primary"] == old, handoff.raw)
    if box:
        ctx.wait_event("BZ_EVENT", "BOX_GIVE", since=cursor, weapon=new_gun, timeout_s=6)
    timing = ctx.wait_trace(trace)
    common.record(ctx, "weapon_timeline", timing)
    after = wait_current(ctx, new_gun)
    # Delayed restore must not steal focus from a newly purchased gun.
    time.sleep(0.6)
    after = ctx.probe("weapons")
    ctx.require("purchase_keeps_exact_inventory", set(after["weapons"].split(",")) == (owned - {old}) | {new_gun},
                f"before={before}; after={after}")
    ctx.require("primary_limit_preserved", int(after["primaries"]) == cap, str(after))
    ctx.require("new_gun_still_in_hand", after["current"] == new_gun, str(after))
    ctx.capture("after_purchase")


def run_case(ctx, item, cap):
    with ctx.step("arrange_full_inventory"):
        common.arrange_solo(ctx, points=60000)
        if cap == 4:
            spots = _matrix.NACHT.stations
            common.buy_from_station(ctx, "perks", "btn_perk_mule_kick", "mule_kick", cost=4000, spots=spots)
            common.buy_from_station(ctx, "perks", "btn_t2_mule_kick", "mule_kick", cost=8000, spots=spots)
        for gun in ("bar", "m1carbine", "thompson")[-(cap - 1):]:
            ctx.send(f"give_weapon {gun}")
        wait_current(ctx, "thompson")
        common.buy_from_wall(ctx, item)
        time.sleep(1)
        ctx.require("melee_slot_owned", ctx.probe("weapons")["melee"] == (
            "boomerang" if item == "blade_boomerang" else "war_club"))

    with ctx.step("stock_wall_buy_during_melee"):
        common.stand_at(ctx, (-148, 242, 1), 180)
        ctx.require("facing_stock_wall", ctx.probe("wall_use").get("wall") == WALL_GUN)
        buy_during_loan(ctx, item, cap, WALL_GUN)

    with ctx.step("stock_mystery_box_take_during_melee"):
        common.stand_at(ctx, BOX_STAND, 270)
        before = int(ctx.probe("hud")["score"])
        ctx.input.press("f", 0.3)
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            if ctx.probe("box")["ready"] == "1":
                break
            time.sleep(0.2)
        else:
            ctx.fail(f"Stock box never offered a gun; score {before} -> {ctx.probe('hud')['score']}")
        buy_during_loan(ctx, item, cap, BOX_GUN, box=True)
