"""Engine-guided kiting for survival (#289 take 19): the planner, its gates, the envelope and the replay.

Everything here runs offline on recorded samples and fakes. No game, input device or lease is touched.
"""

import json
import math
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from waw_harness import playerbot_kite_engine as engine
from waw_harness.playerbot_combat import CombatDecision
from waw_harness.playerbot_kite import KITE_INTERVAL_S, KITE_MANEUVERS
from waw_harness.playerbot_motion import CHANGE_CAP_DEG_S, MAX_TURN_DEG_PER_S, REVERSAL_DWELL_S, TURN_CAP_DEG_S

FIXTURES = ROOT / "tests" / "fixtures"
STOCK = FIXTURES / "stock_map_entities.json"

# A 190 units/s walk (playerbot_navigate.SPEED_UNITS_S) over the 650 ms backpedal piece: an independent literal.
RETREAT_GAIN_UNITS = 123.5


def wall(name, a, b):
    return engine.Wall(name, a, b)


class PlannerDirectionTests(unittest.TestCase):
    def test_a_zombie_straight_ahead_is_answered_by_a_backpedal_that_gains_the_full_piece(self):
        plan, refusals = engine.plan_piece((0, 0, 64), 0.0, [(400, 0, 64)], (), trigger="swarm")
        self.assertEqual((plan.key, plan.maneuver), ("s", "retreat"))
        self.assertAlmostEqual(plan.gain_units, RETREAT_GAIN_UNITS, places=3)
        self.assertAlmostEqual(plan.heading_deg, 180.0, places=6)
        self.assertAlmostEqual(plan.relative_heading_deg, 180.0, places=6)

    def test_a_zombie_behind_the_bot_is_answered_by_a_sidestep_never_a_backpedal_into_it(self):
        plan, refusals = engine.plan_piece((0, 0, 64), 0.0, [(-400, 0, 64)], (), trigger="swarm")
        self.assertIn(plan.key, ("a", "d"))
        self.assertGreater(plan.gain_units, 0.0)
        # Behind the view the backpedal either closes on the zombie (no_gain) or leaves the front cone (off_front).
        self.assertIn(refusals["s"], ("no_gain", "off_front"))

    def test_the_backpedal_follows_the_view_not_the_world_axes(self):
        # Facing -y (yaw -90) with the zombies south of the bot: the backpedal walks north, 180 deg from the view.
        plan, _ = engine.plan_piece((0, 0, 64), -90.0, [(0, -300, 64), (0, -350, 64)], (), trigger="swarm")
        self.assertEqual(plan.key, "s")
        self.assertAlmostEqual(plan.heading_deg, 90.0, places=6)
        self.assertAlmostEqual(plan.relative_heading_deg, 180.0, places=6)
        self.assertAlmostEqual(plan.gain_units, RETREAT_GAIN_UNITS, places=3)

    def test_the_wall_table_is_the_nacht_window_boards_from_the_stock_fixture(self):
        walls = engine.nacht_walls()
        entities = json.loads(STOCK.read_text())["nazi_zombie_prototype"]
        boards = [e for e in entities if "barricade_footprint" in e]
        self.assertEqual(len(walls), len(boards))
        self.assertEqual(sorted(w.name for w in walls), sorted(b["targetname"] for b in boards))
        # pf86_auto1 sits at (-218, -191) facing +x (exterior goal at x = -266): its wall runs along y, 36 units each way.
        pf86 = next(w for w in walls if w.name == "pf86_auto1")
        self.assertAlmostEqual(pf86.a[0], -218.0)
        self.assertAlmostEqual(pf86.b[0], -218.0)
        self.assertAlmostEqual(sorted([pf86.a[1], pf86.b[1]])[0], -227.0)
        self.assertAlmostEqual(sorted([pf86.a[1], pf86.b[1]])[1], -155.0)


class WallAndCornerTests(unittest.TestCase):
    def test_a_board_directly_behind_refuses_the_backpedal_and_the_bot_sidesteps(self):
        behind = (wall("board", (-80, -200), (-80, 200)),)
        plan, refusals = engine.plan_piece((0, 0, 64), 0.0, [(400, 0, 64)], behind, trigger="swarm")
        self.assertEqual(refusals["s"], "wall:board")
        self.assertIn(plan.key, ("a", "d"))

    def test_a_body_already_touching_a_board_may_step_away_from_it(self):
        touching = (wall("board", (-10, -200), (-10, 200)),)
        # Eight units off the board on its +x side, a piece that steps further away (+x) never gets nearer: allowed.
        self.assertIsNone(engine.blocking_wall((-8.0, 0.0), (115.5, 0.0), touching))
        # Twenty units off the board on its -x side, a piece that crosses it is refused.
        self.assertEqual(engine.blocking_wall((-30.0, 0.0), (-5.0, 0.0), touching), "board")

    def test_boards_on_every_side_leave_no_piece_and_report_the_bot_cornered(self):
        walls = (wall("behind", (-60, -200), (-60, 200)),
                 wall("left", (-200, 60), (200, 60)),
                 wall("right", (-200, -60), (200, -60)))
        plan, refusals = engine.plan_piece((0, 0, 64), 0.0, [(400, 0, 64)], walls, trigger="swarm")
        self.assertIsNone(plan)
        self.assertEqual(refusals, {"s": "wall:behind", "a": "wall:left", "d": "wall:right"})


class TriggerTests(unittest.TestCase):
    def test_two_zombies_inside_the_swarm_range_trigger_a_kite_even_while_firing(self):
        self.assertEqual(engine.trigger_for([400.0, 480.0], cannot_engage=False), "swarm")

    def test_one_zombie_far_away_while_the_bot_can_fire_does_not_trigger(self):
        self.assertIsNone(engine.trigger_for([250.0], cannot_engage=False))

    def test_one_zombie_close_while_the_bot_cannot_fire_triggers_inside_its_range(self):
        self.assertEqual(engine.trigger_for([250.0], cannot_engage=True), "cannot_engage_close")
        self.assertIsNone(engine.trigger_for([350.0], cannot_engage=True))

    def test_two_zombies_outside_the_swarm_range_do_not_trigger(self):
        self.assertIsNone(engine.trigger_for([520.0, 900.0], cannot_engage=False))


class EnginePolicyGateTests(unittest.TestCase):
    """One bounded piece per decision, a rest between pieces, a per-round cap, and a stop when cornered."""

    SWARM = [(400.0, 0.0, 64.0), (420.0, 10.0, 64.0)]

    def policy(self, walls=()):
        p = engine.EngineKitePolicy(walls)
        p.observe_round(2)
        return p

    def decide(self, p, now, *, zombies=None, cannot_engage=False, hud_healthy=True, busy=False, last_walk=None):
        return p.decide(now, eye=(0, 0, 64), yaw=0.0, zombies=self.SWARM if zombies is None else zombies,
                        cannot_engage=cannot_engage, hud_healthy=hud_healthy, busy=busy, last_walk=last_walk)

    def test_a_swarm_earns_one_piece_and_its_plan_is_the_backpedal(self):
        p = self.policy()
        plan = self.decide(p, 10.0)
        self.assertEqual(p.reason, "kite")
        self.assertEqual((plan.key, plan.trigger), ("s", "swarm"))

    def test_a_same_key_piece_follows_the_previous_one_as_soon_as_it_is_up(self):
        # The backpedal after a backpedal is no reversal: nothing overlaps, so there is no rest (take 20: 66 strafes
        # in a row were each held back for 1.2 s).
        p = self.policy()
        self.assertIsNotNone(self.decide(p, 10.0, last_walk=None))
        self.assertIsNone(self.decide(p, 10.0 + 0.5, last_walk=("s", 10.0 + 0.65))); self.assertEqual(p.reason, "walk_dwell")
        self.assertIsNotNone(self.decide(p, 10.0 + 0.65, last_walk=("s", 10.0 + 0.65)))
        self.assertEqual(p.reason, "kite")

    def test_a_key_change_waits_the_reversal_dwell_after_the_previous_piece_ends(self):
        p = self.policy()
        end = 10.0 + 0.8
        self.assertIsNone(self.decide(p, end + REVERSAL_DWELL_S - .01, last_walk=("a", end)))
        self.assertEqual(p.reason, "walk_dwell")
        self.assertIsNotNone(self.decide(p, end + REVERSAL_DWELL_S + .01, last_walk=("a", end)))
        self.assertEqual(p.reason, "kite")

    def test_a_held_piece_or_an_unhealthy_hud_or_no_trigger_is_refused_by_name(self):
        p = self.policy()
        self.assertIsNone(self.decide(p, 10.0, busy=True)); self.assertEqual(p.reason, "busy")
        self.assertIsNone(self.decide(p, 10.0, hud_healthy=False)); self.assertEqual(p.reason, "no_hud")
        self.assertIsNone(self.decide(p, 10.0, zombies=[(400.0, 0.0, 64.0)])); self.assertEqual(p.reason, "no_trigger")

    def test_a_walk_piece_still_down_blocks_any_new_piece_even_for_the_same_key(self):
        p = self.policy()
        self.assertIsNone(self.decide(p, 10.0, last_walk=("s", 10.0 + .3)))
        self.assertEqual(p.reason, "walk_dwell")

    def test_a_backpedal_is_refused_while_the_nearest_zombie_is_off_the_front_cone(self):
        # 70 degrees off the view centre (yaw 0): a backpedal would take it out of the aim. Strafes are unaffected.
        off = [(400.0 * math.cos(math.radians(70)), 400.0 * math.sin(math.radians(70)), 64.0)]
        plan, refusals = engine.plan_piece((0, 0, 64), 0.0, off, (), trigger="swarm")
        self.assertEqual(refusals["s"], "off_front")
        self.assertIsNotNone(plan)
        self.assertNotEqual(plan.key, "s")
        front = [(400.0 * math.cos(math.radians(50)), 400.0 * math.sin(math.radians(50)), 64.0)]
        plan, refusals = engine.plan_piece((0, 0, 64), 0.0, front, (), trigger="swarm")
        self.assertNotIn("s", refusals)
        self.assertEqual(plan.key, "s")

    def test_the_shared_dwell_rule_lets_only_a_same_key_piece_skip_the_dwell(self):
        from waw_harness.playerbot_motion import dwell_clear
        self.assertTrue(dwell_clear("s", 1.0, None))
        self.assertTrue(dwell_clear("s", 1.0, ("s", 1.0)))
        self.assertFalse(dwell_clear("s", 0.9, ("s", 1.0)))
        self.assertFalse(dwell_clear("a", 1.0 + REVERSAL_DWELL_S - .01, ("s", 1.0)))
        self.assertTrue(dwell_clear("a", 1.0 + REVERSAL_DWELL_S + 1e-9, ("s", 1.0)))

    def test_the_piece_budget_is_per_round_and_resets_with_the_round(self):
        p = self.policy()
        now = 10.0
        for _ in range(engine.MAX_PIECES_PER_ROUND):
            self.assertIsNotNone(self.decide(p, now))
            now += KITE_INTERVAL_S + .01
        self.assertIsNone(self.decide(p, now))
        self.assertEqual(p.reason, "budget")
        p.observe_round(3)
        self.assertIsNotNone(self.decide(p, now))

    def test_a_cornered_bot_is_stopped_and_spends_no_piece(self):
        walls = (wall("behind", (-60, -200), (-60, 200)),
                 wall("left", (-200, 60), (200, 60)),
                 wall("right", (-200, -60), (200, -60)))
        p = self.policy(walls)
        self.assertIsNone(self.decide(p, 10.0))
        self.assertEqual(p.reason, "cornered")
        self.assertEqual(p.pieces, 0)
        self.assertEqual(p.refusals["s"], "wall:behind")


AXES = {"yaw": {"small_step_median": -0.11, "max_count_supported": 512},
        "pitch": {"small_step_median": 0.109765625, "max_count_supported": 256}}


class FakeOwner:
    """Records key edges as the leased input owner would. It has no camera method: a look call would raise."""

    def __init__(self):
        self.edges = []
        self.held = set()

    def key_down(self, key):
        self.held.add(key)
        self.edges.append(("down", key))
        return True

    def key_up(self, key):
        self.held.discard(key)
        self.edges.append(("up", key))
        return True


def sample_at(zombies, *, eye=(0, 0, 64), yaw=0.0, clip=3, weapon_busy=False, t=10.0):
    from waw_harness.playerbot_combat import CombatSample, ZombieTarget
    targets = tuple(ZombieTarget(278 + i, tuple(z)) for i, z in enumerate(zombies))
    return CombatSample(seq=int(t * 1000), epoch=1, generation=1, engine_ms=int(t * 1000), started=t - .01, ended=t,
                        eye=tuple(eye), yaw=yaw, pitch=0.0, weapon="kar98k", clip=clip, stock=30, targets=targets,
                        weapon_busy=weapon_busy, ack_offset=None)


def survival_pilot(walls=None, round_number=2):
    from waw_harness import playerbot_survival_mode as mode
    from waw_harness.playerbot_combat import AimSettings, CombatPolicy
    p = mode.SurvivalPilot(CombatPolicy(AimSettings(reaction_delay_ms=250, aim_error_sd_deg=0.0, seed=0), AXES))
    if walls is not None:
        p.engine = engine.EngineKitePolicy(walls)
    p.observe_round(round_number, 0.0)
    return p


def run_tick(p, s, action, *, now, scene=False, owner=None):
    from waw_harness import playerbot_survival_mode as mode
    from waw_harness.playerbot_combat import CombatDecision
    owner = owner or FakeOwner()
    result = mode.survival_tick(p, sample=s, decision=CombatDecision(action), now=now,
                                inputs=(scene, True, ""), owner=owner, allowed=lambda: True, busy=False)
    return result, owner


class SurvivalEngineTickTests(unittest.TestCase):
    def test_a_swarm_with_no_scenery_moves_the_body_with_an_engine_guided_backpedal(self):
        p = survival_pilot()
        result, owner = run_tick(p, sample_at([(400, 0, 64), (420, 10, 64)]), "wait", now=10.0, scene=False)
        self.assertEqual(result["movement"], "retreat")
        self.assertTrue(result["movement_dispatched"])
        self.assertEqual(result["kite_source"], "engine_guided")
        self.assertEqual(owner.edges, [("down", "s")])

    def test_the_engine_record_carries_the_heading_and_the_predicted_gain(self):
        p = survival_pilot()
        result, _ = run_tick(p, sample_at([(400, 0, 64), (420, 10, 64)]), "wait", now=10.0)
        self.assertEqual(result["engine"]["trigger"], "swarm")
        self.assertAlmostEqual(result["engine"]["heading_deg"], 180.0, places=6)
        self.assertAlmostEqual(result["engine"]["gain_units"], RETREAT_GAIN_UNITS, places=3)

    def test_a_cornered_bot_gets_no_body_movement_and_no_landmark_fallback(self):
        walls = (wall("behind", (-60, -200), (-60, 200)),
                 wall("left", (-200, 60), (200, 60)),
                 wall("right", (-200, -60), (200, -60)))
        p = survival_pilot(walls)
        result, owner = run_tick(p, sample_at([(400, 0, 64), (420, 10, 64)]), "wait", now=10.0, scene=True)
        self.assertIsNone(result["movement"])
        self.assertEqual(result["engine_gate"], "cornered")
        self.assertEqual(owner.edges, [])

    def test_a_fire_tick_owns_the_body_and_starts_no_engine_piece(self):
        p = survival_pilot()
        result, owner = run_tick(p, sample_at([(400, 0, 64), (420, 10, 64)]), "fire", now=10.0)
        self.assertIsNone(result["movement"])
        self.assertEqual(owner.edges, [])

    def test_a_board_in_the_backpedal_path_is_refused_and_the_bot_sidesteps_instead(self):
        from waw_harness import playerbot_emergency as emergency
        p = survival_pilot((wall("behind", (-80, -200), (-80, 200)),))
        result, owner = run_tick(p, sample_at([(60, 0, 64)], clip=0, weapon_busy=True), "reload", now=10.0)
        self.assertEqual(result["emergency_gate"], "wall_blocked")
        self.assertIn(result["movement"], ("strafe_left", "strafe_right"))
        self.assertEqual(result["kite_source"], "engine_guided")
        self.assertIn(owner.edges[0][1], ("a", "d"))
        self.assertNotIn(emergency.MANEUVER, (result["movement"],))

    def test_a_far_lone_zombie_that_the_bot_can_fire_on_keeps_the_landmark_fallback_and_no_engine_source(self):
        p = survival_pilot()
        result, _ = run_tick(p, sample_at([(400, 0, 64)]), "wait", now=10.0, scene=True)
        self.assertEqual(result["movement"], "strafe_left")
        self.assertIsNone(result["kite_source"])

    def test_one_engine_piece_is_held_across_ticks_and_released_at_its_deadline(self):
        from waw_harness import playerbot_kite_engine as ke
        from waw_harness.playerbot_kite import KITE_MANEUVERS
        p = survival_pilot()
        swarm = sample_at([(400, 0, 64), (420, 10, 64)])
        _, owner = run_tick(p, swarm, "wait", now=10.0)
        duration = KITE_MANEUVERS["retreat"][1] / 1000
        run_tick(p, swarm, "wait", now=10.0 + duration / 2, owner=owner)
        self.assertEqual(owner.edges, [("down", "s")], "the key stays down across ticks until its deadline")
        run_tick(p, swarm, "wait", now=10.0 + duration + .01, owner=owner)
        # The deadline lifts the key; the still-running swarm earns a same-key piece on the same tick (no rest).
        self.assertEqual(owner.edges[:2], [("down", "s"), ("up", "s")])
        self.assertEqual(owner.edges[2:], [("down", "s")])
        self.assertEqual(owner.held, {"s"})


class EnvelopeAndProvenanceTests(unittest.TestCase):
    def test_the_engine_shares_the_motion_envelope_constants(self):
        # The #289 contract: <=100 deg/s turn cap, 60 deg/s packet target, p95 change <=30 deg/s, 400 ms reversal dwell.
        self.assertEqual(MAX_TURN_DEG_PER_S, 60.0)
        self.assertEqual(TURN_CAP_DEG_S, 100)
        self.assertEqual(CHANGE_CAP_DEG_S, 30)
        self.assertEqual(REVERSAL_DWELL_S, 0.4)
        self.assertGreaterEqual(KITE_INTERVAL_S, REVERSAL_DWELL_S)
        self.assertLessEqual(max(duration for _, duration in KITE_MANEUVERS.values()), 800)

    def test_a_random_engine_run_is_one_key_at_a_time_dwelled_on_reversal_and_never_looks(self):
        import random
        from waw_harness import playerbot_survival_mode as mode
        rng = random.Random(289)
        p = survival_pilot()
        owner = FakeOwner()
        starts, now = [], 10.0
        for _ in range(2400):  # two minutes at 50 ms ticks
            zombies = []
            for _ in range(rng.randint(1, 5)):
                zombies.append((rng.uniform(-500, 500), rng.uniform(-500, 500), 64.0))
            zombies = [z for z in zombies if math.dist(z, (0, 0, 64)) >= 60] or [(400.0, 0.0, 64.0)]
            result, _ = run_tick(p, sample_at(zombies, t=now), "wait", now=now, owner=owner)
            if result["kite_source"] == "engine_guided":
                starts.append((now, result["movement"]))
            now += .05
        self.assertGreater(len(starts), 20)
        self.assertLessEqual({key for _, key in owner.edges}, {"s", "a", "d"}, "no look and no other walk key")
        for (t0, m0), (t1, m1) in zip(starts, starts[1:]):
            end0 = t0 + KITE_MANEUVERS[m0][1] / 1000
            self.assertGreaterEqual(t1, end0 - 1e-9, "no piece overlaps the one before it")
            if KITE_MANEUVERS[m0][0] != KITE_MANEUVERS[m1][0]:
                self.assertGreaterEqual(t1 - end0, REVERSAL_DWELL_S - 1e-9, "a key change waits its dwell")
        strafes = [(t, m) for t, m in starts if m in ("strafe_left", "strafe_right")]
        for (t0, m0), (t1, m1) in zip(strafes, strafes[1:]):
            if m0 != m1:
                self.assertGreaterEqual(t1 - t0, REVERSAL_DWELL_S - 1e-9, "a voluntary reversal waits its dwell")
        # Edges come in strict down/up pairs on the same key: one piece is held at a time.
        for (a0, k0), (a1, k1) in zip(owner.edges[::2], owner.edges[1::2]):
            self.assertEqual((a0, a1), ("down", "up"))
            self.assertEqual(k0, k1)

    def test_an_engine_piece_is_recorded_with_its_heading_and_gain_and_is_not_a_landmark_witness(self):
        from waw_harness import playerbot_survival as survival
        from waw_harness import playerbot_survival_mode as mode
        p = survival_pilot()
        result, _ = run_tick(p, sample_at([(400, 0, 64), (420, 10, 64)]), "wait", now=10.0)
        track = [{"decision_at": 10.0, "decision": {"action": "wait"}, "sample": None, "input": [],
                  "movement_input": [(10.0, "key_down", "s"), (10.65, "key_up", "s")], **result}]
        events = mode.evidence_events(track, origin=10.0)
        engine_events = [e for e in events if e.kind == "engine_kite"]
        self.assertEqual(len(engine_events), 1)
        self.assertEqual(engine_events[0].fields["kite_source"], "engine_guided")
        self.assertAlmostEqual(engine_events[0].fields["gain_units"], RETREAT_GAIN_UNITS, places=3)
        self.assertEqual(survival.kite_witnesses(events), [], "the landmark witness ignores engine pieces")


class Take19ReplayTests(unittest.TestCase):
    """Replays the recorded final 60 s of take 19 round 2 through the survival tick. Scenery is off for every tick.

    The live landmark gate was no_scene on 531 of the 688 ticks, so the replay isolates the engine's response to the
    swarm. The recorded eye never moves in the replay: each decision is the planner's choice at the recorded state.
    """

    @classmethod
    def setUpClass(cls):
        cls.fixture = json.loads((FIXTURES / "playerbot_survival" / "take19_round2_final60_track.json").read_text())
        cls.rows = cls.fixture["rows"]
        cls.end = cls.rows[-1]["decision_at"]

    def replay(self):
        from waw_harness import playerbot_survival_mode as mode
        from waw_harness.playerbot_combat import CombatSample, ZombieTarget
        p = survival_pilot()
        owner = FakeOwner()
        out = []
        for row in self.rows:
            src = row["sample"]
            sample = CombatSample(**{**src, "eye": tuple(src["eye"]),
                                     "targets": tuple(ZombieTarget(t["entity"], tuple(t["position"]))
                                                      for t in src["targets"])})
            decision = CombatDecision(row["decision"]["action"])
            result = mode.survival_tick(p, sample=sample, decision=decision, now=row["decision_at"],
                                        inputs=(False, True, ""), owner=owner, allowed=lambda: True,
                                        busy=bool(owner.held))
            out.append((row["decision_at"] - self.end + 60, decision.action, result, sample,
                        dict(p.engine.refusals)))
        return out, owner

    def test_the_first_engine_piece_comes_well_before_the_death(self):
        out, _ = self.replay()
        first = next(t for t, _, result, _, _ in out if result["kite_source"] == "engine_guided")
        self.assertLessEqual(first, 50.0, "the first engine piece must come at least 10 s before the recorded death")

    def test_the_engine_answers_the_final_minute_with_many_bounded_pieces(self):
        out, _ = self.replay()
        pieces = [result for _, _, result, _, _ in out if result["kite_source"] == "engine_guided"]
        self.assertGreaterEqual(len(pieces), 15)
        self.assertLessEqual(len(pieces), engine.MAX_PIECES_PER_ROUND)
        self.assertTrue(all(piece["movement_dispatched"] for piece in pieces))

    def test_every_backpedal_keeps_the_nearest_zombie_in_front_and_gains_distance(self):
        out, _ = self.replay()
        backpedals = [(sample, result) for _, _, result, sample, _ in out
                      if result["kite_source"] == "engine_guided" and result["movement"] == "retreat"]
        self.assertGreaterEqual(len(backpedals), 10)
        for sample, result in backpedals:
            nearest = min(sample.targets, key=lambda z: math.dist(z.position, sample.eye))
            dx, dy = nearest.position[0] - sample.eye[0], nearest.position[1] - sample.eye[1]
            bearing = (math.degrees(math.atan2(dy, dx)) - sample.yaw + 180) % 360 - 180
            self.assertLessEqual(abs(bearing), 60.0, "the zombie stays roughly in front, so aim stays engaged")
            self.assertGreaterEqual(result["engine"]["gain_units"], 85.0)

    def test_a_strafe_is_chosen_only_while_a_zombie_stands_behind_the_bot(self):
        # The backpedal gain is measured against every zombie. A strafe is taken when one stands behind the view,
        # so the backpedal would close on it (no_gain), or when the backpedal scores lower.
        out, _ = self.replay()
        strafes = [(sample, refusals) for _, _, result, sample, refusals in out
                   if result["kite_source"] == "engine_guided" and result["movement"] in ("strafe_left", "strafe_right")]
        self.assertGreaterEqual(len(strafes), 1)
        for sample, refusals in strafes:
            behind = [z for z in sample.targets
                      if abs((math.degrees(math.atan2(z.position[1] - sample.eye[1], z.position[0] - sample.eye[0]))
                              - sample.yaw + 180) % 360 - 180) > 90]
            self.assertTrue(behind, "a strafe needs a zombie behind the view")
            self.assertIn(refusals.get("s"), (None, "no_gain", "off_front"))

    def test_the_recorded_positions_are_clear_of_every_board_so_the_replay_tests_the_swarm_response(self):
        out, _ = self.replay()
        eye = self.rows[0]["sample"]["eye"]
        nearest = min(engine._point_segment((eye[0], eye[1]), w.a, w.b) for w in engine.nacht_walls())
        self.assertGreater(nearest, engine.WALL_CLEARANCE_UNITS)

    def test_the_replay_presses_only_the_planned_pieces_and_the_emergency_backpedal(self):
        out, owner = self.replay()
        self.assertLessEqual({key for _, key in owner.edges}, {"s", "a", "d"})
        for _, _, result, _, _ in out:
            if result["movement"] in ("strafe_left", "strafe_right"):
                self.assertEqual(result["kite_source"], "engine_guided")


if __name__ == "__main__":
    unittest.main()
