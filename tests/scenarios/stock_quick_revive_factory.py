"""Spend the native Quick Revive charge before buying Tier II, then survive one more claw."""

import time

import _common as common
import _world_state as world
from solo_down_controls import claw_until
from waw_harness.playerbot_combat import sample_game
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="stock_quick_revive_factory",
    title="Native Der Riese Quick Revive grants one solo save per tier",
    map_name="nazi_zombie_factory",
    tiers=("nightly",),
    dvars=common.ENHANCED_DVARS,
    launch_cmd="+map",
    fresh_boot=True,
    timeout_s=480.0,
)

# specialty_quickrevive trigger in tests/fixtures/stock_map_entities.json.
TRIGGER = (-487, -2067, 182)


def confirm_save(ctx, previous_ms):
    """A spent charge should have a matching new save timestamp in the bot log."""
    cursor = ctx.tail.cursor()
    sample_game(ctx)
    event = ctx.wait_event("BZT", "COMBAT_VITALS", since=cursor, timeout_s=3)
    saved_ms = int(event.fields["last_qr_ms"])
    ctx.require("new_solo_save", previous_ms < saved_ms <= int(event.fields["t"])
                and event.matches(solo_charges=0), event.raw)
    return saved_ms


def run(ctx):
    with ctx.step("native_bottle"):
        common.arrange_solo(ctx, points=10000)
        world.flip_power(ctx, world.PLANS["factory"])
        before = world.score(ctx)

        def started():
            return (world.score(ctx) < before or
                    "zombie_perk_bottle_revive" in ctx.probe("weapons")["weapons"].split(","))

        for stand in world.stands_around(TRIGGER):
            if started() or world.hold_use(ctx, stand, "quick_revive", started):
                break
        else:
            ctx.fail("No stand bought the native Quick Revive bottle")

        deadline = time.monotonic() + 20
        while True:
            state = ctx.probe("perks")
            if "specialty_quickrevive" in state["stock"].split(",") and state["solo_charges"] == "1":
                break
            if time.monotonic() > deadline:
                ctx.fail(f"Native Quick Revive did not grant its solo charge: {state}")
            time.sleep(0.25)
        common.record(ctx, "native_perks", state)
        ctx.require("quick_revive_owned", "quick_revive" in state["t1"].split(","), str(state))
        ctx.require("one_debit", world.score(ctx) == before - common.QUICK_REVIVE_COST, str(before))
        ctx.capture("native_charge")

    with ctx.step("survive_claw"):
        common.stand_at(ctx, common.FACTORY_OPEN_FLOOR, 90)
        cursor = ctx.tail.cursor()
        x, y, z = common.FACTORY_OPEN_FLOOR
        ctx.send(f"spawn_zombie_at {x} {y + 35} {z} chaser 10000")
        ctx.send("freeze_ai 0")

        def saved():
            perks = ctx.probe("perks")
            return perks if perks["solo_charges"] == "0" else None

        snapshot = claw_until(ctx, saved, "native_quick_revive")
        ctx.send("invuln 1")
        ctx.send("freeze_ai 1")
        ctx.require("health_restored", int(snapshot["health"]) > 1, str(snapshot))
        first_save_ms = confirm_save(ctx, 0)
        time.sleep(1.0)
        after = ctx.probe("perks")
        ctx.require("charge_stays_spent", after["solo_charges"] == "0" and
                    "quick_revive" in after["t1"].split(","), str(after))
        ctx.require("no_down", not ctx.tail.dvar_history("player0downs", cursor), "down counter changed")
        ctx.require("no_script_errors", not ctx.tail.fatal_errors(0))
        ctx.capture("native_save")

    with ctx.step("upgrade_after_spending_first_save"):
        # A frozen attacker can still nudge the player by one unit before the position probe.
        common.buy_from_station(ctx, "perks", "btn_t2_quick_revive", "quick_revive", cost=3000, tolerance=2)
        upgraded = ctx.probe("perks")
        ctx.require("tier_two_owned", "quick_revive" in upgraded["t2"].split(","), str(upgraded))
        ctx.require("one_new_save", upgraded["solo_charges"] == "1", str(upgraded))
        hud = ctx.probe("hud")
        ctx.require("one_save_displayed", "QRx1" in hud["status"], str(hud))
        ctx.capture("tier_two_charge")

    with ctx.step("spend_last_save"):
        common.stand_at(ctx, common.FACTORY_OPEN_FLOOR, 90, tolerance=16)
        ctx.send("freeze_ai 0")
        last = claw_until(ctx, saved, "upgraded_quick_revive")
        ctx.send("invuln 1")
        ctx.send("freeze_ai 1")
        ctx.require("upgraded_save_restored_health", int(last["health"]) > 1, str(last))
        confirm_save(ctx, first_save_ms)
        ctx.require("no_save_left", ctx.probe("perks")["solo_charges"] == "0", str(last))
        ctx.require("no_script_errors_after_upgrade", not ctx.tail.fatal_errors(0))
