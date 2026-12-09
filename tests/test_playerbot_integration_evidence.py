"""Private integrated diagnostic verdicts on independent worked traces."""
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from waw_harness.playerbot_integration_evidence import current_loss, measure_maneuver_dwell, recovery_verdict, station_arbitration_verdict


class IntegratedEvidenceTests(unittest.TestCase):
    def test_sequence_exit_fallback_uses_the_current_loss_episode(self):
        # An earlier search that never reacquired leaves a stale stamp behind.
        scene = [{"at": 1., "recognized": True}, {"at": 2., "recognized": False},
                 {"at": 9., "recognized": True}, {"at": 20., "recognized": False},
                 {"at": 21., "recognized": False}]
        self.assertEqual(current_loss(scene), 20.)
        self.assertIsNone(current_loss(scene[:3]))
        self.assertIsNone(current_loss([]))
        self.assertEqual(current_loss([{"at": 5., "recognized": False}]), 5.)

    def test_recovery_needs_recent_displacement_and_actual_deliberate_search(self):
        shot = [{"observed_by_host": 10.}]
        track = [{"decision_at": t, "sample": {"eye": eye}} for t, eye in
                 ((10.2, [0,0,0]), (11.9, [20,0,0]))]
        attempts = [{"loss_at": 12., "search_started": 12.1, "reacquired_at": 12.5}]
        scene = [{"at": 11.8, "recognized": True, "phase": "engagement"},
                 {"at": 12., "recognized": False, "phase": "engagement"},
                 {"at": 12.5, "recognized": True, "phase": "recovery"}]
        audit = [{"kind": "maneuver_dispatched", "input": [(12.2, "move_relative", "4,0")]}]
        self.assertTrue(recovery_verdict(track, shot, attempts, scene, audit)[0]["passed"])
        self.assertFalse(recovery_verdict(track, shot, attempts, scene, [])[0]["passed"])
        self.assertFalse(recovery_verdict(track, shot, attempts, scene[1:], audit)[0]["passed"])
        track[-1]["decision_at"] = 11
        self.assertFalse(recovery_verdict(track, shot, attempts, scene, audit)[0]["passed"])

    def test_a_stale_pose_fails_recovery_even_with_large_post_shot_excursion(self):
        # #319 take 1 attempt 2 (CONSTRUCTED shape): 55.6 units of excursion, but the last combat pose
        # was 0.8 s before the loss, outside the 0.5 s freshness window, so the recovery must still fail.
        shot = [{"observed_by_host": 10.}]
        track = [{"decision_at": 10.2, "sample": {"eye": [0, 0, 0]}},
                 {"decision_at": 11.3, "sample": {"eye": [55.6, 0, 0]}}]
        attempts = [{"loss_at": 12.1, "search_started": 12.15, "reacquired_at": 12.6}]
        scene = [{"at": 11.9, "recognized": True, "phase": "engagement"},
                 {"at": 12.1, "recognized": False, "phase": "engagement"},
                 {"at": 12.6, "recognized": True, "phase": "recovery"}]
        audit = [{"kind": "maneuver_dispatched", "input": [(12.3, "move_relative", "4,0")]}]
        verdict = recovery_verdict(track, shot, attempts, scene, audit)[0]
        self.assertGreater(verdict["recent_post_shot_horizontal_excursion"], 50)
        self.assertFalse(verdict["fresh_pose_at_loss"])
        self.assertFalse(verdict["passed"])

    def test_match_continuity_rejects_map_restart_without_new_epoch(self):
        from waw_harness.playerbot_integration_evidence import match_continuity

        track = [{"decision_at": i, "sample": {"epoch": 1, "generation": 1, "engine_ms": t}}
                 for i,t in enumerate((100, 150, 200))]
        self.assertTrue(match_continuity(track, [])["passed"])
        # Native map_restart may preserve the log-tail epoch.
        track.append({"decision_at": 3, "sample": {"epoch": 1, "generation": 1, "engine_ms": 50}})
        result = match_continuity(track, [])
        self.assertFalse(result["passed"])
        self.assertEqual(len(result["clock_regressions"]), 1)
        self.assertFalse(match_continuity(track[:3], [{"source_offset": 123}])["passed"])

    def test_maneuver_dwell_measures_actual_walk_reload_overlap(self):
        records = [{"kind": "maneuver_dispatched", "maneuver": "reload_walk",
                    "input": [(1, "key_down", "w"), (1.01, "key_down", "r"),
                              (1.09, "key_up", "r"), (1.1, "key_up", "w")]}]
        report = measure_maneuver_dwell(records)["reload_walk"]
        self.assertAlmostEqual(report["moving_s"], .1)
        self.assertAlmostEqual(report["reload_overlap_s"], .08)
        self.assertEqual(report["look_packets"], 0)

    def test_station_native_event_and_actual_arbitration_must_share_use_window(self):
        windows = [{"started": 10., "ended": 11., "before_offset": 20, "after_offset": 40,
                    "input": [[10.2, "key_down", "f"], [10.4, "key_up", "f"]]}]
        opens = [{"source_offset": 30, "station": "perks"}]
        audit = [{"kind": "combat_arbitration", "phase": "station", "blocked": True, "at": at}
                 for at in (10.1, 10.5)]
        self.assertTrue(station_arbitration_verdict(windows, opens, audit, [])[0]["passed"])
        self.assertFalse(station_arbitration_verdict(windows, [{"source_offset": 45}], audit, [])[0]["passed"])
        self.assertFalse(station_arbitration_verdict(windows, opens, audit[:1], [])[0]["passed"])
        self.assertFalse(station_arbitration_verdict(windows, opens, audit,
                         [{"input": [[10.3, "move_relative", "2,0"]]}])[0]["passed"])


class PurchaseCorroborationTests(unittest.TestCase):
    """Private engine weapon list corroborates the HUD-confirmed buy; it never decides it (#253)."""

    def test_the_engine_weapon_list_must_hold_the_purchased_gun_exactly(self):
        from waw_harness.playerbot_integration_evidence import engine_weapons_corroborate

        self.assertTrue(engine_weapons_corroborate("colt,kar98k", "kar98k"))
        self.assertTrue(engine_weapons_corroborate(["colt", "kar98k"], "kar98k"))
        self.assertFalse(engine_weapons_corroborate("colt", "kar98k"))
        self.assertFalse(engine_weapons_corroborate("colt,kar98k_scoped", "kar98k"))
        self.assertFalse(engine_weapons_corroborate("-", "kar98k"))
        self.assertFalse(engine_weapons_corroborate(None, "kar98k"))


class PurchaseEvidenceCriterionTests(unittest.TestCase):
    """The spawn Kar98k criterion: a HUD-confirmed buy plus private corroboration from the same confirmation (#253)."""

    def test_a_confirmed_buy_needs_a_private_weapon_list_that_holds_the_gun(self):
        from waw_harness.playerbot_integration_evidence import purchase_corroborated

        confirmed = [{"reason": "wall_hud_confirmed"}]
        self.assertTrue(purchase_corroborated(confirmed, [{"engine_weapons_private": "kar98k,zombie_colt"}]))
        # The hold path and the post-hold window both record the list; either path may confirm the buy.
        self.assertTrue(purchase_corroborated(confirmed, [{"engine_weapons_private": "colt"},
                                                          {"engine_weapons_private": "colt,kar98k"}]))
        self.assertFalse(purchase_corroborated(confirmed, [{"engine_weapons_private": "colt"}]))
        self.assertFalse(purchase_corroborated(confirmed, []))
        self.assertFalse(purchase_corroborated([], [{"engine_weapons_private": "kar98k"}]))
        self.assertFalse(purchase_corroborated(confirmed, [{"engine_weapons_private": None}]))


class TestRecoveryPoseFreshnessMatchesTheWalkBurst(unittest.TestCase):
    """#319 take 1 attempt 2: a loss during a walk burst had no combat pose inside the 0.5 s freshness window.

    The search walk is a bounded burst that sends no combat pose. The burst is short enough that a loss
    during it is still inside the freshness window measured from the last combat tick before the walk.
    """

    def test_a_loss_during_a_short_walk_burst_keeps_a_fresh_pose(self):
        from waw_harness.playerbot_integration_evidence import FRESH_POSE_S, WALK_BURST_S
        self.assertLess(WALK_BURST_S, FRESH_POSE_S)
        shot = [{"observed_by_host": 10.}]
        walk_started = 11.9
        track = [{"decision_at": 10.2, "sample": {"eye": [0, 0, 0]}},
                 {"decision_at": walk_started, "sample": {"eye": [20, 0, 0]}}]
        lost = walk_started + WALK_BURST_S
        attempts = [{"loss_at": lost, "search_started": lost + .05, "reacquired_at": lost + .5}]
        scene = [{"at": lost - .2, "recognized": True, "phase": "engagement"},
                 {"at": lost, "recognized": False, "phase": "engagement"},
                 {"at": lost + .5, "recognized": True, "phase": "recovery"}]
        audit = [{"kind": "maneuver_dispatched", "input": [(lost + .1, "move_relative", "4,0")]}]
        self.assertTrue(recovery_verdict(track, shot, attempts, scene, audit)[0]["fresh_pose_at_loss"])
