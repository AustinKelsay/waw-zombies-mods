"""ADR-0010 wall buys on one Stock Map, by real input.

Arrange: invulnerable host, AI pinned, points. Probe: every curated wall buy spawned against a real
wall (``WALLBUY_SPAWN wall=1``). Act, per wall buy: stand at it facing the model, photograph it, read
the prompt, hold real F to buy, hold F again to prove an owned item is not sold twice. The Blade
Boomerang is then thrown with the real melee key (V): it must leave the primary weapon count alone,
fly, and come back. On Der Riese the PaP Cluster Grenade wall refuses the sale until Pack-a-Punch is
linked (the stock Bowie wall buy stays, so there is no mod Bowie wall there).
"""

import time

import _common as common
from waw_harness import capture
from waw_harness.scenarios import Scenario

FUNDS = 40000
NAMES = {"equip_bowie": "Bowie Knife", "war_club": "War Club", "blade_boomerang": "Blade Boomerang",
         "portal_grenade": "Portal Grenade", "pap_cluster": "PaP Cluster Grenade"}
SLOT = {"equip_bowie": "bowie", "war_club": "war_club", "blade_boomerang": "boomerang"}
ITEMS = {
    "nazi_zombie_prototype": ("equip_bowie", "war_club", "blade_boomerang", "portal_grenade"),
    "nazi_zombie_asylum": ("equip_bowie", "war_club", "blade_boomerang", "portal_grenade"),
    "nazi_zombie_sumpf": ("equip_bowie", "war_club", "blade_boomerang", "portal_grenade"),
    "nazi_zombie_factory": ("war_club", "blade_boomerang", "portal_grenade", "pap_cluster"),
}


def spec(map_name: str) -> Scenario:
    slug = map_name.removeprefix("nazi_zombie_")
    return Scenario(
        id=f"wallbuy_buy_{slug}",
        title=f"Wall buys on {slug}: placement photos, prompt, real F purchase, Melee Slot Boomerang throw",
        map_name=map_name,
        tiers=("pr", "nightly"),
        dvars=common.ENHANCED_DVARS,
        launch_cmd="+map",
        fresh_boot=True,
        # Shi No Numa may stay black for minutes on the shared rig; the purchase telemetry does not need
        # the picture, and the photos are taken after the late render below.
        render_timeout_s=0.0 if slug == "sumpf" else None,
        timeout_s=480.0,
    )


def wait_for_picture(ctx, max_s: float = 60.0) -> float:
    """Shi No Numa can render black for minutes: wait (bounded) so the placement photos show the wall."""
    (x, y), (w, h) = ctx.window.client_origin, ctx.window.client_size
    region = (x + w // 2 - 160, y + h // 2 - 90, 320, 180)
    deadline = time.monotonic() + max_s
    variance = 0.0
    while time.monotonic() < deadline:
        variance = capture.region_variance(common.capture_region_image(ctx, "render_probe", region))
        if variance >= 20.0:
            break
        time.sleep(2.0)
    common.record(ctx, "late_render_variance", variance)
    return variance


def score(ctx) -> int:
    return int(ctx.probe("hud")["score"])


def throw_boomerang(ctx, primaries: str, spot: dict) -> None:
    """Real melee press with the Boomerang in the Melee Slot: it flies into the room and comes back."""
    (sx, sy, sz), yaw = spot["stand"], (spot["yaw"] + 180) % 360
    ctx.send(f"teleport {sx} {sy} {sz} {yaw} 0")
    common.settle(ctx)
    time.sleep(0.7)
    cursor = ctx.tail.cursor()
    trace = ctx.start_trace("melee", 30)
    ctx.refocus()
    ctx.input.press("v", 0.1)
    ctx.capture_burst("boomerang_throw", 8, 0.05)
    timing = ctx.wait_trace(trace)
    thrown = ctx.wait_event("BZ_EVENT", "SPECIAL_BOOMERANG_THROW", since=cursor, timeout_s=4.0)
    back = ctx.wait_event("BZ_EVENT", "SPECIAL_BOOMERANG_RETURN", since=cursor, timeout_s=6.0)
    time.sleep(0.8)
    weapons = ctx.probe("weapons")
    common.record(ctx, "boomerang_throw", {"trace": timing, "throw": thrown.raw, "return": back.raw,
                                           "weapons": weapons})
    ctx.check("throw_was_a_scripted_swing", int(timing.get("boom", "0")) > 0, str(timing))
    ctx.check("pierces_up_to_six", thrown.fields.get("max_pierce") == "6", thrown.raw)
    ctx.check("flies_out_into_the_room", int(thrown.fields.get("range", "0")) >= 100, thrown.raw)
    ctx.check("comes_back_and_is_caught", back.fields.get("caught") == "1", back.raw)
    ctx.check("ready_again", weapons.get("boomerang_out") == "0", str(weapons))
    ctx.check("primaries_unchanged_after_throw", weapons.get("primaries") == primaries, str(weapons))
    ctx.check("throw_viewmodel_handed_back", "bz_blade_boomerang" not in weapons.get("weapons", ""), str(weapons))


def run_map(ctx, map_name: str) -> None:
    items = ITEMS[map_name]
    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=FUNDS)
        weapons = ctx.probe("weapons")
        primaries = weapons.get("primaries", "")
        ctx.require("starts_with_the_knife", weapons.get("melee") == "knife", str(weapons))
        if map_name == "nazi_zombie_sumpf":
            wait_for_picture(ctx)

    with ctx.step("probe_placement"):
        spots = common.wallbuys(ctx)
        ctx.require("every_wall_buy_spawned", sorted(spots) == sorted(items), str(sorted(spots)))
        spawns = ctx.tail.events_since(0, "BZ_EVENT", "WALLBUY_SPAWN")
        by_item = {e.fields.get("item"): e for e in spawns if e.fields.get("map") == map_name}
        common.record(ctx, "spawns", {item: e.raw for item, e in by_item.items()})
        for item in items:
            event = by_item.get(item)
            ctx.check(f"{item}_hangs_on_a_wall", event is not None and event.fields.get("wall") == "1"
                      and 12 <= int(event.fields.get("gap", "0")) <= 64, event.raw if event else "missing")

    for item in items:
        with ctx.step(f"buy_{item}"):
            spot = common.stand_at_wall(ctx, item)
            common.settle(ctx)
            time.sleep(0.4)
            ctx.capture(f"wall_{item}")
            prompt = ctx.probe("wallbuys")
            text = prompt.get("prompt_text", "")
            ctx.check(f"{item}_prompt_is_this_wall", prompt.get("prompt") == f"wb_{item}", str(prompt))
            before = score(ctx)
            if item == "pap_cluster":
                ctx.check("cluster_waits_for_pack_a_punch", "Link Pack-a-Punch" in text, text)
                common.buy_from_wall(ctx, item, expect="unavailable", max_hold_s=1.5)
                ctx.check("cluster_refused_free", score(ctx) == before)
                continue
            ctx.check(f"{item}_prompt_names_item_and_price", NAMES[item] in text
                      and f"Cost: {common.WALLBUY_COSTS[item]}" in text, text)
            event = common.buy_from_wall(ctx, item)
            ctx.check(f"{item}_charged", score(ctx) == before - common.WALLBUY_COSTS[item],
                      f"{before} -> {score(ctx)}; {event.raw}")
            weapons = ctx.probe("weapons")
            if item in SLOT:
                ctx.check(f"{item}_fills_the_melee_slot", weapons.get("melee") == SLOT[item], str(weapons))
            ctx.check(f"{item}_uses_no_primary_slot", weapons.get("primaries") == primaries, str(weapons))
            # Owned: holding F again neither charges nor sells it twice.
            after = score(ctx)
            cursor = ctx.tail.cursor()
            ctx.refocus()
            ctx.input.hold_until("f", lambda: False, max_s=1.2)
            ctx.tail.poll()
            again = [e for e in ctx.tail.events_since(cursor, "BZ_EVENT", "WALLBUY_PURCHASE")
                     if e.fields.get("status") == "ok"]
            ctx.check(f"{item}_not_sold_twice", not again and score(ctx) == after, str([e.raw for e in again]))
            ctx.check(f"{item}_prompt_says_owned", "owned" in ctx.probe("wallbuys").get("prompt_text", ""))
            if item == "blade_boomerang":
                throw_boomerang(ctx, primaries, spot)

    with ctx.step("final_photos"):
        # A second pass once everything is owned: Shi No Numa can still be black during the first.
        for item in items:
            common.stand_at_wall(ctx, item)
            common.settle(ctx)
            time.sleep(0.4)
            ctx.capture(f"wall_{item}_final")
