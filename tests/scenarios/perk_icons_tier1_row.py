"""All four Tier 1 stock perks from the Perk Station on Verruckt draw their icons (#129)."""

import _common as common
import _matrix
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="perk_icons_tier1_row",
    title="Perk Station on Verruckt: four Tier 1 stock perks fill icon slots 0-3",
    map_name="nazi_zombie_asylum",
    tiers=("nightly",),
    dvars=common.ENHANCED_DVARS,
    launch_cmd="+map",
    fresh_boot=True,
    timeout_s=180.0,
)

FUNDS = 30000
ROW = (
    ("juggernog", 2500, "specialty_armorvest", "specialty_juggernaut_zombies"),
    ("speed_cola", 3000, "specialty_fastreload", "specialty_fastreload_zombies"),
    ("double_tap", 2000, "specialty_rof", "specialty_doubletap_zombies"),
    ("quick_revive", 1500, "specialty_quickrevive", "specialty_quickrevive_zombies"),
)
SLOT_DRAWN = 0.3


def run(ctx) -> None:
    spots = _matrix.VERRUCKT.wings["north"]
    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=FUNDS)
        ctx.require("fresh_spawn_no_icons", ctx.probe("hud").get("icons") == "0", "icons on a fresh spawn")

    score = FUNDS
    want = []
    for slot, (perk, cost, key, shader) in enumerate(ROW):
        with ctx.step(f"buy_{perk}"):
            # Control right before the buy: this slot is still empty.
            region = common.oracles.perk_icon_slot_region(ctx.window.client_origin, ctx.window.client_size, slot)
            common.stand_at(ctx, spots["perks"])
            common.settle(ctx)
            empty = common.capture_region_image(ctx, f"slot{slot}_empty", region)
            score = common.buy_from_station(ctx, "perks", f"btn_perk_{perk}", perk, cost=cost,
                                            score_before=score, spots=spots)
            want.append((key, shader, slot * 30, -70))
            icons = common.icons(ctx)
            ctx.require(f"icons_after_{perk}", sorted((i.key, i.shader, i.x, i.y) for i in icons) == sorted(want),
                        str([(i.key, i.shader, i.x, i.y) for i in icons]))
            problems = common.oracles.icon_layout_problems(icons)
            ctx.require(f"layout_after_{perk}", not problems, "; ".join(problems))
            drawn = common.hud_region_check(ctx, f"slot{slot}_after", empty, region, min_changed=SLOT_DRAWN)
            ctx.require(f"pixels_after_{perk}", drawn.drawn, str(drawn.as_dict()))

    with ctx.step("evidence"):
        ctx.capture("row_full_frame")
