"""#129: real stock Last Stand, teammate hold-Use, and Perk Station re-buy."""

from __future__ import annotations

import math
import time

from waw_harness import capture, menu_rects, oracles
from waw_harness.coop import arrange, player_probe, start_map, wait_parity
from waw_harness.scenarios import Scenario, ScenarioFailure

NACHT = "nazi_zombie_prototype"
FACTORY = "nazi_zombie_factory"
ASYLUM = "nazi_zombie_asylum"
# Each entry faces the Perk Station and leaves a reachable spot behind the player.
STATIONS = {
    FACTORY: (-245, -140, 1, 180),
    ASYLUM: (1100, 410, 65, 90),
    NACHT: (-141, 330, 1, 180),
}
PERK = "staminup"
GIVEBACK_WEAPON = "zombie_thompson"
MENU = "bz_station_perks"
SLOT = "bz_perk_staminup:bz_icon_perk_staminup_t2:0"
SCENARIO = Scenario(
    id="coop_down_revive_rebuy",
    title="Two-client Perk Station buy, stock revive, re-buy and build parity",
    map_name=FACTORY,
    tiers=("nightly",),
    requires_peer=True,
    timeout_s=1800,
)


def buy_perk(pair, role, name, label, map_name):
    endpoint = pair.endpoints[role]
    rects = menu_rects.load_menu_rects(pair.host.config.dist_test_dir / "menu_rects.json")
    closed = True
    for item, category in (("btn_perk_staminup", "perk"), ("btn_t2_staminup", "perk_t2")):
        if closed:
            since = pair.cursors()["host"]
            endpoint.press("f", 0.7)
            pair.wait_host(since, "BZ_EVENT", "STATION_OPEN", player=name, station="perks")
            pair.capture(f"{label}_{category}_station", role)
            time.sleep(0.6)
        x, y, width, height = rects["menus"][MENU]["items"][item]["rect"]
        since = pair.cursors()["host"]
        endpoint.click(x + width / 2, y + height / 2)
        bought = pair.wait_host(since, "BZ_EVENT", "STATION_PURCHASE", player=name, category=category, item=PERK)
        if bought.fields.get("status") != "ok":
            raise ScenarioFailure(bought.raw)
        # #394: off Nacht the buy closes the Station and drinks a bottle; the perk applies after it.
        drink = pair.wait_host(since, "GAUNTLET_EVENT", "PERK_DRINK", timeout=12, player=name, perk=PERK) \
            if map_name != NACHT else None
        closed = drink is not None
        if drink is not None and drink.fields.get("result") != "applied":
            raise ScenarioFailure(drink.raw)
    if not closed:
        since = pair.cursors()["host"]
        endpoint.press("Escape")
        pair.wait_host(since, "BZ_EVENT", "STATION_CLOSE", player=name)
    assert_slot(pair, name, present=True)
    time.sleep(0.45)
    return capture.read_png(pair.capture(f"{label}_icon", role))


def assert_slot(pair, name, *, present):
    record = player_probe(pair, name, "perks")
    expected = (PERK, PERK, SLOT) if present else ("-", "-", "-")
    if tuple(record.get(key) for key in ("t1", "t2", "slots")) != expected:
        raise ScenarioFailure(f"Expected perk state {expected} for {name}, got {record}")


def slot_regions(pair, role, image):
    # HUD slots are 24x24, on 30-unit centers, anchored to the lower left.
    # The optional origin accounts for per-profile safe-area calibration.
    x, y = pair.config.get("perk_origin", {}).get(role, (0, 410))
    scale = image.height / 480
    return [(round((x + i * 30) * scale), round(y * scale), round(24 * scale), round(24 * scale)) for i in range(4)]


def verify_icon_frames(pair, role, empty, original, lost, rebought):
    regions = slot_regions(pair, role, original)
    if any((frame.width, frame.height) != (original.width, original.height) for frame in (empty, lost, rebought)):
        raise ScenarioFailure(f"{role} framebuffer size changed during the match")
    x, y, w, h = regions[0]
    # Learn pixels painted by the original purchase. Sampling only these pixels
    # allows the color behind the icon to differ in the downed/carryover view.
    def distance(a, b):
        return max(abs(left - right) for left, right in zip(a[:3], b[:3]))

    mask = [(dx, dy) for dx in range(w) for dy in range(h)
            if distance(original.pixel(x + dx, y + dy), empty.pixel(x + dx, y + dy)) >= 30]
    if len(mask) < 0.08 * w * h:
        raise ScenarioFailure(f"{role} purchase painted no icon in the first HUD slot")

    def similarity(frame, region):
        ox, oy, _, _ = region
        return sum(
            distance(frame.pixel(ox + dx, oy + dy), original.pixel(x + dx, y + dy)) <= 36
            for dx, dy in mask
        ) / len(mask)

    restored = [similarity(rebought, region) for region in regions]
    downed = similarity(lost, regions[0])
    pair.bundles[role].meta.setdefault("perk_frame_checks", []).append({"restored": restored, "lost": downed})
    if restored[0] < 0.7 or max(restored[1:]) >= 0.7 or downed >= 0.7:
        raise ScenarioFailure(f"{role} expected one visible perk icon in slot 0, got {restored}; lost={downed:.2f}")


def exercise_revive(pair, map_name, role, label):
    other = "guest" if role == "host" else "host"
    name, reviver = (pair.config[f"{who}_name"] for who in (role, other))
    x, y, z, yaw = STATIONS[map_name]
    pair.send("freeze_ai 1")
    for player in (name, reviver):
        arrange(pair, player, "invuln 1")
    arrange(pair, name, f"teleport {x} {y} {z} {yaw} 0")
    arrange(pair, name, "points 60000")
    assert_slot(pair, name, present=False)
    time.sleep(0.45)
    empty = capture.read_png(pair.capture(f"{label}_empty", role))
    original = buy_perk(pair, role, name, label, map_name)
    arrange(pair, name, f"give_weapon {GIVEBACK_WEAPON}")
    weapons = set(player_probe(pair, name, "weapons")["weapons"].split(","))
    if GIVEBACK_WEAPON not in weapons:
        raise ScenarioFailure(f"{name} did not receive the arranged Last Stand giveback weapon")
    hold = float(player_probe(pair, reviver, "perks")["revive_time"]) + 0.7
    # Move the reviver behind the victim and face the revive trigger. Leave the
    # live zombie to land the downing blow through the stock damage callback.
    dx, dy = round(42 * math.cos(math.radians(yaw))), round(42 * math.sin(math.radians(yaw)))
    arrange(pair, reviver, f"teleport {x - dx} {y - dy} {z} {yaw} 20")
    arrange(pair, name, "health 1")
    pair.send(f"spawn_zombie_at {x + dx // 2} {y + dy // 2} {z}")
    down_cursor = pair.cursors()["host"]
    arrange(pair, name, "invuln 0")
    pair.send("freeze_ai 0")
    pair.wait_host(down_cursor, "BZ_EVENT", "PLAYER_DOWNED", timeout=20, player=name)
    pair.wait_host(down_cursor, "BZ_EVENT", "PERK_DOWN_RESET", player=name, cleared_perks=1, cleared_t2=1)
    if pair.players()[name]["revivetrigger"] != "1":
        raise ScenarioFailure(f"{name} has no stock Last Stand revive trigger")
    pair.send("freeze_ai 1")
    assert_slot(pair, name, present=False)
    if GIVEBACK_WEAPON in player_probe(pair, name, "weapons")["weapons"].split(","):
        raise ScenarioFailure(f"{name} retained the primary weapon during Last Stand")
    lost = capture.read_png(pair.capture(f"{label}_last_stand", role))
    pair.endpoints[other].press("f", hold)

    def gave_back():
        player = pair.players()[name]
        return (player["revivetrigger"] == "0" and player["downed"] == "0"
                and player["alive"] == "1"
                and set(player_probe(pair, name, "weapons")["weapons"].split(",")) == weapons)

    pair.poll(gave_back, 7, "revive trigger deletion and stock weapon giveback")
    pair.frames(f"{label}_revived")
    arrange(pair, reviver, f"teleport {x - 2 * dx} {y - 2 * dy} {z} {yaw} 0")
    arrange(pair, name, f"teleport {x} {y} {z} {yaw} 0")
    rebought = buy_perk(pair, role, name, f"{label}_rebuy", map_name)
    verify_icon_frames(pair, role, empty, original, lost, rebought)
    assert_row_and_hud_peak(pair, role, name)


def assert_row_and_hud_peak(pair, role, name):
    """#384: after the down and the re-buy, the row holds exactly the owned icon at slot 0, and this
    client's HUD census peak (counted on the host) stays two under WaW's 31-element cap."""
    row = player_probe(pair, name, "perk_row")
    icons = [(i.key, i.x, i.y) for i in oracles.parse_icon_list(row.get("icon_list", "-"))]
    if icons != [("bz_perk_staminup", 0, -70)]:
        raise ScenarioFailure(f"{name} row after the re-buy: {icons}")
    census = player_probe(pair, name, "hud_census")
    pair.bundles[role].meta.setdefault("hud_census", []).append(census)
    if not 0 < int(census.get("peak", "-1")) <= 29:
        raise ScenarioFailure(f"{name} HUD element peak over 29: {census}")


def run(pair):
    for map_name, short in ((FACTORY, "factory"), (ASYLUM, "asylum")):
        for role in ("host", "guest"):
            label = f"{short}_{role}"
            with pair.match((), variant=label):
                pair.setup_lobby("enhanced", map_name)
                boot = start_map(pair, map_name)
                wait_parity(pair, boot["host"])
                exercise_revive(pair, map_name, role, label)

    # A separate build from the same test branch must still send a real read-back.
    with pair.match((), variant="mismatched"):
        pair.setup_lobby("enhanced", FACTORY)
        boot = start_map(pair, FACTORY)
        wait_parity(pair, boot["host"], guest_matches=False)
        pair.frames("parity_mismatch")

    order = (NACHT, ASYLUM, FACTORY, "nazi_zombie_sumpf")
    with pair.match((
        ("gauntlet_test_cycle_order", ",".join(order)),
        ("gauntlet_test_target_round", "2"),
        ("gauntlet_test_autoclear", "1"),
        ("gauntlet_test_prep_duration", "25"),
    ), variant="carried_icon"):
        pair.setup_lobby("gauntlet", NACHT)
        boot = start_map(pair, NACHT)
        wait_parity(pair, boot["host"])
        role = "guest"
        name = pair.config["guest_name"]
        unperked = pair.config["host_name"]
        x, y, z, yaw = STATIONS[NACHT]
        arrange(pair, name, f"teleport {x} {y} {z} {yaw} 0")
        arrange(pair, name, "points 60000")
        time.sleep(0.45)
        empty = capture.read_png(pair.capture("carried_before_purchase", role))
        original = buy_perk(pair, role, name, "carried_purchase", NACHT)
        cursors = pair.cursors()
        pair.wait_host(cursors["host"], "GAUNTLET_EVENT", "STAGE_TRANSITION", timeout=120,
                       next_map=ASYLUM, mode="coop", player_count=2)
        pair.handoff(cursors, ASYLUM, "NEXT STAGE: C1 S2 - Verruckt (Starting R3)")
        pair.frames("carried_icon_lobby")
        boot = start_map(pair, ASYLUM)
        wait_parity(pair, boot["host"])
        pair.poll(lambda: player_probe(pair, name, "perks").get("slots") == SLOT, 10, "carried Tier 2 icon")
        assert_slot(pair, name, present=True)
        assert_slot(pair, unperked, present=False)
        carried = capture.read_png(pair.capture("carried_tier_2", role))
        verify_icon_frames(pair, role, empty, original, empty, carried)
