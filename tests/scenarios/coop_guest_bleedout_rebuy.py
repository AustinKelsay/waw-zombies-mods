"""Both players buy Juggernog. The guest bleeds out, watches the host, respawns and buys again."""
import time

from coop_class_persistence import down_by_claw
from coop_down_revive_rebuy import FACTORY, MENU, STATIONS
from coop_melee_slot_revive import GAUNTLET_DVARS, back_in_play, start_bleed_out_stage
from waw_harness import menu_rects
from waw_harness.coop import arrange, player_probe
from waw_harness.scenarios import Scenario, ScenarioFailure

SCENARIO = Scenario(id="coop_guest_bleedout_rebuy", map_name=FACTORY, requires_peer=True,
                    title="Gauntlet guest can rebuy Juggernog after spectating the host", timeout_s=900)
SPAN = 4  # Leave time for purchases after the round-end respawn before the next lobby.
DVARS = dict(GAUNTLET_DVARS, gauntlet_test_stage_span=str(SPAN), gauntlet_test_prep_duration="100")


def check_tiers(state, expected):
    actual = tuple("juggernog" in state[k].split(",") for k in ("t1", "t2"))
    if actual != expected:
        raise ScenarioFailure(f"Expected Juggernog {expected}, saw {actual} in {state}")


def buy(pair, role, label, *, upgrade=False):
    endpoint = pair.endpoints[role]
    name = pair.config[role + "_name"]
    x, y, z, yaw = STATIONS[FACTORY]
    arrange(pair, name, f"teleport {x} {y} {z} {yaw} 0")
    time.sleep(.5)
    since = pair.cursors()["host"]
    endpoint.press("f", .7)
    opened = pair.wait_host(since, "BZ_EVENT", "STATION_OPEN", player=name, station="perks")
    time.sleep(.5)
    pair.capture(label + "_menu", role)
    cost, category, button = ((5000, "perk_t2", "btn_t2_juggernog") if upgrade
                              else (2500, "perk", "btn_perk_juggernog"))
    rects = menu_rects.load_menu_rects(pair.host.config.dist_test_dir / "menu_rects.json")
    x, y, w, h = rects["menus"][MENU]["items"][button]["rect"]
    since = pair.cursors()["host"]
    endpoint.click(x + w / 2, y + h / 2)
    sale = pair.wait_host(since, "BZ_EVENT", "STATION_PURCHASE", player=name, category=category, item="juggernog")
    expected = dict(status="ok", source="ui", cost=str(cost), score=str(int(opened.fields["score"]) - cost))
    if any(sale.fields.get(k) != v for k, v in expected.items()):
        raise ScenarioFailure(f"Expected {expected}, got {sale.raw}")
    drink = pair.wait_host(since, "GAUNTLET_EVENT", "PERK_DRINK", player=name, category=category, perk="juggernog")
    if drink.fields["result"] != "applied":
        raise ScenarioFailure(drink.raw)
    check_tiers(player_probe(pair, name, "perks"), (True, upgrade))
    pair.capture(label + "_received", role)


def run(pair):
    with pair.match(tuple(DVARS.items()), variant="guest_juggernog"):
        boot = start_bleed_out_stage(pair, stage_span=SPAN)
        host, guest = pair.config["host_name"], pair.config["guest_name"]
        for name in (host, guest):
            arrange(pair, name, "points 20000")
            arrange(pair, name, "invuln 1")
        buy(pair, "host", "host_base")
        arrange(pair, host, "teleport -40 -260 1 90 0")
        buy(pair, "guest", "guest_base")
        since = down_by_claw(pair, FACTORY, guest, [host])
        pair.wait_host(since, "BZ_EVENT", "PERK_DOWN_RESET", player=guest, cleared_perks=1)
        pair.poll(lambda: pair.players()[guest]["spectator"] == "1", 30, "guest spectating")
        time.sleep(1)  # Allow multiple stock-perk synchronization ticks while spectating.
        pair.frames("spectator")
        check_tiers(player_probe(pair, guest, "perks"), (False, False))
        pair.send("freeze_ai 0")
        pair.poll(lambda: back_in_play(pair.players()[guest]), 240, "guest round-end respawn")
        arrange(pair, guest, "invuln 1")
        time.sleep(1)
        check_tiers(player_probe(pair, guest, "perks"), (False, False))
        # Restore spending power independently of stock respawn awards.
        arrange(pair, guest, "points 10000")
        buy(pair, "guest", "rebuy_base")
        buy(pair, "guest", "rebuy_upgrade", upgrade=True)
        check_tiers(player_probe(pair, host, "perks"), (True, False))
        pair.frames("guest_upgrade_host_base")
        errors = pair.host.tail.fatal_errors(boot["host"])
        if errors:
            raise ScenarioFailure("; ".join(errors[:3]))
