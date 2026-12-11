"""Shared steps for the Gauntlet Directive scenarios (Gauntlet ADR-0005, spec #107, tracer #426).

Each boots Der Riese as a Stage of a Run in progress, with a long test Prep Phase so real shots land on a
pinned, known-health ``target0`` zombie before the first round spawns anything.
"""

from __future__ import annotations

import _common as common
import _elite as el
import _pack_leader as pl
import _world_state as ws
from waw_harness.scenarios import Scenario

FUNDS = 20000
PREP_S = 120
TARGET_HEALTH = 5000
FLOOR = el.FLOOR
SHOT_YAW = el.SHOT_YAW
TARGET = el.SHOT_TARGET  # 160 units out from the open floor
BODY_PITCHES = (7, 4, 11, 9, 2, 13)  # torso about 40 up at 160 units, from eye height
HEAD_PITCHES = (0, -1, 1, -2, 2, -3, -1)
HEAD_LOCS = {"head", "helmet", "neck"}
ANNOUNCE = "DIRECTIVE: HEADHUNTER - headshots 2x, body shots 0.7x"


def gauntlet_dvars(map_short: str, *, cycle: int, stage: int, start_round: int, target_round: int,
                   prep_s: int = PREP_S, extra: tuple[tuple[str, str], ...] = ()) -> tuple[tuple[str, str], ...]:
    """Run dvars that resume ``map_short`` as ``stage`` from ``start_round`` (as _elite_director does)."""
    others = [m for m in ("prototype", "asylum", "sumpf", "factory") if m != map_short]
    order = [*others[: stage - 1], map_short, *others[stage - 1:]]
    dvars = dict(ws.run_dvars(cycle, stage, order, ("gauntlet_test_target_round", str(target_round)),
                              ("gauntlet_test_prep_duration", str(prep_s)), *extra))
    dvars.update(gauntlet_start_round=str(start_round), gauntlet_total_rounds=str(start_round - 1),
                 gauntlet_target_round=str(target_round))
    return tuple(dvars.items())


def scenario(sid: str, title: str, dvars, *, timeout_s: float) -> Scenario:
    return Scenario(id=sid, title=title, map_name="nazi_zombie_factory", tiers=("nightly",), dvars=dvars,
                    launch_cmd="+map", fresh_boot=True, timeout_s=timeout_s)


def effects(ctx, since: int, event: str) -> list:
    ctx.tail.poll()
    return [e for e in ctx.tail.events_since(since, "GAUNTLET_EVENT", "DIRECTIVE_EFFECT") if e.fields.get("event") == event]


def require_roll(ctx, *, stage: int, forced: bool):
    roll = ctx.wait_event("GAUNTLET_EVENT", "DIRECTIVE", since=0, timeout_s=60.0)
    common.record(ctx, "directive", roll.raw)
    ctx.require("headhunter_rolled", roll.fields.get("ids") == "headhunter", roll.raw)
    ctx.require("stage", roll.fields.get("stage") == str(stage), roll.raw)
    ctx.require("forced" if forced else "natural_roll", roll.fields.get("forced") == ("1" if forced else "0"), roll.raw)
    ctx.require("der_riese_pool", forced or roll.fields.get("pool") == "headhunter", roll.raw)
    apply = ctx.wait_event("GAUNTLET_EVENT", "DIRECTIVE_EFFECT", since=roll.offset, timeout_s=10.0, event="apply")
    ctx.require("badge_suffix", apply.fields.get("badge") == "HEADHUNTER" and ";badge= HEADHUNTER" in apply.raw, apply.raw)
    return roll


def require_prep_announcement(ctx, roll) -> dict[str, str]:
    """Prep Phase start: the bold announcement, the badge suffix and the banner tail, frame-captured."""
    prep = ctx.wait_event("GAUNTLET_EVENT", "PREP_PHASE_START", since=roll.offset, timeout_s=90.0)
    announce = ctx.wait_event("GAUNTLET_EVENT", "DIRECTIVE_EFFECT", since=roll.offset, timeout_s=10.0,
                              event="announce", when="prep")
    common.record(ctx, "announce_prep", announce.raw)
    ctx.require("announce_text", announce.fields.get("text") == ANNOUNCE, announce.raw)
    ctx.wait_build_parity()  # the Enhanced Mode parity menu off the screen first
    ctx.capture("prep_banner_badge_announcement")
    probe = ctx.probe("directive")
    common.record(ctx, "probe_directive", probe)
    ctx.require("probe_ids", probe.get("ids") == "headhunter", str(probe))
    ctx.require("probe_badge", " S" in probe.get("badge", "") and "HEADHUNTER | Next: " in probe.get("badge", ""), str(probe))
    ctx.require("probe_prep", probe.get("prep") == "HEADHUNTER", str(probe))
    common.record(ctx, "prep", prep.raw)
    return probe


def target_health(ctx) -> int | None:
    slot = ctx.probe("ai").get("target0", "-")
    if slot in ("", "-"):
        return None
    return int(slot.split("/")[1])


def shot_until(ctx, pitches, *, want_head: bool, ads: bool) -> tuple[object, int, int]:
    """Real pistol shots at the pinned target0 until a Headhunter hit of the wanted kind is logged.
    Returns (hit event, health before the shot, health after)."""
    for pitch in pitches:
        cursor = ctx.tail.cursor()
        before = target_health(ctx)
        pl.stand(ctx, FLOOR, SHOT_YAW)
        ctx.send(f"face {SHOT_YAW} {pitch}")
        el.fire(ctx, ads)
        hits = [e for e in effects(ctx, cursor, "hit") if (e.fields.get("loc") in HEAD_LOCS) == want_head]
        if hits:
            return hits[0], before, target_health(ctx)
        if before is not None and target_health(ctx) not in (None, before):
            pl.reload(ctx)  # a hit of the other kind landed; the next pitch tries again
    return None, 0, 0


def arrange_target(ctx) -> None:
    common.arrange_solo(ctx, points=FUNDS)
    ctx.send("spawn_zombie_at {} {} {} target0 {}".format(*TARGET, TARGET_HEALTH))
    ctx.send("freeze_ai 1")
    pl.reload(ctx)
