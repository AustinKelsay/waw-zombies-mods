"""Wunderwaffe streamed sounds play without an engine error (#281, Base Zombies ADR-0012 review S5). RUN ON THE RIG.

``tesla_sounds_<mode>_<map>`` boots one Stock Map (Gauntlet on all four, held in Prep so no round runs; Classic on
Shi No Numa and Der Riese, the gun's native maps) and, with ``developer 1``:

- gives the Wunderwaffe through the test agent, empties its clip of 3 with real left clicks at the ground ahead
  (fire, last-shot fire, flux, projectile loop and impact), and reloads it with a real R (the reload notetrack
  aliases), requiring the clip to refill;
- plays each of the 18 aliases ``mod.ff`` ships (``box_weapons.BOX_SOUND_ALIASES``) through ``play_sound``, which
  covers the npc fire aliases a co-op guest's shots would play on the host;
- fails on any ``Invalid file`` line or missing-sound line from the first shot on, and on any fatal console line.

The harness cannot hear: an operator listens for what the PR lists.
"""

from __future__ import annotations

import re
import time

import _box_union
import _common as common
import _matrix
import box_weapons
from waw_harness.scenarios import Scenario

CLIP = 3
FIRST_RAISE_S = 2.6  # tesla_gun firstRaiseTime 2.5
# "### Invalid file (incorrect length) sound/...wav" (#281) and "... (bad header) ...", plus the missing-sound shapes.
SOUND_ERROR_RE = re.compile(
    r"(?i)invalid file|(unknown|missing|couldn't find|can't find|unable to find|not found|stream).*(sound|snd|alias|\.wav)"
)
MODES = ("gauntlet", "classic")


def dvars(mode: str, short: str) -> tuple[tuple[str, str], ...]:
    if mode == "classic":
        return common.CLASSIC_DVARS + (("developer", "1"),)
    # Prep for the whole check: no round runs, so nothing but the Wunderwaffe makes a sound line.
    return _matrix.gauntlet_dvars(short) + (("gauntlet_test_prep_duration", "600"), ("developer", "1"))


def scenario(mode: str, short: str) -> Scenario:
    plan = _matrix.PLANS[short]
    return Scenario(
        id=f"tesla_sounds_{mode}_{short}",
        title=f"{mode.capitalize()} {plan.map_name}: Wunderwaffe sounds stream without an engine error (#281)",
        map_name=plan.map_name,
        tiers=("nightly",),
        dvars=dvars(mode, short),
        launch_cmd="+map",
        fresh_boot=True,
        timeout_s=600.0 if short == "sumpf" else 420.0,
        render_timeout_s=0.0 if short == "sumpf" else None,  # sounds and probes need no faded-in world
    )


def held_clip(ctx) -> int:
    weapons = ctx.probe("weapons")
    clips = dict(item.rsplit(":", 1) for item in weapons.get("clips", "-").split(",") if ":" in item)
    return int(clips.get(weapons.get("current", ""), "-1"))


def ready_wunderwaffe(ctx, max_s: float = 300.0) -> None:
    """The Wunderwaffe in hand with a full clip, past its first raise. Shi No Numa's Classic intro takes the
    gun back out of the player's hands until it ends, so give it again until it stays."""
    deadline = time.time() + max_s
    weapons: dict[str, str] = {}
    while time.time() < deadline:
        ctx.send("give_weapon tesla_gun")
        time.sleep(FIRST_RAISE_S)  # a click during the first raise fires nothing
        weapons = ctx.probe("weapons")
        if weapons.get("current") == "tesla_gun" and held_clip(ctx) == CLIP:
            common.record(ctx, "wunderwaffe_ready_after_s", round(max_s - (deadline - time.time()), 1))
            return
        time.sleep(5.0)
    ctx.require("wunderwaffe_ready", False, str(weapons))


def empty_clip(ctx) -> int:
    """Fire the clip of 3 with real left clicks at the ground ahead; returns the clip left (0 when emptied)."""
    clip = CLIP
    for _click in range(CLIP + 3):  # a click during the 1 s fireTime is lost: click until the clip is empty
        ctx.refocus()
        with ctx.input.hold_button(1):
            time.sleep(0.2)
        time.sleep(1.6)  # fireTime 1 s, then projectile flight, impact and the flux tail
        clip = held_clip(ctx)
        if clip == 0:
            break
    return clip


def reload_clip(ctx) -> int:
    """Reload with a real R; returns the clip once it refills (or after reloadTime and a margin)."""
    ctx.refocus()
    ctx.input.press("r", 0.1)
    deadline = time.time() + 10.0  # reloadTime 6 s
    clip = held_clip(ctx)
    while time.time() < deadline and (clip := held_clip(ctx)) != CLIP:
        time.sleep(0.4)
    time.sleep(1.0)  # the last notetrack (back to idle)
    return clip


def sound_errors(ctx, start: int) -> list[str]:
    ctx.tail.poll()
    return [line.strip() for line in ctx.tail.text[start:].splitlines() if SOUND_ERROR_RE.search(line)]


def arrange(ctx, mode: str, short: str) -> int:
    """Booted, bridged, invulnerable, AI frozen, at the map's lane facing the ground ahead, the Wunderwaffe in hand
    with a full clip. Returns the console offset from just before the gun was given."""
    plan = _matrix.PLANS[short]
    lane = _box_union.LANES[short]
    if mode == "gauntlet":
        stage = ctx.wait_event("GAUNTLET_EVENT", "STAGE_INIT", since=0, timeout_s=60.0, map=plan.map_name)
        common.record(ctx, "stage_init", stage.fields)
        ctx.wait_build_parity()  # the parity menu would take the clicks below (Enhanced Mode only)
    ctx.send("ping")
    ctx.send("invuln 1")
    ctx.send("freeze_ai 1")
    common.stand_at(ctx, lane.stand, lane.yaw)
    ctx.send(f"face {lane.yaw} 25")  # the ground a few metres ahead: the projectile lands and impacts
    ctx.tail.poll()
    start = len(ctx.tail.text)
    ready_wunderwaffe(ctx)
    return start


def runner(mode: str, short: str):
    def run(ctx) -> None:
        with ctx.step("arrange"):
            start = arrange(ctx, mode, short)

        with ctx.step("fire_clip"):
            clip = empty_clip(ctx)
            common.record(ctx, "clip_after_firing", clip)
            ctx.require("clip_emptied", clip == 0, f"clip {clip}")

        with ctx.step("reload"):
            clip = reload_clip(ctx)
            common.record(ctx, "clip_after_reload", clip)
            ctx.require("reloaded", clip == CLIP, f"clip {clip}")

        with ctx.step("play_every_alias"):
            for alias in box_weapons.BOX_SOUND_ALIASES:
                ctx.send(f"play_sound {alias}")
                time.sleep(0.6)
            time.sleep(1.5)

        with ctx.step("assert_no_sound_errors"):
            bad = sound_errors(ctx, start)
            common.record(ctx, "sound_error_lines", bad[:20])
            ctx.require("no_wunderwaffe_sound_errors", not bad, "; ".join(bad[:3]))
            errors = ctx.tail.fatal_errors(0)
            ctx.require("no_fatal_console_lines", not errors, "; ".join(errors[:3]))

    return run
