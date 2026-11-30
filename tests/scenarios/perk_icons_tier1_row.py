"""All four Tier 1 stock perks from the Perk Station on Verruckt draw their icons (#129)."""

import time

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
# Pixel control: look up at the dark ceiling. Facing the Station the lane sits on flickering,
# lamp-lit brown floor, where the gold Double Tap icon barely differs from the background.
LOOK_UP = (1104, 400, 65, 90, -75)
INTRO_TEXT_S = 12.0  # the location title overlaps slot 0 after spawn


def slot_images(ctx, label: str):
    ctx.send("teleport {} {} {} {} {}".format(*LOOK_UP))
    time.sleep(1.0)
    common.settle(ctx)
    out = []
    for slot in range(len(ROW)):
        region = common.oracles.perk_icon_slot_region(ctx.window.client_origin, ctx.window.client_size, slot)
        out.append(common.capture_region_image(ctx, f"slot{slot}_{label}", region))
    return out


def run(ctx) -> None:
    spots = _matrix.VERRUCKT.wings["north"]
    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=FUNDS)
        ctx.require("fresh_spawn_no_icons", ctx.probe("hud").get("icons") == "0", "icons on a fresh spawn")
        time.sleep(INTRO_TEXT_S)
        empty = slot_images(ctx, "empty")
        control = slot_images(ctx, "empty_again")
        for slot, (a, b) in enumerate(zip(empty, control)):
            noise = common.oracles.hud_region_check(a, b, min_changed=SLOT_DRAWN)
            ctx.require(f"control_slot{slot}_is_stable", not noise.drawn, str(noise.as_dict()))

    score = FUNDS
    want = []
    for slot, (perk, cost, key, shader) in enumerate(ROW):
        with ctx.step(f"buy_{perk}"):
            score = common.buy_from_station(ctx, "perks", f"btn_perk_{perk}", perk, cost=cost,
                                            score_before=score, spots=spots)
            want.append((key, shader, slot * 30, -70))
            icons = common.icons(ctx)
            ctx.require(f"icons_after_{perk}", sorted((i.key, i.shader, i.x, i.y) for i in icons) == sorted(want),
                        str([(i.key, i.shader, i.x, i.y) for i in icons]))
            problems = common.oracles.icon_layout_problems(icons)
            ctx.require(f"layout_after_{perk}", not problems, "; ".join(problems))

    with ctx.step("assert_pixels"):
        for slot, image in enumerate(slot_images(ctx, "bought")):
            drawn = common.oracles.hud_region_check(empty[slot], image, min_changed=SLOT_DRAWN)
            ctx.require(f"pixels_slot{slot}", drawn.drawn, str(drawn.as_dict()))
        ctx.capture("row_full_frame")
