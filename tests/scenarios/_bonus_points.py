"""Bonus Points Power-up (Base Zombies ADR-0014, #266): a forced drop on each Stock Map, grabbed by walking.

Arrange: round 20 (pays 1,000 = 50 x 20), the round's drop count filled to the stock cap, then one
Bonus Points through the production ``bz_drop_bonus_points()`` (the Pack Leader's drop) 56u down an open
lane in front of the player. Act: real held W walks into it. Assert: the drop came despite the
cap, the new model shows with the stock glow (frame), the grab pays exactly 1,000 and logs
``BZ_EVENT|POWERUP|id=bonus_points;amount=1000;round=20``, and ``BONUS POINTS +1000`` shows in the
stock Power-up text slot (frame). The random pool holds it once next to the stock Power-ups.
"""

from __future__ import annotations

import time

import _common as common
import _matrix
from waw_harness import oracles
from waw_harness.scenarios import Scenario, ScenarioFailure

ROUND = 20
PAYOUT = 1000  # 50 x 20, inside the 500-2,500 clamp
FUNDS = 500
# 56u ahead and 40u up is just outside the stock 64u grab radius: a short real walk picks it up.
DROP_DIST = 56
# Open outdoor lanes (_companion_pack_gates.FOG_LANES): the squad centre, facing back along the lane the
# fog capture views it from, so 250u+ of open floor lies ahead.
LANES = {
    "prototype": ((840, -235, 24), 270),
    "asylum": ((-100, 120, 72), 0),
    "sumpf": ((11050, 390, -670), 270),
    # At y=-620 the spawn pushes the player to the edge of a blocker at -589.
    # Walking north from there can stop just outside pickup range.
    "factory": (common.FACTORY_OPEN_FLOOR, 90),
}
STOCK_POOL = {
    "prototype": {"nuke", "insta_kill", "double_points", "full_ammo"},
    "asylum": {"nuke", "insta_kill", "double_points", "full_ammo"},
    "sumpf": {"nuke", "insta_kill", "double_points", "full_ammo"},
    "factory": {"nuke", "insta_kill", "double_points", "full_ammo", "carpenter"},
}


def scenario(short: str) -> Scenario:
    plan = _matrix.PLANS[short]
    return Scenario(
        id=f"bonus_points_{short}",
        title=f"Bonus Points: forced drop past the cap, model and glow, walk-in grab pays 1,000 on {plan.map_name}",
        map_name=plan.map_name,
        tiers=("pr", "nightly") if short == "factory" else ("nightly",),
        dvars=common.ENHANCED_DVARS,
        launch_cmd="+map",
        fresh_boot=True,
        timeout_s=300.0,
    )


MIN_LUMA = 12.0


def wait_lit(ctx, timeout_s: float = 90.0) -> float:
    w, h = ctx.window.client_size
    ox, oy = ctx.window.client_origin
    region = (ox + w // 4, oy + h // 4, w // 2, h // 2)
    deadline = time.monotonic() + timeout_s
    lit = 0.0
    while time.monotonic() < deadline:
        lit = oracles.mean_luma(common.capture_region_image(ctx, "view_check", region))
        if lit >= MIN_LUMA:
            break
        time.sleep(2.0)
    return lit


def pool(ctx) -> tuple[list[str], dict[str, str]]:
    probe = ctx.probe("powerups")
    return [p for p in probe.get("pool", "").split(",") if p], probe


def run(ctx, short: str) -> None:
    (x, y, z), yaw = LANES[short]
    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=FUNDS)
        names, probe = pool(ctx)
        ctx.require("pool_has_bonus_points_once", names.count("bonus_points") == 1, str(probe))
        ctx.require("pool_keeps_stock", set(names) == STOCK_POOL[short] | {"bonus_points"}, str(probe))
        ctx.send(f"set_round {ROUND}")
        ctx.send(f"teleport {x} {y} {z} {yaw} 12")
        time.sleep(0.8)

    with ctx.step("wait_for_picture"):
        # A fresh boot can open on a black screen for a while (Shi No Numa's intro fade): wait for a
        # lit view so the frames show the drop.
        # Also let the stock "Round" intro clear the screen before the drop frames.
        ctx.wait_event("BZ_EVENT", "ROUND_START", since=0, timeout_s=90.0)
        time.sleep(4.0)
        lit = wait_lit(ctx)
        ctx.require("view_lit", lit >= MIN_LUMA, f"mean luma {lit:.1f}")

    with ctx.step("forced_drop_past_cap"):
        cursor = ctx.tail.cursor()
        reply = ctx.send(f"drop_bonus_points {DROP_DIST} capped")
        common.record(ctx, "drop_ack", reply.ack.fields)
        event = ctx.wait_event("BZ_EVENT", "POWERUP_DROP", since=cursor, timeout_s=10.0, id="bonus_points")
        ctx.require("drop_past_cap", event.fields.get("forced") == "1" and event.fields.get("round_drops") == event.fields.get("cap"), event.raw)
        _, after = pool(ctx)
        ctx.require("cap_untouched", after.get("drops") == after.get("cap"), str(after))
        time.sleep(1.0)
        ctx.refocus()
        ctx.capture("bonus_points_drop")
        ctx.capture_burst("bonus_points_drop_spin", 4, 0.25)

    with ctx.step("act_walk_in"):
        start_hud = ctx.probe("hud")
        before = int(start_hud["score"])
        start = ctx.probe("players").get("origin", "")
        cursor = ctx.tail.cursor()
        ctx.refocus()
        grabbed = ctx.input.hold_until(
            "w",
            lambda: (ctx.tail.poll(), ctx.tail.first_since(cursor, "BZ_EVENT", "POWERUP", id="bonus_points"))[1],
            max_s=10.0,
        )
        if not grabbed:
            # console.log can trail the game by a few seconds on the rig.
            try:
                grabbed = ctx.wait_event("BZ_EVENT", "POWERUP", since=cursor, timeout_s=15.0, id="bonus_points")
            except ScenarioFailure:
                ctx.capture("walk_end_no_grab")
        end = ctx.probe("players").get("origin", "")
        common.record(ctx, "walk", {"start": start, "end": end})
        ctx.require("walked_into_it", bool(grabbed), f"no POWERUP event while walking {start} -> {end}")
        ctx.capture_burst("bonus_points_text", 5, 0.2)

    with ctx.step("assert_payout"):
        ctx.require("amount", grabbed.fields.get("amount") == str(PAYOUT), grabbed.raw)
        ctx.require("round", grabbed.fields.get("round") == str(ROUND), grabbed.raw)
        ctx.require("players", grabbed.fields.get("players") == "1", grabbed.raw)
        end_hud = ctx.probe("hud")
        after = int(end_hud["score"])
        if short in ("factory", "sumpf"):
            ctx.require("match_stats_available", "earned" in start_hud and "earned" in end_hud, str(end_hud))
            gained = int(end_hud["earned"]) - int(start_hud["earned"])
            ctx.require("match_score_paid", gained == PAYOUT, str(gained))
        ctx.require("score_paid", after - before == PAYOUT, f"{before} -> {after}")
        common.record(ctx, "bonus_points", {"before": before, "after": after, "event": grabbed.raw})
