"""Cycle 3 uses a natural, compatible pair and excludes both previous Directives."""

import _common as common
import _directive as dv

SCENARIO = dv.stage_scenario("stack", "factory", "", rogue=True, cycle=3, stage=9, start=50,
                             extra=(("gauntlet_directive_last", "blitz,marked"),))


def run(ctx):
    with ctx.step("natural_stack"):
        roll = ctx.wait_event("GAUNTLET_EVENT", "DIRECTIVE", since=0, timeout_s=60)
        common.record(ctx, "natural_pair", roll.raw)
        ids = roll.fields["ids"].split(",")
        ctx.require("cycle_three", roll.fields["cycle"] == "3" and roll.fields["stage"] == "9", roll.raw)
        ctx.require("natural", roll.fields["forced"] == "0" and roll.fields["previous"] == "blitz,marked", roll.raw)
        ctx.require("new_pair", len(ids) == len(set(ids)) == 2 and set(ids) <= {"headhunter", "bargain_bin", "blackout"}, roll.raw)
        dv.check_stage(ctx, roll.fields["ids"])
        ctx.capture("two_directives")
