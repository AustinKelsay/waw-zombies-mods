"""Lightweight at the Perk Station: Tier I and Tier II by real click, exact debit, HUD icon (ADR-0009).

Arrange: invulnerable host, AI pinned, 20000 points, standing at the Perk Station.
Act: real F, real click on Lightweight (2500), then Lightweight II (5000).
Assert: ``STATION_PURCHASE|source=ui`` with the exact debit, the perk and its Tier 2 in ``probe perks``,
and the icon slot with its Tier I then Tier II shader.
"""

import _common as common
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="lightweight_station_buy",
    title="Lightweight and Lightweight II bought at the Perk Station by real click",
    map_name="nazi_zombie_factory",
    tiers=("pr", "nightly"),
    dvars=common.ENHANCED_DVARS,
    launch_cmd="+map",
    fresh_boot=True,
    timeout_s=150.0,
    render_timeout_s=0.0,  # purchases and icon shaders are verified by menu events and HUD probes
)

FUNDS = 20000
ICON_KEY = "bz_perk_lightweight"


def icon(ctx):
    return [(i.key, i.shader) for i in common.icons(ctx) if i.key == ICON_KEY]


def run(ctx) -> None:
    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=FUNDS)
        perks = ctx.probe("perks")
        ctx.require("fresh_spawn_no_lightweight", "lightweight" not in perks.get("t1", "").split(","), str(perks))

    with ctx.step("act_buy_lightweight_t1"):
        score = common.buy_from_station(ctx, "perks", "btn_perk_lightweight", "lightweight",
                                        cost=common.LIGHTWEIGHT_COST, score_before=FUNDS)

    with ctx.step("assert_t1"):
        perks = ctx.probe("perks")
        ctx.require("t1_lightweight_owned", "lightweight" in perks.get("t1", "").split(","), perks.get("t1", ""))
        ctx.require("t1_not_t2", "lightweight" not in perks.get("t2", "").split(","), perks.get("t2", ""))
        ctx.require("t1_icon", icon(ctx) == [(ICON_KEY, "bz_icon_perk_lightweight")], str(common.icons(ctx)))
        ctx.capture("after_t1_full_frame")

    with ctx.step("act_buy_lightweight_t2"):
        common.open_station(ctx, "perks")
        event = common.click_item(ctx, "perks", "btn_t2_lightweight", "lightweight")
        common.close_station(ctx)
        ctx.require("t2_category", event.fields.get("category") == "perk_t2", event.raw)
        score = common.expect_purchase(ctx, event, status="ok", cost=common.LIGHTWEIGHT_T2_COST, score_before=score)

    with ctx.step("assert_t2"):
        perks = ctx.probe("perks")
        ctx.require("t2_lightweight_owned", "lightweight" in perks.get("t2", "").split(","), perks.get("t2", ""))
        ctx.require("t2_icon", icon(ctx) == [(ICON_KEY, "bz_icon_perk_lightweight_t2")], str(common.icons(ctx)))
        problems = common.oracles.icon_layout_problems(common.icons(ctx))
        ctx.require("icon_layout_clean", not problems, "; ".join(problems))
        ctx.capture("after_t2_full_frame")
        ctx.require("final_score", ctx.probe("hud").get("score") == str(FUNDS - common.LIGHTWEIGHT_COST - common.LIGHTWEIGHT_T2_COST), "")
