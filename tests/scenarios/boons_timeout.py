"""Holding a final-card offer open must not stall Prep or consume the pick."""
from dataclasses import replace
import time

import _directive as dv
from waw_harness import capture

SCENARIO = replace(
    dv.stage_scenario("timeout", "asylum", "", start=30, prep=9, stage=25, cycle=7,
                      extra=(("gauntlet_boons", "n_wavetest=6|1|0DSAET|0H"),)),
    id="boons_timeout", title="The last Boon waits for the next Prep if time runs out",
)


def run(ctx):
    with ctx.step("one_choice"):
        offer = ctx.wait_event("GAUNTLET_EVENT", "BOON", since=0, timeout_s=60, event="offer")
        ctx.require("one_choice", offer.fields["offer"] == "0H", offer.raw)
        time.sleep(1.5)
        menu = capture.read_png(ctx.capture("last_boon").path)
    with ctx.step("timer_closes_menu"):
        ctx.wait_event("GAUNTLET_EVENT", "PREP_PHASE_END", since=offer.offset, timeout_s=40)
        # The host logs PREP_PHASE_END before the client renders the close.
        # Check the opaque panel in the centre, away from the countdown HUD.
        time.sleep(1.0)
        after = capture.read_png(ctx.capture("after_timeout").path)
        panel = (menu.width * 3 // 10, menu.height * 3 // 10, menu.width * 4 // 10, menu.height * 4 // 10)
        diff = capture.region_diff(menu, after, panel, threshold=10)
        ctx.require("closed_on_screen", diff.changed_fraction > 0.15, str(diff))
        events = ctx.tail.events_since(offer.offset, "GAUNTLET_EVENT", "BOON")
        ctx.require("no_auto_pick", all(e.fields["event"] != "picked" for e in events), str(events))
        ctx.require("health_unchanged", ctx.probe("players")["maxhealth"] == "100", "Survivor applied on timeout")
