"""Offline contracts for combat kiting (#289): bounded strafes and backpedals.

Kiting moves only the body. The engine-guided aim owner keeps the camera, so
kite plans contain key edges and never a camera turn (unlike the scene-search
``MANEUVERS`` in ``playerbot_motion``, which ramp the view).
"""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from waw_harness import playerbot_kite as kite


class KiteDecisionTests(unittest.TestCase):
    def test_no_movement_until_a_landmark_is_recognized(self):
        policy = kite.KitePolicy()
        self.assertEqual(policy.decide(0.0, scene=False, hud_healthy=True).maneuver, None)
        self.assertEqual(policy.decide(0.5, scene=True, hud_healthy=True).maneuver, "strafe_left")

    def test_unhealthy_or_stale_hud_never_starts_a_move(self):
        policy = kite.KitePolicy()
        self.assertIsNone(policy.decide(0.0, scene=True, hud_healthy=False).maneuver)

    def test_rests_between_voluntary_maneuvers(self):
        policy = kite.KitePolicy()
        self.assertEqual(policy.decide(0.0, scene=True, hud_healthy=True).maneuver, "strafe_left")
        self.assertIsNone(policy.decide(0.5, scene=True, hud_healthy=True).maneuver)
        self.assertIsNotNone(policy.decide(kite.KITE_INTERVAL_S, scene=True, hud_healthy=True).maneuver)

    def test_strafes_alternate_direction_and_reversals_keep_the_dwell(self):
        policy = kite.KitePolicy()
        names = [policy.decide(t, scene=True, hud_healthy=True).maneuver
                 for t in (0.0, 1.2, 2.4, 3.6)]
        self.assertEqual(names, ["strafe_left", "strafe_right", "retreat", "strafe_left"])

    def test_rest_interval_always_outlasts_the_reversal_dwell_and_each_maneuver(self):
        # Two key presses never overlap, so every reversal is at least the rest interval apart.
        longest = max(duration for _, duration in kite.KITE_MANEUVERS.values())
        self.assertGreater(kite.KITE_INTERVAL_S * 1000, longest)
        self.assertGreaterEqual(kite.KITE_INTERVAL_S, kite.REVERSAL_DWELL_S)

    def test_backpedal_is_bounded_and_never_twice_in_a_row(self):
        policy = kite.KitePolicy()
        names = [policy.decide(i * 1.2, scene=True, hud_healthy=True).maneuver for i in range(12)]
        retreats = [i for i, name in enumerate(names) if name == "retreat"]
        self.assertTrue(retreats)
        for a, b in zip(retreats, retreats[1:]):
            self.assertGreater(b - a, 1)

    def test_lost_scenery_is_a_bounded_search_then_stop(self):
        policy = kite.KitePolicy()
        self.assertEqual(policy.decide(0.0, scene=True, hud_healthy=True).maneuver, "strafe_left")
        self.assertIsNone(policy.decide(1.2, scene=False, hud_healthy=True).maneuver)
        stopped = policy.decide(1.2 + kite.SCENE_SEARCH_S + 0.01, scene=False, hud_healthy=True)
        self.assertEqual(stopped.reason, "scenery_lost_bounded_stop")

    def test_kiting_resumes_after_a_fresh_landmark_on_exit(self):
        policy = kite.KitePolicy()
        policy.decide(0.0, scene=True, hud_healthy=True)
        policy.decide(1.2, scene=False, hud_healthy=True)
        policy.decide(1.2 + kite.SCENE_SEARCH_S + 0.5, scene=False, hud_healthy=True)
        resumed = policy.decide(10.0, scene=True, hud_healthy=True)
        self.assertIsNotNone(resumed.maneuver)

    def test_reload_or_purchase_in_progress_suspends_new_moves(self):
        policy = kite.KitePolicy()
        self.assertIsNone(policy.decide(0.0, scene=True, hud_healthy=True, busy=True).maneuver)


class KitePlanTests(unittest.TestCase):
    def test_every_kite_plan_is_keys_only_with_no_camera_turn(self):
        for name in kite.KITE_MANEUVERS:
            with self.subTest(name=name):
                plan = kite.kite_plan(name)
                self.assertTrue(plan)
                self.assertTrue(all(action in {"key_down", "key_up"} for _, action, _ in plan))
                self.assertLessEqual(plan[-1][0], 800)

    def test_plan_is_a_single_key_press_and_release(self):
        self.assertEqual(kite.kite_plan("strafe_left"), [(0, "key_down", "a"), (800, "key_up", "a")])
        self.assertEqual(kite.kite_plan("retreat"), [(0, "key_down", "s"), (650, "key_up", "s")])

    def test_unknown_maneuver_is_refused(self):
        with self.assertRaises(ValueError):
            kite.kite_plan("turn_around")


if __name__ == "__main__":
    unittest.main()
