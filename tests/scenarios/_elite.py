"""Elites in ordinary rounds, Enhanced Mode (Base Zombies ADR-0015, #106, tracer #360).

Builds on ``_pack_leader``. Arrange: ``set_round 11`` during round 1, so the round after it is round 12 (stock
round_think() raises level.round_number when a round ends). Round 1's own zombies are then knifed (moved into
knife range, never extra spawns), as in ``_pack_leader.clear_round_one``. In round 12 the director promotes one
of the round's own zombies; its other zombies are given 1 health with ``zombie_health 1`` (Zombie Variants keep
theirs), moved into knife range and knifed. The Brute is moved with ``move_variant`` and shot with real shots.

A promoted zombie keeps stock ``round_spawn_failsafe()``, which kills a zombie that moves less than 24 units in
30 s of game time, and reads freeze_ai's pin as stuck: every pinned move uses ``move_variant ... hold``, except the
anti-stall check's.
"""

from __future__ import annotations

import math
import time

import _common as common
import _pack_leader as pl
from waw_harness import oracles
from waw_harness.scenarios import Scenario

FUNDS = 20000
FLOOR = common.FACTORY_OPEN_FLOOR
KNIFE_YAW = 90
SHOT_YAW = 0
SHOT_RANGE = 160
PARK_YAW = 25  # the second spot, 160 units out at yaw 25: 69 units from the first, so the stock failsafe
# sees it move (24) and the anti-stall sees progress (64)
ROUND_ONE_TIMEOUT_S = 240.0
BRUTE = "elite_brute"
VOLATILE = "elite_volatile"


def scenario(sid: str, title: str, *, timeout_s: float, map_name: str = "nazi_zombie_factory") -> Scenario:
    return Scenario(
        id=sid,
        title=title,
        map_name=map_name,
        tiers=("nightly",),
        dvars=common.ENHANCED_DVARS,
        launch_cmd="+map",
        fresh_boot=True,
        timeout_s=timeout_s,
    )


def ahead(spot, yaw: int, units: int) -> tuple[int, int, int]:
    x, y, z = spot
    a = math.radians(yaw)
    return (round(x + units * math.cos(a)), round(y + units * math.sin(a)), z)


KNIFE_TARGET = ahead(FLOOR, KNIFE_YAW, 48)
SHOT_TARGET = ahead(FLOOR, SHOT_YAW, SHOT_RANGE)
# Both SHOT_RANGE from FLOOR, so the same pitches reach the Brute at either; the host turns to face it.
PARK_YAWS = (SHOT_YAW, PARK_YAW)
PARK_SPOTS = tuple(ahead(FLOOR, yaw, SHOT_RANGE) for yaw in PARK_YAWS)
_next_spot = [0]


def arrange_round_12(ctx, kind: str | None = None) -> int:
    """Invulnerable host on the open floor, AI pinned; the round after this one is round 12. With kind, the round
    schedule's Elites are all that kind (force_elite <kind> plan): the kinds are otherwise drawn at random."""
    common.arrange_solo(ctx, points=FUNDS)
    ctx.wait_event("BZ_EVENT", "ROUND_START", since=ctx.tail.map_cursor(), timeout_s=60.0)
    if kind is not None:
        pin = ctx.send(f"force_elite {kind} plan")
        ctx.require("elite_kind_pinned", f"plan=elite_{kind}" in pin.ack.raw, pin.ack.raw)
    ctx.send("set_round 11")
    pl.stand(ctx, FLOOR, KNIFE_YAW)
    return ctx.tail.cursor()


def knife_one(ctx, mode: str = "firing_target") -> None:
    """One zombie moved into knife range and knifed. In a round where zombies are already fighting the host, the
    plain move keeps its enemy: firing_target's ClearEnemy() mid-swing trips stock animscripts\\melee.gsc."""
    ctx.send("zombie_health 1")
    ctx.send("spawn_zombie_at {} {} {} {}".format(*KNIFE_TARGET, mode).rstrip())
    ctx.send("freeze_ai 1")
    pl.stand(ctx, FLOOR, KNIFE_YAW)
    ctx.refocus()
    ctx.input.press("v", 0.15)


def clear_round_one(ctx, since: int) -> None:
    """Knife round 1's own zombies until round 12 starts."""
    started = None
    deadline = time.monotonic() + ROUND_ONE_TIMEOUT_S
    while started is None and time.monotonic() < deadline:
        if oracles.parse_ai(ctx.probe("ai")):
            knife_one(ctx)
        time.sleep(0.8)
        ctx.tail.poll()
        started = ctx.tail.first_since(since, "BZ_EVENT", "ROUND_START", round="12")
    ctx.require("round_12_started", started is not None, "round 1 did not end in time")


class Parker:
    """Moves the pinned Elite between two spots so neither the stock failsafe nor the anti-stall fires."""

    def __init__(self, ctx, every_s: float = 5.0, vid: str = BRUTE):
        self.ctx = ctx
        self.vid = vid
        self.every_s = every_s
        self.k = 0
        self.last = 0.0

    def tick(self, force: bool = False) -> None:
        now = time.monotonic()
        if not force and now - self.last < self.every_s:
            return
        self.last = now
        spot = PARK_SPOTS[self.k % 2]
        self.k += 1
        self.ctx.send("move_variant {} {} {} {} hold".format(self.vid, *spot))


def knife_the_rest(ctx, parker: Parker, timeout_s: float = 600.0) -> dict[str, str]:
    """Every other zombie of the round knifed and none left to come, with the Elite alive."""
    deadline = time.monotonic() + timeout_s
    settled = 0
    state = pl.variant(ctx)
    while time.monotonic() < deadline:
        parker.tick()
        state = pl.variant(ctx)
        ctx.require("elite_alive", parker.vid in state.get("variants", ""), str(state))
        if state.get("zombies") == "0" and state.get("zombie_total") == "0":
            settled += 1
            if settled >= 3:
                return state
            time.sleep(1.0)
            continue
        settled = 0
        if int(state.get("zombies", "0")) > 0:
            knife_one(ctx, mode="")
        time.sleep(0.8)
    ctx.require("round_cleared_but_the_brute", False, str(state))
    return state


def brute_health(ctx, want: str = BRUTE) -> int | None:
    for item in pl.variant(ctx).get("variants", "-").split("|"):
        vid, _, rest = item.partition("/")
        if vid == want:
            return int(rest.split("/")[0])
    return None


def fire(ctx, ads: bool) -> bool:
    """One real pull of the semi-auto pistol (ADS first when asked). True when the clip dropped."""
    before = pl.held_clip(ctx)
    ctx.refocus()
    if ads:
        with ctx.input.hold_button(3):
            time.sleep(0.6)
            with ctx.input.hold_button(1):
                time.sleep(0.3)
    else:
        with ctx.input.hold_button(1):
            time.sleep(0.3)
    time.sleep(0.6)
    after = pl.held_clip(ctx)
    return before is None or after is None or after < before


def shoot_brute(ctx, pitches, *, health: int | None = None, ads: bool = False, stop=None, vid: str = BRUTE) -> dict[str, str]:
    """Real shots at the pinned Brute SHOT_RANGE units out, one per pitch, until stop(state) is true. Each call
    parks it at the other of PARK_SPOTS, so a long run of shots never leaves it on one spot."""
    k = _next_spot[0] % 2
    _next_spot[0] += 1
    yaw = PARK_YAWS[k]
    extra = f" {health}" if health is not None else ""
    ctx.send("move_variant {} {} {} {}{} hold".format(vid, *PARK_SPOTS[k], extra or " 0"))
    ctx.send("freeze_ai 1")
    pl.reload(ctx)
    state = pl.variant(ctx)
    for pitch in pitches:
        pl.stand(ctx, FLOOR, yaw)
        ctx.send(f"face {yaw} {pitch}")
        for pull in range(2):
            if fire(ctx, ads):
                break
            common.record(ctx, f"shot_not_fired_pitch_{pitch}_{pull}", "")
        state = pl.variant(ctx)
        if stop is not None and stop(state):
            return state
    return state
