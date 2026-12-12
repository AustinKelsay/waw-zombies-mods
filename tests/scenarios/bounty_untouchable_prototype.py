"""Nacht: a full unharmed round pays once and spawns one Max Ammo."""
from dataclasses import replace

import _common as common
import _directive as dv

SCENARIO = replace(dv.stage_scenario(
    "untouchable", "prototype", "blitz", prep=18,
    extra=(("gauntlet_test_bounty", "untouchable"), ("gauntlet_test_autoclear", "1"))),
    id="bounty_untouchable_prototype")


def run(ctx):
    with ctx.step("challenge"):
        dv.check_stage(ctx, "blitz")
        ctx.send("invuln 1")
        roll = ctx.wait_event("GAUNTLET_EVENT", "BOUNTY", since=0, timeout_s=10)
        ctx.require("target", (roll.fields["id"], roll.fields["target"]) == ("untouchable", "1"), roll.raw)
        hud = ctx.probe("hud")
        ctx.require("status", "BOUNTY 0/1 HITLESS ROUND" in hud["status"], str(hud))
        ctx.capture("shared_bounty")
    with ctx.step("flat_payment_under_blitz"):
        complete = ctx.wait_event("GAUNTLET_EVENT", "BOUNTY_COMPLETE", since=roll.offset, timeout_s=190)
        common.record(ctx, "completed", complete.raw)
        ctx.require("one_drop", complete.fields["ammo"] == "1", complete.raw)
        payments = ctx.tail.events_since(roll.offset, "GAUNTLET_EVENT", "BOUNTY_PAID")
        ctx.require("paid_once", [p.fields["amount"] for p in payments] == ["1500"], str(payments))
        ctx.capture("paid")
        ctx.wait_event("BZ_EVENT", "ROUND_START", since=complete.offset, timeout_s=90)
        hud = ctx.probe("hud")
        probe = ctx.probe("bounty")
        ctx.require("progress", probe["progress"] == probe["target"] == "1", str(probe))
        ctx.require("token_cleared", "BOUNTY" not in hud["status"], str(hud))
