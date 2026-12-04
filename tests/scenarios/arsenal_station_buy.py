"""Exercise the Arsenal buttons for equipment, upgrades and finite-ammo primaries."""

import time

import _common as common
from waw_harness import menu_rects
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="arsenal_station_buy",
    title="Arsenal: prerequisite denial, upgrades, melee swap, Portal Grenade and ammo refill",
    map_name="nazi_zombie_factory",
    tiers=("pr", "nightly"),
    dvars=common.ENHANCED_DVARS,
    launch_cmd="+map",
    fresh_boot=True,
    timeout_s=180.0,
)

MENU = "bz_station_arsenal"
FUNDS = 48000
REFILL_ITEM = "cryo_cannon"
REFILL_BUTTON = "btn_elem_cryo_cannon"
REFILL_WEAPON = "bz_cryo_cannon"


def buy(ctx, button, item, score, *, cost=5000, status="ok", category=None):
    event = common.click_item(ctx, "arsenal", button, item)
    if category:
        ctx.require(f"{item}_category_{category}", event.fields.get("category") == category, event.raw)
    remaining = score - cost if status == "ok" else score
    ctx.require(f"{item}_status", event.fields["status"] == status, event.raw)
    ctx.require(f"{item}_debit", int(event.fields["score"]) == remaining, event.raw)
    if status == "ok":
        ctx.require(f"{item}_cost", int(event.fields["cost"]) == cost, event.raw)
    return remaining


def weapon_clip(weapons, weapon):
    return int(dict(clip.split(":") for clip in weapons["clips"].split(","))[weapon])


def run(ctx):
    with ctx.step("open_and_check_prerequisite"):
        common.arrange_solo(ctx, points=FUNDS)
        common.open_station(ctx, "arsenal")
        score = buy(ctx, "btn_pap_bowie", "pap_bowie", FUNDS, status="missing_prereq")
        time.sleep(0.5)
        ctx.capture("arsenal_denial")

    with ctx.step("buy_melee_and_ordnance"):
        score = buy(ctx, "btn_pap_knife", "pap_knife", score)
        score = buy(ctx, "btn_pap_cluster", "pap_cluster", score)
        score = buy(ctx, "btn_gear_war_club", "war_club", score)
        score = buy(ctx, "btn_gear_pap_war_club", "pap_war_club", score)
        score = buy(ctx, "btn_gear_equip_bowie", "equip_bowie", score, cost=3000)
        score = buy(ctx, "btn_pap_bowie", "pap_bowie", score)
        score = buy(ctx, "btn_gear_war_club", "war_club", score, cost=0)
        score = buy(ctx, "btn_gear_portal_grenade", "portal_grenade", score)
        common.close_station(ctx)
        clips = ctx.probe("weapons")["clips"]
        ctx.require("portal_starts_with_two_charges", "bz_portal_grenade:2" in clips, clips)

    with ctx.step("buy_primaries"):
        common.open_station(ctx, "arsenal")
        score = buy(ctx, "btn_elem_acid_sprayer", "acid_sprayer", score, category="element_weapon")
        score = buy(ctx, "btn_elem_multi_crossbow", "multi_crossbow", score, category="element_weapon")
        buy(ctx, REFILL_BUTTON, REFILL_ITEM, score, category="element_weapon")
        common.close_station(ctx)

    with ctx.step("fire_to_make_room_for_ammo"):
        common.stand_at(ctx, common.FACTORY_OPEN_FLOOR, 180)
        weapons = ctx.probe("weapons")
        ctx.require("cryo_cannon_equipped", weapons["current"] == REFILL_WEAPON, str(weapons))
        full_clip = weapon_clip(weapons, REFILL_WEAPON)
        # The stock intro can accept menu actions before it enables the player's weapon.
        cx, cy = menu_rects.virtual_to_screen(320, 240, ctx.window.client_origin, ctx.window.client_size)
        for _ in range(8):
            ctx.input.click(round(cx), round(cy))
            time.sleep(0.8)
            weapons = ctx.probe("weapons")
            if weapon_clip(weapons, REFILL_WEAPON) < full_clip:
                break
        ctx.require("cryo_cannon_has_room_for_ammo", 0 <= weapon_clip(weapons, REFILL_WEAPON) < full_clip, str(weapons))

    with ctx.step("deny_short_refill_then_buy"):
        ctx.send("points 2499")
        common.open_station(ctx, "arsenal")
        buy(ctx, REFILL_BUTTON, REFILL_ITEM, 2499,
            status="insufficient_points", category="element_ammo")
        time.sleep(0.5)
        ctx.capture("arsenal_refill_short")
        common.close_station(ctx)

        ctx.send("points 3200")
        common.open_station(ctx, "arsenal")
        bounds = menu_rects.item_screen_rect(
            ctx.menu_rects, MENU, REFILL_BUTTON, ctx.window.client_origin, ctx.window.client_size,
        )
        ctx.input.move(bounds.center[0] + 4, bounds.center[1] + 4)
        time.sleep(0.12)
        ctx.input.move(*bounds.center)
        time.sleep(0.3)
        ctx.capture("arsenal_refill_focus")
        score = buy(ctx, REFILL_BUTTON, REFILL_ITEM, 3200, cost=2500, category="element_ammo")
        time.sleep(0.5)
        ctx.capture("arsenal_refilled")
        common.close_station(ctx)
        hud = ctx.probe("hud")
        ctx.require("refill_hud_score", int(hud["score"]) == score, str(hud))
        weapons = ctx.probe("weapons")
        ctx.require("cryo_cannon_refilled", weapon_clip(weapons, REFILL_WEAPON) == full_clip, str(weapons))
