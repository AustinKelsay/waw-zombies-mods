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

from tests.gsc_runtime import FakeDvarStore, GscArray, GscStruct, UNDEFINED, parse_source  # noqa: E402
from tests.test_bz_hooks_and_build import BZ_HOOKS_MOD, FakeEntity  # noqa: E402
from tests.waw_sim.domains.stations import StationHudRuntime  # noqa: E402
from tests.test_bz_companions_enhanced import GATES, LEAKS, MenuSession  # noqa: E402

from tests.placement_clearance import VENDING_HALF_EXTENTS, assert_barricade_clearance, edge_distance  # noqa: E402

RL_MOD = "maps\\_gauntlet_roguelite"
RULES_MOD = "maps\\_bz_rules"
STATIONS_MOD = "maps\\_bz_stations"
RL_PATH = MOD_ROOT / "maps" / "_gauntlet_roguelite.gsc"
STOCK_ENTITIES_FIXTURE = REPO_ROOT / "tests" / "fixtures" / "stock_map_entities.json"
STOCK_MAPS = ("nazi_zombie_prototype", "nazi_zombie_asylum", "nazi_zombie_sumpf", "nazi_zombie_factory")
MOD_STANDARD = ["staminup", "mule_kick", "ap", "lightweight", "brawler"]
APEX = ["double_ammo", "lightweight_heavy", "second_chance", "blast_shield", "grenadier", "lucky"]
POOL = MOD_STANDARD + APEX
# The stock power switch flag each map's Roguelite machines wait on (#392); the rest are always on.
POWER_FLAG = {"nazi_zombie_asylum": "electric_switch_used", "nazi_zombie_factory": "electricity_on",
              "kinodertoten": "electricity_on"}


def _events(gsc, kind: str) -> list[dict[str, str]]:
    out = []
    prefix = f"GAUNTLET_EVENT|{kind}|"
    for line in gsc.emitted_events:
        if line.startswith(prefix):
            out.append(dict(pair.split("=", 1) for pair in line[len(prefix):].split(";") if "=" in pair))
    return out


def _map_trace(start, end):
    """Floor and 14u walls for simulated placement; leave player-to-machine sight open."""
    dx, dy, dz = (float(end[i]) - float(start[i]) for i in range(3))
    if abs(dx) < 1 and abs(dy) < 1 and dz < -50:
        return {"fraction": 0.25, "position": GscArray([start[0], start[1], 0])}
    if abs(dz) < 1 and math.isclose(math.hypot(dx, dy), 96, abs_tol=0.1):
        return {"fraction": 14.0 / 96, "position": end}
    return {"fraction": 1.0, "position": end}


class RogueliteCase(unittest.TestCase):
    def setUp(self) -> None:
        self.dvars = FakeDvarStore()
        self.gsc = StationHudRuntime(MOD_ROOT, self.dvars)
        self.gsc.bullet_trace_fn = _map_trace
        self.player = FakeEntity("HostPlayer", ent_num=0)
        self.gsc.players.append(self.player)

    def roguelite_on(self, map_name: str = "nazi_zombie_factory", powered: bool = True) -> None:
        """Roguelite on ``map_name``; ``powered`` sets the map's stock power flag (#392) if it has one."""
        self.dvars.set("gauntlet_enabled", "1")
        self.dvars.set("gauntlet_roguelite", "1")
        self.gsc.level.set_field("script", map_name)
        self.set_power(map_name, powered)

    def set_power(self, map_name: str, powered: bool) -> None:
        flag = POWER_FLAG.get(map_name)
        if flag is None:
            return
        flags = self.gsc.level.get_field("flag")
        if flags is UNDEFINED:
            flags = GscArray()
            self.gsc.level.set_field("flag", flags)
        flags.set_item(flag, powered)

    def boot(self) -> None:
        """Pre-zombiemode hook order: Gauntlet pre-init registers Roguelite, then bz_pre_init and bz_init."""
        self.gsc.call(RL_MOD, "roguelite_pre_init")
        self.gsc.call(BZ_HOOKS_MOD, "bz_pre_init")
        self.gsc.call(BZ_HOOKS_MOD, "bz_init")

    def finish_drinks(self) -> int:
        """Runs each perk-bottle drink (#394) started so far: the simulator only records threads."""
        done = self.gsc.__dict__.setdefault("_drinks_run", set())
        ran = 0
        for index, (receiver, fn, args) in enumerate(list(self.gsc.thread_intents)):
            if fn.lower() == "roguelite_drink_think" and index not in done:
                done.add(index)
                self.gsc.call_on(receiver, RL_MOD, "roguelite_drink_think", *args)
                ran += 1
        return ran


class TestCatalogPool(RogueliteCase):
    def test_pool_is_every_mod_added_standard_perk_then_every_apex_perk(self) -> None:
        self.assertEqual(self.gsc.call(RULES_MOD, "bz_get_roguelite_perk_pool").to_list(), POOL)
        for stock in ("juggernog", "speed_cola", "double_tap", "quick_revive", "JUGGERNOG"):
            self.assertTrue(self.gsc.call(RULES_MOD, "bz_is_stock_perk", stock))
        for perk in MOD_STANDARD:
            self.assertFalse(self.gsc.call(RULES_MOD, "bz_is_stock_perk", perk))

    def test_a_new_catalog_perk_joins_the_pool_with_one_catalog_entry(self) -> None:
        source = (MOD_ROOT / "maps" / "_bz_rules.gsc").read_text(encoding="latin1")
        patched = source.replace('\tids[8] = "brawler";\n', '\tids[8] = "brawler";\n\tids[9] = "new_perk";\n', 1)
        self.assertNotEqual(source, patched)
        self.gsc.load_source_module(RULES_MOD, patched)
        pool = self.gsc.call(RULES_MOD, "bz_get_roguelite_perk_pool").to_list()
        self.assertEqual(pool, MOD_STANDARD + ["new_perk"] + APEX)
        # Brawler already has its own reskin; a perk without one still gets the generic machine.
        self.assertEqual(self.gsc.call(RL_MOD, "roguelite_machine_model", "brawler"), "bz_vending_brawler")
        self.assertEqual(self.gsc.call(RL_MOD, "roguelite_machine_model", "new_perk"), "bz_vending_generic")
        self.assertEqual(self.gsc.call(RL_MOD, "roguelite_machine_model", "lucky"), "bz_vending_lucky")

    def test_every_pool_perk_and_brawler_have_their_own_machine_model(self) -> None:
        import bz_vending_reskin as vending

        models = self.gsc.call(RL_MOD, "roguelite_model_perk_ids").to_list()
        self.assertTrue(set(POOL) <= set(models), models)
        # The GSC list and the reskin specs name the same machines (plus the generic fallback).
        self.assertEqual(sorted(models + ["generic"]), sorted(s.perk_id for s in vending.VENDING_MACHINE_SPECS))
        for perk in models:
            self.assertEqual(self.gsc.call(RL_MOD, "roguelite_machine_model", perk), f"bz_vending_{perk}")
        self.assertEqual(self.gsc.call(RL_MOD, "roguelite_machine_model", "not_a_perk"), "bz_vending_generic")

    def test_staged_mod_csv_links_every_machine_the_script_can_spawn(self) -> None:
        import build_mod

        models = self.gsc.call(RL_MOD, "roguelite_model_perk_ids").to_list()
        wanted = [f"bz_vending_{p}" for p in models] + ["bz_vending_generic"]
        base = (MOD_ROOT / "mod.csv").read_text(encoding="latin1")
        staged = ["maps/_gauntlet_roguelite.gsc", "maps/_gauntlet_mode.gsc"]
        csv = build_mod.generate_staged_mod_csv(base, staged, extra_xmodels=list(build_mod.bz_vending_reskin.VENDING_XMODELS))
        linked = {line.strip() for line in csv.splitlines()}
        for xm in wanted:
            self.assertIn(f"xmodel,{xm}", linked)
        self.assertEqual(build_mod.missing_roguelite_machine_models(csv, staged), [])
        # The build refuses to stage the mode without them.
        bare = build_mod.generate_staged_mod_csv(base, staged, extra_xmodels=[])
        self.assertEqual(sorted(build_mod.missing_roguelite_machine_models(bare, staged)), sorted(wanted))
        one_short = build_mod.generate_staged_mod_csv(base, staged, extra_xmodels=wanted[1:])
        self.assertEqual(build_mod.missing_roguelite_machine_models(one_short, staged), [wanted[0]])
        # A build without the Roguelite script needs none of them.
        self.assertEqual(build_mod.missing_roguelite_machine_models(bare, ["maps/_gauntlet_mode.gsc"]), [])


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
                    self.assertGreaterEqual(spot.get_field("yaw"), 0)
                    self.assertLess(spot.get_field("yaw"), 360)

    def test_picked_spots_land_in_distinct_zones(self) -> None:
        for map_name in STOCK_MAPS:
            spots = self.gsc.call(RL_MOD, "roguelite_get_map_spots", map_name)
            for _ in range(40):
                picked = self.gsc.call(RL_MOD, "roguelite_pick_spots", spots, 3).to_list()
                zones = [s.get_field("zone") for s in picked]
                self.assertEqual(len(picked), 3)
                self.assertEqual(len(set(zones)), 3, (map_name, zones))

    def test_spots_clear_stock_entities_stations_and_each_other(self) -> None:
        # Spot origins are surveyed final positions: use the actual cabinet footprint and
        # the stock barricade repair-trigger radius in addition to the old point clearance.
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
                yaw = spot.get_field("yaw")
                origin = (sx, sy, sz)
                for e in entities[map_name]:
                    ex, ey, ez = e["origin"]
                    if abs(ez - sz) > 110:
                        continue
                    with self.subTest(map=map_name, spot=sid, entity=e["targetname"]):
                        if "barricade_footprint" in e:
                            assert_barricade_clearance(self, origin, yaw, VENDING_HALF_EXTENTS, e)
                            continue
                        dist = math.hypot(ex - sx, ey - sy)
                        spawn = e["targetname"] == "initial_spawn_points"
                        self.assertGreaterEqual(dist, 55.0 if spawn else 80.0,
                                                f"{sid} {dist:.0f}u from {e['targetname']} {e['origin']}")
                        self.assertGreaterEqual(edge_distance(origin, yaw, VENDING_HALF_EXTENTS, e["origin"]),
                                                40.0 if spawn else 50.0)
                for st in stations:
                    ox, oy, oz = (float(v) for v in st.get_field("origin").to_list())
                    if abs(oz - sz) > 110:
                        continue
                    with self.subTest(map=map_name, spot=sid, station=st.get_field("id")):
                        self.assertGreaterEqual(math.hypot(ox - sx, oy - sy), 128.0)
                for wb in self.gsc.call(STATIONS_MOD, "bz_wallbuy_get_map_specs", map_name).to_list():
                    wx, wy, wz = wb.get_field("origin").to_list()
                    if abs(wz - sz) > 110:
                        continue
                    with self.subTest(map=map_name, spot=sid, melee_wall_buy=wb.get_field("id")):
                        self.assertGreaterEqual(math.hypot(wx - sx, wy - sy), 80.0)
                        self.assertGreaterEqual(edge_distance(origin, yaw, VENDING_HALF_EXTENTS, (wx, wy)), 50.0)
                for other in spots:
                    if other is spot:
                        continue
                    ox, oy, oz = (float(v) for v in other.get_field("origin").to_list())
                    if abs(oz - sz) > 110:
                        continue
                    with self.subTest(map=map_name, spot=sid, other=other.get_field("id")):
                        self.assertGreaterEqual(math.hypot(ox - sx, oy - sy), 300.0)

    @staticmethod
    def wall_behind(dist: float):
        """A floor 16 units down and, for level traces, a wall ``dist`` units along any direction."""
        def trace(start, end):
            if abs(float(end[2]) - float(start[2])) > 1.0:
                return {"fraction": 0.5, "position": GscArray([start[0], start[1], 10])}
            return {"fraction": dist / 96.0, "position": end}
        return trace

    def test_shipped_spot_stands_exactly_where_it_was_surveyed(self) -> None:
        self.gsc.bullet_trace_fn = self.wall_behind(14)
        spot = self.gsc.call(RL_MOD, "make_spot", "t", "z", GscArray([100, 200, 30]), 90)
        place = self.gsc.call(RL_MOD, "roguelite_place_on_spot", spot)
        self.assertEqual([float(v) for v in place.get_field("origin").to_list()], [100, 200, 10])
        self.assertEqual((place.get_field("yaw"), place.get_field("wall")), (90, 14))

    def test_fixed_spot_rejects_no_wall_clipping_and_floating(self) -> None:
        spot = self.gsc.call(RL_MOD, "make_spot", "t", "z", GscArray([100, 200, 30]), 90)
        for distance in (0, 8, 40, 96):
            with self.subTest(distance=distance):
                self.gsc.bullet_trace_fn = self.wall_behind(distance)
                self.assertIs(self.gsc.call(RL_MOD, "roguelite_place_on_spot", spot), UNDEFINED)

    def test_survey_spot_without_any_wall_is_rejected(self) -> None:
        self.gsc.bullet_trace_fn = self.wall_behind(96)
        spot = self.gsc.call(RL_MOD, "make_survey_spot", "t", GscArray([100, 200, 30]), 0)
        self.assertIs(self.gsc.call(RL_MOD, "roguelite_place_on_spot", spot), UNDEFINED)

    def test_survey_spot_backs_onto_the_wall_behind_it(self) -> None:
        # Wall 40 units behind a survey spot facing +X (yaw 0): the back panel ends 1 unit off it.
        self.gsc.bullet_trace_fn = self.wall_behind(40)
        spot = self.gsc.call(RL_MOD, "make_survey_spot", "t", GscArray([100, 200, 30]), 0)
        place = self.gsc.call(RL_MOD, "roguelite_place_on_spot", spot)
        origin = place.get_field("origin").to_list()
        self.assertAlmostEqual(float(origin[0]), 100 - 40 + 14, places=3)
        self.assertAlmostEqual(float(origin[1]), 200, places=3)
        self.assertEqual(float(origin[2]), 10)
        self.assertEqual(place.get_field("wall"), 40)

    def test_spot_without_floor_is_rejected(self) -> None:
        self.gsc.bullet_trace_fn = lambda start, end: {"fraction": 1.0, "position": end}
        spot = self.gsc.call(RL_MOD, "make_spot", "t", "z", GscArray([0, 0, 0]), 90)
        self.assertIs(self.gsc.call(RL_MOD, "roguelite_place_on_spot", spot), UNDEFINED)


class TestModeGates(RogueliteCase):
    def test_stock_tier_hooks_are_registered_in_every_tiered_mode_only(self) -> None:
        for gauntlet, roguelite, bz, perks, tiered in (
            ("0", "0", "0", "0", False),
            ("0", "1", "0", "1", False),  # stale flags in Classic
            ("0", "0", "1", "0", False),  # perks disabled
            ("0", "0", "1", "1", True),
            ("1", "0", "0", "0", True),
            ("1", "1", "0", "0", True),
        ):
            gsc = StationHudRuntime(MOD_ROOT, FakeDvarStore())
            for key, value in (("gauntlet_enabled", gauntlet), ("gauntlet_roguelite", roguelite),
                               ("bz_enabled", bz), ("bz_perks_enabled", perks)):
                gsc.dvars.set(key, value)
            gsc.call(RL_MOD, "roguelite_pre_init")
            with self.subTest(gauntlet=gauntlet, roguelite=roguelite, bz=bz, perks=perks):
                self.assertEqual(gsc.call(RL_MOD, "roguelite_enabled"), gauntlet == roguelite == "1")
                self.assertEqual(gsc.call(RL_MOD, "stock_tiers_enabled"), tiered)
                self.assertIs(gsc.level.get_field("gauntlet_rl_registered"), True if tiered else UNDEFINED)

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
        self.assertEqual(self.gsc.call(hud, "format_gauntlet_badge_text", 1, 2, 9), "GAUNTLET - C1 S2")
        self.assertEqual(self.gsc.call(hud, "format_gauntlet_badge_text", 2, 7, 9, "ROGUELITE", "Der Riese"), "ROGUELITE - C2 S7 | Next: Der Riese")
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
        self.assertEqual(rolled[0]["pool"], str(len(self.gsc.call(RULES_MOD, "bz_get_roguelite_perk_pool").to_list())))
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
        precached = [m for m in getattr(self.gsc, "precached_models", []) if m.startswith("bz_vending_")]
        self.assertEqual(sorted(precached), sorted(f"bz_vending_{p}" for p in perks))
        stations = [line for line in self.gsc.emitted_events if "STATION_SPAWN" in line]
        self.assertTrue(stations)
        self.assertFalse([line for line in stations if "station=perks" in line])
        hud_texts = [h.text for h in self.gsc.live_hud_elems]
        names = [self.gsc.call(RL_MOD, "roguelite_display_name", p) for p in perks]
        # #384: one HUD element for the whole list.
        lists = [t for t in hud_texts if str(t).startswith("PERK MACHINES")]
        self.assertEqual(lists, ["PERK MACHINES: " + ", ".join(names)], hud_texts)
        self.assertEqual(len(self.gsc.level.get_field("gauntlet_rl_list_huds").to_list()), 1)

    def test_plain_gauntlet_keeps_the_perk_station_and_spawns_no_machine(self) -> None:
        self.dvars.set("gauntlet_enabled", "1")
        self.gsc.level.set_field("script", "nazi_zombie_factory")
        self.boot()
        self.assertFalse(any(name.startswith("bz_vend_") for name in self.gsc.precached_models))
        self.assertEqual(_events(self.gsc, "ROGUELITE_PERKS"), [])
        self.assertTrue([line for line in self.gsc.emitted_events if "STATION_SPAWN" in line and "station=perks" in line])

    def test_forced_roll_and_spots_through_the_test_seam(self) -> None:
        self.roguelite_on("nazi_zombie_prototype")
        self.dvars.set("gauntlet_test_roguelite_perks", "lightweight,lucky,ap")
        self.dvars.set("gauntlet_test_roguelite_spots", "n_help_west,n_spawn_west,n_upstairs_north")
        self.boot()
        rolled = _events(self.gsc, "ROGUELITE_PERKS")[0]
        self.assertEqual(rolled["perks"], "lightweight,lucky,ap")
        self.assertEqual(rolled["spots"], "n_help_west,n_spawn_west,n_upstairs_north")

    def test_failed_fixed_spot_yields_to_next_spot_without_losing_roll_or_zone(self) -> None:
        self.roguelite_on("nazi_zombie_prototype")
        self.dvars.set("gauntlet_test_roguelite_perks", "staminup,grenadier,ap")
        self.dvars.set("gauntlet_test_roguelite_spots",
                       "fixed:bad:0:0:0:0,n_spawn_west,n_spawn_south,n_help_west,n_upstairs_north")

        def trace(start, end):
            if start[0] == 0 and start[1] == 0 and start[2] == end[2]:
                return {"fraction": 1.0, "position": end}
            return _map_trace(start, end)

        self.gsc.bullet_trace_fn = trace
        self.boot()
        self.assertEqual(_events(self.gsc, "ROGUELITE_SPOT_REJECTED"), [
            {"map": "nazi_zombie_prototype", "spot": "bad", "reason": "no_wall"}])
        roll, = _events(self.gsc, "ROGUELITE_PERKS")
        self.assertEqual(roll["perks"], "staminup,grenadier,ap")
        self.assertEqual(roll["spots"], "n_spawn_west,n_help_west,n_upstairs_north")
        machines = _events(self.gsc, "ROGUELITE_MACHINE")
        self.assertEqual([m["spot"] for m in machines], roll["spots"].split(","))
        self.assertEqual(len({m["zone"] for m in machines}), 3)

    def test_survey_knob_spawns_every_given_spot_including_new_coordinates(self) -> None:
        self.roguelite_on("nazi_zombie_prototype")
        self.dvars.set("gauntlet_test_roguelite_spots", "n_help_west,c1:-100:860:234:270,c2:5:-6:7:90")
        self.boot()
        machines = _events(self.gsc, "ROGUELITE_MACHINE")
        self.assertEqual([m["spot"] for m in machines], ["n_help_west", "c1", "c2"])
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
        self.dvars.set("gauntlet_test_roguelite_perks", "lightweight,lucky,ap")
        self.boot()
        self.player.set_field("score", 10000)
        self.assertTrue(self._buy("lightweight"))
        self.assertEqual(self.player.get_field("score"), 7500)
        self.assertEqual(self.finish_drinks(), 1)  # Der Riese: the perk applies after the bottle (#394)
        self.assertTrue(self.player.get_field("bz_perks").get_item("lightweight"))
        self.assertTrue(self._buy("lightweight"))
        self.assertEqual(self.player.get_field("score"), 2500)
        self.assertEqual(self.finish_drinks(), 1)
        self.assertTrue(self.player.get_field("bz_perks_t2").get_item("lightweight"))
        self.assertFalse(self._buy("lightweight"))  # Lightweight II owned: nothing left to buy.
        buys = _events(self.gsc, "ROGUELITE_BUY")
        self.assertEqual([(b["category"], b["status"], b["cost"]) for b in buys], [("perk", "ok", "2500"), ("perk_t2", "ok", "5000")])
        self.assertIn("PERK_APPLIED", "\n".join(self.gsc.emitted_events))

    def test_apex_machine_has_one_tier_and_refuses_without_points(self) -> None:
        self.roguelite_on("nazi_zombie_factory")
        self.dvars.set("gauntlet_test_roguelite_perks", "lightweight,lucky,ap")
        self.boot()
        self.player.set_field("score", 9999)
        self.assertFalse(self._buy("lucky"))
        self.assertEqual(self.player.get_field("score"), 9999)
        self.player.set_field("score", 10000)
        self.assertTrue(self._buy("lucky"))
        self.assertEqual(self.player.get_field("score"), 0)
        self.assertEqual(self.finish_drinks(), 1)
        self.assertEqual(self.gsc.call(RL_MOD, "roguelite_next_purchase", self.player, "lucky", True), "")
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
            "Press [{+activate}] for Juggernog II [5000]",
        )

    def test_end_game_cleanup_deletes_machines_and_huds(self) -> None:
        self.roguelite_on("nazi_zombie_factory")
        self.boot()
        level = self.gsc.level
        rack = level.get_field("gauntlet_rl_machines").get_item(0).get_field("rack")
        self.gsc.call(RL_MOD, "roguelite_vend", rack)
        self.assertEqual(rack.get_field("bz_rack_pending"), 1)
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_end_game")
        models = [e for e in self.gsc.spawned_entities if str(e.get_field("model")).startswith(("bz_vending_", "bz_vend_"))]
        self.assertEqual(len(models), 12)
        self.assertTrue(all(e.deleted for e in models))
        self.assertFalse([h for h in self.gsc.live_hud_elems if str(h.text).startswith("PERK MACHINES")])
        for field in ("gauntlet_rl_list_huds", "gauntlet_rl_machines", "gauntlet_rl_entities", "gauntlet_rl_stock"):
            self.assertEqual(level.get_field(field).to_list(), [], field)
        self.assertFalse(level.get_field("gauntlet_rl_initialized"))
        self.assertEqual(self.gsc.notifies.count((level, "gauntlet_rl_racks_off")), 1)


class TestPlayerWatch(RogueliteCase):
    """roguelite_watch_tick: one 50 ms step of the real per-player watcher loop."""

    def setUp(self) -> None:
        super().setUp()
        self.roguelite_on("nazi_zombie_factory")
        self.dvars.set("gauntlet_test_roguelite_perks", "lightweight,lucky,ap")
        self.dvars.set("gauntlet_test_roguelite_spots", "f_courtyard,f_garage,f_thompson_room")

    def stand_at_machine(self, player, perk: str = "lightweight", dist: float = 40.0) -> None:
        for m in self.gsc.level.get_field("gauntlet_rl_machines").to_list():
            if m.get_field("perk_id") == perk:
                ox, oy, oz = (float(v) for v in m.get_field("origin").to_list())
                yaw = float(m.get_field("yaw"))
                rad = math.radians(yaw)
                player.set_field("origin", GscArray([ox + math.cos(rad) * dist, oy + math.sin(rad) * dist, oz]))
                player.set_field("angles", GscArray([0.0, (yaw + 180.0) % 360.0, 0.0]))
                return
        raise AssertionError(perk)

    def tick(self, player=None, pressed: bool | None = None) -> str:
        player = player or self.player
        if pressed is not None:
            player.use_pressed = pressed
        return self.gsc.call(RL_MOD, "roguelite_watch_tick", player)

    def prompt(self, player=None):
        hud = (player or self.player).get_field("gauntlet_rl_prompt")
        return None if hud is UNDEFINED else (hud.text, hud.get_field("alpha"))

    def test_a_fresh_press_buys_once_and_holding_or_double_tapping_buys_nothing_more(self) -> None:
        self.boot()
        self.player.set_field("score", 20000)
        self.stand_at_machine(self.player)
        self.assertEqual(self.tick(pressed=False), "idle")
        self.assertEqual(self.prompt(), ("Press [{+activate}] to buy Lightweight [2500]", 1))
        self.assertEqual(self.tick(pressed=True), "bought")
        self.assertEqual(self.player.get_field("score"), 17500)
        self.assertEqual(self.tick(pressed=True), "none")  # mid-drink: the prompt hides (#394)
        self.assertEqual(self.finish_drinks(), 1)
        self.assertEqual(self.tick(pressed=True), "idle")  # still held: no new press
        self.assertEqual(self.prompt()[0], "Press [{+activate}] for Lightweight II [5000]")
        self.assertEqual(self.tick(pressed=False), "idle")
        self.assertEqual(self.tick(pressed=True), "cooldown")  # a double tap inside 0.75 s
        self.assertEqual(self.player.get_field("score"), 17500)
        self.gsc.sim_time_ms += 800
        self.assertEqual(self.tick(pressed=False), "idle")
        self.assertEqual(self.tick(pressed=True), "bought")
        self.assertEqual(self.player.get_field("score"), 12500)
        self.assertEqual([b["category"] for b in _events(self.gsc, "ROGUELITE_BUY")], ["perk", "perk_t2"])

    def test_out_of_reach_hides_the_prompt(self) -> None:
        self.boot()
        self.stand_at_machine(self.player)
        self.tick(pressed=False)
        self.assertEqual(self.prompt()[1], 1)
        self.stand_at_machine(self.player, dist=200.0)
        self.assertEqual(self.tick(pressed=True), "none")
        self.assertEqual(self.prompt()[1], 0)

    def test_downed_match_locked_or_in_a_station_menu_buys_nothing(self) -> None:
        cases = (
            ("revivetrigger", lambda: self.player.set_field("revivetrigger", FakeEntity("trig", ent_num=90, is_player=False))),
            ("in_last_stand", lambda: self.player.set_field("in_last_stand", True)),
            ("stage_cleared", lambda: self.gsc.level.set_field("gauntlet_stage_cleared", True)),
            ("intermission", lambda: self.gsc.level.set_field("intermission", True)),
            ("station_open", lambda: self.player.set_field("bz_station_open", True)),
            ("boon_open", lambda: self.player.set_field("gauntlet_boon_open", "0HEA")),
            ("spectator", lambda: self.player.set_field("is_zombie", True)),
            ("dead", lambda: self.player.set_field("health", 0)),
        )
        for label, arrange in cases:
            with self.subTest(label):
                self.setUp()
                self.boot()
                self.player.set_field("score", 20000)
                self.stand_at_machine(self.player)
                self.tick(pressed=False)
                arrange()
                self.assertEqual(self.tick(pressed=True), "none")
                self.assertEqual(self.prompt()[1], 0)
                self.assertEqual(self.player.get_field("score"), 20000)
                self.assertEqual(_events(self.gsc, "ROGUELITE_BUY"), [])

    def test_a_revive_never_buys_the_perk(self) -> None:
        self.boot()
        downed = FakeEntity("Downed", ent_num=1)
        self.gsc.players.append(downed)
        trig = FakeEntity("revive_trigger", ent_num=91, is_player=False)
        downed.set_field("revivetrigger", trig)
        self.player.set_field("score", 20000)
        self.stand_at_machine(self.player)
        self.tick(pressed=False)
        self.player.__dict__["touching"] = [trig]
        self.assertEqual(self.tick(pressed=True), "none")
        self.player.__dict__["touching"] = []
        self.player.set_field("reviveProgressBar", FakeEntity("bar", ent_num=92, is_player=False))
        self.assertEqual(self.tick(pressed=False), "none")
        self.assertEqual(self.tick(pressed=True), "none")
        self.assertEqual(self.player.get_field("score"), 20000)
        # Revive over, off the trigger: the next fresh press buys.
        self.player.set_field("reviveProgressBar", UNDEFINED)
        self.tick(pressed=False)
        self.assertEqual(self.tick(pressed=True), "bought")

    def test_stage_clear_destroys_the_prompts_and_the_machine_list(self) -> None:
        self.boot()
        self.stand_at_machine(self.player)
        self.tick(pressed=False)
        hud = self.player.get_field("gauntlet_rl_prompt")
        self.assertIn(hud, self.gsc.live_hud_elems)
        self.gsc.call(RL_MOD, "roguelite_watch_hud_cleanup", "gauntlet_stage_clear")
        self.assertNotIn(hud, self.gsc.live_hud_elems)
        self.assertIs(self.player.get_field("gauntlet_rl_prompt"), UNDEFINED)
        self.assertFalse([h for h in self.gsc.live_hud_elems if str(h.text).startswith("PERK MACHINES")])
        self.gsc.level.set_field("gauntlet_stage_cleared", True)
        self.assertEqual(self.tick(pressed=True), "none")  # locked: nothing is made again
        self.assertIs(self.player.get_field("gauntlet_rl_prompt"), UNDEFINED)

    def test_a_stock_machine_mid_drink_refuses(self) -> None:
        self.boot()
        self.player.set_field("score", 20000)
        self.player.give_weapon("zombie_perk_bottle_jugg")
        self.stand_at_machine(self.player)
        self.tick(pressed=False)
        self.assertEqual(self.tick(pressed=True), "refused")
        self.assertEqual(self.player.get_field("score"), 20000)
        self.assertEqual([b["status"] for b in _events(self.gsc, "ROGUELITE_BUY")], ["unavailable"])


class TestMachinePower(RogueliteCase):
    """Roguelite machines follow each map’s power switch."""

    SPOTS = {
        "kinodertoten": "k_lobby,k_dressing,k_stage",
        "nazi_zombie_prototype": "n_spawn_west,n_help_west,n_upstairs_south",
        "nazi_zombie_asylum": "a_north_spawn,a_upstairs_north,a_upstairs_south",
        "nazi_zombie_sumpf": "s_hut_ground,s_porch,s_doctor_hut",
        "nazi_zombie_factory": "f_courtyard,f_garage,f_thompson_room",
    }

    stand_at_machine = TestPlayerWatch.stand_at_machine
    tick = TestPlayerWatch.tick
    prompt = TestPlayerWatch.prompt

    def arrange(self, map_name: str, powered: bool) -> None:
        self.roguelite_on(map_name, powered=powered)
        self.dvars.set("gauntlet_test_roguelite_perks", "lightweight,lucky,ap")
        self.dvars.set("gauntlet_test_roguelite_spots", self.SPOTS[map_name])
        self.boot()
        self.player.set_field("score", 20000)
        self.stand_at_machine(self.player)

    def list_text(self) -> str:
        return self.gsc.level.get_field("gauntlet_rl_list_hud").text

    def test_one_watcher_opens_every_shutter_even_after_prep_window_closes(self) -> None:
        for map_name in self.SPOTS:
            with self.subTest(map_name):
                self.setUp()
                self.arrange(map_name, powered=False)
                gated = map_name in POWER_FLAG
                machines = self.gsc.level.get_field("gauntlet_rl_machines").to_list()
                watchers = [f for _, f, _ in self.gsc.thread_intents if f == "roguelite_power_racks"]
                self.assertEqual(len(watchers), int(gated))
                self.assertIn("bz_vend_case", self.gsc.precached_models)
                self.assertIn("bz_vend_carrier", self.gsc.precached_models)
                cases = [e for e in self.gsc.spawned_entities if e.get_field("model") == "bz_vend_case"]
                self.assertEqual(len(cases), len(machines))
                for machine, case in zip(machines, cases):
                    rack = machine.get_field("rack")
                    rest = rack.get_field("bz_rack_rest")
                    yaw = machine.get_field("yaw")
                    x, y, z = machine.get_field("origin")
                    c, s = math.cos(math.radians(yaw)), math.sin(math.radians(yaw))
                    home = (x + 15.45 * c - 12.6 * s, y + 15.45 * s + 12.6 * c, z + 48.1)
                    self.assertLess(math.dist(case.get_field("origin"), home), 0.01)
                    self.assertEqual(case.get_field("origin"), rack.get_field("origin"))
                    self.assertEqual(case.get_field("angles")[1], yaw)
                    self.assertEqual(rest.get_field("model"), rack.get_field("model"))
                    self.assertEqual(rest.get_field("origin"), case.get_field("origin"))
                    self.assertEqual(rest.get_field("angles").to_list(), case.get_field("angles").to_list())
                    self.assertTrue(rest.hidden)
                    self.assertFalse(rack.hidden)
                    self.assertEqual(rack.get_field("angles")[1], yaw + 180 * gated)
                    self.assertEqual(rack.get_field("bz_rack_busy"), gated)
                if not gated:
                    continue
                self.gsc.call(RL_MOD, "roguelite_destroy_list_hud")
                self.assertEqual(self.tick(pressed=True), "refused")
                self.assertEqual(machines[0].get_field("rack").get_field("bz_rack_pending"), 0)
                self.set_power(map_name, True)
                self.gsc.call(RL_MOD, "roguelite_power_racks")
                turns = [(r, a) for r, f, a in self.gsc.thread_intents if f == "roguelite_feed_rack"]
                self.assertEqual(len(turns), len(machines))
                for machine, (rack, args) in zip(machines, turns):
                    self.assertIs(rack, machine.get_field("rack"))
                    self.gsc.call_on(rack, RL_MOD, "roguelite_feed_rack", *args)
                    self.assertEqual(rack.get_field("angles")[1], machine.get_field("yaw"))
                    self.assertFalse(rack.get_field("bz_rack_busy"))
                    self.assertEqual(self.gsc.waits.count((rack, "rotatedone")), 3)
                    self.assertNotIn((rack, "movedone"), self.gsc.waits)
                self.assertEqual(self.gsc.station_sounds, [])

    def test_maps_gate_on_their_own_switch_flag(self) -> None:
        for map_name in self.SPOTS:
            with self.subTest(map_name):
                self.assertEqual(self.gsc.call(RL_MOD, "roguelite_power_flag", map_name), POWER_FLAG.get(map_name, ""))
                self.gsc.level.set_field("script", map_name)
                self.gsc.level.set_field("flag", GscArray())
                self.assertEqual(self.gsc.call(RL_MOD, "roguelite_machines_powered"), map_name not in POWER_FLAG)

    def test_before_power_use_refuses_at_no_charge_then_the_switch_unlocks_it(self) -> None:
        for map_name in POWER_FLAG:
            with self.subTest(map_name):
                self.setUp()
                self.arrange(map_name, powered=False)
                self.assertEqual(self.tick(pressed=False), "idle")
                self.assertEqual(self.prompt(), ("You must turn on the power first", 1))
                self.assertEqual(self.tick(pressed=True), "refused")
                self.assertEqual(self.player.get_field("score"), 20000)
                self.assertIs(self.player.get_field("bz_perks").get_item("lightweight"), UNDEFINED)
                (buy,) = _events(self.gsc, "ROGUELITE_BUY")
                self.assertEqual((buy["category"], buy["status"], buy["cost"], buy["score"]), ("perk", "no_power", "0", "20000"))
                self.assertIn((self.player, "no_cha_ching"), self.gsc.played_local_sounds)
                self.assertNotIn("PERK_APPLIED", "\n".join(self.gsc.emitted_events))
                # The real switch throws the stock flag: the next fresh press buys Tier 1.
                self.set_power(map_name, True)
                self.gsc.sim_time_ms += 800
                self.assertEqual(self.tick(pressed=False), "idle")
                self.assertEqual(self.prompt(), ("Press [{+activate}] to buy Lightweight [2500]", 1))
                self.assertEqual(self.tick(pressed=True), "bought")
                self.assertEqual(self.player.get_field("score"), 17500)

    def test_a_flag_the_map_has_not_initialized_reads_as_no_power(self) -> None:
        self.arrange("nazi_zombie_factory", powered=False)
        self.gsc.level.set_field("flag", UNDEFINED)
        self.tick(pressed=False)
        self.assertEqual(self.tick(pressed=True), "refused")
        self.assertEqual(self.player.get_field("score"), 20000)

    def test_nacht_and_shi_no_numa_machines_are_always_on(self) -> None:
        for map_name in ("nazi_zombie_prototype", "nazi_zombie_sumpf"):
            with self.subTest(map_name):
                self.setUp()
                self.arrange(map_name, powered=False)
                self.gsc.level.set_field("flag", GscArray())
                self.tick(pressed=False)
                self.assertEqual(self.prompt(), ("Press [{+activate}] to buy Lightweight [2500]", 1))
                self.assertEqual(self.tick(pressed=True), "bought")
                self.assertTrue(self.list_text().startswith("PERK MACHINES: "))

    def test_machine_list_marks_no_power_until_the_switch(self) -> None:
        self.arrange("nazi_zombie_asylum", powered=False)
        names = ", ".join(self.gsc.call(RL_MOD, "roguelite_display_name", p) for p in ("lightweight", "lucky", "ap"))
        self.assertEqual(self.list_text(), "PERK MACHINES (no power): " + names)
        self.assertIn("roguelite_watch_list_power", [f for r, f, _ in self.gsc.thread_intents if r is self.gsc.level])
        waits = []

        def driver(receiver, name, args):
            if name == "wait":
                waits.append(args)
                self.set_power("nazi_zombie_asylum", True)

        self.gsc.async_driver = driver
        perks = self.gsc.level.get_field("gauntlet_rl_spawned_perks")
        self.gsc.call(RL_MOD, "roguelite_watch_list_power", perks)
        self.assertEqual(len(waits), 1)
        self.assertEqual(self.list_text(), "PERK MACHINES: " + names)

    def test_powered_map_lists_without_the_marker_and_starts_no_watcher(self) -> None:
        self.arrange("nazi_zombie_factory", powered=True)
        self.assertTrue(self.list_text().startswith("PERK MACHINES: "))
        self.assertNotIn("roguelite_watch_list_power", " ".join(f for _, f, _ in self.gsc.thread_intents))

    def stage_info(self, prep_duration: int) -> None:
        info = GscStruct()
        info.set_field("prep_duration", prep_duration)
        self.gsc.level.set_field("gauntlet_stage_info", info)

    def run_prep_window(self, on_wait) -> list:
        waits = []

        def driver(receiver, name, args):
            if name in ("wait", "waittill"):
                waits.append((name, list(args)))
                on_wait(name, args)

        self.gsc.async_driver = driver
        try:
            self.gsc.call(RL_MOD, "roguelite_list_prep_window")
        finally:
            self.gsc.async_driver = None
        return waits

    def list_up(self) -> bool:
        return any(str(h.text).startswith("PERK MACHINES") for h in self.gsc.live_hud_elems)

    def test_the_list_shows_only_during_the_prep_phase(self) -> None:
        # #407: up through the Prep Phase, gone once it ends (one all-client element back for the round).
        self.arrange("nazi_zombie_factory", powered=True)
        self.assertIn("roguelite_list_prep_window", [f for r, f, _ in self.gsc.thread_intents if r is self.gsc.level])
        self.stage_info(45)

        def on_wait(name, args):
            self.assertTrue(self.list_up())

        waits = self.run_prep_window(on_wait)
        self.assertEqual(waits, [("waittill", ["gauntlet_prep_phase_done"])])
        self.assertFalse(self.list_up())
        self.assertIs(self.gsc.level.get_field("gauntlet_rl_list_hud"), UNDEFINED)
        self.assertEqual(_events(self.gsc, "ROGUELITE_LIST"), [{"event": "list_hidden", "reason": "prep_done"}])
        # The machines still sell after the list is gone.
        self.tick(pressed=False)
        self.assertEqual(self.tick(pressed=True), "bought")

    def test_a_stage_without_a_prep_phase_shows_the_list_for_45_seconds(self) -> None:
        self.arrange("nazi_zombie_factory", powered=True)
        self.stage_info(0)
        waits = self.run_prep_window(lambda name, args: None)
        self.assertEqual(waits, [("wait", [45])])
        self.assertFalse(self.list_up())
        self.assertEqual(_events(self.gsc, "ROGUELITE_LIST"), [{"event": "list_hidden", "reason": "no_prep"}])

    def test_prompt_cleanup_survives_the_end_of_the_machine_list(self) -> None:
        for duration, event in ((45, "gauntlet_stage_clear"), (0, "gauntlet_run_wipe")):
            with self.subTest(duration=duration, event=event):
                self.setUp()
                self.arrange("nazi_zombie_factory", powered=True)
                self.stage_info(duration)
                level = self.gsc.level
                self.assertIn((level, "roguelite_watch_hud_cleanup", [event]), self.gsc.thread_intents)
                endons = []

                def cleanup_driver(receiver, name, args):
                    if name == "endon" and receiver is level:
                        endons.append(args[0])
                    elif name == "waittill":
                        self.assertEqual((receiver, args), (level, [event]))
                        # While cleanup waits, the list expires and a player approaches a machine.
                        start = len(self.gsc.notifies)
                        self.run_prep_window(lambda name, args: None)
                        self.assertFalse(self.list_up())
                        self.assertEqual(self.tick(pressed=False), "idle")
                        self.assertEqual(self.prompt()[1], 1)
                        # WaW cancels the waiting thread on any matching endon.
                        for owner, notification in self.gsc.notifies[start:]:
                            if owner is level:
                                self.assertNotIn(notification, endons, f"{notification} cancelled {event} cleanup")

                self.gsc.async_driver = cleanup_driver
                try:
                    self.gsc.call(RL_MOD, "roguelite_watch_hud_cleanup", event)
                finally:
                    self.gsc.async_driver = None
                self.assertIsNone(self.prompt())
                self.assertEqual(level.get_field("gauntlet_rl_huds").to_list(), [])
                self.assertEqual(self.gsc.live_hud_elems, [])

    def test_the_window_waits_for_the_stage_info_before_choosing(self) -> None:
        self.arrange("nazi_zombie_factory", powered=True)
        self.assertIs(self.gsc.level.get_field("gauntlet_stage_info"), UNDEFINED)
        polls = []

        def on_wait(name, args):
            if name == "wait" and args == [0.05]:
                polls.append(args)
                if len(polls) == 3:
                    self.stage_info(45)

        waits = self.run_prep_window(on_wait)
        self.assertEqual(len(polls), 3)
        self.assertEqual(waits[-1], ("waittill", ["gauntlet_prep_phase_done"]))
        self.assertFalse(self.list_up())

    def test_a_list_taken_down_first_ends_the_window(self) -> None:
        # Stage Clear (or a Team Wipe) takes the list down during the Prep Phase: no second teardown, no event.
        self.arrange("nazi_zombie_factory", powered=True)
        self.stage_info(45)

        def on_wait(name, args):
            self.gsc.call(RL_MOD, "roguelite_destroy_list_hud")

        self.run_prep_window(on_wait)
        self.assertFalse(self.list_up())
        self.assertEqual(_events(self.gsc, "ROGUELITE_LIST"), [])

    def test_stock_machine_tier_two_keeps_its_own_power_notify(self) -> None:
        self.arrange("nazi_zombie_factory", powered=False)
        stock = self.gsc.call(RL_MOD, "roguelite_target_for_machine", self.gsc.level.get_field("gauntlet_rl_machines").to_list()[0])
        stock.set_field("stock_only_t2", True)
        stock.set_field("perk_id", "juggernog")
        stock.set_field("is_apex", False)
        self.player.give_perk("specialty_armorvest")
        self.gsc.call(RL_MOD, "roguelite_sync_stock_perks", self.player)
        self.assertTrue(self.gsc.call(RL_MOD, "roguelite_try_buy", self.player, stock, "perk_t2"))


class TestStockMachines(RogueliteCase):
    """A stock machine offers its perk's Tier 2 once the player owns the perk and it has power."""

    def setUp(self) -> None:
        self.arrange_mode("1", "1", "0", "0")

    def arrange_mode(self, gauntlet, roguelite, bz, perks) -> None:
        super().setUp()
        self.trigger = FakeEntity("vending_jugg", ent_num=80, is_player=False)
        self.trigger.set_field("script_noteworthy", "specialty_armorvest")
        # Live tracer: stock Juggernog center is 86u above the native use stand.
        self.trigger.set_field("origin", GscArray([2000.0, 2000.0, 180.0]))
        self.gsc.world_entities.setdefault(("targetname", "zombie_vending"), []).append(self.trigger)
        self.gsc.level.set_field("script", "nazi_zombie_factory")
        for key, value in (("gauntlet_enabled", gauntlet), ("gauntlet_roguelite", roguelite),
                           ("bz_enabled", bz), ("bz_perks_enabled", perks)):
            self.dvars.set(key, value)
        self.boot()
        self.player.set_field("score", 20000)
        self.player.set_field("origin", GscArray([2040.0, 2000.0, 94.0]))
        self.player.set_field("angles", GscArray([0.0, 180.0, 0.0]))

    def target(self):
        return self.gsc.call(RL_MOD, "roguelite_find_target", self.player)

    def stock(self):
        (stock,) = self.gsc.level.get_field("gauntlet_rl_stock").to_list()
        return stock

    def test_unpowered_or_unowned_stock_machine_offers_nothing(self) -> None:
        self.assertEqual(self.stock().get_field("specialty"), "specialty_armorvest")
        self.player.give_perk("specialty_armorvest")
        self.assertIs(self.target(), UNDEFINED)  # no power yet
        self.stock().set_field("powered", True)
        self.player.clear_perks()
        self.assertIs(self.target(), UNDEFINED)  # powered, but Juggernog not owned

    def test_stock_tier_two_rules_for_each_tiered_mode_and_classic(self) -> None:
        for gauntlet, roguelite, bz, perks, tiered in (
            ("0", "0", "0", "0", False),
            ("0", "1", "0", "1", False),
            ("0", "0", "1", "1", True),
            ("1", "0", "0", "0", True),
            ("1", "1", "0", "0", True),
        ):
            with self.subTest(gauntlet=gauntlet, roguelite=roguelite, bz=bz, perks=perks):
                self.arrange_mode(gauntlet, roguelite, bz, perks)
                self.player.use_pressed = False
                if tiered:
                    self.stock().set_field("powered", True)
                    # Powered, but Tier 1 not owned.
                    self.assertEqual(self.gsc.call(RL_MOD, "roguelite_watch_tick", self.player), "none")
                    self.stock().set_field("powered", False)
                    # Only Roguelite spawns rolled perk machines.
                    machines = self.gsc.level.get_field("gauntlet_rl_machines").to_list()
                    self.assertEqual(len(machines), 3 if roguelite == "1" else 0)
                else:
                    self.assertIs(self.gsc.level.get_field("gauntlet_rl_stock"), UNDEFINED)
                self.player.give_perk("specialty_armorvest")
                self.assertEqual(self.gsc.call(RL_MOD, "roguelite_watch_tick", self.player), "none")
                if tiered:
                    self.stock().set_field("powered", True)
                self.assertEqual(self.gsc.call(RL_MOD, "roguelite_watch_tick", self.player), "idle" if tiered else "none")
                self.player.use_pressed = True
                self.assertEqual(self.gsc.call(RL_MOD, "roguelite_watch_tick", self.player), "bought" if tiered else "none")
                self.assertEqual(self.player.get_field("score"), 15000 if tiered else 20000)

    def test_stock_elevated_trigger_uses_center_and_horizontal_distance(self) -> None:
        self.stock().set_field("powered", True)
        self.player.give_perk("specialty_armorvest")
        traces = []
        def trace(start, end):
            traces.append(tuple(end))
            return {"fraction": 0.7, "position": (2012.0, 2000.0, 168.0)}
        self.gsc.bullet_trace_fn = trace
        self.assertIsNot(self.target(), UNDEFINED)
        self.assertIn((2000.0, 2000.0, 180.0), traces)
        self.gsc.bullet_trace_fn = lambda start, end: {"fraction": 0.1, "position": start}
        self.assertIs(self.target(), UNDEFINED)
        self.gsc.bullet_trace_fn = lambda start, end: {"fraction": 1.0, "position": end}
        self.player.set_field("origin", GscArray([2070.0, 2000.0, 94.0]))
        self.assertIs(self.target(), UNDEFINED)
        self.player.set_field("origin", GscArray([2040.0, 2000.0, 0.0]))
        self.assertIs(self.target(), UNDEFINED)

    def test_powered_owned_stock_machine_sells_only_tier_two(self) -> None:
        self.stock().set_field("powered", True)
        self.player.give_perk("specialty_armorvest")
        target = self.target()
        self.assertEqual((target.get_field("perk_id"), target.get_field("stock_only_t2"), target.get_field("machine_id")),
                         ("juggernog", True, "stock"))
        self.player.use_pressed = False
        self.gsc.call(RL_MOD, "roguelite_watch_tick", self.player)
        self.assertEqual(self.player.get_field("gauntlet_rl_prompt").text, "Press [{+activate}] for Juggernog II [5000]")
        self.player.use_pressed = True
        self.assertEqual(self.gsc.call(RL_MOD, "roguelite_watch_tick", self.player), "bought")
        self.assertEqual(self.player.get_field("score"), 15000)
        self.player.use_pressed = False
        self.gsc.sim_time_ms += 800
        # Der Riese: the Juggernog bottle first (#394), then Juggernog II is owned.
        self.assertEqual(self.finish_drinks(), 1)
        self.assertEqual(self.player.weapons, set())
        self.assertTrue(self.player.get_field("bz_perks_t2").get_item("juggernog"))
        self.assertEqual(_events(self.gsc, "PERK_DRINK")[0]["bottle"], "zombie_perk_bottle_jugg")
        # Juggernog II owned: the stock machine offers nothing more.
        self.assertEqual(self.gsc.call(RL_MOD, "roguelite_watch_tick", self.player), "none")


# #394: the stock machines' colours (hue in degrees) behind the four stock perk bottles.
STOCK_BOTTLE_HUES = {
    "zombie_perk_bottle_jugg": 0.0,        # Juggernog red
    "zombie_perk_bottle_sleight": 125.0,   # Speed Cola green
    "zombie_perk_bottle_doubletap": 38.0,  # Double Tap amber
    "zombie_perk_bottle_revive": 205.0,    # Quick Revive pale blue
}
STOCK_PERK_BOTTLES = {
    "juggernog": "zombie_perk_bottle_jugg",
    "speed_cola": "zombie_perk_bottle_sleight",
    "double_tap": "zombie_perk_bottle_doubletap",
    "quick_revive": "zombie_perk_bottle_revive",
}
BOTTLE_MAPS = ("nazi_zombie_asylum", "nazi_zombie_sumpf", "nazi_zombie_factory")


def _nearest_hue_bottle(rgb) -> str:
    import colorsys

    hue = colorsys.rgb_to_hsv(*(c / 255.0 for c in rgb))[0] * 360.0

    def dist(bottle: str) -> float:
        d = abs(hue - STOCK_BOTTLE_HUES[bottle]) % 360.0
        return min(d, 360.0 - d)

    return min(STOCK_BOTTLE_HUES, key=dist)


class TestPerkDrinkTable(RogueliteCase):
    """#394: which stock bottle each perk drinks, and only on the three maps that load the bottles."""

    def bottle(self, perk: str, map_name: str) -> str:
        return self.gsc.call(RULES_MOD, "bz_get_perk_bottle", perk, map_name)

    def test_each_mod_perk_drinks_the_stock_bottle_nearest_its_machine_paint(self) -> None:
        import bz_vending_reskin

        paint = {spec.perk_id: spec.rgb for spec in bz_vending_reskin.VENDING_MACHINE_SPECS}
        for perk in POOL:
            for map_name in BOTTLE_MAPS:
                with self.subTest(perk=perk, map=map_name):
                    self.assertEqual(self.bottle(perk, map_name), _nearest_hue_bottle(paint[perk]))
        # The operator-facing table (Zombie Gauntlet ADR-0004 and the guide) as shipped.
        self.assertEqual(
            {perk: self.bottle(perk, "nazi_zombie_factory").removeprefix("zombie_perk_bottle_") for perk in POOL},
            {"staminup": "doubletap", "mule_kick": "sleight", "ap": "revive", "lightweight": "revive",
             "brawler": "doubletap", "double_ammo": "revive", "lightweight_heavy": "revive",
             "second_chance": "jugg", "blast_shield": "revive", "grenadier": "doubletap", "lucky": "doubletap"},
        )

    def test_stock_perks_and_their_tier_two_drink_their_own_bottle(self) -> None:
        for perk, bottle in STOCK_PERK_BOTTLES.items():
            for map_name in BOTTLE_MAPS:
                with self.subTest(perk=perk, map=map_name):
                    self.assertEqual(self.bottle(perk.upper(), map_name.upper()), bottle)

    def test_nacht_and_any_other_map_or_id_have_no_bottle(self) -> None:
        for perk in [*POOL, *STOCK_PERK_BOTTLES]:
            for map_name in ("nazi_zombie_prototype", "", "nazi_zombie_theater"):
                with self.subTest(perk=perk, map=map_name):
                    self.assertEqual(self.bottle(perk, map_name), "")
        self.assertEqual(self.bottle("not_a_perk", "nazi_zombie_factory"), "")
        self.gsc.level.set_field("script", "nazi_zombie_prototype")
        self.assertEqual(self.gsc.call(RL_MOD, "roguelite_drink_bottle", "juggernog"), "")

    def test_no_script_names_a_bottle_where_the_build_audit_or_nacht_could_reach_it(self) -> None:
        bottle_call = re.compile(r'(?i)\b(?:GiveWeapon|SwitchToWeapon|TakeWeapon|PrecacheItem)\s*\(\s*"zombie_perk_bottle_')
        for path in sorted((MOD_ROOT / "maps").glob("*.gsc")):
            with self.subTest(path.name):
                self.assertNotRegex(path.read_text(encoding="latin1"), bottle_call)
        rules = (MOD_ROOT / "maps" / "_bz_rules.gsc").read_text(encoding="latin1")
        body = re.search(r"(?ms)^bz_get_perk_bottle\( perk_id, map_name \)\n\{\n(.*?)^\}", rules).group(1)
        guard = body.index('m == "nazi_zombie_asylum" || m == "nazi_zombie_sumpf" || m == "nazi_zombie_factory"')
        self.assertLess(guard, body.index("zombie_perk_bottle_"))
        outside = rules.replace(body, "")
        self.assertNotIn('"zombie_perk_bottle_', outside)


class TestPerkDrink(RogueliteCase):
    """#394: a buy on Verruckt, Shi No Numa or Der Riese plays the stock drink, then applies the perk."""

    SPOTS = {
        "nazi_zombie_prototype": "n_spawn_west,n_help_west,n_upstairs_south",
        "nazi_zombie_asylum": "a_north_spawn,a_upstairs_north,a_upstairs_south",
        "nazi_zombie_sumpf": "s_hut_ground,s_porch,s_doctor_hut",
        "nazi_zombie_factory": "f_courtyard,f_garage,f_thompson_room",
    }
    LOCKS = ("allow_lean", "allow_ads", "allow_sprint", "allow_prone", "allow_melee", "offhand_enabled", "weapon_cycling_enabled")

    def arrange(self, map_name: str, perks: str = "lightweight,lucky,ap") -> None:
        self.roguelite_on(map_name)
        self.dvars.set("gauntlet_test_roguelite_perks", perks)
        self.dvars.set("gauntlet_test_roguelite_spots", self.SPOTS[map_name])
        self.boot()
        self.player.set_field("score", 20000)
        # Mule Kick's third gun in hand: a Wonder Weapon.
        for gun in ("thompson", "kar98k", "ray_gun"):
            self.player.give_weapon(gun)
        self.player.current_weapon = "ray_gun"

    def buy(self, perk: str) -> bool:
        return TestMachinesInMatch._buy(self, perk)

    _machine = TestMachinesInMatch._machine

    def test_nacht_purchases_share_one_drive_and_each_advance_one_tray(self) -> None:
        self.arrange("nazi_zombie_prototype")
        rack = self._machine("lightweight").get_field("rack")
        self.assertTrue(self.buy("lightweight"))
        self.assertTrue(self.buy("lightweight"))
        self.assertFalse(self.buy("lightweight"))
        self.assertEqual(rack.get_field("bz_rack_pending"), 2)
        self.assertEqual(self.gsc.station_sounds, [])
        [(receiver, args)] = [(r, a) for r, f, a in self.gsc.thread_intents if f == "roguelite_feed_rack"]
        self.assertIs(rack, receiver)
        self.gsc.call_on(rack, RL_MOD, "roguelite_feed_rack", *args)
        self.assertEqual(self.gsc.waits.count((rack, "movedone")), 6)
        # Two accepted purchases and one refusal. Each impact comes from
        # the bottom of the stroke, before the spring pulls the tray back.
        self.assertEqual([alias for alias, _ in self.gsc.station_sounds], ["bz_station_clink"] * 2)
        x, y, z = rack.get_field("bz_home")
        for _, pos in self.gsc.station_sounds:
            self.assertLess(math.dist(pos, (x, y, z - 7.8)), 0.01)
        self.assertEqual(rack.get_field("bz_rack_pending"), 0)
        self.assertFalse(rack.get_field("bz_rack_busy"))
        self.assertEqual(rack.get_field("origin"), rack.get_field("bz_home"))

    def test_rack_rewinds_out_of_sight_even_with_a_second_sale_during_the_reset(self) -> None:
        self.arrange("nazi_zombie_prototype")
        rack = self._machine("lightweight").get_field("rack")
        rest = rack.get_field("bz_rack_rest")
        self.assertTrue(self.buy("lightweight"))
        parts = len(self.gsc.spawned_entities)
        phases = []

        def observe(receiver, name, args):
            if receiver is not rack or name not in ("wait", "waittill"):
                return
            # A client blends a change of origin across consecutive snapshots.
            # Only the stationary copy may be visible while the drive rewinds.
            self.assertNotEqual(rack.hidden, rest.hidden)
            self.assertTrue(rack.get_field("bz_rack_busy"))
            if name == "waittill":
                self.assertEqual(args, ["movedone"])
                self.assertFalse(rack.hidden)
                phases.append("travel")
            else:
                self.assertTrue(rack.hidden)
                self.assertGreaterEqual(args[0], 0.1)
                self.assertEqual(rack.get_field("origin"), rest.get_field("origin"))
                if "reset" not in phases:
                    self.gsc.call(RL_MOD, "roguelite_vend", rack)
                phases.append("reset")

        self.gsc.async_driver = observe
        try:
            self.gsc.call_on(rack, RL_MOD, "roguelite_feed_rack", False)
        finally:
            self.gsc.async_driver = None
        self.assertEqual(phases, ["travel", "travel", "travel", "reset"] * 2)
        self.assertEqual(len(self.gsc.spawned_entities), parts)
        self.assertEqual([f for _, f, _ in self.gsc.thread_intents].count("roguelite_feed_rack"), 1)
        self.assertEqual(rack.get_field("bz_rack_pending"), 0)
        self.assertFalse(rack.get_field("bz_rack_busy"))
        self.assertFalse(rack.hidden)
        self.assertTrue(rest.hidden)

    def drive(self, on_bottle) -> list[dict]:
        """Async driver: each wait while the bottle is held calls on_bottle(player) once and snapshots the hands."""
        seen: list[dict] = []

        def driver(receiver, name, args):
            player = self.player
            held = [w for w in player.weapons if w.startswith("zombie_perk_bottle_")]
            if name == "wait" and held and not seen:
                seen.append({"current": player.current_weapon, "held": held[0],
                             **{k: player.get_field(k) for k in self.LOCKS}})
                on_bottle(player)
            return ()

        self.gsc.async_driver = driver
        return seen

    def test_the_drink_holds_the_perk_then_applies_it_and_returns_the_exact_gun_on_every_bottle_map(self) -> None:
        for map_name in BOTTLE_MAPS:
            with self.subTest(map_name):
                self.setUp()
                self.arrange(map_name)
                self.assertTrue(self.buy("lightweight"))
                self.assertEqual(self.player.get_field("score"), 17500)
                # Paid, but nothing of the perk works until the bottle is drunk.
                self.assertIs(self.player.get_field("bz_perks").get_item("lightweight"), UNDEFINED)
                self.assertNotIn("PERK_APPLIED", "\n".join(self.gsc.emitted_events))
                self.assertNotIn("blur_calls", self.player.__dict__)
                self.assertIn((self.player, "cha_ching"), self.gsc.played_local_sounds)
                rack = self._machine("lightweight").get_field("rack")
                self.assertEqual(rack.get_field("bz_rack_pending"), 0)
                # No other buy while drinking: another machine, or the Perk Station.
                self.assertFalse(self.buy("ap"))
                self.assertEqual(_events(self.gsc, "ROGUELITE_BUY")[-1]["status"], "unavailable")
                self.assertTrue(self.gsc.call(STATIONS_MOD, "bz_stations_is_drinking_perk", self.player))

                seen = self.drive(lambda p: p.set_field("bz_drink_raised", True))  # the bottle's raise completes
                self.assertEqual(self.finish_drinks(), 1)
                self.assertIn((self.player, ("bz_drink_over", True)), self.gsc.notify_intents)
                self.assertEqual(rack.get_field("bz_rack_pending"), 1)
                self.assertEqual(seen[0]["current"], "zombie_perk_bottle_revive")
                self.assertEqual([seen[0][k] for k in self.LOCKS], [False] * len(self.LOCKS))
                # Back to the Wonder Weapon, every gun kept, the bottle gone, the hands unlocked.
                self.assertEqual(self.player.current_weapon, "ray_gun")
                self.assertEqual(self.player.weapons, {"thompson", "kar98k", "ray_gun"})
                self.assertEqual([self.player.get_field(k) for k in self.LOCKS], [True] * len(self.LOCKS))
                self.assertIs(self.player.get_field("is_drinking"), UNDEFINED)
                self.assertIs(self.player.get_field("bz_drink"), UNDEFINED)
                self.assertTrue(self.player.get_field("bz_perks").get_item("lightweight"))
                self.assertIn("PERK_APPLIED", "\n".join(self.gsc.emitted_events))
                self.assertEqual(self.player.blur_calls[0], (4.0, 0.1))
                drink = _events(self.gsc, "PERK_DRINK")
                self.assertEqual([(d["perk"], d["bottle"], d["result"], d["cost"]) for d in drink],
                                 [("lightweight", "zombie_perk_bottle_revive", "applied", "2500")])
                self.assertEqual(self.player.get_field("score"), 17500)

    def test_tier_two_and_apex_hold_their_own_flags_until_the_drink_ends(self) -> None:
        self.arrange("nazi_zombie_asylum", "lightweight,second_chance,ap")
        self.assertTrue(self.buy("ap"))
        self.finish_drinks()
        self.assertTrue(self.buy("ap"))
        self.assertIs(self.player.get_field("bz_perks_t2").get_item("ap"), UNDEFINED)
        self.assertTrue(self.player.get_field("bz_perks").get_item("ap"))  # Tier 1 is kept
        self.finish_drinks()
        self.assertTrue(self.player.get_field("bz_perks_t2").get_item("ap"))
        self.assertTrue(self.buy("second_chance"))
        self.assertIs(self.player.get_field("bz_apex_perks").get_item("second_chance"), UNDEFINED)
        self.assertFalse(self.player.get_field("bz_second_chance_ready"))
        self.finish_drinks()
        self.assertTrue(self.player.get_field("bz_apex_perks").get_item("second_chance"))
        self.assertTrue(self.player.get_field("bz_second_chance_ready"))
        self.assertEqual([(d["category"], d["bottle"]) for d in _events(self.gsc, "PERK_DRINK")],
                         [("perk", "zombie_perk_bottle_revive"), ("perk_t2", "zombie_perk_bottle_revive"),
                          ("apex", "zombie_perk_bottle_jugg")])

    def test_a_down_mid_drink_takes_the_bottle_applies_nothing_and_refunds(self) -> None:
        self.arrange("nazi_zombie_sumpf")
        self.assertTrue(self.buy("lightweight"))

        def last_stand(player) -> None:
            # Stock Last Stand: snapshot the guns (it forgets the gun of a drinking player), take them all,
            # then the pistol.
            player.set_field("weaponInventory", GscArray(sorted(player.weapons)))
            player.set_field("lastActiveWeapon", "none")
            player.weapons.clear()
            player.give_weapon("colt", make_current=True)
            player.set_field("revivetrigger", FakeEntity("revive_trigger", ent_num=90, is_player=False))

        self.drive(last_stand)
        self.finish_drinks()
        self.assertEqual(self.player.get_field("score"), 20000)
        self.assertIs(self.player.get_field("bz_perks").get_item("lightweight"), UNDEFINED)
        self.assertNotIn("PERK_APPLIED", "\n".join(self.gsc.emitted_events))
        # Last Stand keeps its pistol in hand; a revive returns the exact gun.
        self.assertEqual((self.player.current_weapon, self.player.weapons), ("colt", {"colt"}))
        self.assertEqual(self.player.get_field("lastActiveWeapon"), "ray_gun")
        self.assertIn((self.player, ("bz_drink_over", False)), self.gsc.notify_intents)
        self.assertNotIn("roguelite_feed_rack", [f for _, f, _ in self.gsc.thread_intents])
        self.assertEqual([self.player.get_field(k) for k in self.LOCKS], [True] * len(self.LOCKS))
        self.assertEqual([(d["result"], d["cost"], d["score"]) for d in _events(self.gsc, "PERK_DRINK")],
                         [("refunded", "2500", "20000")])

    def test_stage_clear_mid_drink_applies_the_perk_before_the_stage_is_saved(self) -> None:
        self.arrange("nazi_zombie_factory")
        self.assertTrue(self.buy("lightweight"))
        watchers = [args for _, fn, args in self.gsc.thread_intents if fn.lower() == "roguelite_drink_watch_stage_clear"]
        self.assertEqual(len(watchers), 1)
        self.gsc.call_on(self.player, RL_MOD, "roguelite_drink_watch_stage_clear", *watchers[0])
        self.assertTrue(self.player.get_field("bz_perks").get_item("lightweight"))
        self.finish_drinks()  # the drink still ends, and applies nothing twice
        self.assertEqual(self.player.current_weapon, "ray_gun")
        self.assertEqual([d["result"] for d in _events(self.gsc, "PERK_DRINK")], ["stage_clear"])
        self.assertNotIn("roguelite_feed_rack", [f for _, f, _ in self.gsc.thread_intents])

    def test_down_mid_drink_still_refunds_if_stage_clear_or_instant_revive_beats_the_poll(self):
        for stage_clear in (False, True):
            with self.subTest(stage_clear=stage_clear):
                self.setUp()
                self.arrange("nazi_zombie_factory")
                self.assertTrue(self.buy("lightweight"))

                def interrupt(player):
                    # The next 50 ms tick may see an already revived player.
                    self.gsc.call(BZ_HOOKS_MOD, "bz_on_player_downed", player)
                    if stage_clear:
                        drink = player.get_field("bz_drink")
                        self.gsc.call_on(player, RL_MOD, "roguelite_drink_watch_stage_clear", drink)
                        self.assertEqual(player.get_field("score"), 20000)
                    player.set_field("bz_drink_raised", True)

                self.drive(interrupt)
                self.finish_drinks()
                self.assertEqual(self.player.get_field("score"), 20000)
                self.assertFalse(self.player.get_field("bz_perks").get_item("lightweight"))
                self.assertEqual([d["result"] for d in _events(self.gsc, "PERK_DRINK")], ["refunded"])

    def test_the_gun_to_return_to(self) -> None:
        self.arrange("nazi_zombie_factory")
        back = lambda gun: self.gsc.call(RL_MOD, "roguelite_drink_return_weapon", self.player, gun)  # noqa: E731
        self.assertEqual(back("ray_gun"), "ray_gun")  # Wonder Weapon / Mule Kick's third gun
        for gun in ("none", "mine_bouncing_betty", "zombie_knuckle_crack", "syrette", "zombie_perk_bottle_jugg", "m1garand"):
            with self.subTest(gun):
                self.assertEqual(back(gun), "kar98k")  # the first primary
        # A Melee Slot loan (War Club swing) is handed back through the stock handoff pointer first.
        handoff = []
        self.gsc.level.set_field("bz_laststand_fn", self.gsc.register_py_callback(
            "handoff", lambda _recv, event, player, cur: (handoff.append((event, cur)), "thompson")[1]))
        self.player.give_weapon("bz_war_club")
        self.player.current_weapon = "bz_war_club"
        self.assertTrue(self.buy("lightweight"))
        self.drive(lambda p: p.set_field("bz_drink_raised", True))
        self.finish_drinks()
        self.assertEqual(handoff, [("weapon_handoff", "bz_war_club")])
        self.assertEqual(self.player.current_weapon, "thompson")

    def test_nacht_keeps_cha_ching_and_the_blur_with_no_drink(self) -> None:
        self.arrange("nazi_zombie_prototype")
        self.assertTrue(self.buy("lightweight"))
        self.assertEqual(self.finish_drinks(), 0)
        self.assertTrue(self.player.get_field("bz_perks").get_item("lightweight"))
        self.assertEqual(self.player.blur_calls[0], (4.0, 0.1))
        self.assertIn((self.player, "cha_ching"), self.gsc.played_local_sounds)
        self.assertEqual((self.player.current_weapon, self.player.weapons), ("ray_gun", {"thompson", "kar98k", "ray_gun"}))
        self.assertEqual(_events(self.gsc, "PERK_DRINK"), [])

    def station_ui(self, response: str):
        return self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response_from_ui", self.player, "bz_station_perks", response)

    def at_perk_station(self, map_name: str) -> None:
        """Plain Zombie Gauntlet (the Perk Station sells), the player at the Station with its menu open."""
        self.roguelite_on(map_name)
        self.dvars.set("gauntlet_roguelite", "0")
        self.boot()
        self.player.set_field("score", 20000)
        for gun in ("thompson", "kar98k", "ray_gun"):
            self.player.give_weapon(gun)
        self.player.current_weapon = "ray_gun"
        o = self.gsc.level.get_field("bz_stations")["perks"].get_field("origin")
        self.player.set_field("origin", GscArray([o[0] + 40, o[1], o[2]]))
        self.player.set_field("angles", GscArray([0, 180, 0]))
        self.assertTrue(self.gsc.call(STATIONS_MOD, "bz_stations_open_for_player", self.player, "perks", "ui"))

    def test_the_perk_station_drinks_too_and_closes_its_menu(self) -> None:
        for map_name, drinks in (("nazi_zombie_factory", True), ("nazi_zombie_prototype", False)):
            with self.subTest(map_name):
                self.setUp()
                self.at_perk_station(map_name)
                self.assertTrue(self.station_ui("buy_perk:staminup"))
                self.assertEqual(self.player.get_field("score"), 18000)
                self.assertEqual(self.player.closed_menus, 1 if drinks else 0)
                self.assertEqual(self.player.get_field("bz_perks").get_item("staminup"), UNDEFINED if drinks else True)
                closes = [e for e in self.gsc.emitted_events if "|STATION_CLOSE|" in e]
                self.assertEqual(closes, [f"BZ_EVENT|STATION_CLOSE|player=HostPlayer;menu=bz_station_perks;reason=drink"] if drinks else [])
                if not drinks:
                    continue
                # The menu itself must stay closed until the bottle is drunk.
                self.assertFalse(self.gsc.call(STATIONS_MOD, "bz_stations_open_for_player", self.player, "perks", "ui"))
                self.station_ui("buy_apex:lucky")
                self.assertEqual(self.player.get_field("score"), 18000)
                self.drive(lambda p: p.set_field("bz_drink_raised", True))
                self.assertEqual(self.finish_drinks(), 1)
                self.assertTrue(self.player.get_field("bz_perks").get_item("staminup"))
                self.assertEqual(self.player.current_weapon, "ray_gun")
                self.assertTrue(self.gsc.call(STATIONS_MOD, "bz_stations_open_for_player", self.player, "perks", "ui"))
                self.assertEqual([(d["perk"], d["bottle"]) for d in _events(self.gsc, "PERK_DRINK")],
                                 [("staminup", "zombie_perk_bottle_doubletap")])

    def test_scripted_station_buys_apply_at_once(self) -> None:
        # The selftest and harness arrangements buy through the API entry point (source=api): no drink.
        self.at_perk_station("nazi_zombie_factory")
        self.gsc.call(STATIONS_MOD, "bz_stations_on_menu_response", self.player, "bz_station_perks", "buy_perk:staminup")
        self.gsc.call(STATIONS_MOD, "bz_stations_on_menu_response", self.player, "bz_station_perks", "buy_t2:staminup")
        self.assertTrue(self.player.get_field("bz_perks_t2").get_item("staminup"))
        self.assertEqual((self.player.get_field("score"), self.player.closed_menus), (14000, 0))
        self.assertEqual(self.finish_drinks(), 0)


class TestStageRoundTrip(RogueliteCase):
    def test_stage_clear_saves_the_roll_and_the_next_map_rolls_around_it(self) -> None:
        self.roguelite_on("nazi_zombie_prototype")
        self.boot()
        first = self.gsc.level.get_field("gauntlet_rl_spawned_perks").to_list()
        self.assertEqual(len(first), 3)
        saver = [t for t in self.gsc._threads if "roguelite_save_roll_on_stage_clear" in t[1]]
        self.assertEqual(len(saver), 1)
        # The saver thread waits for gauntlet_stage_clear, then writes the Run ledger.
        self.gsc.call(RL_MOD, "roguelite_save_roll_on_stage_clear", "nazi_zombie_prototype", GscArray(first))
        self.assertEqual(self.dvars.get("gauntlet_roguelite_last"), "map=nazi_zombie_prototype;perks=" + ",".join(first))
        for _ in range(15):
            nxt = StationHudRuntime(MOD_ROOT, self.dvars)
            nxt.bullet_trace_fn = _map_trace
            nxt.players.append(FakeEntity("HostPlayer", ent_num=0))
            nxt.level.set_field("script", "nazi_zombie_asylum")
            nxt.call(RL_MOD, "roguelite_pre_init")
            nxt.call(BZ_HOOKS_MOD, "bz_pre_init")
            nxt.call(BZ_HOOKS_MOD, "bz_init")
            (roll,) = _events(nxt, "ROGUELITE_PERKS")
            self.assertEqual(roll["previous"].split(","), first)
            self.assertFalse(set(roll["perks"].split(",")) & set(first), (roll, first))
        # A new Run clears the ledger.
        self.gsc.call("maps\\_gauntlet_state", "clear_run_state")
        self.assertEqual(self.dvars.get("gauntlet_roguelite_last"), "")


class TestForgedPerkRows(RogueliteCase):
    def test_no_station_menu_sells_perks_in_roguelite(self) -> None:
        self.roguelite_on("nazi_zombie_factory")
        self.boot()
        self.player.set_field("score", 20000)
        for menu, resp in (("bz_station_class", "buy_perk:mule_kick"), ("bz_station_arsenal", "buy_t2:lightweight"),
                           ("bz_station_pap", "buy_apex:grenadier"), ("bz_station_perks", "buy_apex:lucky")):
            with self.subTest(menu=menu, resp=resp):
                self.gsc.call(STATIONS_MOD, "bz_stations_on_menu_response", self.player, menu, resp)
        self.assertEqual(self.player.get_field("score"), 20000)
        statuses = [line.split("status=")[1].split(";")[0] for line in self.gsc.emitted_events if "STATION_PURCHASE" in line]
        # Another station's menu refuses perk rows as a menu mismatch (ADR-0011's per-menu rows); the
        # Perk Station's own menu refuses them because the station is closed in Roguelite.
        self.assertEqual(statuses, ["menu_mismatch"] * 3 + ["station_closed"])
        # Control: in plain Zombie Gauntlet the Perk Station's own row still sells.
        self.dvars.set("gauntlet_roguelite", "0")
        self.gsc.call(STATIONS_MOD, "bz_stations_on_menu_response", self.player, "bz_station_perks", "buy_apex:lucky")
        self.assertEqual(self.player.get_field("score"), 10000)


ROGUELITE_GATES = dict.fromkeys(GATES, "1") | {"gauntlet_enabled": "1", "gauntlet_roguelite": "1"}


class TestMenus(MenuSession):
    START_MAPS = tuple(f"nazi_zombie_{m}" for m in ("prototype", "asylum", "sumpf", "factory"))
    """Every place a mode is picked: Roguelite sets both gates; every other choice clears it."""

    def gates(self, menus) -> dict[str, str]:
        return {g: menus.dvars.get(g) for g in ROGUELITE_GATES}

    def test_solo_roguelite_buttons_start_a_roguelite_run_on_any_map(self) -> None:
        for menu, (leak, dvars), start in product(("main.menu", "levels.menu"), LEAKS.items(), self.START_MAPS):
            with self.subTest(menu=menu, leak=leak, start=start):
                menus = self.session(**(dvars | {"gauntlet_roguelite_last": "map=nazi_zombie_sumpf;perks=lucky"}))
                menus.button(menu, "GAUNTLET ROGUELITE")
                self.assertEqual(menus.maps, [])
                menus.choose_start_map(start)
                self.assertEqual(self.gates(menus), ROGUELITE_GATES)
                self.assertEqual(menus.maps, [start])
                self.assertEqual(menus.dvars.get("gauntlet_roguelite_last"), "")

    def test_every_other_solo_entry_clears_a_stale_roguelite_flag(self) -> None:
        buttons = (("main.menu", "ZOMBIE GAUNTLET"), ("levels.menu", "ZOMBIE GAUNTLET"), ("main.menu", "ENHANCED MODE"),
                   ("levels.menu", "ENHANCED: NACHT"))
        for menu, label in buttons:
            with self.subTest(button=label, menu=menu):
                menus = self.session(**ROGUELITE_GATES)
                menus.button(menu, label)
                if label == "ZOMBIE GAUNTLET":
                    menus.choose_start_map("nazi_zombie_factory")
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

    def test_coop_setup_clears_a_stale_roguelite_flag_without_gauntlet(self) -> None:
        stale = dict.fromkeys(GATES, "1") | {"gauntlet_enabled": "0", "gauntlet_roguelite": "1"}
        menus = self.session(**stale)
        menus.open_coop_setup()
        self.assertEqual((menus.dvars.get("waw_game_mode"), menus.dvars.get("gauntlet_roguelite")), ("1", "0"))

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
            if spec.perk_id != vending.GENERIC_PERK_ID:
                self.assertIsNotNone(spec.icon, spec.perk_id)
                self.assertEqual(len(vending.render_named_hud_icon(spec.icon, 16)), 16 * 16 * 4)
        self.assertEqual(len(vending.VENDING_XMODELS), 12)
        self.assertEqual(len(vending.VENDING_MATERIALS), 36)

    def test_machine_label_rows_clear_each_other_and_the_coin_slot(self) -> None:
        import bz_vending_reskin as vending

        size = 512
        for spec in vending.VENDING_MACHINE_SPECS:
            with self.subTest(machine=spec.perk_id):
                blank = bytearray([255]) * (size * size * 4)
                px = vending.compose_body(blank, size, spec, mask=[])
                # Separate the letters from the continuous enamel backing.
                stride = size * 4
                cutoff = int(0.39 * size) * stride
                self.assertEqual(px[cutoff:], blank[cutoff:])
                vending._enamel_plate(blank, size, spec)
                self.assertLess(blank[(int(size * 0.32) * size + int(size * 0.67)) * 4], 200)
                rows = [px[i:i + stride] != blank[i:i + stride] for i in range(0, len(px), stride)]
                starts = sum(lit and not rows[y - 1] for y, lit in enumerate(rows))
                self.assertEqual(starts, len(spec.lines))
                self.assertFalse(any(rows[int(0.39 * size):]))

    def test_texture_cache_digest_covers_the_stock_images(self) -> None:
        import zipfile

        import build_mod

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "main").mkdir()

            def iwd(body: bytes) -> None:
                with zipfile.ZipFile(root / "main" / "iw_00.iwd", "w") as zf:
                    zf.writestr("images/zombie_vending_sleight_c.iwi", body)
                    zf.writestr("images/zombie_vending_sleight_logo_c.iwi", b"logo")

            iwd(b"body-1")
            first = build_mod._vending_source_digest(b"xmodel", root)
            self.assertEqual(first, build_mod._vending_source_digest(b"xmodel", root))
            iwd(b"body-2")
            second = build_mod._vending_source_digest(b"xmodel", root)
            self.assertNotEqual(first, second)
            self.assertNotEqual(second, build_mod._vending_source_digest(b"xmodel-2", root))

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
