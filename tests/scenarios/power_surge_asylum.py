"""Start Verrückt's five wire runs with a real switch press in the loaded generator room."""

import _common as common
import _matrix
import _world_state as world
import living_stations
from art_capture import game_ms, motion, wait_until_ms
from waw_harness.client_log import fx_limit_lines
from waw_harness.scenarios import Scenario


PLAN = world.PLANS["asylum"]
SCENARIO = Scenario(
    id="power_surge_asylum",
    title="The Verrückt power switch brings Stage 2 online without dropping effects",
    map_name=PLAN.map_name,
    tiers=("nightly",),
    dvars=_matrix.gauntlet_dvars("asylum") + (("gauntlet_test_directive", "none"),),
    launch_cmd="+map",
    fresh_boot=True,
    timeout_s=330.0,
)


def run(ctx):
    with ctx.step("power_off"):
        ctx.wait_event("GAUNTLET_EVENT", "STAGE_INIT", since=0, timeout_s=40, map=PLAN.map_name)
        common.arrange_solo(ctx, points=40000, freeze=False)
        beginning = ctx.wait_event("BZ_EVENT", "ROUND_START", since=ctx.tail.map_cursor(), timeout_s=180, round="6")
        ctx.send("freeze_ai 1")
        world.require_power(ctx, PLAN, ctx.probe("world"), "0")
        living_stations.require_room_supply(ctx, "asylum", False)
        ctx.send("teleport -346 -225 235 0 5")
        # The same press during Prep misses the spike. Keep the power room in
        # view for the first thirteen seconds of round six, including the dust.
        wait_until_ms(ctx, int(beginning.fields["t"]) + 13000)
        ctx.capture("before_switch")
        ctx.tail.poll()
        cursor = ctx.tail.cursor()
        prior = fx_limit_lines(ctx.tail.slice(ctx.tail.map_cursor()))
        ctx.check("quiet_before_switch", not prior, str(prior[:3]))

    with ctx.step("full_surge"):
        with motion(ctx, "surge", 60, stop_on_exit=True):
            world.flip_power(ctx, PLAN)
            powered = game_ms(ctx)
            # Include the last wire, the door's startup and all perk lights.
            wait_until_ms(ctx, powered + 8000)
        world.require_power(ctx, PLAN, ctx.probe("world"), "1")
        living_stations.require_room_supply(ctx, "asylum", True)
        ctx.capture("after_switch")
        ctx.tail.poll()
        drops = fx_limit_lines(ctx.tail.slice(cursor))
        common.record(ctx, "power_surge", dict(before=len(prior), during=len(drops), powered_ms=powered))
        ctx.check("no_effects_dropped", not drops, str(drops[:3]))
        errors = ctx.tail.fatal_errors(0)
        ctx.require("no_script_errors", not errors, str(errors[:3]))
