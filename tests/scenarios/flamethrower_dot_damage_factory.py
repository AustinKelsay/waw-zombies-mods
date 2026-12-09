"""#127 / #299: the Flamethrower's burn tick, measured on Der Riese at round 10, near and far.

Arrange: round 10 (zombie health 1,045, the stock round-10 value that the Base Zombies formulas read through
``level.zombie_health``), an invulnerable host, every zombie pinned, and one 10,000-health target ``target0``
on the open floor. Act: a real 0.2 s left-click burst of the Flamethrower at the target 120u away (close,
within 192u), then the same target 230u away (far, beyond 192u). Each burst lights the target, and the burn
runs its four 1 s ticks.

Assert, per phase, from the burn's ``ELEM_FLAME_DOT`` telemetry: one zombie burns (a single tick=1 event), and
each of the four ticks carries ``bz_calc_flame_dot_damage`` for that range (close 292, far 160). From the
engine's damage ledger (``aa_enemy_damage_taken``, the running total of damage dealt to enemies): the ledger
rises by exactly the tick's damage right after each tick's event, which is the damage the tick applied. The
stock flamethrower stream keeps hitting for about a second after the click, and the fire it leaves on the floor
hits zombies that stand in it, so the ledger can also show stray damage that is not a tick. That damage is
recorded as ``stray``, and the target's health is recorded beside it; neither is asserted.

The expected numbers are pinned against the GSC formula in ``tests/test_bz_damage_live_contracts.py``.
"""

from __future__ import annotations

import time

import _common as common
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="flamethrower_dot_damage_factory",
    title="Flamethrower burn ticks at round 10: near 292 and far 160 damage, per the formula (#127)",
    map_name="nazi_zombie_factory",
    tiers=("nightly",),
    dvars=common.ENHANCED_DVARS,
    launch_cmd="+map",  # never +devmap
    fresh_boot=True,
    timeout_s=420.0,
    render_timeout_s=0.0,
)

WEAPON = "m2_flamethrower_zombie"
ROUND = 10
ROUND_HEALTH = 1045  # the stock round-10 zombie health (150, then +100 per round to 9, then +10%)
TARGET_HP = 10000  # far above any burn total, so the target never dies mid-measurement
TICKS = 4  # bz_get_flame_dot_ticks
FIRE_OUT_S = 12.0  # game time for the previous phase's stock flame to stop burning on the floor
BURST_S = 0.2  # one short click: a single ignition, so the burn runs exactly TICKS ticks
LEDGER = "aa_enemy_damage_taken"  # the engine's running total of damage dealt to enemies
# Expected per-tick damage at round 10 (bz_calc_flame_dot_damage with zhp = 1045, not upgraded).
EXPECTED = {"close": 292, "far": 160}
# Yaw 90 looks down +y on Der Riese's open courtyard floor (common.FACTORY_OPEN_FLOOR, as the Acid scenarios).
STAND = common.FACTORY_OPEN_FLOOR
YAW = 90
PHASES = (("close", 120), ("far", 230))  # distance ahead of the host, in units; close is within 192u


def _target(ctx, dist: int) -> None:
    x, y, z = STAND
    ctx.send(f"spawn_zombie_at {x} {y + dist} {z} target0 {TARGET_HP}")


def _health(ctx) -> int:
    raw = ctx.probe("ai")["target0"]
    ctx.require("target_alive", raw != "-", raw)
    return int(raw.split("/")[1])


def _ledger(ctx, cursor: int) -> int:
    ctx.tail.poll()
    values = ctx.tail.dvar_history(LEDGER, cursor)
    return int(values[-1]) if values else 0


def _quiet(ctx, max_s: float = 15.0) -> None:
    """Wait until the damage ledger holds still for a second: the last phase's stock flame has stopped."""
    deadline = time.monotonic() + max_s
    last = None
    while time.monotonic() < deadline:
        ctx.tail.poll()
        now = [d.offset for d in ctx.tail.dvars if d.name == LEDGER][-1:]
        if not now or now == last:
            return
        last = now
        time.sleep(1.0)


def _tick_steps(ctx, events) -> list[int | None]:
    """The ledger's rise right after each tick event: that tick's own DoDamage (the event is logged first)."""
    ctx.tail.poll()
    ledger = [(d.offset, int(d.value)) for d in ctx.tail.dvars if d.name == LEDGER]
    steps: list[int | None] = []
    for event in events:
        before = [v for offset, v in ledger if offset < event.offset]
        after = [v for offset, v in ledger if offset > event.offset]
        steps.append(after[0] - before[-1] if before and after else None)
    return steps


def _burn(ctx, label: str, dist: int, expected: int) -> None:
    # The stock flame leaves fire on the floor along its stream: a zombie moved into the last phase's fire
    # takes damage at once (the far target lost 342 HP on its spawn frame). Let that fire burn out first.
    _quiet(ctx)
    time.sleep(FIRE_OUT_S)
    _target(ctx, dist)
    common.settle(ctx)
    time.sleep(1.0)
    # Recorded, not required: the stock fire from the last phase can still reach the far spot.
    common.record(ctx, f"{label}_health_before_burst", _health(ctx))

    ctx.refocus()
    cursor = ctx.tail.cursor()
    with ctx.input.hold_button(1):
        time.sleep(BURST_S)

    ticks = [ctx.wait_event("BZ_EVENT", "ELEM_FLAME_DOT", since=cursor, timeout_s=10.0, tick="1")]
    # The stock flame hit is over; the next tick is 1 s away. Health and the ledger are read together.
    health_1, ledger_1 = _health(ctx), _ledger(ctx, cursor)
    for k in range(2, TICKS + 1):
        ticks.append(ctx.wait_event("BZ_EVENT", "ELEM_FLAME_DOT", since=cursor, timeout_s=10.0, tick=str(k)))
    health_4, ledger_4 = _health(ctx), _ledger(ctx, cursor)  # no tick follows the last one

    # One zombie burns: a spread to a second zombie would log its own tick=1 event.
    ctx.tail.poll()
    tick_1s = [e for e in ctx.tail.events_since(cursor, "BZ_EVENT", "ELEM_FLAME_DOT") if e.fields.get("tick") == "1"]
    ctx.check(f"{label}_one_zombie_burns", len(tick_1s) == 1, f"tick=1 events: {len(tick_1s)}")

    damages = [int(e.fields["damage"]) for e in ticks]
    close_flag = "1" if label == "close" else "0"
    ctx.check(f"{label}_ticks_flagged_{label}",
              all(e.fields.get("close") == close_flag and e.fields.get("upgraded") == "0" for e in ticks), ticks[0].raw)
    ctx.check(f"{label}_telemetry_ticks", damages == [expected] * TICKS, f"expected {expected} x{TICKS}, got {damages}")
    steps = _tick_steps(ctx, ticks)
    ctx.check(f"{label}_ledger_rises_by_each_tick", steps == damages, f"ledger rise per tick {steps}, telemetry {damages}")

    health_drop = health_1 - health_4
    ledger_drop = ledger_4 - ledger_1
    stray = ledger_drop - expected * (TICKS - 1)
    common.record(ctx, f"{label}_range_units", dist)
    common.record(ctx, f"{label}_expected_per_tick", expected)
    common.record(ctx, f"{label}_telemetry_damage", damages)
    common.record(ctx, f"{label}_ledger_rise_per_tick", steps)
    common.record(ctx, f"{label}_health_drop_ticks_2_to_{TICKS}", health_drop)  # informational: probe timing vs the ledger
    common.record(ctx, f"{label}_ledger_drop_ticks_2_to_{TICKS}", ledger_drop)
    common.record(ctx, f"{label}_stray_damage_not_a_tick", stray)


def run(ctx) -> None:
    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=20000)
        # A round must begin before the round's health is set: the stock round_think resets it.
        ctx.wait_event("BZ_EVENT", "ROUND_START", since=ctx.tail.map_cursor(), timeout_s=90.0)
        ctx.send(f"set_round {ROUND}")
        ctx.send(f"round_health {ROUND_HEALTH}")
        ctx.send(f"give_weapon {WEAPON}")
        time.sleep(2.5)  # raise animation
        x, y, z = STAND
        ctx.send(f"teleport {x} {y} {z} {YAW} 0")
        ctx.require("holding_flamethrower", ctx.probe("weapons").get("current") == WEAPON, WEAPON)

    for label, dist in PHASES:
        with ctx.step(f"burn_{label}"):
            _burn(ctx, label, dist, EXPECTED[label])
