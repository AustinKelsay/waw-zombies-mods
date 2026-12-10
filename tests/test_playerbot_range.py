"""Offline contracts for engaging at range (#289 take 1 and take 2 diagnosis).

Take 1 (51380ff) held 139 target waits at about 1370 units with 1.6 degrees raw aim error: the
look loop stopped inside its 1.5 degree noisy tolerance while the fire-miss gate still refused
the shot, so the camera never moved again. Expected values are literals or the take-1
fixture's recorded rows, never recomputed with the policy's own arithmetic.
"""

import json
import math
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from waw_harness import playerbot_advance as advance
from waw_harness import playerbot_survival_mode as mode
from waw_harness.playerbot_combat import AimSettings, CombatPolicy, CombatSample, FIRE_MISS_UNITS, ZombieTarget, pose_error
from waw_harness.playerbot_shop import ShopView

FIXTURE = ROOT / "tests" / "fixtures" / "playerbot_survival" / "take1_range_track.json"
NOISELESS = AimSettings(reaction_delay_ms=0, aim_error_sd_deg=0, seed=0)


def sample(target, *, eye=(0, 0, 0), yaw=0.0, pitch=0.0, clip=5, t=1.0, entity=7):
    return CombatSample(seq=int(t * 1000), epoch="1", generation=1, engine_ms=int(t * 1000), started=t, ended=t,
                        eye=eye, yaw=yaw, pitch=pitch, weapon="kar98k", clip=clip, stock=20,
                        targets=(ZombieTarget(entity, target),), weapon_busy=False, ack_offset=0)


def axes():
    return {"yaw": {"small_step_median": -0.11, "max_count_supported": 512},
            "pitch": {"small_step_median": 0.109765625, "max_count_supported": 256}}


def far_target(raw_deg, distance=1370.0):
    """A target at ``distance`` whose yaw offset from the eye is ``raw_deg`` (pitch 0)."""
    return (distance * math.cos(math.radians(raw_deg)), distance * math.sin(math.radians(raw_deg)), 0.0)


class DeadBandTests(unittest.TestCase):
    def decide_twice(self, version, raw_deg):
        policy = CombatPolicy(NOISELESS, axes(), controller_version=version)
        target = far_target(raw_deg)
        policy.decide(sample(target, t=1.0), now=1.0, enabled=True)
        return policy.decide(sample(target, t=1.3), now=1.3, enabled=True)

    def test_v5_waits_in_the_dead_band_between_look_and_fire_gates(self):
        # 1.0 degrees at 1370 units misses by 24 units (> 20): fire refused, look skipped under v5.
        self.assertEqual(self.decide_twice(5, 1.0).action, "wait")

    def test_v6_steers_the_raw_error_when_the_fire_gate_refuses(self):
        decision = self.decide_twice(6, 1.0)
        self.assertEqual(decision.action, "look")
        self.assertNotEqual(decision.look[0], 0)

    def test_v6_fires_once_the_raw_error_is_inside_the_miss_tolerance(self):
        # 0.5 degrees at 1370 units misses by about 12 units: inside the 20-unit tolerance.
        self.assertEqual(self.decide_twice(6, 0.5).action, "fire")

    def test_v6_recorded_take1_track_has_no_dead_band_waits(self):
        fixture = json.loads(FIXTURE.read_text())
        policy = CombatPolicy(AimSettings(), fixture["axes"], controller_version=6)
        dead = 0
        for row in fixture["rows"]:
            s = row["sample"]
            targets = tuple(ZombieTarget(t["entity"], tuple(t["position"])) for t in s["targets"])
            current = CombatSample(seq=s["seq"], epoch=s["epoch"], generation=s["generation"],
                                   engine_ms=s["engine_ms"], started=s["started"], ended=s["ended"],
                                   eye=tuple(s["eye"]), yaw=s["yaw"], pitch=s["pitch"], weapon=s["weapon"],
                                   clip=s["clip"], stock=s["stock"], targets=targets,
                                   weapon_busy=s["weapon_busy"], ack_offset=s["ack_offset"])
            now = row["decision_at"]
            cooling = now < policy.next_action
            decision = policy.decide(current, now=now, enabled=True)
            if decision.action == "wait" and targets and not cooling:
                # The dead band: past the reaction delay of this acquisition, the fire gate refuses the raw aim.
                reaction_over = policy.acquired is not None and (now - policy.acquired) * 1000 >= policy.settings.reaction_delay_ms
                target = next((t for t in targets if t.entity == policy.target), targets[0])
                offset = pose_error(target.position, current.eye, current.yaw, current.pitch)
                if reaction_over and offset is not None:
                    distance = math.dist(target.position, current.eye)
                    if current.clip > 0 and distance * math.radians(math.hypot(*offset)) > FIRE_MISS_UNITS:
                        dead += 1
        self.assertEqual(dead, 0)


class AdvancePolicyTests(unittest.TestCase):
    def test_advances_toward_a_far_target_with_the_camera_on_it(self):
        policy = advance.AdvancePolicy()
        self.assertEqual(policy.decide(10.0, distance=1370, aim_error_deg=3.0, scene=True,
                                       hud_healthy=True, busy=False), "advance")

    def test_never_advances_inside_engagement_range_or_with_the_camera_off_target(self):
        policy = advance.AdvancePolicy()
        self.assertIsNone(policy.decide(10.0, distance=500, aim_error_deg=3.0, scene=True,
                                        hud_healthy=True, busy=False))
        self.assertIsNone(policy.decide(10.0, distance=1370, aim_error_deg=65.0, scene=True,
                                        hud_healthy=True, busy=False))

    def test_needs_scenery_and_fresh_hud_and_no_busy_input(self):
        policy = advance.AdvancePolicy()
        for kwargs in ({"scene": False, "hud_healthy": True, "busy": False},
                       {"scene": True, "hud_healthy": False, "busy": False},
                       {"scene": True, "hud_healthy": True, "busy": True}):
            with self.subTest(**kwargs):
                self.assertIsNone(policy.decide(10.0, distance=1370, aim_error_deg=3.0, **kwargs))

    def test_bounded_pieces_per_round_and_rest_between_pieces(self):
        policy = advance.AdvancePolicy()
        kw = dict(distance=1370, aim_error_deg=3.0, scene=True, hud_healthy=True, busy=False)
        self.assertEqual(policy.decide(10.0, **kw), "advance")
        self.assertIsNone(policy.decide(10.1, **kw), "rest between pieces")
        now = 10.0
        taken = 1
        while True:
            now += advance.ADVANCE_REST_S + advance.ADVANCE_PIECE_S + 0.1
            if policy.decide(now, **kw) is None:
                break
            taken += 1
        self.assertEqual(taken, advance.ADVANCE_MAX_PIECES_PER_ROUND)
        policy.observe_round(2)
        self.assertEqual(policy.decide(now + 5, **kw), "advance", "a new round refreshes the budget")

    def test_a_piece_holds_w_for_its_duration_and_is_released_by_its_deadline(self):
        class Owner:
            def __init__(self):
                self.edges = []
            def key_down(self, key):
                self.edges.append(("down", key)); return True
            def key_up(self, key):
                self.edges.append(("up", key))
        owner = Owner()
        hold = mode.PieceHold()
        self.assertTrue(hold.begin(owner, "w", advance.ADVANCE_PIECE_S, now=0.0, allowed=lambda: True))
        self.assertTrue(hold.service(advance.ADVANCE_PIECE_S, allowed=lambda: True))
        self.assertEqual(owner.edges, [("down", "w"), ("up", "w")])
        self.assertAlmostEqual(advance.ADVANCE_PIECE_S, 0.4)


class AdvanceTickWiringTests(unittest.TestCase):
    class Owner:
        def __init__(self):
            self.edges = []
        def key_down(self, key):
            self.edges.append(("down", key)); return True
        def key_up(self, key):
            self.edges.append(("up", key))

    def test_survival_tick_advances_once_toward_a_far_target_with_the_camera_on_it(self):
        from waw_harness.playerbot_combat import CombatDecision
        pilot = mode.SurvivalPilot(combat=None)
        owner = self.Owner()
        target = far_target(3.0)
        result = mode.survival_tick(pilot, sample=sample(target, t=5.0), decision=CombatDecision("wait"),
                                    now=5.0, inputs=(True, True, ""), owner=owner,
                                    allowed=lambda: True, busy=False)
        self.assertEqual(result["movement"], "advance")
        self.assertTrue(result["movement_dispatched"])
        self.assertEqual(owner.edges, [("down", "w")], "the piece is still held when the tick returns")
        mode.survival_tick(pilot, sample=None, decision=CombatDecision("wait"), now=5.0 + advance.ADVANCE_PIECE_S,
                           inputs=(True, True, ""), owner=owner, allowed=lambda: True, busy=True)
        self.assertEqual(owner.edges, [("down", "w"), ("up", "w")])

    def test_advance_is_not_a_kite_witness_in_the_grader_events(self):
        track = [{"decision_at": 10.0, "movement": "advance", "movement_dispatched": True,
                  "sample": None, "input": [], "movement_input": []}]
        events = mode.evidence_events(track, origin=9.0)
        self.assertEqual([e.kind for e in events if e.kind == "kite"], [])


class SurvivalStationTests(unittest.TestCase):
    def test_survival_never_enters_the_station_terminus(self):
        # The Station panel and HELP belong to #225; take 2 ended on a Station open at about 69 s.
        self.assertFalse(mode.station_terminus_enabled("survival"))
        self.assertTrue(mode.station_terminus_enabled("standard"))


if __name__ == "__main__":
    unittest.main()


class SurvivalRunAndGateTests(unittest.TestCase):
    """Take 1 (#289): 245 s stopped the take in round 2, and no advance gate reason was recorded."""

    def test_survival_has_its_own_long_bound_and_the_aided_diagnostic_keeps_245(self):
        from waw_harness import playerbot_survival_mode as m
        self.assertEqual(m.run_seconds("standard"), 245)
        self.assertGreaterEqual(m.run_seconds("survival"), 20 * 60)
        self.assertLessEqual(m.run_seconds("survival"), 25 * 60)

    def test_survival_finishes_on_round_six_or_game_over_only(self):
        from waw_harness import playerbot_survival_mode as m
        pilot = m.SurvivalPilot(combat=None)
        log = "BZ_EVENT|ROUND_START|round=2;t=1;epoch=e\n"
        pilot.observe_log(log, 1.0)
        self.assertFalse(pilot.finished())
        log += "BZ_EVENT|ROUND_START|round=6;t=2;epoch=e\n"  # the log only grows, as in the live tail
        pilot.observe_log(log, 2.0)
        self.assertTrue(pilot.finished())
        game_over = m.SurvivalPilot(combat=None)
        game_over.observe_log("BZ_EVENT|END_GAME|map=nazi_zombie_prototype\n", 3.0)
        self.assertTrue(game_over.finished())

    def test_station_only_checks_are_not_applicable_to_survival(self):
        from waw_harness import playerbot_survival_mode as m
        self.assertFalse(m.station_checks_applicable("survival"))
        self.assertTrue(m.station_checks_applicable("standard"))

    def test_advance_gate_reason_is_recorded_for_every_refusal(self):
        policy = advance.AdvancePolicy()
        far = dict(distance=1370, aim_error_deg=3.0, scene=True, hud_healthy=True, busy=False)
        policy.decide(10.0, **far)
        self.assertEqual(policy.reason, "advance")
        policy.decide(10.1, **far)
        self.assertEqual(policy.reason, "rest")
        policy.decide(10.2, **{**far, "scene": False})
        self.assertEqual(policy.reason, "no_scene")
        policy.decide(10.2, **{**far, "hud_healthy": False})
        self.assertEqual(policy.reason, "no_hud")
        policy.decide(10.2, **{**far, "busy": True})
        self.assertEqual(policy.reason, "busy")
        policy.decide(10.2, **{**far, "distance": 300})
        self.assertEqual(policy.reason, "near")
        policy.decide(10.2, **{**far, "aim_error_deg": 65.0})
        self.assertEqual(policy.reason, "aim_off")


class ScenarioTimeoutTests(unittest.TestCase):
    """Take 1 (#289 fix3): the static 330 s scenario timeout cut a 25-minute survival bound short."""

    def test_guided_scenario_timeout_covers_the_survival_run(self):
        from waw_harness import playerbot_survival_mode as m
        source = (ROOT / "tests" / "scenarios" / "playerbot_guided_integration.py").read_text()
        timeout = int(re.search(r"timeout_s=(\d+)", source).group(1))
        self.assertGreaterEqual(timeout, m.run_seconds("survival") + 60)
