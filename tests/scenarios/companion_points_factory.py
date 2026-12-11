"""#396 and #397 live on Der Riese, Enhanced Mode: an LMG Companion misses some shots, and its hits and kills pay
its owner nothing, an Elite's 200 bounty included, while the Elite it kills still drops a Power-up.

Arrange: invulnerable host with AI pinned, a Companion hired and upgraded to the LMG with real clicks, the host on
``_companion_tiers``' Der Riese firing lane. Then, with the host's score set to a known value:
  - a named zombie (``target0``, 600 health) on the lane, killed by the Companion;
  - a Charger forced up (``force_elite charger``) and held on the lane, killed by the Companion:
    ``event=death;killer_kind=companion;points=0`` and ``event=reward;points=0`` with a real drop;
  - a durable named zombie (``target1``) on the lane for at least 120 shots;
  - the host's score never moves: no stock hit or kill points and no bounty;
  - ``COMPANION_FIRE`` (per-shot test log) shows misses at about the LMG's 30%, each dealing nothing.
"""

from __future__ import annotations

import math
import time

import _common as common
import _companion_tiers as tiers
import _matrix
import _pack_leader as pl
from waw_harness.scenarios import Scenario

SHORT = "factory"
CHARGER = "elite_charger"
SCORE = 12345
LMG_MISS_PCT = 30
BUYS = (("hire", 5000), ("upgrade_1", 3000), ("upgrade_1", 5000))
KILL_TIMEOUT_S = 90.0
# Sustained fire at a durable zombie, for the miss rate: about 3.5 standard deviations is under 15 points here.
MISS_SAMPLE_SHOTS = 120
TOUGH_HEALTH = 5000000

SCENARIO = Scenario(
    id="companion_points_factory",
    title="A Companion misses some shots, and its hits, kills and Elite kill pay its owner nothing "
          "(the Elite still drops a Power-up) on Der Riese (#396, #397)",
    map_name="nazi_zombie_factory",
    tiers=("nightly",),
    dvars=common.ENHANCED_DVARS + (("bz_test_companion_fire_log", "1"),),
    launch_cmd="+map",
    fresh_boot=True,
    timeout_s=900.0,
    render_timeout_s=0.0,
)


def _score(ctx) -> int:
    return int(ctx.probe("hud")["score"])


def _force_charger(ctx) -> str:
    forced = None
    deadline = time.monotonic() + 120
    while forced is None and time.monotonic() < deadline:
        reply = ctx.bridge.send("force_elite charger")
        if reply.ok:
            forced = reply.ack.raw
        else:
            # A fresh stock zombie for the director to promote.
            ctx.send("spawn_zombie_at {} {} {} new".format(*tiers.FIRING_LANES[SHORT][0]))
            time.sleep(1.0)
    common.record(ctx, "force_elite", str(forced))
    ctx.require("charger_promoted", forced is not None, str(pl.variant(ctx)))
    return str(forced)


def run(ctx) -> None:
    spots = _matrix.PLANS[SHORT].stations
    stand, facing = tiers.FIRING_LANES[SHORT]
    yaw = math.radians(facing)
    target = (round(stand[0] - tiers.TARGET_DISTANCE * math.cos(yaw)),
              round(stand[1] - tiers.TARGET_DISTANCE * math.sin(yaw)), stand[2])

    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=tiers.FUNDS)
        for item, price in BUYS:
            ctx.send(f"points {tiers.FUNDS}")
            tiers._buy(ctx, item, price, spots)
        warp = ctx.tail.cursor()
        common.stand_at(ctx, stand, facing)
        ctx.wait_event("BZ_EVENT", "COMPANION_WARP", since=warp, reason="teleport")
        ctx.send(f"points {SCORE}")
        ctx.require("score_set", _score(ctx) == SCORE, str(ctx.probe("hud")))
        start = ctx.tail.cursor()

    with ctx.step("act_companion_kills_a_zombie"):
        ctx.send("spawn_zombie_at {} {} {} target0 600".format(*target))
        killed = ctx.tail.wait_until(lambda t: ctx.probe("ai").get("target0") == "-", KILL_TIMEOUT_S,
                                     poll_s=0.5, alive=ctx.session.alive)
        ctx.require("companion_killed_target0", bool(killed), str(ctx.probe("ai")))
        pl.wait_game_ms(ctx, 1500)
        after = _score(ctx)
        common.record(ctx, "score_after_zombie_kill", after)
        ctx.require("zombie_kill_paid_nothing", after == SCORE, f"{SCORE} -> {after}")

    with ctx.step("act_companion_kills_an_elite"):
        ctx.send("fill_powerup_cap 0")
        _force_charger(ctx)
        cursor = ctx.tail.cursor()
        ctx.send("move_variant {} {} {} {} 0 {} hold".format(CHARGER, *target, (facing + 180) % 360))
        ctx.send("freeze_ai 1")
        common.stand_at(ctx, stand, facing)
        ctx.capture_burst(f"{SHORT}_companion_lmg_on_elite", 12, 0.12)
        death = ctx.wait_event("BZ_EVENT", "VARIANT", since=cursor, timeout_s=KILL_TIMEOUT_S, event="death", id=CHARGER)
        reward = ctx.wait_event("BZ_EVENT", "VARIANT", since=cursor, timeout_s=10.0, event="reward", id=CHARGER)
        pl.wait_game_ms(ctx, 2000)
        after = _score(ctx)
        common.record(ctx, "elite", {"death": death.raw, "reward": reward.raw, "score": [SCORE, after]})
        ctx.require("elite_companion_kill", death.fields.get("killer_kind") == "companion", death.raw)
        ctx.require("no_bounty", death.fields.get("points") == "0" and reward.fields.get("points") == "0", reward.raw)
        ctx.require("elite_dropped_a_powerup", reward.fields.get("drop") not in (None, "none", "capped"), reward.raw)
        ctx.require("elite_kill_paid_nothing", after == SCORE, f"{SCORE} -> {after}")

    with ctx.step("act_sustained_fire"):
        cursor = ctx.tail.cursor()
        # Moved 40 units every few seconds, so the stock stuck-zombie failsafe (24 units in 30 s) never removes it.
        spots = (target, (target[0], target[1] + 40, target[2]))
        deadline = time.monotonic() + 240.0
        k = 0
        while time.monotonic() < deadline:
            ctx.send("spawn_zombie_at {} {} {} target1 {}".format(*spots[k % 2], TOUGH_HEALTH))
            k += 1
            time.sleep(6.0)
            ctx.tail.poll()
            if len(ctx.tail.events_since(cursor, "BZ_EVENT", "COMPANION_FIRE")) >= MISS_SAMPLE_SHOTS:
                break
        after = _score(ctx)
        common.record(ctx, "score_after_sustained_fire", after)
        ctx.require("sustained_fire_paid_nothing", after == SCORE, f"{SCORE} -> {after}")

    with ctx.step("assert_misses"):
        ctx.tail.poll()
        shots = [e.fields for e in ctx.tail.events_since(start, "BZ_EVENT", "COMPANION_FIRE")]
        misses = [s for s in shots if s.get("miss") == "1"]
        rate = len(misses) / max(1, len(shots))
        # 3.5 standard deviations of the binomial at this many shots.
        p = LMG_MISS_PCT / 100
        tolerance = 3.5 * math.sqrt(p * (1 - p) / max(1, len(shots)))
        debts = [int(s.get("debt", "0")) for s in shots]
        common.record(ctx, "lmg_miss_rate", {"shots": len(shots), "misses": len(misses), "rate": round(rate, 3),
                                             "tier_pct": LMG_MISS_PCT, "tolerance": round(tolerance, 3)})
        common.record(ctx, "late_awards_as_debt", {"shots_with_debt": sum(1 for d in debts if d), "debt": sum(debts)})
        ctx.require("enough_shots", len(shots) >= MISS_SAMPLE_SHOTS, str(len(shots)))
        ctx.require("misses_deal_nothing", all(s.get("dmg") == "0" for s in misses), str(misses[:2]))
        ctx.require("miss_rate_near_tier", abs(rate - p) <= tolerance, f"{len(misses)}/{len(shots)} = {rate:.3f}")
        pl.no_missing_assets(ctx)
