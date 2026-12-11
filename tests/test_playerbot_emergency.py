"""Offline contracts for the emergency backpedal without scenery (#289 take 3 round-3 death).

Take 3 recognized the facade on 39 of 3,533 ticks and not once in its final 345 s, so kiting, which needs a
landmark, never ran. In the last 30 s the bot pressed no walk key at all while 3 to 7 zombies closed to 31-52 units:
221 of 280 ticks were ``look``, 9 were knife, 1 was fire, and 86 of the 128 ticks with a zombie inside 64 units read
``weapon_busy``. The emergency piece is a bounded backpedal for exactly that case. It is recorded as
``emergency_retreat`` and never counts as a landmark kite witness.

The replay below uses the recorded final 30 s of take 3 (``take3_round3_reload_and_melee.json``).
"""

import json
import math
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from waw_harness import playerbot_survival as survival
from waw_harness import playerbot_survival_mode as mode
from waw_harness.playerbot_combat import AimSettings, CombatDecision, CombatPolicy, CombatSample, ZombieTarget
from waw_harness.playerbot_advance import ADVANCE_PIECE_S
from waw_harness.playerbot_kite import KITE_MANEUVERS

FIXTURE = ROOT / "tests" / "fixtures" / "playerbot_survival" / "take3_round3_reload_and_melee.json"
AXES = {"yaw": {"small_step_median": -0.11, "max_count_supported": 512},
        "pitch": {"small_step_median": 0.109765625, "max_count_supported": 256}}
NOISELESS = AimSettings(reaction_delay_ms=250, aim_error_sd_deg=0.0, seed=0)
EYE = (0, 0, 64)


class FakeOwner:
    """Records key edges the way the leased input owner does; can refuse a key down."""

    def __init__(self, refuse=()):
        self.edges = []
        self.refuse = set(refuse)
        self.held = set()

    def key_down(self, key):
        if key in self.refuse:
            return False
        self.held.add(key)
        self.edges.append(("down", key))
        return True

    def key_up(self, key):
        self.held.discard(key)
        self.edges.append(("up", key))
        return True


def sample(t, *, clip=0, distance=60, aim_deg=0.0, busy=False, targets=True, weapon="kar98k"):
    zombies = ((ZombieTarget(278, (EYE[0] + distance, EYE[1], EYE[2])),) if targets else ())
    return CombatSample(seq=int(t * 1000), epoch=1, generation=1, engine_ms=int(t * 1000),
                        started=t - .01, ended=t, eye=EYE, yaw=aim_deg, pitch=0.0, weapon=weapon,
                        clip=clip, stock=30, targets=zombies, weapon_busy=busy, ack_offset=None)


def pilot(round_number=3):
    p = mode.SurvivalPilot(CombatPolicy(NOISELESS, AXES, controller_version=10))
    p.observe_round(round_number, 0.0)
    return p


def tick(p, s, decision_action, *, now, owner=None, scene=False, hud=True, busy=False):
    owner = owner or FakeOwner()
    return mode.survival_tick(p, sample=s, decision=CombatDecision(decision_action), now=now,
                              inputs=(scene, hud, ""), owner=owner, allowed=lambda: True, busy=busy), owner


class ConstantsTests(unittest.TestCase):
    def test_range_is_about_ninety_units_and_the_piece_matches_the_advance(self):
        from waw_harness import playerbot_emergency as emergency
        self.assertEqual(emergency.EMERGENCY_RANGE_UNITS, 90.0)
        self.assertEqual(emergency.EMERGENCY_PIECE_S, ADVANCE_PIECE_S)
        self.assertLessEqual(emergency.EMERGENCY_PIECE_S, 0.5)

    def test_the_emergency_is_not_a_kite_maneuver(self):
        self.assertNotIn("emergency_retreat", KITE_MANEUVERS)


class EmergencyPolicyTests(unittest.TestCase):
    def policy(self):
        from waw_harness.playerbot_emergency import EmergencyPolicy
        return EmergencyPolicy()

    def decide(self, p, now, **kwargs):
        args = dict(distance=60.0, cannot_engage=True, hud_healthy=True, busy=False, last_walk_end=None)
        args.update(kwargs)
        return p.decide(now, **args)

    def test_a_close_zombie_that_cannot_be_engaged_earns_a_piece(self):
        p = self.policy()
        p.observe_round(3)
        self.assertTrue(self.decide(p, 10.0))
        self.assertEqual(p.reason, "emergency")

    def test_nothing_happens_beyond_the_range(self):
        p = self.policy()
        p.observe_round(3)
        self.assertFalse(self.decide(p, 10.0, distance=120.0))
        self.assertEqual(p.reason, "far")

    def test_a_zombie_that_can_be_engaged_is_not_backed_away_from(self):
        p = self.policy()
        p.observe_round(3)
        self.assertFalse(self.decide(p, 10.0, cannot_engage=False))
        self.assertEqual(p.reason, "can_engage")

    def test_no_fresh_hud_means_no_movement(self):
        p = self.policy()
        p.observe_round(3)
        self.assertFalse(self.decide(p, 10.0, hud_healthy=False))
        self.assertEqual(p.reason, "no_hud")

    def test_held_input_means_no_movement(self):
        p = self.policy()
        p.observe_round(3)
        self.assertFalse(self.decide(p, 10.0, busy=True))
        self.assertEqual(p.reason, "busy")

    def test_pieces_rest_like_the_advance_and_never_overlap(self):
        from waw_harness import playerbot_emergency as emergency
        p = self.policy()
        p.observe_round(3)
        self.assertTrue(self.decide(p, 10.0))
        self.assertFalse(self.decide(p, 10.0 + emergency.EMERGENCY_PIECE_S + 0.1))
        self.assertEqual(p.reason, "rest")
        self.assertTrue(self.decide(p, 10.0 + emergency.EMERGENCY_PIECE_S + emergency.EMERGENCY_REST_S + 0.01))

    def test_the_round_budget_is_bounded_and_resets_with_the_round(self):
        from waw_harness import playerbot_emergency as emergency
        p = self.policy()
        p.observe_round(3)
        now = 10.0
        for _ in range(emergency.EMERGENCY_MAX_PIECES_PER_ROUND):
            self.assertTrue(self.decide(p, now))
            now += emergency.EMERGENCY_PIECE_S + emergency.EMERGENCY_REST_S + .01
        self.assertFalse(self.decide(p, now))
        self.assertEqual(p.reason, "budget")
        p.observe_round(4)
        self.assertTrue(self.decide(p, now))

    def test_a_walk_that_just_ended_in_the_other_direction_is_waited_out(self):
        p = self.policy()
        p.observe_round(3)
        self.assertFalse(self.decide(p, 10.0, last_walk_end=9.9))
        self.assertEqual(p.reason, "walk_dwell")
        self.assertTrue(self.decide(p, 10.0, last_walk_end=9.5))


class EmergencyPieceTests(unittest.TestCase):
    """The piece is a tick-driven hold of s: it is pressed on one tick and released when due, never slept through."""

    def test_one_piece_holds_s_for_its_duration_and_is_released_at_the_deadline(self):
        from waw_harness import playerbot_emergency as emergency
        from waw_harness import playerbot_survival_mode as survival_mode
        owner = FakeOwner()
        hold = survival_mode.PieceHold()
        self.assertTrue(hold.begin(owner, emergency.EMERGENCY_KEY, emergency.EMERGENCY_PIECE_S, now=3.0,
                                   allowed=lambda: True))
        self.assertEqual(owner.edges, [("down", "s")])
        self.assertFalse(hold.service(3.0 + emergency.EMERGENCY_PIECE_S - .01, allowed=lambda: True))
        self.assertTrue(hold.service(3.0 + emergency.EMERGENCY_PIECE_S, allowed=lambda: True))
        self.assertEqual(owner.edges, [("down", "s"), ("up", "s")])
        self.assertEqual(owner.held, set())

    def test_a_refused_key_down_is_never_followed_by_a_held_key(self):
        from waw_harness import playerbot_survival_mode as survival_mode
        owner = FakeOwner(refuse={"s"})
        self.assertFalse(survival_mode.PieceHold().begin(owner, "s", 0.4, now=3.0, allowed=lambda: True))
        self.assertEqual(owner.held, set())


class SurvivalTickEmergencyTests(unittest.TestCase):
    def test_no_scenery_and_a_dry_rifle_with_a_zombie_at_sixty_units_backs_up(self):
        p = pilot()
        s = sample(10.0, clip=0, distance=60)
        result, owner = tick(p, s, "reload", now=10.0)
        self.assertEqual(result["movement"], "emergency_retreat")
        self.assertTrue(result["movement_dispatched"])
        self.assertEqual(owner.edges, [("down", "s")], "the piece is released by a later tick")

    def test_the_kite_policy_is_not_consulted_for_an_emergency_piece(self):
        p = pilot()
        tick(p, sample(10.0, clip=0, distance=60), "reload", now=10.0)
        self.assertEqual(p.kite.count, 0)

    def test_a_loaded_rifle_on_an_aimed_zombie_fires_and_does_not_retreat(self):
        p = pilot()
        result, owner = tick(p, sample(10.0, clip=3, distance=60, aim_deg=0.0), "fire", now=10.0)
        self.assertIsNone(result["movement"])
        self.assertEqual(owner.edges, [])

    def test_a_zombie_beyond_the_emergency_range_while_reloading_earns_an_engine_retreat_without_scenery(self):
        # #289 take 19: the engine-guided trigger replaces the scenery gate. The emergency range (90) is unchanged.
        p = pilot()
        result, owner = tick(p, sample(10.0, clip=0, distance=120), "reload", now=10.0)
        self.assertEqual(result["movement"], "retreat")
        self.assertEqual(result["kite_source"], "engine_guided")
        self.assertEqual(owner.edges, [("down", "s")])

    def test_a_zombie_beyond_the_engine_range_gets_no_movement_without_scenery(self):
        p = pilot()
        result, owner = tick(p, sample(10.0, clip=0, distance=320), "reload", now=10.0)
        self.assertIsNone(result["movement"])
        self.assertEqual(owner.edges, [])

    def test_a_close_zombie_with_scenery_also_gets_the_emergency_not_a_kite_strafe(self):
        p = pilot()
        result, _ = tick(p, sample(10.0, clip=0, distance=60), "reload", now=10.0, scene=True)
        self.assertEqual(result["movement"], "emergency_retreat")

    def test_the_last_walk_is_recorded_so_the_next_reversal_waits_its_dwell(self):
        p = pilot()
        tick(p, sample(10.0, clip=0, distance=60), "reload", now=10.0)
        self.assertIsNotNone(p.last_walk_end)
        self.assertGreaterEqual(p.last_walk_end, 10.0 + 0.39)


class EvidenceTests(unittest.TestCase):
    def test_an_emergency_is_its_own_event_and_never_a_kite_witness(self):
        track = [{"decision_at": 100.5, "decision": {"action": "reload"}, "movement": "emergency_retreat",
                  "movement_dispatched": True, "sample": None,
                  "input": [], "movement_input": [(100.5, "key_down", "s"), (100.9, "key_up", "s")]}]
        events = mode.evidence_events(track, origin=100.0)
        self.assertEqual([e.kind for e in events if e.kind != "input"], ["emergency_retreat"])
        self.assertEqual(survival.kite_witnesses(events), [])

    def test_an_emergency_does_not_change_the_kite_verdict(self):
        track = [{"decision_at": 100.5, "decision": {"action": "reload"}, "movement": "emergency_retreat",
                  "movement_dispatched": True, "sample": None, "input": [],
                  "movement_input": [(100.5, "key_down", "s"), (100.9, "key_up", "s")]}]
        verdict = survival.kite_separation_verdict(mode.evidence_events(track, origin=100.0))
        self.assertEqual(verdict.outcome, "insufficient_rounds")
        self.assertEqual(verdict.rounds, ())


class RecordedFinalThirtySecondsReplayTests(unittest.TestCase):
    """Replays the recorded final 30 s of take 3 through the v10 policy and the survival tick, with no scenery."""

    @classmethod
    def setUpClass(cls):
        from waw_harness import playerbot_emergency as emergency
        cls.emergency = emergency
        cls.fixture = json.loads(FIXTURE.read_text())
        cls.rows = [r for r in cls.fixture["rows"] if r["window"] == "final30"]

    def replay(self):
        combat = CombatPolicy(NOISELESS, self.fixture["axes"], controller_version=10)
        p = mode.SurvivalPilot(combat)
        p.observe_round(3, self.rows[0]["decision_at"])
        out = []
        owner = FakeOwner()
        for row in self.rows:
            s = row["sample"]
            sample_ = CombatSample(seq=s["seq"], epoch=s["epoch"], generation=s["generation"],
                                   engine_ms=s["engine_ms"], started=s["started"], ended=s["ended"],
                                   eye=tuple(s["eye"]), yaw=s["yaw"], pitch=s["pitch"], weapon=s["weapon"],
                                   clip=s["clip"], stock=s["stock"],
                                   targets=tuple(ZombieTarget(t["entity"], tuple(t["position"])) for t in s["targets"]),
                                   weapon_busy=s["weapon_busy"], ack_offset=s["ack_offset"])
            now = row["decision_at"]
            decision = combat.decide(sample_, now=now, enabled=True)
            result = mode.survival_tick(p, sample=sample_, decision=decision, now=now,
                                        inputs=(False, True, ""), owner=owner, allowed=lambda: True,
                                        busy=bool(owner.held))
            out.append((sample_, decision, result, owner, now))
        return p, out

    def test_the_recorded_final_window_has_close_zombies_and_no_scenery(self):
        close = [r for r in self.rows
                 if r["sample"]["targets"] and min(math.dist(t["position"], r["sample"]["eye"])
                                                   for t in r["sample"]["targets"]) <= self.emergency.EMERGENCY_RANGE_UNITS]
        self.assertGreater(len(close), 100)

    def test_the_replay_backs_away_inside_the_close_window_within_the_round_budget(self):
        _, out = self.replay()
        pieces = [r for _, _, r, _, _ in out if r["movement"] == "emergency_retreat"]
        self.assertGreaterEqual(len(pieces), 6)
        self.assertLessEqual(len(pieces), self.emergency.EMERGENCY_MAX_PIECES_PER_ROUND)

    def test_no_piece_is_taken_on_a_tick_where_the_bot_can_fire_or_knife(self):
        _, out = self.replay()
        for _, decision, result, _, _ in out:
            if result["movement"] == "emergency_retreat":
                self.assertNotIn(decision.action, {"fire", "knife"})

    def test_every_piece_is_pressed_once_and_released_by_a_later_tick(self):
        # Every dispatched piece counts: emergency backpedals and engine-guided pieces alike (#289 take 19).
        _, out = self.replay()
        owner = out[0][3]
        presses = [now for _, _, result, _, now in out if result["movement_dispatched"]]
        downs = [edge for edge in owner.edges if edge[0] == "down"]
        ups = [edge for edge in owner.edges if edge[0] == "up"]
        self.assertEqual(len(downs), len(presses), "a piece is pressed only on its own tick")
        self.assertGreaterEqual(len(ups), len(downs) - 1, "only the last piece may still be held at the replay's end")
        self.assertLessEqual(len(downs) - len(ups), 1)

    def test_every_strafe_in_the_replay_is_an_engine_guided_piece_and_no_other_key_is_pressed(self):
        # Without scenery the landmark kite is silent, so a strafe can only come from the engine's planned piece.
        _, out = self.replay()
        keys = {key for _, _, _, owner, _ in out for _, key in owner.edges}
        self.assertLessEqual(keys, {"s", "a", "d"})
        for _, _, result, _, _ in out:
            if result["movement"] in ("strafe_left", "strafe_right"):
                self.assertEqual(result["kite_source"], "engine_guided")


if __name__ == "__main__":
    unittest.main()
