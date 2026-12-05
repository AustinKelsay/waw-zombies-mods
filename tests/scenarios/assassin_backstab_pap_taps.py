"""Short taps of equipped PaP Knife: every engine-confirmed native swing backstabs exactly once.

The XTest tap is shorter than a 50 ms GSC polling tick. Some taps may be
ignored by the engine; those must not trigger Backstab either (#183).
"""
import time

import _common as common
from _assassin_melee import FACE_YAW, STAND, HIT_SPREAD, arrange_target, buy_assassin, spots, samples
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="assassin_backstab_pap_taps",
    title="Assassin: short PaP Knife input taps, confirmed swings vs ignored presses",
    map_name="nazi_zombie_factory",
    tiers=("nightly",),
    dvars=common.ENHANCED_DVARS,
    launch_cmd="+map",
    fresh_boot=True,
    render_timeout_s=0.0,
    timeout_s=240.0,
)


def run(ctx):
    locations = spots("pap_knife")
    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=20000)
        common.buy_from_station(ctx, "arsenal", "btn_pap_knife", "pap_knife", cost=5000)
        buy_assassin(ctx)
        common.stand_at(ctx, STAND, FACE_YAW)
        for slot, spot in enumerate(locations.values()):
            arrange_target(ctx, spot, slot)
        common.settle(ctx)
        time.sleep(1.5)

    confirmed = 0
    for i in range(8):
        with ctx.step(f"tap_{i}"):
            before = samples(ctx, locations)
            cursor = ctx.tail.cursor()
            trace = ctx.start_trace("melee", 30)
            ctx.refocus()
            ctx.input.press("v", 0.025)
            timing = ctx.wait_trace(trace)
            after = samples(ctx, locations)
            ctx.tail.poll()
            events = ctx.tail.events_since(cursor, "BZ_EVENT", "ASSASSIN_BACKSTAB")
            lost = {name: before[name]["health"] - after[name]["health"] for name in locations}
            common.record(ctx, "tap", {"trace": timing, "damage": lost, "backstabs": [e.raw for e in events]})
            real_swing = int(timing["native"]) > 0
            if real_swing:
                confirmed += 1
                ctx.check("confirmed_tap_hits_forward_once", abs(lost["ahead"] - 450) <= HIT_SPREAD, str(lost))
                ctx.check("confirmed_tap_hits_behind_once", abs(lost["behind"] - 450) <= HIT_SPREAD, str(lost))
                ctx.check("confirmed_tap_logs_once", len(events) == 1 and events[0].fields.get("hits") == "1")
            else:
                ctx.check("ignored_tap_does_not_damage", not any(lost.values()) and not events, str(lost))
            ctx.check("side_untouched", lost["side"] == 0, str(lost))
    with ctx.step("assert_confirmed_samples"):
        ctx.require("multiple_real_swings", confirmed >= 2, f"confirmed={confirmed}")
