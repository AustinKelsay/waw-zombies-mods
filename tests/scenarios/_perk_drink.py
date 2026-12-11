"""#394 perk-bottle drink on Verrueckt, Shi No Numa and Der Riese (Enhanced Mode). RUN ON THE RIG.

Each ``perk_drink_<map>`` boots one bottle map in Enhanced Mode and checks, by real input:

- a Specialty Perk Station buy (real F, real click on Stamin-Up, held Ray Gun): the menu closes
  (``STATION_CLOSE|reason=drink``), the Double Tap bottle is in hand mid-drink (frame), the perk is not
  owned until ``PERK_DRINK|result=applied``, then it is, at the exact debit, back on the Ray Gun with
  every gun kept;
- the stock Juggernog machine's Tier 2 (``_stock_tier2``): its own Juggernog bottle plays the same way.

The Roguelite Perk Machine drink is checked by ``roguelite_machines_<map>``; Nacht's unchanged
cha-ching and blur by ``roguelite_machines_prototype``.
"""

from __future__ import annotations

import time

import _common as common
import _matrix
import _roguelite as rl
import _stock_tier2 as stock_tier2
from waw_harness.scenarios import Scenario

FUNDS = 20000
STAMINUP_COST = 2000
WONDER_WEAPON = "ray_gun"


def scenario(short: str) -> Scenario:
    return Scenario(
        id=f"perk_drink_{short}",
        title=f"Perk-bottle drink at the Perk Station and a stock Tier 2 on {short} (#394)",
        map_name=f"nazi_zombie_{short}",
        tiers=("nightly",),
        dvars=common.ENHANCED_DVARS,
        launch_cmd="+map",
        fresh_boot=True,
        timeout_s=600.0,
        render_timeout_s=0.0 if short == "sumpf" else None,
    )


def run(ctx, short: str) -> None:
    plan = _matrix.PLANS[short]
    # The stock machine's Tier 2: power, native Tier 1 (the stock drink), then Tier 2 with its own bottle.
    # First, so Shi No Numa's view is lit by the Station frame.
    stock_tier2.run(ctx, short)
    with ctx.step("station_buy_drinks"):
        common.arrange_solo(ctx, points=FUNDS)
        ctx.send(f"give_weapon {WONDER_WEAPON}")
        common.stand_at(ctx, plan.stations["perks"])
        deadline = time.monotonic() + 4.0
        before = ctx.probe("weapons")
        while before.get("current") != WONDER_WEAPON and time.monotonic() < deadline:
            time.sleep(0.25)  # the Ray Gun's raise
            before = ctx.probe("weapons")
        common.record(ctx, "before", before)
        ctx.require("wonder_weapon_in_hand", before.get("current") == WONDER_WEAPON, str(before))
        since = ctx.tail.cursor()
        score = common.buy_from_station(ctx, "perks", "btn_perk_staminup", "staminup", cost=STAMINUP_COST,
                                        score_before=FUNDS, spots=plan.stations)
        ctx.tail.poll()
        closed = ctx.tail.first_since(since, "BZ_EVENT", "STATION_CLOSE", reason="drink")
        ctx.require("station_closed_for_the_drink", closed is not None, "no STATION_CLOSE|reason=drink")
        drink = ctx.tail.first_since(since, "GAUNTLET_EVENT", "PERK_DRINK", perk="staminup")
        common.record(ctx, "station_drink", dict(drink.fields) if drink else {})
        ctx.require("station_drank_doubletap", drink is not None and drink.fields.get("bottle") == "zombie_perk_bottle_doubletap",
                    drink.raw if drink else "-")
        perks = ctx.probe("perks")
        ctx.require("staminup_owned_after_drink", "staminup" in perks.get("t1", "").split(","), str(perks))
        after = rl.wait_current(ctx, WONDER_WEAPON)
        common.record(ctx, "after", after)
        ctx.require("wonder_weapon_restored", after.get("current") == WONDER_WEAPON, str(after))
        ctx.require("every_gun_kept", set(before.get("weapons", "").split(",")) == set(after.get("weapons", "").split(",")),
                    f"{before.get('weapons')} -> {after.get('weapons')}")
        ctx.require("final_score", int(ctx.probe("hud")["score"]) == score, str(score))
        ctx.capture("after_station_drink")
    ctx.require("no_script_errors_end", not ctx.tail.fatal_errors(0), str(ctx.tail.fatal_errors(0)[:3]))
