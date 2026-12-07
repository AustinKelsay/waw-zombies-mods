"""Brawler and Brawler II: real knife swings against a zombie with known health (ADR-0010).

Arrange: invulnerable host, AI pinned, a frozen 10,000-health zombie 50u ahead (plus one behind and one to
the side, which a swing without the Assassin Class must never touch). Act: a real melee press (V) with no
perk, then after buying Brawler (2,500) at the Perk Station by real click, then after Brawler II (5,000).
Assert: the knife's stock 150 becomes 225 (1.5x), then 375 (2.5x); Brawler and its Tier 2 show in
``probe perks`` with their HUD icons.
"""

import _common as common
from _assassin_melee import HIT_SPREAD, spots, swing
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="brawler_melee_damage",
    title="Brawler: real knife hits at 1x, Brawler 1.5x and Brawler II 2.5x against a known-health zombie",
    map_name="nazi_zombie_factory",
    tiers=("pr", "nightly"),
    dvars=common.ENHANCED_DVARS,
    launch_cmd="+map",
    fresh_boot=True,
    render_timeout_s=0.0,
    timeout_s=300.0,
)

ICON_KEY = "bz_perk_brawler"


def icon(ctx):
    return [(i.key, i.shader) for i in common.icons(ctx) if i.key == ICON_KEY]


def hit(ctx, label: str, expected: int) -> None:
    lost, _pushes, events, _smashes = swing(ctx, spots("knife"))
    common.record(ctx, f"{label}_damage", lost)
    ctx.check(f"{label}_knife_hit", abs(lost["ahead"] - expected) <= HIT_SPREAD, f"expected {expected}, got {lost}")
    ctx.check(f"{label}_only_the_zombie_ahead", lost["behind"] == 0 and lost["side"] == 0, str(lost))
    ctx.check(f"{label}_no_backstab_without_assassin", not events, str([e.raw for e in events]))


def run(ctx) -> None:
    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=20000)
        perks = ctx.probe("perks")
        ctx.require("no_brawler_yet", "brawler" not in perks.get("t1", "").split(","), str(perks))

    with ctx.step("control_no_brawler"):
        hit(ctx, "control", 150)

    with ctx.step("act_buy_brawler"):
        common.buy_from_station(ctx, "perks", "btn_perk_brawler", "brawler", cost=common.BRAWLER_COST)
        perks = ctx.probe("perks")
        ctx.require("brawler_owned", "brawler" in perks.get("t1", "").split(","), str(perks))
        ctx.check("brawler_icon", icon(ctx) == [(ICON_KEY, "bz_icon_perk_brawler")], str(common.icons(ctx)))

    with ctx.step("brawler_level_1"):
        hit(ctx, "brawler", 225)
        ctx.capture("brawler_icon_full_frame")

    with ctx.step("act_buy_brawler_ii"):
        score = int(ctx.probe("hud")["score"])  # each knife hit also pays 10 points
        common.open_station(ctx, "perks")
        event = common.click_item(ctx, "perks", "btn_t2_brawler", "brawler")
        common.close_station(ctx)
        ctx.require("t2_category", event.fields.get("category") == "perk_t2", event.raw)
        common.expect_purchase(ctx, event, status="ok", cost=common.BRAWLER_T2_COST, score_before=score)
        perks = ctx.probe("perks")
        ctx.require("brawler_ii_owned", "brawler" in perks.get("t2", "").split(","), str(perks))
        ctx.check("brawler_ii_icon", icon(ctx) == [(ICON_KEY, "bz_icon_perk_brawler_t2")], str(common.icons(ctx)))

    with ctx.step("brawler_level_2"):
        hit(ctx, "brawler_ii", 375)
        ctx.capture("brawler_ii_icon_full_frame")
