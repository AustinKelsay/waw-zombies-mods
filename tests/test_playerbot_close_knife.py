"""Offline contracts for the natural close knife (#319 take 4 design, controller v7).

The v7 policy retargets to the nearest zombie in the hold radius when the tracked one is outside it, or to a closer
frontal zombie inside knife range. In rounds 1-2 a lone, closing zombie in the hold radius is held (no fire) until it
reaches knife range, then knifed. Crowding, later rounds, no round evidence, a receding zombie or a hold over 3 s all
fall back to fire.

Take 4's entity 279 approach (fixture ``take4_entity279_approach.json``) is replayed as recorded. Its continuation to
the knife range is CONSTRUCTED (labelled below): the recording ends when the zombie left the samples at 89 units.
"""

import json
import math
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from waw_harness.playerbot_combat import (AimSettings, CombatPolicy, CombatSample, KNIFE_HOLD_MAX_S,
                                          KNIFE_HOLD_RADIUS_UNITS, ZombieTarget, pose_error)

FIXTURE = ROOT / "tests" / "fixtures" / "playerbot_combat" / "take4_entity279_approach.json"
NOISELESS = AimSettings(reaction_delay_ms=250, aim_error_sd_deg=0.0, seed=0)
AXES = {"yaw": {"small_step_median": -0.11, "max_count_supported": 512},
        "pitch": {"small_step_median": 0.109765625, "max_count_supported": 256}}
EYE = (0, 0, 64)


def policy(version=7, round_number=1):
    p = CombatPolicy(NOISELESS, AXES, controller_version=version)
    p.round_number = round_number
    return p


def bearing(target, eye=EYE):
    """Yaw that looks straight at ``target`` (pitch level with the eye)."""
    return math.degrees(math.atan2(target[1] - eye[1], target[0] - eye[0]))


def at(seq, t, targets, *, yaw=0.0, pitch=0.0, busy=False, clip=5, eye=EYE):
    return CombatSample(seq=seq, epoch=1, generation=1, engine_ms=int(round(t * 1000)),
                        started=t - .01, ended=t, eye=eye, yaw=yaw, pitch=pitch, weapon="kar98k",
                        clip=clip, stock=50, targets=tuple(ZombieTarget(e, tuple(p)) for e, p in targets),
                        weapon_busy=busy, ack_offset=seq)


def toward(point, distance, eye=EYE):
    """The point ``distance`` units from ``eye`` on the same bearing as ``point``."""
    dx, dy, dz = (p - e for p, e in zip(point, eye))
    length = math.dist(point, eye)
    return (round(eye[0] + dx * distance / length), round(eye[1] + dy * distance / length), point[2])


def run(p, samples):
    """Decide each sample at its own time; returns (action, entity, last_hold, tracked) per decision."""
    out = []
    for sample in samples:
        decision = p.decide(sample, now=sample.ended, enabled=True)
        out.append((decision.action, decision.entity, p.last_hold, p.target))
    return out


def aimed_approach(distance_from, distance_to, *, start, step_s=.1, speed=2.5, entity=279, busy=False, extra=()):
    """A lone zombie walking straight at the player, aimed at (view yaw on its bearing). CONSTRUCTED geometry."""
    samples, d, t, seq = [], distance_from, start, 1
    while d >= distance_to - 1e-6:
        position = toward((EYE[0] + 1000, EYE[1], EYE[2]), d)
        samples.append(at(seq, t, [(entity, position), *extra], yaw=bearing(position), busy=busy))
        d, t, seq = d - speed, t + step_s, seq + 1  # speed: units per sample
    return samples


class TakeFourRecording(unittest.TestCase):
    """RECORDED: entity 279 walked from 127 to 89 units in take 4 (round 1). The bot was not aimed (offsets 4-7 degrees,
    the look envelope capped each packet) and its weapon stayed busy, so no fire was ever taken at it."""

    def samples(self):
        data = json.loads(FIXTURE.read_text())["samples"]
        return [CombatSample(seq=s["seq"], epoch=s["epoch"], generation=s["generation"], engine_ms=s["engine_ms"],
                             started=s["started"], ended=s["ended"], eye=tuple(s["eye"]), yaw=s["yaw"],
                             pitch=s["pitch"], weapon=s["weapon"], clip=s["clip"], stock=s["stock"],
                             targets=tuple(ZombieTarget(t["entity"], tuple(t["position"])) for t in s["targets"]),
                             weapon_busy=s["weapon_busy"], ack_offset=s["ack_offset"]) for s in data]

    def test_the_recorded_approach_never_fires_at_279_under_either_version(self):
        for version in (6, 7):
            decisions = run(policy(version, 1), self.samples())
            self.assertNotIn("fire", [action for action, *_ in decisions], version)

    def test_v7_tracks_279_from_the_start_and_the_recording_ends_with_it_at_89_units(self):
        decisions = run(policy(7, 1), self.samples())
        tracked_279 = [entry for entry in decisions if entry[3] == 279]
        self.assertGreater(len(tracked_279), 20)

    def test_constructed_continuation_knifes_279_once_it_reaches_knife_range(self):
        """CONSTRUCTED: the recorded zombie keeps walking at 2.5 units per 0.1 s with the weapon free, aim held on its
        bearing. The knife must come at or inside 64 units, and the zombie must never be fired at on the way in."""
        recorded = self.samples()
        index = max(i for i, s in enumerate(recorded) if any(t.entity == 279 for t in s.targets))
        last = recorded[index]
        track = recorded[:index + 1]
        position = next(t.position for t in last.targets if t.entity == 279)
        distance, t, seq = math.dist(position, last.eye), last.ended, last.seq
        while distance > 40:
            t, seq, distance = t + .1, seq + 1, distance - 2.5
            new = toward(position, distance, last.eye)
            track.append(CombatSample(seq=seq, epoch=1, generation=1, engine_ms=int(round(t * 1000)),
                                      started=t - .01, ended=t, eye=last.eye, yaw=bearing(new, last.eye),
                                      pitch=0.0, weapon="kar98k", clip=5, stock=50,
                                      targets=(ZombieTarget(279, new),), weapon_busy=False, ack_offset=seq))
        decisions = run(policy(7, 1), track)
        knifed = [i for i, (action, *_ ) in enumerate(decisions) if action == "knife"]
        self.assertTrue(knifed)
        self.assertNotIn("fire", [action for action, *_ in decisions[index:knifed[0]]])
        first = track[knifed[0]]
        self.assertLessEqual(math.dist(next(tt.position for tt in first.targets if tt.entity == 279), first.eye), 64)


class AimedHoldRules(unittest.TestCase):
    def test_v6_fires_at_an_aimed_zombie_inside_the_hold_radius(self):
        samples = aimed_approach(118, 100, start=1.0)
        self.assertIn("fire", [a for a, *_ in run(policy(6, 1), samples)])

    def test_v7_holds_fire_on_a_lone_closing_zombie_in_rounds_1_and_2(self):
        for round_number in (1, 2):
            with self.subTest(round=round_number):
                samples = aimed_approach(118, 100, start=1.0)
                decisions = run(policy(7, round_number), samples)
                self.assertNotIn("fire", [a for a, *_ in decisions])
                self.assertTrue(any(hold for _, _, hold, _ in decisions))

    def test_v7_knifes_the_held_zombie_when_it_reaches_knife_range(self):
        samples = aimed_approach(118, 55, start=1.0)
        actions = [a for a, *_ in run(policy(7, 1), samples)]
        self.assertIn("knife", actions)
        self.assertNotIn("fire", actions[:actions.index("knife")])

    def test_crowding_disables_the_hold(self):
        # A second zombie 115 units out, inside the hold radius: two zombies there is a crowd, so the hold never starts.
        near_second = toward((EYE[0] + 1000, EYE[1], EYE[2]), 115)
        samples = aimed_approach(118, 100, start=1.0, extra=((280, near_second),))
        self.assertIn("fire", [a for a, *_ in run(policy(7, 1), samples)])
        self.assertFalse([1 for _, _, hold, _ in run(policy(7, 1), samples) if hold])

    def test_round_three_and_later_fire_as_before(self):
        for round_number in (3, 4, None):
            with self.subTest(round=round_number):
                samples = aimed_approach(118, 100, start=1.0)
                self.assertIn("fire", [a for a, *_ in run(policy(7, round_number), samples)])

    def test_a_receding_zombie_is_not_held(self):
        # Moving away: distance grows sample by sample, timestamps still increase.
        samples = [at(i + 1, 1.0 + i * .1, [(279, toward((EYE[0] + 1000, EYE[1], EYE[2]), 100 + 2.5 * i))],
                      yaw=0.0) for i in range(12)]
        self.assertIn("fire", [a for a, *_ in run(policy(7, 1), samples)])

    def test_the_hold_is_bounded_per_target(self):
        # Closing by 1.5 units per 0.25 s (6 units/s): the hold is still on at 2.9 s, and must end by 3.0 s.
        samples = []
        for i in range(0, 16):
            t = 1.0 + i * .25
            position = toward((EYE[0] + 1000, EYE[1], EYE[2]), 110 - 1.5 * i)
            samples.append(at(i + 1, t, [(279, position)], yaw=bearing(position)))
        decisions = run(policy(7, 1), samples)
        holds = [i for i, (_, _, hold, _) in enumerate(decisions) if hold]
        self.assertTrue(holds)
        self.assertLess(samples[holds[-1]].ended - samples[holds[0]].ended, KNIFE_HOLD_MAX_S + .01)
        first_fire = next(i for i, (a, *_ ) in enumerate(decisions) if a == "fire")
        self.assertGreater(samples[first_fire].ended - samples[holds[0]].ended, KNIFE_HOLD_MAX_S - .3)


class RoundEvidencePlumbing(unittest.TestCase):
    """The guided tick reads ROUND_START lines from the log tail. A non-numeric round is ignored."""

    class FakeTail:
        def __init__(self, events):
            self.events = events  # (offset, event_type, event with .fields)

        def poll(self):
            pass

        def events_since(self, cursor, family=None, event_type=None):
            return [event for offset, kind, event in self.events if offset >= cursor and kind == event_type]

        def cursor(self):
            return 1000

    def test_round_start_sets_the_round_and_a_bad_round_is_ignored(self):
        from types import SimpleNamespace
        from waw_harness.playerbot_combat import GuidedGameCombat
        tail = self.FakeTail([(10, "ROUND_START", SimpleNamespace(fields={"round": "2", "t": "118100"})),
                              (20, "ROUND_START", SimpleNamespace(fields={"round": "x"}))])
        ctx = SimpleNamespace(tail=tail, input=SimpleNamespace(motion=object(), log=[]))
        combat = GuidedGameCombat(ctx, policy(7, None))
        combat._observe_rounds()
        self.assertEqual(combat.policy.round_number, 2)
        self.assertEqual(combat.round_cursor, 1000)


class NearestThreatRetarget(unittest.TestCase):
    def test_a_frontal_zombie_in_knife_range_takes_over_from_a_far_tracked_one(self):
        p = policy(7, 1)
        far = toward((EYE[0] + 1000, EYE[1], EYE[2]), 300)
        close = toward((EYE[0] + 1000, EYE[1], EYE[2]), 50, EYE)  # on the bearing: inside the cone
        close = (close[0], close[1] + 17, close[2])  # about 19 degrees off, lateral ~17 units
        p.decide(at(1, 10.0, [(278, far)], yaw=0), now=10.0, enabled=True)
        p.decide(at(2, 10.3, [(278, far), (279, close)], yaw=0), now=10.3, enabled=True)
        self.assertEqual(p.target, 279)
        decision = p.decide(at(3, 10.6, [(278, far), (279, close)], yaw=0), now=10.6, enabled=True)
        self.assertEqual((decision.action, decision.entity), ("knife", 279))

    def test_v6_keeps_the_far_tracked_zombie(self):
        p = policy(6, 1)
        far = toward((EYE[0] + 1000, EYE[1], EYE[2]), 300)
        close = (30, 20, EYE[2])
        p.decide(at(1, 10.0, [(278, far)], yaw=0), now=10.0, enabled=True)
        p.decide(at(2, 10.3, [(278, far), (279, close)], yaw=0), now=10.3, enabled=True)
        self.assertEqual(p.target, 278)

    def test_a_zombie_inside_the_hold_radius_takes_over_from_one_outside_it(self):
        p = policy(7, 1)
        far = toward((EYE[0] + 1000, EYE[1], EYE[2]), 200)
        near = toward((EYE[0] + 1000, EYE[1], EYE[2]), 110)
        p.decide(at(1, 10.0, [(278, far)], yaw=0), now=10.0, enabled=True)
        p.decide(at(2, 10.3, [(278, far), (279, near)], yaw=0), now=10.3, enabled=True)
        self.assertEqual(p.target, 279)
        self.assertLessEqual(KNIFE_HOLD_RADIUS_UNITS, 120)


if __name__ == "__main__":
    unittest.main()
