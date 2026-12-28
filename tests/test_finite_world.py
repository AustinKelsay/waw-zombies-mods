"""Unit tests for map-agnostic spatial memory, interactables, and unified world state."""
from __future__ import annotations

import json
import math
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from waw_harness.finite_world import (
    Interactable,
    InteractableRegistry,
    SpatialMap,
    WorldState,
)
from waw_harness.logtail import LogEvent, LogTail
from waw_harness import playerbot_combat as combat


def _event(family: str, event_type: str, offset: int = 0, **fields: object) -> LogEvent:
    str_fields = {k: str(v) for k, v in fields.items()}
    raw_payload = ";".join(f"{k}={v}" for k, v in str_fields.items())
    return LogEvent(
        family=family,
        event_type=event_type,
        fields=str_fields,
        raw=f"{family}|{event_type}|{raw_payload}",
        offset=offset,
    )


class InteractableTests(unittest.TestCase):
    def test_properties_and_round_trip(self):
        item = Interactable("barrier", "door:178/574", 177.0, 607.0, 51.0, cost=1000, is_open=False, source="probe")
        self.assertEqual(item.xy, (177.0, 607.0))
        self.assertEqual(item.xyz, (177.0, 607.0, 51.0))
        restored = Interactable.from_dict(json.loads(json.dumps(item.to_dict())))
        self.assertEqual(restored, item)


class SpatialMapTests(unittest.TestCase):
    def test_ingest_wall_probe_and_needs_wall_scan(self):
        spatial = SpatialMap()
        self.assertTrue(spatial.needs_wall_scan((0.0, 0.0, 51.0)))

        # 16 rays: east=100, north=200, west=300, south=400, intermediate interpolated
        dists = [100, 125, 150, 175, 200, 225, 250, 275, 300, 325, 350, 375, 400, 325, 250, 175]
        ok = spatial.ingest_wall_probe(
            {"x": "0", "y": "0", "floor": "1", "walls": ",".join(str(d) for d in dists)},
            engine_ms=1000,
        )
        self.assertTrue(ok)
        self.assertEqual(spatial.scan_count, 1)

        # Within ~85u XY and 75u Z -> no new scan needed
        self.assertFalse(spatial.needs_wall_scan((50.0, 50.0, 51.0)))
        # Beyond 85u XY -> needs scan
        self.assertTrue(spatial.needs_wall_scan((120.0, 0.0, 51.0)))
        # Different floor (z=195 vs floor+50=51, diff=144 > 75) -> needs scan
        self.assertTrue(spatial.needs_wall_scan((0.0, 0.0, 195.0)))

    def test_ingest_wall_probe_rejects_malformed(self):
        spatial = SpatialMap()
        self.assertFalse(spatial.ingest_wall_probe({"x": "0", "y": "0", "floor": "1", "walls": "100,200"}))
        self.assertFalse(spatial.ingest_wall_probe({"x": "bad", "y": "0", "floor": "1", "walls": ",".join(["100"] * 16)}))
        self.assertEqual(spatial.scan_count, 0)

    def test_descent_requires_a_clear_landing_on_the_goal_floor(self):
        spatial = SpatialMap()
        eye, target = (23, 99, 153), (61, 521, 65)
        fields = dict(x="23", y="99", floor="93", walls=",".join(["400"] * 16))
        spatial.ingest_wall_probe(fields)
        self.assertIsNone(spatial.descent_heading(eye, target, (), 100))
        # The diagonal opens onto the lower floor. Straight ahead is a
        # deep pit, and another low spot lies beyond a wall.
        fields["drops"] = "0,0,95,95,206," + ",".join(["0"] * 11)
        fields["walls"] = "400,400,400,50," + ",".join(["400"] * 12)
        spatial.ingest_wall_probe(fields)
        spatial = SpatialMap.from_snapshot(spatial.snapshot())
        with self.assertRaisesRegex(ValueError, "ground probes"):
            spatial.record_wall_scan(23, 99, 143, 93, [400] * 16, drops=(95,) * 17)
        self.assertAlmostEqual(spatial.descent_heading(eye, target, (), 100), 45)
        self.assertIsNone(spatial.descent_heading(eye, (61, 521, 153), (), 100))
        enemy = combat.ZombieTarget(2, (123, 200, 50))
        self.assertIsNone(spatial.descent_heading(eye, target, (enemy,), 100))
        spatial.record_stall(eye, math.pi / 4, 100)
        self.assertIsNone(spatial.descent_heading(eye, target, (), 150))

    def test_ray_clearance_interpolation_and_offset_adjustment(self):
        spatial = SpatialMap()
        dists = [100, 200, 400, 400, 400, 400, 400, 400, 400, 400, 400, 400, 400, 400, 400, 300]
        spatial.record_wall_scan(0.0, 0.0, 50.0, 0.0, dists, engine_ms=500)

        # Exact cardinal ray 0 (east = 0 deg)
        self.assertAlmostEqual(spatial.ray_clearance((0.0, 0.0, 50.0), 0.0), 100.0, places=3)
        # Halfway between ray 0 (100) and ray 1 (200) -> 11.25 deg -> 150.0
        self.assertAlmostEqual(
            spatial.ray_clearance((0.0, 0.0, 50.0), math.radians(11.25)), 150.0, places=3
        )
        # Wraparound between ray 15 (300) and ray 0 (100) -> -11.25 deg -> 200.0
        self.assertAlmostEqual(
            spatial.ray_clearance((0.0, 0.0, 50.0), math.radians(-11.25)), 200.0, places=3
        )
        # Moving 30u east (toward east wall) reduces east clearance from 100 to 70
        self.assertAlmostEqual(spatial.ray_clearance((30.0, 0.0, 50.0), 0.0), 70.0, places=3)
        # Moving 120u east clamps to 0.0
        self.assertAlmostEqual(spatial.ray_clearance((120.0, 0.0, 50.0), 0.0), 0.0, places=3)
        # Moving 50u west (away from east wall) modestly increases east clearance (clamped <= 400)
        c_away = spatial.ray_clearance((-50.0, 0.0, 50.0), 0.0)
        self.assertGreater(c_away, 100.0)
        self.assertLessEqual(c_away, 150.0)

        # Too far horizontally (>180u) or wrong floor -> None
        self.assertIsNone(spatial.ray_clearance((250.0, 0.0, 50.0), 0.0))
        self.assertIsNone(spatial.ray_clearance((0.0, 0.0, 200.0), 0.0))

    def test_sector_openness_distinguishes_corner_from_open_room(self):
        spatial = SpatialMap()
        # Unmapped defaults to 0.5
        self.assertAlmostEqual(spatial.sector_openness((0.0, 0.0, 50.0), 0.0), 0.5)

        # Tight corner to the east (rays 14, 15, 0, 1, 2 = 40u), wide open west (rays 6..10 = 400u)
        dists = [40, 40, 40, 120, 200, 300, 400, 400, 400, 400, 400, 300, 200, 120, 40, 40]
        spatial.record_wall_scan(0.0, 0.0, 50.0, 0.0, dists)

        east_open = spatial.sector_openness((0.0, 0.0, 50.0), 0.0)
        west_open = spatial.sector_openness((0.0, 0.0, 50.0), math.pi)
        self.assertAlmostEqual(east_open, 40.0 / 400.0, places=3)
        self.assertAlmostEqual(west_open, 1.0, places=3)
        self.assertGreater(west_open, east_open + 0.8)

    def test_visited_cells_and_stall_penalty_decay(self):
        spatial = SpatialMap(max_stalls=4, stall_ttl_ms=8000)
        self.assertFalse(spatial.is_visited(100.0, 200.0, 50.0))
        spatial.record_position((100.0, 200.0, 50.0))
        self.assertTrue(spatial.is_visited(110.0, 195.0, 55.0))
        self.assertFalse(spatial.is_visited(100.0, 200.0, 200.0))
        self.assertEqual(spatial.visited_count, 1)

        # Record a stall facing east at t=1000
        spatial.record_stall((100.0, 200.0, 50.0), 0.0, engine_ms=1000)
        p_fresh = spatial.stall_penalty((100.0, 200.0, 50.0), 0.0, engine_ms=1500)
        p_2s = spatial.stall_penalty((100.0, 200.0, 50.0), 0.0, engine_ms=3000)
        p_5s = spatial.stall_penalty((100.0, 200.0, 50.0), 0.0, engine_ms=6000)
        p_expired = spatial.stall_penalty((100.0, 200.0, 50.0), 0.0, engine_ms=9500)
        p_opposite = spatial.stall_penalty((100.0, 200.0, 50.0), math.pi, engine_ms=1500)
        p_far = spatial.stall_penalty((250.0, 200.0, 50.0), 0.0, engine_ms=1500)

        self.assertGreater(p_fresh, 100.0)
        self.assertAlmostEqual(p_fresh, p_2s, places=3)
        self.assertGreater(p_2s, p_5s)
        self.assertGreater(p_5s, 0.0)
        self.assertEqual(p_expired, 0.0)
        self.assertEqual(p_opposite, 0.0)
        self.assertEqual(p_far, 0.0)

        # Bounded stall history
        for i in range(10):
            spatial.record_stall((0.0, 0.0, 50.0), 0.0, engine_ms=2000 + i * 100)
        self.assertEqual(spatial.stall_count, 4)

    def test_invalidate_near_clears_nearby_scans_and_stalls_only(self):
        spatial = SpatialMap()
        spatial.record_wall_scan(177.0, 560.0, 51.0, 1.0, [40] * 16, engine_ms=100)
        spatial.record_wall_scan(900.0, 900.0, 51.0, 1.0, [400] * 16, engine_ms=100)
        spatial.record_stall((177.0, 580.0, 51.0), math.pi / 2, engine_ms=200)
        spatial.record_stall((900.0, 900.0, 51.0), 0.0, engine_ms=200)

        removed = spatial.invalidate_near(177.0, 607.0, 51.0, radius=240.0)
        self.assertEqual(removed, 2)
        self.assertTrue(spatial.needs_wall_scan((177.0, 560.0, 51.0)))
        self.assertFalse(spatial.needs_wall_scan((900.0, 900.0, 51.0)))
        self.assertEqual(spatial.stall_penalty((177.0, 580.0, 51.0), math.pi / 2, engine_ms=300), 0.0)
        self.assertGreater(spatial.stall_penalty((900.0, 900.0, 51.0), 0.0, engine_ms=300), 0.0)

    def test_snapshot_exact_round_trip(self):
        spatial = SpatialMap()
        spatial.record_wall_scan(-100.0, 200.0, 50.0, 0.0, [100 + i * 10 for i in range(16)], engine_ms=4200)
        spatial.record_position((-100.0, 200.0, 50.0))
        spatial.record_position((-40.0, 200.0, 50.0))
        spatial.record_stall((-100.0, 200.0, 50.0), 1.25, engine_ms=4300)

        raw_json = json.dumps(spatial.snapshot())
        restored = SpatialMap.from_snapshot(json.loads(raw_json))

        self.assertEqual(restored.scan_count, spatial.scan_count)
        self.assertEqual(restored.visited_count, spatial.visited_count)
        self.assertEqual(restored.stall_count, spatial.stall_count)
        self.assertEqual(
            restored.ray_clearance((-100.0, 200.0, 50.0), 0.7),
            spatial.ray_clearance((-100.0, 200.0, 50.0), 0.7),
        )
        self.assertTrue(restored.is_visited(-100.0, 200.0, 50.0))
        self.assertEqual(
            restored.stall_penalty((-100.0, 200.0, 50.0), 1.25, 4500),
            spatial.stall_penalty((-100.0, 200.0, 50.0), 1.25, 4500),
        )


class InteractableRegistryTests(unittest.TestCase):
    def test_ingest_pillar1_pipe_separated_chunked_probe_records(self):
        reg = InteractableRegistry()
        records = [
            {
                "kind": "interactables",
                "group": "stations",
                "list": "station_perks/-188,330,24|class/148,594,153|station_arsenal/860,993,9|pap/478,643,152",
            },
            {
                "kind": "interactables",
                "group": "wallbuys",
                "list": "wb_equip_bowie/-171,-20,8|portal_grenade/520,974,9",
            },
            {
                "kind": "interactables",
                "group": "stock_walls",
                "list": "zombie_kar98k/-206,242,60|m1carbine/-94,-412,59",
            },
            {
                "kind": "interactables",
                "group": "stock_walls",
                "list": "zombie_thompson/943,1008,60",
            },
            {
                "kind": "interactables",
                "group": "box",
                "list": "-118,694,38",
            },
            {
                "kind": "interactables",
                "group": "barriers",
                "list": "door/178/574/178,574,51/1/1000|debris/167/42/167,42,144/0/1000",
            },
            {
                "kind": "interactables",
                "group": "barriers",
                "list": "debris/-5/-1060/-5,-1060,132/0/1000|zombie_double_door/300/400/300,400,60/0/-1",
            },
            {
                "kind": "interactables",
                "group": "wallbuys",
                "list": "-",
            },
        ]
        reg.ingest_probe_records(records, map_name="nazi_zombie_prototype")

        self.assertEqual(reg.get("station", "perks").xyz, (-188.0, 330.0, 24.0))
        self.assertEqual(reg.get("station", "station_arsenal").item, "arsenal")
        self.assertEqual(reg.get("wallbuy", "equip_bowie").cost, 3000)
        self.assertEqual(reg.get("wallbuy", "portal_grenade").cost, 5000)
        self.assertEqual(reg.get("stock_wall", "kar98k").cost, 200)
        self.assertEqual(reg.get("stock_wall", "thompson").cost, 1500)
        self.assertEqual(reg.get("box", "mystery_box").cost, 950)

        door = reg.get("barrier", "door:178/574")
        self.assertIsNotNone(door)
        self.assertTrue(door.is_open)
        self.assertEqual(door.cost, 1000)

        debris = reg.get("barrier", "debris:167/42")
        self.assertIsNotNone(debris)
        self.assertFalse(debris.is_open)

        neg_debris = reg.get("barrier", "debris:-5/-1060")
        self.assertIsNotNone(neg_debris)
        self.assertEqual(neg_debris.xyz, (-5.0, -1060.0, 132.0))

        ddoor = reg.get("barrier", "door:300/400")
        self.assertIsNotNone(ddoor)
        self.assertIsNone(ddoor.cost)

        self.assertEqual(len(reg.find("barrier", only_closed=True)), 3)
        self.assertEqual(len(reg.find("barrier")), 4)

    def test_ingest_legacy_wallbuys_and_alternate_barrier_formats(self):
        reg = InteractableRegistry()
        reg.ingest_probe_records([
            {
                "kind": "wallbuys",
                "list": "wb_equip_bowie/-171 -20 8/-185 -20 48/zombie_bowie_world,wb_war_club/300 452 9/310 452 48/bz_war_club",
            },
            {
                "kind": "interactables",
                "group": "barriers",
                "list": "zombie_door:178/574@177,607,51:0:1000,zombie_debris:167/42@167,42,144:0:1000",
            },
            {
                "kind": "interactables",
                "group": "stations",
                "list": "perks/10,20,30,class/40,50,60",
            },
        ])
        self.assertEqual(reg.get("wallbuy", "equip_bowie").xyz, (-171.0, -20.0, 8.0))
        self.assertEqual(reg.get("wallbuy", "war_club").cost, 5000)
        self.assertEqual(reg.get("barrier", "door:178/574").xyz, (177.0, 607.0, 51.0))
        self.assertEqual(reg.get("barrier", "debris:167/42").xyz, (167.0, 42.0, 144.0))
        self.assertEqual(reg.get("station", "perks").xyz, (10.0, 20.0, 30.0))
        self.assertEqual(reg.get("station", "class").xyz, (40.0, 50.0, 60.0))

    def test_probe_beats_catalog_fallback_and_mark_barrier_open(self):
        reg = InteractableRegistry()
        reg.ingest_probe_records([
            {"kind": "interactables", "group": "stations", "list": "perks/999,888,77"},
            {"kind": "interactables", "group": "barriers", "list": "door/178/574/177,607,51/0/1000"},
        ])
        reg.seed_fallback_from_catalog("nacht")

        # Live probe entry wins over catalog fallback
        perks = reg.get("station", "perks")
        self.assertEqual(perks.xyz, (999.0, 888.0, 77.0))
        self.assertEqual(perks.source, "probe")

        # Unprobed station filled in from catalog
        arsenal = reg.get("station", "arsenal")
        self.assertIsNotNone(arsenal)
        self.assertEqual(arsenal.source, "catalog")

        # zombie_door matches canonical door:178/574
        opened = reg.mark_barrier_open("zombie_door", "178/574")
        self.assertIsNotNone(opened)
        self.assertTrue(opened.is_open)
        self.assertTrue(reg.get("barrier", "door:178/574").is_open)

    def test_nearest_respects_same_floor_tolerance_and_snapshot(self):
        reg = InteractableRegistry()
        reg.seed_fallback_from_catalog("nazi_zombie_prototype")
        reg.ingest_roguelite_machine("juggernog", -150.0, 300.0, 24.0)

        # Eye is downstairs at (148, 594, 51) — directly underneath Class Altar (148, 594, 153).
        # With same_floor_tol=90, downstairs Perks (-188, 330, 24) must beat upstairs Class Altar.
        near_same = reg.nearest("station", (148.0, 594.0, 51.0), same_floor_tol=90.0)
        self.assertEqual(near_same.item, "perks")

        # With same_floor_tol=None, Class Altar directly overhead is closest in 3D.
        near_any = reg.nearest("station", (148.0, 594.0, 51.0), same_floor_tol=None)
        self.assertEqual(near_any.item, "class")

        # Snapshot round-trip
        restored = InteractableRegistry.from_snapshot(json.loads(json.dumps(reg.snapshot())))
        self.assertEqual(restored.get("roguelite", "juggernog").cost, 2500)
        self.assertEqual(restored.all_items(), reg.all_items())


class WorldStateTests(unittest.TestCase):
    def test_roguelite_bottle_refund_and_stage_clear(self):
        world = WorldState(map_name="nazi_zombie_sumpf", perks={"brawler"})
        tail = LogTail(None)
        for result, balance in (("refunded", 6000), ("stage_clear", 2000)):
            tail.feed("GAUNTLET_EVENT|ROGUELITE_BUY|perk=brawler;category=perk_t2;status=ok;cost=4000;score=2000\n")
            world.sync_from_events(tail.events, world.score_index)
            self.assertEqual(world.balance, 2000)
            self.assertNotIn("brawler", world.perks_t2)
            tail.feed("GAUNTLET_EVENT|PERK_DRINK|perk=brawler;category=perk_t2;"
                      f"result={result};cost=4000;score={balance}\n")
            world.sync_from_events(tail.events, world.score_index)
            self.assertIn("brawler", world.perks)
            self.assertEqual("brawler" in world.perks_t2, result == "stage_clear")
            self.assertEqual(world.balance, balance)

    def test_restored_names_and_bounty_balance_from_live_event_formats(self):
        tail = LogTail(None)
        tail.feed(
            "BZ_EVENT|PERK_APPLIED|player=WaveTest;tier=1;perk=staminup\n"
            "BZ_EVENT|PERK_APPLIED|player=WaveTest;tier=2;perk=juggernog\n"
            "BZ_EVENT|PERK_APPLIED|player=WaveTest;tier=apex;perk=second_chance\n"
            "BZ_EVENT|GAUNTLET_BZ_RESTORED|player=n_wavetest;map=nazi_zombie_asylum;class=none;"
            "t1=2;t2=1;apex=1;gear=fr:4;weapons=ac:2,cr:1;bz_weapons=2;bz_dpap=1\n"
            "GAUNTLET_EVENT|BOUNTY_PAID|slot=0;amount=1500;score=2262\n"
        )
        world = WorldState(map_name="nazi_zombie_asylum")
        world.sync_from_events(tail.events)
        self.assertEqual(world.balance, 2262)
        self.assertEqual(world.perks, {"staminup", "juggernog"})
        self.assertEqual(world.perks_t2, {"juggernog"})
        self.assertEqual(world.apex_perks, {"second_chance"})
        self.assertEqual(world.double_pap_weapons, {"bz_acid_sprayer"})
        self.assertEqual(world.restored_gear, {"fr": 4})

    def test_perk_loss_obeys_insurance_and_allows_repurchase(self):
        for insured in ("0", "1"):
            world = WorldState(perks={"juggernog"}, perks_t2={"juggernog"}, apex_perks={"lucky"})
            world.sync_from_events([_event("BZ_EVENT", "PERK_DOWN_RESET", offset=1, insured=insured)])
            self.assertFalse(world.perks | world.perks_t2)
            self.assertEqual(world.apex_perks, {"lucky"} if insured == "1" else set())

    def test_sync_from_events_full_lifecycle_and_cursor_filtering(self):
        world = WorldState(map_name="nazi_zombie_prototype")
        world.interactables.seed_fallback_from_catalog("nazi_zombie_prototype")
        world.spatial.record_wall_scan(177.0, 580.0, 51.0, 1.0, [30] * 16, engine_ms=100)

        events = [
            # Old stage event before map_cursor=100 -> must be ignored!
            _event("GAUNTLET_EVENT", "POINTS_APPLIED", offset=10, points=99999, map="nazi_zombie_asylum"),
            _event("GAUNTLET_EVENT", "DIRECTIVE", offset=20, ids="bargain_bin"),
            # Current stage events (>= 100)
            _event("GAUNTLET_EVENT", "POINTS_APPLIED", offset=100, points=3500, start_round=2, map="nazi_zombie_prototype"),
            _event("GAUNTLET_EVENT", "PERKS_RESTORED", offset=110, perks="specialty_armorvest,specialty_fastreload"),
            _event(
                "BZ_EVENT",
                "GAUNTLET_BZ_RESTORED",
                offset=120,
                map="nazi_zombie_prototype",
                **{
                    "class": "titan",
                    "t1": "3",
                    "t2": "1",
                    "apex": "1",
                    "war_club": "1",
                    "brawler": "2",
                    "melee_slot": "war_club",
                    "gear": "fr:4,cl:2",
                    "weapons": "th:1,mc:2,rg:0",
                    "bz_weapons": "3",
                    "bz_dpap": "1",
                },
            ),
            _event("GAUNTLET_EVENT", "DIRECTIVE", offset=130, ids="headhunter,bargain_bin"),
            _event("GAUNTLET_EVENT", "ROGUELITE_MACHINE", offset=140, map="nazi_zombie_prototype", perk="staminup", x=-120, y=310, z=24),
            _event("BZ_EVENT", "ROUND_START", offset=150, round=4, t=5000),
            _event("GAUNTLET_EVENT", "WORLD_STATE_CAPTURE", offset=160, map="nazi_zombie_prototype", kind="zombie_door", key="178/574"),
        ]

        idx = world.sync_from_events(events, 0, stage_cursor=50, map_cursor=100)
        self.assertEqual(idx, len(events))
        self.assertEqual(world.score_index, len(events))

        # Balance: 3500 from POINTS_APPLIED minus 1000 from opening help door = 2500
        self.assertEqual(world.balance, 2500)
        self.assertEqual(world.round_number, 4)
        self.assertEqual(world.price_pct, 75)
        self.assertEqual(world.active_class, "titan")
        self.assertEqual(world.melee_slot, "war_club")
        self.assertTrue(world.has_pap_cluster)
        self.assertIn("juggernog", world.perks)
        self.assertIn("speed_cola", world.perks)
        self.assertIn("brawler", world.perks)
        self.assertIn("brawler", world.perks_t2)
        # Honest counts from GAUNTLET_BZ_RESTORED (did not fabricate fake perk names)
        self.assertEqual(world.restored_t1_count, 3)
        self.assertEqual(world.restored_t2_count, 1)
        self.assertEqual(world.restored_apex_count, 1)
        self.assertEqual(world.restored_weapons_count, 3)
        self.assertEqual(world.restored_dpap_count, 1)
        self.assertIn("thompson", world.pap_weapons)
        self.assertIn("m1carbine", world.pap_weapons)
        self.assertIn("m1carbine", world.double_pap_weapons)
        self.assertNotIn("ray_gun", world.pap_weapons)

        # Door opened AND nearby wall scan invalidated!
        self.assertIn("door:178/574", world.open_barriers)
        self.assertTrue(world.interactables.get("barrier", "door:178/574").is_open)
        self.assertTrue(world.spatial.needs_wall_scan((177.0, 580.0, 51.0)))

        # Roguelite machine ingested
        rl = world.interactables.get("roguelite", "staminup")
        self.assertIsNotNone(rl)
        self.assertEqual(rl.xyz, (-120.0, 310.0, 24.0))

        # Incremental sync with purchases & absolute scores
        world.update_sample(
            combat.CombatSample(1, 1, 0, 6000, 0.0, 0.0, (0, 0, 51), 0.0, 0.0, "zombie_ppsh", 71, 355, ())
        )
        more_events = events + [
            _event("BZT", "COMBAT_SCORE", offset=170, points=100, score=2600),
            _event("BZ_EVENT", "STATION_OPEN", offset=180, station="perks", score=2600),
            _event("BZ_EVENT", "STATION_PURCHASE", offset=190, category="perk", item="quick_revive", status="ok", cost=1125, score=1475),
            _event("BZ_EVENT", "STATION_PURCHASE", offset=200, category="perk_t2", item="juggernog", status="ok", cost=3750, score=1475),
            _event("BZ_EVENT", "STATION_PURCHASE", offset=210, category="apex", item="second_chance", status="ok", cost=7500, score=1475),
            _event("BZ_EVENT", "STATION_PURCHASE", offset=220, category="pap", item="single_pap", status="ok", cost=3750, score=1475),
            _event("BZ_EVENT", "STATION_PURCHASE", offset=230, category="pap", item="double_pap", status="ok", cost=3750, score=1475),
            _event("BZ_EVENT", "STATION_PURCHASE", offset=240, category="companion", item="hire", status="ok", cost=3750, score=1475),
            _event("BZ_EVENT", "STATION_PURCHASE", offset=250, category="companion", item="upgrade_1", status="ok", cost=2250, score=1475),
            _event("BZ_EVENT", "STATION_PURCHASE", offset=260, category="requisition", item="apex_insurance", status="ok", cost=3750, score=1475),
            _event("BZ_EVENT", "WALLBUY_PURCHASE", offset=270, item="portal_grenade", status="ok", cost=5000, score=1200),
            _event("BZ_EVENT", "WALLBUY_PURCHASE", offset=280, item="blade_boomerang", status="ok", cost=5000, score=1100),
            _event("GAUNTLET_EVENT", "ROGUELITE_BUY", offset=290, perk="staminup", category="perk", status="ok", cost=2000, score=900),
            _event("GAUNTLET_EVENT", "ROGUELITE_BUY", offset=300, perk="lucky", category="apex", status="ok", cost=10000, score=800),
            # Failed purchase should not grant item, only update score
            _event("BZ_EVENT", "STATION_PURCHASE", offset=310, category="class", item="medic", status="insufficient_points", cost=5250, score=800),
            # Duplicate barrier capture should NOT deduct balance a second time
            _event("GAUNTLET_EVENT", "WORLD_STATE_CAPTURE", offset=320, map="nazi_zombie_prototype", kind="zombie_door", key="178/574"),
        ]

        idx2 = world.sync_from_events(more_events, idx, stage_cursor=50, map_cursor=100)
        self.assertEqual(idx2, len(more_events))
        self.assertEqual(world.balance, 800)
        self.assertIn("quick_revive", world.perks)
        self.assertIn("staminup", world.perks)
        self.assertIn("juggernog", world.perks_t2)
        self.assertIn("second_chance", world.apex_perks)
        self.assertIn("lucky", world.apex_perks)
        self.assertIn("ppsh", world.pap_weapons)
        self.assertIn("ppsh", world.double_pap_weapons)
        self.assertEqual(world.companions_hired, 1)
        self.assertEqual(world.companion_upgrades, 1)
        self.assertIn("apex_insurance", world.requisitions)
        self.assertTrue(world.insurance_used)
        self.assertTrue(world.has_portal_grenade)
        self.assertEqual(world.melee_slot, "boomerang")
        self.assertEqual(world.active_class, "titan")  # failed medic purchase ignored

        # Snapshot is cleanly JSON-serializable
        snap = json.loads(json.dumps(world.snapshot()))
        self.assertEqual(snap["balance"], 800)
        self.assertEqual(snap["round_number"], 4)
        self.assertEqual(snap["sample"]["weapon"], "zombie_ppsh")

    def test_sync_from_real_logtail_stream(self):
        tail = LogTail(None)
        tail.feed(
            "Loading fastfile 'nazi_zombie_asylum_load'\n"
            "------ Server Initialization ------\n"
            'dvar set gauntlet_log "GAUNTLET_EVENT|POINTS_APPLIED|player=p0;points=2000;start_round=1;map=nazi_zombie_asylum"\n'
            'dvar set gauntlet_log "GAUNTLET_EVENT|DIRECTIVE|stage=2;cycle=1;ids=bargain_bin;map=nazi_zombie_asylum"\n'
            'dvar set bz_log "BZ_EVENT|ROUND_START|round=3;t=12000;epoch=1;players=1"\n'
        )
        world = WorldState(map_name=tail.current_map)
        world.sync_from_events(tail.events, map_cursor=tail.map_cursor())
        self.assertEqual(world.balance, 2000)
        self.assertEqual(world.price_pct, 75)
        self.assertEqual(world.round_number, 3)


if __name__ == "__main__":
    unittest.main()
