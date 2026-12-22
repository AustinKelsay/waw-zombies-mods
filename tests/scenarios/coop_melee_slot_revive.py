"""#386: every Melee Slot weapon through a real teammate revive and a bleed-out and round-end respawn,
for the guest (the joining client) and the host. Needs a LAN peer (``WAW_COOP_CONFIG``); without one it
reports BLOCKED.

Der Riese, for each of the War Club and the Blade Boomerang (wall buys) and the Bowie (Der Riese's stock
wall), each bought with real F:

- Enhanced, ``teammate_revive``: a real zombie claw downs the owner, the teammate holds real F to revive.
  For the Boomerang the owner throws before the claw. Both paths require the blade in flight at
  ``PLAYER_DOWNED``, even if it has already returned by the time the next probe runs.
- Gauntlet, ``bleed_out_respawn``, one fresh Run per owner and weapon (Nacht then Der Riese, autoclear,
  an 8 s bleed-out): the same down in Stage 2's Prep Phase, no revive, a bleed-out to spectator, and the stock
  round-end respawn inside the same Stage. Autoclear kills every zombie in a round, so after the respawn
  the Bowie is read from the probe (``specialty_altmelee``) instead of a measured hit.

After each, ``probe melee_slot`` must show the weapon in the slot, its HUD lane text and the melee-input
lock (the Bowie: ``specialty_altmelee``), and the owner's real melee key must swing it
(``SPECIAL_WAR_CLUB_SMASH``), throw it (``SPECIAL_BOOMERANG_THROW`` and a catch) or land the Bowie's hit
on a 10,000-health target.

Solo equivalents that run on any rig: ``melee_slot_solo_save_*``; offline: ``tests/test_bz_melee_slot_lifecycle.py``.
"""

from __future__ import annotations

import math
import time

from waw_harness.coop import arrange, player_probe, start_map, wait_parity
from waw_harness.scenarios import Scenario, ScenarioFailure

NACHT = "nazi_zombie_prototype"
FACTORY = "nazi_zombie_factory"
SCENARIO = Scenario(
    id="coop_melee_slot_revive",
    title="#386: host and guest keep each Melee Slot weapon through a teammate revive and a bleed-out respawn",
    map_name=FACTORY,
    tiers=("nightly",),
    requires_peer=True,
    timeout_s=4800,
)

FLOOR = (-40, -260, 1, 90)  # Der Riese courtyard (coop_class_persistence)
TARGET_AT = (-40, -152, 1)  # 48u ahead of STAND, facing +y
STAND = (-40, -200, 1, 90)
STOCK_BOWIE_STAND = (226, -2330, 96)  # _assassin_melee.STOCK_BOWIE_STAND
TARGET_HP = 10000
BOWIE_MIN_HIT = 900  # Bowie 1,000; the knife 150 (ADR-0011)
# item -> (probe slot, HUD lane text as probed, melee locked)
ITEMS = {
    "war_club": ("war_club", "MELEE:_WAR_CLUB", "1"),
    "blade_boomerang": ("boomerang", "MELEE:_BOOMERANG", "1"),
    "bowie": ("bowie", "-", "0"),
}
GAUNTLET_DVARS = (
    ("gauntlet_test_cycle_order", f"{NACHT},{FACTORY},nazi_zombie_asylum,nazi_zombie_sumpf"),
    ("gauntlet_test_stage_span", "2"),
    ("gauntlet_test_directive", "none"),
    ("gauntlet_test_autoclear", "1"),
    ("gauntlet_test_prep_duration", "75"),
    ("player_lastStandBleedoutTime", "8"),
)


def melee_state(pair, name, item, label, *, wait_out=True):
    slot, hud, locked = ITEMS[item]
    state = player_probe(pair, name, "melee_slot")
    deadline = time.monotonic() + 8.0
    while wait_out and (state.get("out") == "1" or state.get("slot") != slot) and time.monotonic() < deadline:
        time.sleep(0.25)
        state = player_probe(pair, name, "melee_slot")
    pair.bundles["host"].meta.setdefault("melee_states", {})[label] = state
    want = {"slot": slot, "hud": hud, "locked": locked, "alive": "1", "downed": "0",
            "altmelee": "1" if item == "bowie" else "0"}
    wrong = {k: state.get(k) for k, v in want.items() if state.get(k) != v}
    if wrong:
        raise ScenarioFailure(f"{label}: {name} {wrong} (want {want}) in {state}")
    return state


def buy(pair, role, name, item, label):
    arrange(pair, name, "points 60000")
    since = pair.cursors()["host"]
    if item == "bowie":
        arrange(pair, name, "teleport {} {} {} 270 -10".format(*STOCK_BOWIE_STAND))
        time.sleep(0.6)
        pair.endpoints[role].press("f", 0.7)
        time.sleep(1.8)  # the stock Bowie flourish
    else:
        walls = player_probe(pair, name, "wallbuys")["list"]
        rec = next(r for r in walls.split(",") if r.startswith("wb_" + item + "/"))
        _, stand, wall, _ = rec.split("/")
        x, y, z = map(int, stand.split())
        wx, wy, _ = map(int, wall.split())
        yaw = round(math.degrees(math.atan2(wy - y, wx - x))) % 360
        arrange(pair, name, f"teleport {x} {y} {z} {yaw} 8")
        time.sleep(0.6)
        pair.endpoints[role].press("f", 0.7)
        bought = pair.wait_host(since, "BZ_EVENT", "WALLBUY_PURCHASE", player=name, item=item)
        if bought.fields.get("status") != "ok":
            raise ScenarioFailure(bought.raw)
    melee_state(pair, name, item, f"{label}_bought")


def down_by_claw(pair, role, name, other, item, label):
    """A real claw downs ``name``; a Boomerang owner keeps the blade out until it lands."""
    x, y, z, yaw = FLOOR
    pair.send("freeze_ai 1")
    for player in (name, other):
        arrange(pair, player, "invuln 1")
    # Face away from the zombie (it stands behind), so a throw never kills the clawing zombie.
    arrange(pair, name, f"teleport {x} {y} {z} {yaw} 0")
    arrange(pair, other, f"teleport {x - 42} {y} {z} 0 20")
    arrange(pair, name, "health 1")
    # Reusing the first live zombie can pick the previous melee target, which ignores players.
    pair.send(f"spawn_zombie_at {x} {y - 35} {z} new 10000")
    since = pair.cursors()["host"]
    index = pair.players()[name]["index"]
    if item == "blade_boomerang":
        pair.endpoints[role].press("v", 0.1)
        pair.wait_host(since, "BZ_EVENT", "SPECIAL_BOOMERANG_THROW", timeout=4, player=name)
    pair.send(f"p{index} invuln 0")
    pair.send("freeze_ai 0")

    def wait_for_claw():
        down = pair.host.tail.first_since(since, "BZ_EVENT", "PLAYER_DOWNED", player=name)
        if not down and item == "blade_boomerang":
            # A slow claw may take more than one flight.
            state = player_probe(pair, name, "melee_slot")
            if state.get("out") == "0" and state.get("downed") == "0":
                pair.endpoints[role].press("v", 0.1)
        return down

    down = pair.poll(wait_for_claw, 40, f"{name} downed by a claw")
    pair.send("freeze_ai 1")
    arrange(pair, other, "invuln 1")
    state = player_probe(pair, name, "melee_slot")
    out = down.fields.get("boomerang_out")
    pair.bundles["host"].meta.setdefault("down_states", {})[label] = dict(state, out_at_down=out)
    if item == "blade_boomerang" and out != "1":
        raise ScenarioFailure(f"{name}: claw missed the in-flight window: {down.raw}")
    if state.get("slot") != ITEMS[item][0] or state.get("downed") != "1" or state.get("locked") != "0":
        raise ScenarioFailure(f"{name}: expected {item} and released melee input in Last Stand: {state}")


def teammate_revive(pair, name, reviver_role):
    reviver = pair.config[f"{reviver_role}_name"]
    hold = float(player_probe(pair, reviver, "perks")["revive_time"]) + 0.7
    pair.endpoints[reviver_role].press("f", hold)
    pair.poll(lambda: back_in_play(pair.players()[name]), 8, f"{name} revived")
    time.sleep(1.0)


def back_in_play(player):
    return player["playing"] == "1" and player["alive"] == "1" and player["downed"] == "0"


def bleed_out_and_respawn(pair, name):
    # spawnSpectator can leave IsAlive true and removes the revive trigger.
    pair.poll(lambda: pair.players()[name]["spectator"] == "1", 30, f"{name} bled out")
    state = player_probe(pair, name, "melee_slot")
    if state.get("locked") != "0":
        raise ScenarioFailure(f"{name} still has melee input locked while spectating: {state}")
    pair.send("freeze_ai 0")
    # Autoclear ends the round; the stock round-end loop respawns the spectator.
    pair.poll(lambda: back_in_play(pair.players()[name]), 240, f"{name} respawned at the round end")
    pair.send("freeze_ai 1")
    arrange(pair, name, "invuln 1")
    time.sleep(1.5)


def target_health(pair):
    records = pair.send("probe ai").probe_records()
    raw = records[0].get("target0", "-") if records else "-"
    return 0 if raw == "-" else int(raw.split("/")[1])


def melee_works(pair, role, name, item, label, *, measure=True):
    """The owner's real melee key swings the War Club or throws the Boomerang; measured, a 10,000-health
    target takes the hit (for the Bowie, its 1,000 and not the knife's 150)."""
    x, y, z, yaw = STAND
    arrange(pair, name, f"teleport {x} {y} {z} {yaw} 0")
    before = TARGET_HP
    if measure:
        pair.send("freeze_ai 1")
        tx, ty, tz = TARGET_AT
        pair.send(f"spawn_zombie_at {tx} {ty} {tz} target0 {TARGET_HP}")
        time.sleep(1.5)
        before = target_health(pair)
        if before != TARGET_HP:
            raise ScenarioFailure(f"{label}: target not placed: {before}")
    else:
        time.sleep(1.0)
    since = pair.cursors()["host"]
    pair.endpoints[role].press("v", 0.1)
    if item == "war_club":
        pair.wait_host(since, "BZ_EVENT", "SPECIAL_WAR_CLUB_SMASH", timeout=4, player=name)
    elif item == "blade_boomerang":
        pair.wait_host(since, "BZ_EVENT", "SPECIAL_BOOMERANG_THROW", timeout=4, player=name)
        back = pair.wait_host(since, "BZ_EVENT", "SPECIAL_BOOMERANG_RETURN", timeout=6, player=name)
        if back.fields.get("caught") != "1":
            raise ScenarioFailure(f"{label}: {back.raw}")
    time.sleep(1.2)
    pair.frames(f"{label}_melee")
    if measure:
        damage = before - target_health(pair)
        pair.bundles["host"].meta.setdefault("melee_damage", {})[label] = damage
        if damage < (BOWIE_MIN_HIT if item == "bowie" else 1):
            raise ScenarioFailure(f"{label}: melee hit for {damage}")


def exercise(pair, role, item, *, bleed_out):
    other_role = "guest" if role == "host" else "host"
    name, other = (pair.config[f"{who}_name"] for who in (role, other_role))
    label = f"{role}_{item}_{'respawned' if bleed_out else 'revived'}"
    buy(pair, role, name, item, label)
    down_by_claw(pair, role, name, other, item, label)
    if bleed_out:
        bleed_out_and_respawn(pair, name)
    else:
        teammate_revive(pair, name, other_role)
    melee_state(pair, name, item, label)
    pair.frames(label)
    melee_works(pair, role, name, item, label, measure=not bleed_out)


def start_bleed_out_stage(pair, *, stage_span=2):
    # Round 1 skips prep even with an override. Use at least two rounds so
    # autoclear starts only after bleed-out and the first round end stays on Der Riese.
    pair.setup_lobby("gauntlet", NACHT)
    first = start_map(pair, NACHT)
    wait_parity(pair, first["host"])
    pair.wait_host(first["host"], "GAUNTLET_EVENT", "STAGE_TRANSITION", timeout=240,
                   next_map=FACTORY, mode="coop", player_count=2)
    pair.handoff(first, FACTORY, f"NEXT STAGE: C1 S2 - Der Riese (Starting R{stage_span + 1})")
    boot = start_map(pair, FACTORY)
    wait_parity(pair, boot["host"])
    pair.wait_host(boot["host"], "GAUNTLET_EVENT", "PREP_PHASE_START", stage=2, map=FACTORY)
    return boot


def run(pair):
    with pair.match((), variant="enhanced_teammate_revive"):
        pair.setup_lobby("enhanced", FACTORY)
        boot = start_map(pair, FACTORY)
        wait_parity(pair, boot["host"])
        for role in ("guest", "host"):
            for item in ITEMS:
                exercise(pair, role, item, bleed_out=False)

    # One fresh Run each: the round-end respawn comes once per round, and autoclear ends the Stage.
    for role in ("guest", "host"):
        for item in ITEMS:
            with pair.match(GAUNTLET_DVARS, variant=f"gauntlet_bleed_out_{role}_{item}"):
                boot = start_bleed_out_stage(pair)
                exercise(pair, role, item, bleed_out=True)
                errors = pair.host.tail.fatal_errors(boot["host"])
                if errors:
                    raise ScenarioFailure("; ".join(errors[:3]))
