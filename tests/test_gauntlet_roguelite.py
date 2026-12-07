"""Offline contracts for Gauntlet Roguelite (Zombie Gauntlet ADR-0004).

Runs the real ``mod/maps/_gauntlet_roguelite.gsc`` (catalog pool, roll, spot picking, placement,
Perk Machine purchases, stock-machine Perk Tier 2, cleanup) plus the Perk Station gate in
``_bz_stations.gsc`` through the offline WaW GSC simulator.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
import re
import struct
import sys
import tempfile
import unittest
from itertools import product

REPO_ROOT = Path(__file__).resolve().parent.parent
MOD_ROOT = REPO_ROOT / "mod"
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from tests.gsc_runtime import FakeDvarStore, GscArray, UNDEFINED, parse_source  # noqa: E402
from tests.test_bz_hooks_and_build import BZ_HOOKS_MOD, FakeEntity  # noqa: E402
from tests.waw_sim.domains.stations import StationHudRuntime  # noqa: E402
from tests.test_bz_companions_enhanced import GATES, LEAKS, MenuSession  # noqa: E402

RL_MOD = "maps\\_gauntlet_roguelite"
RULES_MOD = "maps\\_bz_rules"
STATIONS_MOD = "maps\\_bz_stations"
RL_PATH = MOD_ROOT / "maps" / "_gauntlet_roguelite.gsc"
STOCK_ENTITIES_FIXTURE = REPO_ROOT / "tests" / "fixtures" / "stock_map_entities.json"
STOCK_MAPS = ("nazi_zombie_prototype", "nazi_zombie_asylum", "nazi_zombie_sumpf", "nazi_zombie_factory")
MOD_STANDARD = ["staminup", "mule_kick", "ap", "lucky", "lightweight"]
APEX = ["double_ammo", "lightweight_heavy", "second_chance", "blast_shield", "grenadier"]
POOL = MOD_STANDARD + APEX


def _events(gsc, kind: str) -> list[dict[str, str]]:
    out = []
    prefix = f"GAUNTLET_EVENT|{kind}|"
    for line in gsc.emitted_events:
        if line.startswith(prefix):
            out.append(dict(pair.split("=", 1) for pair in line[len(prefix):].split(";") if "=" in pair))
    return out


class RogueliteCase(unittest.TestCase):
    def setUp(self) -> None:
        self.dvars = FakeDvarStore()
        self.gsc = StationHudRuntime(MOD_ROOT, self.dvars)
        self.player = FakeEntity("HostPlayer", ent_num=0)
        self.gsc.players.append(self.player)

    def roguelite_on(self, map_name: str = "nazi_zombie_factory") -> None:
        self.dvars.set("gauntlet_enabled", "1")
        self.dvars.set("gauntlet_roguelite", "1")
        self.gsc.level.set_field("script", map_name)

    def boot(self) -> None:
        """Pre-zombiemode hook order: Gauntlet pre-init registers Roguelite, then bz_pre_init and bz_init."""
        self.gsc.call(RL_MOD, "roguelite_pre_init")
        self.gsc.call(BZ_HOOKS_MOD, "bz_pre_init")
        self.gsc.call(BZ_HOOKS_MOD, "bz_init")


class TestCatalogPool(RogueliteCase):
    def test_pool_is_every_mod_added_standard_perk_then_every_apex_perk(self) -> None:
        self.assertEqual(self.gsc.call(RULES_MOD, "bz_get_roguelite_perk_pool").to_list(), POOL)
        for stock in ("juggernog", "speed_cola", "double_tap", "quick_revive", "JUGGERNOG"):
            self.assertTrue(self.gsc.call(RULES_MOD, "bz_is_stock_perk", stock))
        for perk in MOD_STANDARD:
            self.assertFalse(self.gsc.call(RULES_MOD, "bz_is_stock_perk", perk))

    def test_a_new_catalog_perk_joins_the_pool_with_one_catalog_entry(self) -> None:
        source = (MOD_ROOT / "maps" / "_bz_rules.gsc").read_text(encoding="latin1")
        patched = source.replace('\tids[8] = "lightweight";\n', '\tids[8] = "lightweight";\n\tids[9] = "brawler";\n', 1)
        self.assertNotEqual(source, patched)
        self.gsc.load_source_module(RULES_MOD, patched)
        pool = self.gsc.call(RULES_MOD, "bz_get_roguelite_perk_pool").to_list()
        self.assertEqual(pool, MOD_STANDARD + ["brawler"] + APEX)
        # A perk without its own reskin still gets a machine (generic model).
        self.assertEqual(self.gsc.call(RL_MOD, "roguelite_machine_model", "brawler"), "bz_vending_generic")
        self.assertEqual(self.gsc.call(RL_MOD, "roguelite_machine_model", "lucky"), "bz_vending_lucky")

    def test_every_pool_perk_has_its_own_machine_model(self) -> None:
        models = self.gsc.call(RL_MOD, "roguelite_model_perk_ids").to_list()
        self.assertEqual(sorted(models), sorted(POOL))


class TestRoll(RogueliteCase):
    def roll(self, previous: list[str], count: int = 3, max_apex: int = 1) -> list[str]:
        return self.gsc.call(
            RL_MOD, "roguelite_roll_perks", GscArray(POOL), GscArray(APEX), GscArray(previous), count, max_apex
        ).to_list()

    def test_three_distinct_perks_with_at_most_one_apex_perk(self) -> None:
        seen = set()
        for _ in range(200):
            roll = self.roll([])
            self.assertEqual(len(roll), 3)
            self.assertEqual(len(set(roll)), 3)
            self.assertLessEqual(sum(1 for p in roll if p in APEX), 1, roll)
            self.assertTrue(set(roll) <= set(POOL))
            seen.update(roll)
        # Every perk can roll.
        self.assertEqual(seen, set(POOL))

    def test_previous_stage_perks_do_not_roll_again(self) -> None:
        for previous in (["staminup", "mule_kick", "ap"], ["lucky", "lightweight", "grenadier"], ["ap", "lucky", "double_ammo"]):
            for _ in range(60):
                roll = self.roll(previous)
                self.assertEqual(len(roll), 3)
                self.assertFalse(set(roll) & set(previous), (previous, roll))
                self.assertLessEqual(sum(1 for p in roll if p in APEX), 1)

    def test_small_pool_relaxes_the_repeat_rule_then_the_apex_cap(self) -> None:
        pool = GscArray(["lucky", "grenadier", "blast_shield"])
        roll = self.gsc.call(
            RL_MOD, "roguelite_roll_perks", pool, GscArray(APEX), GscArray(["lucky"]), 3, 1
        ).to_list()
        self.assertEqual(sorted(roll), ["blast_shield", "grenadier", "lucky"])

    def test_previous_roll_ledger_round_trips(self) -> None:
        parsed = self.gsc.call(RL_MOD, "roguelite_parse_last_perks", "map=nazi_zombie_asylum;perks=lucky,ap,grenadier")
        self.assertEqual(parsed.to_list(), ["lucky", "ap", "grenadier"])
        self.assertEqual(self.gsc.call(RL_MOD, "roguelite_parse_last_perks", "").to_list(), [])


class TestSpots(RogueliteCase):
    def test_every_map_has_more_spots_than_machines_across_at_least_three_zones(self) -> None:
        for map_name in STOCK_MAPS:
            spots = self.gsc.call(RL_MOD, "roguelite_get_map_spots", map_name).to_list()
            ids = [s.get_field("id") for s in spots]
            zones = {s.get_field("zone") for s in spots}
            with self.subTest(map=map_name):
                self.assertGreaterEqual(len(spots), 4, ids)
                self.assertGreaterEqual(len(zones), 3)
                self.assertEqual(len(ids), len(set(ids)))
                for spot in spots:
                    self.assertTrue(spot.get_field("id").isascii())
                    self.assertIn(int(spot.get_field("yaw")) % 45, (0,))

    def test_picked_spots_land_in_distinct_zones(self) -> None:
        for map_name in STOCK_MAPS:
            spots = self.gsc.call(RL_MOD, "roguelite_get_map_spots", map_name)
            for _ in range(40):
                picked = self.gsc.call(RL_MOD, "roguelite_pick_spots", spots, 3).to_list()
                zones = [s.get_field("zone") for s in picked]
                self.assertEqual(len(picked), 3)
                self.assertEqual(len(set(zones)), 3, (map_name, zones))

    def test_spots_clear_stock_entities_stations_and_each_other(self) -> None:
        entities = json.loads(STOCK_ENTITIES_FIXTURE.read_text(encoding="utf-8"))
        for map_name in STOCK_MAPS:
            spots = self.gsc.call(RL_MOD, "roguelite_get_map_spots", map_name).to_list()
            stations = [
                s for s in self.gsc.call(STATIONS_MOD, "bz_stations_get_map_specs", map_name).to_list()
                if s.get_field("id") != "perks"  # The Perk Station never spawns in Roguelite.
            ]
            for spot in spots:
                sx, sy, sz = (float(v) for v in spot.get_field("origin").to_list())
                sid = spot.get_field("id")
                for e in entities[map_name]:
                    ex, ey, ez = e["origin"]
                    if abs(ez - sz) > 110:
                        continue
                    dist = math.hypot(ex - sx, ey - sy)
                    floor_min = 55.0 if e["targetname"] == "initial_spawn_points" else 80.0
                    with self.subTest(map=map_name, spot=sid, entity=e["targetname"]):
                        self.assertGreaterEqual(dist, floor_min, f"{sid} {dist:.0f}u from {e['targetname']} {e['origin']}")
                for st in stations:
                    ox, oy, oz = (float(v) for v in st.get_field("origin").to_list())
                    if abs(oz - sz) > 110:
                        continue
                    with self.subTest(map=map_name, spot=sid, station=st.get_field("id")):
                        self.assertGreaterEqual(math.hypot(ox - sx, oy - sy), 128.0)
                for other in spots:
                    if other is spot:
                        continue
                    ox, oy, oz = (float(v) for v in other.get_field("origin").to_list())
                    if abs(oz - sz) > 110:
                        continue
                    with self.subTest(map=map_name, spot=sid, other=other.get_field("id")):
                        self.assertGreaterEqual(math.hypot(ox - sx, oy - sy), 300.0)

    def test_machine_backs_onto_the_wall_behind_it(self) -> None:
        # Wall 40 units behind a spot facing +X (yaw 0): the back panel ends 1 unit off it.
        def trace(start, end):
            if abs(float(end[2]) - float(start[2])) > 1.0:
                return {"fraction": 0.5, "position": GscArray([start[0], start[1], 10])}
            return {"fraction": 40.0 / 96.0, "position": GscArray([float(start[0]) - 40, start[1], start[2]])}

        self.gsc.bullet_trace_fn = trace
        spot = self.gsc.call(RL_MOD, "make_spot", "t", "z", GscArray([100, 200, 30]), 0)
        place = self.gsc.call(RL_MOD, "roguelite_place_on_spot", spot)
        origin = place.get_field("origin").to_list()
        self.assertAlmostEqual(float(origin[0]), 100 - 40 + 14, places=3)
        self.assertEqual(float(origin[1]), 200)
        self.assertEqual(float(origin[2]), 10)
        self.assertEqual(place.get_field("wall"), 40)

    def test_spot_without_floor_is_rejected(self) -> None:
        self.gsc.bullet_trace_fn = lambda start, end: {"fraction": 1.0, "position": end}
        spot = self.gsc.call(RL_MOD, "make_spot", "t", "z", GscArray([0, 0, 0]), 90)
        self.assertIs(self.gsc.call(RL_MOD, "roguelite_place_on_spot", spot), UNDEFINED)


class TestModeGates(RogueliteCase):
    def test_classic_enhanced_and_plain_gauntlet_register_nothing(self) -> None:
        for gauntlet, roguelite in (("0", "0"), ("0", "1"), ("1", "0")):
            gsc = StationHudRuntime(MOD_ROOT, FakeDvarStore())
            gsc.dvars.set("gauntlet_enabled", gauntlet)
            gsc.dvars.set("gauntlet_roguelite", roguelite)
            gsc.call(RL_MOD, "roguelite_pre_init")
            with self.subTest(gauntlet=gauntlet, roguelite=roguelite):
                self.assertFalse(gsc.call(RL_MOD, "roguelite_enabled"))
                self.assertIs(gsc.level.get_field("gauntlet_rl_registered"), UNDEFINED)

    def test_perk_station_is_closed_only_in_roguelite(self) -> None:
        self.dvars.set("gauntlet_enabled", "1")
        self.assertTrue(self.gsc.call(STATIONS_MOD, "bz_stations_is_station_enabled", "perks"))
        self.dvars.set("gauntlet_roguelite", "1")
        self.assertFalse(self.gsc.call(STATIONS_MOD, "bz_stations_is_station_enabled", "perks"))
        for sid in ("class", "arsenal", "pap"):
            self.assertTrue(self.gsc.call(STATIONS_MOD, "bz_stations_is_station_enabled", sid), sid)
        # A stale Roguelite flag never touches Enhanced Mode's Perk Station.
        self.dvars.set("gauntlet_enabled", "0")
        self.dvars.set("bz_enabled", "1")
        self.dvars.set("bz_perks_enabled", "1")
        self.assertTrue(self.gsc.call(STATIONS_MOD, "bz_stations_is_station_enabled", "perks"))

    def test_badge_names_the_active_mode(self) -> None:
        hud = "maps\\_gauntlet_hud"
        self.assertEqual(self.gsc.call(hud, "format_gauntlet_badge_text", 1, 2, 9), "GAUNTLET - C1 S2/4")
        self.assertEqual(self.gsc.call(hud, "format_gauntlet_badge_text", 2, 3, 9, "ROGUELITE"), "ROGUELITE - C2 S3/4")
        self.assertEqual(self.gsc.call(hud, "gauntlet_badge_mode_label"), "GAUNTLET")
        self.dvars.set("gauntlet_roguelite", "1")
        self.assertEqual(self.gsc.call(hud, "gauntlet_badge_mode_label"), "ROGUELITE")


class TestMachinesInMatch(RogueliteCase):
    def test_roguelite_boot_spawns_three_machines_logs_the_roll_and_no_perk_station(self) -> None:
        self.roguelite_on("nazi_zombie_factory")
        self.boot()
        rolled = _events(self.gsc, "ROGUELITE_PERKS")
        self.assertEqual(len(rolled), 1)
        perks = rolled[0]["perks"].split(",")
        self.assertEqual(len(perks), 3)
        self.assertEqual(rolled[0]["map"], "nazi_zombie_factory")
        self.assertEqual(rolled[0]["pool"], "10")
        machines = _events(self.gsc, "ROGUELITE_MACHINE")
        self.assertEqual([m["perk"] for m in machines], perks)
        self.assertEqual([m["spot"] for m in machines], rolled[0]["spots"].split(","))
        self.assertEqual(len({m["zone"] for m in machines}), 3)
        for m in machines:
            self.assertEqual(m["model"], f"bz_vending_{m['perk']}")
        models = [e for e in self.gsc.spawned_entities if e.get_field("model") not in (UNDEFINED, None) and str(e.get_field("model")).startswith("bz_vending_")]
        self.assertEqual(len(models), 3)
        self.assertTrue(all(e.not_solid for e in models))
        # Only the rolled machines are precached.
        precached = [m for m in self.gsc.precached_models if m.startswith("bz_vending_")] if hasattr(self.gsc, "precached_models") else None
        if precached is not None:
            self.assertEqual(sorted(precached), sorted(f"bz_vending_{p}" for p in perks))
        stations = [line for line in self.gsc.emitted_events if "STATION_SPAWN" in line]
        self.assertTrue(stations)
        self.assertFalse([line for line in stations if "station=perks" in line])
        hud_texts = [h.text for h in self.gsc.live_hud_elems]
        self.assertIn("PERK MACHINES", hud_texts)
        names = [self.gsc.call(RL_MOD, "roguelite_display_name", p) for p in perks]
        self.assertTrue(all(n in hud_texts for n in names), (names, hud_texts))

    def test_plain_gauntlet_keeps_the_perk_station_and_spawns_no_machine(self) -> None:
        self.dvars.set("gauntlet_enabled", "1")
        self.gsc.level.set_field("script", "nazi_zombie_factory")
        self.boot()
        self.assertEqual(_events(self.gsc, "ROGUELITE_PERKS"), [])
        self.assertTrue([line for line in self.gsc.emitted_events if "STATION_SPAWN" in line and "station=perks" in line])

    def test_forced_roll_and_spots_through_the_test_seam(self) -> None:
        self.roguelite_on("nazi_zombie_prototype")
        self.dvars.set("gauntlet_test_roguelite_perks", "lucky,grenadier,ap")
        self.dvars.set("gauntlet_test_roguelite_spots", "n_help_east,n_spawn_west,n_upstairs_north")
        self.boot()
        rolled = _events(self.gsc, "ROGUELITE_PERKS")[0]
        self.assertEqual(rolled["perks"], "lucky,grenadier,ap")
        self.assertEqual(rolled["spots"], "n_help_east,n_spawn_west,n_upstairs_north")

    def test_survey_knob_spawns_every_given_spot_including_new_coordinates(self) -> None:
        self.roguelite_on("nazi_zombie_prototype")
        self.dvars.set("gauntlet_test_roguelite_spots", "n_help_east,c1:-100:860:234:270,c2:5:-6:7:90")
        self.boot()
        machines = _events(self.gsc, "ROGUELITE_MACHINE")
        self.assertEqual([m["spot"] for m in machines], ["n_help_east", "c1", "c2"])
        self.assertEqual((machines[1]["zone"], machines[1]["x"], machines[1]["y"]), ("c1", "-100", "860"))

    def _machine(self, perk: str):
        for m in self.gsc.level.get_field("gauntlet_rl_machines").to_list():
            if m.get_field("perk_id") == perk:
                return m
        raise AssertionError(perk)

    def _buy(self, perk: str) -> bool:
        machine = self._machine(perk)
        target = self.gsc.call(RL_MOD, "roguelite_target_for_machine", machine)
        category = self.gsc.call(RL_MOD, "roguelite_next_purchase", self.player, perk, machine.get_field("is_apex"))
        if category == "":
            return False
        return self.gsc.call(RL_MOD, "roguelite_try_buy", self.player, target, category)

    def test_machine_sells_tier_one_then_tier_two_at_catalog_prices(self) -> None:
        self.roguelite_on("nazi_zombie_factory")
        self.dvars.set("gauntlet_test_roguelite_perks", "lucky,grenadier,ap")
        self.boot()
        self.player.set_field("score", 10000)
        self.assertTrue(self._buy("lucky"))
        self.assertEqual(self.player.get_field("score"), 7500)
        self.assertTrue(self.player.get_field("bz_perks").get_item("lucky"))
        self.assertTrue(self._buy("lucky"))
        self.assertEqual(self.player.get_field("score"), 2500)
        self.assertTrue(self.player.get_field("bz_perks_t2").get_item("lucky"))
        self.assertFalse(self._buy("lucky"))  # Lucky II owned: nothing left to buy.
        buys = _events(self.gsc, "ROGUELITE_BUY")
        self.assertEqual([(b["category"], b["status"], b["cost"]) for b in buys], [("perk", "ok", "2500"), ("perk_t2", "ok", "5000")])
        self.assertIn("PERK_APPLIED", "\n".join(self.gsc.emitted_events))

    def test_apex_machine_has_one_tier_and_refuses_without_points(self) -> None:
        self.roguelite_on("nazi_zombie_factory")
        self.dvars.set("gauntlet_test_roguelite_perks", "lucky,grenadier,ap")
        self.boot()
        self.player.set_field("score", 9999)
        self.assertFalse(self._buy("grenadier"))
        self.assertEqual(self.player.get_field("score"), 9999)
        self.player.set_field("score", 10000)
        self.assertTrue(self._buy("grenadier"))
        self.assertEqual(self.player.get_field("score"), 0)
        self.assertEqual(self.gsc.call(RL_MOD, "roguelite_next_purchase", self.player, "grenadier", True), "")
        statuses = [b["status"] for b in _events(self.gsc, "ROGUELITE_BUY")]
        self.assertEqual(statuses, ["insufficient_points", "ok"])

    def test_stock_machine_turns_into_tier_two_once_its_perk_is_owned(self) -> None:
        self.roguelite_on("nazi_zombie_factory")
        self.boot()
        self.player.give_perk("specialty_armorvest")
        self.gsc.call(RL_MOD, "roguelite_sync_stock_perks", self.player)
        self.assertEqual(self.gsc.call(RL_MOD, "roguelite_next_purchase", self.player, "juggernog", False), "perk_t2")
        self.assertEqual(self.gsc.call(RL_MOD, "roguelite_price", "perk_t2", "juggernog"), 5000)
        self.assertEqual(
            self.gsc.call(RL_MOD, "roguelite_prompt_text", "perk_t2", "Juggernog", "juggernog"),
            "Hold [{+activate}] for Juggernog II [5000]",
        )

    def test_end_game_cleanup_deletes_machines_and_huds(self) -> None:
        self.roguelite_on("nazi_zombie_factory")
        self.boot()
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_end_game")
        models = [e for e in self.gsc.spawned_entities if str(e.get_field("model")).startswith("bz_vending_")]
        self.assertTrue(models)
        self.assertTrue(all(e.deleted for e in models))
        self.assertFalse([h for h in self.gsc.live_hud_elems if str(h.text) == "PERK MACHINES"])
        self.assertEqual(self.gsc.level.get_field("gauntlet_rl_list_huds").to_list(), [])


ROGUELITE_GATES = dict.fromkeys(GATES, "1") | {"gauntlet_enabled": "1", "gauntlet_roguelite": "1"}


class TestMenus(MenuSession):
    """Every place a mode is picked: Roguelite sets both gates; every other choice clears it."""

    def gates(self, menus) -> dict[str, str]:
        return {g: menus.dvars.get(g) for g in ROGUELITE_GATES}

    def test_solo_roguelite_buttons_start_a_roguelite_run_on_nacht(self) -> None:
        for menu, (leak, dvars) in product(("main.menu", "levels.menu"), LEAKS.items()):
            with self.subTest(menu=menu, leak=leak):
                menus = self.session(**(dvars | {"gauntlet_roguelite_last": "map=nazi_zombie_sumpf;perks=lucky"}))
                menus.button(menu, "GAUNTLET ROGUELITE")
                self.assertEqual(self.gates(menus), ROGUELITE_GATES)
                self.assertEqual(menus.maps, ["nazi_zombie_prototype"])
                self.assertEqual(menus.dvars.get("gauntlet_roguelite_last"), "")

    def test_every_other_solo_entry_clears_a_stale_roguelite_flag(self) -> None:
        buttons = (("main.menu", "ZOMBIE GAUNTLET"), ("levels.menu", "ZOMBIE GAUNTLET"), ("main.menu", "ENHANCED MODE"),
                   ("levels.menu", "ENHANCED: NACHT"))
        for menu, label in buttons:
            with self.subTest(button=label, menu=menu):
                menus = self.session(**ROGUELITE_GATES)
                menus.button(menu, label)
                self.assertEqual(menus.dvars.get("gauntlet_roguelite"), "0")
        for entry in ("LOCAL_ZOMBIE_RESET", "BZ_CLASSIC_MODE_ACTION", "GAUNTLET_CLASSIC_MODE_ACTION"):
            with self.subTest(entry=entry):
                menus = self.session(**ROGUELITE_GATES)
                menus.run(entry)
                self.assertEqual(menus.dvars.get("gauntlet_roguelite"), "0")

    def test_coop_selector_picks_roguelite_and_back(self) -> None:
        for leak, dvars in LEAKS.items():
            with self.subTest(leak=leak):
                menus = self.session(**dvars)
                menus.open_coop_setup()
                menus.select_mode(3)
                self.assertEqual(self.gates(menus), ROGUELITE_GATES)
                self.assertEqual(menus.accept_coop_setup(), "accept_gauntlet_fresh")
                self.assertEqual(self.gates(menus), ROGUELITE_GATES)
                self.assertEqual(menus.dvars.get("waw_game_mode"), "3")
                menus.open_coop_setup()
                self.assertEqual(menus.dvars.get("waw_game_mode"), "3")
                for mode, roguelite, gauntlet in ((2, "0", "1"), (1, "0", "0"), (0, "0", "0"), (3, "1", "1")):
                    menus.select_mode(mode)
                    self.assertEqual((menus.dvars.get("gauntlet_roguelite"), menus.dvars.get("gauntlet_enabled")),
                                     (roguelite, gauntlet), mode)

    def test_lobby_return_keeps_a_roguelite_run(self) -> None:
        menus = self.session(**(ROGUELITE_GATES | {"gauntlet_pending_transition": "1", "gauntlet_next_map": "nazi_zombie_sumpf"}))
        menus.run("GAUNTLET_COOP_LOBBY_RESTORE_ACTION")
        self.assertEqual(self.gates(menus), ROGUELITE_GATES)
        self.assertEqual(menus.dvars.get("waw_game_mode"), "3")
        self.assertEqual(menus.dvars.get("ui_mapname"), "nazi_zombie_sumpf")
        menus.open_coop_setup()
        self.assertEqual(menus.accept_coop_setup(), "accept_gauntlet_queued")
        self.assertEqual(self.gates(menus), ROGUELITE_GATES)


class TestVendingReskin(unittest.TestCase):
    """scripts/bz_vending_reskin.py: material-list patching and the converter source assets."""

    @staticmethod
    def stock_blob() -> bytes:
        head = struct.pack("<H", 25) + bytes(range(40))
        lods = [["mtl_zombie_vend_sleight", "mtl_zombie_vending_vent_power_on"], ["mtl_zombie_vend_sleight"]]
        body = b"".join(struct.pack("<H", len(n)) + b"".join(x.encode() + b"\0" for x in n) for n in lods)
        return head + body + bytes(range(100, 124))

    def test_material_lists_are_renamed_and_everything_else_is_kept(self) -> None:
        import bz_vending_reskin as vending

        stock = self.stock_blob()
        out = vending.reskin_xmodel_bytes(stock, vending.vending_material_map("lucky"))
        self.assertEqual(out[:42], stock[:42])
        self.assertEqual(out[-24:], stock[-24:])
        self.assertEqual(vending.find_material_section(out)[1],
                         [["mtl_bz_vend_lucky", "mtl_zombie_vending_vent_power_on"], ["mtl_bz_vend_lucky"]])

    def test_every_pool_perk_has_a_distinct_lettered_machine(self) -> None:
        import bz_vending_reskin as vending

        ids = [spec.perk_id for spec in vending.VENDING_MACHINE_SPECS]
        self.assertEqual(sorted(ids), sorted(POOL + ["generic"]))
        self.assertEqual(len({spec.rgb for spec in vending.VENDING_MACHINE_SPECS}), len(ids))
        for spec in vending.VENDING_MACHINE_SPECS:
            self.assertTrue(all(vending.can_letter(line) for line in spec.lines), spec.lines)
        self.assertEqual(len(vending.VENDING_XMODELS), 11)
        self.assertEqual(len(vending.VENDING_MATERIALS), 33)

    def test_source_assets_write_a_gdt_with_every_material(self) -> None:
        import bz_vending_reskin as vending

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            summary = vending.generate_vending_assets(root, tex_size=16)
            self.assertFalse(summary["from_stock"])  # no game iwd here: synthetic base (build_mod refuses it)
            gdt = (root / "source_data" / vending.GDT_FILENAME).read_text(encoding="ascii")
            for mtl in vending.VENDING_MATERIALS:
                self.assertIn(f'"{mtl}" ( "material.gdf" )', gdt)
            tgas = sorted(p.stem for p in (root / "texture_assets" / vending.ASSET_SUBDIR).glob("*.tga"))
            self.assertEqual(tgas, sorted(vending.VENDING_IMAGES))


class TestSourceRules(unittest.TestCase):
    def test_module_is_plain_waw_gsc_with_few_cross_file_calls(self) -> None:
        source = RL_PATH.read_text(encoding="ascii")
        parse_source(source)
        code = "\n".join(line.split("//", 1)[0] for line in source.splitlines())
        self.assertNotRegex(code, r"\bforeach\b")
        refs = set(re.findall(r"maps\\[A-Za-z0-9_]+::[A-Za-z0-9_]+", code))
        self.assertLessEqual(len(refs), 10, sorted(refs))
        self.assertIn("rawfile,maps/_gauntlet_roguelite.gsc", (MOD_ROOT / "mod.csv").read_text())
        # Test knobs come only through the test seam.
        self.assertNotRegex(code, r'"(?:gauntlet|bz)_test_')


if __name__ == "__main__":
    unittest.main()
