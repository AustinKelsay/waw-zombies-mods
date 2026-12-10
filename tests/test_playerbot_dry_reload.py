"""Offline contracts for reloading a dry rifle with a zombie in view (#289 controller v9).

Take 2r of e92bfdb (fixture ``take2r_dry_reload_track.json``) died in round 2. The Kar98k ran dry at
219.4 s with a zombie 77-91 units away. The v8 policy tested the aim gate (1.5 degrees) before the
reload branch, so the camera had to slew about 30 degrees to a new target first. The first reload
decision came at 222.55 s, 3.15 s after the dry onset, while the zombie closed from 77 to 63 units.
The surviving take (fix3c) reloaded 0.35 to 1.15 s after each dry onset. Expected values below are
literals or the recorded fixture rows, never recomputed with the policy's own arithmetic.
"""

import json
import sys
import unittest
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from waw_harness.playerbot_combat import (AimSettings, CombatPolicy, CombatSample, GUIDANCE_VERSIONS,
                                          ZombieTarget)

FIXTURE = ROOT / "tests" / "fixtures" / "playerbot_survival" / "take2r_dry_reload_track.json"
NOISELESS = AimSettings(reaction_delay_ms=250, aim_error_sd_deg=0.0, seed=0)
EYE = (0, 0, 64)


def replay(version, rows):
    """Decisions of a controller version over the recorded rows; each row is (sample, decision_at)."""
    policy = CombatPolicy(NOISELESS, FIXTURE_AXES, controller_version=version)
    out = []
    for sample, now in rows:
        out.append((sample, policy.decide(sample, now=now, enabled=True)))
    return out


def recorded_rows():
    fixture = json.loads(FIXTURE.read_text())
    rows = []
    for row in fixture["rows"]:
        s = row["sample"]
        sample = CombatSample(seq=s["seq"], epoch=s["epoch"], generation=s["generation"],
                              engine_ms=s["engine_ms"], started=s["started"], ended=s["ended"],
                              eye=tuple(s["eye"]), yaw=s["yaw"], pitch=s["pitch"], weapon=s["weapon"],
                              clip=s["clip"], stock=s["stock"],
                              targets=tuple(ZombieTarget(t["entity"], tuple(t["position"])) for t in s["targets"]),
                              weapon_busy=s["weapon_busy"], ack_offset=s["ack_offset"])
        rows.append((sample, row["decision_at"]))
    return rows, fixture["axes"]


FIXTURE_AXES = json.loads(FIXTURE.read_text())["axes"]


def first_dry_unbusy_time(rows):
    for sample, now in rows:
        if sample.clip == 0 and sample.stock > 0 and not sample.weapon_busy:
            return sample.engine_ms / 1000
    return None


class RecordedDryWindowTests(unittest.TestCase):
    def test_v8_archive_never_reloads_the_dry_rifle_in_the_recorded_window(self):
        # Noiseless aim keeps the raw error above the 1.5 degree gate for the whole recorded window, so v8 steers
        # and never reloads. The live take reloaded at 222.55 s only because its noisy aim settled there.
        rows, _ = recorded_rows()
        decided = replay(8, rows)
        self.assertEqual([s.engine_ms for s, d in decided if d.action == "reload"], [])
        self.assertIsNotNone(first_dry_unbusy_time(rows))

    def test_v9_reloads_the_dry_rifle_within_the_reaction_window(self):
        rows, _ = recorded_rows()
        decided = replay(9, rows)
        dry_at = first_dry_unbusy_time(rows)
        reloads = [s.engine_ms / 1000 for s, d in decided if d.action == "reload"]
        self.assertTrue(reloads, "v9 must reload the dry rifle inside the recorded window")
        self.assertLessEqual(reloads[0] - dry_at, 0.5)

    def test_v9_never_fires_a_dry_rifle_inside_the_recorded_window(self):
        rows, _ = recorded_rows()
        decided = replay(9, rows)
        self.assertFalse([s.engine_ms for s, d in decided if d.action == "fire" and s.clip == 0])


def synthetic(*, clip=0, stock=30, distance=80, yaw=0.0, busy=False, t=1.0, eye=EYE):
    """One zombie ``distance`` units from the eye at bearing 0 (yaw 0 = aimed along +x)."""
    target = (eye[0] + distance, eye[1], eye[2])
    return CombatSample(seq=int(t * 1000), epoch=1, generation=1, engine_ms=int(t * 1000),
                        started=t - .01, ended=t, eye=eye, yaw=yaw, pitch=0.0, weapon="kar98k",
                        clip=clip, stock=stock, targets=(ZombieTarget(278, target),),
                        weapon_busy=busy, ack_offset=None)


def axes():
    return {"yaw": {"small_step_median": -0.11, "max_count_supported": 512},
            "pitch": {"small_step_median": 0.109765625, "max_count_supported": 256}}


class DryRifleDecisionTests(unittest.TestCase):
    def decide(self, version, sample):
        """Acquire the zombie 0.3 s earlier so the 250 ms reaction delay has passed on the sample under test."""
        policy = CombatPolicy(NOISELESS, axes(), controller_version=version)
        earlier = replace(sample, seq=sample.seq - 300, engine_ms=sample.engine_ms - 300,
                          started=sample.started - .3, ended=sample.ended - .3)
        policy.decide(earlier, now=earlier.ended, enabled=True)
        return policy.decide(sample, now=sample.ended, enabled=True).action

    def test_v9_reloads_a_dry_rifle_while_the_camera_is_still_turning_to_the_zombie(self):
        # Aimed 30 degrees away from the zombie 80 units out: the v8 aim gate would steer, not reload.
        sample = synthetic(yaw=30.0, t=2.0)
        self.assertEqual(self.decide(8, sample), "look")
        self.assertEqual(self.decide(9, sample), "reload")

    def test_v9_waits_while_the_weapon_is_still_busy(self):
        self.assertEqual(self.decide(9, synthetic(yaw=30.0, busy=True, t=2.0)), "look")

    def test_v9_knife_still_wins_for_a_zombie_inside_the_knife_cone(self):
        self.assertEqual(self.decide(9, synthetic(distance=30, yaw=0.0, t=2.0)), "knife")

    def test_v9_does_not_reload_a_loaded_rifle(self):
        self.assertEqual(self.decide(9, synthetic(clip=3, yaw=30.0, t=2.0)), "look")

    def test_v9_does_not_reload_without_reserve_ammo(self):
        self.assertEqual(self.decide(9, synthetic(stock=0, yaw=30.0, t=2.0)), "look")

    def test_v9_is_registered_with_the_rifle_probe_version(self):
        # The live version is v11 (test_playerbot_combat FarAcquisitionSettlesTests); v9 and v10 stay archived.
        from waw_harness.playerbot_combat import AimSettings, CONTROLLER_VERSION
        self.assertEqual(CONTROLLER_VERSION, 11)
        self.assertIn((9, 3), GUIDANCE_VERSIONS)
        self.assertIn((8, 3), GUIDANCE_VERSIONS)
        self.assertEqual(AimSettings().provenance(None, controller_version=9, probe_version=3)["combat_controller_version"], 9)


if __name__ == "__main__":
    unittest.main()
