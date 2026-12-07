"""ADR-0010 co-op: Class abilities through a real Last Stand, a teammate revive, a bleed-out and the
co-op Stage Transition. Needs a LAN peer (``WAW_COOP_CONFIG``); without one it reports BLOCKED.

Enhanced, Der Riese: the guest (a joining client) buys each Class in turn, then the host buys Titan. Each
owner goes down from a real zombie claw, the teammate holds Use to revive, and ``probe class`` must show
the Class applied, not flagged downed, every loop beating, and (Titan) 2x health back at full.

Gauntlet, Nacht -> Verruckt: the guest Titan goes down and bleeds out (a short bleed-out time). The
Stage clears with the guest spectating, the lobby hands the party to Verruckt, and the guest arrives
with the Class restored and applied.

Not covered here, even with a peer: an Enhanced bleed-out followed by the round-end respawn, and a
drop and rejoin (the rejoin ledger). Both stay offline-only (tests/test_bz_class_persistence.py).
"""

from __future__ import annotations

import math
import time

from waw_harness import menu_rects
from waw_harness.coop import arrange, player_probe, start_map, wait_parity
from waw_harness.scenarios import Scenario, ScenarioFailure

FACTORY = "nazi_zombie_factory"
NACHT = "nazi_zombie_prototype"
ASYLUM = "nazi_zombie_asylum"
# (Class Altar stand, open floor) per map: x, y, z, yaw. Nacht's altar spot is _matrix.NACHT's.
SPOTS = {
    FACTORY: ((413, 455, 62, 180), (-40, -260, 1, 90)),
    NACHT: ((150, 322, 146, 28), (-141, 330, 1, 180)),
}
LOOPS = {
    "medic": ("medic_regen", "medic_revive"),
    "titan": ("titan_stationary", "titan_aggro"),
    "assassin": ("assassin_ghost", "assassin_backstab"),
    "broker": (),
}
SCENARIO = Scenario(
    id="coop_class_persistence",
    title="Co-op Class abilities through a real down, teammate revive, bleed-out and Stage Transition",
    map_name=FACTORY,
    tiers=("nightly",),
    requires_peer=True,
    timeout_s=2400,
)


def buy_class(pair, map_name, role, name, cls):
    endpoint = pair.endpoints[role]
    x, y, z, yaw = SPOTS[map_name][0]
    arrange(pair, name, f"teleport {x} {y} {z} {yaw} 0")
    since = pair.cursors()["host"]
    endpoint.press("f", 0.7)
    pair.wait_host(since, "BZ_EVENT", "STATION_OPEN", player=name, station="class")
    rects = menu_rects.load_menu_rects(pair.host.config.dist_test_dir / "menu_rects.json")
    bx, by, bw, bh = rects["menus"]["bz_station_class"]["items"][f"btn_class_{cls}"]["rect"]
    since = pair.cursors()["host"]
    endpoint.click(bx + bw / 2, by + bh / 2)
    bought = pair.wait_host(since, "BZ_EVENT", "STATION_PURCHASE", player=name, category="class", item=cls)
    if bought.fields.get("status") != "ok":
        raise ScenarioFailure(bought.raw)
    since = pair.cursors()["host"]
    endpoint.press("Escape")
    pair.wait_host(since, "BZ_EVENT", "STATION_CLOSE", player=name)


def assert_class(pair, name, cls, label, *, downed=False):
    state = player_probe(pair, name, "class")
    pair.bundles["host"].meta.setdefault("class_states", {})[label] = state
    problems = []
    if state.get("class") != cls:
        problems.append("class")
    if not downed:
        if state.get("applied") != cls:
            problems.append("applied")
        if state.get("downed_flag") != "0":
            problems.append("downed_flag")
        beats = dict(item.split(":") for item in state.get("beats", "-").split(",") if ":" in item)
        problems += [f"loop_{loop}" for loop in LOOPS[cls] if loop not in beats or int(beats[loop]) >= 1000]
        if cls == "titan" and (state.get("titan_mult_pct"), state.get("threatbias"), state.get("maxhealth")) != ("200", "500", "200"):
            problems.append("titan_state")
    if problems:
        raise ScenarioFailure(f"{label}: {problems} in {state}")
    return state


def down_by_claw(pair, map_name, name, others):
    x, y, z, yaw = SPOTS[map_name][1]
    pair.send("freeze_ai 1")
    for player in (name, *others):
        arrange(pair, player, "invuln 1")
    arrange(pair, name, f"teleport {x} {y} {z} {yaw} 0")
    dx, dy = round(42 * math.cos(math.radians(yaw))), round(42 * math.sin(math.radians(yaw)))
    for other in others:
        arrange(pair, other, f"teleport {x - dx} {y - dy} {z} {yaw} 20")
    arrange(pair, name, "health 1")
    pair.send(f"spawn_zombie_at {x + dx // 2} {y + dy // 2} {z}")
    since = pair.cursors()["host"]
    arrange(pair, name, "invuln 0")
    pair.send("freeze_ai 0")
    deadline = time.monotonic() + 40
    while time.monotonic() < deadline:
        if pair.players()[name]["revivetrigger"] == "1":
            break
        arrange(pair, name, "health 1")  # Titan's 2x pool is put back by the watchdog; keep it at 1
        time.sleep(0.5)
    pair.wait_host(since, "BZ_EVENT", "PLAYER_DOWNED", timeout=20, player=name)
    pair.send("freeze_ai 1")
    return since


def revive(pair, name, reviver_role):
    reviver = pair.config[f"{reviver_role}_name"]
    hold = float(player_probe(pair, reviver, "perks")["revive_time"]) + 0.7
    pair.endpoints[reviver_role].press("f", hold)
    pair.poll(lambda: pair.players()[name]["revivetrigger"] == "0" and pair.players()[name]["downed"] == "0",
              8, f"{name} revived")
    time.sleep(1.0)


def run(pair):
    host, guest = pair.config["host_name"], pair.config["guest_name"]
    with pair.match((), variant="enhanced_revive"):
        pair.setup_lobby("enhanced", FACTORY)
        boot = start_map(pair, FACTORY)
        wait_parity(pair, boot["host"])
        for name in (host, guest):
            arrange(pair, name, "invuln 1")
            arrange(pair, name, "points 60000")
        plan = [("guest", guest, cls) for cls in ("medic", "titan", "assassin", "broker")] + [("host", host, "titan")]
        for role, name, cls in plan:
            other_role = "host" if role == "guest" else "guest"
            other = pair.config[f"{other_role}_name"]
            buy_class(pair, FACTORY, role, name, cls)
            assert_class(pair, name, cls, f"{role}_{cls}_bought")
            down_by_claw(pair, FACTORY, name, (other,))
            assert_class(pair, name, cls, f"{role}_{cls}_downed", downed=True)
            revive(pair, name, other_role)
            assert_class(pair, name, cls, f"{role}_{cls}_revived")
            players = pair.players()
            if cls == "titan" and players[name]["health"] != "200":
                raise ScenarioFailure(f"revived Titan not at full 2x health: {players[name]}")
            pair.frames(f"{role}_{cls}_revived")

    order = (NACHT, ASYLUM, FACTORY, "nazi_zombie_sumpf")
    with pair.match((
        ("gauntlet_test_cycle_order", ",".join(order)),
        ("gauntlet_test_target_round", "2"),
        ("gauntlet_test_autoclear", "1"),
        ("gauntlet_test_prep_duration", "90"),
        ("player_lastStandBleedoutTime", "8"),
    ), variant="gauntlet_bleed_out"):
        pair.setup_lobby("gauntlet", NACHT)
        boot = start_map(pair, NACHT)
        wait_parity(pair, boot["host"])
        arrange(pair, guest, "points 60000")
        arrange(pair, host, "invuln 1")
        buy_class(pair, NACHT, "guest", guest, "titan")
        down_by_claw(pair, NACHT, guest, (host,))
        pair.poll(lambda: pair.players()[guest]["alive"] == "0" or pair.players()[guest]["revivetrigger"] == "0",
                  30, "guest bleed-out")
        cursors = pair.cursors()
        pair.wait_host(cursors["host"], "GAUNTLET_EVENT", "STAGE_TRANSITION", timeout=300,
                       next_map=ASYLUM, mode="coop", player_count=2)
        pair.handoff(cursors, ASYLUM, "NEXT STAGE: C1 S2/4 - Verruckt (Starting R3)")
        saved = pair.host.tail.events_since(boot["host"], "BZ_EVENT", "GAUNTLET_BZ_SAVED")
        if not any(e.fields.get("perm", "").startswith("titan|") for e in saved):
            raise ScenarioFailure(f"bled-out guest's Class not saved: {[e.raw for e in saved]}")
        boot = start_map(pair, ASYLUM)
        wait_parity(pair, boot["host"])
        pair.wait_host(boot["host"], "BZ_EVENT", "GAUNTLET_BZ_RESTORED", timeout=90, map=ASYLUM, **{"class": "titan"})
        pair.poll(lambda: player_probe(pair, guest, "class").get("applied") == "titan", 20, "guest Titan applied")
        assert_class(pair, guest, "titan", "guest_titan_after_bleed_out_and_transition")
        pair.frames("guest_titan_verruckt")
