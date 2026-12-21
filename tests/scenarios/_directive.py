"""Stage setup, display checks and Headhunter targets for both Gauntlet modes (ADR-0005, #107)."""

from __future__ import annotations

import _common as common
import _elite as el
import _elite_captures as views
import _pack_leader as pl
import _world_state as ws
from waw_harness import capture
from waw_harness.scenarios import Scenario

FUNDS = 20000
TARGET_HEALTH = 5000
FLOOR = el.FLOOR
SHOT_YAW = el.SHOT_YAW
TARGET = el.SHOT_TARGET  # 160 units out from the open floor
BODY_PITCHES = (7, 4, 11, 9, 2, 13)  # torso about 40 up at 160 units, from eye height
HEAD_PITCHES = (-1, -2, 0, -3, 1)
HEAD_LOCS = {"head", "helmet", "neck"}
ANNOUNCE = "DIRECTIVE: HEADHUNTER - headshots 2x, body shots 0.7x"


def gauntlet_dvars(map_short: str, *, cycle: int, stage: int, start_round: int, target_round: int,
                   prep_s: int = 0, extra: tuple[tuple[str, str], ...] = ()) -> tuple[tuple[str, str], ...]:
    """Run dvars that resume ``map_short`` as ``stage`` from ``start_round`` (as _elite_director does)."""
    others = [m for m in ("prototype", "asylum", "sumpf", "factory") if m != map_short]
    index = (stage - 1) % 4
    order = [*others[:index], map_short, *others[index:]]
    dvars = dict(ws.run_dvars(cycle, stage, order, ("gauntlet_test_target_round", str(target_round)),
                              ("gauntlet_test_prep_duration", str(prep_s)), *extra))
    # Fresh boots have no saved perks. Leave room for +map under WaW's command limit.
    if not dvars.get("gauntlet_player_perks"):
        dvars.pop("gauntlet_player_perks", None)
    dvars.setdefault("gauntlet_roguelite", "1")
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
    ctx.require("der_riese_pool", "headhunter" in roll.fields["pool"].split(","), roll.raw)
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
    # A frozen zombie can lean to either side of its origin. At this distance two
    # degrees cover about six units. Check the actual hit location after every shot.
    offsets = (0, -2, 2) if want_head else (0,)
    for yaw, pitch in ((SHOT_YAW + offset, pitch) for offset in offsets for pitch in pitches):
        if pl.held_clip(ctx) == 0:
            pl.reload(ctx)
        cursor = ctx.tail.cursor()
        before = target_health(ctx)
        pl.stand(ctx, FLOOR, SHOT_YAW)
        ctx.send(f"face {yaw} {pitch}")
        el.fire(ctx, ads)
        hits = [e for e in effects(ctx, cursor, "hit") if (e.fields.get("loc") in HEAD_LOCS) == want_head]
        if hits:
            return hits[0], before, target_health(ctx)
    return None, 0, 0


def arrange_target(ctx) -> None:
    common.arrange_solo(ctx, points=FUNDS)
    ctx.send("spawn_zombie_at {} {} {} target0 {}".format(*TARGET, TARGET_HEALTH))
    ctx.send("freeze_ai 1")
    pl.reload(ctx)


def stage_scenario(kind, short, ids, *, rogue=True, start=7, prep=12, extra=(), stage=2, cycle=1):
    options = [*extra, ("gauntlet_roguelite", str(int(rogue)))]
    if ids:
        options.append(("gauntlet_test_directive", ids))
    return Scenario(id=f"directive_{kind}_{short}", title=f"{kind} on {short} in Gauntlet (Roguelite={rogue})",
                    map_name=f"nazi_zombie_{short}", tiers=("nightly",), fresh_boot=True, launch_cmd="+map",
                    dvars=gauntlet_dvars(short, cycle=cycle, stage=stage, start_round=start, target_round=start + 6,
                                         prep_s=prep, extra=tuple(options)), timeout_s=600.0,
                    render_timeout_s=0.0 if short == "sumpf" else 150.0, boot_timeout_s=240.0)


def check_stage(ctx, ids):
    roll = ctx.wait_event("GAUNTLET_EVENT", "DIRECTIVE", since=0, timeout_s=60.0)
    common.record(ctx, "directive", roll.raw)
    ctx.require("rolled", roll.fields.get("ids") == ids, roll.raw)
    prep = ctx.wait_event("GAUNTLET_EVENT", "PREP_PHASE_START", since=roll.offset, timeout_s=90.0)
    name = ids.upper().replace("_", " ").replace(",", "+")
    ctx.wait_build_parity()
    probe = ctx.probe("directive")
    ctx.require("displayed", probe.get("prep") == name and name in probe.get("badge", ""), str(probe))
    return prep


def blackout(short, *, rogue):
    return stage_scenario("blackout", short, "blackout", rogue=rogue, prep=15,
                          extra=(("gauntlet_test_autoclear", "1"),))


def check_blackout(ctx):
    with ctx.step("fog"):
        prep = check_stage(ctx, "blackout")
        ctx.send("invuln 1")
        # The fog transition takes two game seconds. Shi No Numa can also hold its intro
        # over the running game for minutes, so require real scenery in the centre.
        pl.wait_game_ms(ctx, 3000)
        lit = views.wait_lit(ctx, views.DARK_INTRO_LIT_TIMEOUT_S if ctx.spec.map_name == "nazi_zombie_sumpf"
                             else views.LIT_TIMEOUT_S)
        ctx.require("visible_playfield", lit >= views.MIN_LUMA, str(lit))
        frame = ctx.capture("blackout_fog")
    with ctx.step("second_round_ammo"):
        drop = ctx.wait_event("GAUNTLET_EVENT", "DIRECTIVE_EFFECT", since=prep.offset,
                              timeout_s=150, event="full_ammo")
        ctx.require("ordinal_and_cap", (drop.fields["ordinal"], drop.fields["cap"]) == ("2", "5"), drop.raw)
        common.record(ctx, "forced_drop", drop.raw)
        ctx.capture("blackout_ammo")
        variance = capture.region_variance(capture.read_png(frame.path))
        ctx.require("nonblank_fog_frame", variance >= 20, str(variance))
