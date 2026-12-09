"""A forced wall-less candidate must not consume the perk or a machine slot (#311)."""

import _common as common
import _roguelite as rl

# Former Thompson room origin: real prior survey measured wall=-1 here.
SCENARIO = rl.scenario(
    "bad_spot_fallback", "factory",
    ("gauntlet_test_roguelite_perks", "staminup,ap,grenadier"),
    ("gauntlet_test_roguelite_spots", "fixed:bad:-765:-880:67:0,f_courtyard,f_garage,f_thompson_room"),
)


def run(ctx):
    with ctx.step("fallback"):
        common.arrange_solo(ctx, points=40000)
        roll, spawned = rl.machines(ctx, SCENARIO.map_name)
        rejected = [dict(e.fields) for e in ctx.tail.events_since(0, "GAUNTLET_EVENT", "ROGUELITE_SPOT_REJECTED")]
        common.record(ctx, "rejected", rejected)
        ctx.require("bad_rejected_for_no_wall", len(rejected) == 1 and rejected[0]["spot"] == "bad"
                    and rejected[0]["reason"] == "no_wall", str(rejected))
        ctx.require("three_perks_kept", roll["perks"] == "staminup,ap,grenadier", str(roll))
        ctx.require("next_three_spots_used", roll["spots"] == "f_courtyard,f_garage,f_thompson_room", str(roll))
        rl.require_roll(ctx, "factory", roll, spawned)
        rl.photograph(ctx, spawned[0], "fallback_f_courtyard")
        ctx.require("no_script_errors", not ctx.tail.fatal_errors(0), str(ctx.tail.fatal_errors(0)))
