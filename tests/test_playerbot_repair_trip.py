"""Offline contracts for the between-waves repair trip (#289).

The trip is planned from static map data (the stock barricade footprints and the spawn point), the facade
anchor measured from the #289 night takes, and the walk model in playerbot_retrace. Its tests drive a fake clock,
a fake input owner and a fake frame source: no game, device, lease or live frame is touched. Live zombie
distance may refuse or abort a trip; it never picks the window or the route.
"""

import json
import math
import random
import statistics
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
ANCHOR_FIXTURE = ROOT / "tests" / "fixtures" / "playerbot_landmark" / "facade_anchor289.json"
PROTOTYPE = "nazi_zombie_prototype"  # Nacht der Untoten
REACH = 36.0  # footprint radius of every stock repair trigger on this map
OLD_ASSUMED_ANCHOR = (49.5, 455.5)  # the standing-area centre the anchor was first guessed from (PR #354)


def spawn_point(name=PROTOTYPE):
    return trip.load_spawn(name)


def wrap(degrees):
    return (degrees + 180.0) % 360.0 - 180.0


def geometric_median(points, iterations=2000):
    """Weiszfeld's iteration: the point minimising the summed distance to the measured poses."""
    x = sum(p[0] for p in points) / len(points)
    y = sum(p[1] for p in points) / len(points)
    for _ in range(iterations):
        num_x = num_y = total = 0.0
        for px, py in points:
            distance = math.dist((x, y), (px, py))
            if distance < 1e-9:
                return px, py
            weight = 1 / distance
            num_x += weight * px
            num_y += weight * py
            total += weight
        x, y = num_x / total, num_y / total
    return x, y


def circular_mean(degrees):
    s = sum(math.sin(math.radians(d)) for d in degrees)
    c = sum(math.cos(math.radians(d)) for d in degrees)
    return math.degrees(math.atan2(s, c))


class Clock:
    def __init__(self, t=100.0):
        self.t = t

    def __call__(self):
        return self.t

    def sleep(self, seconds):
        self.t += seconds


class Owner:
    """The trip's only input path in the fake. ``packet`` clamps each look request like the motion envelope does."""

    def __init__(self, clock, hold_script=None, packet=None):
        self.clock = clock
        self.log = []
        self.hold_script = hold_script
        self.hold_calls = []
        self.packet = packet
        self.released = 0

    def walk(self, key, seconds):
        self.log.append(("walk", key, seconds))
        self.clock.t += seconds
        return True

    def look(self, counts):
        applied = counts if self.packet is None else max(-self.packet, min(self.packet, counts))
        self.log.append(("look", applied))
        self.clock.t += retrace.SAMPLE_S
        return applied

    def hold_use(self, max_s, confirmed):
        self.hold_calls.append(max_s)
        return self.hold_script(max_s, confirmed) if self.hold_script else None

    def release(self):
        self.released += 1

    def walks(self, key=None):
        return [entry for entry in self.log if entry[0] == "walk" and (key is None or entry[1] == key)]


class World:
    """What the caller's fresh frames would show: prompt label, score balance, the nearest zombie and the facade."""

    def __init__(self, clock, *, prompt=None, balance=500, nearest=None, facade=True, sampled=True):
        self.clock = clock
        self.prompt = prompt
        self.balance = balance
        self.nearest = nearest
        self.facade = facade
        self.sampled = sampled
        self.observations = 0
        self.captured = []
        self.eye = None
        self.yaw = None

    def observe(self):
        self.observations += 1
        return trip.TripObservation(t=self.clock.t, prompt=self.prompt, balance=self.balance,
                                    nearest_units=self.nearest, facade=self.facade, sampled=self.sampled,
                                    frame=("frame", round(self.clock.t, 3)), eye=self.eye, yaw=self.yaw)

    def read_frame(self):
        return trip.TripObservation(t=self.clock.t, prompt=None, balance=self.balance, nearest_units=None,
                                    facade=False, sampled=False, frame=None)

    def capture(self, observation):
        self.captured.append(observation.frame)


def pilot_in_round(round_number=2, at=100.0):
    """A pilot in a round whose wave has spawned and cleared: the lull a board trip needs (#289 pass 4)."""
    pilot = mode.SurvivalPilot(None)
    pilot.observe_round(round_number, at)
    pilot.observe_targets(3, at + 1.0)
    pilot.observe_targets(0, at + 2.0)
    return pilot


def anchor_rows():
    return json.loads(ANCHOR_FIXTURE.read_text(encoding="utf-8"))["rows"]


class AnchorMeasurementTests(unittest.TestCase):
    """The facade anchor is measured from the bot's own pose at fresh narrow facade recognitions (#289)."""

    def test_the_fixture_holds_the_nineteen_paired_fresh_recognitions_from_four_takes(self):
        rows = anchor_rows()
        self.assertEqual(len(rows), 19)
        self.assertEqual({row["take"] for row in rows}, {"take3", "take5", "take6", "take2r"})

    def test_the_anchor_position_is_the_geometric_median_of_the_measured_poses(self):
        mx, my = geometric_median([(row["x"], row["y"]) for row in anchor_rows()])
        self.assertAlmostEqual(trip.FACADE_ANCHOR[0], mx, delta=1.0)
        self.assertAlmostEqual(trip.FACADE_ANCHOR[1], my, delta=1.0)

    def test_the_anchor_yaw_is_the_circular_mean_of_the_measured_yaw(self):
        yaw = circular_mean([row["yaw"] for row in anchor_rows()])
        self.assertLessEqual(abs(wrap(trip.FACADE_ANCHOR[2] - yaw)), 1.0)

    def test_the_measured_anchor_is_no_worse_than_the_assumed_one_on_the_same_poses(self):
        poses = [(row["x"], row["y"]) for row in anchor_rows()]

        def mean_miss(anchor):
            return statistics.mean(math.dist(pose, anchor) for pose in poses)

        self.assertLessEqual(mean_miss(trip.FACADE_ANCHOR[:2]), mean_miss(OLD_ASSUMED_ANCHOR))

    def test_the_assumed_anchor_is_no_longer_the_planning_anchor(self):
        self.assertNotEqual(trip.FACADE_ANCHOR[:2], OLD_ASSUMED_ANCHOR)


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

    def test_the_route_length_is_the_straight_line_from_the_measured_anchor_to_the_board(self):
        straight = ((self.target[0] - self.anchor[0]) ** 2 + (self.target[1] - self.anchor[1]) ** 2) ** .5
        walked = sum(piece[2] for piece in self.route if piece[0] == "walk") * trip.SPEED_UNITS_S
        self.assertAlmostEqual(walked, straight, delta=1.0)
        self.assertAlmostEqual(trip.route_length(self.route), straight, delta=1.0)
        # Independent of the code's own arithmetic: the measured anchor (-6.5, 473.2) to the window (-220, 487).
        self.assertAlmostEqual(straight, 213.95, delta=0.5)

    def test_the_exact_walk_model_arrives_within_reach_of_the_window(self):
        sx, sy, syaw = trip.pose_after(self.route, self.anchor)
        ox, oy, _ = self.window["origin"]
        self.assertLessEqual(((sx - ox) ** 2 + (sy - oy) ** 2) ** .5, REACH - trip.REACH_MARGIN_UNITS)
        self.assertLessEqual(abs(wrap(syaw - self.stand[2])), 0.1)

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
    def gate(self, **overrides):
        kwargs = dict(lull_between=True, nearest_units=None, trips_this_round=0, window_attempted=False,
                      facade=True, sampled=True)
        kwargs.update(overrides)
        return trip.trip_gate(**kwargs)

    def test_no_trip_starts_outside_a_lull(self):
        pilot = pilot_in_round()
        pilot.observe_targets(4, 101.0)  # a wave is active
        self.assertEqual(self.gate(lull_between=pilot.lull.between_waves(101.5)), "combat_active")

    def test_no_trip_starts_with_a_zombie_inside_the_threat_radius(self):
        self.assertEqual(self.gate(nearest_units=trip.REPAIR_THREAT_UNITS), "zombie_near")

    def test_a_lull_with_no_zombie_near_is_allowed(self):
        self.assertIsNone(self.gate(nearest_units=trip.REPAIR_THREAT_UNITS + 1))
        self.assertIsNone(self.gate(nearest_units=None))

    def test_the_round_caps_trips_and_the_window_is_attempted_once(self):
        self.assertEqual(self.gate(trips_this_round=trip.MAX_TRIPS_PER_ROUND), "round_cap")
        self.assertEqual(self.gate(window_attempted=True), "already_attempted")

    def test_no_trip_starts_without_a_fresh_facade_recognition(self):
        self.assertEqual(self.gate(facade=False), "no_facade")

    def test_no_trip_starts_without_an_engine_sample_to_check_for_zombies(self):
        # An unknown zombie position is not the same as no zombie: the trip fails closed.
        self.assertEqual(self.gate(sampled=False), "no_engine_sample")


def make_trip(round_number=2):
    window = trip.choose_window(trip.load_barricades(PROTOTYPE), spawn=spawn_point())
    return trip.RepairTrip(window, round_number=round_number)


class RunTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock(100.0)
        self.pilot = pilot_in_round(2, at=self.clock.t)
        self.world = World(self.clock, prompt=None, balance=500)

    def run_trip(self, owner, **kwargs):
        return make_trip().run(self.pilot, owner, observe=self.world.observe, read_frame=self.world.read_frame,
                               clock=self.clock, sleep=self.clock.sleep, capture=self.world.capture, **kwargs)

    def test_the_walk_follows_the_facade_anchor_route_whatever_the_engine_pose(self):
        # An engine pose far from the anchor is grading evidence only: the walk is still the anchor route (#289 pass 4).
        self.world.eye = (-40, 380, 60)
        self.world.yaw = 0.0
        record = self.run_trip(Owner(self.clock))
        anchored = trip.plan_route(trip.FACADE_ANCHOR, make_trip().target, make_trip().stand[2])
        self.assertEqual(record["route_pieces"], len(anchored))
        self.assertEqual(record["route_units"], round(trip.route_length(anchored), 2))
        self.assertEqual(record["start_pose"], [-40.0, 380.0, 0.0])
        self.assertGreater(record["start_units_from_anchor"], 50.0)

    def test_a_zombie_closing_on_the_walk_stops_before_the_next_piece_and_aborts_to_combat(self):
        owner = Owner(self.clock)
        calls = {"n": 0}
        real_observe = self.world.observe

        def observe_closing():
            calls["n"] += 1
            # The zombie closes after the first few pieces of the outbound walk.
            self.world.nearest = 300.0 if calls["n"] > 3 else None
            return real_observe()

        record = make_trip().run(self.pilot, owner, observe=observe_closing, read_frame=self.world.read_frame,
                                 clock=self.clock, sleep=self.clock.sleep, capture=self.world.capture)
        self.assertEqual(record["abort_reason"], "zombie_closed")
        self.assertEqual(record["outcome"], "aborted:zombie_closed")
        self.assertEqual(owner.hold_calls, [], "no Use is pressed on an aborted walk")
        self.assertIsNone(record["return"], "combat owns the body: no walk back")
        self.assertFalse([e for e in owner.walks("s")], "no back key after the abort")
        self.assertGreater(len(owner.walks("w")), 0, "the abort came after the walk had started")

    def test_an_unknown_prompt_fails_closed_and_captures_up_to_eight_frames_near_the_window(self):
        owner = Owner(self.clock)
        self.world.prompt = None
        record = self.run_trip(owner)
        self.assertEqual(owner.hold_calls, [], "no Use while the prompt is unread")
        self.assertEqual(record["outcome"], "prompt_unknown")
        self.assertEqual(len(self.world.captured), trip.CAPTURE_MAX_FRAMES)
        self.assertEqual(record["captured_frames"], trip.CAPTURE_MAX_FRAMES)
        self.assertTrue(all(frame is not None for frame in self.world.captured))

    def test_arrival_captures_up_to_eight_frames_even_when_the_prompt_reads_none(self):
        # #289 take 7: the HUD read "none" (a matched label, not None) at arrival, so the old gate never captured.
        self.world.prompt = "none"
        owner = Owner(self.clock)
        record = self.run_trip(owner)
        self.assertEqual(record["prompt_read"], "none")
        self.assertEqual(record["outcome"], "no_repair_prompt")
        self.assertEqual(len(self.world.captured), trip.CAPTURE_MAX_FRAMES)
        self.assertEqual(record["captured_frames"], trip.CAPTURE_MAX_FRAMES)

    def test_arrival_logs_the_bot_eye_distance_to_the_board_and_to_the_stand(self):
        self.world.prompt = "none"
        self.world.eye = (-40.0, 470.0, 61.0)
        owner = Owner(self.clock)
        record = self.run_trip(owner)
        trip_obj = make_trip()
        expected_board = math.dist(self.world.eye[:2], trip_obj.target)
        expected_stand = math.dist(self.world.eye[:2], trip_obj.stand[:2])
        self.assertEqual(record["arrival_eye"], [-40.0, 470.0, 61.0])
        self.assertAlmostEqual(record["arrival_units"], round(expected_board, 1), places=1)
        self.assertAlmostEqual(record["arrival_stand_units"], round(expected_stand, 1), places=1)

    def test_an_arrival_without_an_engine_sample_records_no_distance(self):
        self.world.prompt = "none"
        self.world.eye = None
        record = self.run_trip(Owner(self.clock))
        self.assertIsNone(record["arrival_eye"])
        self.assertIsNone(record["arrival_units"])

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
        self.assertTrue(owner.walks("s"), "the inverse walks back with the back key")
        self.assertLessEqual(record["end"] - record["start"], trip.TRIP_MAX_S)
        self.assertGreater(owner.released, 0, "the trip ends with every input released")

    def test_no_trip_walks_without_a_fresh_facade_recognition(self):
        owner = Owner(self.clock)
        self.world.facade = False
        record = self.run_trip(owner)
        self.assertEqual(record["outcome"], "skipped:no_facade")
        self.assertEqual(owner.log, [])

    def test_a_turn_larger_than_one_look_packet_is_reissued_until_the_planned_turn_is_applied(self):
        owner = Owner(self.clock, packet=27)  # the envelope applies about 3 degrees per request from rest
        trip_run = make_trip()
        planned = [piece[1] for piece in trip_run.route if piece[0] == "turn"][0]
        record = trip_run.run(self.pilot, owner, observe=self.world.observe, read_frame=self.world.read_frame,
                              clock=self.clock, sleep=self.clock.sleep, capture=self.world.capture)
        applied = []
        for entry in owner.log:
            if entry[0] == "walk":
                break
            applied.append(entry[1])
        self.assertEqual(sum(applied), planned)
        self.assertEqual(record["outcome"], "prompt_unknown")

    def test_the_trip_is_appended_to_the_survival_evidence_and_counts_toward_the_round_cap(self):
        self.assertEqual(self.pilot.repair_trips, [])
        self.run_trip(Owner(self.clock))
        self.assertEqual(len(self.pilot.repair_trips), 1)
        gate = trip.trip_gate(lull_between=self.pilot.lull.between_waves(self.clock()), nearest_units=None,
                              trips_this_round=sum(1 for r in self.pilot.repair_trips if r["round"] == 2),
                              window_attempted=False, facade=True, sampled=True)
        self.assertEqual(gate, "round_cap")


class LoopFakeRunTests(unittest.TestCase):
    """The survival loop's entry point, driven as the scenario drives it: repeated checks, one trip at a time."""

    def setUp(self):
        self.clock = Clock(100.0)
        self.pilot = pilot_in_round(2, at=self.clock.t)
        self.world = World(self.clock, prompt=None, balance=500)
        self.loop = trip.RepairLoop(self.pilot, barricades=trip.load_barricades(PROTOTYPE), spawn=spawn_point())
        self.owner = Owner(self.clock)

    def step(self, **overrides):
        kwargs = dict(owner=self.owner, observe=self.world.observe, read_frame=self.world.read_frame,
                      clock=self.clock, sleep=self.clock.sleep, capture=self.world.capture)
        kwargs.update(overrides)
        return self.loop.step(self.clock.t, **kwargs)

    def test_no_check_runs_before_a_round_or_while_a_wave_is_active(self):
        fresh = trip.RepairLoop(mode.SurvivalPilot(None), barricades=trip.load_barricades(PROTOTYPE),
                                spawn=spawn_point())
        self.assertIsNone(fresh.step(self.clock.t, owner=self.owner, observe=self.world.observe,
                                     read_frame=self.world.read_frame, clock=self.clock, sleep=self.clock.sleep,
                                     capture=self.world.capture))
        self.pilot.observe_targets(4, self.clock.t)  # the next wave is active: the lull has ended
        self.assertIsNone(self.step())
        self.assertEqual(self.world.observations, 0)

    def test_resupply_priority_blocks_the_trip_while_the_gun_is_dry(self):
        self.assertIsNone(self.step(gun_dry=True))
        self.assertIsNone(self.step(resupply_busy=True))
        self.assertEqual(self.world.observations, 0)
        self.assertEqual(self.owner.log, [])
        self.assertEqual(self.pilot.repair_trips, [], "a priority refusal is not a trip")

    def test_the_trip_runs_once_per_round_and_the_second_check_is_refused_without_inputs(self):
        self.assertIsNotNone(self.step())
        self.clock.t += trip.REPAIR_CHECK_S
        log_size = len(self.owner.log)
        self.assertIsNone(self.step())
        self.assertEqual(len(self.owner.log), log_size)

    def test_the_survival_run_starts_arrives_fails_closed_captures_returns_and_resumes_combat(self):
        record = self.step()
        # The trip began with its own turns and walks from the measured anchor; no engine pose entered them.
        self.assertIsNone(record["gate"])
        self.assertEqual(record["outcome"], "prompt_unknown")
        self.assertIsNotNone(record["arrival"])
        self.assertEqual(self.owner.hold_calls, [], "unknown prompt: no Use")
        self.assertEqual(len(self.world.captured), trip.CAPTURE_MAX_FRAMES)
        self.assertIsNotNone(record["return"], "a finished trip walks back to the facade")
        self.assertGreater(len(self.owner.walks("s")), 0)
        self.assertGreater(self.owner.released, 0)
        # Combat resumes cleanly: the next wave ends the lull, so no further trip starts.
        self.pilot.observe_targets(3, self.clock.t)
        self.clock.t += trip.REPAIR_CHECK_S
        self.assertIsNone(self.step())

    def test_a_zombie_closing_during_the_walk_aborts_without_a_use_or_walk_back(self):
        calls = {"n": 0}
        real_observe = self.world.observe

        def closing():
            calls["n"] += 1
            self.world.nearest = 300.0 if calls["n"] > 3 else None
            return real_observe()

        record = self.step(observe=closing)
        self.assertEqual(record["outcome"], "aborted:zombie_closed")
        self.assertEqual(self.owner.hold_calls, [])
        self.assertIsNone(record["return"])
        self.assertGreater(self.owner.released, 0)
        self.assertEqual(self.owner.walks("s"), [], "combat owns the body after an abort")

    def test_resupply_priority_refuses_a_trip_that_would_otherwise_start(self):
        self.assertIsNone(self.step(gun_dry=True))
        self.assertIsNotNone(self.step(gun_dry=False))


class RepairPortTests(unittest.TestCase):
    """The scenario's adapter is the trip's only input path: walks become port actions, looks take a fresh frame."""

    class FakePlayer:
        def __init__(self, look_applies=None):
            self.calls = []
            self.look_applies = look_applies

        def act(self, action):
            self.calls.append(("act", action.name, action.duration_s))

        def frame(self):
            self.calls.append(("frame",))

        def look(self, counts):
            self.calls.append(("look", counts))
            return (counts[0] if self.look_applies is None else self.look_applies, counts[1])

        def hold_use(self, max_s, confirmed):
            self.calls.append(("hold_use", max_s))
            return 0.3

    class FakeInput:
        def __init__(self):
            self.released = 0

        def release_all(self):
            self.released += 1

    def setUp(self):
        sys.path.insert(0, str(ROOT / "tests" / "scenarios"))
        import playerbot_guided_integration as scenario

        self.scenario = scenario

    def test_a_walk_is_one_bounded_port_action_with_the_named_key(self):
        player, owner = self.FakePlayer(), self.FakeInput()
        port = self.scenario.RepairPort(player, owner)
        self.assertTrue(port.walk("s", 0.3))
        self.assertEqual(player.calls, [("act", "back", 0.3)])

    def test_a_look_takes_a_fresh_frame_then_requests_yaw_only(self):
        player = self.FakePlayer()
        port = self.scenario.RepairPort(player, self.FakeInput())
        self.assertEqual(port.look(-40), -40)
        self.assertEqual(player.calls, [("frame",), ("look", (-40, 0))])

    def test_a_refused_look_reports_no_applied_counts(self):
        port = self.scenario.RepairPort(self.FakePlayer(look_applies=0), self.FakeInput())
        self.assertEqual(port.look(25), 0)

    def test_the_held_use_and_the_release_go_through_the_port_and_the_input_owner(self):
        player, owner = self.FakePlayer(), self.FakeInput()
        port = self.scenario.RepairPort(player, owner)
        self.assertEqual(port.hold_use(1.0, lambda: False), 0.3)
        port.release()
        self.assertEqual(player.calls, [("hold_use", 1.0)])
        self.assertEqual(owner.released, 1)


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
