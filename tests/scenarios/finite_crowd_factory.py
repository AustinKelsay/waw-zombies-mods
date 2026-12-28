"""Survive a close group on Der Riese with normal damage and replay the fight."""

import math
import time
from dataclasses import replace

import _common as common
import _elite as elite
import _pack_leader as pack_leader
import finite_combat_replay as combat_replay
from run_finite_survival import Player
from waw_harness import finite_reflex, finite_replay

SCENARIO = replace(
    combat_replay.SCENARIO,
    id="finite_crowd_factory",
    title="Dodge four close zombies with the Gewehr on Der Riese",
)


def run(ctx):
    run_fight(ctx, last_round=False)


def run_fight(ctx, *, last_round):
    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=500, invuln=False)
        ctx.wait_event("BZ_EVENT", "ROUND_START", since=ctx.tail.map_cursor(), timeout_s=60)
        x, y, z = common.FACTORY_OPEN_FLOOR
        common.stand_at(ctx, (x, y, z), 90)
        ctx.send("give_weapon zombie_gewehr43")
        if last_round:
            # Spend nine rounds with real input before placing any targets.
            # The final shot, reload and follow-up must all come from Reflex.
            ctx.send("face 90 -60")
            common.settle(ctx)
            for _ in range(15):
                if pack_leader.held_clip(ctx) == 1:
                    break
                elite.fire(ctx, ads=False)
            ctx.require("one_round_left", pack_leader.held_clip(ctx) == 1)
            ctx.send("face 90 0")
        for dx, dy in ((-104, 55), (-45, 105), (20, 115), (93, 70)):
            ctx.send(f"spawn_zombie_at {x + dx} {y + dy} {z} chaser 180")
        common.settle(ctx)
        ctx.refocus()
        player = Player(ctx.session, ctx.input, ctx.evidence.ensure(), limit=0, seconds=60)
        player.mode = "enhanced"
        bot = finite_reflex.Reflex(player)
        bot.ctx.bridge = ctx.bridge
        bot.set_order({"goal": "hold", "style": "aggressive"})
    with ctx.step("fight"):
        cursor = ctx.tail.cursor()
        ctx.send("freeze_ai 0")
        deadline = time.monotonic() + 35
        shots, kills = [], []
        try:
            while time.monotonic() < deadline:
                bot.tick()
                ctx.tail.poll()
                shots = ctx.tail.events_since(cursor, "BZT", "COMBAT_SHOT")
                kills = [e for e in ctx.tail.events_since(cursor, "BZT", "COMBAT_SCORE")
                         if e.matches(event="death")]
                if len(kills) >= 4 and len(shots) >= 3 and bot.counts["sample"] >= 30:
                    break
        finally:
            ctx.input.release_all()
        health = int(ctx.probe("perks")["health"])
        ctx.require("survived", health > 0, str(health))
        ctx.require("engine_confirmed_shots", len(shots) >= 3, str(len(shots)))
        ctx.require("four_kills", len(kills) >= 4, str(len(kills)))
    rows = combat_replay.verify_replay(ctx, player, shots)
    with ctx.step("crowd"):
        first = rows[0]["sample"]
        nearby = {t["entity"]: t["position"] for t in first["targets"]
                  if math.dist(first["eye"], t["position"]) <= 150}
        # Ignore idle spine animation. A misplaced exterior zombie may stay
        # stuck trying to reach a window until the round cleanup removes it.
        moved = {t["entity"] for row in rows for t in row["sample"]["targets"]
                 if t["entity"] in nearby and math.dist(nearby[t["entity"]][:2], t["position"][:2]) >= 20}
        retreat = max(math.dist(first["eye"][:2], r["sample"]["eye"][:2]) for r in rows)
        end = finite_replay.final_engagement(rows, tail=ctx.tail)
        common.record(ctx, "crowd", dict(nearby=len(nearby), moved=len(moved), retreat=retreat,
                                         kills=len(kills), health=health, end=end))
        ctx.require("four_nearby", len(nearby) >= 4, str(nearby))
        ctx.require("moving_attackers", len(moved) >= 2, str(moved))
        ctx.require("walked", retreat >= 50 and any(row["dispatched"]["keys"] for row in rows), str(retreat))
        ctx.require("recorded_health", end and end["health"] is not None, str(end))

    if last_round:
        with ctx.step("empty_reload"):
            gun = first["weapon"]
            ctx.require("started_on_last_round", gun == "zombie_gewehr43" and first["clip"] == 1)
            windows = finite_replay.empty_clip_windows(rows)
            common.record(ctx, "empty_clip_windows", windows)
            ctx.require("ran_dry", bool(windows) and windows[0]["weapon"] == gun)
            window = windows[0]
            loaded_ms = window["refill_ms"]
            ctx.require("reserve_transferred", loaded_ms is not None, str(window))
            reloads = ctx.tail.events_since(cursor, "BZT", "COMBAT_RELOAD_START")
            starts = [int(e.fields["t"]) for e in reloads if e.matches(weapon=gun)]
            ctx.require("engine_reload", any(first["engine_ms"] <= t < loaded_ms for t in starts), str(starts))
            ctx.require("fired_after_reload", any(int(e.fields["t"]) >= loaded_ms
                        and e.matches(weapon=gun) for e in shots))
            ctx.require("evaded_while_empty", window["displacement"] >= 50, str(window))
