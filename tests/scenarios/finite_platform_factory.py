"""Walk from the Der Riese spawn platform to the Gewehr with attackers below."""

import time
from dataclasses import replace

import _common as common
import finite_combat_replay as combat
from run_finite_survival import Player
from waw_harness import finite_reflex, finite_replay

SCENARIO = replace(
    combat.SCENARIO,
    id="finite_platform_factory",
    title="Leave the upper platform under pressure and pay for the Gewehr on Der Riese",
)

FUNDS = 650


def run(ctx):
    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=FUNDS, invuln=False)
        ctx.wait_event("BZ_EVENT", "ROUND_START", since=ctx.tail.map_cursor(), timeout_s=60)
        # Positions from the first Gewehr trip in the December 28 survival trace.
        common.stand_at(ctx, (23, 99, 93), 85, tolerance=3)
        for x, y in ((142, 371), (162, 421)):
            ctx.send(f"spawn_zombie_at {x} {y} 1 chaser 150")
        common.settle(ctx)
        ctx.refocus()
        player = Player(ctx.session, ctx.input, ctx.evidence.ensure(), limit=0, seconds=110)
        player.mode = "enhanced"
        bot = finite_reflex.Reflex(player)
        bot.ctx.bridge = ctx.bridge
        bot.world.balance = int(ctx.probe("hud")["score"])
        bot.set_order({"goal": "center", "style": "aggressive"})

    with ctx.step("descend_and_buy"):
        cursor = ctx.tail.cursor()
        ctx.send("freeze_ai 0")
        deadline = time.monotonic() + 90
        try:
            while time.monotonic() < deadline and bot.last_weapon != "zombie_gewehr43":
                bot.tick()
        finally:
            ctx.input.release_all()
        ctx.tail.poll()
        shots = ctx.tail.events_since(cursor, "BZT", "COMBAT_SHOT")
        awards = ctx.tail.events_since(cursor, "BZT", "COMBAT_SCORE")
        score = int(ctx.probe("hud")["score"])
        held = ctx.probe("weapons")["current"]
        ctx.require("gewehr_equipped", held == "zombie_gewehr43", held)
        ctx.require("paid_once", FUNDS + sum(int(e.fields["points"]) for e in awards) - score == 600, str(score))
        ctx.require("fought_on_route", bool(shots) and any(e.matches(event="death") for e in awards))

    rows = combat.verify_replay(ctx, player, shots)
    with ctx.step("route"):
        first = rows[0]["sample"]
        ctx.require("started_above", first["eye"][2] >= 145 and first["weapon"] == "zombie_colt", str(first))
        ctx.require("attackers_below", sum(t["position"][2] < 70 for t in first["targets"]) >= 2, str(first))
        ctx.require("walked", any(row["dispatched"]["keys"] for row in rows))
        lower = next((r["sample"] for r in rows if r["sample"]["eye"][2] <= 75), None)
        ctx.require("reached_floor", lower is not None)
        stalls = finite_replay.summarize_trace(rows)["stall_events"]
        upper = [e for e in stalls if e["engine_ms"] < lower["engine_ms"]]
        common.record(ctx, "platform", dict(descent_ms=lower["engine_ms"] - first["engine_ms"],
                                            upper_stalls=upper, score=score))
        ctx.require("avoided_repeated_stalls", len(upper) <= 2, str(upper))
