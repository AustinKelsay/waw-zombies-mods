"""Shi No Numa: round spawning survives moments with no active zombie spawner.

The zone manager keeps only the spawners of zones a player stands in, one thread per volume, each
adding or removing every second. Measured live (2026-12-08): in the attic before its door is bought,
one upstairs volume covers the player and another does not, so level.enemy_spawns flips between 4 and
0 every second (downstairs before the stairs are cleared it stays 0). A stock pick that landed on an
empty moment, ``RandomInt( level.enemy_spawns.size )``, was a script runtime error that killed the
round's spawn thread (no more zombies, the round never ends). The build now waits in round_spawning()
until a spawner is active again.

Arrange: Enhanced, solo, frozen zombies. Act: stand in the closed attic (teleport) through round 1.
Assert: the spawn list is seen empty, the round still spawns its zombies, and no script runtime error
(``no_fatal_engine_errors``; the same spot crashed titan_regen_sumpf three times before the fix).
"""

from __future__ import annotations

import time

import _common as common
from waw_harness.scenarios import Scenario

ATTIC = (10599, 964, -527)  # beyond the closed 1000-point attic door
SPAWNED = 6  # zombies alive (frozen) in the attic

SCENARIO = Scenario(
    id="sumpf_empty_spawn_zone",
    title="Shi No Numa: round spawning survives an empty spawner list",
    map_name="nazi_zombie_sumpf",
    tiers=("pr", "nightly"),
    dvars=common.ENHANCED_DVARS,
    launch_cmd="+map",
    fresh_boot=True,
    timeout_s=300.0,
    render_timeout_s=0.0,
)


def world(ctx) -> tuple[int, int, int]:
    w = ctx.probe("world")
    return int(w["enemy_spawns"]), int(w["ai"]), int(w["zombie_total"])


def run(ctx) -> None:
    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=500)

    with ctx.step("attic_through_round_start"):
        ctx.send(f"teleport {ATTIC[0]} {ATTIC[1]} {ATTIC[2]} 0 0")
        samples = []
        deadline = time.monotonic() + 120.0
        while time.monotonic() < deadline:
            samples.append(world(ctx))
            if sum(1 for s in samples if s[0] == 0) >= 10 and samples[-1][1] >= SPAWNED:
                break
            time.sleep(0.5)
        common.record(ctx, "attic_samples", samples)
        empties = sum(1 for s in samples if s[0] == 0)
        ctx.require("spawn_list_seen_empty", empties >= 10, f"empty samples={empties}")
        ctx.require("round_still_spawns", samples[-1][1] >= SPAWNED, str(samples[-6:]))
