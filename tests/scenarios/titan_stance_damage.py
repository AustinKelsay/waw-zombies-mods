"""Titan stance damage (#304): real C and Space, with a read-only server-tick trace.

GetStance is sampled alongside the applied damage multiplier and the visible 2X DMG
HUD state. Each transition must reach its new state by the following 50 ms sample;
the trace tolerates one sample of ordering between the production and sampler threads.
"""

import _common as common
import _class_persistence as persistence
import _slide as slide
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="titan_stance_damage",
    title="Titan: real crouch and stand toggle 2X DMG within one server tick",
    map_name="nazi_zombie_factory",
    tiers=("pr", "nightly"),
    dvars=common.ENHANCED_DVARS,
    launch_cmd="+map",
    fresh_boot=True,
    timeout_s=240.0,
)


def transition(ctx, label, key, start, end):
    ctx.refocus()
    trace = ctx.start_trace("titan", 32)
    ctx.input.press(key, 0.15)
    result = ctx.wait_trace(trace)
    samples = [tuple(s.split(":")) for s in result["samples"].split(",")]
    common.record(ctx, label, samples)
    expected = {"stand": ("100", "0"), "crouch": ("200", "1"), "prone": ("200", "1")}
    ctx.require(f"{label}_starts_{start}", samples[0] == (start, *expected[start]), str(samples))
    first = next((i for i, s in enumerate(samples) if s[0] == end), -1)
    ctx.require(f"{label}_real_stance_change", 0 < first < len(samples) - 1, str(samples))
    ctx.require(f"{label}_next_tick", all(s == (end, *expected[end]) for s in samples[first + 1:]),
                str(samples))


def run(ctx):
    with ctx.step("arrange_and_buy_titan"):
        common.arrange_solo(ctx, points=persistence.FUNDS)
        persistence.buy_class(ctx, "titan")
        common.stand_at(ctx, slide.SPOT, slide.FACE_YAW)
        state = ctx.probe("class")
        ctx.require("standing_no_bonus", state.get("titan_dmg_pct") == "100" and state.get("titan_hud") == "0",
                    str(state))
    with ctx.step("real_crouch"):
        transition(ctx, "crouch", "c", "stand", "crouch")
        ctx.capture("crouched_2x")
    with ctx.step("real_stand"):
        transition(ctx, "stand", "space", "crouch", "stand")
        ctx.capture("standing_no_2x")
        errors = ctx.tail.fatal_errors(0)
        ctx.require("no_script_errors", not errors, "; ".join(errors[:3]))
