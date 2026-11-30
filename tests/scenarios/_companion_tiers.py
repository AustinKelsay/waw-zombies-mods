"""Companion weapon tiers: confirmed damage per tier on one stock map (#115).

A tier passes only when a zombie really loses health and the owner is credited. ``COMPANION_FIRE``
alone is not proof: the engine refuses some weapons and carries on.
"""

from __future__ import annotations

import math
import time

import _common as common
import _matrix
from waw_harness import oracles
from waw_harness.scenarios import Scenario, ScenarioFailure

DVARS = common.ENHANCED_DVARS[:-1] + (("bz_companions_enabled", "1"),)
FUNDS = 50000
ZOMBIE_HEALTH = 5000000
PLAYER_HEALTH = 100000
# A zombie that spawned after ``zombie_health`` has stock health: it says nothing about damage dealt.
HEALTH_FLOOR = 4000000
# Inside the Wonder impact's 128u splash of the target, out of a zombie's 64u reach of the Companion.
TARGET_DISTANCE = 115
# Short: on Nacht a placed zombie with no path to its goal is gone after about 3 s.
FIRE_WINDOW_S = 2.5
FIRE_WINDOWS = 3
# About 8 LMG shots fit a window: fewer than this means the 1.5x check has no real LMG to beat.
MIN_LMG_SHOTS = 4
PLACE_TRIES = 5
# bz_get_companion_tier fire intervals for SMG, RIFLE and LMG: shots are too few per window to rank tiers by.
OLD_INTERVALS_MS = (500, 300, 300)
NEW_INTERVALS_MS = (500, 400, 300)
# (label, price, weapon in hand, weapon fired); Nacht and Verruckt ship no zombie_* variants.
OLD_TIERS = (
    ("SMG", 2000, "thompson", "thompson"),
    ("RIFLE", 3000, "m1garand", "m1garand"),
    ("LMG", 5000, "mg42_bipod", "mg42_bipod"),
    ("WONDER", 10000, "ray_gun", "mg42_bipod"),
)
NEW_TIERS = (
    ("SMG", 2000, "zombie_thompson", "zombie_thompson"),
    ("RIFLE", 3000, "zombie_m1garand", "zombie_m1garand"),
    ("LMG", 5000, "zombie_mg42", "zombie_mg42"),
    ("WONDER", 10000, "ray_gun", "zombie_mg42"),
)
INTERVALS_MS = {"prototype": OLD_INTERVALS_MS, "asylum": OLD_INTERVALS_MS, "sumpf": NEW_INTERVALS_MS, "factory": NEW_INTERVALS_MS}
TIERS = {"prototype": OLD_TIERS, "asylum": OLD_TIERS, "sumpf": NEW_TIERS, "factory": NEW_TIERS}


def scenario(short: str) -> Scenario:
    plan = _matrix.PLANS[short]
    return Scenario(
        id=f"companion_tiers_{short}",
        title=f"Companion SMG, Rifle, LMG and Wonder tiers hurt zombies on {plan.map_name}",
        map_name=plan.map_name,
        tiers=("nightly",),
        dvars=DVARS,
        launch_cmd="+map",
        fresh_boot=True,
        timeout_s=300.0,
        render_timeout_s=0.0 if short == "sumpf" else None,
    )


def _buy(ctx, item: str, price: int, spots) -> None:
    """Real F and click. No exact debit: Companions score hits for the owner in the meantime."""
    common.open_station(ctx, "arsenal", spots=spots)
    event = common.click_item(ctx, "arsenal", f"btn_companion_{item}", item, spots=spots)
    common.close_station(ctx)
    ctx.require(f"bought_{item}", (event.fields.get("status"), event.fields.get("cost")) == ("ok", str(price)), event.raw)


def _hit(ctx, cursor: int, src: str, held: str, weapon: str) -> int:
    event = ctx.wait_event("BZ_EVENT", "COMPANION_HIT", since=cursor, timeout_s=15.0, src=src, held=held)
    common.record(ctx, f"hit_{src}", event.fields)
    ctx.require(f"{src}_weapon", event.fields.get("weapon") == weapon, event.raw)
    dmg = int(event.fields.get("dmg", "0"))
    ctx.require(f"{src}_damage", dmg > 0, event.raw)
    return dmg


def lost_health(zombies) -> int:
    """Health the worst-hit arranged zombie lost; 0 when none is listed."""
    return max((ZOMBIE_HEALTH - z.health for z in zombies if z.health > HEALTH_FLOOR), default=0)


def _place(ctx, target) -> None:
    """Put a live zombie at ``target``: stock round_spawn_failsafe() kills one that has not moved for 30 s."""
    for attempt in range(PLACE_TRIES):
        try:
            ctx.send("spawn_zombie_at {} {} {}".format(*target))
            break
        except ScenarioFailure as exc:
            # A spawner can come up empty just after the last zombie died.
            if "no_zombie" not in str(exc) or attempt == PLACE_TRIES - 1:
                raise
            time.sleep(0.5)
    ctx.send(f"zombie_health {ZOMBIE_HEALTH}")


def measure(ctx, target) -> int:
    """The best of a few short windows of ``lost_health``: one may lose its target early."""
    best = 0
    for _ in range(FIRE_WINDOWS):
        _place(ctx, target)
        time.sleep(FIRE_WINDOW_S)
        best = max(best, lost_health(oracles.parse_ai(ctx.probe("ai"))))
    return best


def run(ctx, short: str) -> None:
    plan = _matrix.PLANS[short]
    spots = next(iter(plan.wings.values()))
    arsenal = spots["arsenal"]
    yaw = math.radians(arsenal.yaw)
    x, y, z = arsenal.stand
    target = (round(x - TARGET_DISTANCE * math.cos(yaw)), round(y - TARGET_DISTANCE * math.sin(yaw)), z)
    dealt: dict[str, int] = {}
    bullet: list[int] = []

    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=FUNDS)
        common.stand_at(ctx, arsenal)

    for row, (label, price, held, fired) in enumerate(TIERS[short]):
        item = "upgrade_1" if row else "hire"
        with ctx.step(f"tier_{label.lower()}"):
            cursor = ctx.tail.cursor()
            ctx.send(f"points {FUNDS}")
            _buy(ctx, item, price, spots)
            _place(ctx, target)
            fire = ctx.wait_event("BZ_EVENT", "COMPANION_FIRE", since=cursor, timeout_s=15.0, held=held)
            ctx.require("fired_weapon", fire.fields.get("weapon") == fired, fire.raw)
            bullet.append(_hit(ctx, cursor, "bullet", held, fired))
            if label == "WONDER":
                _hit(ctx, cursor, "impact", held, fired)
            ctx.send("invuln 0")
            ctx.send(f"health {PLAYER_HEALTH}")
            score_before = int(ctx.probe("hud")["score"])
            dealt[label] = measure(ctx, target)
            player = ctx.probe("players")
            score_after = int(ctx.probe("hud")["score"])
            ctx.send("invuln 1")
            common.record(ctx, "dealt", dealt[label])
            ctx.require("zombie_lost_health", dealt[label] > 0, str(dealt[label]))
            ctx.require("owner_credited", score_after > score_before, f"{score_before} -> {score_after}")
            ctx.require("player_unhurt", player.get("health") == str(PLAYER_HEALTH), player.get("health", ""))
            ctx.capture(f"{short}_{label.lower()}")

    with ctx.step("assert_tiers_rank"):
        common.record(ctx, "dealt_by_tier", dealt)
        rates = [dmg * 1000 // ms for dmg, ms in zip(bullet, INTERVALS_MS[short])]
        common.record(ctx, "bullet_rates", rates)
        ctx.require("smg_rifle_lmg_rank", rates[0] < rates[1] < rates[2], str(rates))
        ctx.require("lmg_had_a_target", dealt["LMG"] >= MIN_LMG_SHOTS * bullet[2], str(dealt))
        ctx.require("wonder_beats_lmg", dealt["WONDER"] > 1.5 * dealt["LMG"], str(dealt))
