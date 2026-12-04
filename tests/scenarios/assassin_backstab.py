"""Assassin Backstab: a real melee swing also hits the zombie right behind the player (ADR-0009).

Arrange: invulnerable host, AI pinned, three frozen 1000 HP zombies around the player: 50u ahead, 50u
behind, and 60u to the side. 20000 points.
Control (no Class): one real melee press (V = ``+melee``) hurts the zombie ahead only.
Act: buy Assassin at the Class Altar with a real click, stand in the same place, press melee again.
Assert: the zombie ahead loses what it lost in the control (one hit, never two; the stock hit varies by a few
points), the zombie behind loses the same amount (within that spread), the zombie at the side is untouched, and ``ASSASSIN_BACKSTAB`` reports one hit.
"""

import time

import _common as common
from waw_harness import oracles
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="assassin_backstab",
    title="Assassin Backstab: real melee hits the zombie behind too, same damage, no double hit",
    map_name="nazi_zombie_factory",
    tiers=("pr", "nightly"),
    dvars=common.ENHANCED_DVARS,
    launch_cmd="+map",
    fresh_boot=True,
    render_timeout_s=0.0,  # the real melee checks read damage and BZ telemetry
    timeout_s=240.0,
)

FUNDS = 20000
STAND = (-40, -200, 1)
FACE_YAW = 90  # +y
AHEAD = (-40, -150, 1)
BEHIND = (-40, -250, 1)
SIDE = (20, -200, 1)
ZOMBIE_HEALTH = 1000
SWING_GAP_S = 1.5
HIT_SPREAD = 10  # the stock knife hit measured 150 and 153 on the rig; a second hit would add 150


def find(zombies, spot):
    near = [z for z in zombies if abs(z.x - spot[0]) <= 8 and abs(z.y - spot[1]) <= 8]
    return near[0] if near else None


def swing(ctx, *, expect_backstab=False):
    """One real melee press; returns (health lost ahead, behind, side, ASSASSIN_BACKSTAB events)."""
    common.stand_at(ctx, STAND, FACE_YAW)
    common.settle(ctx)
    time.sleep(SWING_GAP_S)
    before = oracles.parse_ai(ctx.probe("ai"))
    cursor = ctx.tail.cursor()
    ctx.refocus()
    ctx.input.press("v", 0.1)
    if expect_backstab:
        ctx.wait_event("BZ_EVENT", "ASSASSIN_BACKSTAB", since=cursor, timeout_s=15.0)
    else:
        time.sleep(1.2)
    ctx.tail.poll()
    after = oracles.parse_ai(ctx.probe("ai"))
    lost = {}
    for name, spot in (("ahead", AHEAD), ("behind", BEHIND), ("side", SIDE)):
        b, a = find(before, spot), find(after, spot)
        ctx.require(f"{name}_zombie_placed", b is not None and a is not None, f"before={before} after={after}")
        lost[name] = b.health - a.health
    return lost, ctx.tail.events_since(cursor, "BZ_EVENT", "ASSASSIN_BACKSTAB")


def run(ctx) -> None:
    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=FUNDS)
        for spot in (AHEAD, BEHIND, SIDE):
            ctx.send("spawn_zombie_at {} {} {} new".format(*spot))
        ctx.send(f"zombie_health {ZOMBIE_HEALTH}")
        common.stand_at(ctx, STAND, FACE_YAW)
        common.settle(ctx)
        ai = oracles.parse_ai(ctx.probe("ai"))
        ctx.require("three_zombies_placed", all(find(ai, s) is not None for s in (AHEAD, BEHIND, SIDE)), str(ai))

    with ctx.step("control_swing_without_class"):
        control, events = swing(ctx)
        common.record(ctx, "control", control)
        ctx.require("control_hits_ahead", control["ahead"] > 0, str(control))
        ctx.require("control_nothing_behind", control["behind"] == 0 and control["side"] == 0, str(control))
        ctx.require("control_no_backstab_event", not events, str([e.raw for e in events]))

    with ctx.step("act_buy_assassin"):
        common.buy_from_station(ctx, "class", "btn_class_assassin", "assassin", cost=common.CLASS_COST)
        ctx.require("class_assassin", ctx.probe("perks").get("class") == "assassin")

    with ctx.step("act_assassin_swing"):
        lost, events = swing(ctx, expect_backstab=True)
        common.record(ctx, "assassin", dict(lost, events=[e.raw for e in events]))
        ctx.capture("after_backstab")

    with ctx.step("assert_backstab"):
        ctx.require("forward_hit_is_one_hit", abs(lost["ahead"] - control["ahead"]) <= HIT_SPREAD, f"control {control} assassin {lost}")
        ctx.require("rear_zombie_hit", lost["behind"] > 0, str(lost))
        ctx.require("rear_damage_equals_forward", abs(lost["behind"] - lost["ahead"]) <= HIT_SPREAD, str(lost))
        ctx.require("side_zombie_untouched", lost["side"] == 0, str(lost))
        ctx.require("one_backstab_event", len(events) == 1 and events[0].fields.get("hits") == "1", str([e.raw for e in events]))
