"""#237: a real Last Stand/save/restore while host AND guest hold a borrowed item.

A lethal native zombie claw, never a test command calling PlayerLastStand, downs
the victim. Require the handoff's original current=item witness before accepting
a revive. Retry timing when the claw misses the short viewmodel loan window.
Requires a licensed System Link peer (BLOCKED otherwise).
"""

from __future__ import annotations

import math
import time

from waw_harness.coop import arrange, player_probe, start_map, wait_parity
from waw_harness.scenarios import Scenario, ScenarioFailure

FACTORY = "nazi_zombie_factory"
SCENARIO = Scenario(
    id="coop_borrowed_weapon_revive",
    title="#237: stock Last Stand weapon giveback during War Club or Boomerang (host and guest)",
    map_name=FACTORY,
    tiers=("nightly",),
    requires_peer=True,
    timeout_s=1800,
)

ITEMS = (("war_club", "bz_war_club", "war_club"),
         ("blade_boomerang", "bz_blade_boomerang", "boomerang"))
FLOOR = (-40, -260, 1)
GUN = "zombie_thompson"


def inventory(pair, name):
    return player_probe(pair, name, "weapons")


def buy_melee(pair, role, name, item, slot):
    walls = player_probe(pair, name, "wallbuys")["list"]
    rec = next(r for r in walls.split(",") if r.startswith("wb_" + item + "/"))
    _, stand, wall, _ = rec.split("/")
    x, y, z = map(int, stand.split())
    wx, wy, _ = map(int, wall.split())
    yaw = round(math.degrees(math.atan2(wy - y, wx - x))) % 360
    arrange(pair, name, f"teleport {x} {y} {z} {yaw} 8")
    since = pair.cursors()["host"]
    pair.endpoints[role].press("f", 0.7)
    purchase = pair.wait_host(since, "BZ_EVENT", "WALLBUY_PURCHASE", player=name, item=item)
    if purchase.fields.get("status") != "ok" or inventory(pair, name)["melee"] != slot:
        raise ScenarioFailure(f"Could not buy {item} for {name}: {purchase.raw}")


def exercise(pair, role, item, model, slot):
    other = "guest" if role == "host" else "host"
    name, reviver = (pair.config[f"{who}_name"] for who in (role, other))
    pair.send("freeze_ai 1")
    for p in (name, reviver):
        arrange(pair, p, "invuln 1")
    arrange(pair, name, "points 60000")
    buy_melee(pair, role, name, item, slot)
    arrange(pair, name, f"give_weapon {GUN}")
    pair.poll(lambda: inventory(pair, name).get("current") == GUN, 8, "primary in hand")
    expected = set(inventory(pair, name)["weapons"].split(","))
    other_before = set(inventory(pair, reviver)["weapons"].split(","))
    x, y, z = FLOOR

    for attempt in range(6):
        arrange(pair, name, f"teleport {x} {y} {z} 90 0")
        # Reviver within reach to the side; zombie behind the victim so the swing
        # won't kill it. Do not rely on the handoff itself to cause the down.
        arrange(pair, reviver, f"teleport {x - 42} {y} {z} 0 20")
        pair.send(f"spawn_zombie_at {x} {y - 35} {z} victim_claw 10000")
        arrange(pair, name, "health 1")
        cursor = pair.cursors()["host"]
        arrange(pair, name, "invuln 0")
        pair.send("freeze_ai 0")
        # Claw timing varies: keep trying genuine V presses until stock downs the player.
        deadline = time.monotonic() + 18
        down = None
        while time.monotonic() < deadline:
            pair.endpoints[role].press("v", 0.1)
            pair.host.poll()
            down = pair.host.tail.first_since(cursor, "BZ_EVENT", "PLAYER_DOWNED", player=name)
            if down:
                break
            time.sleep(0.75)
        if down is None:
            raise ScenarioFailure(f"No native zombie down for {name}")
        pair.send("freeze_ai 1")
        arrange(pair, name, "invuln 1")
        if pair.players()[name]["revivetrigger"] != "1":
            raise ScenarioFailure("No real stock revive trigger")
        handoff = pair.host.tail.first_since(cursor, "BZ_EVENT", "SPECIAL_BORROWED_HANDOFF",
                                             player=name, item=model, current=model)
        # Native teammate revive. Both parties' inventories must remain isolated.
        hold = float(player_probe(pair, reviver, "perks")["revive_time"]) + 0.7
        pair.frames(f"{role}_{item}_down_{attempt}")
        pair.endpoints[other].press("f", hold)
        pair.poll(lambda: pair.players()[name]["revivetrigger"] == "0", 8, "stock revive")
        pair.poll(lambda: inventory(pair, name)["current"] == GUN, 8, "restored active primary")
        time.sleep(0.6)
        after = inventory(pair, name)
        if set(after["weapons"].split(",")) != expected or after["current"] != GUN:
            raise ScenarioFailure(f"Revive restored wrong inventory: before={expected}, after={after}")
        if set(inventory(pair, reviver)["weapons"].split(",")) != other_before:
            raise ScenarioFailure(f"Revive changed teammate inventory for {reviver}")
        pair.frames(f"{role}_{item}_revived_{attempt}")
        if handoff:
            if handoff.fields["primary"] != GUN:
                raise ScenarioFailure(handoff.raw)
            pair.bundles["host"].meta.setdefault("borrowed_revives", []).append(handoff.raw)
            return
        time.sleep(2.0)
    raise ScenarioFailure(f"{name}: no down inside {model}'s current-weapon window in six attempts")


def run(pair):
    for role in ("host", "guest"):
        for item, model, slot in ITEMS:
            with pair.match((), variant=f"{role}_{item}"):
                pair.setup_lobby("enhanced", FACTORY)
                boot = start_map(pair, FACTORY)
                wait_parity(pair, boot["host"])
                exercise(pair, role, item, model, slot)
