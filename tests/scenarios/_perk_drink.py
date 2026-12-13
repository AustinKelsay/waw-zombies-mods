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
from art_capture import motion
from waw_harness.scenarios import Scenario

FUNDS = 20000
STAMINUP_COST = 2000
WONDER_WEAPON = "ray_gun"


def stroke_checks(rows):
    """A complete stroke behind the bottle must fail even if its travel was correct."""
    held = [r for r in rows if r[1]]
    clear = [r for r in rows if not r[1]]
    return {
        "lamp_on_during_drink": any(r[2] >= 85 and r[5] == 35 for r in held),
        "still_while_drinking": bool(held) and all(r[3] < 0.1 and r[4] < 0.1 for r in held),
        "raised_after_drink": any(r[3] >= 10.8 and r[4] >= 16 and r[5] == 35 for r in clear),
        "returned_after_drink": bool(clear) and clear[-1][3] < 0.1 and clear[-1][4] < 0.1 and clear[-1][5] == 100,
    }


def watch_stroke(ctx):
    rows = []
    mid_drink = opened = False
    clear_ms = None
    deadline = time.monotonic() + 55
    while time.monotonic() < deadline:
        p = ctx.probe("station_motion")
        now = int(p["time"])
        drinking = p["drinking"] == "1"
        lamp = (int(p["perks_lamp"]) + 180) % 360 - 180
        rows.append((now, drinking, lamp, int(p["sleeves"]) / 10, float(p["perks_travel"]), int(p.get("hint_alpha", 0))))
        if drinking:
            # The hands can still be empty 800 ms into the stock raise.
            if not mid_drink and now - rows[0][0] >= 1800:
                ctx.capture("staminup_station_drink")
                mid_drink = True
            continue
        if clear_ms is None:
            clear_ms = now
        if now - clear_ms >= 2900:
            break
        if not opened and now - clear_ms >= 800:
            ctx.capture("staminup_station_open")
            opened = True
    common.record(ctx, "bottle_stroke", rows)
    ctx.require("bottle_sequence_complete", mid_drink and opened and clear_ms is not None and rows[-1][0] - clear_ms >= 2900)
    for name, passed in stroke_checks(rows).items():
        ctx.check(name, passed, str(rows))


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
        common.open_station(ctx, "perks", spots=plan.stations, pitch=8)
        since = ctx.tail.cursor()
        with motion(ctx, "bottle_stroke", 65, stop_on_exit=True):
            event = common.click_item(ctx, "perks", "btn_perk_staminup", "staminup", spots=plan.stations, follow_drink=False)
            ctx.require("paid_for_perk", event.fields.get("status") == "ok", event.raw)
            watch_stroke(ctx)
        score = common.expect_purchase(ctx, event, status="ok", cost=STAMINUP_COST, score_before=FUNDS)
        ctx.tail.poll()
        closed = ctx.tail.first_since(since, "BZ_EVENT", "STATION_CLOSE", reason="drink")
        ctx.require("station_closed_for_the_drink", closed is not None, "no STATION_CLOSE|reason=drink")
        drink = ctx.tail.first_since(since, "GAUNTLET_EVENT", "PERK_DRINK", perk="staminup")
        common.record(ctx, "station_drink", dict(drink.fields) if drink else {})
        ctx.require("staminup_drink_applied", drink is not None and drink.fields.get("result") == "applied")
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
