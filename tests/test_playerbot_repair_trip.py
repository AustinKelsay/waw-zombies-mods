"""Offline contracts for the between-waves repair trip (#289).

The trip is planned from static map data (the stock barricade footprints and the spawn point) and the
walk model in playerbot_retrace. Its tests drive a fake clock and a fake input owner: no game, device,
lease or live frame is touched. Live zombie distance may refuse or abort a trip; it never picks the window
or the route.
"""

import json
import random
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

from waw_harness import playerbot_hud as hud
from waw_harness import playerbot_repair as repair
from waw_harness import playerbot_repair_trip as trip
from waw_harness import playerbot_retrace as retrace
from waw_harness import playerbot_survival_mode as mode
from waw_harness.playerbot import ACTION_MAX_S, HOLD_USE_MAX_S

FIXTURE = ROOT / "tests" / "fixtures" / "stock_map_entities.json"
PROTOTYPE = "nazi_zombie_prototype"  # Nacht der Untoten
REACH = 36.0  # footprint radius of every stock repair trigger on this map


def spawn_point(name=PROTOTYPE):
    entities = json.loads(FIXTURE.read_text(encoding="utf-8"))[name]
    return next(e["origin"] for e in entities if e["classname"] == "info_player_start")


class Clock:
    def __init__(self, t=100.0):
        self.t = t

    def __call__(self):
        return self.t

    def sleep(self, seconds):
        self.t += seconds


class Owner:
    """Records every input the trip dispatches. ``hold_script`` decides what the held Use does."""

    def __init__(self, clock, hold_script=None):
        self.clock = clock
        self.log = []
        self.down = set()
        self.hold_script = hold_script
        self.hold_calls = []

    def key_down(self, key):
        self.down.add(key)
        self.log.append(("down", key))
        return True

    def key_up(self, key):
        self.down.discard(key)
        self.log.append(("up", key))

    def look(self, counts):
        self.log.append(("look", counts))

    def hold_use(self, max_s, confirmed):
        self.hold_calls.append(max_s)
        return self.hold_script(max_s, confirmed) if self.hold_script else None


class World:
    """What the caller's fresh frames would show: prompt label, score balance and the nearest zombie."""

    def __init__(self, clock, *, prompt=None, balance=500, nearest=None):
        self.clock = clock
        self.prompt = prompt
        self.balance = balance
        self.nearest = nearest
        self.frames_captured = 0

    def observe(self):
        return trip.TripObservation(t=self.clock.t, prompt=self.prompt, balance=self.balance,
                                    nearest_units=self.nearest)

    def capture(self, observation):
        self.frames_captured += 1


def pilot_in_round(round_number=2, at=100.0):
    pilot = mode.SurvivalPilot(None)
    pilot.observe_round(round_number, at)
    return pilot


class WindowChoiceTests(unittest.TestCase):
    def setUp(self):
        self.boards = trip.load_barricades(PROTOTYPE)
        self.spawn = spawn_point()

    def test_the_spawn_room_window_is_the_nearest_same_floor_board_to_the_standing_area(self):
        window = trip.choose_window(self.boards, spawn=self.spawn)
        self.assertEqual(window["targetname"], "pf587_auto1")
        self.assertEqual(window["origin"], [-220.0, 487.0, 21.0])

    def test_the_chosen_window_is_also_the_nearest_same_floor_board_to_the_spawn(self):
        # Independent evidence from the spawn point alone, with no standing-area input.
        same_floor = [b for b in self.boards if abs(b["origin"][2] - self.spawn[2]) <= trip.SPAWN_FLOOR_UNITS]
        nearest_to_spawn = min(same_floor, key=lambda b: abs(complex(b["origin"][0] - self.spawn[0],
                                                                       b["origin"][1] - self.spawn[1])))
        self.assertEqual(nearest_to_spawn["targetname"], trip.choose_window(self.boards, spawn=self.spawn)["targetname"])

    def test_the_upstairs_board_is_not_the_window_for_a_spawn_floor_trip(self):
        upstairs = next(b for b in self.boards if b["targetname"] == "pf549_auto2")
        self.assertGreater(abs(upstairs["origin"][2] - self.spawn[2]), trip.SPAWN_FLOOR_UNITS)

    def test_stand_point_is_inside_the_board_reach_on_the_room_side_facing_the_board(self):
        window = trip.choose_window(self.boards, spawn=self.spawn)
        sx, sy, syaw = trip.stand_point(window)
        ox, oy, _ = window["origin"]
        self.assertAlmostEqual(sx, -196.0)
        self.assertAlmostEqual(sy, 487.0)
        self.assertAlmostEqual(syaw, 180.0)
        self.assertLessEqual(((sx - ox) ** 2 + (sy - oy) ** 2) ** .5, REACH - trip.REACH_MARGIN_UNITS)
        # The room side is the opposite side from the exterior goal (the outside, where zombies stand).
        self.assertGreater(sx, window["barricade_footprint"]["exterior_goal"][0])


class RouteReplayTests(unittest.TestCase):
    def setUp(self):
        self.window = trip.choose_window(trip.load_barricades(PROTOTYPE), spawn=spawn_point())
        self.stand = trip.stand_point(self.window)
        self.target = (self.window["origin"][0], self.window["origin"][1])
        self.anchor = trip.FACADE_ANCHOR
        self.route = trip.plan_route(self.anchor, self.target, self.stand[2])

    def test_the_route_is_forward_walking_pieces_each_within_the_action_bound(self):
        walks = [piece for piece in self.route if piece[0] == "walk"]
        self.assertTrue(walks)
        self.assertTrue(all(piece[1] == "w" for piece in walks))
        self.assertTrue(all(0 < piece[2] <= ACTION_MAX_S for piece in walks))
        self.assertTrue(all(piece[0] in ("turn", "walk") for piece in self.route))

    def test_the_route_length_is_the_straight_line_from_the_facade_pose_to_the_board(self):
        straight = ((self.target[0] - self.anchor[0]) ** 2 + (self.target[1] - self.anchor[1]) ** 2) ** .5
        walked = sum(piece[2] for piece in self.route if piece[0] == "walk") * trip.SPEED_UNITS_S
        self.assertAlmostEqual(walked, straight, delta=1.0)
        self.assertAlmostEqual(trip.route_length(self.route), straight, delta=1.0)
        self.assertAlmostEqual(straight, 271.3, delta=1.0)

    def test_the_exact_walk_model_arrives_within_reach_of_the_window(self):
        sx, sy, syaw = trip.pose_after(self.route, self.anchor)
        ox, oy, _ = self.window["origin"]
        self.assertLessEqual(((sx - ox) ** 2 + (sy - oy) ** 2) ** .5, REACH - trip.REACH_MARGIN_UNITS)
        self.assertAlmostEqual(syaw, self.stand[2], delta=0.1)

    def test_a_walk_ten_percent_short_or_long_still_ends_within_reach(self):
        # The barricade stops a bot that walks long, and a short walk still lands inside the reach (~27 of 28 units).
        ox, oy, _ = self.window["origin"]
        for factor in (0.9, 1.1):
            x, y, _ = trip.pose_after(self.route, self.anchor, speed_factor=factor)
            self.assertLessEqual(((x - ox) ** 2 + (y - oy) ** 2) ** .5, REACH - trip.REACH_MARGIN_UNITS,
                                 f"speed factor {factor} left the reach")

    def test_the_walk_model_arrives_within_reach_on_jittered_tracks(self):
        # Synthetic tracks: forward speed off by up to 8%, a stall between pieces (which only adds time, never path).
        ox, oy, _ = self.window["origin"]
        rng = random.Random(289)
        for _ in range(50):
            factor = rng.uniform(0.92, 1.08)
            x, y, _ = trip.pose_after(self.route, self.anchor, speed_factor=factor)
            self.assertLessEqual(((x - ox) ** 2 + (y - oy) ** 2) ** .5, REACH - trip.REACH_MARGIN_UNITS,
                                 f"speed factor {factor:.3f} left the reach")

    def test_the_inverse_replay_returns_to_the_facade_pose(self):
        rows = retrace.replay_schedule(retrace.walk_history(trip.route_history(self.route)))
        end = trip.pose_after(self.route, self.anchor)
        back = trip.pose_after(trip.schedule_pieces(rows), end)
        self.assertAlmostEqual(back[0], self.anchor[0], delta=0.5)
        self.assertAlmostEqual(back[1], self.anchor[1], delta=0.5)
        self.assertAlmostEqual(back[2], self.anchor[2], delta=0.2)

    def test_the_back_key_is_scaled_so_the_inverse_closes_the_loop(self):
        # A reversed forward hold must be longer by the back speed scale, or the return falls short (#293).
        rows = retrace.replay_schedule(retrace.walk_history(trip.route_history(self.route)))
        back_holds = [row for row in rows if row[1] == "hold" and row[2] == "s"]
        self.assertTrue(back_holds)
        total_back = sum(row[3] for row in back_holds)
        total_forward = sum(piece[2] for piece in self.route if piece[0] == "walk")
        self.assertAlmostEqual(total_back * retrace.SPEED_SCALE["s"], total_forward, delta=0.01)


class GateTests(unittest.TestCase):
    def test_no_trip_starts_outside_a_lull(self):
        pilot = pilot_in_round()
        pilot.observe_targets(4, 101.0)  # a wave is active
        self.assertEqual(trip.trip_gate(lull_between=pilot.lull.between_waves(101.5), nearest_units=None,
                                        trips_this_round=0, window_attempted=False), "combat_active")

    def test_no_trip_starts_with_a_zombie_inside_the_threat_radius(self):
        self.assertEqual(trip.trip_gate(lull_between=True, nearest_units=trip.REPAIR_THREAT_UNITS,
                                        trips_this_round=0, window_attempted=False), "zombie_near")

    def test_a_lull_with_no_zombie_near_is_allowed(self):
        self.assertIsNone(trip.trip_gate(lull_between=True, nearest_units=trip.REPAIR_THREAT_UNITS + 1,
                                         trips_this_round=0, window_attempted=False))
        self.assertIsNone(trip.trip_gate(lull_between=True, nearest_units=None,
                                         trips_this_round=0, window_attempted=False))

    def test_the_round_caps_trips_and_the_window_is_attempted_once(self):
        self.assertEqual(trip.trip_gate(lull_between=True, nearest_units=None,
                                        trips_this_round=trip.MAX_TRIPS_PER_ROUND, window_attempted=False),
                         "round_cap")
        self.assertEqual(trip.trip_gate(lull_between=True, nearest_units=None,
                                        trips_this_round=0, window_attempted=True), "already_attempted")


def make_trip(round_number=2):
    window = trip.choose_window(trip.load_barricades(PROTOTYPE), spawn=spawn_point())
    return trip.RepairTrip(window, round_number=round_number)


class RunTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock(100.0)
        self.pilot = pilot_in_round(2, at=self.clock.t)
        self.world = World(self.clock, prompt=None, balance=500)

    def run_trip(self, owner, **kwargs):
        return make_trip().run(self.pilot, owner, observe=self.world.observe, clock=self.clock,
                               sleep=self.clock.sleep, capture=self.world.capture, **kwargs)

    def test_a_zombie_closing_on_the_walk_releases_the_key_and_aborts_to_combat(self):
        owner = Owner(self.clock)
        calls = {"n": 0}

        def observe_closing():
            calls["n"] += 1
            # The zombie closes after the first few steps of the outbound walk.
            self.world.nearest = 300.0 if calls["n"] > 8 else None
            return self.world.observe()

        record = make_trip().run(self.pilot, owner, observe=observe_closing, clock=self.clock,
                                 sleep=self.clock.sleep, capture=self.world.capture)
        self.assertEqual(record["abort_reason"], "zombie_closed")
        self.assertEqual(record["outcome"], "aborted:zombie_closed")
        self.assertFalse(owner.down, "every held key is released on the abort")
        self.assertEqual(owner.hold_calls, [], "no Use is pressed on an aborted walk")
        self.assertNotIn(("down", "s"), owner.log, "combat owns the body: no walk back")

    def test_an_unknown_prompt_fails_closed_and_captures_frames(self):
        owner = Owner(self.clock)
        self.world.prompt = None
        record = self.run_trip(owner)
        self.assertEqual(owner.hold_calls, [], "no Use while the prompt is unread")
        self.assertEqual(record["outcome"], "prompt_unknown")
        self.assertGreater(self.world.frames_captured, 0)
        self.assertLessEqual(self.world.frames_captured, trip.CAPTURE_MAX_FRAMES)

    def test_a_different_prompt_never_presses_use(self):
        owner = Owner(self.clock)
        self.world.prompt = "kar98k:gun"
        record = self.run_trip(owner)
        self.assertEqual(owner.hold_calls, [])
        self.assertEqual(record["outcome"], "no_repair_prompt")

    def test_a_repair_prompt_holds_use_and_a_positive_score_delta_confirms_the_repair(self):
        self.world.prompt = repair.REPAIR_PROMPT

        def hold(max_s, confirmed):
            self.world.balance = 510  # the stock rebuild debits and scores during the hold
            self.assertTrue(confirmed())
            return 0.2

        owner = Owner(self.clock, hold_script=hold)
        record = self.run_trip(owner)
        self.assertEqual(owner.hold_calls, [repair.REPAIR_HOLD_MS / 1000])
        self.assertEqual(record["outcome"], "repair_confirmed")
        self.assertEqual(record["score_delta"], 10)
        self.assertEqual(record["use_hold_ms"], 200)

    def test_a_repair_prompt_with_no_score_change_is_unresolved_not_confirmed(self):
        self.world.prompt = repair.REPAIR_PROMPT
        record = self.run_trip(Owner(self.clock, hold_script=lambda max_s, confirmed: 0.5))
        self.assertNotEqual(record["outcome"], "repair_confirmed")
        self.assertEqual(record["score_delta"], 0)

    def test_the_held_use_is_bounded_by_the_port_hold_limit(self):
        self.world.prompt = repair.REPAIR_PROMPT
        owner = Owner(self.clock, hold_script=lambda max_s, confirmed: None)
        self.run_trip(owner)
        self.assertEqual(owner.hold_calls, [repair.REPAIR_HOLD_MS / 1000])
        self.assertLessEqual(owner.hold_calls[0], HOLD_USE_MAX_S)

    def test_the_return_walks_back_and_records_every_evidence_field(self):
        owner = Owner(self.clock)
        record = self.run_trip(owner)
        for field in ("window", "round", "stand", "route_units", "start", "arrival", "prompt_read",
                      "captured_frames", "use_hold_ms", "balance_before", "balance_after", "score_delta",
                      "outcome", "abort_reason", "return", "end"):
            self.assertIn(field, record)
        self.assertEqual(record["window"], "pf587_auto1")
        self.assertIsNotNone(record["return"])
        self.assertIn(("down", "s"), owner.log, "the inverse walks back with the back key")
        self.assertLessEqual(record["end"] - record["start"], trip.TRIP_MAX_S)

    def test_the_trip_is_appended_to_the_survival_evidence_and_counts_toward_the_round_cap(self):
        self.assertEqual(self.pilot.repair_trips, [])
        self.run_trip(Owner(self.clock))
        self.assertEqual(len(self.pilot.repair_trips), 1)
        gate = trip.trip_gate(lull_between=self.pilot.lull.between_waves(self.clock()), nearest_units=None,
                              trips_this_round=sum(1 for r in self.pilot.repair_trips if r["round"] == 2),
                              window_attempted=False)
        self.assertEqual(gate, "round_cap")


class PromptReaderTests(unittest.TestCase):
    def test_without_a_labelled_exemplar_the_repair_prompt_is_unknown(self):
        frame = hud_frame("prompt-kar98k-gun-cap3-f069.png")
        self.assertIsNone(hud.read_prompt(frame, ()))

    def test_only_a_labelled_board_repair_exemplar_reads_as_the_repair(self):
        frame = hud_frame("prompt-kar98k-gun-cap3-f069.png")
        _, prompts = hud.load_exemplars()
        kar98k = [item for item in prompts if item.label == "kar98k:gun"]
        self.assertEqual(hud.read_prompt(frame, prompts), "kar98k:gun")
        relabelled = [hud.HudExemplar(item.signature, repair.REPAIR_PROMPT, item.left) for item in kar98k]
        self.assertEqual(hud.read_prompt(frame, relabelled), repair.REPAIR_PROMPT)


def hud_frame(name):
    from test_playerbot_hud import prompt_frame

    return prompt_frame(name)


if __name__ == "__main__":
    unittest.main()
