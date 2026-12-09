"""#127: the base Cryo Cannon chains to nine zombies and freezes them for 5 s, measured on Der Riese at round 10.

Arrange: round 10 (zombie health 1,045, the stock round-10 value that the Base Zombies formulas read through
``level.zombie_health``), an invulnerable host, every zombie pinned, and ten 10,000-health zombies in a line
20u apart straight ahead of the host (150u to 330u, on the open floor). Act: a real 0.2 s left-click burst of
the Cryo Cannon. The cone's seed is the nearest zombie; the chain then runs down the line.

Assert, from the cannon's ``ELEM_CRYO_FREEZE`` telemetry: the chain holds nine zombies (the base cap,
``bz_get_cryo_max_chain``) and no more, the freeze lasts 5.0 s (``bz_get_cryo_freeze_duration``), and the blast
damage is 658 (``bz_calc_cryo_blast_damage`` at 1,045 HP, base: 63%, floor 490). Health is read from the
tenth zombie, the walker at the far end, which the chain must leave alone, to show the cap is real.

The expected numbers are pinned against the GSC formulas in ``tests/test_bz_damage_live_contracts.py``.
"""

from __future__ import annotations

import time

import _common as common
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="cryo_cannon_chain_factory",
    title="Cryo Cannon at round 10: a nine-zombie chain, a 5 s freeze and 658 blast damage (#127)",
    map_name="nazi_zombie_factory",
    tiers=("nightly",),
    dvars=common.ENHANCED_DVARS,
    launch_cmd="+map",  # never +devmap
    fresh_boot=True,
    timeout_s=420.0,
    render_timeout_s=0.0,
)

WEAPON = "bz_cryo_cannon"
ROUND = 10
ROUND_HEALTH = 1045
TARGET_HP = 10000
ZOMBIES = 10
SPACING = 20
FIRST_AHEAD = 150
MAX_CHAIN = 9  # bz_get_cryo_max_chain, base
DURATION_S = 5.0  # bz_get_cryo_freeze_duration
BLAST_DMG = 658  # bz_calc_cryo_blast_damage(10, 1045, no pap, no dpap)
BURST_S = 0.2
# Yaw 90 looks down +y on Der Riese's open courtyard floor (common.FACTORY_OPEN_FLOOR, as the Acid scenarios).
STAND = common.FACTORY_OPEN_FLOOR
YAW = 90


def _line(ctx) -> list[tuple[int, int, int]]:
    x, y, z = STAND
    return [(x, y + FIRST_AHEAD + SPACING * i, z) for i in range(ZOMBIES)]


def _health(ctx, key: str) -> int:
    raw = ctx.probe("ai")[key]
    ctx.require(f"{key}_alive", raw != "-", raw)
    return int(raw.split("/")[1])


def _slot(i: int) -> str:
    """Named target slots for the nearest five; the fifth-from-last is the walker, the far end of the line."""
    if i < 5:
        return f"target{i}"
    if i == ZOMBIES - 1:
        return "walker"
    return "new"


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
        ctx.require("holding_cryo", ctx.probe("weapons").get("current") == WEAPON, WEAPON)
        # The line, nearest first: target0..target4 are named slots, the nine nearest are the chain's
        # ceiling, and the walker is the tenth, the one the chain must leave alone.
        for i, (zx, zy, zz) in enumerate(_line(ctx)):
            ctx.send(f"spawn_zombie_at {zx} {zy} {zz} {_slot(i)} {TARGET_HP}")
        common.settle(ctx)
        time.sleep(1.0)
        ctx.require("line_placed", _health(ctx, "target0") == TARGET_HP and _health(ctx, "walker") == TARGET_HP,
                    str(ctx.probe("ai")))

    with ctx.step("act_cryo_burst"):
        ctx.refocus()
        cursor = ctx.tail.cursor()
        with ctx.input.hold_button(1):
            time.sleep(BURST_S)
        event = ctx.wait_event("BZ_EVENT", "ELEM_CRYO_FREEZE", since=cursor, timeout_s=10.0)
        f = event.fields
        common.record(ctx, "cryo_freeze", f)
        ctx.require("cryo_base", f.get("pap") == "0" and f.get("dpap") == "0", event.raw)
        ctx.require("chain_cap", f.get("max_chain") == str(MAX_CHAIN), event.raw)
        ctx.require("chain_nine", f.get("chains") == str(MAX_CHAIN), f"chains={f.get('chains')} (want {MAX_CHAIN}): {event.raw}")
        ctx.require("freeze_5s", abs(float(f.get("duration", "0")) - DURATION_S) < 1e-6, event.raw)
        ctx.require("blast_658", f.get("damage") == str(BLAST_DMG), event.raw)
        ctx.require("nine_frozen", f.get("frozen") == str(MAX_CHAIN), event.raw)
        time.sleep(1.0)
        # The chain takes the nearest nine, so the tenth (the walker, at the far end) must be untouched.
        far = _health(ctx, "walker")
        common.record(ctx, "far_zombie_health", far)
        ctx.require("far_end_untouched", far == TARGET_HP, f"walker health {far}")
