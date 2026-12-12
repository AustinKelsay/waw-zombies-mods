"""War Club real melee swing: weapon-swap timeline, recovery time, and centre FX obscuration (#122).

Arrange: invulnerable host, AI pinned, a known primary in hand, a frozen zombie 56u ahead.
Act: buy the War Club from its wall buy with real F, then press the real melee
key (V = ``+melee``) while the agent samples the held weapon every 0.05 s and the harness
grabs a burst of centre-screen frames.
Assert (hard): the smash registers (``SPECIAL_WAR_CLUB_SMASH`` + zombie damage), the club is
raised, and the player ends back on the primary within the sanity bound.
Budget (#122, fixed): the impact dust leaves the centre readable (hard check).
Budgets (#122, open): no engine weapon swap at all, and recovery within 200 ms. The club is still
a swapped-in weapon (its swap is only hidden), so both stay ``ctx.known_issue`` checks with the
measured values in evidence.
"""

import time

import _common as common
from waw_harness import oracles
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="war_club_swing",
    title="War Club: wall buy by real F, real melee swing, swap/recovery/obscuration metrics",
    map_name="nazi_zombie_factory",
    tiers=("pr", "nightly"),
    dvars=common.ENHANCED_DVARS,
    launch_cmd="+map",
    known_issues=("#122",),
    timeout_s=150.0,
)

FUNDS = 20000
PRIMARY = "zombie_colt"  # the Der Riese spawn pistol: a known primary on every fresh spawn
STAND = (-40, -200, 1)
FACE_YAW = 90  # +y
# 40u from the smash centre (56u ahead) but ~25 deg off-axis, so the centre crop measures the
# impact FX rather than the target's body.
ZOMBIE_AT = (-5, -125, 1)
TRACE_TICKS = 40  # 2.0 s
BURST_FRAMES = 12
BURST_INTERVAL_S = 0.12
# Budgets (#122 acceptance). Swaps: one smooth swing (0 swaps). Recovery: the swing is ready
# again quickly. Obscuration: centre detail loss stays under OBSCURED and never for long.
SANITY_RECOVERY_MS = 2500
BUDGET_SWAPS = 0
BUDGET_RECOVERY_MS = 200
OBSCURED = 0.5
BUDGET_OBSCURED_S = 0.25


def view_region(ctx) -> tuple[int, int, int, int]:
    """Screen centre above the idle viewmodel (whose sway never settles): x 32-68%, y 25-58%."""
    (ox, oy), (w, h) = ctx.window.client_origin, ctx.window.client_size
    return ox + int(w * 0.32), oy + int(h * 0.25), int(w * 0.36), int(h * 0.33)


def run(ctx) -> None:
    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=FUNDS)
        weapons = ctx.probe("weapons")
        primary = weapons.get("current", "")
        common.record(ctx, "primary", {"current": primary, "weapons": weapons.get("weapons")})
        ctx.require("known_primary_in_hand", primary == PRIMARY, str(weapons))

    with ctx.step("act_buy_war_club"):
        event = common.buy_from_wall(ctx, "war_club")
        ctx.require("war_club_cost", int(event.fields["cost"]) == common.WAR_CLUB_COST, event.raw)
        weapons = ctx.probe("weapons")
        ctx.require("still_on_primary_after_buy", weapons.get("current") == primary, str(weapons))

    with ctx.step("arrange_target"):
        ctx.send("spawn_zombie_at {} {} {}".format(*ZOMBIE_AT))
        common.stand_at(ctx, STAND, FACE_YAW)
        ai_before = oracles.parse_ai(ctx.probe("ai"))
        target = min(ai_before, key=lambda z: abs(z.x - ZOMBIE_AT[0]) + abs(z.y - ZOMBIE_AT[1]), default=None)
        ctx.require("target_zombie_placed", target is not None and abs(target.x - ZOMBIE_AT[0]) <= 8
                    and abs(target.y - ZOMBIE_AT[1]) <= 8, str(ai_before))
        center = view_region(ctx)
        common.settle(ctx)
        baseline = common.capture_region_image(ctx, "center_baseline_decision", center)
        ctx.capture("before_swing_full")

    with ctx.step("act_melee_swing"):
        cursor = ctx.tail.cursor()
        trace = ctx.start_trace("weapon", TRACE_TICKS)
        ctx.refocus()
        pressed_at = time.monotonic()
        ctx.input.press("v", 0.1)
        frames = ctx.capture_burst("swing", BURST_FRAMES, BURST_INTERVAL_S, region=center)
        timeline = ctx.wait_trace(trace)
        smash = ctx.wait_event("BZ_EVENT", "SPECIAL_WAR_CLUB_SMASH", since=cursor, timeout_s=3.0)
        common.record(ctx, "melee_pressed_mono", round(pressed_at, 3))
        ctx.capture("after_swing_full")

    with ctx.step("assert_hit_and_recovery"):
        common.record(ctx, "smash", smash.fields)
        ctx.require("range_marks", smash.fields.get("range_marks") == "5", smash.raw)
        ai_after = oracles.parse_ai(ctx.probe("ai"))
        hit = target not in ai_after  # killed, or its health dropped
        same = [z for z in ai_after if abs(z.x - target.x) <= 8 and abs(z.y - target.y) <= 8]
        if same:
            hit = same[0].health < target.health
        ctx.require("smash_hit_registered", hit or int(smash.fields.get("cleave_hits", "0")) >= 1,
                    f"smash={smash.raw} before={target} after={ai_after}")
        metrics = oracles.weapon_swap_metrics(timeline.get("runs", "-"), primary)
        recovery_ms = 0 if metrics["swaps"] == 0 else metrics["recovery_ms"]
        common.record(ctx, "weapon_timeline", dict(metrics, effective_recovery_ms=recovery_ms, runs=timeline.get("runs")))
        ctx.require("ends_on_primary", metrics["ends_on_primary"], timeline.get("runs", ""))
        ctx.require("recovery_within_sanity", recovery_ms is not None and recovery_ms <= SANITY_RECOVERY_MS,
                    f"recovery_ms={recovery_ms}")
        ctx.known_issue("one_smooth_swing_no_swap_cycle", metrics["swaps"] <= BUDGET_SWAPS, "#122",
                        f"swaps={metrics['swaps']} (budget {BUDGET_SWAPS}) runs={timeline.get('runs')}")
        ctx.known_issue("swing_recovery_budget", recovery_ms is not None and recovery_ms <= BUDGET_RECOVERY_MS, "#122",
                        f"recovery_ms={recovery_ms} (budget {BUDGET_RECOVERY_MS})")

    with ctx.step("assert_center_obscuration"):
        burst = common.burst_metrics(ctx, "swing", baseline, frames, center, over=OBSCURED, interval_s=BURST_INTERVAL_S)
        ctx.require("burst_captured", len(frames) == BURST_FRAMES and frames[0].t_mono_start > pressed_at,
                    f"{len(frames)} frames")
        ctx.require("center_obscuration_budget", burst.obscured_s <= BUDGET_OBSCURED_S,
                    f"peak detail loss {burst.peak:.2f}, {burst.frames_over} frames >= {OBSCURED}, "
                    f"obscured {burst.obscured_s:.2f}s (budget {BUDGET_OBSCURED_S}s)")

    with ctx.step("evidence_full_frames"):
        # A second swing captured full-frame: shows what fills the measured crop (club, dust, view).
        time.sleep(1.5)
        ctx.refocus()
        ctx.input.press("v", 0.1)
        ctx.capture_burst("swing_full", 8, 0.15)
