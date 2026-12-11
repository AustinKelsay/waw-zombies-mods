"""Slide Jump (#391): one real Space press mid-Slide jumps out of it with the Slide's speed.

WaW stands a crouched player up on Jump instead of jumping, and gives script no jump-button read it
allows in Co-op, so the Slide turns a grounded stand-up into the stock jump launch.

Arrange: invulnerable host, AI pinned, 20000 points, on the open courtyard lane the held-sprint checks use.
Control: a real sprint jump (Shift + W, Space, no crouch): its press-to-air latency in trace ticks.
Act: real Shift + W, real C into a Slide, then ONE real Space press mid-Slide.
Assert: SLIDE_END reason=jump and one SLIDE_JUMP; the player leaves the ground no more than 2 ticks
later than the control jump does; the flat speed in the air is at least 90% of the Slide's; the apex is
a stock jump's.
Act: buy Lightweight and Lightweight II, then the same Slide Jump.
Assert: the Slide Jump reaches Lightweight II's own apex (LIGHTWEIGHT_JUMP, 117u).
"""

import time

import _common as common
import _lightweight as lightweight
import _slide as slide
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="slide_jump",
    title="Slide Jump: one real Space press mid-Slide leaves the ground at once with the Slide's speed",
    map_name="nazi_zombie_factory",
    tiers=("pr", "nightly"),
    dvars=common.ENHANCED_DVARS,
    launch_cmd="+map",
    fresh_boot=True,
    timeout_s=300.0,
    render_timeout_s=0.0,  # every check reads server traces and telemetry
)

FUNDS = 20000
SPOT = common.FACTORY_OPEN_FLOOR  # northbound: the lane lightweight_fall_sprint sprints 1.7 s along
FACE_YAW = 90
SLIDE_BEFORE_JUMP_S = 0.1  # after the 0.15 s crouch press: the jump lands early in the 0.9 s Slide
JUMP_TICKS = 40  # 2.0 s: input latency plus a Lightweight II flight (about 1.1 s)
LAUNCH_LAG_TICKS = 2  # the Slide Jump may leave the ground at most this much later than a plain jump
SPEED_KEPT = 0.9
STOCK_APEX_TOLERANCE = 8


def jump_run(ctx, label: str, *, crouch: bool) -> dict:
    """Real Shift + W run-up; with ``crouch`` a real C into a Slide; then one real Space press."""
    ctx.send("health 100")
    time.sleep(slide.STAMINA_S)
    common.stand_at(ctx, SPOT, FACE_YAW)
    cursor = ctx.tail.cursor()
    runup = ctx.start_trace("origin", slide.RUNUP_TICKS)
    ctx.refocus()
    try:
        ctx.input.key_down("Shift_L")
        ctx.input.key_down("w")
        ctx.wait_trace(runup)
        if crouch:
            ctx.input.press("c", 0.15)
            ctx.input.key_up("Shift_L")
            time.sleep(SLIDE_BEFORE_JUMP_S)
        trace = ctx.start_trace("origin", JUMP_TICKS)
        ctx.input.press("space", 0.1)
        profile = ctx.wait_trace(trace)
    finally:
        ctx.input.key_up("w")
        ctx.input.key_up("Shift_L")
    time.sleep(0.5)
    ctx.tail.poll()

    def fields(kind: str) -> list[dict]:
        return [dict(e.fields) for e in ctx.tail.events_since(cursor, "BZ_EVENT", kind)]

    result = {
        "trace": profile,
        "air_first": int(profile.get("air_first", "-1")),
        "air_ticks": int(profile.get("air_ticks", "0")),
        "air_speed": int(profile.get("air_speed", "0")),
        "apex": int(profile["zmax"]) - int(profile["z0"]),
        "starts": fields("SLIDE_START"),
        "ends": fields("SLIDE_END"),
        "jumps": fields("SLIDE_JUMP"),
        "lightweight": fields("LIGHTWEIGHT_JUMP"),
    }
    common.record(ctx, label, result)
    return result


def check_slide_jump(ctx, label: str, result: dict) -> dict:
    ctx.require(f"{label}_one_slide", len(result["starts"]) == 1, str(result["starts"]))
    ctx.require(f"{label}_slide_ended_by_the_jump",
                len(result["ends"]) == 1 and result["ends"][0].get("reason") == "jump", str(result["ends"]))
    ctx.require(f"{label}_one_slide_jump", len(result["jumps"]) == 1, str(result["jumps"]))
    ctx.require(f"{label}_left_ground", result["air_ticks"] > 0 and result["air_first"] >= 0, str(result["trace"]))
    return result["jumps"][0]


def run(ctx) -> None:
    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=FUNDS)

    with ctx.step("control_sprint_jump"):
        control = jump_run(ctx, "control_sprint_jump", crouch=False)
        ctx.require("control_left_ground", control["air_ticks"] > 0 and control["air_first"] >= 0,
                    str(control["trace"]))
        ctx.check("control_has_no_slide", not control["starts"] and not control["jumps"], str(control["starts"]))
        stock_apex = control["apex"]

    with ctx.step("act_slide_jump"):
        result = jump_run(ctx, "slide_jump", crouch=True)
        jump = check_slide_jump(ctx, "slide", result)
        slide_speed = int(jump.get("speed", "0"))
        detail = f"slide jump air_first {result['air_first']} vs control {control['air_first']}; {jump}"
        ctx.check("leaves_ground_within_two_ticks",
                  result["air_first"] <= control["air_first"] + LAUNCH_LAG_TICKS, detail)
        ctx.check("slide_was_fast", slide_speed >= 210, str(jump))
        ctx.check("keeps_slide_speed_in_the_air", result["air_speed"] >= SPEED_KEPT * slide_speed,
                  f"air {result['air_speed']} u/s vs slide {slide_speed} u/s")
        ctx.check("stock_jump_height", abs(result["apex"] - stock_apex) <= STOCK_APEX_TOLERANCE,
                  f"apex {result['apex']}u vs control {stock_apex}u")
        ctx.check("no_lightweight_boost", not result["lightweight"], str(result["lightweight"]))

    with ctx.step("act_buy_lightweight_ii"):
        common.buy_from_station(ctx, "perks", "btn_perk_lightweight", "lightweight",
                                cost=common.LIGHTWEIGHT_COST, score_before=FUNDS)
        common.open_station(ctx, "perks")
        event = common.click_item(ctx, "perks", "btn_t2_lightweight", "lightweight")
        common.close_station(ctx)
        common.expect_purchase(ctx, event, status="ok", cost=common.LIGHTWEIGHT_T2_COST,
                               score_before=FUNDS - common.LIGHTWEIGHT_COST)

    with ctx.step("act_lightweight_slide_jump"):
        boosted = jump_run(ctx, "lightweight_slide_jump", crouch=True)
        check_slide_jump(ctx, "lightweight", boosted)
        detail = f"apex {boosted['apex']}u, target {lightweight.TARGET_RISE}u, jump {boosted['lightweight']}"
        ctx.require("lightweight_boosted_the_slide_jump", len(boosted["lightweight"]) == 1, detail)
        ctx.check("reaches_lightweight_apex",
                  boosted["apex"] >= lightweight.TARGET_RISE - lightweight.APEX_SHORTFALL, detail)
        ctx.check("not_above_lightweight_apex",
                  boosted["apex"] <= lightweight.TARGET_RISE + lightweight.APEX_TOLERANCE, detail)
