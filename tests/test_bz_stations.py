"""Offline TDD contract tests for P1-T3 (#14): Physical In-World Stations & Clickable .menu Shop Popups.

Tests observable behavior across the three core seams:
  1. 4-map Station coordinate registry, floor-snap, Classic/Feature-Gate spawn isolation & cleanup.
  2. Per-player UI dvar sync, Co-op isolation, server-side scriptMenuResponse validation, and
     the shared `"item_purchased"` hook dispatch for Chunk 3 modules (T4/T5/T6).
  3. Clickable WaW 1.7 `.menu` popup syntax, ASCII/brace validation, mod.csv/patch_menus.txt
     registration, zero FX/model bloat, and WaW 1.7 GSC compliance.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
import re
import sys
from typing import Any
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
MOD_ROOT = REPO_ROOT / "mod"
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from tests.waw_sim.domains.stations import StationHudRuntime
from tests.gsc_runtime import (  # noqa: E402
    FakeDvarStore,
    GscArray,
    GscStruct,
    UNDEFINED,
    tokenize,
)
from tests.test_bz_hooks_and_build import (  # noqa: E402
    BZ_HOOKS_MOD,
    BzGscRuntime,
    FakeEntity,
    _ast_contains_method_call,
)

BZ_STATIONS_MOD = "maps\\_bz_stations"
BZ_STATIONS_PATH = MOD_ROOT / "maps" / "_bz_stations.gsc"
BZ_HOOKS_PATH = MOD_ROOT / "maps" / "_bz_hooks.gsc"

from tests.placement_clearance import VENDING_HALF_EXTENTS, assert_barricade_clearance, edge_distance  # noqa: E402

STOCK_MAPS = (
    "nazi_zombie_factory",
    "nazi_zombie_prototype",
    "nazi_zombie_asylum",
    "nazi_zombie_sumpf",
)
EXPECTED_STATION_IDS = ("perks", "class", "arsenal", "pap")
STATION_PARTS = {
    "perks": ("needle", "slide", "pilot", "dust", "dust_far", "sleeves", "tap", "stream", "sill"),
    "class": ("needle", "slide", "pilot", "seal", "reader", "sill"),
    "arsenal": ("crank", "pilot", "screen", "till", "sill"),
    "pap": ("lower_roller", "upper_roller", "slide", "pilot", "jaw_left", "jaw_right", "flywheel", "sill"),
}
EXPECTED_FACTORY_STATION_IDS = ("perks", "class", "arsenal")
EXPECTED_STATION_IDS_BY_MAP = {
    "nazi_zombie_factory": EXPECTED_FACTORY_STATION_IDS,
}
STOCK_ENTITIES_FIXTURE = REPO_ROOT / "tests" / "fixtures" / "stock_map_entities.json"
# Live floor-snap heights in registry order, including the upstairs Stations.
STOCK_FLOORS = {
    "nazi_zombie_prototype": (1, 145, 1, 144),
    "nazi_zombie_asylum": (64, 64, 64, 226),
}
PHYSICAL_PROP_EXCLUSIONS: dict[str, tuple[tuple[str, float, float, float], ...]] = {
    "nazi_zombie_factory": (),
    "nazi_zombie_prototype": (("west_window_wall", -220, 487, 50),),
    "nazi_zombie_asylum": (
        ("north_west_window_wall", 864, 417, 40),
        ("north_door_west_jamb", 962, 479, 15),
        ("north_east_doorway_jamb", 1167, 282, 15),
        ("north_west_doorway_jamb", 864, 147, 12),
        ("south_west_boarded_window", 866, -45, 50),
        ("south_east_chair", 1152, 50, 50),
        ("south_east_door_jamb", 1180, -160, 50),
    ),
    "nazi_zombie_sumpf": (),
}
# BSP wall points (x, y) and inward yaw per station index (O17).
STOCK_WALL_PLANES: dict[str, tuple[tuple[float, float, int], ...]] = {
    "nazi_zombie_factory": ((-306, 0, 0), (350.125, 0, 0), (-1115.875, 0, 0)),
    "nazi_zombie_prototype": ((-201, 0, 0), (0, 609, 270), (0, 1009, 270), (0, 626, 90)),
    "nazi_zombie_asylum": ((0, 479, 270), (864, 0, 0), (0, 496, 90), (0, -407, 90)),
    "nazi_zombie_sumpf": ((0, 768, 270), (10660, 0, 180), (10740.1, 0, 0), (7919.75, -1510, 135)),
}
KIOSK_BACK_DEPTH = {"perks": 11.0, "class": 13.0, "arsenal": 14.0, "pap": 15.0}
KIOSK_HALF_EXTENTS = {"perks": (11.0, 13.0), "class": (13.0, 16.0), "arsenal": (14.0, 27.0), "pap": (15.0, 20.0)}
EXPECTED_MENUS = (
    "bz_station_perks",
    "bz_station_class",
    "bz_station_arsenal",
    "bz_station_pap",
)


def _station_entities(entities: list[Any]) -> list[Any]:
    """Station entities only: wall buys (ids "wb_*", ADR-0011) spawn alongside and are tested apart."""
    out = []
    for ent in entities:
        sid = ent.__dict__.get("fields", {}).get("bz_station_id") if hasattr(ent, "__dict__") else None
        if sid is None:
            try:
                sid = ent.get_field("bz_station_id")
            except Exception:  # noqa: BLE001
                sid = None
        if isinstance(sid, str) and sid.startswith("wb_"):
            continue
        out.append(ent)
    return out


def _vec_dist(a: GscArray, b: GscArray) -> float:
    dx = float(a[0]) - float(b[0])
    dy = float(a[1]) - float(b[1])
    dz = float(a[2]) - float(b[2])
    return math.sqrt(dx * dx + dy * dy + dz * dz)


class TestBzStationCoordinatesAndSpawning(unittest.TestCase):
    """Slice 1: 4-map coordinate coverage, floor-snap, Classic/Feature-Gate isolation & cleanup."""

    def setUp(self) -> None:
        self.dvars = FakeDvarStore()
        self.gsc = StationHudRuntime(MOD_ROOT, self.dvars)
        self.player = FakeEntity("HostPlayer", ent_num=0)
        self.gsc.players.append(self.player)

    def _enable_all_phase1(self) -> None:
        self.dvars.set("bz_enabled", "1")
        self.dvars.set("bz_perks_enabled", "1")
        self.dvars.set("bz_classes_enabled", "1")
        self.dvars.set("bz_pap_enabled", "1")
        self.dvars.set("bz_elements_enabled", "0")
        # The Squad Station spawns only with Companions on (ADR-0011).
        self.dvars.set("bz_companions_enabled", "1")

    def test_all_four_stock_maps_have_distinct_non_overlapping_ascii_station_specs(self) -> None:
        for map_name in STOCK_MAPS:
            specs = self.gsc.call(BZ_STATIONS_MOD, "bz_stations_get_map_specs", map_name)
            expected_ids = EXPECTED_STATION_IDS_BY_MAP.get(map_name, EXPECTED_STATION_IDS)
            self.assertEqual(
                specs.size,
                len(expected_ids),
                f"{map_name} should define {len(expected_ids)} stations",
            )

            seen_ids: list[str] = []
            origins: list[tuple[str, GscArray]] = []
            by_id: dict[str, GscStruct] = {}
            for i in range(specs.size):
                spec = specs[i]
                sid = spec.get_field("id")
                seen_ids.append(sid)
                by_id[sid] = spec
                self.assertFalse(spec.get_field("is_fallback"), f"{map_name}/{sid} should be curated")

                hint = spec.get_field("hint_string")
                display = spec.get_field("display_name")
                self.assertTrue(len(hint) > 0 and "&&1" in hint, f"{map_name}/{sid} missing &&1 prompt")
                self.assertTrue(all(32 <= ord(ch) <= 126 for ch in hint), f"Non-ASCII hint on {map_name}/{sid}")
                self.assertTrue(all(32 <= ord(ch) <= 126 for ch in display), f"Non-ASCII name on {map_name}/{sid}")

                origin = spec.get_field("origin")
                self.assertEqual(origin.size, 3, f"{map_name}/{sid} origin must be 3D vector")
                origins.append((sid, origin))

                if sid == "pap":
                    self.assertFalse(spec.get_field("paired_with_native_pap"))

            self.assertEqual(tuple(seen_ids), expected_ids, f"Station IDs mismatch on {map_name}")

            # Keep the 64u Use radii disjoint on every map.
            for i in range(len(origins)):
                for j in range(i + 1, len(origins)):
                    sid_a, pos_a = origins[i]
                    sid_b, pos_b = origins[j]
                    dist = _vec_dist(pos_a, pos_b)
                    self.assertGreaterEqual(
                        dist,
                        128.0,
                        f"{map_name}: stations {sid_a} and {sid_b} too close ({dist:.1f} units < 128u)",
                    )

            # Verify BSP-verified wall-hugging non-blocking station placement polish
            if map_name == "nazi_zombie_factory":
                self.assertEqual(tuple(by_id["perks"].get_field("origin")[i] for i in range(3)), (-293, -140, 20))
                self.assertEqual(tuple(by_id["perks"].get_field("angles")[i] for i in range(3)), (0, 0, 0))
                self.assertEqual(tuple(by_id["class"].get_field("origin")[i] for i in range(3)), (365, 455, 70))
                self.assertEqual(tuple(by_id["class"].get_field("angles")[i] for i in range(3)), (0, 0, 0))
                self.assertEqual(tuple(by_id["arsenal"].get_field("origin")[i] for i in range(3)), (-1100, -625, 75))
                self.assertEqual(tuple(by_id["arsenal"].get_field("angles")[i] for i in range(3)), (0, 0, 0))
                self.assertNotIn("pap", by_id)
            elif map_name == "nazi_zombie_sumpf":
                # Shi No Numa level-floor solid-wall placements
                self.assertEqual(tuple(by_id["perks"].get_field("origin")[i] for i in range(3)), (9924, 754, -520))
                self.assertEqual(tuple(by_id["class"].get_field("origin").to_list()), (10645, 884, -520))
                self.assertEqual(tuple(by_id["arsenal"].get_field("origin").to_list()), (10756, 407, -653))
                self.assertEqual(tuple(by_id["pap"].get_field("origin").to_list()), (7927, -1478, -672))

    def test_fixture_has_the_stock_repair_trigger_for_every_exterior_goal(self) -> None:
        entities = json.loads(STOCK_ENTITIES_FIXTURE.read_text(encoding="utf-8"))
        for map_name, records in entities.items():
            goals = sorted(tuple(round(v, 1) for v in e["origin"])
                           for e in records if e["targetname"] == "exterior_goal")
            footprints = [e["barricade_footprint"] for e in records if "barricade_footprint" in e]
            self.assertEqual(len(footprints), len(goals), map_name)
            self.assertEqual(sorted(tuple(round(v, 1) for v in f["exterior_goal"]) for f in footprints),
                             goals, map_name)
            for shape in footprints:
                self.assertGreater(shape["radius"], 0)
                self.assertGreater(shape["height"], 0)

    def test_all_stations_clear_stock_entities_and_sit_flush_against_bsp_walls(self) -> None:
        """Fixture-backed, footprint-aware clearance & wall-flushness proof across all 4 Stock Maps (O17/O20/O21/F16/F17/G10/G15)."""
        self.assertTrue(STOCK_ENTITIES_FIXTURE.is_file(), "Missing committed raw .ff entity fixture")
        raw_entities = json.loads(STOCK_ENTITIES_FIXTURE.read_text(encoding="utf-8"))
        for map_name in STOCK_MAPS:
            specs = self.gsc.call(BZ_STATIONS_MOD, "bz_stations_get_map_specs", map_name)
            wall_planes = STOCK_WALL_PLANES[map_name]
            self.assertEqual(specs.size, len(wall_planes))
            for i in range(specs.size):
                spec = specs[i]
                sid = spec.get_field("id")
                org = spec.get_field("origin")
                ang = spec.get_field("angles")
                sx, sy, sz = map(float, org.to_list())
                yaw = int(round(float(ang[1]))) % 360
                # 1. Wall flushness: kiosk back sits strictly 1.0u..3.0u in front of its committed BSP wall plane (F17)
                px, py, inward_yaw = wall_planes[i]
                self.assertEqual(yaw, inward_yaw, f"{map_name}/{sid} must face into the room")
                fx = round(math.cos(math.radians(yaw)), 10)
                fy = round(math.sin(math.radians(yaw)), 10)
                back_gap = (sx - px) * fx + (sy - py) * fy - KIOSK_BACK_DEPTH[sid]
                self.assertGreaterEqual(
                    back_gap, 1.0, f"{map_name}[{i}]/{sid} clips into wall (gap={back_gap:.1f}u)"
                )
                self.assertLessEqual(
                    back_gap, 3.0, f"{map_name}[{i}]/{sid} floats off wall (gap={back_gap:.1f}u)"
                )
                # 2. Measure clearance in kiosk-local coordinates on the same floor.
                if map_name in STOCK_FLOORS:
                    floor = STOCK_FLOORS[map_name][i]
                    z_min, z_max = floor - 12, floor + 94
                else:
                    z_min, z_max = sz - 45, sz + 105
                entities = [e for e in raw_entities[map_name] if z_min <= e["origin"][2] <= z_max]
                self.assertTrue(entities, f"No same-floor stock entities loaded for {map_name}/{sid}")
                half_d, half_w = KIOSK_HALF_EXTENTS[sid]

                def edge_distance(x, y):
                    dx, dy = x - sx, y - sy
                    depth = abs(dx * fx + dy * fy)
                    width = abs(-dx * fy + dy * fx)
                    return math.hypot(max(0, depth - half_d), max(0, width - half_w))

                for e in entities:
                    ex, ey, _ = e["origin"]
                    tn = e["targetname"]
                    cn = e["classname"]
                    if "barricade_footprint" in e:
                        assert_barricade_clearance(self, (sx, sy, sz), yaw, (half_d, half_w), e)
                        continue
                    edge_dist = edge_distance(ex, ey)
                    center_dist = math.hypot(ex - sx, ey - sy)
                    if tn == "initial_spawn_points" or cn.startswith(("info_player", "actor_")):
                        self.assertGreaterEqual(
                            center_dist, 55.0, f"{map_name}[{i}]/{sid} too close to spawn ({center_dist:.1f}u)"
                        )
                        self.assertGreaterEqual(
                            edge_dist, 40.0, f"{map_name}[{i}]/{sid} footprint too close to spawn ({edge_dist:.1f}u)"
                        )
                    else:
                        # Doors, debris, wall-buys, perk machines (vending_revive), barricades
                        self.assertGreaterEqual(
                            center_dist, 80.0, f"{map_name}[{i}]/{sid} too close to {tn} ({center_dist:.1f}u < 80u)"
                        )
                        self.assertGreaterEqual(
                            edge_dist, 50.0, f"{map_name}[{i}]/{sid} footprint too close to {tn} ({edge_dist:.1f}u < 50u)"
                        )
                # 3. Physical wall-face barricades / props
                for label, px, py, min_edge in PHYSICAL_PROP_EXCLUSIONS[map_name]:
                    edge_dist = edge_distance(px, py)
                    self.assertGreaterEqual(
                        edge_dist,
                        min_edge,
                        f"{map_name}[{i}]/{sid} footprint too close to {label} ({edge_dist:.1f}u < {min_edge:.1f}u)",
                    )

    def test_verruckt_starting_stations_clear_all_split_spawns(self) -> None:
        map_name = "nazi_zombie_asylum"
        specs = self.gsc.call(BZ_STATIONS_MOD, "bz_stations_get_map_specs", map_name)
        entities = json.loads(STOCK_ENTITIES_FIXTURE.read_text(encoding="utf-8"))[map_name]
        spawns = [
            e["origin"] for e in entities
            if e["targetname"] == "initial_spawn_points"
        ]
        self.assertEqual(len(spawns), 8)
        for spec in specs.to_list()[:2]:
            origin = spec.get_field("origin")
            for x, y, _ in spawns:
                with self.subTest(station=spec.get_field("id"), spawn=(x, y)):
                    self.assertGreaterEqual(math.hypot(origin[0] - x, origin[1] - y), 65.0)

    def test_unrecognized_map_uses_safe_spawn_offset_fallback_and_floor_snap(self) -> None:
        spawn_ent = FakeEntity("info_player_start", ent_num=50, is_player=False)
        spawn_ent.set_field("origin", GscArray([500, -300, 100]))
        self.gsc.world_entities[("classname", "info_player_start")] = [spawn_ent]

        specs = self.gsc.call(BZ_STATIONS_MOD, "bz_stations_get_map_specs", "nazi_zombie_custom_map")
        self.assertEqual(specs.size, 4)
        for i in range(specs.size):
            spec = specs[i]
            self.assertTrue(spec.get_field("is_fallback"))
            origin = spec.get_field("origin")
            self.assertGreaterEqual(_vec_dist(origin, GscArray([500, -300, 100])), 100.0)

        # Verify floor-snap honors BulletTrace hit Z
        self.gsc.bullet_trace_fn = lambda start, _end: {
            "fraction": 0.4,
            "position": GscArray([start[0], start[1], 72]),
        }
        snapped = self.gsc.call(BZ_STATIONS_MOD, "bz_stations_snap_to_floor", GscArray([10, 20, 95]))
        self.assertEqual(snapped[0], 10)
        self.assertEqual(snapped[1], 20)
        self.assertEqual(snapped[2], 72)

    def test_classic_mode_spawns_zero_stations_and_precaches_zero_menus(self) -> None:
        self.dvars.set("bz_enabled", "0")
        self.dvars.set("bz_perks_enabled", "1")
        self.dvars.set("bz_classes_enabled", "1")
        self.dvars.set("bz_pap_enabled", "1")

        self.gsc.call(BZ_HOOKS_MOD, "bz_pre_init")
        self.gsc.call(BZ_HOOKS_MOD, "bz_init")

        self.player.set_field("origin", GscArray([-310, -240, 20]))
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_player_spawned", self.player)
        self.gsc.call(BZ_STATIONS_MOD, "bz_stations_update_prompt_hud", self.player)

        self.assertEqual(self.gsc.precached_menus, [])
        self.assertEqual(self.gsc.spawned_entities, [])
        self.assertEqual(self.gsc.hud_elems, [])
        self.assertFalse(
            self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.player, "bz_station_perks", "buy_perk:staminup")
        )
        self.assertEqual(self.gsc.emitted_events, [])
        self.assertFalse(self.gsc.call(BZ_STATIONS_MOD, "bz_stations_open_for_player", self.player, "perks"))
        self.assertFalse(
            self.gsc.call(BZ_STATIONS_MOD, "bz_stations_on_menu_response", self.player, "bz_station_perks", "close")
        )
        self.gsc.call(BZ_STATIONS_MOD, "bz_stations_play_sound", self.player, "lid_open")
        self.assertEqual(self.gsc.played_local_sounds, [])

    def test_auto_registration_precaches_menus_spawns_expected_stations_and_cleans_up_on_end_game(self) -> None:
        self._enable_all_phase1()
        self.gsc.level.set_field("script", "nazi_zombie_factory")

        self.gsc.call(BZ_HOOKS_MOD, "bz_pre_init")
        # Keep bz_station_pap precached across all maps for non-Factory compatibility
        self.assertEqual(tuple(self.gsc.precached_menus), ("bz_parity", *EXPECTED_MENUS))

        self.gsc.call(BZ_HOOKS_MOD, "bz_init")
        stations = self.gsc.level.get_field("bz_stations")
        for sid in EXPECTED_FACTORY_STATION_IDS:
            self.assertIsNot(stations[sid], UNDEFINED, f"Station {sid} did not spawn on Der Riese")
        self.assertIs(stations["pap"], UNDEFINED, "Der Riese must NOT spawn duplicate standalone PaP station")

        # Three cabinets with anchors and triggers, three sills, seventeen
        # moving fittings and the return pipe, wheel, cap, hand and band.
        station_ents = _station_entities(self.gsc.spawned_entities)
        self.assertEqual(len(station_ents), 34)
        triggers = [e for e in station_ents if e.classname == "trigger_radius"]
        models = [e for e in station_ents if e.classname == "script_model"]
        self.assertEqual(len(triggers), 3)
        self.assertEqual(len(models), 28)
        for mdl in models:
            self.assertTrue(bool(mdl.get_field("model")))
        for trig in triggers:
            self.assertEqual(trig.cursor_hint, "HINT_NOICON")
            # Engine trigger hint string is intentionally omitted so only the facing+LOS-gated HUD prompt renders (F26/O23).
            self.assertEqual(trig.hint_string, "")

        spawn_events = [e for e in self.gsc.emitted_events if e.startswith("BZ_EVENT|STATION_SPAWN|")]
        self.assertEqual(len(spawn_events), 3)

        # End game cleans up all spawned station entities cleanly
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_end_game")
        self.assertTrue(all(e.deleted for e in self.gsc.spawned_entities))

        # Non-Factory maps still spawn standalone PaP in each starting area.
        for non_factory in ("nazi_zombie_prototype", "nazi_zombie_asylum", "nazi_zombie_sumpf"):
            dvars2 = FakeDvarStore()
            gsc2 = BzGscRuntime(MOD_ROOT, dvars2)
            dvars2.set("bz_enabled", "1")
            dvars2.set("bz_perks_enabled", "1")
            dvars2.set("bz_classes_enabled", "1")
            dvars2.set("bz_pap_enabled", "1")
            dvars2.set("bz_companions_enabled", "1")
            gsc2.level.set_field("script", non_factory)

            gsc2.call(BZ_HOOKS_MOD, "bz_pre_init")
            gsc2.call(BZ_HOOKS_MOD, "bz_init")
            stations2 = gsc2.level.get_field("bz_stations")
            for sid in EXPECTED_STATION_IDS:
                self.assertIsNot(stations2[sid], UNDEFINED, f"Station {sid} did not spawn on {non_factory}")
            expected_ids = EXPECTED_STATION_IDS_BY_MAP.get(non_factory, EXPECTED_STATION_IDS)
            expected_count = 3 + sum(3 + len(STATION_PARTS[sid]) for sid in expected_ids)
            self.assertEqual(len(_station_entities(gsc2.spawned_entities)), expected_count, non_factory)

    def test_living_station_strokes_start_only_after_payment_and_return_home(self) -> None:
        self._enable_all_phase1()
        self.gsc.level.set_field("script", "nazi_zombie_prototype")
        self.gsc.call(BZ_HOOKS_MOD, "bz_pre_init")
        self.gsc.call(BZ_HOOKS_MOD, "bz_init")
        self.player.set_field("bz_menu_source", "ui")
        for sid, buy, expected in (
            ("perks", "buy_perk:juggernog", ["bz_stations_sweep_gauge", "bz_stations_slide", "bz_stations_slide",
                                           "bz_stations_dispense"]),
            ("class", "buy_class:assassin", ["bz_stations_sweep_gauge", "bz_stations_slide", "bz_stations_slide",
                                           "bz_stations_flip_seal"]),
            ("arsenal", "buy_companion:hire", ["bz_stations_turn_crank", "bz_stations_slide", "bz_stations_slide"]),
        ):
            station = self.gsc.level.get_field("bz_stations")[sid]
            self.player.set_field("origin", station.get_field("origin"))
            for score in (0, 50000):
                self.player.set_field("score", score)
                self.assertTrue(self.gsc.call(BZ_STATIONS_MOD, "bz_stations_open_for_player", self.player, sid))
                start = len(self.gsc.thread_intents)
                self.gsc.station_sounds.clear()
                self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.player, "bz_station_" + sid, buy)
                if self.player.get_field("bz_station_open"):
                    self.assertFalse(any(name in expected for _, name, _ in self.gsc.thread_intents[start:]))
                    self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.player, "bz_station_" + sid, "close")
                if score:
                    # The purchase already started a cycle. A second response shares it.
                    before = len(self.gsc.thread_intents)
                    self.gsc.call(BZ_STATIONS_MOD, "bz_stations_cycle", sid)
                    self.assertEqual(len(self.gsc.thread_intents), before)
                discharges = [obj for obj, name, _ in self.gsc.thread_intents[start:] if name == "bz_stations_discharge"]
                self.assertEqual(discharges, [station.get_field("model")] if score and sid != "arsenal" else [])
                strokes = [(obj, name, args) for obj, name, args in self.gsc.thread_intents[start:] if name in expected]
                self.assertCountEqual([name for _, name, _ in strokes], expected if score else [], sid)
                played = ["bz_station_" + sid] if score else []
                self.assertEqual([sound for sound, _ in self.gsc.station_sounds], played)
                for part, name, args in strokes:
                    self.assertIn(part, station.get_field("parts").to_list())
                    stops = []

                    def observe(receiver, method, params):
                        if method == "waittill":
                            stops.append((params[0], receiver.get_field("origin")))

                    self.gsc.async_driver = observe
                    self.gsc.call_on(part, BZ_STATIONS_MOD, name, *args)
                    self.gsc.async_driver = None
                    if name == "bz_stations_slide":
                        home = part.get_field("bz_home")
                        self.assertEqual(stops[0][0], "movedone")
                        if part is station.get_field("sleeves"):
                            self.assertEqual(stops[0][1][2] - home[2], 12)
                        elif part is station.get_field("till"):
                            self.assertEqual(stops[0][1][2], home[2])
                            self.assertAlmostEqual(_vec_dist(home, stops[0][1]), 3.8)
                        elif part is station.get_field("reader"):
                            self.assertAlmostEqual(stops[0][1][2] - home[2], 2.6)
                            self.assertAlmostEqual(_vec_dist(home, stops[0][1]), math.hypot(17.2, 7.142, 2.6))
                        elif sid == "arsenal":
                            self.assertEqual(stops[0][1][2] - home[2], 22.5)
                        else:
                            self.assertAlmostEqual(_vec_dist(home, stops[0][1]), 20.8 if sid == "perks" else 17.2)
                        self.assertEqual(_vec_dist(home, part.get_field("origin")), 0)
                    elif name == "bz_stations_dispense":
                        stream = station.get_field("stream")
                        self.assertEqual([event for event, _ in stops], ["rotatedone", "movedone"])
                        self.assertAlmostEqual(stops[1][1][2], station.get_field("origin")[2] + 17.8)
                        self.assertAlmostEqual(_vec_dist(part.get_field("angles"), station.get_field("angles")), 0)
                        self.assertEqual(stream.get_field("origin"), stream.get_field("bz_home"))
                        self.assertTrue(stream.hidden)
                        self.assertFalse(stream.get_field("bz_pouring"))
                    else:
                        turns = part.__dict__["rotate_roll_calls"]
                        self.assertEqual(sum(degrees for degrees, *_ in turns), 0)
                        self.assertGreater(abs(turns[0][0]), 100)
                        self.assertTrue(all(event == "rotatedone" for event, _ in stops))

                if score:
                    self.assertEqual([sound for sound, _ in self.gsc.station_sounds], played + ["bz_station_latch"])

    def test_press_jaws_meet_on_the_intake_axis_and_return_on_diagonal_walls(self) -> None:
        self._enable_all_phase1()
        self.gsc.level.set_field("script", "nazi_zombie_sumpf")
        self.gsc.call(BZ_HOOKS_MOD, "bz_init")
        station = self.gsc.level.get_field("bz_stations")["pap"]
        self.gsc.call(BZ_STATIONS_MOD, "bz_stations_cycle", "pap")
        ends = []
        for key in ("jaw_left", "jaw_right"):
            part = station.get_field(key)
            calls = [(name, args) for obj, name, args in self.gsc.thread_intents if obj is part]
            self.assertEqual([name for name, _ in calls], ["bz_stations_slide"])
            self.gsc.async_driver = lambda obj, method, args: ends.append(obj.get_field("origin")) if method == "waittill" else None
            self.gsc.call_on(part, BZ_STATIONS_MOD, calls[0][0], *calls[0][1])
            self.gsc.async_driver = None
            self.assertAlmostEqual(_vec_dist(part.get_field("origin"), part.get_field("bz_home")), 0)
        self.assertEqual(len(ends), 2)
        self.assertAlmostEqual(_vec_dist(*ends), 6.8)
        self.assertAlmostEqual(ends[0][0] - ends[1][0], ends[0][1] - ends[1][1])
        self.assertAlmostEqual(ends[0][2], ends[1][2])

    def test_bottle_reserves_no_mover_and_only_a_finished_drink_runs_the_stroke(self) -> None:
        for result, locked in ((True, False), (False, False), (True, True)):
            with self.subTest(applied=result, stage_ended=locked):
                self.setUp()
                self._enable_all_phase1()
                self.gsc.level.set_field("script", "nazi_zombie_factory")
                self.gsc.call(BZ_HOOKS_MOD, "bz_init")
                st = self.gsc.level.get_field("bz_stations")["perks"]
                self.player.set_field("origin", st.get_field("origin"))
                self.player.set_field("bz_drink", True)
                self.player.set_field("bz_station_open", True)
                self.player.set_field("bz_station_cycle_pending", "perks")
                start = len(self.gsc.thread_intents)
                self.assertTrue(self.gsc.call(BZ_STATIONS_MOD, "bz_stations_close_for_player", self.player))
                self.assertFalse(self.player.get_field("bz_station_cycle_pending"))
                actions = self.gsc.thread_intents[start:]
                self.assertEqual([name for _, name, _ in actions], ["bz_stations_response", "bz_stations_after_drink"])
                self.assertIs(st.get_field("cycle_end"), UNDEFINED)
                self.gsc.call(BZ_STATIONS_MOD, "bz_stations_update_prompt_hud", self.player)
                hud = self.player.get_field("bz_station_prompt_hud")
                self.assertAlmostEqual(hud.get_field("alpha"), 0.35)
                self.player.set_field("bz_drink", UNDEFINED)
                self.gsc.level.set_field("gauntlet_stage_cleared", locked)
                self.gsc.async_driver = lambda who, name, args: (result,) if name == "waittill" and args[0] == "bz_drink_over" else ()
                self.gsc.call_on(self.player, BZ_STATIONS_MOD, "bz_stations_after_drink")
                strokes = [m for m, name, _ in self.gsc.thread_intents[start:] if name == "bz_stations_slide"]
                expect = result and not locked
                self.assertEqual(strokes, [st.get_field("sleeves"), st.get_field("slide")] if expect else [])
                self.gsc.call(BZ_STATIONS_MOD, "bz_stations_update_prompt_hud", self.player)
                self.assertAlmostEqual(hud.get_field("alpha"), 0.35 if expect else 1)

    def test_shutter_returns_to_absolute_home_and_paid_cycle_has_priority(self) -> None:
        self._enable_all_phase1()
        self.gsc.call(BZ_HOOKS_MOD, "bz_init")
        st = self.gsc.level.get_field("bz_stations")["perks"]
        pilot = st.get_field("pilot")
        self.gsc.async_driver = lambda *args: None
        self.gsc.call_on(pilot, BZ_STATIONS_MOD, "bz_stations_response", st, False)
        self.assertEqual(self.gsc.station_roll_targets, [-48, -22])
        self.gsc.call(BZ_STATIONS_MOD, "bz_stations_cycle", "perks")
        start = len(self.gsc.thread_intents)
        self.gsc.call(BZ_STATIONS_MOD, "bz_stations_signal", st, False)
        self.assertEqual(len(self.gsc.thread_intents), start)
        self.gsc.call_on(pilot, BZ_STATIONS_MOD, "bz_stations_response", st, True)
        self.assertEqual(self.gsc.station_roll_targets[-2:], [90, -22])
        self.assertEqual([turn[0] for turn in pilot.rotate_roll_calls], [-60, 60])
        self.assertEqual(self.gsc.thread_intents[-1][1], "bz_stations_idle_pilot")

    def test_room_tone_uses_the_nearest_idle_cabinet_and_stops_at_intermission(self) -> None:
        self._enable_all_phase1()
        self.gsc.call(BZ_HOOKS_MOD, "bz_init")
        for short, tone in (("prototype", "draft"), ("asylum", "relay"), ("sumpf", "drip"), ("factory", "turbine")):
            self.assertEqual(self.gsc.call(BZ_STATIONS_MOD, "bz_stations_room_tone", "nazi_zombie_" + short), tone)
        st = self.gsc.level.get_field("bz_stations")["perks"]
        self.player.set_field("origin", st.get_field("origin"))
        self.assertTrue(self.gsc.call(BZ_STATIONS_MOD, "bz_stations_play_nearby", "relay"))
        self.assertEqual([alias for alias, _ in self.gsc.station_sounds], ["bz_station_relay"])
        self.gsc.level.set_field("intermission", True)
        self.assertFalse(self.gsc.call(BZ_STATIONS_MOD, "bz_stations_play_nearby", "relay"))
        self.gsc.level.set_field("intermission", False)
        self.player.set_field("origin", GscArray([99999, 99999, 0]))
        self.assertFalse(self.gsc.call(BZ_STATIONS_MOD, "bz_stations_play_nearby", "relay"))
        self.assertEqual(len(self.gsc.station_sounds), 1)

    def test_empty_room_waits_for_arrival_and_keeps_a_full_interval_between_cues(self) -> None:
        self._enable_all_phase1()
        self.gsc.call(BZ_HOOKS_MOD, "bz_init")
        st = self.gsc.level.get_field("bz_stations")["perks"]
        self.player.set_field("origin", GscArray([9000, 9000, 0]))
        waits = []

        def enter(obj, method, args):
            if method != "wait":
                return
            waits.append(args[0])
            if len(waits) == 2:
                self.player.set_field("origin", st.get_field("origin"))
            if len(waits) == 4:
                self.gsc.level.set_field("bz_station_fixtures", UNDEFINED)

        self.gsc.async_driver = enter
        self.gsc.call(BZ_STATIONS_MOD, "bz_stations_ambience", "nazi_zombie_prototype")
        self.assertEqual(waits, [9, 1, 17.5, 17.5])
        self.assertEqual(len(self.gsc.station_sounds), 2)

    def test_split_squad_prioritizes_the_visible_fitting_without_adding_a_voice(self) -> None:
        self._enable_all_phase1()
        self.gsc.call(BZ_HOOKS_MOD, "bz_init")
        stations = self.gsc.level.get_field("bz_stations")
        perks, other = stations["perks"], stations["arsenal"]
        drive = perks.get_field("room_drive")
        visitor = FakeEntity("AtCounter", ent_num=1)
        visitor.set_field("origin", other.get_field("origin"))
        self.gsc.players.append(visitor)
        x, y, z = perks.get_field("origin").to_list()
        self.player.set_field("origin", GscArray([x + 90, y, z]))
        self.gsc.call(BZ_STATIONS_MOD, "bz_stations_play_nearby", "draft")
        self.assertEqual(len(self.gsc.station_sounds), 1)
        self.assertEqual(_vec_dist(self.gsc.station_sounds[0][1], drive.get_field("bz_home")), 0)
        self.assertIn((drive, "bz_stations_room_motion", [perks]), self.gsc.thread_intents)

        # A busy Perk Station leaves the ambience to the other occupied counter.
        perks.set_field("cycle_end", 999999)
        self.gsc.thread_intents.clear()
        self.gsc.call(BZ_STATIONS_MOD, "bz_stations_play_nearby", "draft")
        self.assertEqual(len(self.gsc.station_sounds), 2)
        self.assertEqual(_vec_dist(self.gsc.station_sounds[1][1], other.get_field("origin")), 46)
        self.assertNotIn((drive, "bz_stations_room_motion", [perks]), self.gsc.thread_intents)

    def test_roguelite_keeps_the_wall_fitting_without_a_perk_shop_or_prompt(self) -> None:
        self._enable_all_phase1()
        self.dvars.set("gauntlet_enabled", "1")
        self.dvars.set("gauntlet_roguelite", "1")
        for short, model in (("prototype", "fan"), ("asylum", "tube"), ("sumpf", "drops"), ("factory", "wheel")):
            with self.subTest(map_name=short):
                gsc = StationHudRuntime(MOD_ROOT, self.dvars)
                gsc.players.append(self.player)
                gsc.level.set_field("script", "nazi_zombie_" + short)
                gsc.call(BZ_HOOKS_MOD, "bz_pre_init")
                gsc.call(BZ_HOOKS_MOD, "bz_init")
                shops = gsc.level.get_field("bz_station_list").to_list()
                self.assertNotIn("perks", [s.get_field("id") for s in shops])
                self.assertFalse(any("station=perks" in e for e in gsc.emitted_events))
                fixtures = gsc.level.get_field("bz_station_fixtures").to_list()
                mounts = [s for s in fixtures if s.get_field("room_drive") is not UNDEFINED]
                self.assertEqual(len(mounts), 1)
                room = mounts[0]
                drive = room.get_field("room_drive")
                self.assertEqual(drive.get_field("model"), "bz_room_" + model)
                self.assertNotIn(room, shops)
                # Allow the full width of a random cabinet plus each fixture's
                # outermost edge, including the pressure dial on Der Riese.
                extent = {"fan": 13, "tube": 14, "drops": 11, "wheel": 17}[model]
                plate = room.get_field("room_body").get_field("origin").to_list()
                spots = gsc.call("maps\\_gauntlet_roguelite", "roguelite_get_map_spots", "nazi_zombie_" + short)
                for spot in spots.to_list():
                    gap = edge_distance(spot.get_field("origin").to_list(), spot.get_field("yaw"),
                                        VENDING_HALF_EXTENTS, plate)
                    self.assertGreaterEqual(gap - extent, 3, spot.get_field("id"))
                for field in ("trigger", "pilot", "dust", "sleeves", "menu_name"):
                    self.assertIs(room.get_field(field), UNDEFINED, field)
                self.player.set_field("origin", room.get_field("origin"))
                self.assertTrue(gsc.call(BZ_STATIONS_MOD, "bz_stations_play_nearby", room.get_field("tone")))
                self.assertIn((drive, "bz_stations_room_motion", [room]), gsc.thread_intents)
                self.assertEqual(_vec_dist(gsc.station_sounds[-1][1], drive.get_field("bz_home")), 0)
                parts = room.get_field("parts").to_list()
                self.assertEqual(len(parts), 5 if short == "factory" else 3)
                self.assertTrue(all(e.not_solid and e.contents == 0 for e in parts))
                gsc.call(BZ_HOOKS_MOD, "bz_on_end_game")
                self.assertTrue(all(e.deleted for e in parts))
                self.assertEqual(gsc.level.get_field("bz_station_fixtures").size, 0)

    def test_wall_power_tracks_the_stock_switch_including_an_already_live_circuit(self) -> None:
        self._enable_all_phase1()
        for short, key, height, driver in (("factory", "electricity_on", 1.15, "pressure_band"),
                                           ("asylum", "electric_switch_used", 2.18, "contact")):
            for running in (False, True):
                with self.subTest(short=short, running=running):
                    gsc = StationHudRuntime(MOD_ROOT, self.dvars)
                    gsc.level.set_field("script", "nazi_zombie_" + short)
                    flags = GscArray()
                    flags.set_item(key, running)
                    gsc.level.set_field("flag", flags)
                    gsc.call(BZ_HOOKS_MOD, "bz_init")
                    st = gsc.level.get_field("bz_stations")["perks"]
                    indicator = st.indicator
                    watchers = [(obj, args) for obj, name, args in gsc.thread_intents if name == "bz_stations_supply"]
                    self.assertEqual(watchers, [(indicator, [st, key, height])])
                    pauses = []

                    def flip_once(_obj, method, args):
                        if method == "wait":
                            pauses.append(args[0])
                            self.assertLessEqual(len(pauses), 1)
                            flags.set_item(key, True)

                    gsc.async_driver = flip_once
                    gsc.call_on(indicator, BZ_STATIONS_MOD, "bz_stations_supply", st, key, height)
                    self.assertEqual(pauses, [] if running else [0.25])
                    self.assertEqual([name for name, _ in gsc.station_sounds], [] if running else ["bz_station_latch"])
                    self.assertIn((indicator, "bz_mains"), gsc.notifies)
                    self.assertIs(indicator.get_field("bz_engaging"), UNDEFINED)
                    self.assertTrue(st.room_on)
                    self.assertAlmostEqual(indicator.origin[2] - indicator.bz_home[2], height)
                    gsc.async_driver = lambda *args: None
                    for powered in (False, True, True):
                        gsc.call_on(indicator, BZ_STATIONS_MOD, "bz_stations_" + driver, powered)
                        self.assertAlmostEqual(indicator.origin[2] - indicator.bz_home[2], height if powered else 0)
                    self.assertEqual(gsc.station_effects, [])

    def test_valve_waits_for_a_concurrent_power_stroke_before_taking_the_band(self) -> None:
        self._enable_all_phase1()
        gsc = StationHudRuntime(MOD_ROOT, self.dvars)
        gsc.level.set_field("script", "nazi_zombie_factory")
        gsc.call(BZ_HOOKS_MOD, "bz_init")
        band = gsc.level.get_field("bz_stations")["perks"].indicator
        heights = []
        band.set_field("bz_engaging", True)

        def observe(_obj, method, args):
            if method == "waittill" and args == ["movedone"]:
                heights.append(round(band.origin[2] - band.bz_home[2], 2))
                band.set_field("bz_engaging", UNDEFINED)

        gsc.async_driver = observe
        gsc.call_on(band, BZ_STATIONS_MOD, "bz_stations_pressure_band", True)
        self.assertEqual(heights, [0, 3, 0])
        self.assertAlmostEqual(band.origin[2] - band.bz_home[2], 1.15)
        heights.clear()
        gsc.call_on(band, BZ_STATIONS_MOD, "bz_stations_pressure_band", True)
        self.assertEqual(heights, [3, 0])

    def test_wall_machinery_has_no_use_target_and_follows_nearby_sound(self) -> None:
        profiles = {
            "prototype": ("vent", "fan", [720, 360]),
            "asylum": ("relay", "tube", [145, -92, 77, -130]),
            "sumpf": ("collector", "drops", []),
            "factory": ("valve", "wheel", [128, -137, 9]),
        }
        for short, (body, mover, turns) in profiles.items():
            with self.subTest(map_name=short):
                self._enable_all_phase1()
                gsc = StationHudRuntime(MOD_ROOT, self.dvars)
                gsc.players.append(self.player)
                gsc.level.set_field("script", "nazi_zombie_" + short)
                gsc.call(BZ_HOOKS_MOD, "bz_pre_init")
                gsc.call(BZ_HOOKS_MOD, "bz_init")
                st = gsc.level.get_field("bz_stations")["perks"]
                case = st.get_field("room_body")
                drive = st.get_field("room_drive")
                indicator = st.get_field("indicator")
                nameplate = {"prototype": "vane", "asylum": "contact", "sumpf": "crown", "factory": "band"}[short]
                for part, name in ((case, body), (drive, mover), (indicator, nameplate)):
                    self.assertEqual(part.get_field("model"), "bz_room_" + name)
                    self.assertTrue(part.not_solid)
                    self.assertEqual(part.contents, 0)
                    self.assertIs(part.get_field("bz_station_id"), UNDEFINED)
                self.player.set_field("origin", st.get_field("origin"))
                tone = st.get_field("tone")
                gsc.call(BZ_STATIONS_MOD, "bz_stations_play_nearby", tone)
                self.assertEqual(gsc.station_sounds[-1][0], "bz_station_" + tone)
                self.assertEqual(_vec_dist(gsc.station_sounds[-1][1], drive.get_field("bz_home")), 0)
                self.assertIn((drive, "bz_stations_room_motion", [st]), gsc.thread_intents)
                starts = []
                gsc.async_driver = lambda obj, method, args: starts.append(obj.get_field("origin")) if method == "waittill" else None
                gsc.call_on(drive, BZ_STATIONS_MOD, "bz_stations_room_motion", st)
                self.assertEqual([r[0] for r in drive.__dict__.get("rotate_roll_calls", [])], turns)
                self.assertEqual(sum(turns) % 360, 0)
                motions = [name for obj, name, _ in gsc.thread_intents
                           if obj is indicator and name != "bz_stations_supply"]
                expected = {"prototype": ["damper"], "asylum": ["contact"], "sumpf": ["splash"] * 3,
                            "factory": ["pressure_band"]}[short]
                self.assertEqual(motions, ["bz_stations_" + name for name in expected])
                if short == "prototype":
                    gsc.call_on(indicator, BZ_STATIONS_MOD, "bz_stations_damper")
                    self.assertEqual([r[0] for r in indicator.rotate_roll_calls], [-68, 16, -10, 62])
                if short == "sumpf":
                    self.assertEqual([_vec_dist(end, drive.get_field("bz_home")) for end in starts], [22.5] * 3)
                    self.assertEqual(_vec_dist(drive.get_field("origin"), drive.get_field("bz_home")), 0)
                if short == "factory":
                    hand = st.get_field("room_hand")
                    self.assertIn(hand, st.get_field("parts").to_list())
                    self.assertEqual(hand.get_field("model"), "bz_station_needle")
                    self.assertIn((hand, "bz_stations_relief_gauge", []), gsc.thread_intents)
                    gsc.call_on(hand, BZ_STATIONS_MOD, "bz_stations_relief_gauge")
                    sweeps = [r[0] for r in hand.rotate_roll_calls]
                    self.assertEqual(sweeps, [-60, 158, -16, -82])
                    self.assertEqual(sum(sweeps), 0)
                    cap = st.get_field("room_cap")
                    self.assertIn(cap, st.get_field("parts").to_list())
                    self.assertTrue(cap.not_solid)
                    self.assertEqual(cap.contents, 0)
                    self.assertEqual(cap.get_field("model"), "bz_room_relief")
                    self.assertIn((cap, "bz_stations_pop_relief", []), gsc.thread_intents)
                    starts.clear()
                    gsc.call_on(cap, BZ_STATIONS_MOD, "bz_stations_pop_relief")
                    home = cap.get_field("bz_home")
                    self.assertEqual([round(end[2] - home[2], 1) for end in starts], [4.2, 0, 0.7, 0])
                    self.assertEqual(len(gsc.station_effects), 1)
                    gsc.players.append(FakeEntity("Guest", ent_num=1))
                    gsc.thread_intents.clear()
                    gsc.call_on(drive, BZ_STATIONS_MOD, "bz_stations_room_motion", st)
                    self.assertIn((cap, "bz_stations_pop_relief", []), gsc.thread_intents)
                    self.assertEqual(len(gsc.station_effects), 1)
                gsc.call(BZ_HOOKS_MOD, "bz_on_end_game")
                self.assertTrue(case.deleted and drive.deleted and indicator.deleted)
                if short == "factory":
                    self.assertTrue(hand.deleted and cap.deleted)

    def test_collector_hides_the_trip_back_to_the_spout_between_every_fall(self) -> None:
        self._enable_all_phase1()
        self.gsc.level.set_field("script", "nazi_zombie_sumpf")
        self.gsc.call(BZ_HOOKS_MOD, "bz_init")
        mount = self.gsc.level.get_field("bz_stations")["perks"]
        drops = mount.get_field("room_drive")
        self.assertTrue(drops.hidden)
        beats = []

        def watch(obj, method, args):
            if obj is not drops:
                return
            if method == "wait":
                self.assertTrue(drops.hidden)
                self.assertEqual(_vec_dist(drops.origin, drops.bz_home), 0)
                beats.append(args[0])
            elif method == "waittill":
                self.assertFalse(drops.hidden)
                self.assertEqual(args, ["movedone"])
                self.assertEqual(drops.bz_home[2] - drops.origin[2], 22.5)
                beats.append("fall")

        self.gsc.async_driver = watch
        for _ in range(2):
            self.gsc.call_on(drops, BZ_STATIONS_MOD, "bz_stations_room_motion", mount)
            self.assertTrue(drops.hidden)
        self.assertEqual(beats, [0.10, "fall", 0.50, "fall", 0.65, "fall"] * 2)

    def test_wall_fitting_skips_custom_maps_and_offsets_to_the_bracket_plane(self) -> None:
        self._enable_all_phase1()
        self.gsc.level.set_field("script", "nazi_zombie_custom")
        self.gsc.call(BZ_HOOKS_MOD, "bz_pre_init")
        self.gsc.call(BZ_HOOKS_MOD, "bz_init")
        station = self.gsc.level.get_field("bz_stations")["perks"]
        self.assertIs(station.get_field("room_drive"), UNDEFINED)
        station.set_field("origin", GscArray([100, 200, 0]))
        station.set_field("angles", GscArray([0, 0, 0]))
        self.gsc.bullet_trace_fn = lambda start, end: {"fraction": 0.25}
        self.gsc.call(BZ_STATIONS_MOD, "bz_stations_fit_room", station, "nazi_zombie_prototype")
        self.assertEqual(station.get_field("room_body").get_field("origin").to_list(), [96, 167, 78])
        self.assertAlmostEqual(station.get_field("room_drive").get_field("origin")[0], 100.1)

    def test_vapour_keeps_both_ends_of_the_jet_with_half_the_emissions(self) -> None:
        self._enable_all_phase1()
        self.gsc.level.set_field("script", "nazi_zombie_prototype")
        self.gsc.call(BZ_HOOKS_MOD, "bz_pre_init")
        self.gsc.call(BZ_HOOKS_MOD, "bz_init")
        self.gsc.async_driver = lambda *_: None
        for sid in ("perks", "pap"):
            st = self.gsc.level.get_field("bz_stations")[sid]
            self.gsc.station_effects.clear()
            self.gsc.call_on(st.get_field("model"), BZ_STATIONS_MOD, "bz_stations_discharge", st)
            self.assertEqual(len(self.gsc.station_effects), 2)
            a, b = self.gsc.station_effects
            self.assertEqual(a[0], b[0])
            self.assertAlmostEqual(b[1][2] - a[1][2], 3.75)

    def test_a_vent_mid_drift_restores_both_dust_pivots_before_idle(self) -> None:
        self._enable_all_phase1()
        self.gsc.level.set_field("script", "nazi_zombie_prototype")
        self.gsc.call(BZ_HOOKS_MOD, "bz_init")
        station = self.gsc.level.get_field("bz_stations")["perks"]

        class Settled(Exception):
            pass

        def stop_after_return(obj, method, args):
            if method == "waittill" and args[0] == "movedone" and obj.origin.to_list() == obj.bz_home.to_list():
                raise Settled

        self.gsc.async_driver = stop_after_return
        for name in ("dust", "dust_far"):
            part = station.get_field(name)
            rest = part.angles.to_list()
            for progress in (0.3, 0.9):
                part.set_field("angles", GscArray([*rest[:2], rest[2] + part.bz_swirl * progress]))
                with self.assertRaises(Settled):
                    self.gsc.call_on(part, BZ_STATIONS_MOD, "bz_stations_drift", True)
                self.assertEqual(part.angles.to_list(), rest)

    def test_pilot_shutters_open_and_close_silently_at_distinct_speeds(self) -> None:
        self._enable_all_phase1()
        self.gsc.level.set_field("script", "nazi_zombie_prototype")
        self.gsc.call(BZ_HOOKS_MOD, "bz_pre_init")
        self.gsc.call(BZ_HOOKS_MOD, "bz_init")
        durations = set()

        class CycleDone(Exception):
            pass

        def drive(receiver, method, params):
            if method == "wait" and len(pilot.rotate_roll_calls) == 2:
                raise CycleDone

        self.gsc.async_driver = drive
        for sid in ("perks", "class", "arsenal", "pap"):
            station = self.gsc.level.get_field("bz_stations")[sid]
            pilot = station.get_field("pilot")
            duration = station.get_field("pilot_time")
            durations.add(duration)
            with self.assertRaises(CycleDone):
                self.gsc.call_on(pilot, BZ_STATIONS_MOD, "bz_stations_idle_pilot", duration)
            self.assertEqual([turn[:2] for turn in pilot.rotate_roll_calls], [(112, duration), (-112, duration + 0.5)])
        self.assertEqual(len(durations), 4)
        self.assertEqual(self.gsc.station_sounds, [])

    def test_pressure_sweep_waits_for_an_idle_tick_and_suppresses_the_next_tick(self) -> None:
        self._enable_all_phase1()
        self.gsc.call(BZ_HOOKS_MOD, "bz_init")
        gauge = self.gsc.level.get_field("bz_stations")["perks"].get_field("needle")

        class StopAfterInterval(Exception):
            pass

        def one_interval():
            intervals = []

            def drive(receiver, method, params):
                if method == "wait":
                    if intervals:
                        raise StopAfterInterval
                    intervals.append(params[0])

            self.gsc.async_driver = drive
            with self.assertRaises(StopAfterInterval):
                self.gsc.call_on(gauge, BZ_STATIONS_MOD, "bz_stations_idle_gauge", 4.25)

        one_interval()
        turns = gauge.__dict__["rotate_roll_calls"]
        self.assertEqual([turn[0] for turn in turns], [-13, 13])
        self.assertIn((gauge, "bz_tick_done"), self.gsc.notifies)
        gauge.set_field("bz_ticking", True)
        events = []

        def finish_tick(receiver, method, params):
            if method == "waittill":
                events.append(params[0])
                if params[0] == "bz_tick_done":
                    self.assertEqual(len(turns), 2)
                    self.assertTrue(gauge.get_field("bz_sweeping"))
                    gauge.set_field("bz_ticking", False)

        self.gsc.async_driver = finish_tick
        self.gsc.call_on(gauge, BZ_STATIONS_MOD, "bz_stations_sweep_gauge")
        self.assertEqual(events, ["bz_tick_done", "rotatedone", "rotatedone", "rotatedone"])
        self.assertFalse(gauge.get_field("bz_sweeping"))
        gauge.set_field("bz_sweeping", True)
        one_interval()
        self.assertEqual(len(turns), 5)

    def test_press_turns_only_on_payment_and_shares_an_active_cycle(self) -> None:
        self._enable_all_phase1()
        self.gsc.level.set_field("script", "nazi_zombie_prototype")
        self.player.give_weapon("thompson", make_current=True)
        self.gsc.call(BZ_HOOKS_MOD, "bz_pre_init")
        self.gsc.call(BZ_HOOKS_MOD, "bz_init")
        press = self.gsc.level.get_field("bz_stations")["pap"]
        rollers = [press.get_field(key) for key in ("lower_roller", "upper_roller", "flywheel")]

        def buy(item):
            self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.player, "bz_station_pap", "buy_pap:" + item)

        self.player.set_field("score", 4999)
        buy("single_pap")
        for roller in rollers:
            self.assertNotIn("rotate_roll_calls", roller.__dict__)
        self.player.set_field("score", 10000)
        buy("single_pap")
        buy("double_pap")
        self.assertEqual(self.player.get_field("score"), 0)
        self.assertEqual([sound for sound, _ in self.gsc.station_sounds], ["bz_station_pap"])
        latches = [obj for obj, name, _ in self.gsc.thread_intents if name == "bz_stations_press_latch"]
        self.assertEqual(latches, rollers[:1])
        self.gsc.call_on(rollers[0], BZ_STATIONS_MOD, "bz_stations_press_latch")
        self.assertIn((rollers[0], "rotatedone"), self.gsc.waits)
        self.assertEqual([sound for sound, _ in self.gsc.station_sounds], ["bz_station_pap", "bz_station_latch"])
        for roller, angle in zip(rollers, (-720, 720, -1080)):
            self.assertEqual(roller.__dict__["rotate_roll_calls"], [(angle, 3, 0.35, 0.75)])

    def _open_shop_at_spawned_station(self, sid: str) -> None:
        self._enable_all_phase1()
        self.gsc.level.set_field("script", "nazi_zombie_prototype")
        self.player.set_field("score", 50000)
        self.gsc.call(BZ_HOOKS_MOD, "bz_pre_init")
        self.gsc.call(BZ_HOOKS_MOD, "bz_init")
        station = self.gsc.level.get_field("bz_stations")[sid]
        self.player.set_field("origin", station.get_field("origin"))
        self.assertTrue(self.gsc.call(BZ_STATIONS_MOD, "bz_stations_open_for_player", self.player, sid, "ui"))

    def test_same_frame_squad_responses_charge_once_per_row(self) -> None:
        self._open_shop_at_spawned_station("arsenal")

        def click(item):
            self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response_from_ui", self.player,
                          "bz_station_arsenal", "buy_companion:" + item)

        def click_twice(item):
            click(item)
            receipt = self.player.client_dvars["ui_bz_feedback"]
            click(item)
            self.assertEqual(self.player.client_dvars["ui_bz_feedback"], receipt)
            self.assertIn("status=duplicate;cost=0;", self.gsc.emitted_events[-1])

        # A refused purchase must leave the same row usable after a payout.
        self.player.set_field("score", 4999)
        click("hire")
        self.assertEqual(self.player.get_field("score"), 4999)
        self.player.set_field("score", 50000)
        click_twice("hire")
        self.assertEqual(self.player.get_field("score"), 45000)
        squad = self.gsc.level.get_field("bz_companions")
        self.assertEqual(squad.size, 1)
        click_twice("upgrade_1")
        self.assertEqual(self.player.get_field("score"), 42000)
        self.assertEqual(squad[0].get_field("bz_tier"), 1)
        self.gsc.sim_time_ms += 50
        click_twice("upgrade_1")
        self.assertEqual(self.player.get_field("score"), 37000)
        self.assertEqual(squad[0].get_field("bz_tier"), 2)
        self.assertEqual(sum("|COMPANION_UPGRADE|" in e for e in self.gsc.emitted_events), 2)

    def test_press_refreshes_a_changed_weapon_before_taking_payment(self) -> None:
        self.player.give_weapon("thompson", make_current=True)
        self._open_shop_at_spawned_station("pap")

        def buy(item):
            self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response_from_ui", self.player,
                          "bz_station_pap", "buy_pap:" + item)

        # The switch completes between the last HUD poll and the menu response.
        self.assertEqual(self.player.client_dvars["ui_bz_pap_weapon"], "Thompson")
        self.player.give_weapon("mp40", make_current=True)
        buy("single_pap")
        self.assertEqual(self.player.get_field("score"), 50000)
        self.assertEqual(self.player.client_dvars["ui_bz_pap_single_pap"], "UPGRADE 5000")
        self.assertEqual(self.player.client_dvars["ui_bz_pap_weapon"], "MP40")
        self.assertIn("Weapon changed", self.player.client_dvars["ui_bz_feedback"])
        self.assertIn("status=weapon_changed;cost=0;score=50000;source=ui", self.gsc.emitted_events[-1])
        buy("single_pap")
        self.assertEqual(self.player.get_field("score"), 45000)
        self.player.give_weapon("zombie_thompson_upgraded", make_current=True)
        buy("double_pap")
        self.assertEqual(self.player.get_field("score"), 45000)
        self.assertEqual(self.player.client_dvars["ui_bz_pap_double_pap"], "UPGRADE 5000")
        buy("double_pap")
        self.assertEqual(self.player.get_field("score"), 40000)
        self.assertEqual(self.player.client_dvars["ui_bz_pap_double_pap"], "MAXED (II)")
        self.player.current_weapon = "mp40"
        buy("pap_cluster")
        self.assertEqual(self.player.get_field("score"), 35000)
        self.assertEqual(self.player.client_dvars["ui_bz_pap_pap_cluster"], "OWNED")

    def test_press_waits_for_the_buyer_to_dismiss_the_menu(self) -> None:
        self._enable_all_phase1()
        self.gsc.level.set_field("script", "nazi_zombie_prototype")
        self.player.give_weapon("thompson", make_current=True)
        self.gsc.call(BZ_HOOKS_MOD, "bz_pre_init")
        self.gsc.call(BZ_HOOKS_MOD, "bz_init")
        press = self.gsc.level.get_field("bz_stations")["pap"]
        roller = press.get_field("upper_roller")
        self.player.set_field("origin", press.get_field("origin"))
        self.player.set_field("bz_menu_source", "ui")

        def respond(action):
            self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.player, "bz_station_pap", action)

        for points in (4999, 10000):
            self.player.set_field("score", points)
            self.assertTrue(self.gsc.call(BZ_STATIONS_MOD, "bz_stations_open_for_player", self.player, "pap"))
            respond("buy_pap:single_pap")
            if points == 10000:
                respond("buy_pap:double_pap")
                self.assertEqual(self.player.get_field("score"), 0)
            self.assertNotIn("rotate_roll_calls", roller.__dict__)
            respond("close")
            self.assertFalse(self.player.get_field("bz_station_cycle_pending"))
            self.gsc.call(BZ_STATIONS_MOD, "bz_stations_update_prompt_hud", self.player)
            prompt = self.player.get_field("bz_station_prompt_hud")
            self.assertEqual(self.player.get_field("bz_station_prompt_id"), "pap")
            self.assertAlmostEqual(prompt.get_field("alpha"), 1 if points == 4999 else 0.35)
        self.assertEqual(roller.__dict__["rotate_roll_calls"], [(720, 3, 0.35, 0.75)])

    def test_buyer_hint_recovers_without_dimming_the_next_customer_or_changing_use(self) -> None:
        self._enable_all_phase1()
        self.gsc.level.set_field("script", "nazi_zombie_prototype")
        self.gsc.call(BZ_HOOKS_MOD, "bz_init")
        press = self.gsc.level.get_field("bz_stations")["pap"]
        visitor = FakeEntity("SecondPlayer", ent_num=1)
        self.gsc.players.append(visitor)
        for player in (self.player, visitor):
            player.set_field("origin", press.get_field("origin"))
        self.player.set_field("bz_station_open", True)
        self.player.set_field("bz_station_cycle_pending", "pap")
        self.gsc.call(BZ_STATIONS_MOD, "bz_stations_close_for_player", self.player)
        start = self.gsc.sim_time_ms
        for elapsed, opacity in ((0, 0.35), (2750, 0.675), (3000, 1)):
            self.gsc.sim_time_ms = start + elapsed
            for player in (self.player, visitor):
                self.gsc.call(BZ_STATIONS_MOD, "bz_stations_update_prompt_hud", player)
                hud = player.get_field("bz_station_prompt_hud")
                self.assertAlmostEqual(hud.get_field("alpha"), opacity if player is self.player else 1)
                self.assertEqual(self.gsc.call(BZ_STATIONS_MOD, "bz_stations_resolve_use_target", player, ""), "pap")
        self.assertIs(self.player.get_field("bz_viewing_cycle"), UNDEFINED)

    def test_verruckt_spawns_one_of_each_station_and_cleans_up(self) -> None:
        self._enable_all_phase1()
        self.gsc.level.set_field("script", "nazi_zombie_asylum")
        self.gsc.call(BZ_HOOKS_MOD, "bz_init")
        primaries = self.gsc.level.get_field("bz_stations")
        instances = [st for st in self.gsc.level.get_field("bz_station_list").to_list()
                     if not st.get_field("id").startswith("wb_")]
        self.assertEqual(tuple(st.get_field("id") for st in instances), EXPECTED_STATION_IDS)
        for station in instances:
            self.assertIs(primaries[station.get_field("id")], station)

        tracked = _station_entities(self.gsc.level.get_field("bz_station_entities").to_list())
        expected = [st.get_field(part) for st in instances
                    for part in ("anchor", "trigger", "model", *STATION_PARTS[st.get_field("id")])]
        idx = 3 + len(STATION_PARTS["perks"])
        expected[idx:idx] = [primaries["perks"].get_field(part) for part in ("room_body", "room_drive", "indicator")]
        self.assertEqual(tracked, expected)
        self.assertEqual(len({id(ent) for ent in tracked}), 43)
        self.assertTrue(all(not ent.deleted for ent in tracked))
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_end_game")
        self.assertTrue(all(ent.deleted for ent in tracked))
        for field in ("bz_station_entities", "bz_stations", "bz_station_list", "bz_station_fixtures"):
            self.assertEqual(self.gsc.level.get_field(field).size, 0)

    def test_spawned_station_models_are_non_solid_with_zero_contents_across_all_maps(self) -> None:
        for map_name in STOCK_MAPS:
            dvars = FakeDvarStore()
            gsc = BzGscRuntime(MOD_ROOT, dvars)
            dvars.set("bz_enabled", "1")
            dvars.set("bz_perks_enabled", "1")
            dvars.set("bz_classes_enabled", "1")
            dvars.set("bz_pap_enabled", "1")
            dvars.set("bz_companions_enabled", "1")
            gsc.level.set_field("script", map_name)

            gsc.call(BZ_HOOKS_MOD, "bz_pre_init")
            gsc.call(BZ_HOOKS_MOD, "bz_init")

            models = [e for e in _station_entities(gsc.spawned_entities) if e.classname == "script_model"]
            station_ids = EXPECTED_STATION_IDS_BY_MAP.get(map_name, EXPECTED_STATION_IDS)
            rollers = [m for m in models if m.get_field("model") == "bz_station_pap_roller"]
            self.assertEqual(len(rollers), 2 if "pap" in station_ids else 0)
            if rollers:
                press = gsc.level.get_field("bz_stations")["pap"]
                yaw = press.get_field("angles")[1]
                for roller, height in zip(rollers, (26.2, 38.4)):
                    pos = press.get_field("origin")
                    axis = roller.get_field("origin")
                    self.assertAlmostEqual(axis[0] - pos[0], 8.6 * math.cos(math.radians(yaw)))
                    self.assertAlmostEqual(axis[1] - pos[1], 8.6 * math.sin(math.radians(yaw)))
                    self.assertAlmostEqual(axis[2] - pos[2], height)
                    self.assertAlmostEqual(roller.get_field("angles")[1], yaw + 90)
            room_models = 5 if map_name == "nazi_zombie_factory" else 3
            expected_count = room_models + sum(1 + len(STATION_PARTS[sid]) for sid in station_ids)
            self.assertEqual(
                len(models),
                expected_count,
                f"Expected {expected_count} station script_models on {map_name}",
            )
            models_by_station = {mdl.get_field("bz_station_id"): mdl.get_field("model") for mdl in models}
            self.assertEqual(models_by_station["perks"], "bz_station_perks_kiosk")
            self.assertEqual(models_by_station["class"], "bz_station_class_kiosk")
            self.assertEqual(models_by_station["arsenal"], "bz_station_arsenal_kiosk")
            if "pap" in models_by_station:
                self.assertEqual(models_by_station["pap"], "bz_station_pap_kiosk")

            for mdl in models:
                self.assertEqual(
                    mdl.__dict__.get("contents"),
                    0,
                    f"Station model {mdl.get_field('model')} on {map_name} must call SetContents(0)",
                )
                self.assertTrue(
                    mdl.not_solid,
                    f"Station model {mdl.get_field('model')} on {map_name} must call NotSolid()",
                )

    def test_feature_gate_isolation_skips_disabled_stations(self) -> None:
        self.dvars.set("bz_enabled", "1")
        self.dvars.set("bz_perks_enabled", "1")
        self.dvars.set("bz_classes_enabled", "0")
        self.dvars.set("bz_pap_enabled", "0")
        self.dvars.set("bz_elements_enabled", "0")
        self.dvars.set("bz_companions_enabled", "0")

        self.gsc.call(BZ_HOOKS_MOD, "bz_pre_init")
        self.gsc.call(BZ_HOOKS_MOD, "bz_init")

        stations = self.gsc.level.get_field("bz_stations")
        self.assertIsNot(stations["perks"], UNDEFINED)
        self.assertIs(stations["class"], UNDEFINED)
        self.assertIs(stations["arsenal"], UNDEFINED)
        self.assertIs(stations["pap"], UNDEFINED)
        self.assertEqual(len(self.gsc.spawned_entities), 3 + len(STATION_PARTS["perks"]) + 5)

        # The Squad Station follows the Companions gate alone (ADR-0011): Special Weapons on without
        # Companions leaves it unspawned, Companions on spawns it even with every other gate off.
        for companions, expect_squad in (("0", False), ("1", True)):
            dvars2 = FakeDvarStore()
            gsc2 = BzGscRuntime(MOD_ROOT, dvars2)
            dvars2.set("bz_enabled", "1")
            dvars2.set("bz_perks_enabled", "0")
            dvars2.set("bz_classes_enabled", "0")
            dvars2.set("bz_pap_enabled", "0")
            dvars2.set("bz_elements_enabled", "1")
            dvars2.set("bz_companions_enabled", companions)
            gsc2.call(BZ_HOOKS_MOD, "bz_init")
            stations2 = gsc2.level.get_field("bz_stations")
            with self.subTest(companions=companions):
                self.assertEqual(stations2["arsenal"] is not UNDEFINED, expect_squad)
                self.assertIs(stations2["pap"], UNDEFINED)



class TestBzWallBuyPlacement(unittest.TestCase):
    """ADR-0011 wall buys: one of each per Stock Map, spread out, clear of stock triggers and Stations."""

    ITEMS = {
        "nazi_zombie_prototype": ["equip_bowie", "war_club", "blade_boomerang", "portal_grenade"],
        "nazi_zombie_asylum": ["equip_bowie", "war_club", "blade_boomerang", "portal_grenade"],
        "nazi_zombie_sumpf": ["equip_bowie", "war_club", "blade_boomerang", "portal_grenade"],
        # Der Riese keeps its stock Bowie wall buy and adds the PaP Cluster Grenade.
        "nazi_zombie_factory": ["war_club", "blade_boomerang", "portal_grenade", "pap_cluster"],
    }

    def setUp(self) -> None:
        self.gsc = BzGscRuntime(MOD_ROOT, FakeDvarStore())
        self.entities = json.loads(STOCK_ENTITIES_FIXTURE.read_text(encoding="utf-8"))

    def specs(self, map_name: str) -> list[tuple[str, tuple[float, float, float], float]]:
        arr = self.gsc.call(BZ_STATIONS_MOD, "bz_wallbuy_get_map_specs", map_name)
        return [
            (arr[i].get_field("item"), tuple(float(v) for v in arr[i].get_field("origin").to_list()),
             float(arr[i].get_field("yaw")))
            for i in range(arr.size)
        ]

    def test_each_map_has_one_of_each_item_and_custom_maps_get_none(self) -> None:
        for map_name, items in self.ITEMS.items():
            with self.subTest(map=map_name):
                self.assertEqual([item for item, _, _ in self.specs(map_name)], items)
        self.assertEqual(self.specs("nazi_zombie_custom"), [])

    def test_wall_buys_clear_stock_triggers_stations_and_each_other(self) -> None:
        for map_name in self.ITEMS:
            specs = self.specs(map_name)
            stations = self.gsc.call(BZ_STATIONS_MOD, "bz_stations_get_map_specs", map_name)
            station_spots = [tuple(float(v) for v in stations[i].get_field("origin").to_list()) for i in range(stations.size)]
            triggers = [e for e in self.entities[map_name] if e["classname"] == "trigger_use"]
            for item, (x, y, z), yaw in specs:
                with self.subTest(map=map_name, item=item):
                    self.assertIn(int(yaw) % 360, set(range(360)))
                    for e in triggers:
                        ex, ey, ez = e["origin"]
                        if abs(ez - z) < 150:
                            self.assertGreaterEqual(math.hypot(ex - x, ey - y), 150.0, f"too close to {e['targetname']}")
                    for sx, sy, sz in station_spots:
                        if abs(sz - z) < 100:  # same floor (Nacht's upstairs is 144u up)
                            self.assertGreaterEqual(math.hypot(sx - x, sy - y), 200.0, "too close to a Station")
                    for other, (ox, oy, oz), _ in specs:
                        if other != item and abs(oz - z) < 150:
                            self.assertGreaterEqual(math.hypot(ox - x, oy - y), 400.0, f"clustered with {other}")


class TestBzStationProximityPrompt(unittest.TestCase):
    def setUp(self) -> None:
        dvars = FakeDvarStore()
        for gate in ("bz_enabled", "bz_perks_enabled", "bz_classes_enabled", "bz_pap_enabled", "bz_companions_enabled"):
            dvars.set(gate, "1")

        self.gsc = StationHudRuntime(MOD_ROOT, dvars)
        self.gsc.level.set_field("script", "nazi_zombie_prototype")
        self.gsc.call(BZ_HOOKS_MOD, "bz_init")
        self.player = FakeEntity("HostPlayer", ent_num=0)
        self.gsc.players.append(self.player)
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_player_spawned", self.player)

    def update_at(self, origin: tuple[int, int, int]) -> None:
        self.player.set_field("origin", GscArray(list(origin)))
        self.gsc.call(BZ_STATIONS_MOD, "bz_stations_update_prompt_hud", self.player)

    def test_approach_is_shared_silent_and_yields_to_every_transaction(self) -> None:
        st = self.gsc.level.get_field("bz_stations")["perks"]
        pos = st.origin.to_list()
        self.gsc.thread_intents.clear()
        self.gsc.level.set_field("gauntlet_stage_cleared", True)
        self.update_at(pos)
        self.assertEqual(self.gsc.thread_intents, [])
        self.gsc.level.set_field("gauntlet_stage_cleared", False)
        self.update_at(pos)
        visitor = FakeEntity("Guest", ent_num=1)
        visitor.set_field("origin", st.origin)
        self.gsc.players.append(visitor)
        self.gsc.call(BZ_STATIONS_MOD, "bz_stations_update_prompt_hud", visitor)
        # Both prompts and the next five seconds of looking claim one welcome.
        for _ in range(10):
            self.gsc.sim_time_ms += 500
            self.update_at(pos)
        self.assertEqual(self.gsc.thread_intents, [
            (st.pilot, "bz_stations_welcome", [st.pilot_time]),
            (st.needle, "bz_stations_tick_gauge", [34]),
        ])
        self.gsc.async_driver = lambda *args: None
        for part, name, args in list(self.gsc.thread_intents):
            self.gsc.call_on(part, BZ_STATIONS_MOD, name, *args)
        self.assertEqual(self.gsc.station_roll_targets, [90, -22])
        self.assertEqual([turn[0] for turn in st.needle.rotate_roll_calls], [-34, 34])
        self.assertEqual(self.gsc.station_sounds, [])
        self.assertIs(st.get_field("cycle_end"), UNDEFINED)
        self.update_at((9000, 9000, 0))
        self.gsc.sim_time_ms += 2550
        self.update_at(pos)
        self.assertEqual(self.gsc.thread_intents[-2][1], "bz_stations_welcome")
        for paid, priming in ((False, False), (True, True), (True, False)):
            with self.subTest(paid=paid, priming=priming):
                self.gsc.call(BZ_STATIONS_MOD, "bz_stations_signal", st, paid, priming)
                self.assertEqual(self.gsc.thread_intents[-1][1], "bz_stations_response")
                self.gsc.sim_time_ms += 2550
                self.update_at(pos)
                self.assertEqual(self.gsc.thread_intents[-1][1], "bz_stations_response")
                self.assertTrue(st.pilot.bz_busy)
                st.set_field("cycle_end", self.gsc.sim_time_ms + 3000)
                self.gsc.call_on(st.pilot, BZ_STATIONS_MOD, "bz_stations_response", st, paid, priming)
                self.assertFalse(st.pilot.bz_busy)
                st.set_field("cycle_end", UNDEFINED)

    def test_approach_never_starts_a_second_gauge_driver(self) -> None:
        needle = self.gsc.level.get_field("bz_stations")["class"].needle
        for busy in ("bz_sweeping", "bz_ticking"):
            needle.set_field(busy, True)
            self.gsc.call_on(needle, BZ_STATIONS_MOD, "bz_stations_tick_gauge", 34)
            self.assertNotIn("rotate_roll_calls", needle.__dict__)
            needle.set_field(busy, False)

    def test_moving_between_stations_updates_text_on_one_white_client_hud(self) -> None:
        cases = (
            ("perks", "Hold [{+activate}] to open the Specialty Perk Station"),
            ("class", "Hold [{+activate}] to open the Class Altar"),
            ("arsenal", "Hold [{+activate}] to open the Squad Station"),
            ("pap", "Hold [{+activate}] to open the Pack-a-Punch Station"),
        )
        self.assertEqual(self.gsc.hud_elems, [])
        stations = self.gsc.level.get_field("bz_stations")
        for sid, label in cases:
            with self.subTest(label=label):
                self.update_at(tuple(stations[sid].get_field("origin").to_list()))
                hud = self.player.get_field("bz_station_prompt_hud")
                self.assertEqual(self.gsc.hud_elems, [hud])
                self.assertIs(hud.get_field("owner"), self.player)
                self.assertEqual(hud.get_field("text"), label)
                self.assertEqual(tuple(hud.get_field("color").to_list()), (1, 1, 1))
                self.assertEqual(hud.get_field("alpha"), 1)

    def test_prompt_uses_nearest_station_within_64_unit_trigger_cylinder(self) -> None:
        self.update_at((-93, 330, 24))  # 95u horizontally from Perks (-188, 330) (outside 64u trigger)
        self.assertEqual(self.gsc.hud_elems, [])
        self.update_at((-123, 330, 24))  # 65u horizontally (outside 64u trigger)
        self.assertEqual(self.gsc.hud_elems, [])
        self.player.set_field("angles", GscArray([0, 180, 0]))  # Facing West toward Perks (-188, 330)
        self.update_at((-124, 330, 24))  # 64u horizontally (on trigger boundary)
        hud = self.player.get_field("bz_station_prompt_hud")
        self.assertEqual(hud.get_field("alpha"), 1)
        self.assertEqual(hud.get_field("text"), "Hold [{+activate}] to open the Specialty Perk Station")

        # Turning away at 60u hides the HUD prompt AND rejects Use (S14/O23)
        self.player.set_field("angles", GscArray([0, 0, 0]))  # Facing East, away from Perks (-188, 330)
        self.update_at((-128, 330, 24))
        self.assertEqual(hud.get_field("alpha"), 0)
        self.assertEqual(self.gsc.call(BZ_STATIONS_MOD, "bz_stations_resolve_use_target", self.player, ""), "")

        for sid, name in (("pap", "Pack-a-Punch Station"), ("arsenal", "Squad Station")):
            st = self.gsc.level.get_field("bz_stations")[sid]
            x, y, z = st.get_field("origin").to_list()
            yaw = st.get_field("angles")[1]
            dx, dy = (round(math.cos(math.radians(yaw))), round(math.sin(math.radians(yaw))))
            self.player.set_field("angles", GscArray([0, (yaw + 180) % 360, 0]))
            self.update_at((x + dx * 54, y + dy * 54, z))
            self.assertEqual(hud.get_field("text"), f"Hold [{{+activate}}] to open the {name}")

        self.player.set_field("angles", UNDEFINED)
        self.update_at((-188, 330, 96))  # +72u vertically (inside trigger height)
        self.assertEqual(hud.get_field("alpha"), 1)
        self.update_at((-188, 330, 97))  # +73u vertically (above trigger height)
        self.assertEqual(hud.get_field("alpha"), 0)
        self.update_at((-188, 330, -9))  # -33u vertically (below trigger floor tolerance)
        self.assertEqual(hud.get_field("alpha"), 0)
        triggers = [e for e in _station_entities(self.gsc.spawned_entities) if e.classname == "trigger_radius"]
        self.assertTrue(triggers)
        self.assertTrue(all(trig.get_field("radius") == 64 for trig in triggers))

    def test_station_use_matches_the_prompt_when_candidates_overlap(self) -> None:
        # Arrange overlapping fixtures independent of the placement registry.
        perks = self.gsc.level.get_field("bz_stations")["perks"]
        altar = self.gsc.level.get_field("bz_stations")["class"]
        perks.set_field("origin", GscArray([0, 0, 0]))
        altar.set_field("origin", GscArray([0, 50, 0]))
        self.update_at((0, 0, 0))
        self.player.set_field("origin", GscArray([0, 30, 0]))
        self.assertIs(
            self.gsc.call(BZ_STATIONS_MOD, "bz_stations_find_nearest_in_range", self.player), altar
        )
        self.assertEqual(
            self.gsc.call(BZ_STATIONS_MOD, "bz_stations_resolve_use_target", self.player, "class"), "perks"
        )

        self.gsc.bullet_trace_fn = lambda start, end: {"fraction": 0.45, "position": GscArray([0, 21, 40])}
        self.assertFalse(self.gsc.call(BZ_STATIONS_MOD, "bz_stations_is_player_in_station_range", self.player, perks))

    def test_station_selection_falls_back_to_primary_registry(self) -> None:
        perks = self.gsc.level.get_field("bz_stations")["perks"]
        for station_list in (UNDEFINED, GscArray()):
            with self.subTest(station_list=station_list):
                self.gsc.level.set_field("bz_station_list", station_list)
                self.update_at((-188, 330, 24))
                self.assertEqual(self.player.get_field("bz_station_prompt_id"), "perks")
                self.assertIs(
                    self.gsc.call(BZ_STATIONS_MOD, "bz_stations_find_nearest_in_range", self.player), perks
                )
                self.assertEqual(
                    self.gsc.call(BZ_STATIONS_MOD, "bz_stations_resolve_use_target", self.player, "class"), "perks"
                )

    def test_overlapping_verruckt_triggers_open_same_nearest_station_as_hud(self) -> None:
        class _StopTriggerLoop(Exception):
            pass

        class _TriggerStationRuntime(StationHudRuntime):
            def __init__(self, mod_root: Path, dvars: FakeDvarStore) -> None:
                super().__init__(mod_root, dvars)
                self.trigger_player: FakeEntity | None = None
                self.trigger_delivered = False

            def _eval_expr(self, expr: Any, mod_key: str, env: dict[str, Any]) -> Any:
                from tests.gsc_runtime import VarRef
                from tests.test_bz_hooks_and_build import MethodCallExpr

                if isinstance(expr, MethodCallExpr) and expr.method_name.lower() == "waittill" and expr.args:
                    ev_name = self._eval_expr(expr.args[0], mod_key, env)
                    if ev_name == "trigger":
                        if self.trigger_delivered:
                            raise _StopTriggerLoop()
                        self.trigger_delivered = True
                        if len(expr.args) > 1 and isinstance(expr.args[1], VarRef):
                            env[expr.args[1].name.lower()] = self.trigger_player
                        return UNDEFINED
                return super()._eval_expr(expr, mod_key, env)

            def _exec_method(self, receiver: Any, method: str, args: list[Any], line: int) -> Any:
                if method == "usebuttonpressed":
                    return True
                return super()._exec_method(receiver, method, args, line)

        dvars = FakeDvarStore()
        for gate in ("bz_enabled", "bz_perks_enabled", "bz_classes_enabled", "bz_pap_enabled", "bz_elements_enabled"):
            dvars.set(gate, "1")
        gsc = _TriggerStationRuntime(MOD_ROOT, dvars)
        gsc.level.set_field("script", "nazi_zombie_asylum")
        gsc.call(BZ_HOOKS_MOD, "bz_init")
        player = FakeEntity("VerrucktPlayer", ent_num=0)
        gsc.players.append(player)
        gsc.trigger_player = player
        gsc.call(BZ_HOOKS_MOD, "bz_on_player_spawned", player)

        # Simulate two close triggers (Perks & Class within 110u) to verify overlapping-trigger HUD tiebreak
        # without coupling production placements to overlapping wall-buy radii (F1/O1).
        perks_station = gsc.level.get_field("bz_stations")["perks"]
        class_station = gsc.level.get_field("bz_stations")["class"]
        perks_station.set_field("origin", GscArray([877, 124, 72]))
        class_station.set_field("origin", GscArray([877, 234, 72]))

        # (877, 178, 72) lies inside BOTH Perks (877, 124; 54u) and Class (877, 234; 56u).
        player.set_field("origin", GscArray([877, 178, 72]))
        gsc.call(BZ_STATIONS_MOD, "bz_stations_update_prompt_hud", player)
        hud = player.get_field("bz_station_prompt_hud")
        self.assertEqual(hud.get_field("text"), "Hold [{+activate}] to open the Specialty Perk Station")

        # Move to (877, 181, 72) BEFORE the next HUD refresh (Perks 57u, Class 53u — both eligible).
        # Exercise Class's actual bz_station_trigger_think(): it must open the displayed Perks station.
        player.set_field("origin", GscArray([877, 181, 72]))
        with self.assertRaises(_StopTriggerLoop):
            gsc.call_on(class_station, BZ_STATIONS_MOD, "bz_station_trigger_think")
        self.assertEqual(player.get_field("bz_active_station_id"), "perks")
        self.assertEqual(player.get_field("bz_active_station_menu"), "bz_station_perks")

        # Close menu, advance past Use cooldown, refresh HUD at (877, 181, 72) to show the Class Altar.
        # Now Perks's trigger firing Use must open the displayed Class station.
        gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", player, "bz_station_perks", "close")
        player.set_field("bz_station_next_use_time", 0)
        gsc.call(BZ_STATIONS_MOD, "bz_stations_update_prompt_hud", player)
        self.assertEqual(hud.get_field("text"), "Hold [{+activate}] to open the Class Altar")
        gsc.trigger_delivered = False
        with self.assertRaises(_StopTriggerLoop):
            gsc.call_on(perks_station, BZ_STATIONS_MOD, "bz_station_trigger_think")
        self.assertEqual(player.get_field("bz_active_station_id"), "class")
        self.assertEqual(player.get_field("bz_active_station_menu"), "bz_station_class")

        # Der Riese overlap regression (A14/S14): at (-270,-95,20) facing North (yaw 90) toward Class (-291,-48)
        # with Perks (-293,-140) behind the player, BOTH HUD and Class trigger must select Class, never Perks!
        gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", player, "bz_station_class", "close")
        perks_station.set_field("origin", GscArray([-293, -140, 20]))
        class_station.set_field("origin", GscArray([-291, -48, 20]))
        player.set_field("origin", GscArray([-270, -95, 20]))
        player.set_field("angles", GscArray([0, 90, 0]))
        player.set_field("bz_station_next_use_time", 0)
        gsc.call(BZ_STATIONS_MOD, "bz_stations_update_prompt_hud", player)
        self.assertEqual(hud.get_field("text"), "Hold [{+activate}] to open the Class Altar")
        gsc.trigger_delivered = False
        with self.assertRaises(_StopTriggerLoop):
            gsc.call_on(perks_station, BZ_STATIONS_MOD, "bz_station_trigger_think")
        self.assertEqual(player.get_field("bz_active_station_id"), "class")
        self.assertEqual(player.get_field("bz_active_station_menu"), "bz_station_class")

        # S14 between-tick turn regression: HUD shows the Perk Station while facing Perks (yaw 270); player turns to Class (yaw 90)
        # BEFORE the next HUD tick and presses Use -> trigger must sync HUD to the Class Altar and open Class, never disagree!
        gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", player, "bz_station_class", "close")
        player.set_field("angles", GscArray([0, 270, 0]))
        player.set_field("bz_station_next_use_time", 0)
        gsc.call(BZ_STATIONS_MOD, "bz_stations_update_prompt_hud", player)
        self.assertEqual(hud.get_field("text"), "Hold [{+activate}] to open the Specialty Perk Station")
        player.set_field("angles", GscArray([0, 90, 0]))
        gsc.trigger_delivered = False
        with self.assertRaises(_StopTriggerLoop):
            gsc.call_on(perks_station, BZ_STATIONS_MOD, "bz_station_trigger_think")
        self.assertEqual(player.get_field("bz_active_station_id"), "class")
        self.assertEqual(player.get_field("bz_station_prompt_id"), "")
        self.assertEqual(hud.get_field("alpha"), 0)

        # Turning completely away (yaw 0, facing neither station) before HUD tick -> Use rejects AND clears stale HUD prompt!
        gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", player, "bz_station_class", "close")
        player.set_field("angles", GscArray([0, 270, 0]))
        player.set_field("bz_station_next_use_time", 0)
        gsc.call(BZ_STATIONS_MOD, "bz_stations_update_prompt_hud", player)
        self.assertEqual(hud.get_field("alpha"), 1)
        player.set_field("angles", GscArray([0, 0, 0]))
        gsc.trigger_delivered = False
        with self.assertRaises(_StopTriggerLoop):
            gsc.call_on(perks_station, BZ_STATIONS_MOD, "bz_station_trigger_think")
        self.assertEqual(hud.get_field("alpha"), 0)
        self.assertEqual(player.get_field("bz_station_prompt_id"), "")

    def test_stage_clear_explains_why_the_station_cannot_open(self) -> None:
        self.gsc.level.set_field("gauntlet_stage_clearing", True)
        self.update_at((-140, 330, 24))
        hud = self.player.get_field("bz_station_prompt_hud")
        self.assertEqual(hud.get_field("text"), "Stations are closed until the next Stage")
        self.assertEqual(hud.get_field("alpha"), 1)
        self.assertEqual(self.player.get_field("bz_station_prompt_id"), "")
        self.assertFalse(self.gsc.call(BZ_STATIONS_MOD, "bz_stations_open_for_player", self.player, "perks"))

        self.gsc.level.set_field("intermission", True)
        self.update_at((-140, 330, 24))
        self.assertEqual(hud.get_field("alpha"), 0)

    def test_prompt_hides_when_dead_in_last_stand_or_in_station_menu(self) -> None:
        origin = (-140, 330, 24)
        self.update_at(origin)
        hud = self.player.get_field("bz_station_prompt_hud")
        for field, blocked, restored in (
            ("health", 0, 100),
            ("revivetrigger", GscStruct(), UNDEFINED),
            ("is_in_laststand", True, False),
            ("in_last_stand", True, False),
        ):
            with self.subTest(field=field):
                self.player.set_field(field, blocked)
                self.update_at(origin)
                self.assertEqual(hud.get_field("alpha"), 0)
                self.player.set_field(field, restored)
                self.update_at(origin)
                self.assertEqual(hud.get_field("alpha"), 1)

        self.assertTrue(self.gsc.call(BZ_STATIONS_MOD, "bz_stations_open_for_player", self.player, "perks"))
        self.assertEqual(hud.get_field("alpha"), 0)
        self.update_at(origin)
        self.assertEqual(hud.get_field("alpha"), 0)
        self.assertEqual(self.gsc.hud_elems, [hud])

    def test_disconnect_and_end_game_destroy_each_tracked_client_hud_once(self) -> None:
        second = FakeEntity("PlayerTwo", ent_num=1)
        third = FakeEntity("PlayerThree", ent_num=2)
        self.gsc.players.extend([second, third])
        for player in (self.player, second, third):
            player.set_field("origin", GscArray([-140, 330, 24]))
            self.gsc.call(BZ_HOOKS_MOD, "bz_on_player_spawned", player)
            self.gsc.call(BZ_STATIONS_MOD, "bz_stations_update_prompt_hud", player)

        watcher = "bz_stations_watch_prompt_disconnect"
        self.assertEqual(self.gsc._threads.count((self.player, watcher, [])), 1)
        first_hud, second_hud, third_hud = self.gsc.hud_elems

        # Run the scheduled child for the departing player. The offline runtime
        # records waittill and executes the body that would resume at disconnect.
        self.gsc.players.remove(self.player)
        self.gsc.call_on(self.player, BZ_STATIONS_MOD, watcher)
        self.assertIn((self.player, "disconnect"), self.gsc.waits)
        self.assertEqual(self.gsc.destroyed_huds, [first_hud])
        self.assertIs(self.player.get_field("bz_station_prompt_hud"), UNDEFINED)
        self.assertEqual(second_hud.get_field("alpha"), 1)
        self.assertEqual(third_hud.get_field("alpha"), 1)

        # The tracked list covers a client already absent from GetPlayers at shutdown.
        self.gsc.players.remove(second)
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_end_game")
        self.gsc.call(BZ_STATIONS_MOD, "bz_stations_cleanup")
        self.assertEqual(self.gsc.destroyed_huds, [first_hud, second_hud, third_hud])
        self.assertIs(third.get_field("bz_station_prompt_hud"), UNDEFINED)
        self.assertEqual(self.gsc.level.get_field("bz_station_prompt_huds").size, 0)


class TestBzStationSpentUse(unittest.TestCase):
    """#371: one held Use at Nacht's spawn Kar98k bought it and opened the Perk Station beside it."""

    class Stop(Exception):
        pass

    def setUp(self) -> None:
        dvars = FakeDvarStore()
        for gate in ("bz_enabled", "bz_perks_enabled", "bz_classes_enabled", "bz_pap_enabled", "bz_companions_enabled"):
            dvars.set(gate, "1")
        self.gsc = StationHudRuntime(MOD_ROOT, dvars)
        self.gsc.level.set_field("script", "nazi_zombie_prototype")
        # The stock Kar98k wall buy by the Nacht spawn (fixture: weapon_upgrade at -206, 242, 60).
        self.kar98k = FakeEntity("weapon_upgrade", ent_num=40, is_player=False)
        self.kar98k.set_field("origin", GscArray([-206, 242, 60]))
        self.gsc.world_entities[("classname", "trigger_use")] = [self.kar98k]
        self.gsc.call(BZ_HOOKS_MOD, "bz_init")
        self.player = FakeEntity("HostPlayer", ent_num=0)
        self.gsc.players.append(self.player)
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_player_spawned", self.player)
        self.perks = self.gsc.level.get_field("bz_stations")["perks"]
        # In the Perk Station's trigger, between it and the Kar98k, holding Use.
        self.player.set_field("origin", GscArray([-170, 290, 24]))
        self.player.use_pressed = True

    def threads(self, receiver: Any, name: str) -> list[Any]:
        return [t for t in self.gsc.thread_intents if t[0] is receiver and t[1] == name]

    def press_at_perks(self, during_frame=None, *, close=True) -> bool:
        """One Use press on the Perk Station trigger. Returns whether its menu opened."""
        previous = len(self.player.opened_menus)
        self.player.set_field("bz_station_next_use_time", 0)
        self.fire_trigger(self.perks, during_frame)
        opened = self.player.opened_menus[previous:] == ["bz_station_perks"]
        if opened and close:
            self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.player, "bz_station_perks", "close")
        return opened

    def fire_trigger(self, station, during_frame=None) -> None:
        delivered = []

        def drive(_receiver: Any, name: str, args: list[Any]) -> Any:
            if name == "waittill" and args and args[0] == "trigger":
                if delivered:
                    raise self.Stop()
                delivered.append(True)
                return (self.player,)
            if name == "wait":
                self.gsc.sim_time_ms += round(float(args[0]) * 1000)
                if during_frame is not None:
                    during_frame()
            return None

        self.gsc.async_driver = drive
        try:
            with self.assertRaises(self.Stop):
                self.gsc.call_on(station, BZ_STATIONS_MOD, "bz_station_trigger_think")
        finally:
            self.gsc.async_driver = None

    def test_holding_use_past_cooldown_cannot_restart_an_open_panel(self) -> None:
        self.assertTrue(self.press_at_perks(close=False))
        self.player.set_field("bz_station_cycle_pending", "perks")
        self.gsc.sim_time_ms += 650
        self.assertFalse(self.press_at_perks(close=False))
        self.assertEqual(self.player.get_field("bz_station_cycle_pending"), "perks")
        self.assertEqual(self.player.opened_menus, ["bz_station_perks"])

    def test_closing_a_station_while_still_holding_use_requires_a_new_press(self) -> None:
        self.assertTrue(self.press_at_perks())
        self.assertEqual(len(self.threads(self.player, "bz_stations_consume_held_use")), 1)
        self.hold_use(release_at_ms=2000, stop_at_ms=1150)
        self.assertFalse(self.press_at_perks())
        self.hold_use(release_at_ms=0)
        self.player.use_pressed = True
        self.assertTrue(self.press_at_perks())

    def test_revive_owns_use_at_the_perk_station_until_release(self) -> None:
        teammate = FakeEntity("Downed", ent_num=1)
        self.gsc.players.append(teammate)
        trigger = FakeEntity("trigger_radius", ent_num=55, is_player=False)
        teammate.set_field("revivetrigger", trigger)
        self.player.__dict__["touching"] = [trigger]
        self.assertFalse(self.press_at_perks(), "the first press must reach the revive before its bar appears")
        self.assertEqual(len(self.threads(self.player, "bz_stations_consume_held_use")), 1)
        self.hold_use(release_at_ms=5000, stop_at_ms=3200)
        teammate.set_field("revivetrigger", UNDEFINED)
        self.assertFalse(self.press_at_perks(), "finishing the revive must not reopen the shop")
        self.hold_use(release_at_ms=0)
        self.player.use_pressed = True
        self.assertTrue(self.press_at_perks())

    def test_revive_starting_during_the_station_frame_still_wins(self) -> None:
        def start_revive():
            self.player.set_field("reviveProgressBar", GscStruct())

        self.assertFalse(self.press_at_perks(during_frame=start_revive))
        self.assertEqual(len(self.threads(self.player, "bz_stations_consume_held_use")), 1)

    def test_turning_to_the_bowie_wall_after_reviving_requires_a_fresh_press(self) -> None:
        wall = self.gsc.level.get_field("bz_stations")["wb_equip_bowie"]
        self.player.set_field("score", 5000)
        self.player.set_field("origin", GscArray([-140, -20, 24]))
        self.player.set_field("angles", GscArray([0, 0, 0]))  # Facing away inside the wall trigger.
        self.player.set_field("reviveProgressBar", GscStruct())
        self.fire_trigger(wall)
        # The runtime records child threads. Step the timer only if the trigger started it.
        if self.threads(self.player, "bz_stations_consume_held_use"):
            self.hold_use(release_at_ms=5000, stop_at_ms=3200)
        self.player.set_field("reviveProgressBar", UNDEFINED)
        self.player.set_field("angles", GscArray([0, 180, 0]))
        self.fire_trigger(wall)
        self.assertEqual(self.player.get_field("score"), 5000)
        self.assertFalse(any("|WALLBUY_PURCHASE|" in event for event in self.gsc.emitted_events))

        self.hold_use(release_at_ms=0)
        self.player.use_pressed = True
        self.fire_trigger(wall)
        self.assertEqual(self.player.get_field("score"), 2000)
        self.assertTrue(self.player.has_perk("specialty_altmelee"))

    def test_revive_hides_the_overlapping_shop_prompt(self) -> None:
        def refresh():
            self.gsc.call(BZ_STATIONS_MOD, "bz_stations_update_prompt_hud", self.player)
            return self.player.get_field("bz_station_prompt_hud").get_field("alpha")

        self.assertEqual(refresh(), 1)
        self.player.set_field("reviveProgressBar", GscStruct())
        self.assertEqual(refresh(), 0)
        self.player.set_field("reviveProgressBar", UNDEFINED)
        self.assertEqual(refresh(), 1)

    def test_instant_medic_revive_spends_use_before_the_station_frame_wait(self) -> None:
        start = self.gsc.sim_time_ms
        self.player.set_field("reviveProgressBar", GscStruct())
        self.assertFalse(self.press_at_perks())
        self.assertEqual(self.gsc.sim_time_ms, start)
        self.assertEqual(len(self.threads(self.player, "bz_stations_consume_held_use")), 1)

    def test_medic_revive_during_previous_press_cooldown_spends_the_new_hold_once(self) -> None:
        # A stock tap was released, but its half-second timer is still pending.
        self.player.set_field("bz_station_use_consumed", self.gsc.sim_time_ms - 200)
        self.player.set_field("reviveProgressBar", GscStruct())
        self.fire_trigger(self.perks)
        self.assertEqual(len(self.threads(self.player, "bz_stations_consume_held_use")), 1)
        self.hold_use(release_at_ms=1000, stop_at_ms=50)
        self.fire_trigger(self.perks)
        self.assertEqual(len(self.threads(self.player, "bz_stations_consume_held_use")), 1)
        self.player.set_field("reviveProgressBar", UNDEFINED)
        self.gsc.sim_time_ms += 500
        self.assertFalse(self.press_at_perks())

    def hold_use(self, release_at_ms: int, stop_at_ms: int | None = None, *,
                 press_again_at_ms: int | None = None) -> list[tuple[int, Any]]:
        """Run the spent-press timer; returns (time, flag) at every wait."""
        start = self.gsc.sim_time_ms
        seen = []

        def drive(_receiver: Any, name: str, args: list[Any]) -> Any:
            if name == "wait":
                seen.append((self.gsc.sim_time_ms - start, self.player.get_field("bz_station_use_consumed")))
                self.gsc.sim_time_ms += round(float(args[0]) * 1000)
                elapsed = self.gsc.sim_time_ms - start
                if stop_at_ms is not None and elapsed >= stop_at_ms:
                    raise self.Stop()
                self.player.use_pressed = elapsed < release_at_ms or (
                    press_again_at_ms is not None and elapsed >= press_again_at_ms)
            return None

        self.gsc.async_driver = drive
        try:
            self.gsc.call_on(self.player, BZ_STATIONS_MOD, "bz_stations_consume_held_use")
        except self.Stop:
            pass
        finally:
            self.gsc.async_driver = None
        return seen

    def test_the_station_trigger_overlaps_the_nacht_kar98k_use_area(self) -> None:
        station = tuple(float(v) for v in self.perks.get_field("origin").to_list())
        self.assertAlmostEqual(math.hypot(station[0] + 206, station[1] - 242), 89.8, places=1)
        # The Station's 64u cylinder reaches within 26u of the Kar98k. Live, the stock trigger sold the
        # Kar98k from (-154, 282) facing 185, inside the Station prompt, 66u from the wall.
        self.assertLess(math.hypot(station[0] + 206, station[1] - 242) - 64, 30)
        self.assertLess(math.hypot(-154 - station[0], 282 - station[1]), 64)

    def watchers(self) -> list[Any]:
        return [t[0] for t in self.gsc.thread_intents if t[1] == "bz_stations_watch_stock_use"]

    def test_every_stock_use_trigger_is_watched_once(self) -> None:
        self.assertEqual([w.get_field("trigger") for w in self.watchers()], [self.kar98k])
        self.gsc.call(BZ_STATIONS_MOD, "bz_stations_cleanup")
        self.gsc.call(BZ_STATIONS_MOD, "bz_stations_init")
        self.assertEqual(len(self.watchers()), 1)

    def test_a_stock_use_press_spends_that_press(self) -> None:
        fired = []

        def drive(_receiver: Any, name: str, args: list[Any]) -> Any:
            if name == "waittill":
                if fired:
                    raise self.Stop()
                fired.append(True)
                return (self.player,)
            return None

        self.gsc.async_driver = drive
        try:
            with self.assertRaises(self.Stop):
                self.gsc.call_on(self.watchers()[0], BZ_STATIONS_MOD, "bz_stations_watch_stock_use")
        finally:
            self.gsc.async_driver = None
        self.assertEqual(len(self.threads(self.player, "bz_stations_consume_held_use")), 1)

    def test_a_held_press_stays_spent_until_released_and_for_at_least_half_a_second(self) -> None:
        seen = self.hold_use(release_at_ms=1200)
        self.assertTrue(seen and all(flag is not UNDEFINED for _, flag in seen), seen)
        self.assertGreaterEqual(seen[-1][0], 1150)
        self.assertIs(self.player.get_field("bz_station_use_consumed"), UNDEFINED)

        # A quick tap still blocks the Station for the full 0.5 s.
        self.player.use_pressed = False
        seen = self.hold_use(release_at_ms=0)
        self.assertEqual([t for t, _ in seen], [0])
        self.assertIs(self.player.get_field("bz_station_use_consumed"), UNDEFINED)

    def test_station_refuses_to_open_within_half_a_second_of_a_wall_buy(self) -> None:
        self.assertTrue(self.press_at_perks(), "a fresh press opens the Station")

        # The Kar98k took this press 300 ms ago and Use is still held.
        self.hold_use(release_at_ms=10_000, stop_at_ms=300)
        self.assertIsNot(self.player.get_field("bz_station_use_consumed"), UNDEFINED)
        self.assertFalse(self.press_at_perks())

        # Released and pressed again: the Station opens.
        self.hold_use(release_at_ms=0)
        self.player.use_pressed = True
        self.assertTrue(self.press_at_perks())

    def test_a_stock_press_in_the_same_frame_still_wins(self) -> None:
        # The engine may deliver the Kar98k's notify after the Station's trigger on the press frame.
        def kar98k_fires() -> None:
            self.player.set_field("bz_station_use_consumed", self.gsc.sim_time_ms)

        self.assertFalse(self.press_at_perks(during_frame=kar98k_fires))

    def test_release_and_second_hold_during_cooldown_can_open_after_half_a_second(self) -> None:
        start = self.gsc.sim_time_ms
        self.hold_use(release_at_ms=100, press_again_at_ms=300, stop_at_ms=800)
        self.assertTrue(self.player.use_pressed)
        self.assertEqual(self.gsc.sim_time_ms - start, 500)
        self.assertTrue(self.press_at_perks(), "the second hold must not need another release")

    def test_leaving_the_trigger_during_stock_arbitration_cancels_the_open(self) -> None:
        def pushed_away():
            self.player.set_field("origin", GscArray([100, 100, 24]))

        self.assertFalse(self.press_at_perks(during_frame=pushed_away))

    def assert_pending_purchase_blocked(self, field: str, value: Any) -> None:
        self.player.set_field("score", 5000)
        self.assertTrue(self.press_at_perks(close=False))
        self.player.set_field(field, value)
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response_from_ui", self.player,
                      "bz_station_perks", "buy_perk:juggernog")
        self.assertEqual(self.player.get_field("score"), 5000)
        self.assertFalse(self.player.get_field("bz_station_open"))
        self.assertFalse(self.press_at_perks())

    def test_spectator_cannot_buy_or_reopen_the_station(self) -> None:
        self.assert_pending_purchase_blocked("sessionstate", "spectator")

    def test_zombified_player_cannot_buy_or_reopen_the_station(self) -> None:
        self.assert_pending_purchase_blocked("is_zombie", True)

    def test_a_spent_press_released_during_the_station_frame_opens_nothing(self) -> None:
        # #399 (v0.14.0 gate, flaky): the Station saw the held Use, waited its frame, and in that frame
        # the release cleared the spent press's timer. Live, the menu came up 0.1 s after F was let go.
        self.hold_use(release_at_ms=10_000, stop_at_ms=600)
        self.assertIsNot(self.player.get_field("bz_station_use_consumed"), UNDEFINED)

        def released() -> None:
            # What bz_stations_consume_held_use does on its release tick (tested above).
            self.player.use_pressed = False
            self.player.set_field("bz_station_use_consumed", UNDEFINED)

        self.assertFalse(self.press_at_perks(during_frame=released))

        # A new press after the release still opens the Station.
        self.player.use_pressed = True
        self.assertTrue(self.press_at_perks())


class TestBzStationUiSyncAndPurchases(unittest.TestCase):
    """Slice 2: Per-player UI dvar sync, Co-op isolation, scriptMenuResponse validation & item_purchased hook."""

    def setUp(self) -> None:
        self.dvars = FakeDvarStore()
        self.gsc = BzGscRuntime(MOD_ROOT, self.dvars)
        self.p1 = FakeEntity("PlayerOne", ent_num=0)
        self.p2 = FakeEntity("PlayerTwo", ent_num=1)
        self.p1.set_field("score", 50000)
        self.p2.set_field("score", 1500)
        self.p1.give_weapon("thompson", make_current=True)
        self.p2.give_weapon("colt", make_current=True)
        self.gsc.players.extend([self.p1, self.p2])

        self.dvars.set("bz_enabled", "1")
        self.dvars.set("bz_perks_enabled", "1")
        self.dvars.set("bz_classes_enabled", "1")
        self.dvars.set("bz_pap_enabled", "1")
        self.dvars.set("bz_elements_enabled", "0")
        self.dvars.set("bz_companions_enabled", "0")

        self.gsc.call(BZ_HOOKS_MOD, "bz_pre_init")
        self.gsc.call(BZ_HOOKS_MOD, "bz_init")

    def test_downed_guest_cannot_reimport_stock_flags_during_ui_refresh(self):
        guest = self.p2
        guest.set_field("score", 15131)
        self.p1.give_perk("specialty_armorvest")
        for action in ("buy_perk:juggernog", "buy_t2:juggernog"):
            self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", guest, "bz_station_perks", action)
        self.assertEqual(guest.get_field("score"), 7631)
        guest.set_field("is_in_laststand", True)
        self.gsc.call(r"maps\_bz_perks", "bz_perks_on_player_downed", guest)
        # The engine briefly exposes the outgoing perk before switching to spectator.
        guest.give_perk("specialty_armorvest")
        self.gsc.call(BZ_STATIONS_MOD, "bz_stations_sync_player_ui", guest)
        guest.set_field("is_in_laststand", False)
        guest.set_field("sessionstate", "spectator")
        for key in ("specialty_fastreload", "specialty_quickrevive", "specialty_rof"):
            guest.give_perk(key)
        self.gsc.call(r"maps\_bz_perks", "bz_perks_sync_stock_perks", guest)
        self.gsc.call(BZ_STATIONS_MOD, "bz_stations_sync_player_ui", guest)
        guest.clear_perks()
        guest.set_field("sessionstate", "playing")
        self.assertTrue(self.gsc.call(BZ_STATIONS_MOD, "bz_stations_open_for_player", guest, "perks"))
        self.assertEqual(guest.client_dvars["ui_bz_perk_juggernog"], "BUY 2500")
        for perk in ("juggernog", "speed_cola", "quick_revive", "double_tap"):
            self.assertEqual(guest.client_dvars["ui_bz_t2_" + perk], "REQ TIER 1")
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", guest, "bz_station_perks", "buy_t2:juggernog")
        self.assertEqual(guest.get_field("score"), 7631)
        for _ in range(2):
            self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", guest, "bz_station_perks", "buy_perk:juggernog")
            self.assertEqual(guest.get_field("score"), 5131)
        self.assertTrue(self.p1.has_perk("specialty_armorvest"))
        self.assertEqual(self.p1.get_field("score"), 50000)

    def test_open_and_close_station_menu_are_strictly_per_player_in_coop(self) -> None:
        # Clear any connect-time dvars on p2 to verify p1 opening a menu never touches p2
        self.p2.client_dvars.clear()
        self.p2.opened_menus.clear()

        opened = self.gsc.call(BZ_STATIONS_MOD, "bz_stations_open_for_player", self.p1, "perks")
        self.assertTrue(opened)
        self.assertEqual(self.p1.opened_menus, ["bz_station_perks"])
        self.assertEqual(self.p2.opened_menus, [])
        self.assertEqual(self.p2.client_dvars, {})

        # Verify p1 received live affordability dvars
        self.assertEqual(self.p1.client_dvars["ui_bz_score"], "POINTS: 50000")
        self.assertEqual(self.p1.client_dvars["ui_bz_class"], "CLASS: NONE")
        self.assertNotIn("ui_bz_class_titan", self.p1.client_dvars)
        self.assertNotIn("ui_bz_class_titan_state", self.p1.client_dvars)
        self.assertEqual(self.p1.client_dvars["ui_bz_perk_staminup"], "BUY 2000")
        self.assertEqual(self.p1.client_dvars["ui_bz_perk_mule_kick"], "BUY 4000")
        self.assertEqual(self.p1.client_dvars["ui_bz_perk_mule_kick_state"], "1")
        self.assertEqual(self.p1.client_dvars["ui_bz_t2_staminup"], "REQ TIER 1")
        self.assertEqual(self.p1.client_dvars["ui_bz_t2_staminup_state"], "0")
        self.assertEqual(self.p1.client_dvars["ui_bz_apex_second_chance"], "BUY 10000")
        self.assertIn(
            "BZ_EVENT|STATION_OPEN|player=PlayerOne;station=perks;menu=bz_station_perks;score=50000",
            self.gsc.emitted_events,
        )

        # Closing via scriptMenuResponse only closes p1's menu and ignores unrelated menus
        self.assertFalse(
            self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.p1, "pausedmenu", "close")
        )
        self.assertTrue(
            self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.p1, "bz_station_perks", "close")
        )
        self.assertEqual(self.p1.closed_menus, 1)
        self.assertEqual(self.p2.closed_menus, 0)
        self.assertFalse(self.p1.get_field("bz_station_open"))
        self.assertTrue(
            self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.p1, "bz_station_perks", "close")
        )
        self.assertEqual(self.p1.closed_menus, 1)
        self.assertEqual(self.gsc.played_local_sounds, [(self.p1, "lid_open"), (self.p1, "lid_close")])

    def test_live_payout_refreshes_only_the_open_players_offer_and_clears_the_shortfall(self) -> None:
        self.p2.set_field("score", 2499)
        self.assertTrue(self.gsc.call(BZ_STATIONS_MOD, "bz_stations_open_for_player", self.p2, "perks"))
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.p2, "bz_station_perks", "buy_perk:lightweight")
        self.assertEqual(self.p2.client_dvars["ui_bz_feedback"], "1 point short. The HUD rounds up.")
        other = self.p1.client_dvars.copy()
        self.p2.set_field("score", 2999)
        for player in (self.p1, self.p2):
            self.gsc.call(BZ_STATIONS_MOD, "bz_stations_refresh_open_balance", player)
        self.assertEqual(self.p1.client_dvars, other)
        self.assertEqual(self.p2.client_dvars["ui_bz_feedback"], "Your balance changed.")
        self.assertEqual(self.p2.client_dvars["ui_bz_score"], "POINTS: 2999")
        self.assertEqual(self.p2.client_dvars["ui_bz_perk_lightweight"], "BUY 2500")
        self.assertEqual(self.p2.client_dvars["ui_bz_perk_lightweight_state"], "1")
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.p2, "bz_station_perks", "buy_perk:lightweight")
        self.assertEqual(self.p2.get_field("score"), 499)
        self.p2.set_field("score", 999)
        self.gsc.call(BZ_STATIONS_MOD, "bz_stations_refresh_open_balance", self.p2)
        self.assertEqual(self.p2.client_dvars["ui_bz_score"], "POINTS: 999")
        self.assertEqual(self.p2.client_dvars["ui_bz_perk_lightweight"], "OWNED")
        self.assertIn("Purchased Lightweight", self.p2.client_dvars["ui_bz_feedback"])

    def test_class_and_press_refresh_in_both_directions_and_stop_on_close(self) -> None:
        for sid, price, key, ready in (("class", 7000, "ui_bz_class_titan", "SELECT 7000"),
                                       ("pap", 5000, "ui_bz_pap_single_pap", "UPGRADE 5000")):
            with self.subTest(sid=sid):
                self.p1.set_field("score", price - 1)
                self.assertTrue(self.gsc.call(BZ_STATIONS_MOD, "bz_stations_open_for_player", self.p1, sid))
                for balance, label in ((price, ready), (price - 1, f"NEED {price}")):
                    self.p1.set_field("score", balance)
                    self.gsc.call(BZ_STATIONS_MOD, "bz_stations_refresh_open_balance", self.p1)
                    self.assertEqual(self.p1.client_dvars[key], label)
                self.gsc.call(BZ_STATIONS_MOD, "bz_stations_close_for_player", self.p1)
                self.p1.set_field("score", price)
                self.gsc.call(BZ_STATIONS_MOD, "bz_stations_refresh_open_balance", self.p1)
                self.assertEqual(self.p1.client_dvars[key], f"NEED {price}")

    def test_pap_readout_reflects_funds_and_the_held_weapon(self) -> None:
        def sync_and_read():
            self.gsc.call(BZ_STATIONS_MOD, "bz_stations_sync_player_ui", self.p1, "")
            keys = ("weapon", "tier", "single_pap", "single_pap_state", "double_pap", "double_pap_state")
            return tuple(self.p1.client_dvars[f"ui_bz_pap_{key}"] for key in keys)

        self.p1.set_field("score", 4999)
        self.assertEqual(sync_and_read(), ("Thompson", "UNUPGRADED", "NEED 5000", "2", "PACK-A-PUNCH FIRST", "0"))
        self.p1.set_field("score", 5000)
        self.assertEqual(sync_and_read(), ("Thompson", "UNUPGRADED", "UPGRADE 5000", "1", "PACK-A-PUNCH FIRST", "0"))

        self.p1.give_weapon("zombie_thompson_upgraded", make_current=True)
        self.p1.set_field("score", 4999)
        self.assertEqual(sync_and_read(), ("Thompson", "PACK-A-PUNCH I", "UPGRADED", "3", "NEED 5000", "2"))

        self.p1.current_weapon = "none"
        self.assertEqual(sync_and_read(), ("NONE", "NO PRIMARY", "HOLD A PRIMARY", "0", "HOLD A PRIMARY", "0"))

    def test_valid_purchases_deduct_score_dispatch_item_purchased_and_sync_ui(self) -> None:
        purchased_log: list[tuple[str, str, str, int, str]] = []

        def on_purchased(_self: Any, ctx: GscStruct) -> None:
            res = ctx.get_field("result")
            purchased_log.append(
                (
                    ctx.get_field("player").get_field("name"),
                    ctx.get_field("category"),
                    ctx.get_field("item_id"),
                    int(res.get_field("cost")),
                    ctx.get_field("weapon_name"),
                )
            )

        self.gsc.call(
            BZ_HOOKS_MOD,
            "bz_register_hook",
            "item_purchased",
            self.gsc.register_py_callback("on_item_purchased_all", on_purchased),
            "core",
        )

        # 1. Buy Stamin-Up (2000) -> 48000 remaining
        self.assertTrue(
            self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.p1, "bz_station_perks", "buy_perk:staminup")
        )
        self.assertEqual(self.p1.get_field("score"), 48000)
        self.assertEqual(self.p1.client_dvars["ui_bz_perk_staminup"], "OWNED")
        self.assertEqual(self.p1.client_dvars["ui_bz_perk_staminup_state"], "3")
        self.assertEqual(self.p1.client_dvars["ui_bz_t2_staminup"], "UPGRADE 4000")
        self.assertEqual(self.p1.client_dvars["ui_bz_t2_staminup_state"], "1")

        # 2. Upgrade Stamin-Up II (4000) -> 44000 remaining
        self.assertTrue(
            self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.p1, "bz_station_perks", "buy_t2:staminup")
        )
        self.assertEqual(self.p1.get_field("score"), 44000)
        self.assertEqual(self.p1.client_dvars["ui_bz_t2_staminup"], "OWNED")

        # 3. Stock Juggernog picked up from stock machine unlocks Juggernog II automatically
        self.p1.give_perk("specialty_armorvest")
        self.gsc.call(BZ_STATIONS_MOD, "bz_stations_sync_player_ui", self.p1)
        self.assertEqual(self.p1.client_dvars["ui_bz_perk_juggernog"], "OWNED")
        self.assertEqual(self.p1.client_dvars["ui_bz_t2_juggernog"], "UPGRADE 5000")
        self.assertTrue(
            self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.p1, "bz_station_perks", "buy_t2:juggernog")
        )
        self.assertEqual(self.p1.get_field("score"), 39000)

        # 4. Buy Apex Perk Second Chance (10000) -> 29000 remaining
        self.assertTrue(
            self.gsc.call(
                BZ_HOOKS_MOD, "bz_on_menu_response", self.p1, "bz_station_perks", "buy_apex:second_chance"
            )
        )
        self.assertEqual(self.p1.get_field("score"), 29000)
        self.assertEqual(self.p1.client_dvars["ui_bz_apex_second_chance"], "OWNED")

        # 5. Buy Titan Class (7000) -> 22000 remaining
        self.assertTrue(self.gsc.call(BZ_STATIONS_MOD, "bz_stations_open_for_player", self.p1, "class"))
        self.assertEqual(self.p1.client_dvars["ui_bz_feedback"], "A new class replaces your current class.")
        self.assertTrue(
            self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.p1, "bz_station_class", "buy_class:titan")
        )
        self.assertEqual(self.p1.get_field("score"), 22000)
        self.assertEqual(self.p1.client_dvars["ui_bz_class"], "CLASS: Titan")
        self.assertEqual(self.p1.client_dvars["ui_bz_class_titan"], "ACTIVE")
        self.assertEqual(self.p1.client_dvars["ui_bz_class_titan_state"], "4")
        self.assertEqual(self.p1.client_dvars["ui_bz_class_assassin"], "SWAP 7000")
        self.assertEqual(self.p1.client_dvars["ui_bz_class_assassin_state"], "1")
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.p1, "bz_station_class", "close")

        # 6. Top up score and buy Single PaP (5000) -> Double PaP (5000 test cap) -> PaP Cluster Grenade
        self.p1.set_field("score", 35000)
        self.p1.give_perk("specialty_altmelee")
        self.assertTrue(
            self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.p1, "bz_station_pap", "buy_pap:single_pap")
        )
        self.assertEqual(self.p1.get_field("score"), 30000)
        self.assertEqual(self.p1.client_dvars["ui_bz_pap_tier"], "PACK-A-PUNCH I")
        self.assertEqual(self.p1.client_dvars["ui_bz_pap_single_pap"], "UPGRADED")
        self.assertEqual(self.p1.client_dvars["ui_bz_pap_double_pap"], "UPGRADE 5000")

        self.assertTrue(
            self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.p1, "bz_station_pap", "buy_pap:double_pap")
        )
        self.assertEqual(self.p1.get_field("score"), 25000)
        self.assertEqual(self.p1.client_dvars["ui_bz_pap_tier"], "PACK-A-PUNCH II")
        self.assertEqual(self.p1.client_dvars["ui_bz_pap_double_pap"], "MAXED (II)")
        self.assertEqual(self.p1.client_dvars["ui_bz_pap_double_pap_state"], "5")

        # The PaP Cluster Grenade moved to the Pack-a-Punch Station (ADR-0011).
        self.assertEqual(self.p1.client_dvars["ui_bz_pap_pap_cluster"], "UPGRADE 5000")
        self.assertTrue(
            self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.p1, "bz_station_pap", "buy_pap:pap_cluster")
        )
        self.assertEqual(self.p1.get_field("score"), 20000)
        self.assertEqual(self.p1.client_dvars["ui_bz_pap_pap_cluster"], "OWNED")

        self.assertEqual(
            purchased_log,
            [
                ("PlayerOne", "perk", "staminup", 2000, "thompson"),
                ("PlayerOne", "perk_t2", "staminup", 4000, "thompson"),
                ("PlayerOne", "perk_t2", "juggernog", 5000, "thompson"),
                ("PlayerOne", "apex", "second_chance", 10000, "thompson"),
                ("PlayerOne", "class", "titan", 7000, "thompson"),
                ("PlayerOne", "pap", "single_pap", 5000, "thompson"),
                ("PlayerOne", "pap", "double_pap", 5000, "thompson"),
                ("PlayerOne", "pap", "pap_cluster", 5000, "thompson"),
            ],
        )
        sounds = ["cha_ching"] * 4 + ["lid_open", "cha_ching", "lid_close"] + ["cha_ching"] * 3
        self.assertEqual(self.gsc.played_local_sounds, [(self.p1, sound) for sound in sounds])
        self.assertIn(
            "BZ_EVENT|STATION_PURCHASE|player=PlayerOne;menu=bz_station_perks;category=perk;item=staminup;status=ok;cost=2000;score=48000",
            self.gsc.emitted_events,
        )

    def test_every_perk_tier_2_apex_and_class_shows_and_deducts_the_retiered_price(self) -> None:
        """#125: label, exact debit and the one-point-short rejection for every re-tiered item."""
        tier_2 = {
            "juggernog": (2500, 5000), "speed_cola": (3000, 6000), "double_tap": (2000, 4000),
            "quick_revive": (1500, 3000), "staminup": (2000, 4000), "mule_kick": (4000, 8000), "ap": (3000, 6000),
            "lightweight": (2500, 5000), "brawler": (2500, 5000),
        }
        cases = [("bz_station_perks", f"buy_t2:{p}", f"ui_bz_t2_{p}", "UPGRADE", t2, f"buy_perk:{p}", t1)
                 for p, (t1, t2) in tier_2.items()]
        cases += [("bz_station_perks", f"buy_apex:{a}", f"ui_bz_apex_{a}", "BUY", 10000, None, 0)
                  for a in ("double_ammo", "lightweight_heavy", "second_chance", "blast_shield", "grenadier", "lucky")]
        cases += [("bz_station_class", f"buy_class:{c}", f"ui_bz_class_{c}", "SELECT", 7000, None, 0)
                  for c in ("medic", "titan", "assassin", "broker")]
        for menu, token, dvar, verb, price, prereq, prereq_price in cases:
            with self.subTest(token=token):
                player = FakeEntity("Buyer", ent_num=2)
                player.give_weapon("thompson", make_current=True)
                player.set_field("score", prereq_price + price - 1)
                if menu == "bz_station_class":
                    self.assertTrue(self.gsc.call(BZ_STATIONS_MOD, "bz_stations_open_for_player", player, "class"))
                if prereq is not None:
                    self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", player, menu, prereq)
                self.assertEqual(player.get_field("score"), price - 1)
                self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", player, menu, token)
                self.assertEqual(player.get_field("score"), price - 1, "one point short must not buy")
                self.assertEqual(player.client_dvars[dvar], f"NEED {price}")
                self.assertEqual(player.client_dvars[f"{dvar}_state"], "2")
                player.set_field("score", price + 10)
                self.gsc.call(BZ_STATIONS_MOD, "bz_stations_sync_player_ui", player)
                self.assertEqual(player.client_dvars[dvar], f"{verb} {price}")
                self.assertEqual(player.client_dvars[f"{dvar}_state"], "1")
                self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", player, menu, token)
                self.assertEqual(player.get_field("score"), 10)
                self.assertIn(player.client_dvars[dvar], ("OWNED", "ACTIVE"))
                self.assertEqual(player.client_dvars[f"{dvar}_state"], "4" if verb == "SELECT" else "3")

    def test_static_menu_and_readme_text_matches_the_retiered_economy_and_balance(self) -> None:
        ui = MOD_ROOT / "ui"
        class_menu = (ui / "bz_station_class.menu").read_text(encoding="ascii")
        self.assertIn('"CLASS ALTAR"', class_menu)
        self.assertIn("reserve magazine every 23 seconds", class_menu)
        self.assertIn("survives a down and carries between Gauntlet Stages", class_menu)
        for price in ("5000", "7000"):
            self.assertNotIn(price, class_menu)
        perks_menu = (ui / "bz_station_perks.menu").read_text(encoding="ascii")
        self.assertIn('"APEX PERKS"', perks_menu)
        for stale in ("5000", "8000", "10000"):
            self.assertNotIn(stale, perks_menu)
        arsenal = "\n".join(
            line for line in (ui / "bz_station_arsenal.menu").read_text(encoding="ascii").splitlines()
            if not line.lstrip().startswith("//")
        )
        # Inline text rectangles need both alignment fields before the linker reads "type".
        for rect in ("titleRect", "descRect"):
            self.assertIn(f"rect {rect} HORIZONTAL_ALIGN_DEFAULT VERTICAL_ALIGN_DEFAULT type ITEM_TYPE_TEXT", arsenal)
        for stale in ("buy_element:", "buy_gear:", "buy_pap:", "Acid Sprayer", "War Club", "Portal Grenade"):
            self.assertNotIn(stale, arsenal)
        self.assertIn("buy_pap:pap_cluster", (ui / "bz_station_pap.menu").read_text(encoding="ascii"))
        readme = (MOD_ROOT.parent / "README.md").read_text(encoding="utf-8")
        for row in (
            "| Class (any) | Class Altar | 7,000 |", "| Apex Perk (any) | Specialty Perk Station | 10,000 |",
            "| Bowie Knife | Wall buy (Der Riese: its stock wall buy) | 3,000 |", "| Juggernog | 2,500 | 5,000 |",
            "| Speed Cola | 3,000 | 6,000 |", "| Double Tap | 2,000 | 4,000 |", "| Quick Revive | 1,500 | 3,000 |",
            "| Stamin-Up | 2,000 | 4,000 |", "| Mule Kick | 4,000 | 8,000 |", "| Armor Piercing | 3,000 | 6,000 |",
            "| Brawler | 2,500 | 5,000 |",
        ):
            self.assertIn(row, readme)

    def test_refusal_explains_a_rounded_hud_without_changing_the_price_or_balance(self) -> None:
        for score in (2491, 2495, 2499, 2490):
            with self.subTest(score=score):
                self.p2.set_field("score", score)
                self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.p2, "bz_station_perks", "buy_perk:lightweight")
                gap = 2500 - score
                noun = "point" if gap == 1 else "points"
                message = f"{gap} {noun} short. The HUD rounds up." if gap < 10 else "Need 2500 pts for Lightweight"
                self.assertEqual(self.p2.client_dvars["ui_bz_feedback"], message)
                self.assertEqual(self.p2.client_dvars["ui_bz_score"], f"POINTS: {score}")
                self.assertEqual(self.p2.client_dvars["ui_bz_perk_lightweight"], "NEED 2500")
                self.assertEqual(self.p2.get_field("score"), score)
        # A discounted price need not be a multiple of ten. Even a six
        # point gap is unambiguous if the HUD is still below the price.
        res = GscStruct()
        res.set_field("status", "insufficient_points")
        res.set_field("cost", 1875)
        res.set_field("remaining_score", 1869)
        res.set_field("feedback", "Need 1875 pts")
        self.assertEqual(self.gsc.call(BZ_STATIONS_MOD, "bz_stations_format_feedback", "perk", "lightweight", res),
                         "Need 1875 pts")
        res.set_field("remaining_score", 1871)
        self.assertEqual(self.gsc.call(BZ_STATIONS_MOD, "bz_stations_format_feedback", "perk", "lightweight", res),
                         "4 points short. The HUD rounds up.")

    def test_rejected_purchases_and_disabled_gates_never_deduct_score_or_fire_hook(self) -> None:
        hook_calls: list[str] = []
        self.gsc.call(
            BZ_HOOKS_MOD,
            "bz_register_hook",
            "item_purchased",
            self.gsc.register_py_callback("no_fire", lambda _s, ctx: hook_calls.append(ctx.get_field("item_id"))),
            "core",
        )

        # Insufficient points on p2 (1500 < 2000)
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.p2, "bz_station_perks", "buy_perk:staminup")
        self.assertEqual(self.p2.get_field("score"), 1500)
        self.assertIn("Need 2000", self.p2.client_dvars["ui_bz_feedback"])
        self.assertEqual(self.p2.client_dvars["ui_bz_perk_staminup_state"], "2")

        # Missing prereq: Tier 2 without Tier 1, Double PaP without PaP, PaP Bowie without Bowie
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.p1, "bz_station_perks", "buy_t2:mule_kick")
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.p1, "bz_station_pap", "buy_pap:double_pap")
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.p1, "bz_station_arsenal", "buy_pap:pap_bowie")
        self.assertEqual(self.p1.get_field("score"), 50000)

        # Disabled Feature Gate rejects buy_class:* even with plenty of points
        self.dvars.set("bz_classes_enabled", "0")
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.p1, "bz_station_class", "buy_class:broker")
        self.assertEqual(self.p1.get_field("score"), 50000)
        self.assertIn(
            "BZ_EVENT|STATION_PURCHASE|player=PlayerOne;menu=bz_station_class;category=class;item=broker;status=gate_disabled;cost=0;score=50000",
            self.gsc.emitted_events,
        )

        # Invalid item token
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.p1, "bz_station_perks", "buy_perk:bogus_perk")
        self.assertEqual(self.p1.get_field("score"), 50000)
        self.assertEqual(hook_calls, [])

        # Already owned rejection
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.p1, "bz_station_perks", "buy_perk:ap")
        self.assertEqual(self.p1.get_field("score"), 47000)
        self.assertEqual(hook_calls, ["ap"])
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.p1, "bz_station_perks", "buy_perk:ap")
        self.assertEqual(self.p1.get_field("score"), 47000)
        self.assertEqual(hook_calls, ["ap"])
        self.assertEqual(
            self.gsc.played_local_sounds,
            [(self.p2, "no_cha_ching")]
            + [(self.p1, "no_cha_ching")] * 5
            + [(self.p1, "cha_ching"), (self.p1, "no_cha_ching")],
        )


SCRIPT_MENU_RESP_RE = re.compile(r'scriptMenuResponse\s+"([^"]+)"\s*;')

EXPECTED_MENU_TOKENS: dict[str, set[str]] = {
    "bz_station_perks": {
        "buy_perk:juggernog",
        "buy_perk:speed_cola",
        "buy_perk:double_tap",
        "buy_perk:quick_revive",
        "buy_perk:staminup",
        "buy_perk:mule_kick",
        "buy_perk:ap",
        "buy_apex:lucky",
        "buy_t2:juggernog",
        "buy_t2:speed_cola",
        "buy_t2:double_tap",
        "buy_t2:quick_revive",
        "buy_t2:staminup",
        "buy_t2:mule_kick",
        "buy_t2:ap",
        "buy_perk:lightweight",
        "buy_t2:lightweight",
        "buy_perk:brawler",
        "buy_t2:brawler",
        "buy_apex:double_ammo",
        "buy_apex:lightweight_heavy",
        "buy_apex:second_chance",
        "buy_apex:blast_shield",
        "buy_apex:grenadier",
        "close",
    },
    "bz_station_class": {
        "buy_class:medic",
        "buy_class:titan",
        "buy_class:assassin",
        "buy_class:broker",
        "close",
    },
    # Companions plus Gauntlet-only Requisitions (Gauntlet ADR-0005).
    "bz_station_arsenal": {
        "buy_companion:hire",
        "buy_companion:upgrade_1",
        "buy_companion:upgrade_2",
        "buy_companion:upgrade_3",
        "buy_requisition:supply_drop",
        "buy_requisition:adrenaline",
        "buy_requisition:apex_insurance",
        "close",
    },
    "bz_station_pap": {
        "buy_pap:single_pap",
        "buy_pap:double_pap",
        "buy_pap:pap_cluster",
        "close",
    },
}


class TestBzStationPrerequisiteFeedback(unittest.TestCase):
    def test_every_prerequisite_is_named(self) -> None:
        gsc = BzGscRuntime(MOD_ROOT, FakeDvarStore())
        for category, item, expected in (
            ("perk_t2", "juggernog", "Buy Juggernog first"),
            ("perk_t2", "mule_kick", "Buy Mule Kick first"),
            ("pap", "single_pap", "Hold a gun to Pack-a-Punch it"),
            ("pap", "double_pap", "Hold a Pack-a-Punched gun for Double Pack-a-Punch"),
        ):
            with self.subTest(item=item):
                res = gsc.call(BZ_STATIONS_MOD, "bz_make_purchase_result", "missing_prereq", item, 5000, 50000)
                self.assertEqual(gsc.call(BZ_STATIONS_MOD, "bz_stations_format_feedback", category, item, res), expected)


class TestBzStationMenusManifestAndWaw17Compliance(unittest.TestCase):
    """Slice 3: .menu structural/ASCII/token validation, manifest registration, and WaW 1.7 GSC compliance."""

    def test_perk_badges_have_a_clear_column_beside_every_name_and_effect(self) -> None:
        menu = (MOD_ROOT / "ui" / "bz_station_perks.menu").read_text(encoding="ascii")
        rows = menu.split('PERK_STATES("stat_')[1:]
        self.assertEqual(len(rows), 9 + 9 + 6)
        for row in rows:
            with self.subTest(perk=row.split('"', 1)[0]):
                x, y, w, h = map(int, row.split(",")[1].split())
                badge = row.split("BZ_ST_ICON(")[1].split(",")[0]
                left, top, width, height = map(int, badge.split())
                self.assertGreaterEqual(left, x)
                self.assertGreaterEqual(top, y)
                self.assertLessEqual(top + height, y + h)
                button = row.split("BZ_ST_ROW_BUTTON(")[1].split(")")[0]
                inset, baseline = map(int, button.rsplit(",", 2)[1:])
                name_left = x + inset
                self.assertGreaterEqual(name_left, left + width + 4)
                effects = re.findall(r'PERK_EFFECT\((\d+) (\d+) (\d+) \d+, "[^"]+", (\d+),', row)
                self.assertTrue(effects)
                previous = y + baseline
                for start, top, span, offset in effects:
                    self.assertEqual(int(start), name_left)
                    self.assertLessEqual(int(start) + int(span), x + w)
                    line = int(top) + int(offset)
                    self.assertGreaterEqual(line - previous, 11)
                    self.assertLess(line, y + h)
                    previous = line

    def test_all_four_station_menus_are_ascii_balanced_non_fullscreen_and_complete(self) -> None:
        import verify_hud_menus

        ui_dir = MOD_ROOT / "ui"
        for menu_name, expected_tokens in EXPECTED_MENU_TOKENS.items():
            menu_path = ui_dir / f"{menu_name}.menu"
            self.assertTrue(menu_path.is_file(), f"Missing station menu file: {menu_path}")

            text = menu_path.read_text(encoding="latin1")
            self.assertEqual(
                verify_hud_menus.validate_menu_braces(text, filename=menu_path.name),
                [],
                f"Unbalanced braces in {menu_path.name}",
            )
            non_ascii = [ch for ch in text if ord(ch) > 126 or (ord(ch) < 32 and ch not in "\t\r\n")]
            self.assertEqual(non_ascii, [], f"Non-ASCII chars in {menu_path.name}: {non_ascii!r}")

            self.assertIn(f'name\t\t\t"{menu_name}"', text)
            self.assertRegex(text, r"fullscreen\s+0\b")
            self.assertIn("onEsc", text)
            for dvar in ("ui_bz_score", "ui_bz_feedback"):
                self.assertTrue(
                    f'exp\t\t\t\ttext( dvarString( "{dvar}" ) );' in text or f'BZ_ST_LIVE("{dvar}")' in text,
                    f"Missing live {dvar} binding in {menu_path.name}",
                )
            # Every WaW 1.7 `exp text(...)` directive must be semicolon-terminated for linker_pc.exe
            for line in text.splitlines():
                if "exp" in line and "text(" in line:
                    self.assertTrue(
                        line.rstrip().endswith(";"),
                        f"Missing trailing semicolon on exp text() in {menu_path.name}: {line}",
                    )

            found_tokens = set(SCRIPT_MENU_RESP_RE.findall(text))
            self.assertEqual(
                found_tokens,
                expected_tokens,
                f"scriptMenuResponse token set mismatch in {menu_path.name}",
            )

        # The Squad Station has only the Companion section and the new name (ADR-0011).
        arsenal_text = (ui_dir / "bz_station_arsenal.menu").read_text(encoding="latin1")
        self.assertIn('"SQUAD COMPANIONS"', arsenal_text)
        self.assertIn('"SQUAD STATION"', arsenal_text)
        for heading in ("MELEE & ORDNANCE UPGRADES", "SPECIAL PRIMARIES", "MELEE SLOT & GEAR", "ARSENAL"):
            self.assertNotIn(f'"{heading}', arsenal_text)

        # Verify the Mule Kick II row names the upgrade and its fourth primary slot.
        perks_text = (ui_dir / "bz_station_perks.menu").read_text(encoding="latin1")
        self.assertIn('"stat_t2_mule_kick", "Mule Kick II"', perks_text)
        self.assertRegex(
            perks_text,
            r'PERK_EFFECT\([^\n]+"4 primaries"[^\n]+\)\s+itemDef\s+\{\s+name\s+"btn_t2_mule_kick"',
        )

    def test_every_menu_script_response_token_executes_cleanly_in_stations_gsc(self) -> None:
        dvars = FakeDvarStore()
        gsc = BzGscRuntime(MOD_ROOT, dvars)
        dvars.set("bz_enabled", "1")
        dvars.set("bz_perks_enabled", "1")
        dvars.set("bz_classes_enabled", "1")
        dvars.set("bz_pap_enabled", "1")
        dvars.set("bz_elements_enabled", "1")
        dvars.set("bz_companions_enabled", "1")

        player = FakeEntity("TokenTester", ent_num=0)
        player.set_field("origin", GscArray([0.0, 0.0, 0.0]))
        player.set_field("score", 500000)
        player.give_perk("specialty_altmelee")
        player.give_weapon("thompson", make_current=True)
        gsc.players.append(player)

        gsc.call(BZ_HOOKS_MOD, "bz_pre_init")
        gsc.call(BZ_HOOKS_MOD, "bz_init")

        ui_dir = MOD_ROOT / "ui"
        # Replay purchase prerequisites before their upgrades.
        for menu_name in EXPECTED_MENUS:
            text = (ui_dir / f"{menu_name}.menu").read_text(encoding="latin1")
            tokens = SCRIPT_MENU_RESP_RE.findall(text)
            if "buy_companion:hire" in tokens:
                tokens.remove("buy_companion:hire")
                tokens.insert(tokens.index("buy_companion:upgrade_1"), "buy_companion:hire")
            seen: set[str] = set()
            for tok in tokens:
                if tok == "close" or tok in seen:
                    continue
                seen.add(tok)
                if tok in ("buy_companion:upgrade_2", "buy_companion:upgrade_3"):
                    # Upgrade rows 2 and 3 act on the second and third hired Companion.
                    gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", player, menu_name, "buy_companion:hire")
                prev_len = len(gsc.emitted_events)
                handled = gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", player, menu_name, tok)
                self.assertTrue(handled, f"Menu token {menu_name}/{tok} was not handled")
                new_events = gsc.emitted_events[prev_len:]
                # This fixture is Enhanced Mode. Even a forged Gauntlet click must be refused.
                expected = "unavailable" if tok.startswith("buy_requisition:") else "ok"
                self.assertTrue(
                    any(f"status={expected};" in ev for ev in new_events),
                    f"Menu token {menu_name}/{tok} expected {expected}: {new_events}",
                )

    def test_mod_csv_and_patch_menus_register_all_station_menus_with_zero_fx_bloat(self) -> None:
        patch_menus = (MOD_ROOT / "ui" / "patch_menus.txt").read_text(encoding="latin1")
        mod_csv = (MOD_ROOT / "mod.csv").read_text(encoding="latin1")

        for menu_name in EXPECTED_MENUS:
            rel = f"ui/scriptmenus/{menu_name}.menu"
            self.assertIn(f'loadMenu {{ "{rel}" }}', patch_menus)
            self.assertIn(f"menufile,{rel}", mod_csv)

        self.assertIn("rawfile,maps/_bz_stations.gsc", mod_csv)
        # Enforce 400-FX budget discipline: zero FX, weapon, or model entries in mod.csv
        for line in mod_csv.splitlines():
            stripped = line.strip().lower()
            if not stripped or stripped.startswith("//"):
                continue
            self.assertFalse(
                stripped.startswith(("fx,", "weapon,", "xmodel,")),
                f"Forbidden asset type in mod.csv (400-FX safety): {line}",
            )

    def test_raw_ui_overlay_preserves_and_restores_stock_files(self) -> None:
        import build_mod
        from tempfile import TemporaryDirectory

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            stage_dir = root / "mods" / "waw_gauntlet"
            raw_ui = root / "raw" / "ui"
            (stage_dir / "ui" / "scriptmenus").mkdir(parents=True)
            raw_ui.mkdir(parents=True)

            stock_patch = raw_ui / "patch_menus.txt"
            stock_patch.write_bytes(b"// stock patch_menus\n")
            (stage_dir / "ui" / "patch_menus.txt").write_bytes(b"// patched patch_menus\n")
            (stage_dir / "ui" / "scriptmenus" / "bz_station_perks.menu").write_bytes(b"// perks\n")

            backups = build_mod._overlay_staged_ui_into_raw(stage_dir=stage_dir, tools_root=root)
            self.assertEqual(stock_patch.read_bytes(), b"// patched patch_menus\n")
            self.assertTrue((raw_ui / "scriptmenus" / "bz_station_perks.menu").is_file())

            build_mod._restore_raw_ui_overlay(backups)
            self.assertEqual(stock_patch.read_bytes(), b"// stock patch_menus\n")
            self.assertFalse((raw_ui / "scriptmenus" / "bz_station_perks.menu").exists())

    def test_bz_stations_and_hooks_are_waw17_compliant(self) -> None:
        gsc = BzGscRuntime(MOD_ROOT, FakeDvarStore())

        for path in (BZ_STATIONS_PATH, BZ_HOOKS_PATH):
            source = path.read_text(encoding="latin1")
            tokenize(source, filename=str(path))
            code_only = "\n".join(line.split("//", 1)[0] for line in source.splitlines())
            self.assertIsNone(re.search(r"\bforeach\b", code_only), f"Forbidden foreach in {path.name}")

        stations_mod = gsc.load_module(BZ_STATIONS_MOD)
        sync_station_funcs = (
            "bz_stations_register",
            "bz_stations_pre_init",
            "bz_stations_init",
            "bz_stations_spawn_one",
            "bz_stations_cleanup",
            "bz_stations_sync_player_ui",
            "bz_stations_open_for_player",
            "bz_stations_on_menu_response",
            "bz_stations_on_player_connect",
            "bz_stations_on_player_spawned",
            "bz_stations_on_player_downed",
        )
        for fn_name in sync_station_funcs:
            self.assertIn(fn_name, stations_mod, f"Missing {fn_name}() in _bz_stations.gsc")
            self.assertFalse(
                _ast_contains_method_call(stations_mod[fn_name].body, "endon"),
                f"Forbidden endon() inside synchronous caller {fn_name}()",
            )

        hooks_mod = gsc.load_module(BZ_HOOKS_MOD)
        self.assertIn("bz_on_item_purchased", hooks_mod)
        self.assertFalse(
            _ast_contains_method_call(hooks_mod["bz_on_item_purchased"].body, "endon"),
            "Forbidden endon() inside synchronous caller bz_on_item_purchased()",
        )

    def test_p2o_t9_human_weapon_names_aligned_footers_and_phase3_visibility(self) -> None:
        import build_mod as bm

        gsc = BzGscRuntime(MOD_ROOT, FakeDvarStore())
        expected_names = {
            "bz_acid_sprayer": "Acid Sprayer",
            "bz_cryo_cannon": "Cryo Cannon",
            "bz_multi_crossbow": "Multi-Crossbow",
            "zombie_thompson": "Thompson",
            "zombie_thompson_upgraded": "Thompson (PaP)",
            "ray_gun_upgraded": "Ray Gun (PaP)",
            "tesla_gun": "Wunderwaffe DG-2",
            "zombie_type99_rifle": "Type 99",
            "type99_rifle_scoped_zombie": "Scoped Type 99",
            "zombie_doublebarrel_sawed": "Sawed-Off Shotgun",
            "doublebarrel_sawed_grip": "Sawed-Off Shotgun",
        }
        for raw_w, display_w in expected_names.items():
            self.assertEqual(gsc.call(BZ_STATIONS_MOD, "bz_stations_get_weapon_display_name", raw_w), display_w)

        # Per-menu build-parity footer rect matches each panel's bottom border
        pap_stamped = bm.stamp_bz_station_menu_build_parity(
            (MOD_ROOT / "ui" / "bz_station_pap.menu").read_text(encoding="latin1"),
            "0.9.0-test",
        )
        self.assertIn("rect\t\t\t76 462 488 14", pap_stamped)
        squad_stamped = bm.stamp_bz_station_menu_build_parity(
            (MOD_ROOT / "ui" / "bz_station_arsenal.menu").read_text(encoding="latin1"),
            "0.9.0-test",
        )
        self.assertIn("rect\t\t\t34 302 572 14", squad_stamped)
        perks_stamped = bm.stamp_bz_station_menu_build_parity(
            (MOD_ROOT / "ui" / "bz_station_perks.menu").read_text(encoding="latin1"),
            "0.9.0-test",
        )
        self.assertIn("rect\t\t\t30 465 580 14", perks_stamped)

        # Phase 3 companions panel follows the host gate, mirrored per client (co-op guests included)
        arsenal_text = (MOD_ROOT / "ui" / "bz_station_arsenal.menu").read_text(encoding="latin1")
        self.assertGreaterEqual(arsenal_text.count('dvarInt( "ui_bz_companions_enabled" ) == 1'), 4)
        self.assertEqual(arsenal_text.count('dvarInt( "bz_companions_enabled" )'), 0)


if __name__ == "__main__":
    unittest.main()
