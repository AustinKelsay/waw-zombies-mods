"""Replay a short fixed-order Reflex fight against a pinned target. No model calls."""

import time

import _common as common
from run_finite_survival import Player
from waw_harness import finite_reflex, finite_replay
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="finite_combat_replay",
    title="Replay the engine-guided playtester's actual combat decisions on Der Riese",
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
        common.arrange_solo(ctx, points=500)
        ctx.wait_event("BZ_EVENT", "ROUND_START", since=ctx.tail.map_cursor(), timeout_s=60)
        x, y, z = common.FACTORY_OPEN_FLOOR
        common.stand_at(ctx, (x, y, z), 80)
        ctx.send(f"spawn_zombie_at {x} {y + 280} {z} target0 10000")
        common.settle(ctx)
        ctx.refocus()
        player = Player(ctx.session, ctx.input, ctx.evidence.ensure(), limit=0, seconds=60)
        player.mode = "enhanced"
        bot = finite_reflex.Reflex(player)
        bot.ctx.bridge = ctx.bridge
        bot.set_order({"goal": "hold", "style": "aggressive"})
    with ctx.step("fight"):
        cursor = ctx.tail.cursor()
        shots = []
        deadline = time.monotonic() + 45
        try:
            while time.monotonic() < deadline:
                bot.tick()
                ctx.tail.poll()
                shots = ctx.tail.events_since(cursor, "BZT", "COMBAT_SHOT")
                if len(shots) >= 3 and bot.counts["sample"] >= 30:
                    break
        finally:
            ctx.input.release_all()
        ctx.require("engine_confirmed_shots", len(shots) >= 3, str(len(shots)))
    verify_replay(ctx, player, shots)


def verify_replay(ctx, player, shots):
    with ctx.step("offline_replay"):
        records = finite_replay.load_trace(player.out / "trace.jsonl")
        replayed = finite_replay.replay_trace(records)
        mismatches = [r["index"] for r in replayed if not r["matches_recorded"]]
        violations = [r["index"] for r in replayed if r["violations"]]
        common.record(ctx, "replay", dict(ticks=len(records), shots=len(shots),
                                           mismatches=mismatches, violations=violations))
        ctx.require("combat_trace", len(records) >= 30, str(len(records)))
        ctx.require("plans_match", not mismatches, str(mismatches[:10]))
        ctx.require("arbiter_invariants", not violations, str(violations[:10]))
        return records
