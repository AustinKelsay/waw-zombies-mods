"""Finish Cycle 1 and pick a personal Boon with a real mouse during the next Prep."""
import time

import _common as common
import _directive as dv
from _next_map import wait_stage_init
import _world_state as ws

SCENARIO = dv.scenario(
    "boons_cycle_transition", "Finish Der Riese, take a Boon on Nacht",
    ws.run_dvars(
        1, 4, ("prototype", "asylum", "sumpf", "factory"),
        ("gauntlet_test_next_cycle_order", ws.names(["prototype", "asylum", "sumpf", "factory"])),
        ("gauntlet_test_target_round", str(ws.START_ROUND)),
        ("gauntlet_test_prep_duration", "20"), ("gauntlet_test_autoclear", "1"),
        ("gauntlet_boons", ""), ("gauntlet_roguelite", "1"),
    ), timeout_s=600,
)


def run(ctx):
    with ctx.step("finish_cycle"):
        stage = ctx.wait_event("GAUNTLET_EVENT", "STAGE_INIT", since=0, timeout_s=45, stage="4")
        earned = ctx.wait_event("GAUNTLET_EVENT", "BOON", since=stage.offset, timeout_s=145, event="earned")
        ctx.require("one_credit", earned.fields["pending"] == "1" and earned.fields["owned"] == "0", earned.raw)
    with ctx.step("choose_during_prep"):
        stage = wait_stage_init(ctx, "nazi_zombie_prototype", earned.offset)
        ctx.require("nacht_stage_five", stage.fields["map"] == "nazi_zombie_prototype" and
                    stage.fields["stage"] == "5", stage.raw)
        offer = ctx.wait_event("GAUNTLET_EVENT", "BOON", since=stage.offset, timeout_s=60, event="offer")
        cards = offer.fields["offer"][1:]
        ctx.require("three_distinct", len(cards) == len(set(cards)) == 3 and set(cards) <= set("DSAHET"), offer.raw)
        common.record(ctx, "offer", offer.raw)
        time.sleep(1.5)
        ctx.capture("boon_choices")
        x, y, w, h = ctx.client_region()
        ctx.refocus()
        ctx.input.click(x + w // 2, y + round(h * 258 / 480))
        picked = ctx.wait_event("GAUNTLET_EVENT", "BOON", since=offer.offset, timeout_s=10, event="picked")
        common.record(ctx, "picked", picked.raw)
        ctx.require("second_card", picked.fields["owned"] == "0" + cards[1] and
                    picked.fields["pending"] == "0" and picked.fields["offer"] == "0", picked.raw)
        ctx.wait_event("GAUNTLET_EVENT", "PREP_PHASE_END", since=stage.offset, timeout_s=45)
        errors = ctx.tail.fatal_errors(stage.offset)
        ctx.require("clean_prep", not errors, str(errors[:3]))
