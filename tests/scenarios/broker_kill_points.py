"""Broker: a real knife kill pays 1.5x the no-Class kill on Der Riese (Playtest 4 retune, #265).

Arrange: invulnerable host, AI pinned, a frozen 1-health zombie 48u ahead. Act: a real melee press (V)
kills it with no Class (the control), then again after buying Broker at the Class Altar by real click.
Assert: the Broker kill pays exactly 1.5x the control's points (stock melee kill: 130 -> 195 plus the
hit's 10 -> 15).

The 1.25x ally aura needs a second player: ``tests/test_bz_classes.py`` covers it offline and the
co-op HITL check (#272) covers it live.
"""

import time

import _class_persistence as cp
import _common as common
from waw_harness.scenarios import Scenario, ScenarioFailure

SCENARIO = Scenario(
    id="broker_kill_points",
    title="Broker: a real knife kill pays 1.5x the no-Class kill on Der Riese",
    map_name=cp.FACTORY,
    tiers=("nightly",),
    dvars=common.ENHANCED_DVARS,
    launch_cmd="+map",
    fresh_boot=True,
    render_timeout_s=0.0,
    timeout_s=300.0,
)


def knife_kill(ctx, label: str) -> int:
    """One real knife swing (V) at a fresh 1-health zombie ahead; returns the points it paid."""
    x, y, z = cp.STAND
    common.stand_at(ctx, cp.STAND, cp.FACE_YAW)
    for attempt in range(4):
        try:
            ctx.send(f"spawn_zombie_at {x} {y + cp.REACH} {z} target0 1")
            break
        except ScenarioFailure as exc:  # the map had no free zombie yet
            if attempt == 3 or "err=no_zombie" not in str(exc):
                raise
    ctx.send("freeze_ai 1")
    common.settle(ctx)
    time.sleep(1.5)  # beyond every melee cooldown
    ctx.require(f"{label}_target_alive", ctx.probe("ai").get("target0", "-") != "-", str(ctx.probe("ai")))
    score = int(ctx.probe("hud")["score"])
    ctx.refocus()
    ctx.input.press("v", 0.1)
    time.sleep(1.2)
    paid = int(ctx.probe("hud")["score"]) - score
    ctx.require(f"{label}_target_killed", ctx.probe("ai").get("target0", "-") == "-", str(ctx.probe("ai")))
    common.record(ctx, f"{label}_kill_points", paid)
    return paid


def run(ctx) -> None:
    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=cp.FUNDS)

    with ctx.step("control_kill_without_class"):
        base = knife_kill(ctx, "control")
        ctx.require("control_pays_points", base > 0, str(base))

    with ctx.step("buy_broker"):
        cursor = ctx.tail.cursor()
        cp.buy_class(ctx, "broker")
        ctx.tail.poll()
        equipped = ctx.tail.events_since(cursor, "BZ_EVENT", "CLASS_EQUIPPED")
        common.record(ctx, "class_equipped", [e.raw for e in equipped])
        ctx.require("broker_equipped", ctx.probe("class").get("class") == "broker", str(ctx.probe("class")))

    with ctx.step("broker_kill"):
        paid = knife_kill(ctx, "broker")
        ctx.require("broker_kill_pays_1_5x", paid == base * 3 // 2, f"control {base}, broker {paid}")
        errors = ctx.tail.fatal_errors(0)
        ctx.require("no_script_errors", not errors, "; ".join(errors[:3]))
