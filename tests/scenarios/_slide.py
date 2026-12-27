"""Shared Sprint-to-crouch Slide live steps (#169): a real Shift + W run-up, then a real C crouch.

The origin trace's ``speed_prof`` is the mean flat speed of each 10-tick (0.5 s) slice. Measured on
the rig (2026-12-03): walking 170-195 u/s, sprinting about 285 u/s, and a stock crouch out of a
sprint about 95-120 u/s. A slide starts at about sprint speed and decays to crouch speed over 0.9 s,
so the slices after the crouch run far faster than a stock crouch.
"""

from __future__ import annotations

import time

import _common as common

# Eastbound from the Perk Station approach across the flat middle of the courtyard.
SPOT = (-245, -140, 1)
FACE_YAW = 0
# Westbound toward the Perk Station kiosk, with room to reach sprint speed before the slide.
KIOSK_RUNUP = (0, -140, 1)
KIOSK_YAW = 180
# The east wall at x=210 can interrupt the last tick of the slide or the air-speed
# window. A half-second run-up reaches sprint speed with another ~85u to spare.
RUNUP_TICKS = 10
KIOSK_RUNUP_TICKS = 16
AFTER_CROUCH_TICKS = 32  # the slide (0.9 s), then ordinary crouched movement
STAMINA_S = 4.0
SLIDE_MIN_DIST = 150  # a stock crouch out of a sprint covers about 100u in 0.9 s
CROUCH_SLICE_MAX = 135  # measured stock slices after the crouch: 94-120 u/s (2026-12-03)
WALK_SLICE_MIN = 160  # measured walking 170-195 u/s
WALK_SLICE_MAX = 205


def slices(profile: dict) -> list[int]:
    return [int(v) for v in profile.get("speed_prof", "").split(",") if v.lstrip("-").isdigit()]


def stand_up(ctx) -> None:
    ctx.input.press("space", 0.1)
    time.sleep(0.6)


def run_and_crouch(ctx, label: str, *, sprint: bool = True,
                   spot: tuple[int, int, int] = SPOT, yaw: int = FACE_YAW) -> dict:
    """Run up with real input for a fixed number of server ticks, then crouch and trace the slide."""
    ctx.send("health 100")
    time.sleep(STAMINA_S)
    common.stand_at(ctx, spot, yaw)
    cursor = ctx.tail.cursor()
    runup = ctx.start_trace("origin", KIOSK_RUNUP_TICKS if spot == KIOSK_RUNUP else RUNUP_TICKS)
    ctx.refocus()
    try:
        if sprint:
            ctx.input.key_down("Shift_L")
        ctx.input.key_down("w")
        ctx.wait_trace(runup)
        ctx.input.press("c", 0.15)
        if sprint:
            ctx.input.key_up("Shift_L")
        trace = ctx.start_trace("origin", AFTER_CROUCH_TICKS)
        profile = ctx.wait_trace(trace)
    finally:
        ctx.input.key_up("w")
        ctx.input.key_up("Shift_L")
    ctx.tail.poll()
    starts = ctx.tail.events_since(cursor, "BZ_EVENT", "SLIDE_START")
    ends = ctx.tail.events_since(cursor, "BZ_EVENT", "SLIDE_END")
    result = {
        "slices": slices(profile),
        "trace": profile,
        "starts": [dict(e.fields) for e in starts],
        "ends": [dict(e.fields) for e in ends],
    }
    common.record(ctx, label, result)
    return result


def walk_after(ctx, label: str) -> dict:
    """Stand up on open floor, then hold W alone for 1.5 s: ordinary walking speed, no slide left over."""
    stand_up(ctx)
    common.stand_at(ctx, SPOT, FACE_YAW)
    time.sleep(0.5)
    trace = ctx.start_trace("origin", 30)
    ctx.refocus()
    with ctx.input.hold("w"):
        profile = ctx.wait_trace(trace)
    result = {"slices": slices(profile), "trace": profile}
    common.record(ctx, label, result)
    return result


def check_no_slide(ctx, label: str, result: dict) -> None:
    """A stock crouch out of the run: no slide events and steady crouch speed after the transition."""
    ctx.check(f"{label}_no_slide_event", not result["starts"] and not result["ends"], str(result["starts"]))
    after = result["slices"][1:]
    ctx.check(f"{label}_crouch_speed_after", bool(after) and max(after) <= CROUCH_SLICE_MAX,
              f"slices {result['slices']}")
