"""Pack Leader in a rescheduled Zombie Gauntlet / Gauntlet Roguelite Hellhound Round (ADR-0013, #268).

Boots the map as Cycle 1 Stage 4 of a Run in progress, with a high start round and the Stage's target
round one above it, so ``compute_next_dog_round`` clamps the Hellhound Round onto the target round (the
Stage's last round). The test autoclear kills each round's enemies, the Pack Leader among them, so the
Stage clears as soon as the Hellhound Round ends and the Run moves on to Nacht der Untoten (Cycle 2's
first Stage, ``gauntlet_test_next_cycle_order``).

Assert: the schedule (``HIGH_ROUND_APPLIED next_dog_round``) is the target round and that round is a
Hellhound Round with live stock hounds; exactly one Pack Leader spawns there with the solo health for the
round and dies before the Stage clears; after the Stage Transition, Nacht has no Pack Leader through its
prep phase and first round, and no Pack Leader event (from round 12 its ordinary rounds may promote Elites, #361).
"""

from __future__ import annotations

import time

import _common as common
import _pack_leader as pl
import _world_state as ws
from waw_harness.scenarios import Scenario

NEXT_MAP = "nazi_zombie_prototype"
PREP_S = 8


def scenario(short: str, *, start_round: int, roguelite: bool) -> Scenario:
    others = [m for m in ("prototype", "asylum", "sumpf", "factory") if m != short]
    order = [*others, short]
    target = start_round + 1
    extra = [
        ("gauntlet_test_target_round", str(target)),
        ("gauntlet_test_prep_duration", str(PREP_S)),
        ("gauntlet_test_autoclear", "1"),
        ("gauntlet_test_next_cycle_order", ws.names(["prototype", *[m for m in others if m != "prototype"], short])),
    ]
    if roguelite:
        extra.append(("gauntlet_roguelite", "1"))
    # One value per name: WaW's startup command buffer is bounded (see _hellhound_round).
    dvars = dict(ws.run_dvars(1, 4, order, *extra))
    dvars.update(gauntlet_start_round=str(start_round), gauntlet_total_rounds=str(start_round - 1),
                 gauntlet_target_round=str(target))
    mode = "Roguelite" if roguelite else "Gauntlet"
    return Scenario(
        id=f"pack_leader_{mode.lower()}_{short}",
        title=f"{mode} on nazi_zombie_{short}: the rescheduled Hellhound Round {target} brings one Pack Leader, "
              f"and none follows the Stage Transition to Nacht (#268)",
        map_name=f"nazi_zombie_{short}",
        tiers=("nightly",),
        dvars=tuple(dvars.items()),
        launch_cmd="+map",
        fresh_boot=True,
        timeout_s=1500.0,
        render_timeout_s=0.0 if short == "sumpf" else None,
    )


def run(ctx, *, health: str) -> None:
    with ctx.step("arrange"):
        setup = ctx.wait_event("GAUNTLET_EVENT", "HIGH_ROUND_APPLIED", since=0, timeout_s=45)
        start_round = int(setup.fields["start_round"])
        dog_round = int(setup.fields["next_dog_round"])
        ctx.require("dog_round_on_the_target_round", dog_round == start_round + 1, setup.raw)
        common.arrange_solo(ctx, points=ws.FUNDS, freeze=False)
        since = setup.offset

    with ctx.step("pack_leader_in_the_hellhound_round"):
        spawn = ctx.wait_event("BZ_EVENT", "VARIANT", since=since, timeout_s=900.0, event="spawn")
        ctx.require("spawn_round", spawn.fields.get("round") == str(dog_round), spawn.raw)
        ctx.require("spawn_health", spawn.fields.get("health") == health, spawn.raw)
        common.record(ctx, "spawn", spawn.raw)
        dogs, state = 0, {}
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline and dogs == 0:
            state = pl.variant(ctx)
            dogs = int(state.get("dogs", "0"))
            time.sleep(0.25)
        ctx.require("live_stock_hounds", dogs > 0, str(state))
        death = ctx.wait_event("BZ_EVENT", "VARIANT", since=spawn.offset, timeout_s=240.0, event="death")
        common.record(ctx, "death", death.raw)

    with ctx.step("stage_clears_after_the_hellhound_round"):
        clear = ctx.wait_event("GAUNTLET_EVENT", "STAGE_CLEAR", since=death.offset, timeout_s=300.0)
        ctx.require("cleared_on_the_hellhound_round", clear.fields.get("completed_round") == str(dog_round), clear.raw)
        ctx.require("next_map_is_nacht", clear.fields.get("next_map") == NEXT_MAP, clear.raw)
        ctx.require("one_pack_leader_only", len(pl.variant_events(ctx, since, "spawn")) == 1, "")
        ctx.require("never_needed_removing", pl.variant_events(ctx, since, "removed") == [], "")
        pl.no_missing_assets(ctx)

    with ctx.step("no_pack_leader_on_the_next_map"):
        stage = ctx.wait_event("GAUNTLET_EVENT", "STAGE_INIT", since=clear.offset, timeout_s=PREP_S + 300.0, map=NEXT_MAP)
        ws.ready(ctx)
        cursor = stage.offset
        first = ctx.wait_event("BZ_EVENT", "ROUND_START", since=stage.offset, timeout_s=240.0)
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            state = pl.variant(ctx)
            # Nacht's Stage starts past round 12, so it may promote Elites (#361); only the Pack Leader is barred.
            ctx.require("no_pack_leader", "pack_leader" not in state.get("variants", "-"), str(state))
            time.sleep(1.0)
        ctx.tail.poll()
        events = [e for e in ctx.tail.events_since(cursor, "BZ_EVENT", "VARIANT") if e.fields.get("id") == "pack_leader"]
        ctx.require("no_pack_leader_events", events == [], "; ".join(e.raw for e in events[:3]))
        common.record(ctx, "next_map", {"stage": stage.raw, "first_round": first.raw})
        ctx.capture("next_map_no_pack_leader")
        errors = ctx.tail.fatal_errors(stage.offset)
        ctx.require("no_script_errors", not errors, "; ".join(errors[:3]))
