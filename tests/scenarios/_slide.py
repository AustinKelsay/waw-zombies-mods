"""Shared Sprint-to-crouch Slide live steps (#169): a real Shift + W run-up, then a real C crouch.

The origin trace's ``speed_prof`` is the mean flat speed of each 10-tick (0.5 s) slice. Measured on
the rig (2026-12-03): walking 170-195 u/s, sprinting about 285 u/s, and a stock crouch out of a
sprint about 95-120 u/s. A slide starts at about sprint speed and decays to crouch speed over 0.9 s,
so the slices after the crouch run far faster than a stock crouch.
"""

from __future__ import annotations

import time

import _common as common

SPOT = common.FACTORY_OPEN_FLOOR
FACE_YAW = 90
# Run-up toward the Perk Station kiosk (its stand spot is -245,-140, 48u in front of it, facing 180):
# the slide starts a few metres short of the kiosk and runs into it.
KIOSK_RUNUP = (60, -140, 1)
KIOSK_YAW = 180
RUNUP_S = 1.0  # stock sprint reaches full speed well inside this
AFTER_CROUCH_S = 1.6  # the slide (0.9 s), then ordinary crouched movement with W still held
TRACE_TICKS = 60  # 3.0 s: run-up, crouch, slide, crouch walk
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


def run_and_crouch(ctx, label: str, *, sprint: bool = True, crouch: bool = True,
                   spot: tuple[int, int, int] = SPOT, yaw: int = FACE_YAW) -> dict:
    """Hold W (and Shift when ``sprint``) for ``RUNUP_S``, tap C, keep W held; returns trace and events."""
    ctx.send("health 100")
    common.stand_at(ctx, spot, yaw)
    time.sleep(STAMINA_S)
    cursor = ctx.tail.cursor()
    trace = ctx.start_trace("origin", TRACE_TICKS)
    ctx.refocus()
    try:
        if sprint:
            ctx.input.key_down("Shift_L")
        ctx.input.key_down("w")
        time.sleep(RUNUP_S)
        if crouch:
            ctx.input.press("c", 0.08)
        if sprint:
            ctx.input.key_up("Shift_L")
        time.sleep(AFTER_CROUCH_S)
    finally:
        ctx.input.key_up("w")
        ctx.input.key_up("Shift_L")
    profile = ctx.wait_trace(trace)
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
    try:
        ctx.input.key_down("w")
        time.sleep(1.5)
    finally:
        ctx.input.key_up("w")
    profile = ctx.wait_trace(trace)
    result = {"slices": slices(profile), "trace": profile}
    common.record(ctx, label, result)
    return result


def after_crouch(result: dict) -> list[int]:
    """Slices from 1.0 s on: the crouch lands at about 1.0 s, W is released at about 2.6 s."""
    return result["slices"][2:5]


def check_no_slide(ctx, label: str, result: dict) -> None:
    """A stock crouch out of the run: no slide events, and no slice after the crouch above a crouch walk."""
    ctx.check(f"{label}_no_slide_event", not result["starts"] and not result["ends"], str(result["starts"]))
    after = after_crouch(result)
    ctx.check(f"{label}_crouch_speed_after", bool(after) and max(after) <= CROUCH_SLICE_MAX,
              f"slices {result['slices']}")
