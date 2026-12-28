"""Restock the held Gewehr from above the Der Riese wall between fights."""

import time
from dataclasses import replace

import _common as common
import finite_combat_replay as combat
from run_finite_survival import Player
from waw_harness import finite_reflex

SCENARIO = replace(
    combat.SCENARIO,
    id="finite_refill_factory",
    title="Descend to the Gewehr wall and pay for ammunition before running dry",
)


def run(ctx):
    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=1510, invuln=False)
        ctx.wait_event("BZ_EVENT", "ROUND_START", since=ctx.tail.map_cursor(), timeout_s=60)
        common.stand_at(ctx, (8, 242, 103), 80, tolerance=4)
        ctx.send("give_weapon zombie_gewehr43")
        common.settle(ctx)
        drained = ctx.send("drain_reserve").ack.fields
        ctx.require("empty_reserve", drained["stock"] == "0" and drained["weapon"] == "zombie_gewehr43")
        ctx.refocus()
        player = Player(ctx.session, ctx.input, ctx.evidence.ensure(), limit=0, seconds=80)
        player.mode = "enhanced"
        bot = finite_reflex.Reflex(player)
        bot.ctx.bridge = ctx.bridge
        bot.world.balance = int(ctx.probe("hud")["score"])
        bot.set_order({"goal": "center", "style": "aggressive"})

    with ctx.step("refill"):
        deadline = time.monotonic() + 60
        try:
            while time.monotonic() < deadline:
                bot.tick()
                sample = bot.world.sample
                if sample and sample.weapon == "zombie_gewehr43" and sample.stock > 0:
                    break
        finally:
            ctx.input.release_all()
        score = int(ctx.probe("hud")["score"])
        ctx.require("paid_for_ammo_once", score == 1210, str(score))
    rows = combat.verify_replay(ctx, player, [])
    first, last = rows[0]["sample"], rows[-1]["sample"]
    ctx.require("started_above_wall", first["eye"][2] > 155 and first["stock"] == 0 and first["clip"] > 0)
    ctx.require("used_measured_descent", any(r["plan"]["movement"]["reason"] == "nav_descent" for r in rows))
    ctx.require("refilled_below", last["eye"][2] <= 75 and last["stock"] > 0
                and last["weapon"] == first["weapon"] == "zombie_gewehr43", str(last))
