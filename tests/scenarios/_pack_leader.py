"""Pack Leader in a forced Der Riese Hellhound Round, Enhanced Mode (Base Zombies ADR-0013, #267).

Extends the stock Hellhound Round check in ``_hellhound_round`` / ``hellhound_round_factory``. That one
waits for Zombie Gauntlet's high-round schedule and lets the test autoclear kill everything; this one
forces the Hellhound Round number in Enhanced Mode and keeps every kill a real knife or shot.

Arrange: ``dog_round <n>`` makes the round after round 1 Hellhound Round n (round_number n-1, Der
Riese's stock next_dog_round n). Round 1 then ends through real knife kills of its own zombies, as in
``grenadier_capacity``. Hellhounds are given 1 health with ``zombie_health 1`` (Zombie Variants keep
theirs) and knifed; the Pack Leader is moved with ``move_variant``; Power-ups are dropped by name
through the patched stock ``powerup_drop()`` and grabbed by standing in them.
"""

from __future__ import annotations

import math
import re
import time

import _common as common
from waw_harness import oracles
from waw_harness.scenarios import Scenario

FUNDS = 20000
FLOOR = common.FACTORY_OPEN_FLOOR  # open courtyard floor, away from every kiosk trigger
KNIFE_TARGET = (FLOOR[0], FLOOR[1] + 48, FLOOR[2])
SHOT_RANGE = 160
ROUND_ONE_TIMEOUT_S = 240.0


def scenario(sid: str, title: str, *, timeout_s: float) -> Scenario:
    return Scenario(
        id=sid,
        title=title,
        map_name="nazi_zombie_factory",
        tiers=("nightly",),
        dvars=common.ENHANCED_DVARS,
        launch_cmd="+map",
        fresh_boot=True,
        timeout_s=timeout_s,
    )


def variant_events(ctx, since: int, event: str) -> list:
    ctx.tail.poll()
    return [e for e in ctx.tail.events_since(since, "BZ_EVENT", "VARIANT") if e.fields.get("event") == event]


def arrange_hellhound_round(ctx, dog_round: int) -> int:
    """Invulnerable host on the open floor, AI pinned; the round after round 1 is Hellhound Round n."""
    common.arrange_solo(ctx, points=FUNDS)
    ctx.send(f"dog_round {dog_round}")
    common.stand_at(ctx, FLOOR, 90)
    return ctx.tail.cursor()


def clear_round_one(ctx, dog_round: int, since: int) -> None:
    """Knife round 1's own zombies (moved into knife range, never extra spawns) until round n starts."""
    started = None
    deadline = time.monotonic() + ROUND_ONE_TIMEOUT_S
    while started is None and time.monotonic() < deadline:
        if oracles.parse_ai(ctx.probe("ai")):
            ctx.send("spawn_zombie_at {} {} {} firing_target".format(*KNIFE_TARGET))
            ctx.send("freeze_ai 1")
            ctx.refocus()
            ctx.input.press("v", 0.15)
        time.sleep(0.8)
        ctx.tail.poll()
        started = ctx.tail.first_since(since, "BZ_EVENT", "ROUND_START", round=str(dog_round))
    ctx.require(f"round_{dog_round}_started", started is not None, "round 1 did not end in time")
    melee = ctx.tail.wait_until(lambda t: t.dvar_snapshot().get("ai_meleeRange") == "100", 30, alive=ctx.session.alive)
    ctx.require("stock_dog_round_started", bool(melee), "dog_round_start() never set ai_meleeRange 100")


def variant(ctx) -> dict[str, str]:
    return ctx.probe("variant")


def vec(raw: str) -> tuple[float, float, float]:
    x, y, z = (float(v) for v in raw.split(","))
    return x, y, z


def knife_dogs_until_only_the_pack_leader(ctx, timeout_s: float = 180.0) -> dict[str, str]:
    """Every Hellhound of the round dead and none left to come, with the Pack Leader alive."""
    common.stand_at(ctx, FLOOR, 90)
    deadline = time.monotonic() + timeout_s
    settled = 0
    state = variant(ctx)
    while time.monotonic() < deadline:
        state = variant(ctx)
        if state.get("dogs") == "0" and state.get("zombie_total") == "1":
            settled += 1
            if settled >= 3:
                return state
            time.sleep(1.0)
            continue
        settled = 0
        if int(state.get("dogs", "0")) > 0:
            ctx.send("zombie_health 1")
            ctx.send("spawn_dog_at {} {} {} 270".format(*KNIFE_TARGET))
            ctx.send("freeze_ai 1")
            ctx.refocus()
            ctx.input.press("v", 0.15)
        time.sleep(0.6)
    ctx.require("hounds_cleared", False, str(state))
    return state


def wait_drops(ctx, name: str, present: bool, timeout_s: float = 10.0) -> bool:
    return bool(ctx.tail.wait_until(lambda t: (name in variant(ctx).get("drops", "").split(",")) == present,
                                    timeout_s, alive=ctx.session.alive))


def grab_powerup(ctx, name: str) -> None:
    """A stock Power-up dropped beside the host, seen on the ground, then grabbed by stepping onto it."""
    spot = (FLOOR[0], FLOOR[1] - 120, FLOOR[2])
    ctx.send("drop_powerup {} {} {} {}".format(name, *spot))
    ctx.require(f"{name}_dropped", wait_drops(ctx, name, True), str(variant(ctx)))
    common.stand_at(ctx, spot, 90)
    ctx.require(f"{name}_grabbed", wait_drops(ctx, name, False), str(variant(ctx)))
    common.stand_at(ctx, FLOOR, 90)


def shoot_pack_leader(ctx, hp_before: int, health: int | None = None) -> dict[str, str]:
    """Real body shots (up to three aims) at the pinned Pack Leader SHOT_RANGE units east of the host,
    stopping at the first that lands."""
    target = (FLOOR[0] + SHOT_RANGE, FLOOR[1], FLOOR[2])
    extra = f" {health}" if health is not None else ""
    ctx.send("move_variant {} {} {}{}".format(*target, extra))
    ctx.send("freeze_ai 1")
    state = variant(ctx)
    # Eye height 60, torso about 40 up: aim slightly down.
    for pitch in (round(math.degrees(math.atan2(20, SHOT_RANGE))), 4, 11):
        common.stand_at(ctx, FLOOR, 0)
        ctx.send(f"face 0 {pitch}")
        ctx.refocus()
        with ctx.input.hold_button(1):
            time.sleep(0.08)
        time.sleep(0.6)
        state = variant(ctx)
        if state.get("count") != "1" or int(state.get("health", hp_before)) < hp_before:
            return state
    return state


def no_missing_assets(ctx) -> None:
    ctx.require("no_script_or_asset_errors", not ctx.tail.fatal_errors(), str(ctx.tail.fatal_errors()))
    missing = re.findall(r'Could not load xanim "([^"]+)"', ctx.tail.text, re.IGNORECASE)
    ctx.require("no_missing_xanims", not missing, str(missing))
