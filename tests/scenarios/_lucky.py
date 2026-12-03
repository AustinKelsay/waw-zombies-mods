"""Shared Lucky steps (PT2-T4, #132)."""

import _common as common

LUCKY_COST = 2500
LUCKY_T2_COST = 5000
FUNDS = 20000
ICON = ("bz_perk_lucky", "bz_icon_perk_lucky")
ICON_T2 = ("bz_perk_lucky", "bz_icon_perk_lucky_t2")  # Tier II swaps the shader in place (Sheet 12)


def buy_tier_1(ctx, spots=None) -> int:
    score = common.buy_from_station(ctx, "perks", "btn_perk_lucky", "lucky", cost=LUCKY_COST, score_before=FUNDS, spots=spots)
    perks = ctx.probe("perks")
    ctx.require("lucky_owned", "lucky" in perks.get("t1", "").split(","), perks.get("t1", ""))
    require_icon(ctx, "t1")
    return score


def buy_tier_2(ctx, score: int, spots=None) -> int:
    score = common.buy_from_station(ctx, "perks", "btn_t2_lucky", "lucky", cost=LUCKY_T2_COST, score_before=score, spots=spots)
    perks = ctx.probe("perks")
    ctx.require("lucky_t2_owned", "lucky" in perks.get("t2", "").split(","), perks.get("t2", ""))
    require_icon(ctx, "t2")
    return score


def require_icon(ctx, label: str) -> None:
    icons = common.icons(ctx)
    expected = ICON_T2 if label == "t2" else ICON
    ctx.require(f"{label}_icon", [(i.key, i.shader, i.x, i.y) for i in icons] == [(*expected, 0, -70)], str(icons))


def station_run(ctx, plan) -> None:
    spots = next(iter(plan.wings.values()))
    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=FUNDS)
    with ctx.step("act_buy_both_tiers"):
        score = buy_tier_1(ctx, spots)
        score = buy_tier_2(ctx, score, spots)
        ctx.capture("lucky_owned")
    with ctx.step("assert_score"):
        ctx.require("exact_debit", score == FUNDS - LUCKY_COST - LUCKY_T2_COST, str(score))
