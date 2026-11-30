"""Shared Daredevil live steps: a measured flat jump and a real-input ground pound (#120, #121)."""

from __future__ import annotations

import time

import _common as common
from waw_harness import oracles

TARGET_RISE = 156  # 4x the 39u stock jump
APEX_TOLERANCE = 12
APEX_SHORTFALL = 4  # oracles.JUMP_APEX_SHORTFALL plus 2u: the trace samples just beside the script's apex
TRACE_TICKS = 60  # 3.0 s: take-off latency plus a 1.25 s flight
COOLDOWN_S = 1.5  # pound cooldown is 1.2 s from impact
POUND_DELAY_S = 0.25  # after Space: rising and over the 24u clearance
# Real keys, tried in order; the first one that produces a POUND event wins and is recorded. Prone
# is no pound input: the engine holds a mid-air prone back until landing (measured).
POUND_KEYS = {"melee": ("v",), "crouch": ("c",)}
# A pound zombie must be farther than this: the real knife reaches 64u, and its aim assist (stock
# ``aim_automelee_range``) may carry it to 128u. A knifed zombie is dead before the slam.
KNIFE_REACH = 128


def flat_jump(ctx, label: str, *, frames: int = 4) -> dict:
    """One real Space jump. Returns trace, apex, DAREDEVIL_JUMP fields, findings, and slam events."""
    cursor = ctx.tail.cursor()
    trace = ctx.start_trace("origin", TRACE_TICKS)
    ctx.refocus()
    ctx.input.press("space", 0.1)
    ctx.capture_burst(label, frames, 0.15)
    profile = ctx.wait_trace(trace)
    ctx.tail.poll()
    jumps = ctx.tail.events_since(cursor, "BZ_EVENT", "DAREDEVIL_JUMP")
    slams = ctx.tail.events_since(cursor, "BZ_EVENT", "DAREDEVIL_SLAM")
    pounds = ctx.tail.events_since(cursor, "BZ_EVENT", "DAREDEVIL_POUND")
    apex = int(profile["zmax"]) - int(profile["z0"])
    fields = dict(jumps[0].fields) if jumps else {}
    findings = oracles.diagnose_jump(fields, apex) if fields else ["no_jump_event"]
    result = {
        "trace": profile, "complete": oracles.jump_trace_complete(profile), "apex": apex,
        "jump": fields, "findings": findings,
        "slams": [e.raw for e in slams], "pounds": [e.raw for e in pounds],
    }
    common.record(ctx, label, result)
    return result


def check_flat_jump(ctx, result: dict) -> None:
    ctx.require("jump_left_ground", int(result["trace"]["air_ticks"]) > 0, str(result["trace"]))
    ctx.require("jump_trace_complete", result["complete"], str(result["trace"]))
    ctx.require("jump_boosted", bool(result["jump"]), "no DAREDEVIL_JUMP event")
    ctx.require("flat_jump_no_slam", not result["slams"], "; ".join(result["slams"]))
    ctx.require("flat_jump_no_pound", not result["pounds"], "; ".join(result["pounds"]))


def check_jump_height(ctx, result: dict, clears_head: bool, stock_height: int) -> None:
    """The #121 height proof. Expected red by default: only ``--strict-known-issue 121`` fails on it.

    ``jump_findings_empty`` is the part that says *why* the height is right: a late boost, an apex
    under 154u, or a trace that disagrees with the script is not a pass. Corrections are: the engine
    cuts upward speed to about 300 u/s, so 156u takes several.
    """
    detail = (f"apex {result['apex']}u, target {TARGET_RISE}u, stock {stock_height}u, "
              f"findings {result['findings']}, jump {result['jump']}")
    ctx.known_issue("apex_reaches_target", result["apex"] >= TARGET_RISE - APEX_SHORTFALL, "#121", detail)
    ctx.known_issue("apex_clears_zombie_head", clears_head, "#121", detail)
    ctx.known_issue("jump_findings_empty", not result["findings"], "#121", detail)
    ctx.check("apex_not_above_target", result["apex"] <= TARGET_RISE + APEX_TOLERANCE, detail)


def stand_up(ctx) -> None:
    """Space stands a crouched player up (or is a plain jump); wait until it is over."""
    ctx.refocus()
    ctx.input.press("space", 0.1)
    time.sleep(2.0)


def placed_zombie(zombies, spot: tuple[int, int, int]):
    """The live zombie standing on ``spot`` (within 8u), or ``None``."""
    near = [z for z in zombies if z.health > 0 and abs(z.x - spot[0]) <= 8 and abs(z.y - spot[1]) <= 8]
    return near[0] if near else None


def zombie_hurt(before, zombies, spot: tuple[int, int, int]) -> bool:
    """True when the zombie placed on ``spot`` lost health or is gone from the whole slam area."""
    if before is None:
        return False
    near = [z for z in zombies if z.health > 0 and abs(z.x - spot[0]) <= 200 and abs(z.y - spot[1]) <= 200]
    return not near or min(z.health for z in near) < before.health


def pound(ctx, kind: str, key: str):
    """Real Space, then ``key`` in mid-air. Returns the POUND and SLAM events (or ``None``)."""
    cursor = ctx.tail.cursor()
    ctx.refocus()
    ctx.input.press("space", 0.08)
    time.sleep(POUND_DELAY_S)
    ctx.input.press(key, 0.1)
    ctx.capture_burst(f"pound_{kind}_{key}", 6, 0.1)
    time.sleep(1.2)
    ctx.tail.poll()
    pounds = ctx.tail.events_since(cursor, "BZ_EVENT", "DAREDEVIL_POUND")
    slams = ctx.tail.events_since(cursor, "BZ_EVENT", "DAREDEVIL_SLAM")
    return (pounds[0] if pounds else None, slams[0] if slams else None, len(slams))


def pound_each_input(ctx, stand: tuple[int, int, int], yaw: int, zombie_at: tuple[int, int, int] | None) -> None:
    """Every input must dive and slam exactly once; with ``zombie_at`` it must also hit."""
    for kind, keys in POUND_KEYS.items():
        with ctx.step(f"act_pound_{kind}"):
            tried = []
            for key in keys:
                if zombie_at is not None:
                    ctx.send("spawn_zombie_at {} {} {}".format(*zombie_at))
                common.stand_at(ctx, stand, yaw)
                common.settle(ctx)
                time.sleep(COOLDOWN_S)
                target = None
                if zombie_at is not None:
                    ai = oracles.parse_ai(ctx.probe("ai"))
                    target = placed_zombie(ai, zombie_at)
                    ctx.check(f"pound_{kind}_{key}_zombie_placed", target is not None, str(ai))
                event, slam, slams = pound(ctx, kind, key)
                hurt = target is not None and zombie_hurt(target, oracles.parse_ai(ctx.probe("ai")), zombie_at)
                tried.append({
                    "key": key, "zombie": target.__dict__ if target else None,
                    "pound": event.raw if event else None, "slam": slam.raw if slam else None, "slams": slams,
                    "hurt": hurt,
                })
                stand_up(ctx)
                if event is not None:
                    break
            common.record(ctx, f"pound_{kind}", tried)
            ctx.check(f"pound_{kind}_triggers", event is not None, str(tried))
            if event is None:
                continue
            ctx.check(f"pound_{kind}_input", event.fields.get("input") == kind, event.raw)
            ctx.check(f"pound_{kind}_slams_once", slam is not None and slams == 1, str(tried))
            if slam is None:
                continue
            ctx.check(f"pound_{kind}_trigger_field", slam.fields.get("trigger") == "pound", slam.raw)
            ctx.check(f"pound_{kind}_never_a_no_op", int(slam.fields.get("height", "0")) >= 100
                      and int(slam.fields.get("damage", "0")) > 0, slam.raw)
            if zombie_at is not None:
                ctx.check(f"pound_{kind}_hits", int(slam.fields.get("hits", "0")) >= 1, slam.raw)
                ctx.check(f"pound_{kind}_hurts_placed_zombie", hurt, str(tried))
