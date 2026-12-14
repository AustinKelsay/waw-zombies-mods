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
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import test_playerbot_navigate as nav_tests  # noqa: E402
from waw_harness import playerbot_navigate as navigate  # noqa: E402
from waw_harness import playerbot_hud as hud
from waw_harness import playerbot_ocr as ocr
from waw_harness import playerbot_repair as repair
from waw_harness import playerbot_repair_trip as trip
from waw_harness import playerbot_retrace as retrace
from waw_harness import playerbot_survival_mode as mode
from waw_harness.playerbot import ACTION_MAX_S, HOLD_USE_MAX_S

FIXTURE = ROOT / "tests" / "fixtures" / "stock_map_entities.json"
PROTOTYPE = "nazi_zombie_prototype"  # Nacht der Untoten
REACH = 36.0  # footprint radius of every stock repair trigger on this map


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


class MovingWorld(nav_tests.World):
    """The kinematic stand-in from test_playerbot_navigate, observed as the trip sees it (TripObservation).

    Position and yaw move with the trip's own dispatched walks and looks, so a navigation really arrives or aborts. The
    world is its own clock (callable, with ``t`` and ``sleep``), shared by the trip, the pilot and the input owner.
    """

    def __init__(self, *, x, y, yaw=0.0, prompt=None, balance=500, nearest=None, facade=True, sampled=True, z=61.0):
        super().__init__(x, y, yaw)
        self.z = z
        self.prompt = prompt
        self.balance = balance
        self.nearest = nearest
        self.facade = facade
        self.sampled = sampled
        self.observations = 0
        self.captured = []

    def __call__(self):
        return self.t

    def observe(self):
        self.observations += 1
        self.t += retrace.SAMPLE_S
        return trip.TripObservation(t=self.t, prompt=self.prompt, balance=self.balance, nearest_units=self.nearest,
                                    facade=self.facade, sampled=self.sampled, frame=("frame", round(self.t, 3)),
                                    eye=(self.x, self.y, self.z) if self.sampled else None,
                                    yaw=self.yaw if self.sampled else None)

    def read_frame(self):
        return trip.TripObservation(t=self.t, prompt=None, balance=self.balance, nearest_units=None, facade=False,
                                    sampled=False, frame=None)

    def capture(self, observation):
        self.captured.append(observation.frame)


class TripOwner(nav_tests.Owner):
    """The trip's one input path: the navigator's owner plus the held Use. ``log`` keeps every dispatched input."""

    def __init__(self, world, hold_script=None):
        super().__init__(world)
        self.hold_script = hold_script
        self.hold_calls = []
        self.log = []

    def walk(self, key, seconds):
        sent = super().walk(key, seconds)
        if sent:
            self.log.append(("walk", key, seconds))
        return sent

    def look(self, counts):
        applied = super().look(counts)
        self.log.append(("look", applied))
        return applied

    def hold_use(self, max_s, confirmed):
        self.hold_calls.append(max_s)
        return self.hold_script(max_s, confirmed) if self.hold_script else None

    def walks(self, key=None):
        return [entry for entry in self.log if entry[0] == "walk" and (key is None or entry[1] == key)]


def pilot_in_round(round_number=2, at=100.0):
    """A pilot in a round whose wave has spawned and cleared: the lull a board trip needs (#289 pass 4)."""
    pilot = mode.SurvivalPilot(None)
    pilot.observe_round(round_number, at)
    pilot.observe_targets(3, at + 1.0)
    pilot.observe_targets(0, at + 2.0)
    return pilot


def anchor_rows():
    return json.loads(ANCHOR_FIXTURE.read_text(encoding="utf-8"))["rows"]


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

    def test_stand_point_is_on_the_trigger_edge_on_the_room_side_facing_the_board(self):
        window = trip.choose_window(self.boards, spawn=self.spawn)
        sx, sy, syaw = trip.stand_point(window)
        ox, oy, _ = window["origin"]
        self.assertAlmostEqual(sx, -184.0)
        self.assertAlmostEqual(sy, 487.0)
        self.assertAlmostEqual(syaw, 180.0)
        self.assertAlmostEqual(((sx - ox) ** 2 + (sy - oy) ** 2) ** .5, REACH)
        # The room side is the opposite side from the exterior goal (the outside, where zombies stand).
        self.assertGreater(sx, window["barricade_footprint"]["exterior_goal"][0])


class GateTests(unittest.TestCase):
    def gate(self, **overrides):
        kwargs = dict(lull_between=True, nearest_units=None, trips_this_round=0, window_attempted=False,
                      sampled=True)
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

    def test_no_facade_recognition_is_needed_to_start_a_trip(self):
        # The start pose and the route come from the engine sample now, so the scenery is not a gate.
        self.assertIsNone(self.gate())

    def test_no_trip_starts_without_an_engine_sample_to_check_for_zombies(self):
        # An unknown zombie position is not the same as no zombie: the trip fails closed.
        self.assertEqual(self.gate(sampled=False), "no_engine_sample")


def make_trip(round_number=2):
    window = trip.choose_window(trip.load_barricades(PROTOTYPE), spawn=spawn_point())
    return trip.RepairTrip(window, round_number=round_number)


class RunTests(unittest.TestCase):
    def setUp(self):
        spawn = spawn_point()
        self.world = MovingWorld(x=spawn[0], y=spawn[1], prompt=None, balance=500)
        self.clock = self.world
        self.pilot = pilot_in_round(2, at=self.clock.t)

    def run_trip(self, owner, **kwargs):
        return make_trip().run(self.pilot, owner, observe=self.world.observe, read_frame=self.world.read_frame,
                               clock=self.clock, sleep=self.clock.sleep, capture=self.world.capture, **kwargs)

    def test_the_walk_starts_from_the_engine_pose_and_arrives_at_the_board(self):
        # The navigation steers from the engine pose to the board (playerbot_navigate), not from a measured anchor.
        record = self.run_trip(TripOwner(self.world))
        spawn = spawn_point()
        self.assertEqual(record["start_pose"], [round(spawn[0], 3), round(spawn[1], 3), 0.0])
        self.assertEqual(record["navigation_source"], "engine_guided")
        self.assertEqual(record["navigation"]["outcome"], "arrived")
        self.assertIsNotNone(record["arrival"])
        self.assertLessEqual(record["arrival_units"], REACH)

    def test_a_zombie_closing_on_the_walk_stops_before_the_next_piece_and_aborts_to_combat(self):
        owner = TripOwner(self.world)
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
        owner = TripOwner(self.world)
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
        owner = TripOwner(self.world)
        record = self.run_trip(owner)
        self.assertEqual(record["prompt_read"], "none")
        self.assertEqual(record["outcome"], "no_repair_prompt")
        self.assertEqual(len(self.world.captured), trip.CAPTURE_MAX_FRAMES)
        self.assertEqual(record["captured_frames"], trip.CAPTURE_MAX_FRAMES)

    def test_arrival_logs_the_bot_eye_distance_to_the_board_and_to_the_stand(self):
        # Start in reach of the board and facing it, so the navigation arrives without a walk.
        board = make_trip().target
        eye = (board.x - 20.0, board.y - 17.0)
        self.world.x, self.world.y = eye
        self.world.yaw = math.degrees(math.atan2(board.y - eye[1], board.x - eye[0]))
        self.world.prompt = "none"
        record = self.run_trip(TripOwner(self.world))
        stand = make_trip().stand
        self.assertEqual(record["arrival_eye"], [round(eye[0], 1), round(eye[1], 1), 61.0])
        self.assertAlmostEqual(record["arrival_units"], round(math.dist(eye, board.xy), 1), places=1)
        self.assertAlmostEqual(record["arrival_stand_units"], round(math.dist(eye, stand[:2]), 1), places=1)

    def test_an_arrival_without_an_engine_sample_records_no_distance(self):
        self.world.prompt = "none"
        self.world.sampled = False
        record = self.run_trip(TripOwner(self.world))
        self.assertIsNone(record["arrival_eye"])
        self.assertIsNone(record["arrival_units"])

    def test_a_different_prompt_never_presses_use(self):
        owner = TripOwner(self.world)
        self.world.prompt = "kar98k:gun"
        record = self.run_trip(owner)
        self.assertEqual(owner.hold_calls, [])
        self.assertEqual(record["outcome"], "no_repair_prompt")

    def test_a_previous_prompt_cannot_authorize_use_on_a_blank_or_stale_arrival(self):
        self.world.prompt = repair.REPAIR_PROMPT
        owner = TripOwner(self.world)

        def arrival():
            scene = self.world.observe()
            if self.world.captured:
                return trip.TripObservation(t=scene.t - .6, prompt=repair.REPAIR_PROMPT, balance=500,
                                            nearest_units=None, sampled=True)
            return trip.TripObservation(t=scene.t, prompt=None, balance=None, nearest_units=None, sampled=True)

        self.run_trip(owner, arrival=arrival)
        self.assertTrue(self.world.captured)
        self.assertEqual(owner.hold_calls, [])

    def test_a_repair_prompt_holds_use_and_a_positive_score_delta_confirms_the_repair(self):
        self.world.prompt = repair.REPAIR_PROMPT

        def hold(max_s, confirmed):
            self.world.balance = 510  # the stock rebuild debits and scores during the hold
            self.assertTrue(confirmed())
            return 0.2

        owner = TripOwner(self.world, hold_script=hold)
        record = self.run_trip(owner)
        self.assertEqual(owner.hold_calls, [repair.REPAIR_HOLD_MS / 1000])
        self.assertEqual(record["outcome"], "repair_confirmed")
        self.assertEqual(record["score_delta"], 10)
        self.assertEqual(record["use_hold_ms"], 200)

    def test_a_repair_prompt_with_no_score_change_is_unresolved_not_confirmed(self):
        self.world.prompt = repair.REPAIR_PROMPT
        record = self.run_trip(TripOwner(self.world, hold_script=lambda max_s, confirmed: 0.5))
        self.assertNotEqual(record["outcome"], "repair_confirmed")
        self.assertEqual(record["score_delta"], 0)

    def test_late_ocr_from_before_the_hold_never_proves_a_repair(self):
        self.world.prompt = repair.REPAIR_PROMPT
        observe, read = self.world.observe, self.world.read_frame
        previous = self.clock.t

        def hold(max_s, confirmed):
            self.world.balance = 520
            self.assertFalse(confirmed())
            return None

        self.world.observe = lambda: replace(observe(), score_t=previous)
        self.world.read_frame = lambda: replace(read(), score_t=previous)
        record = self.run_trip(TripOwner(self.world, hold_script=hold))
        self.assertEqual(record["outcome"], "repair_unresolved")
        self.assertIsNone(record["score_delta"])
        self.assertIsNone(self.pilot.repair.pending)
        self.assertIn(record["window"], self.pilot.repair.attempted)

    def test_the_held_use_is_bounded_by_the_port_hold_limit(self):
        self.world.prompt = repair.REPAIR_PROMPT
        owner = TripOwner(self.world, hold_script=lambda max_s, confirmed: None)
        self.run_trip(owner)
        self.assertEqual(owner.hold_calls, [repair.REPAIR_HOLD_MS / 1000])
        self.assertLessEqual(owner.hold_calls[0], HOLD_USE_MAX_S)

    def test_the_return_navigates_to_the_fighting_spot_and_records_every_evidence_field(self):
        owner = TripOwner(self.world)
        record = self.run_trip(owner)
        for field in ("window", "round", "stand", "target", "navigation_source", "start_pose",
                      "start_units_from_board", "navigation", "start", "arrival", "prompt_read", "captured_frames",
                      "use_hold_ms", "balance_before", "balance_after", "score_delta", "outcome", "abort_reason",
                      "return", "end"):
            self.assertIn(field, record)
        self.assertEqual(record["window"], "pf587_auto1")
        self.assertEqual(record["return"]["target"], "fighting_spot")
        self.assertEqual(record["return"]["outcome"], "arrived")
        self.assertTrue(owner.walks("w"), "the navigation walks forward toward each target")
        self.assertGreater(owner.released, 0, "the trip ends with every input released")

    def test_no_trip_needs_a_facade_recognition_to_start(self):
        # The start pose and the route come from the engine sample, so the scenery is never a gate.
        self.world.facade = False
        record = self.run_trip(TripOwner(self.world))
        self.assertFalse(record["outcome"].startswith("skipped"), record["outcome"])
        self.assertIsNotNone(record["navigation"])

    def test_the_trip_time_budget_is_shared_by_its_navigations_and_an_exhausted_budget_walks_nothing(self):
        self.addCleanup(setattr, trip, "TRIP_MAX_S", trip.TRIP_MAX_S)
        trip.TRIP_MAX_S = 0.0
        owner = TripOwner(self.world)
        record = self.run_trip(owner)
        self.assertEqual(record["abort_reason"], "time_cap")
        self.assertEqual(record["navigation"]["abort_reason"], "time_cap")
        self.assertEqual(owner.walks(), [], "no walk once the trip budget is spent")

    def test_a_turn_to_the_board_is_reissued_until_the_planned_turn_is_applied(self):
        # Facing away from the board, the first navigation piece is a large turn. The envelope applies at most one
        # packet per request, so the trip reissues the planned turn until it is applied in full.
        board = make_trip().target
        spawn = spawn_point()
        needed = wrap(math.degrees(math.atan2(board.y - spawn[1], board.x - spawn[0])) - 180.0)
        self.world.yaw = 180.0
        self.world.prompt = None
        self.run_trip(TripOwner(self.world))
        first_walk = self.world.walks[0][0]
        turned = sum(delta for t, delta in self.world.packets if t <= first_walk)
        self.assertAlmostEqual(turned, needed, delta=1.0)
        self.assertGreater(len([p for p in self.world.packets if p[0] <= first_walk]), 1,
                           "the turn needed more than one look request")

    def test_the_trip_is_appended_to_the_survival_evidence_and_counts_toward_the_round_cap(self):
        self.assertEqual(self.pilot.repair_trips, [])
        self.run_trip(TripOwner(self.world))
        self.assertEqual(len(self.pilot.repair_trips), 1)
        gate = trip.trip_gate(lull_between=self.pilot.lull.between_waves(self.clock()), nearest_units=None,
                              trips_this_round=sum(1 for r in self.pilot.repair_trips if r["round"] == 2),
                              window_attempted=False, sampled=True)
        self.assertEqual(gate, "round_cap")


class EvidenceSerialisationTests(unittest.TestCase):
    """The trip records written to survival.json serialise with realistic values and every new field present (#289)."""

    NAV_KEYS = ("target", "outcome", "abort_reason", "start", "arrival", "pieces", "side_steps",
                "turn_applied_counts", "path", "path_truncated")

    def serialise(self, payload):
        import json
        return json.loads(json.dumps(payload, indent=2, allow_nan=False))

    def check_trip(self, record):
        for key in ("navigation_source", "start_pose", "start_units_from_board", "target", "navigation", "return",
                    "outcome", "abort_reason"):
            self.assertIn(key, record)
        self.assertEqual(record["navigation_source"], "engine_guided")
        for leg in (record["navigation"], record["return"]):
            if leg is None:
                continue
            for key in self.NAV_KEYS:
                self.assertIn(key, leg)
            self.assertIsInstance(leg["path"], list)

    def test_completed_trip_serialises_with_realistic_values(self):
        spawn = spawn_point()
        clock = MovingWorld(x=spawn[0], y=spawn[1], yaw=0.0, prompt="none", balance=500)
        pilot = pilot_in_round(2, at=clock.t)
        owner = TripOwner(clock)
        record = make_trip().run(pilot, owner, observe=clock.observe, read_frame=clock.read_frame, clock=clock,
                                 sleep=clock.sleep, capture=clock.capture)
        self.check_trip(record)
        self.assertEqual(record["navigation"]["outcome"], "arrived")
        self.assertGreater(len(record["navigation"]["path"]), 1)
        stored = self.serialise({"repair_trips": pilot.repair_trips,
                                 "navigation_trips": [{"reason": "repair", "navigation_source": "engine_guided",
                                                       **record["navigation"]}]})
        self.assertEqual(stored["repair_trips"][0]["navigation_source"], "engine_guided")
        self.assertEqual(stored["navigation_trips"][0]["target"], record["navigation"]["target"])

    def test_aborted_trip_without_an_engine_sample_still_serialises(self):
        clock = MovingWorld(x=0.0, y=0.0, sampled=False)
        pilot = pilot_in_round(2, at=clock.t)
        record = make_trip().run(pilot, TripOwner(clock), observe=clock.observe, read_frame=clock.read_frame,
                                 clock=clock, sleep=clock.sleep, capture=clock.capture)
        self.assertEqual(record["outcome"], "skipped:no_engine_sample")
        stored = self.serialise({"repair_trips": pilot.repair_trips})
        self.assertIsNone(stored["repair_trips"][0]["start_pose"])
        self.assertIsNone(stored["repair_trips"][0]["start_units_from_board"])


class LoopFakeRunTests(unittest.TestCase):
    """The survival loop's entry point, driven as the scenario drives it: repeated checks, one trip at a time."""

    def setUp(self):
        spawn = spawn_point()
        self.world = MovingWorld(x=spawn[0], y=spawn[1], prompt=None, balance=500)
        self.clock = self.world
        self.pilot = pilot_in_round(2, at=self.clock.t)
        self.loop = trip.RepairLoop(self.pilot, barricades=trip.load_barricades(PROTOTYPE), spawn=spawn_point())
        self.owner = TripOwner(self.world)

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
        # The trip began from the engine pose and navigated to the board; the navigator decided every piece.
        self.assertIsNone(record["gate"])
        self.assertEqual(record["outcome"], "prompt_unknown")
        self.assertIsNotNone(record["arrival"])
        self.assertEqual(self.owner.hold_calls, [], "unknown prompt: no Use")
        self.assertEqual(len(self.world.captured), trip.CAPTURE_MAX_FRAMES)
        self.assertIsNotNone(record["return"], "a finished trip navigates back to the fighting spot")
        self.assertTrue(self.owner.walks("w"))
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
    """A HUD balance alone or a frame near a window cannot authorize a repair."""

    def test_nacht_repair_prompt_and_balance_are_legible_together(self):
        from waw_harness.capture import read_png
        # The two unscaled bands from the same 720p Nacht frame. The
        # remainder is black to keep the fixture small and the test local.
        image = read_png(ROOT / "tests" / "fixtures" / "playerbot_panel" / "nacht_repair_hud.png")
        frame = ocr.Picture(image.width, image.height, image.channels, b"".join(image.rows))
        self.assertEqual(hud.read_prompt(frame), repair.REPAIR_PROMPT)
        self.assertEqual(ocr.read_repair_balance(frame), 2480)

    def test_repair_reading_carries_the_actual_capture_time_even_when_ocr_takes_a_while(self):
        frame = SimpleNamespace(t_mono=94.25)
        for amount in (None, True, -1):
            self.assertIsNone(trip.observe_board(frame, amount, None, recognized=False).prompt)
        reading = trip.observe_board(frame, 0, None, recognized=True)
        self.assertEqual((reading.t, reading.prompt, reading.balance), (94.25, repair.REPAIR_PROMPT, 0))
        self.assertFalse(reading.sampled)

    def test_a_kar98k_prompt_frame_never_reads_as_the_repair_prompt(self):
        frame = take13_frame()
        self.assertEqual(hud.read_prompt(frame), "kar98k:gun")
        self.assertNotEqual(hud.read_prompt(frame), repair.REPAIR_PROMPT)
        self.assertIsNone(ocr.read_repair_balance(frame))

    def test_the_repair_window_frames_read_no_prompt_not_the_repair(self):
        entry = next(e for e in corpus_labels() if e["id"] == "png-repair-capture-03-round1-pf587-auto1-png008")
        band = corpus_prompt_band(entry)
        self.assertEqual(ocr.read_prompt_band(band), "none")
        self.assertNotEqual(ocr.read_prompt_band(band), repair.REPAIR_PROMPT)


def take13_frame():
    from waw_harness.capture import read_png
    image = read_png(ROOT / "tests" / "fixtures" / "playerbot_panel" / "take13_wall_prompt_bright_scene.png")
    return SimpleNamespace(t_mono=1.0, width=image.width, height=image.height, channels=image.channels,
                           pixels=b"".join(image.rows))


def corpus_labels():
    return json.loads((ROOT / "tests" / "fixtures" / "playerbot_ocr" / "labels.json").read_text())["frames"]


def corpus_prompt_band(entry):
    from waw_harness.capture import read_png
    image = read_png(ROOT / "tests" / "fixtures" / "playerbot_ocr" / "frames" / entry["id"] / "prompt.png")
    return ocr.Picture(image.width, image.height, image.channels, b"".join(image.rows))


if __name__ == "__main__":
    unittest.main()
