"""Exercise real movement bindings on a fresh Nacht solo launch."""

import time

import _common as common
from _lightweight import SPRINT_SLICE_SPEED
from _pack_leader import wait_game_ms
from _roguelite import roguelite_dvars
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="roguelite_sprint", title="Solo sprint survives the opening strides",
    map_name="nazi_zombie_prototype", tiers=("nightly",), dvars=roguelite_dvars("prototype"),
    launch_cmd="+map", fresh_boot=True, timeout_s=240,
)


def run(ctx):
    with ctx.step("Start a normal solo round and clear the test lane"):
        common.arrange_solo(ctx, points=500, freeze=False)
        ctx.wait_event("BZ_EVENT", "ROUND_START", since=0, timeout_s=120)
        ctx.send("freeze_ai 1")

    for mode in ("walk", "hold", "tap", "hold_again"):
        with ctx.step(mode):
            common.stand_at(ctx, (-44, -195, 1), 90, tolerance=2)
            wait_game_ms(ctx, 500 if mode == "walk" else 5000)
            ctx.refocus()
            ctx.input.key_down("w")
            try:
                time.sleep(0.18)
                if mode != "walk":
                    ctx.input.key_down("Shift_L")
                trace = ctx.start_trace("origin", 40)
                if mode == "tap":
                    time.sleep(0.12)
                    ctx.input.key_up("Shift_L")
                fields = ctx.wait_trace(trace)
            finally:
                ctx.input.key_up("w")
                ctx.input.key_up("Shift_L")
            common.record(ctx, mode, fields)
            speeds = [int(v) for v in fields["speed_prof"].split(",") if v]
            ctx.require("four_half_seconds", len(speeds) == 4, str(fields))
            if mode == "walk":
                ctx.require("walking_control", min(speeds) > 120 and max(speeds) < SPRINT_SLICE_SPEED, str(speeds))
            else:
                ctx.require("sustained_sprint", min(speeds) >= SPRINT_SLICE_SPEED, str(speeds))
            # Let movement stop in game time before resetting the lane.
            wait_game_ms(ctx, 1200)
