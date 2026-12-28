"""Unit tests for the map-agnostic GoalPlanner (scripts/waw_harness/finite_planner.py)."""
from __future__ import annotations

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from waw_harness import finite_planner as planner
from waw_harness import finite_world as world_mod
from waw_harness.playerbot_combat import CombatSample, ZombieTarget


def _sample(weapon="colt", clip=8, stock=32, eye=(0, 0, 60), targets=()):
    return CombatSample(
        seq=1, epoch=1, generation=1, engine_ms=1000, started=1.0, ended=1.02,
        eye=eye, yaw=0.0, pitch=0.0, weapon=weapon, clip=clip, stock=stock, targets=targets,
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

    def test_starter_trip_survives_small_changes_in_eye_height_and_distance(self):
        # Der Riese 20261227T201700. Crossing the lip of the raised floor
        # repeatedly changed the selected rifle and reset the route timer.
        w = world_mod.WorldState(map_name="nazi_zombie_factory", balance=610)
        w.interactables.ingest_probe_records([
            {"group": "stock_walls", "list": "zombie_m1carbine/480,31,129|zombie_gewehr43/61,521,65"},
        ])
        gp = planner.GoalPlanner()
        order = {"goal": "center"}
        for i, eye in enumerate(((23, 99, 153), (-35, 215, 156), (7, 224, 161), (-21, 25, 126))):
            self.assertEqual(gp.plan(w, _sample(eye=eye), order, now=i).item, "gewehr43", eye)

        # An appreciably closer gun wins. Backoff still rules it out.
        sample = _sample(eye=(40, 25, 110))
        self.assertEqual(gp.plan(w, sample, order, now=5).item, "m1carbine")
        gp.note_unreachable("stock_wall:m1carbine", now=6, reason="blocked")
        self.assertEqual(gp.plan(w, sample, order, now=7).item, "gewehr43")
        # At the wall, a real height difference still prevents use.
        self.assertIsNone(gp.plan(w, _sample(eye=(61, 521, 161)), order, now=8))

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

    def test_idle_carbine_approaches_first_perk_without_opening_the_menu(self):
        # Der Riese 20261228T073413. At 1,370 points we stood 835 units
        # away for 25 game seconds. At 1,500 the nearest enemy was 134 away.
        w = world_mod.WorldState(map_name="nazi_zombie_factory", balance=1370)
        w.interactables.ingest_probe_records([{"group": "stations", "list": "perks/-293,-140,-2"}])
        gp = planner.GoalPlanner()
        order = {"goal": "center", "style": "aggressive"}

        def plan(eye=(212, 525, 57), targets=()):
            sample = _sample("zombie_gewehr43", 4, 113, eye=eye, targets=targets)
            return gp.plan(w, sample, order, now=10)

        trip = plan()
        self.assertIsNotNone(trip)
        self.assertEqual(trip.key, "approach:perks:quick_revive")
        self.assertIsNone(trip.interact_action)
        self.assertEqual(trip.cost, 0)
        self.assertEqual(trip.target.radius, 150)
        self.assertIsNone(plan(targets=(ZombieTarget(1, (301, 192, 111)),)))
        self.assertEqual(plan().key, trip.key)
        self.assertIsNone(plan(eye=(-143, -140, 57)))
        self.assertIsNone(plan(eye=(-280, -140, 57)))
        w.balance = 1500
        buy = plan(eye=(-143, -140, 57))
        self.assertEqual((buy.interact_action, buy.item, buy.cost), ("station", "quick_revive", 1500))

    def test_first_perk_approach_respects_orders_prices_ammo_and_blockers(self):
        w = self._world_with_map()
        w.balance = 1300
        gp = planner.GoalPlanner()
        sample = _sample("m1carbine", 10, 90)

        def plan(held=sample, **overrides):
            return gp.plan(w, held, {"goal": "center", **overrides}, now=10)

        trip = plan(goal="carbine")
        self.assertIsNotNone(trip)
        self.assertEqual(trip.kind, "approach")
        for order in ({"goal": "hold"}, {"perk": "juggernog"}, {"first": "juggernog"}, {"goal": "perks"}):
            self.assertIsNone(plan(**order))
        w.balance = 1299
        self.assertIsNone(plan())
        w.price_pct = 75
        self.assertEqual(plan().cost, 1125)
        w.price_pct = 100
        w.balance = 1400
        w.reloading = True
        self.assertIsNone(plan())
        w.reloading = False
        w.perks.add("juggernog")
        self.assertIsNone(plan())
        w.perks.clear()
        self.assertEqual(plan(_sample("m1carbine", 10, 20)).reason, "routine_refill")
        self.assertIsNone(plan(_sample("m1carbine", 0, 90)))
        self.assertIsNone(plan(_sample("m1carbine", 10, 90, eye=(0, 0, 200))))
        gp.note_unreachable(trip.key, now=9, reason="time_cap")
        self.assertIsNone(plan())
        gp.reset()
        w.interactables.ingest_probe_records([{"group": "barriers", "list": "door/0/1/-90,100,60/0/750"}])
        self.assertIsNone(plan())
        w.interactables.mark_barrier_open("door", "0/1")
        self.assertEqual(plan(), trip)
        w.interactables.ingest_roguelite_machine("quick_revive", -80, 10, 24)
        self.assertIsNone(plan())

    def test_side_door_does_not_block_affordable_perk_across_factory_courtyard(self):
        # Der Riese, end of round two. The door is almost perpendicular to
        # the Station trip. The player can cross the yard without buying it.
        w = world_mod.WorldState(map_name="nazi_zombie_factory", balance=1580, round_number=2)
        w.interactables.ingest_probe_records([
            {"group": "stations", "list": "perks/-293,-140,-2"},
            {"group": "barriers", "list": "door/356/304/356,304,119/0/750|door/359/304/359,304,94/0/750"},
        ])
        gp = planner.GoalPlanner()
        order = {"goal": "center", "style": "aggressive"}
        sample = _sample("zombie_gewehr43", 10, 83, eye=(239, 446, 80))
        goal = gp.plan(w, sample, order, now=10)
        self.assertIsNotNone(goal)
        self.assertEqual(goal.item, "quick_revive")

        # A door directly on the path still requires the combined price.
        w.interactables.ingest_probe_records([
            {"group": "barriers", "list": "door/-27/153/-27,153,75/0/750"},
        ])
        self.assertIsNone(gp.plan(w, sample, order, now=11))
        w.balance = 2250
        self.assertEqual(gp.plan(w, sample, order, now=12).item, "door:-27/153")

    def test_courtyard_retry_ignores_doors_beside_or_behind_the_trip(self):
        # Replay the first two stretches of a successful Der Riese trip after
        # an earlier route exhausted its time budget. Neither requires a door.
        w = world_mod.WorldState(map_name="nazi_zombie_factory", balance=1580)
        w.interactables.ingest_probe_records([
            {"group": "stations", "list": "perks/-293,-140,-2"},
            {"group": "barriers", "list": "door/356/304/356,304,119/0/750|door/359/304/359,304,94/0/750"},
        ])
        gp = planner.GoalPlanner()
        order = {"goal": "center"}
        start = _sample("zombie_gewehr43", 10, 83, eye=(238, 446, 80))
        goal = gp.plan(w, start, order, now=0)
        gp.note_unreachable(goal.key, now=28, reason="time_cap")
        self.assertIsNone(gp.plan(w, start, order, now=45))
        for eye in (start.eye, (233, 439, 77)):
            sample = _sample("zombie_gewehr43", 10, 83, eye=eye)
            self.assertEqual(gp.plan(w, sample, order, now=47), goal, eye)

        # A real blocker farther along the route must still win over the side door.
        w.interactables.ingest_probe_records([
            {"group": "barriers", "list": "door/-229/-70/-229,-70,60/0/750"},
        ])
        w.balance = 2250
        self.assertEqual(gp.plan(w, start, order, now=48).item, "door:-229/-70")

    def test_factory_perk_route_survives_evading_up_the_steps(self):
        # Der Riese 20261227T194635, with a floor-snapped Station probe.
        w = world_mod.WorldState(map_name="nazi_zombie_factory", balance=1610)
        w.interactables.ingest_probe_records([
            {"group": "stations", "list": "perks/-293,-140,-2"},
            {"group": "barriers", "list": "door/356/304/356,304,119/0/750"},
        ])
        gp = planner.GoalPlanner()
        for eye in ((239, 446, 80), (280, 438, 89), (325, 289, 123)):
            sample = _sample("zombie_gewehr43", 10, 83, eye=eye)
            goal = gp.plan(w, sample, {"goal": "center"}, now=10)
            self.assertIsNotNone(goal, eye)
            self.assertEqual(goal.item, "quick_revive")
        navigator = planner.nav.Navigator(goal.target, started=10)
        navigator.tick(11, (-293, -140, 123), yaw=0)
        self.assertEqual(navigator.outcome, "arrived")

    def test_station_one_storey_above_player_is_not_on_the_same_floor(self):
        w = world_mod.WorldState(map_name="test_arena", balance=1500)
        w.interactables.ingest_probe_records([{"group": "stations", "list": "perks/0,0,125"}])
        sample = _sample("m1carbine", 15, 90, eye=(0, 0, 60))
        self.assertIsNone(planner.GoalPlanner().plan(w, sample, {"goal": "center"}, now=10))

    def test_perk_door_budget_preserves_refill_money_during_wall_cooldown(self):
        w = world_mod.WorldState(map_name="test_arena", balance=2500)
        w.interactables.ingest_probe_records([
            {"group": "stations", "list": "perks/0,700,0"},
            {"group": "stock_walls", "list": "m1carbine/-90,-250,60"},
            {"group": "barriers", "list": "door/0/350/0,350,51/0/1000"},
        ])
        gp = planner.GoalPlanner()
        sample = _sample("m1carbine", 10, 20)
        order = {"goal": "perks", "perk": "quick_revive"}
        self.assertIsNone(gp.plan(w, sample, order, now=1, next_shop_at=3))
        w.balance += 300
        self.assertEqual(gp.plan(w, sample, order, now=2, next_shop_at=3).kind, "barrier")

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

    def test_low_ammo_can_use_a_measured_descent_to_the_rifle_wall(self):
        # Round 4 started with 29 rounds on the upper platform. The wall
        # was 97 units below eye height, just beyond the same-floor cutoff.
        w = world_mod.WorldState(map_name="nazi_zombie_factory", balance=1510, round_number=4)
        w.interactables.ingest_probe_records([{"group": "stock_walls", "list": "zombie_gewehr43/61,521,65"}])
        w.perks.add("quick_revive")
        gp = planner.GoalPlanner()

        def plan(stock, targets=()):
            shot = _sample("zombie_gewehr43", 10, stock, eye=(8, 242, 162), targets=targets)
            return gp.plan(w, shot, {"goal": "center"}, now=10)

        self.assertIsNone(plan(19))
        w.spatial.record_wall_scan(8, 242, 152, 102, [400] * 16, drops=(0, 0, 104) + (0,) * 13)
        refill = plan(19)
        self.assertIsNotNone(refill)
        self.assertEqual((refill.reason, refill.item, refill.cost), ("routine_refill", "gewehr43", 300))
        self.assertEqual(plan(0).reason, "urgent_refill")
        self.assertIsNone(plan(21))
        self.assertIsNone(plan(19, (ZombieTarget(7, (100, 350, 45)),)))
        w.balance = 299
        self.assertIsNone(plan(0))

    def test_optional_refill_waits_for_a_clear_approach(self):
        # Der Riese, round 3. At 247150 the closest zombie went from
        # 334 to 248 units while the bot moved toward the rifle wall.
        w = world_mod.WorldState(map_name="nazi_zombie_factory", balance=870, perks={"quick_revive"})
        w.interactables.ingest_probe_records([{"group": "stock_walls", "list": "zombie_gewehr43/61,521,65"}])
        gp = planner.GoalPlanner()
        order = {"goal": "center"}
        eye = (200, -379, 57)
        pack = (ZombieTarget(681, (18, -99, 46)), ZombieTarget(683, (116, -22, 42)))
        def trip(stock, targets=pack):
            sample = _sample("zombie_gewehr43", 4, stock, eye=eye, targets=targets)
            return gp.plan(w, sample, order, now=1)
        self.assertIsNone(trip(60))
        self.assertEqual(trip(60, ()).reason, "routine_refill")
        self.assertEqual(trip(26).reason, "routine_refill")
        self.assertEqual(trip(11).reason, "urgent_refill")

    def test_refill_checks_beyond_nearest_enemy_and_stops_at_wall(self):
        w = world_mod.WorldState(map_name="test_arena", balance=600, perks={"quick_revive"})
        w.interactables.ingest_probe_records([{"group": "stock_walls", "list": "gewehr43/300,0,60"}])
        gp = planner.GoalPlanner()
        def trip(*targets, eye=(0, 0, 60)):
            sample = _sample("gewehr43", 10, 56, eye=eye, targets=targets)
            return gp.plan(w, sample, {"goal": "center"}, now=1)
        behind = ZombieTarget(1, (-250, 0, 60))
        ahead = ZombieTarget(2, (280, 0, 60))
        self.assertIsNone(trip(behind, ahead))
        self.assertEqual(trip(behind).reason, "routine_refill")
        self.assertEqual(trip(ZombieTarget(3, (525, 0, 60)), eye=(250, 0, 60)).reason, "routine_refill")
        self.assertEqual(trip(ZombieTarget(4, (280, 0, 340))).reason, "routine_refill")

    def test_carbine_order_saves_for_semi_auto_instead_of_buying_kar98k(self):
        # Nacht 20261222T221814: the first carbine order came at 500 points with a full Colt.
        w = world_mod.WorldState(map_name="nazi_zombie_prototype", balance=500)
        w.interactables.seed_fallback_from_catalog(w.map_name)
        sample = _sample("zombie_colt", eye=(0, 424, 61))
        gp = planner.GoalPlanner()
        self.assertIsNone(gp.plan(w, sample, {"goal": "carbine"}, now=1))
        self.assertEqual(gp.plan(w, sample, {"goal": "rifle"}, now=2).item, "kar98k")
        w.balance = 600
        self.assertEqual(gp.plan(w, sample, {"goal": "carbine"}, now=3).item, "m1carbine")
        gp.note_unreachable("stock_wall:m1carbine", now=4, reason="turn_stalled")
        self.assertIsNone(gp.plan(w, sample, {"goal": "carbine"}, now=5))

    def test_carbine_order_falls_back_when_only_bolt_action_is_available(self):
        w = world_mod.WorldState(map_name="test_arena", balance=500)
        w.interactables.ingest_probe_records([{"group": "stock_walls", "list": "kar98k/-206,242,60"}])
        g = planner.GoalPlanner().plan(w, _sample(), {"goal": "carbine"}, now=1)
        self.assertEqual((g.item, g.cost), ("kar98k", 200))

    def test_first_perk_survives_reload_crossing_routine_refill_threshold(self):
        # Der Riese 20261222T213747: a reload took reserve from 63 to 53.
        w = world_mod.WorldState(map_name="nazi_zombie_factory", balance=2180)
        w.interactables.seed_fallback_from_catalog(w.map_name)
        gp = planner.GoalPlanner()
        for clip, stock in ((5, 63), (10, 53)):
            sample = _sample("zombie_gewehr43", clip, stock, eye=(174, -230, 57))
            g = gp.plan(w, sample, {"goal": "center"}, now=554)
            self.assertEqual((g.kind, g.item), ("station", "quick_revive"))
        w.perks.add("quick_revive")
        self.assertEqual(gp.plan(w, sample, {"goal": "center"}, now=555).reason, "routine_refill")

    def test_first_perk_reserves_ammo_money_before_comparing_prices(self):
        gp = planner.GoalPlanner()
        w = self._world_with_map()
        w.balance = 2500
        sample = _sample("m1carbine", 10, 20)
        g = gp.plan(w, sample, {"goal": "carbine"}, now=1)
        self.assertEqual((g.item, g.cost, g.payload.get("reserve")), ("quick_revive", 1500, 300))
        w.balance = 1799
        self.assertEqual(gp.plan(w, sample, {"goal": "carbine"}, now=2).reason, "routine_refill")

    def test_optional_refill_does_not_leave_an_affordable_perk_during_drink_cooldown(self):
        # Der Riese at 286500 and 289200 ms. An ammo trip across the
        # courtyard displaced Quick Revive after paying for Juggernog.
        w = world_mod.WorldState(map_name="nazi_zombie_factory", balance=1630)
        w.interactables.ingest_probe_records([
            {"group": "stations", "list": "perks/-293,-140,-2"},
            {"group": "stock_walls", "list": "zombie_gewehr43/61,521,65"},
        ])
        gp = planner.GoalPlanner()
        order = {"goal": "center"}
        before = _sample("zombie_gewehr43", 9, 35, eye=(-275, -139, 57))
        self.assertIsNone(gp.plan(w, before, order, now=611.787, next_perk_at=619.424))
        w.perks.add("juggernog")
        after = _sample("zombie_gewehr43", 9, 35, eye=(-266, -116, 57))
        self.assertIsNone(gp.plan(w, after, order, now=616.939, next_perk_at=619.424))
        goal = gp.plan(w, after, order, now=619.424, next_perk_at=619.424)
        self.assertEqual((goal.kind, goal.item, goal.cost), ("station", "quick_revive", 1500))

        # An unaffordable or backed-off purchase must not strand us here.
        w.balance = 1490
        self.assertEqual(gp.plan(w, after, order, now=620).reason, "routine_refill")
        w.balance = 1630
        gp.note_unreachable(goal.key, now=621, reason="time_cap")
        self.assertEqual(gp.plan(w, after, order, now=622).reason, "routine_refill")

    def test_nearby_perk_only_beats_optional_refills(self):
        w = self._world_with_map()
        w.balance = 2100
        w.perks.add("juggernog")
        gp = planner.GoalPlanner()
        order = {"goal": "center"}
        for stock, reason in ((5, "urgent_refill"), (20, "routine_refill"), (21, "buy_perk_quick_revive")):
            sample = _sample("m1carbine", 10, stock, eye=(-170, 210, 84))
            self.assertEqual(gp.plan(w, sample, order, now=1).reason, reason)
        distant = _sample("m1carbine", 10, 21)
        self.assertEqual(gp.plan(w, distant, order, now=2).reason, "routine_refill")

    def test_armed_gewehr_is_already_a_carbine_alternative(self):
        w = self._world_with_map()
        w.balance = 1500
        g = planner.GoalPlanner().plan(w, _sample("zombie_gewehr43", 10, 85), {"goal": "carbine"}, now=1)
        self.assertEqual((g.kind, g.item), ("station", "quick_revive"))

    def test_first_perk_priority_preserves_explicit_thompson_order_and_backoff(self):
        w = self._world_with_map()
        w.balance = 2200
        gp = planner.GoalPlanner()
        sample = _sample("m1carbine", 10, 50)
        order = {"goal": "thompson", "first": "quick_revive"}
        g = gp.plan(w, sample, order, now=1)
        self.assertEqual((g.kind, g.item), ("station", "quick_revive"))
        self.assertEqual(gp.plan(w, sample, dict(order, first="save_gun"), now=2).reason, "routine_refill")
        self.assertEqual(gp.plan(w, sample, dict(order, first="juggernog"), now=3).reason, "routine_refill")
        gp.note_unreachable(g.key, now=4, reason="blocked")
        self.assertEqual(gp.plan(w, sample, order, now=5).reason, "routine_refill")

    def test_roguelite_machines_discovered_and_prioritized_by_floor(self):
        gp = planner.GoalPlanner()
        w = self._world_with_map()
        w.balance = 3000
        # The nearer machine is upstairs, even though its base is only 65 units above eye height.
        w.interactables.ingest_roguelite_machine("brawler", 40.0, 20.0, 125.0)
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
