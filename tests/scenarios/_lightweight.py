"""Shared Lightweight live steps: a measured flat jump, a real drop, and a held sprint (ADR-0009, #121)."""

from __future__ import annotations

import time

import _common as common
from waw_harness import oracles

TARGET_RISE = 117  # 3x the 39u stock jump (#387; was 4x, 156u)
APEX_TOLERANCE = 12
APEX_SHORTFALL = 4  # oracles.JUMP_APEX_SHORTFALL plus 2u: the trace samples just beside the script's apex
TRACE_TICKS = 60  # 3.0 s: take-off latency plus a 1.25 s flight
# The origin trace's ``speed_prof`` is the mean flat speed of each 10-tick (0.5 s) slice. Measured on the rig
# (2026-12-02): walking 170-195 u/s, sprinting about 250-265 u/s (a slice that holds a teleport ramp reads
# 215-250). A slice at or above SPRINT_SLICE_SPEED counts as sprinting. Stock: 10 slices (the 4 s of sprint
# plus the key-down lead-in); Lightweight: 12-14. Runs measured: stock 10, 7 and 10; Lightweight 14, 12 and 14.
SPRINT_SLICE_SPEED = 215
SPRINT_SLICES_CONTROL_MAX = 10
SPRINT_SLICES_MIN = 11
SPRINT_SLICES_GAIN = 2
FALL_HEIGHT = 220  # over the stock 128u damage-free height, under the ~300u lethal height
FALL_SETTLE_S = 2.5


def flat_jump(ctx, label: str, *, frames: int = 4) -> dict:
    """One real Space jump. Returns trace, apex, LIGHTWEIGHT_JUMP fields and findings."""
    cursor = ctx.tail.cursor()
    trace = ctx.start_trace("origin", TRACE_TICKS)
    ctx.refocus()
    ctx.input.press("space", 0.1)
    ctx.capture_burst(label, frames, 0.15)
    profile = ctx.wait_trace(trace)
    ctx.tail.poll()
    jumps = ctx.tail.events_since(cursor, "BZ_EVENT", "LIGHTWEIGHT_JUMP")
    apex = int(profile["zmax"]) - int(profile["z0"])
    fields = dict(jumps[0].fields) if jumps else {}
    findings = oracles.diagnose_jump(fields, apex) if fields else ["no_jump_event"]
    result = {"trace": profile, "complete": oracles.jump_trace_complete(profile), "apex": apex,
              "jump": fields, "findings": findings, "events": len(jumps)}
    common.record(ctx, label, result)
    return result


def check_jump_height(ctx, result: dict, clears_head: bool, stock_height: int) -> None:
    """The #121 height proof: ``jump_findings_empty`` says *why* the height is right, not only that it is."""
    detail = (f"apex {result['apex']}u, target {TARGET_RISE}u, stock {stock_height}u, "
              f"findings {result['findings']}, jump {result['jump']}")
    ctx.check("apex_reaches_target", result["apex"] >= TARGET_RISE - APEX_SHORTFALL, detail)
    ctx.check("apex_clears_zombie_head", clears_head, detail)
    ctx.check("jump_findings_empty", not result["findings"], detail)
    ctx.check("apex_not_above_target", result["apex"] <= TARGET_RISE + APEX_TOLERANCE, detail)


def stock_jump(ctx, label: str) -> int:
    """One real Space jump with no boost: returns the apex height above the take-off floor."""
    trace = ctx.start_trace("origin", 24)
    ctx.refocus()
    ctx.input.press("space", 0.1)
    profile = ctx.wait_trace(trace)
    ctx.require(f"{label}_left_ground", int(profile["air_ticks"]) > 0, str(profile))
    height = int(profile["zmax"]) - int(profile["z0"])
    common.record(ctx, label, {"height": height, "trace": profile})
    time.sleep(0.5)
    return height


def drop_damage(ctx, spot: tuple[int, int, int], yaw: int, label: str) -> dict:
    """Teleport ``FALL_HEIGHT`` above ``spot`` (real fall onto the floor); returns health before/after."""
    ctx.send("health 100")
    before = int(ctx.probe("perks")["health"])
    common.stand_at(ctx, (spot[0], spot[1], spot[2] + FALL_HEIGHT), yaw)
    time.sleep(FALL_SETTLE_S)
    after = ctx.probe("perks")
    player = ctx.probe("players")
    result = {"before": before, "after": int(after["health"]), "alive": player.get("alive"),
              "origin": player.get("origin")}
    common.record(ctx, label, result)
    return result


def sprint_slices(speed_prof: str) -> int:
    """How many 0.5 s slices of a ``speed_prof`` list ran at sprint speed."""
    return sum(1 for v in speed_prof.split(",") if v.isdigit() and int(v) >= SPRINT_SLICE_SPEED)


def held_sprint_fast_ticks(ctx, start: tuple[int, int, int], yaw: int, *, label: str) -> dict:
    """Hold real Shift + W for about 8 s, teleporting back to ``start`` every 1.7 s, and count sprint ticks.

    Two back-to-back 80-tick origin traces cover 8 s; ``sprint_slices`` counts the 0.5 s slices of
    ``speed_prof`` at or above ``SPRINT_SLICE_SPEED``. The held keys keep the sprint request alive
    across the teleports, so what ends the run is the stamina (``player_sprintTime``).
    """
    ctx.send("health 100")
    common.stand_at(ctx, start, yaw)
    time.sleep(8.0)  # full sprint stamina again
    ctx.refocus()
    ctx.input.key_down("Shift_L")
    ctx.input.key_down("w")
    slices = 0
    traces = []
    try:
        for part in range(2):
            trace = ctx.start_trace("origin", 80)
            for _ in range(2):
                time.sleep(1.7)
                ctx.send(f"teleport {start[0]} {start[1]} {start[2]} {yaw} 0")
            profile = ctx.wait_trace(trace)
            traces.append(profile)
            slices += sprint_slices(profile.get("speed_prof", ""))
    finally:
        ctx.input.key_up("w")
        ctx.input.key_up("Shift_L")
        time.sleep(1.5)  # the run-up must die out before the next teleport
    result = {"sprint_slices": slices, "traces": traces}
    common.record(ctx, label, result)
    return result
