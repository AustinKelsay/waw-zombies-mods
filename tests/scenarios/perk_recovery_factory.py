"""Exercise the priority of three Solo saves with real Station clicks and natural claws.

Second Chance must fire before Quick Revive II. Each save must restore the composed Titan
health cap and keep the entire bought row in place. A final purchase proves that the same
Station still works. No scripted damage, fake down or forced grant stands in for a save.
"""

import time

import _common as common
import _perk_row as row
from solo_down_controls import claw_until
from waw_harness.scenarios import Scenario


SCENARIO = Scenario(
    id="perk_recovery_factory",
    title="Survive three lethal claws in one round and return to the Perk Station",
    map_name="nazi_zombie_factory",
    tiers=("nightly",),
    dvars=common.ENHANCED_DVARS,
    launch_cmd="+map",
    fresh_boot=True,
    timeout_s=600.0,
)

FUNDS = 40000
TITAN_JUGG_II = 440
CART = (
    ("class", "btn_class_titan", "titan", common.CLASS_COST),
    ("perks", "btn_perk_quick_revive", "quick_revive", common.QUICK_REVIVE_COST),
    ("perks", "btn_t2_quick_revive", "quick_revive", 3000),
    ("perks", "btn_perk_juggernog", "juggernog", common.JUGGERNOG_COST),
    ("perks", "btn_t2_juggernog", "juggernog", common.JUGGERNOG_T2_COST),
    ("perks", "btn_apex_second_chance", "second_chance", 10000),
)
KIT = tuple(row.key_for(k) for k in ("juggernog", "quick_revive", "second_chance"))


def check_kit(ctx, label, charges, score, owned=KIT):
    state = ctx.probe("perks")
    common.record(ctx, label + "_perks", state)
    ctx.require(label + "_charges", state["solo_charges"] == str(charges), str(state))
    ctx.require(label + "_health", state["health"] == state["maxhealth"] == str(TITAN_JUGG_II), str(state))
    ctx.require(label + "_loadout", state["class"] == "titan" and state["apex"] == "second_chance"
                and set(state["t2"].split(",")) == {"quick_revive", "juggernog"}, str(state))
    hud = ctx.probe("hud")
    ctx.require(label + "_points", hud["score"] == str(score) and hud["station_open"] == "0", str(hud))
    contents = row.require_row(ctx, label, owned)
    icons = common.oracles.parse_icon_list(contents["icon_list"])
    ctx.require(label + "_tier_ii", {i.shader for i in icons if i.key in KIT[:2]}
                == {"bz_icon_perk_jugg_t2", "bz_icon_perk_revive_t2"}, str(icons))
    return contents["icon_list"]


def run(ctx):
    with ctx.step("shop"):
        common.arrange_solo(ctx, points=FUNDS)
        score = FUNDS
        for station, button, item, price in CART:
            score = common.buy_from_station(ctx, station, button, item, cost=price, score_before=score)
        baseline = check_kit(ctx, "ready", 2, score)
        common.stand_at(ctx, common.FACTORY_OPEN_FLOOR, 90)
        ctx.capture("before_saves")
        ctx.send("freeze_ai 0")

    for label, event, charges in (("second_chance", "PERK_SECOND_CHANCE", 2),
                                   ("first_revive", "PERK_QR2_REVIVE", 1),
                                   ("last_revive", "PERK_QR2_REVIVE", 0)):
        with ctx.step(label):
            start = ctx.tail.cursor()

            def recovered():
                ctx.tail.poll()
                return ctx.tail.first_since(start, "BZ_EVENT", event)

            saved = claw_until(ctx, recovered, label)
            ctx.send("invuln 1")
            ctx.capture(label)
            common.record(ctx, label + "_save", saved.raw)
            after = check_kit(ctx, label, charges, score)
            ctx.require(label + "_same_icons", after == baseline, after)
            # Let the save's own protection expire before arranging another lethal hit.
            time.sleep(int(saved.fields["invuln_sec"]) + 0.5)
            ctx.tail.poll()
            events = [e.event_type for e in ctx.tail.events_since(start, "BZ_EVENT")
                      if e.event_type in ("PERK_SECOND_CHANCE", "PERK_QR2_REVIVE",
                                          "PLAYER_DOWNED", "PERK_DOWN_RESET", "END_GAME")]
            ctx.require(label + "_one_save", events == [event], str(events))
            ctx.require(label + "_no_down", not ctx.tail.dvar_history("player0downs", start), "down counter changed")

    with ctx.step("return_to_station"):
        ctx.send("freeze_ai 1")
        # A last shove can carry the player a few units after teleport. Require
        # the real Use, purchase, drink and full icon row even in that case.
        score = common.buy_from_station(ctx, "perks", "btn_perk_lightweight", "lightweight",
                                        cost=common.LIGHTWEIGHT_COST, score_before=score, tolerance=4)
        check_kit(ctx, "after_return", 0, score, (*KIT, row.key_for("lightweight")))
        ctx.capture("after_return")
        peak = int(row.census(ctx, "after_return")["peak"])
        ctx.require("hud_budget", 0 < peak <= row.HUD_BUDGET, str(peak))
        ctx.require("no_script_errors", not ctx.tail.fatal_errors(0))
