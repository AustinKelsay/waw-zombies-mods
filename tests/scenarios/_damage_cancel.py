"""The mod's damage cancels hold, and ordinary hits still land, on every Stock Map.

Nacht, Verruckt and Shi No Numa's stock Callback_PlayerDamage called the damage override, ignored
its decision, and then applied the full hit, so Second Chance, the Quick Revive II and Second Chance
invulnerability windows, Blast Shield and Lightweight never blocked anything there (found reading the
stock scripts, 2026-12-08). The build now ships Der Riese's callback, which returns after the override,
and makes the older maps' override apply its own damage the way Der Riese's does.

Arrange: Enhanced, solo, frozen zombies, 100 health. Act and assert, three hits:
  1. ``invuln 2`` (the mod's own post-revive shield, the window Second Chance grants): a zombie hit
     reaches the damage hooks and is cancelled, so health stays 100.
  2. ``invuln 0``: a plain zombie hit still lands (the override applies it).
  3. After regen, ``override_hit 40``: 40 damage straight into level.overridePlayerDamage with no
     attacker, the exact call Shi No Numa's patched solo pendulum trap makes, lands as a hit.
"""

from __future__ import annotations

import time

import _common as common
import _matrix
from waw_harness.scenarios import Scenario, ScenarioFailure

ZOMBIE_HIT = 150  # the engine scales script damage by player_damageMultiplier (about a third solo)
OVERRIDE_HIT = 40


def scenario(short: str) -> Scenario:
    plan = _matrix.PLANS[short]
    return Scenario(
        id=f"damage_cancel_{short}",
        title=f"Damage cancels hold and plain hits land on {plan.map_name}",
        map_name=plan.map_name,
        tiers=("pr", "nightly") if short == "prototype" else ("nightly",),
        dvars=common.ENHANCED_DVARS,
        launch_cmd="+map",
        fresh_boot=True,
        timeout_s=300.0,
        render_timeout_s=0.0 if short == "sumpf" else None,
    )


def health(ctx) -> int:
    return int(ctx.probe("players")["health"])


def zombie_hit(ctx, mode: int) -> dict[str, str]:
    """One zombie hit under ``invuln <mode>``; zombies may not have spawned yet on round 1."""
    deadline = time.monotonic() + 90.0
    while True:
        ctx.send(f"invuln {mode}")
        try:
            return ctx.send(f"damage_from_zombie {ZOMBIE_HIT}").ack.fields
        except ScenarioFailure as exc:
            if "err=no_zombie" not in str(exc) or time.monotonic() >= deadline:
                raise
        finally:
            ctx.send("invuln 1")
        time.sleep(2.0)


def wait_full(ctx, full: int = 100, timeout_s: float = 15.0) -> int:
    deadline = time.monotonic() + timeout_s
    h = health(ctx)
    while h < full and time.monotonic() < deadline:
        time.sleep(0.5)
        h = health(ctx)
    return h


def run(ctx, short: str) -> None:
    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=500)
        ctx.require("starts_full", health(ctx) == 100, str(ctx.probe("players")))

    with ctx.step("shielded_hit"):
        hit = zombie_hit(ctx, 2)
        time.sleep(0.3)
        after = health(ctx)
        common.record(ctx, "shielded_hit", {**hit, "settled": after})
        ctx.require("shield_cancels_hit", after == 100, f"{hit} settled={after}")

    with ctx.step("plain_hit"):
        hit = zombie_hit(ctx, 0)
        time.sleep(0.3)
        after = health(ctx)
        common.record(ctx, "plain_hit", {**hit, "settled": after})
        ctx.require("plain_hit_lands", 0 < after < 100, f"{hit} settled={after}")

    with ctx.step("override_hit"):
        ctx.require("regen_back_to_full", wait_full(ctx) == 100, str(ctx.probe("players")))
        ctx.send("invuln 0")
        try:
            hit = ctx.send(f"override_hit {OVERRIDE_HIT}").ack.fields
            time.sleep(0.3)
            after = health(ctx)
        finally:
            ctx.send("invuln 1")
        common.record(ctx, "override_hit", {**hit, "settled": after})
        ctx.require("override_hit_lands", 0 < after < 100, f"{hit} settled={after}")
