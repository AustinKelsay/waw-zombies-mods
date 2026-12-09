"""Juggernog heals with normal regen on Verruckt and Shi No Numa, like every other map.

Stock Verruckt and Shi No Numa run check_for_jugg_perk(): every Juggernog owner gains +40 health each
0.5 s (Nacht and Der Riese have no such loop), so in Enhanced Mode Juggernog, and Titan plus
Juggernog, refilled about ten times faster on those two maps. Under Base Zombies the build now skips
that heal; regen (Der Riese's _gameskill.gsc, which fills the composed max) does the healing.

Arrange: Enhanced, solo, frozen zombies. Act: buy Juggernog at the Perk Station (real F and click),
take one zombie hit. Assert: 160/160 after the buy; no health gained in the first 2 s after the hit
(the stock loop added 40 within 0.5 s; regen waits about 2.4 s); then regen fills back to 160/160.
"""

from __future__ import annotations

import time

import _common as common
import _matrix
from waw_harness.scenarios import Scenario, ScenarioFailure

FUNDS = 40000
HIT = 150  # the engine scales script damage by player_damageMultiplier (about a third solo)
JUGG_HP = 160
QUIET_S = 2.0


def scenario(short: str) -> Scenario:
    plan = _matrix.PLANS[short]
    return Scenario(
        id=f"jugg_regen_{short}",
        title=f"Juggernog heals with normal regen, not the stock +40 loop, on {plan.map_name}",
        map_name=plan.map_name,
        tiers=("pr", "nightly") if short == "asylum" else ("nightly",),
        dvars=common.ENHANCED_DVARS,
        launch_cmd="+map",
        fresh_boot=True,
        timeout_s=300.0,
        render_timeout_s=0.0 if short == "sumpf" else None,
    )


def players(ctx) -> tuple[int, int]:
    p = ctx.probe("players")
    return int(p["health"]), int(p["maxhealth"])


def hit_once(ctx) -> dict[str, str]:
    deadline = time.monotonic() + 90.0
    while True:
        ctx.send("invuln 0")
        try:
            return ctx.send(f"damage_from_zombie {HIT}").ack.fields
        except ScenarioFailure as exc:
            if "err=no_zombie" not in str(exc) or time.monotonic() >= deadline:
                raise
        finally:
            ctx.send("invuln 1")
        time.sleep(2.0)


def run(ctx, short: str) -> None:
    plan = _matrix.PLANS[short]
    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=FUNDS)

    with ctx.step("buy_juggernog"):
        score = int(ctx.probe("hud")["score"])
        common.open_station(ctx, "perks", spots=plan.stations)
        common.settle(ctx)
        time.sleep(0.5)
        event = common.click_item(ctx, "perks", "btn_perk_juggernog", "juggernog", spots=plan.stations)
        common.close_station(ctx)
        common.expect_purchase(ctx, event, status="ok", cost=common.JUGGERNOG_COST, score_before=score)
        deadline = time.monotonic() + 5.0
        hp = players(ctx)
        while hp != (JUGG_HP, JUGG_HP) and time.monotonic() < deadline:
            time.sleep(0.5)
            hp = players(ctx)
        ctx.require("juggernog_160", hp == (JUGG_HP, JUGG_HP), str(hp))

    with ctx.step("hit_then_heal"):
        hit = hit_once(ctx)
        after = int(hit["health_after"])
        ctx.require("hit_lands", after < JUGG_HP, str(hit))
        quiet = []
        end = time.monotonic() + QUIET_S
        while time.monotonic() < end:
            quiet.append(players(ctx))
            time.sleep(0.25)
        common.record(ctx, "quiet_samples", {"after_hit": after, "samples": quiet})
        ctx.require("no_stock_fast_heal", max(h for h, _ in quiet) <= after, f"after_hit={after} samples={quiet}")
        samples = []
        deadline = time.monotonic() + 15.0
        while time.monotonic() < deadline:
            samples.append(players(ctx))
            if samples[-1][0] == JUGG_HP:
                break
            time.sleep(0.5)
        common.record(ctx, "regen_samples", samples)
        ctx.require("regen_fills_160", samples[-1] == (JUGG_HP, JUGG_HP), str(samples))
