"""#289 pass 4: the approach never walks on an unread scene, board trips wait for a cleared wave, and trips plan from
the measured pose.

Take 8 of 289-day-d2 (guided integration, nazi_zombie_prototype) walked into the spawn wall's prompt band with no
fresh scene reading. The approach's sweep issued 60 ms forward pieces while the scene worker was still behind:
input_log.json shows 'w' pieces at 364.063 and 364.133 after the prompt-visible frame at 364.03, and the buy
dispatched at 364.204. The prompt was gone by the certified frames (none, none, none), so the wall never bought.
Take 7 and take 3 stopped within 0.05 s of their decision frame and bought on the first certified post-stop frame.

Repair trip 374.587 (take 8) started 7.4 s into round 1, inside the RoundLull round-start window, before any zombie had
attacked the boards. Its route was planned from the constant FACADE_ANCHOR and arrived 101 units from the board.
"""
import math
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from waw_harness import playerbot_repair_trip as trip  # noqa: E402
from waw_harness import playerbot_survival_mode as mode  # noqa: E402
from waw_harness.playerbot_approach import (  # noqa: E402
    NO_TRANSACTION, READING_WAIT, READING_WAIT_S, SpawnApproach,
)
from waw_harness.playerbot_wallbuy import FRAME_LAG_S  # noqa: E402

# Take 8's rendered-reading latency: the decision frame at 364.03 was dispatched at 364.204 (0.17 s later).
READING_LATENCY_S = 0.17
# Take 8's scene readings arrive about every 0.1 s (the scene worker's cadence).
READING_PERIOD_S = 0.1


class UnreadSceneApproachTests(unittest.TestCase):
    def test_a_sweep_never_steps_without_a_fresh_reading(self):
        approach = SpawnApproach(0.)
        actions = [approach.step(now / 10, outline=False, transaction=NO_TRANSACTION, reading_t=None)
                   for now in range(20)]
        self.assertNotIn("forward", actions)
        self.assertIn(READING_WAIT, actions)

    def test_an_unread_scene_ends_the_approach_after_a_bounded_wait(self):
        approach = SpawnApproach(0.)
        now = 0.
        while approach.end_reason is None and now < 30.:
            approach.step(now, outline=False, transaction=NO_TRANSACTION, reading_t=None)
            now += .05
        self.assertEqual(approach.end_reason, "no_fresh_reading")
        self.assertLessEqual(now, READING_WAIT_S + .2)

    def test_a_forward_piece_waits_for_a_reading_that_shows_the_previous_piece(self):
        approach = SpawnApproach(0.)
        self.assertEqual(approach.step(1.0, outline=False, reading_t=.95), "forward")
        # A reading captured before the previous piece has settled is not enough to step again.
        self.assertEqual(approach.step(1.06, outline=False, reading_t=.95), READING_WAIT)
        self.assertEqual(approach.step(1.42, outline=False, reading_t=1.3), READING_WAIT)
        self.assertEqual(approach.step(1.5, outline=False, reading_t=1.0 + FRAME_LAG_S), "forward")

    def test_take8_cadence_gives_at_most_a_few_pieces_per_second_of_approach(self):
        """Replays take 8's reading cadence through the planner: forward pieces are decided only from readings
        that show the previous piece, so the approach cannot walk through the prompt band on blind frames.
        Take 8's blind approach issued about 20 'w' pieces in the 1.2 s before its decision (input_log.json)."""
        approach = SpawnApproach(363.0)
        starts, decided_from = [], []
        now = 363.0
        while now < 364.2 and approach.end_reason is None:
            # The newest reading whose capture time is old enough to have been delivered by now.
            readings = [t for t in (363.0 + k * READING_PERIOD_S for k in range(0, 40))
                        if t + READING_LATENCY_S <= now]
            reading_t = readings[-1] if readings else None
            action = approach.step(now, outline=False, transaction=NO_TRANSACTION, reading_t=reading_t)
            if action == "forward":
                starts.append(now)
                decided_from.append(reading_t)
            now += .02
        self.assertGreaterEqual(len(starts), 1)
        self.assertLessEqual(len(starts), 4)
        for prev, reading_t in zip(starts, decided_from[1:]):
            self.assertGreaterEqual(reading_t, prev + FRAME_LAG_S - 1e-6)

    def test_an_outline_centred_step_waits_for_a_settled_reading_too(self):
        approach = SpawnApproach(0.)
        self.assertEqual(approach.step(1.0, outline=True, transaction=NO_TRANSACTION, center=.5, reading_t=.95),
                         "outline")
        self.assertEqual(approach.step(1.06, outline=True, transaction=NO_TRANSACTION, center=.5, reading_t=.95),
                         READING_WAIT)
        # A turn is a look, not a step into the prompt band, so it is never held for a reading.
        self.assertNotEqual(approach.step(1.1, outline=True, transaction=NO_TRANSACTION, center=.7, reading_t=.95),
                            READING_WAIT)


class RoundLullAfterClearTests(unittest.TestCase):
    def test_a_round_start_alone_is_not_a_lull(self):
        lull = mode.RoundLull()
        lull.observe_round(2, t=10.0)
        self.assertFalse(lull.between_waves(10.5))
        self.assertFalse(lull.between_waves(12.0))

    def test_the_lull_opens_only_after_the_round_wave_has_cleared(self):
        lull = mode.RoundLull()
        lull.observe_round(2, t=10.0)
        lull.observe_targets(4, t=11.0)
        self.assertFalse(lull.between_waves(20.0))
        lull.observe_targets(0, t=30.0)
        self.assertTrue(lull.between_waves(31.0))

    def test_round_one_never_starts_a_board_trip(self):
        kwargs = dict(lull_between=True, nearest_units=None, trips_this_round=0, window_attempted=False,
                      facade=True, sampled=True)
        self.assertEqual(trip.trip_gate(**kwargs, round_number=1), "round_one")
        self.assertIsNone(trip.trip_gate(**kwargs, round_number=2))


class RepairStartPoseTests(unittest.TestCase):
    BOARD = {"targetname": "pf587_auto1", "origin": [-30.0, 470.0, 0.0],
             "barricade_footprint": {"exterior_goal": [-30.0, 520.0, 0.0]}}

    def test_an_observation_without_a_sample_carries_no_yaw(self):
        self.assertIsNone(trip.TripObservation(t=0., prompt=None, balance=None, nearest_units=None).yaw)

    def test_the_outbound_route_is_planned_from_the_measured_pose(self):
        rt = trip.RepairTrip(self.BOARD, round_number=2)
        eye, yaw = (-40.0, 380.0, 60), 0.0
        rt.adopt_start_pose(eye, yaw)
        end = trip.pose_after(rt.route, (eye[0], eye[1], yaw))
        self.assertLess(math.dist(end[:2], rt.target), 4.0)

    def test_the_fixed_anchor_route_misses_a_bot_that_stands_elsewhere(self):
        rt = trip.RepairTrip(self.BOARD, round_number=2)
        eye, yaw = (-40.0, 380.0, 60), 0.0
        end = trip.pose_after(rt.route, (eye[0], eye[1], yaw))
        self.assertGreater(math.dist(end[:2], rt.target), 4.0)

    def test_the_record_keeps_the_start_pose_and_its_distance_from_the_anchor(self):
        rt = trip.RepairTrip(self.BOARD, round_number=2)
        rt.adopt_start_pose((-40, 380, 60), 0.0)
        record = rt._record()
        self.assertEqual(record["start_pose"], [-40.0, 380.0, 0.0])
        self.assertGreater(record["start_units_from_anchor"], 0.)


if __name__ == "__main__":
    unittest.main()
