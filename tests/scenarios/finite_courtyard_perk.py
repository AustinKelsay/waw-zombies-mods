"""Repeat the Der Riese side-door failure with the actual solo controller.

Arrange the starting pose, weapon and balance with AI pinned. From there the
player must find the Station, walk across the yard and buy through the UI.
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
    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=1580)
        ctx.wait_event("BZ_EVENT", "ROUND_START", since=ctx.tail.map_cursor(), timeout_s=60)
        ctx.send("give_weapon zombie_gewehr43")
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
        deadline = time.monotonic() + 70
        try:
            while time.monotonic() < deadline and not bot.purchases:
                bot.tick()
        finally:
            ctx.input.release_all()
        rows = finite_replay.load_trace(player.out / "trace.jsonl")
        common.record(ctx, "shopping", dict(ticks=len(rows), purchases=bot.purchases))
        ctx.require("selected_perk", rows and rows[0]["context"]["goal"] == "station:perks:perk:quick_revive",
                    str(rows[0]["context"] if rows else "no samples"))
        ctx.require("walked", any(row["dispatched"]["keys"] for row in rows))
        receipts = ctx.tail.events_since(cursor, "BZ_EVENT", "STATION_PURCHASE")
        ctx.require("one_ui_purchase", len(receipts) == 1 and receipts[0].matches(
            item="quick_revive", status="ok", source="ui", cost=1500, score=80), str(bot.purchases))
        ctx.require("recognized_purchase", len(bot.purchases) == 1 and "quick_revive" in bot.world.perks)
        ctx.require("final_balance", ctx.probe("hud").get("score") == "80")
        ctx.capture("after_purchase")
