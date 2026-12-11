"""Offline contract: no second look while the first is still in flight (#289 take 19 diagnosis).

The camera realises a look command about two samples late. Take 19 round 2 (playerbot_guided_integration,
combat-private.json) issued a look on 195 of 353 look ticks while the previous look had not yet landed (<= 0.35 s,
camera < 0.5 degrees landed); take 18 did so on 703 of 1205 and take 5 on 270 of 503. Re-issuing the full error each
sample double-counts the move, so the rifle waits on a limit cycle instead of settling inside its 5-unit gate.

The plant below is a closed loop: a look of ``counts`` moves the camera by ``counts x small_step`` exactly ``lag``
samples later, and the zombie is fixed. Expected values are literals (a target at 3 or 40 degrees, a 2-sample lag),
never recomputed with the policy's own arithmetic.
"""

import math
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from waw_harness.playerbot_combat import AimSettings, CombatPolicy, CombatSample, ZombieTarget

NOISELESS = AimSettings(reaction_delay_ms=0, aim_error_sd_deg=0, seed=0)
YAW_STEP = -0.11
PITCH_STEP = 0.109765625


def axes():
    return {"yaw": {"small_step_median": YAW_STEP, "max_count_supported": 512},
            "pitch": {"small_step_median": PITCH_STEP, "max_count_supported": 256}}


def closed_loop(version, angle_deg, *, distance=150.0, ticks=8, lag=2):
    """Decisions for a fixed zombie at ``angle_deg`` (yaw) and ``distance`` units, camera answering each look ``lag`` samples later."""
    policy = CombatPolicy(NOISELESS, axes(), controller_version=version)
    yaw = pitch = 0.0
    landing = {}
    target = (distance * math.cos(math.radians(angle_deg)), distance * math.sin(math.radians(angle_deg)), 0.0)
    decisions = []
    for k in range(ticks):
        for dy, dp in landing.pop(k, []):
            yaw += dy
            pitch += dp
        now = 1.0 + 0.11 * k
        sample = CombatSample(seq=k + 1, epoch="1", generation=1, engine_ms=int(round(now * 1000)),
                              started=now, ended=now, eye=(0, 0, 0), yaw=yaw, pitch=pitch, weapon="kar98k",
                              clip=5, stock=20, targets=(ZombieTarget(7, target),), weapon_busy=False, ack_offset=0)
        decision = policy.decide(sample, now=now, enabled=True)
        decisions.append(decision)
        if decision.action == "look":
            landing.setdefault(k + lag, []).append((decision.look[0] * YAW_STEP, decision.look[1] * PITCH_STEP))
        if decision.action == "fire":
            break
    return decisions


class LookSettleTests(unittest.TestCase):
    def test_no_second_look_is_commanded_while_the_first_is_in_flight(self):
        # 3 degrees at 150 units: the first look lands two samples later, so the next sample must not look again.
        looks = [k for k, d in enumerate(closed_loop(13, 3.0)) if d.action == "look"]
        self.assertEqual(looks[:1], [0])
        self.assertNotIn(1, looks)

    def test_a_forty_degree_turn_takes_one_look_then_fires_on_the_landed_camera(self):
        actions = [d.action for d in closed_loop(13, 40.0)]
        self.assertEqual(actions, ["look", "wait", "fire"])

    def test_the_landed_camera_is_still_allowed_to_fire(self):
        decisions = closed_loop(13, 3.0)
        self.assertEqual(decisions[-1].action, "fire")
        self.assertEqual(decisions[-1].entity, 7)

    def test_archived_v12_keeps_steering_back_to_back(self):
        # The archived controller issues the second look while the first is in flight: the double count this fixes.
        looks = [k for k, d in enumerate(closed_loop(12, 3.0)) if d.action == "look"]
        self.assertEqual(looks[:2], [0, 1])


if __name__ == "__main__":
    unittest.main()
