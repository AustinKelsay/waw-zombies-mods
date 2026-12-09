"""#127 / #299: the Acid Sprayer's direct hit and puddle tick, measured on Der Riese at round 10.

Arrange: round 10 (zombie health 1,045, the stock round-10 value that the Base Zombies formulas read through
``level.zombie_health``), an invulnerable host, every zombie pinned, and one 10,000-health target ``target0``
60u ahead on the open floor. Act: a real 0.3 s left-click burst of the Acid Sprayer, aimed at the floor 60 degrees down. Each puddle (radius
128) has a direct splash (radius 84) at its impact, then ticks every 0.25 s for its 6 s life, which is 24 ticks.
The burst lays one or more puddles (one per shot, and one per 450 ms of stream).

Assert: every puddle's telemetry (``ELEM_ACID_PUDDLE``) carries ``direct_dmg`` 128 and ``tick_dmg`` 40, the
formulas for the base Sprayer at 1,045 HP (``bz_calc_acid_direct_damage``, ``bz_calc_acid_tick_damage``), and
every ``ELEM_ACID_TICK`` carries damage 40. From the target's health: over a 2 s window of game time after the
burst (no shot in it), the target loses whole 40 HP ticks, and the count is what the puddles' 250 ms tick
cadence gives (each puddle ticks 8 or 9 times in 2 s). The direct splash is the spawn-frame hit and is read
from the telemetry; the Sprayer's own shot damage (its stock hits on the target) falls before the window.

The expected numbers are pinned against the GSC formulas in ``tests/test_bz_damage_live_contracts.py``.
"""

from __future__ import annotations

import time

import _common as common
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="acid_sprayer_damage_factory",
    title="Acid Sprayer direct hit 128 and puddle ticks of 40 at round 10, per the formula (#127)",
    map_name="nazi_zombie_factory",
    tiers=("nightly",),
    dvars=common.ENHANCED_DVARS,
    launch_cmd="+map",  # never +devmap
    fresh_boot=True,
    timeout_s=420.0,
    render_timeout_s=0.0,
)

WEAPON = "bz_acid_sprayer"
ROUND = 10
ROUND_HEALTH = 1045  # the stock round-10 zombie health (150, then +100 per round to 9, then +10%)
TARGET_HP = 10000  # far above the puddles' total, so the target never dies mid-measurement
PUDDLE_TICK_INTERVAL_S = 0.25  # bz_elem_new_acid_puddle_think
PUDDLE_DURATION_S = 6.0  # bz_get_acid_puddle_duration
TICKS = int(PUDDLE_DURATION_S / PUDDLE_TICK_INTERVAL_S)  # 24
BURST_S = 0.3  # a short click: the shot's puddle, plus any the stream's 450 ms cooldown admits
TICK_WINDOW_MS = 2000  # a window of game time after the burst: eight ticks per puddle
# Expected at round 10 (zhp 1045), base Sprayer: direct 12.25% = 128, floor 69; tick 3.92% = 40, floor 22.
EXPECTED_DIRECT = 128
EXPECTED_TICK = 40
# Yaw 90 looks down +y on Der Riese's open courtyard floor (common.FACTORY_OPEN_FLOOR, as the Acid FX scenario).
STAND = common.FACTORY_OPEN_FLOOR
YAW = 90
SPRAY_PITCH = 60  # the stream lands ~35u ahead, inside the 84u direct splash of a target 60u ahead
TARGET_AHEAD = 60


def _game_ms(ctx) -> int:
    return int(ctx.send("ping").ack.fields["t"])


def _health(ctx) -> int:
    raw = ctx.probe("ai")["target0"]
    ctx.require("target_alive", raw != "-", raw)
    return int(raw.split("/")[1])


def run(ctx) -> None:
    x, y, z = STAND
    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=20000)
        # A round must begin before the round's health is set: the stock round_think resets it.
        ctx.wait_event("BZ_EVENT", "ROUND_START", since=ctx.tail.map_cursor(), timeout_s=90.0)
        ctx.send(f"set_round {ROUND}")
        ctx.send(f"round_health {ROUND_HEALTH}")
        ctx.send(f"give_weapon {WEAPON}")
        time.sleep(2.5)  # raise animation
        ctx.send(f"teleport {x} {y} {z} {YAW} {SPRAY_PITCH}")
        ctx.require("holding_acid", ctx.probe("weapons").get("current") == WEAPON, WEAPON)
        ctx.send(f"spawn_zombie_at {x} {y + TARGET_AHEAD} {z} target0 {TARGET_HP}")
        common.settle(ctx)
        time.sleep(1.0)
        ctx.require("target_full", _health(ctx) == TARGET_HP, f"health {_health(ctx)}")

    with ctx.step("act_spray_puddle"):
        ctx.refocus()
        cursor = ctx.tail.cursor()
        with ctx.input.hold_button(1):
            time.sleep(BURST_S)
        ctx.wait_event("BZ_EVENT", "ELEM_ACID_PUDDLE", since=cursor, timeout_s=10.0)
        time.sleep(0.5)  # the burst has ended; the puddles' direct splash is in the ledger

        ctx.tail.poll()
        puddles = [e.fields for e in ctx.tail.events_since(cursor, "BZ_EVENT", "ELEM_ACID_PUDDLE")]
        # The Sprayer lays a puddle on every shot as well as on the stream's cooldown, so one burst can lay
        # several; each has its own direct splash and its own 24 ticks.
        ctx.require("puddle_laid", len(puddles) >= 1, "no ELEM_ACID_PUDDLE in the burst")
        for event in puddles:
            ctx.require("puddle_base_sprayer", event.get("pap") == "0" and event.get("dpap") == "0", str(event))
            ctx.require("telemetry_direct", int(event.get("direct_dmg", -1)) == EXPECTED_DIRECT, str(event))
            ctx.require("telemetry_tick", int(event.get("tick_dmg", -1)) == EXPECTED_TICK, str(event))
            ctx.require("puddle_hit_target", int(event.get("hits", 0)) >= 1, str(event))
        common.record(ctx, "puddles", len(puddles))

        # Ticks, measured on the game clock: a 2 s window after the burst, with no shot in it, so the target
        # loses only puddle ticks. Pings carry GetTime() (ms) in their acknowledgements.
        n = len(puddles)
        t_a = _game_ms(ctx)
        h_a = _health(ctx)
        while _game_ms(ctx) - t_a < TICK_WINDOW_MS:
            time.sleep(0.1)
        t_b = _game_ms(ctx)
        h_b = _health(ctx)
        window = t_b - t_a
        lost = h_a - h_b
        # Each puddle ticks once per 250 ms of game time, so in the window it ticks floor(W/250) or one more times.
        per_puddle_lo = window // int(PUDDLE_TICK_INTERVAL_S * 1000)
        ticks_lo, ticks_hi = n * per_puddle_lo, n * (per_puddle_lo + 1)
        common.record(ctx, "tick_window_ms", window)
        common.record(ctx, "tick_window_lost", lost)
        common.record(ctx, "tick_window_ticks_range", [ticks_lo, ticks_hi])
        common.record(ctx, "health_at_window_start", h_a)
        ctx.require(
            "puddle_ticks_in_window",
            lost % EXPECTED_TICK == 0 and ticks_lo * EXPECTED_TICK <= lost <= ticks_hi * EXPECTED_TICK,
            f"target lost {lost} HP in {window} ms with {n} puddle(s); expected {ticks_lo}-{ticks_hi} ticks of "
            f"{EXPECTED_TICK} HP",
        )
        ticks = [e.fields for e in ctx.tail.events_since(cursor, "BZ_EVENT", "ELEM_ACID_TICK")]
        common.record(ctx, "tick_events", len(ticks))
        ctx.require("tick_telemetry_damage", len(ticks) >= 1 and all(t.get("damage") == str(EXPECTED_TICK) for t in ticks),
                    str([t.get("damage") for t in ticks]))
