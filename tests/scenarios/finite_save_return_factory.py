"""Opt-in Finite shop decisions before and after a real Quick Revive save.

A solo save retains the base perk. The two-player bleed-out case loses it.
"""
from dataclasses import replace

import _common as common
import finite_perk_station as pilot
from solo_down_controls import claw_until

SCENARIO = replace(pilot.SCENARIO, id="finite_save_return_factory", timeout_s=540,
                   title="Finite Mistral 5 Nano returns to the Perk Station after a Quick Revive save")


def run(ctx):
    with ctx.step("base_perk"):
        common.arrange_solo(ctx, points=10000)
        score = pilot.buy_tier(ctx, "tier1", 2500, 10000)
        score = common.buy_from_station(ctx, "perks", "btn_perk_quick_revive", "quick_revive",
                                        cost=common.QUICK_REVIVE_COST, score_before=score)
        ctx.require("one_charge", ctx.probe("perks")["solo_charges"] == "1", "Quick Revive missing")
    with ctx.step("survive_claw"):
        common.stand_at(ctx, common.FACTORY_OPEN_FLOOR, 90)
        cursor = ctx.tail.cursor()
        x, y, z = common.FACTORY_OPEN_FLOOR
        ctx.send(f"spawn_zombie_at {x} {y + 35} {z} new 10000")
        ctx.send("freeze_ai 0")

        def saved():
            # Tier I consumes a charge without Tier II's protection event.
            state = ctx.probe("perks")
            return state if state["solo_charges"] == "0" else None

        snapshot = claw_until(ctx, saved, "quick_revive")
        ctx.send("invuln 1")
        ctx.send("freeze_ai 1")
        common.record(ctx, "save", snapshot)
        ctx.require("health_restored", int(snapshot["health"]) > 1, str(snapshot))
        state = ctx.probe("perks")
        ctx.require("charge_spent", state["solo_charges"] == "0", str(state))
        ctx.require("base_retained", "juggernog" in state["t1"].split(",") and
                    "juggernog" not in state["t2"].split(","), str(state))
        ctx.require("points_retained", int(ctx.probe("hud")["score"]) == score, str(score))
        ctx.capture("after_save")
    with ctx.step("return_and_upgrade"):
        pilot.buy_tier(ctx, "tier2", 5000, score)
        ctx.require("no_down", not ctx.tail.events_since(cursor, "BZ_EVENT", "PLAYER_DOWNED"), "")
        ctx.require("clean", not ctx.tail.fatal_errors(cursor), "script failure")
