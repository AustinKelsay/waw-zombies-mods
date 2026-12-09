"""Shared Apex Lucky steps (#306)."""

import _common as common

LUCKY_COST = 10000
FUNDS = 20000
ICON = ("bz_apex_lucky", "bz_icon_perk_lucky")


def buy_lucky(ctx, spots=None) -> int:
    score = common.buy_from_station(ctx, "perks", "btn_apex_lucky", "lucky", cost=LUCKY_COST, score_before=FUNDS, spots=spots)
    perks = ctx.probe("perks")
    ctx.require("lucky_owned", "lucky" in perks.get("apex", "").split(","), str(perks))
    ctx.require("no_lucky_tiers", all("lucky" not in perks.get(t, "").split(",") for t in ("t1", "t2")), str(perks))
    icons = common.icons(ctx)
    ctx.require("apex_icon", [(i.key, i.shader, i.x, i.y) for i in icons] == [(*ICON, 0, -70)], str(icons))
    return score


def station_run(ctx, plan) -> None:
    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=FUNDS)
    with ctx.step("act_buy_lucky"):
        score = buy_lucky(ctx, plan.stations)
        ctx.capture("lucky_owned")
        ctx.require("exact_debit", score == FUNDS - LUCKY_COST, str(score))
