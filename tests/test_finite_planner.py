"""Unit tests for the map-agnostic GoalPlanner (scripts/waw_harness/finite_planner.py)."""
from __future__ import annotations

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from waw_harness import finite_planner as planner
from waw_harness import finite_world as world_mod
from waw_harness.playerbot_combat import CombatSample


def _sample(weapon="colt", clip=8, stock=32, eye=(0, 0, 60)):
    return CombatSample(
        seq=1, epoch=1, generation=1, engine_ms=1000, started=1.0, ended=1.02,
        eye=eye, yaw=0.0, pitch=0.0, weapon=weapon, clip=clip, stock=stock, targets=(),
    )


class GoalPlannerTests(unittest.TestCase):
    def _world_with_map(self) -> world_mod.WorldState:
        w = world_mod.WorldState(map_name="test_arena", balance=500, round_number=1)
        w.interactables.ingest_probe_records([
            {"group": "stations", "list": "perks/-180,200,24|class/150,400,180|arsenal/700,600,24|pap/400,500,180"},
            {"group": "wallbuys", "list": "equip_bowie/-150,-50,20"},
            {"group": "stock_walls", "list": "m1carbine/-90,-250,60|thompson/750,650,60|gewehr43/60,300,60"},
            {"group": "box", "list": "-110,600,40"},
            {"group": "barriers", "list": "door/178/574/180,350,51/0/1000|debris/167/42/220,-120,135/0/1000"},
        ], map_name="test_arena")
        return w

    def test_arms_starter_rifle_when_holding_colt(self):
        gp = planner.GoalPlanner()
        w = self._world_with_map()
        w.interactables.ingest_probe_records([{"group": "stock_walls", "list": "kar98k/-206,242,60"}])
        # At 500 pts, waits for same-floor semi-auto M1 Carbine (600) instead of buying bolt Kar98k (200).
        w.balance = 500
        self.assertIsNone(gp.plan(w, _sample("colt", 8, 32, eye=(0, 0, 60)), {"goal": "thompson", "style": "aggressive"}, now=9.0))
        w.balance = 700
        g = gp.plan(w, _sample("colt", 8, 32, eye=(0, 0, 60)), {"goal": "thompson", "style": "aggressive"}, now=10.0)
        self.assertIsNotNone(g)
        self.assertEqual(g.kind, "stock_wall")
        self.assertEqual(g.item, "m1carbine")
        self.assertEqual(g.target.floor, "any")

    def test_save_gun_waits_for_barrier_plus_gun_cost_before_opening_door(self):
        gp = planner.GoalPlanner()
        w = self._world_with_map()
        w.balance = 1200  # enough for door (1000) but NOT door + thompson (2500)
        sample = _sample("m1carbine", 15, 90, eye=(0, 0, 60))
        order = {"goal": "thompson", "style": "aggressive", "first": "save_gun"}
        self.assertIsNone(gp.plan(w, sample, order, now=10.0))

        # At 2500 points, opens the gating door first.
        w.balance = 2500
        g = gp.plan(w, sample, order, now=11.0)
        self.assertIsNotNone(g)
        self.assertEqual(g.kind, "barrier")
        self.assertEqual(g.payload["key"], "178/574")

        # Once barrier is marked open, plans Thompson directly.
        w.interactables.mark_barrier_open("door", "178/574")
        gp.note_barrier_opened()
        w.balance = 1500
        g2 = gp.plan(w, sample, order, now=15.0)
        self.assertIsNotNone(g2)
        self.assertEqual(g2.kind, "stock_wall")
        self.assertEqual(g2.item, "thompson")

    def test_upper_floor_station_routes_through_debris_barrier_first(self):
        gp = planner.GoalPlanner()
        w = self._world_with_map()
        w.balance = 8500
        sample = _sample("thompson", 20, 140, eye=(0, 0, 60))
        g = gp.plan(w, sample, {"goal": "class", "style": "aggressive", "class_id": "broker"}, now=10.0)
        self.assertIsNotNone(g)
        self.assertEqual(g.kind, "barrier")
        self.assertEqual(g.payload["kind"], "zombie_debris")
        self.assertEqual(g.payload["key"], "167/42")

    def test_urgent_ammo_refill_overrides_perk_purchase(self):
        gp = planner.GoalPlanner()
        w = self._world_with_map()
        w.balance = 3000
        sample = _sample("m1carbine", 2, 8, eye=(0, 0, 60))
        g = gp.plan(w, sample, {"goal": "center", "style": "aggressive"}, now=10.0)
        self.assertIsNotNone(g)
        self.assertEqual(g.kind, "stock_wall")
        self.assertEqual(g.item, "m1carbine")
        self.assertTrue(g.payload["owned"])
        self.assertEqual(g.reason, "urgent_refill")

    def test_roguelite_machines_discovered_and_prioritized_by_floor(self):
        gp = planner.GoalPlanner()
        w = self._world_with_map()
        w.balance = 3000
        w.interactables.ingest_roguelite_machine("brawler", 100.0, 200.0, 180.0)   # upstairs
        w.interactables.ingest_roguelite_machine("staminup", -120.0, 100.0, 24.0)  # ground floor
        sample = _sample("m1carbine", 15, 90, eye=(0, 0, 60))
        g = gp.plan(w, sample, {"goal": "perks", "style": "aggressive"}, now=10.0)
        self.assertIsNotNone(g)
        self.assertEqual(g.kind, "roguelite")
        self.assertEqual(g.item, "staminup")

    def test_unreachable_backoff_clears_when_barrier_opens(self):
        gp = planner.GoalPlanner(failure_backoff_s=20.0)
        w = self._world_with_map()
        w.balance = 3000
        sample = _sample("m1carbine", 15, 90, eye=(0, 0, 60))
        gp.note_unreachable("station:perks:perk:juggernog", now=10.0, reason="blocked")
        g = gp.plan(w, sample, {"goal": "perks", "style": "aggressive", "perk": "juggernog"}, now=15.0)
        self.assertIsNone(g)
        gp.note_barrier_opened()
        g2 = gp.plan(w, sample, {"goal": "perks", "style": "aggressive", "perk": "juggernog"}, now=16.0)
        self.assertIsNotNone(g2)
        self.assertEqual(g2.item, "juggernog")

    def test_hold_goal_never_plans_shopping(self):
        gp = planner.GoalPlanner()
        w = self._world_with_map()
        w.balance = 50000
        self.assertIsNone(gp.plan(w, _sample("colt", 8, 32), {"goal": "hold", "style": "careful"}, now=10.0))

    def test_feasible_summary_reports_discovered_map_options(self):
        gp = planner.GoalPlanner()
        w = self._world_with_map()
        summary = gp.feasible_summary(w, _sample("m1carbine", 15, 90, eye=(0, 0, 60)))
        self.assertEqual(summary["map"], "test_arena")
        self.assertIn("perks", summary["stations"])
        self.assertIn("m1carbine", summary["nearby_walls"])
        self.assertIn("equip_bowie", summary["special_wallbuys"])
        self.assertEqual(summary["closed_barriers"], 2)


    def test_starter_gun_prefers_unobstructed_semi_rifle_over_behind_door_rifle(self):
        gp = planner.GoalPlanner()
        w = world_mod.WorldState(map_name="nazi_zombie_factory", balance=700, round_number=1)
        w.interactables.ingest_probe_records([
            {"group": "stock_walls", "list": "m1carbine/600,0,60|gewehr43/60,400,60|kar98k/-100,-400,60"},
            {"group": "barriers", "list": "door/300/0/300,0,50/0/1000"},
        ], map_name="nazi_zombie_factory")
        # m1carbine sits behind the closed door at (300, 0); gewehr43 is unobstructed in courtyard.
        g = gp.plan(w, _sample("zombie_colt", 8, 32, eye=(0, 0, 60)), {"goal": "center", "style": "aggressive"}, now=10.0)
        self.assertIsNotNone(g)
        self.assertEqual(g.kind, "stock_wall")
        self.assertEqual(g.item, "gewehr43")


if __name__ == "__main__":
    unittest.main()
