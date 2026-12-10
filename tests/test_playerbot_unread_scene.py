"""#289 pass 4: the approach never walks on an unread scene, board trips wait for a cleared wave, and a dry gun never waits.

Take 8 of 289-day-d2 (guided integration, nazi_zombie_prototype) walked into the spawn wall's prompt band with no
fresh scene reading. The approach's sweep issued 60 ms forward pieces while the scene worker was still behind:
input_log.json shows 'w' pieces at 364.063 and 364.133 after the prompt-visible frame at 364.03, and the buy
dispatched at 364.204. The prompt was gone by the certified frames (none, none, none), so the wall never bought.
Take 7 and take 3 stopped within 0.05 s of their decision frame and bought on the first certified frame.

Repair trip 374.587 (take 8) started 7.4 s into round 1, inside the RoundLull round-start window, before any zombie had
attacked the boards. Its route was dead-reckoned from the constant FACADE_ANCHOR (scenery-confirmed facade pose).

Resupply: a dry Colt (clip 0, reserve 0) at 888 points must start a trip at once, while a merely low gun waits for the
lull. Engine positions never steer a repair trip: the engine pose is grading evidence only.
"""
import inspect
import math
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from waw_harness import playerbot_navigate as navigate  # noqa: E402
from waw_harness import playerbot_repair_trip as trip  # noqa: E402
from waw_harness import playerbot_survival_mode as mode  # noqa: E402
from waw_harness.playerbot_approach import NO_TRANSACTION, READING_WAIT, READING_WAIT_S, SpawnApproach  # noqa: E402
from waw_harness.playerbot_shop import ShopView  # noqa: E402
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

    def test_an_outline_centred_step_waits_for_a_settled_reading_too(self):
        approach = SpawnApproach(0.)
        self.assertEqual(approach.step(1.0, outline=True, transaction=NO_TRANSACTION, center=.5, reading_t=.95),
                         "outline")
        self.assertEqual(approach.step(1.06, outline=True, transaction=NO_TRANSACTION, center=.5, reading_t=.95),
                         READING_WAIT)
        # A turn is a look, not a step into the prompt band, so it is never held for a reading.
        self.assertNotEqual(approach.step(1.1, outline=True, transaction=NO_TRANSACTION, center=.7, reading_t=.95),
                            READING_WAIT)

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
                      sampled=True)
        self.assertEqual(trip.trip_gate(**kwargs, round_number=1), "round_one")
        self.assertIsNone(trip.trip_gate(**kwargs, round_number=2))


class RepairRoutePoseTests(unittest.TestCase):
    """The trip steers by the engine pose toward the board (playerbot_navigate). Dead reckoning is gone (#289)."""

    BOARD = {"targetname": "pf587_auto1", "origin": [-30.0, 470.0, 0.0],
             "barricade_footprint": {"exterior_goal": [-30.0, 520.0, 0.0]}}

    def test_an_observation_without_a_sample_carries_no_yaw(self):
        self.assertIsNone(trip.TripObservation(t=0., prompt=None, balance=None, nearest_units=None).yaw)

    def test_the_trip_navigates_to_the_board_origin_within_the_wall_buy_reach(self):
        rt = trip.RepairTrip(self.BOARD, round_number=2)
        self.assertEqual(rt.target.xy, (-30.0, 470.0))
        self.assertEqual(rt.target.radius, navigate.INTERACT_REACH_UNITS)
        self.assertTrue(rt.target.face)

    def test_the_engine_pose_is_recorded_as_the_start_evidence_of_the_navigation(self):
        rt = trip.RepairTrip(self.BOARD, round_number=2)
        rt.record_start_evidence(trip.TripObservation(t=0., prompt=None, balance=None, nearest_units=None,
                                                      eye=(-40, 380, 60), yaw=0.0))
        record = rt._record()
        self.assertEqual(record["start_pose"], [-40.0, 380.0, 0.0])
        self.assertAlmostEqual(record["start_units_from_board"], round(math.dist((-40, 380), (-30, 470)), 1), places=1)
        self.assertEqual(record["navigation_source"], "engine_guided")

    def test_no_sample_leaves_the_start_evidence_empty(self):
        rt = trip.RepairTrip(self.BOARD, round_number=2)
        rt.record_start_evidence(trip.TripObservation(t=0., prompt=None, balance=None, nearest_units=None))
        self.assertIsNone(rt._record()["start_pose"])

    def test_no_dead_reckoning_identifier_remains_in_the_repair_trip(self):
        source = inspect.getsource(trip)
        for dead in ("FACADE_ANCHOR", "plan_route(", "retrace.", "route_history(", "pose_after("):
            self.assertNotIn(dead, source, dead)

class DryGunResupplyTests(unittest.TestCase):
    """Take 8's dry Colt at 888 points: a trip starts at once. A low but not dry gun waits for the lull."""

    def dry_colt(self, now):
        return ShopView(now, None, 888, "none", "colt", 0, 0, ammo_full=None, primaries=("colt",))

    def low_colt(self, now):
        return ShopView(now, None, 888, "none", "colt", 2, 0, ammo_full=None, primaries=("colt",))

    def pilot(self):
        return mode.SurvivalPilot(None, spawn_balance=500)

    def test_a_dry_colt_starts_a_kar98k_trip_during_combat_without_waiting_for_the_lull(self):
        pilot = self.pilot()
        pilot.observe_round(3, t=10.0)
        pilot.observe_targets(4, t=10.5)  # a wave is active: no lull
        now = 11.0
        request = mode.resupply_request(pilot, self.dry_colt(now), now)
        self.assertIsNotNone(request)
        self.assertEqual(request.target, "kar98k")

    def test_a_dry_colt_starts_at_the_round_start_too(self):
        pilot = self.pilot()
        pilot.observe_round(2, t=10.0)
        now = 10.05
        self.assertEqual(mode.resupply_request(pilot, self.dry_colt(now), now).target, "kar98k")

    def test_a_low_but_not_dry_colt_waits_while_a_wave_is_active(self):
        pilot = self.pilot()
        pilot.observe_round(3, t=10.0)
        pilot.observe_targets(4, t=10.5)
        now = 11.0
        decision = pilot.purchase_plan(self.low_colt(now), now)
        self.assertEqual((decision.action, decision.reason), ("skip", "combat_active"))

    def test_a_low_but_not_dry_colt_starts_once_the_wave_has_cleared(self):
        pilot = self.pilot()
        pilot.observe_round(3, t=10.0)
        pilot.observe_targets(4, t=10.5)
        pilot.observe_targets(0, t=20.0)
        now = 21.0
        self.assertEqual(mode.resupply_request(pilot, self.low_colt(now), now).target, "kar98k")


if __name__ == "__main__":
    unittest.main()
