"""Health regen refills a Titan's 2x max health on every Stock Map.

Before the fix, Nacht, Verruckt and Shi No Numa regenerated with stock ``setnormalhealth()``, which WaW
scales by 100. A Titan that took any hit regenerated to 100 and stayed at health=100;maxhealth=200, so two
claws downed it. Players saw it after a revive, because a revive writes 200 back and the next hit drops
it again (found on the two-player rig, 2026-12-08). The build now ships Der Riese's regen on every map.

Arrange: Enhanced, solo, frozen zombies. Act: buy Titan at the Class Altar (real F and click), take one
hit from the nearest zombie (``damage_from_zombie``; the engine scales it, so it lands as about a third).
Assert: health drops below 200, then regenerates back to exactly 200 with maxhealth still 200.
"""

from __future__ import annotations

import time

import _class_persistence as cp
import _common as common
import _matrix
from waw_harness.scenarios import Scenario, ScenarioFailure

FUNDS = 40000
HIT = 150
MAX_HP = 200
REGEN_TIMEOUT_S = 12.0  # stock playerHealth_RegularRegenDelay is 2.4 s on Normal


def scenario(short: str) -> Scenario:
    plan = _matrix.PLANS[short]
    return Scenario(
        id=f"titan_regen_{short}",
        title=f"Titan: one hit, then health regen refills the 2x max (200) on {plan.map_name}",
        map_name=plan.map_name,
        tiers=("pr", "nightly") if short == "prototype" else ("nightly",),
        dvars=common.ENHANCED_DVARS,
        launch_cmd="+map",
        fresh_boot=True,
        timeout_s=300.0,
        # Shi No Numa may stay black for minutes on the rig; the Class buy and regen checks are probes only.
        render_timeout_s=0.0 if short == "sumpf" else None,
    )


def hit_once(ctx) -> dict[str, str]:
    """One zombie hit with engine invulnerability off; zombies may not have spawned yet on round 1."""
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

    with ctx.step("buy_titan"):
        cp.buy_class(ctx, "titan", spots=plan.stations)
        state = ctx.probe("class")
        common.record(ctx, "class_after_buy", state)
        ctx.require("titan_applied", state.get("applied") == "titan", str(state))
        ctx.require("titan_full_2x", state.get("health") == str(MAX_HP) and state.get("maxhealth") == str(MAX_HP), str(state))

    with ctx.step("hit_then_regen"):
        hit = hit_once(ctx)
        common.record(ctx, "hit", hit)
        ctx.require("hit_lands", int(hit["health_after"]) < MAX_HP, str(hit))
        samples = []
        deadline = time.monotonic() + REGEN_TIMEOUT_S
        while time.monotonic() < deadline:
            p = ctx.probe("players")
            samples.append((p.get("health"), p.get("maxhealth")))
            if p.get("health") == str(MAX_HP):
                break
            time.sleep(0.5)
        common.record(ctx, "regen_samples", samples)
        ctx.require("regen_fills_2x_max", samples[-1] == (str(MAX_HP), str(MAX_HP)), str(samples))
