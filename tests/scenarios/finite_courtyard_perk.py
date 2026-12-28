"""Repeat the Der Riese side-door failure with the actual solo controller.

Start with a fixed pose, weapon and balance. With or without a moving threat,
the player must walk to the Station, pay through the UI and finish the drink.
"""
import time

import _common as common
from run_finite_survival import Player
from waw_harness import finite_reflex, finite_replay
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="finite_courtyard_perk",
    title="Der Riese courtyard to Quick Revive with only 1,580 points",
    map_name="nazi_zombie_factory",
    dvars=common.ENHANCED_DVARS,
    launch_cmd="+map",
    tiers=(),
    explicit_only=True,
    fresh_boot=True,
    timeout_s=180,
)


def run(ctx):
    run_trip(ctx, pressure=False)


def run_trip(ctx, *, pressure):
    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=1580, invuln=not pressure)
        ctx.wait_event("BZ_EVENT", "ROUND_START", since=ctx.tail.map_cursor(), timeout_s=60)
        ctx.send("give_weapon zombie_gewehr43")
        if pressure:
            common.stand_at(ctx, common.FACTORY_OPEN_FLOOR, 155)
            ctx.send("spawn_zombie_at -183 -190 1 chaser")
        else:
            common.stand_at(ctx, (239, 446, 20), -127, -10, tolerance=3)
        common.settle(ctx)
        ctx.refocus()
        player = Player(ctx.session, ctx.input, ctx.evidence.ensure(), limit=0, seconds=90)
        player.mode = "enhanced"
        bot = finite_reflex.Reflex(player)
        bot.ctx.bridge = ctx.bridge
        bot.world.balance = int(ctx.probe("hud")["score"])
        bot.set_order({"goal": "center", "style": "aggressive"})
        ctx.capture("courtyard")
    with ctx.step("walk_and_buy"):
        cursor = ctx.tail.cursor()
        if pressure:
            ctx.send("freeze_ai 0")
        deadline = time.monotonic() + 70
        try:
            while time.monotonic() < deadline and not bot.purchases:
                bot.tick()
        finally:
            ctx.input.release_all()
        rows = finite_replay.load_trace(player.out / "trace.jsonl")
        common.record(ctx, "shopping", dict(ticks=len(rows), purchases=bot.purchases))
        ctx.require("selected_perk", bool(rows) and rows[0]["context"]["goal"] == "station:perks:perk:quick_revive",
                    str(rows[0]["context"] if rows else "no samples"))
        ctx.require("walked", any(row["dispatched"]["keys"] for row in rows))
        receipts = ctx.tail.events_since(cursor, "BZ_EVENT", "STATION_PURCHASE")
        ctx.require("one_receipt", len(receipts) == 1, str([event.raw for event in receipts]))
        balance = 80
        if pressure:
            awards = [e for e in ctx.tail.events_since(cursor, "BZT", "COMBAT_SCORE")
                      if e.offset < receipts[0].offset]
            ctx.require("kill_before_purchase", any(e.matches(event="death") for e in awards))
            ctx.require("combat_on_route", any(
                row["context"]["combat_enabled"] and row["context"]["goal"] and
                row["dispatched"]["weapon_action"] in ("knife", "fire", "ads_fire") for row in rows))
            balance += sum(int(e.fields["points"]) for e in awards)
            common.record(ctx, "combat_awards", [e.fields for e in awards])
        ctx.require("one_ui_purchase", receipts[0].matches(
            item="quick_revive", status="ok", source="ui", cost=1500, score=balance), receipts[0].raw)
        drinks = ctx.tail.events_since(cursor, "GAUNTLET_EVENT", "PERK_DRINK")
        ctx.require("drink_applied", len(drinks) == 1 and drinks[0].matches(
            perk="quick_revive", category="perk", result="applied"), str([event.raw for event in drinks]))
        ctx.require("recognized_purchase", len(bot.purchases) == 1 and "quick_revive" in bot.world.perks)
        ctx.require("final_balance", ctx.probe("hud").get("score") == str(balance))
        perks = ctx.probe("perks")
        ctx.require("live_revive_charge", perks.get("solo_charges") == "1", str(perks))
        ctx.capture("after_purchase")
    with ctx.step("offline_replay"):
        replayed = finite_replay.replay_trace(rows)
        mismatches = [r["index"] for r in replayed if not r["matches_recorded"]]
        violations = [r["index"] for r in replayed if r["violations"]]
        ctx.require("plans_match", not mismatches, str(mismatches[:10]))
        ctx.require("arbiter_invariants", not violations, str(violations[:10]))
