"""Offline contracts for the close-knife rule (#289 controller v5).

Take 6 of #252 (fixture ``take6_close_range_track.json``) had zombies 26-35 game
units from the player, inside the 64-unit knife range, for about 3 s, yet made
no knife decision: the v4 policy only reached the knife after its aim error fell
under 1.5 degrees, and that never happened while the zombie circled close in.
"""

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from waw_harness.playerbot_combat import (AimSettings, CombatPolicy, CombatSample, GUIDANCE_VERSIONS,
                                          ZombieTarget)

FIXTURE = ROOT / "tests" / "fixtures" / "playerbot_survival" / "take6_close_range_track.json"
NOISELESS = AimSettings(reaction_delay_ms=250, aim_error_sd_deg=0.0, seed=0)
AXES = {"yaw": {"small_step_median": -0.11, "max_count_supported": 512},
        "pitch": {"small_step_median": 0.109765625, "max_count_supported": 256}}
EYE = (0, 0, 64)


def close_sample(seq, t, *, yaw=0.0, distance=30, busy=False, weapon="kar98k"):
    """A fresh Solo sample with one visible zombie ``distance`` units dead ahead of bearing 0."""
    return CombatSample(seq=seq, epoch=1, generation=1, engine_ms=int(round(t * 1000)),
                        started=t - .01, ended=t, eye=EYE, yaw=yaw, pitch=0.0, weapon=weapon,
                        clip=5, stock=50, targets=(ZombieTarget(278, (EYE[0] + distance, 0, EYE[2])),),
                        weapon_busy=busy, ack_offset=seq)


def decide_after_acquisition(policy, *, yaw, distance=30, busy=False, weapon="kar98k"):
    """First sample acquires the zombie; the second is past the 250 ms reaction delay."""
    policy.decide(close_sample(1, 10.0, yaw=yaw, distance=distance, busy=busy, weapon=weapon), now=10.0, enabled=True)
    return policy.decide(close_sample(2, 10.3, yaw=yaw, distance=distance, busy=busy, weapon=weapon),
                         now=10.3, enabled=True)


class CloseKnifeTests(unittest.TestCase):
    def test_v5_knifes_a_zombie_inside_the_lateral_cone_without_fine_aim(self):
        # 40 degrees off at 30 units: lateral offset 19.3 units, inside the 24-unit cone.
        decision = decide_after_acquisition(CombatPolicy(NOISELESS, AXES, controller_version=5), yaw=40)
        self.assertEqual(decision.action, "knife")

    def test_v4_keeps_looking_at_the_same_geometry(self):
        decision = decide_after_acquisition(CombatPolicy(NOISELESS, AXES, controller_version=4), yaw=40)
        self.assertEqual(decision.action, "look")

    def test_outside_the_lateral_cone_the_v5_policy_still_looks(self):
        # 60 degrees off at 30 units: lateral offset 26 units, outside the cone.
        decision = decide_after_acquisition(CombatPolicy(NOISELESS, AXES, controller_version=5), yaw=60)
        self.assertEqual(decision.action, "look")

    def test_a_zombie_behind_the_view_is_never_a_knife_however_close(self):
        decision = decide_after_acquisition(CombatPolicy(NOISELESS, AXES, controller_version=5), yaw=180, distance=20)
        self.assertNotEqual(decision.action, "knife")

    def test_beyond_knife_range_is_never_a_knife(self):
        decision = decide_after_acquisition(CombatPolicy(NOISELESS, AXES, controller_version=5), yaw=5, distance=80)
        self.assertNotEqual(decision.action, "knife")

    def test_busy_weapon_defers_the_knife(self):
        decision = decide_after_acquisition(CombatPolicy(NOISELESS, AXES, controller_version=5), yaw=5, busy=True)
        self.assertNotEqual(decision.action, "knife")

    def test_knife_cooldown_prevents_a_second_knife_inside_the_cooldown(self):
        policy = CombatPolicy(NOISELESS, AXES, controller_version=5)
        self.assertEqual(decide_after_acquisition(policy, yaw=40).action, "knife")
        follow = policy.decide(close_sample(3, 10.35, yaw=40), now=10.35, enabled=True)
        self.assertNotEqual(follow.action, "knife")

    def test_provenance_admits_the_new_controller_only_with_its_probe(self):
        self.assertIn((5, 3), GUIDANCE_VERSIONS)
        provenance = AimSettings().provenance("0" * 64, controller_version=5, probe_version=3)
        self.assertEqual(provenance["combat_controller_version"], 5)


class Take6CloseRangeReplayTests(unittest.TestCase):
    """Replay the recorded close-range window with aim noise removed, so only the knife rule differs."""

    @classmethod
    def setUpClass(cls):
        cls.fixture = json.loads(FIXTURE.read_text())

    def _knives(self, controller_version):
        policy = CombatPolicy(NOISELESS, self.fixture["axes"], controller_version=controller_version)
        actions = []
        for row in self.fixture["rows"]:
            source = row["sample"]
            sample = CombatSample(**{**source, "eye": tuple(source["eye"]),
                                     "targets": tuple(ZombieTarget(t["entity"], tuple(t["position"]))
                                                      for t in source["targets"])})
            actions.append(policy.decide(sample, now=row["decision_at"], enabled=row["enabled"]).action)
        return actions

    def test_recording_made_no_knife_decision_in_this_window(self):
        recorded = [row["recorded_decision"]["action"] for row in self.fixture["rows"]]
        self.assertEqual(recorded.count("knife"), 0)
        self.assertGreater(recorded.count("look"), 40)

    def test_the_v4_rule_still_makes_no_knife_decision_here(self):
        self.assertEqual(self._knives(4).count("knife"), 0)

    def test_the_v5_rule_knifes_the_close_zombie_in_the_same_window(self):
        actions = self._knives(5)
        self.assertGreaterEqual(actions.count("knife"), 1)
        self.assertLess(actions.count("look"), 47, "the v5 knife must replace some look decisions")


if __name__ == "__main__":
    unittest.main()
