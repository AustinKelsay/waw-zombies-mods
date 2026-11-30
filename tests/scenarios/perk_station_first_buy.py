"""Perk Station first buy on a fresh Der Riese spawn: real F + real clicks, HUD icon oracle (#129).

Arrange (F11 bridge): invulnerable host, AI pinned, 500 points, standing at the Perk Station.
Negative controls: an empty-HUD frame of the bottom-left perk lane, then a real click on
Juggernog with 500 points (``insufficient_points``, no debit, no perk).
Act: fund to 20000, real click Juggernog (Tier 1), then Juggernog II (Tier 2).
Assert: ``STATION_PURCHASE|source=ui``, exact debit, ``HasPerk``, ``probe hud`` icon slot and
shader, and the perk-lane pixels against the empty-HUD control.

#129 (Tier 1 Station perks get no HUD icon) is not fixed on ``main``: the Tier 1 icon checks
are ``ctx.known_issue(..., "#129")``, red today. Run with ``--strict-known-issue 129`` once the
fix lands to make them hard checks. Tier 2 icons already work and are asserted strictly.
"""

import _common as common
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="perk_station_first_buy",
    title="Perk Station first buy (fresh spawn): Juggernog T1 + T2 by real click, HUD icon oracle",
    map_name="nazi_zombie_factory",
    tiers=("pr", "nightly"),
    dvars=common.ENHANCED_DVARS,
    launch_cmd="+map",
    fresh_boot=True,
    known_issues=("#129",),
    timeout_s=150.0,
)

FUNDS = 20000
# A 36px icon fills ~73% of the 42px slot-0 crop; a third of it changing means "drawn".
SLOT_DRAWN = 0.3


def run(ctx) -> None:
    with ctx.step("arrange_fresh_spawn"):
        common.arrange_solo(ctx, points=500)
        perks = ctx.probe("perks")
        ctx.require("fresh_spawn_no_perks", perks.get("t1") == "-" and perks.get("stock") == "-", str(perks))
        ctx.require("fresh_spawn_no_icons", ctx.probe("hud").get("icons") == "0", "carryover icons on a fresh spawn")
        common.stand_at(ctx, common.FACTORY_STATIONS["perks"])
        lane = common.perk_lane(ctx)
        slot0 = common.oracles.perk_icon_slot_region(ctx.window.client_origin, ctx.window.client_size, 0)
        common.record(ctx, "regions", {"perk_lane": list(lane), "slot0": list(slot0)})
        common.settle(ctx, lane)
        ctx.capture("lane_negative_empty_hud", region=lane)
        negative = common.capture_region_image(ctx, "slot0_negative_empty_hud", slot0)
        ctx.capture("negative_full_frame")

    with ctx.step("negative_insufficient_points"):
        common.open_station(ctx, "perks")
        event = common.click_item(ctx, "perks", "btn_perk_juggernog", "juggernog")
        common.close_station(ctx)
        common.expect_purchase(ctx, event, status="insufficient_points", cost=common.JUGGERNOG_COST, score_before=500)
        perks = ctx.probe("perks")
        ctx.require("no_perk_after_refusal", "specialty_armorvest" not in perks.get("stock", ""), perks.get("stock", ""))
        refused = common.hud_region_check(ctx, "slot0_after_refusal", negative, slot0, min_changed=SLOT_DRAWN)
        ctx.check("refusal_draws_no_icon", not refused.drawn, str(refused.as_dict()))

    with ctx.step("act_buy_juggernog_t1"):
        ctx.send(f"points {FUNDS}")
        score = common.buy_from_station(ctx, "perks", "btn_perk_juggernog", "juggernog",
                                        cost=common.JUGGERNOG_COST, score_before=FUNDS)

    with ctx.step("assert_t1_perk_and_icon"):
        perks = ctx.probe("perks")
        ctx.require("t1_juggernog_owned", "juggernog" in perks.get("t1", "").split(","), perks.get("t1", ""))
        ctx.require("t1_hasperk_armorvest", "specialty_armorvest" in perks.get("stock", "").split(","), perks.get("stock", ""))
        common.record(ctx, "t1_health", {"health": perks.get("health"), "maxhealth": perks.get("maxhealth")})
        icons = common.icons(ctx)
        common.record(ctx, "t1_icons", [i.__dict__ for i in icons])
        jugg = [i for i in icons if i.key == "specialty_armorvest"]
        ctx.known_issue(
            "t1_juggernog_icon_slot_present", len(jugg) == 1 and jugg[0].x == 0 and jugg[0].y == -70, "#129",
            f"probe hud icon_list={[(i.key, i.shader, i.x, i.y) for i in icons]} (want specialty_armorvest at slot 0, y=-70)",
        )
        t1 = common.hud_region_check(ctx, "slot0_after_t1", negative, slot0, min_changed=SLOT_DRAWN)
        ctx.capture("lane_after_t1", region=lane)
        ctx.known_issue("t1_juggernog_icon_pixels_drawn", t1.drawn, "#129", f"slot 0 vs empty-HUD control: {t1.as_dict()}")
        ctx.capture("after_t1_full_frame")

    with ctx.step("act_buy_juggernog_t2"):
        common.open_station(ctx, "perks")
        event = common.click_item(ctx, "perks", "btn_t2_juggernog", "juggernog")
        common.close_station(ctx)
        ctx.require("t2_category", event.fields.get("category") == "perk_t2", event.raw)
        score = common.expect_purchase(ctx, event, status="ok", cost=common.JUGGERNOG_T2_COST, score_before=score)

    with ctx.step("assert_t2_perk_and_icon"):
        perks = ctx.probe("perks")
        ctx.require("t2_juggernog_owned", "juggernog" in perks.get("t2", "").split(","), perks.get("t2", ""))
        icons = common.icons(ctx)
        common.record(ctx, "t2_icons", [i.__dict__ for i in icons])
        ctx.require(
            "t2_juggernog_icon_slot",
            [(i.key, i.shader, i.x, i.y) for i in icons if i.key == "specialty_armorvest"]
            == [("specialty_armorvest", "bz_icon_perk_jugg_t2", 0, -70)],
            str([(i.key, i.shader, i.x, i.y) for i in icons]),
        )
        problems = oracles_problems(icons)
        ctx.require("t2_icon_layout_clean", not problems, "; ".join(problems))
        t2 = common.hud_region_check(ctx, "slot0_after_t2", negative, slot0, min_changed=SLOT_DRAWN)
        ctx.require("t2_icon_pixels_drawn", t2.drawn, f"slot 0 vs empty-HUD control: {t2.as_dict()}")
        ctx.capture("lane_after_t2", region=lane)
        ctx.capture("after_t2_full_frame")
        ctx.require("final_score", ctx.probe("hud").get("score") == str(FUNDS - common.JUGGERNOG_COST - common.JUGGERNOG_T2_COST), "")


def oracles_problems(icons):
    return common.oracles.icon_layout_problems(icons)
