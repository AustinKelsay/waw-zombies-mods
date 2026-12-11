"""Offline contracts for the survival mode of the guided Player Bot take (#289).

Everything here runs on fakes and recorded replays. No game, input device or
harness lease is touched.
"""

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from waw_harness import playerbot_survival_mode as mode
from waw_harness.playerbot_combat import AimSettings, CombatPolicy, CombatSample, ZombieTarget
from waw_harness.playerbot_shop import ShopView

FIXTURES = ROOT / "tests" / "fixtures" / "playerbot_survival"
AXES = {"yaw": {"small_step_median": -0.11, "max_count_supported": 512},
        "pitch": {"small_step_median": 0.109765625, "max_count_supported": 256}}


class FakeOwner:
    """Records key edges the way the leased input owner would; can refuse a key down."""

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


class LaunchAuditTests(unittest.TestCase):
    def test_survival_launch_declares_no_aid_and_is_accepted(self):
        launch = mode.launch_fields("survival")
        self.assertEqual(launch, {"mode": "survival", "invulnerability": False, "navigation_source": "engine_guided"})
        mode.audit_launch({**AimSettings().provenance("0" * 64), **launch})

    def test_survival_refuses_a_launch_without_engine_guided_navigation(self):
        launch = {"mode": "survival", "invulnerability": False, "aim_source": "engine_guided"}
        with self.assertRaises(ValueError):
            mode.audit_launch(launch)
        with self.assertRaises(ValueError):
            mode.audit_launch({**launch, "navigation_source": "dead_reckoning"})

    def test_standard_launch_is_unchanged(self):
        self.assertEqual(mode.launch_fields("standard"), {"mode": "standard", "invulnerability": False})

    def test_survival_refuses_the_invulnerability_aid(self):
        with self.assertRaises(ValueError):
            mode.audit_launch({"mode": "survival", "invulnerability": True})

    def test_survival_refuses_a_missing_or_unknown_mode_declaration(self):
        for launch in ({"invulnerability": False}, {"mode": "arcade", "invulnerability": False}):
            with self.subTest(launch=launch), self.assertRaises(ValueError):
                mode.audit_launch(launch)

    def test_survival_refuses_a_launch_without_engine_guided_aim(self):
        with self.assertRaises(ValueError):
            mode.audit_launch({"mode": "survival", "invulnerability": False, "aim_source": "frames"})

    def test_unknown_mode_is_refused_at_launch_fields(self):
        with self.assertRaises(ValueError):
            mode.launch_fields("arcade")


class RoundLullTests(unittest.TestCase):
    def test_round_transition_alone_is_not_a_lull_until_the_wave_clears(self):
        # #289 pass 4: take 8 opened a board trip 7.4 s into round 1, before any zombie had attacked the boards.
        lull = mode.RoundLull()
        lull.observe_round(2, t=10.0)
        self.assertFalse(lull.between_waves(10.5))
        lull.observe_targets(1, t=12.0)
        self.assertFalse(lull.between_waves(12.1))
        lull.observe_targets(0, t=13.0)
        self.assertTrue(lull.between_waves(13.5))

    def test_a_round_with_no_zombie_never_opens_a_lull(self):
        lull = mode.RoundLull()
        lull.observe_round(2, t=10.0)
        self.assertFalse(lull.between_waves(10.0 + 60.0))

    def test_cleared_wave_is_a_lull_until_the_next_zombies(self):
        lull = mode.RoundLull()
        lull.observe_round(3, t=0.0)
        lull.observe_targets(4, t=2.0)
        lull.observe_targets(0, t=30.0)
        self.assertTrue(lull.between_waves(31.0))
        lull.observe_targets(2, t=40.0)
        self.assertFalse(lull.between_waves(40.5))

    def test_no_round_evidence_is_never_a_lull(self):
        self.assertFalse(mode.RoundLull().between_waves(1.0))


class SurvivalPilotTests(unittest.TestCase):
    def _pilot(self):
        return mode.SurvivalPilot(CombatPolicy(AimSettings(reaction_delay_ms=250, aim_error_sd_deg=0.0, seed=0), AXES),
                                  spawn_balance=500)

    def test_movement_is_withheld_on_fire_and_knife_ticks(self):
        from waw_harness.playerbot_combat import CombatDecision
        pilot = self._pilot()
        for action in ("fire", "knife"):
            with self.subTest(action=action):
                self.assertIsNone(pilot.movement(CombatDecision(action), 1.0, scene=True, hud_healthy=True,
                                                 busy=False))

    def test_movement_needs_scenery_and_fresh_hud(self):
        from waw_harness.playerbot_combat import CombatDecision
        pilot = self._pilot()
        self.assertIsNone(pilot.movement(CombatDecision("wait"), 1.0, scene=False, hud_healthy=True, busy=False))
        self.assertIsNone(pilot.movement(CombatDecision("wait"), 1.0, scene=True, hud_healthy=False, busy=False))

    def test_movement_returns_one_key_only_kite_maneuver(self):
        from waw_harness.playerbot_combat import CombatDecision
        pilot = self._pilot()
        self.assertEqual(pilot.movement(CombatDecision("wait"), 1.0, scene=True, hud_healthy=True, busy=False),
                         "strafe_left")

    def test_repair_is_withheld_while_zombies_are_engaged(self):
        pilot = self._pilot()
        view = dict(t=10.0, window="w1", prompt="board:repair", balance=500, board="open")
        pilot.observe_targets(3, t=9.9)
        decision = pilot.repair_plan(**view, now=10.05)
        self.assertEqual(decision.reason, "combat_active")

    def test_repair_runs_in_a_lull_after_a_cleared_wave(self):
        pilot = self._pilot()
        pilot.observe_round(2, t=9.0)
        pilot.observe_targets(3, t=9.5)
        pilot.observe_targets(0, t=9.8)
        decision = pilot.repair_plan(t=10.0, window="w1", prompt="board:repair", balance=500, board="open",
                                     now=10.05)
        self.assertEqual((decision.action, decision.hold_ms), ("use", 1000))

    def test_a_partly_loaded_gun_is_not_refilled_while_zombies_are_engaged(self):
        pilot = self._pilot()
        pilot.observe_targets(2, t=9.9)
        view = ShopView(10.0, "field", 150, "none", "kar98k", 3, 3, ammo_full=False, primaries=("kar98k",))
        self.assertEqual(pilot.purchase_plan(view, 10.05).reason, "combat_active")

    def test_a_dry_gun_may_walk_back_while_zombies_are_engaged(self):
        pilot = self._pilot()
        pilot.observe_targets(2, t=9.9)
        view = ShopView(10.0, "field", 150, "none", "kar98k", 0, 0, ammo_full=False, primaries=("kar98k",))
        self.assertEqual(pilot.purchase_plan(view, 10.05).action, "seek")

    def test_walk_back_is_offered_when_the_lull_is_open(self):
        pilot = self._pilot()
        pilot.observe_round(2, t=9.0)
        view = ShopView(10.0, "field", 150, "none", "kar98k", 0, 0, ammo_full=False, primaries=("kar98k",))
        decision = pilot.purchase_plan(view, 10.05)
        self.assertEqual((decision.action, decision.target), ("seek", "kar98k"))

    def test_take6_replay_knifes_inside_the_cone_without_any_kite_on_that_tick(self):
        """Recorded close-range window (#252 take 6), aim noise removed, through the pilot."""
        fixture = json.loads((FIXTURES / "take6_close_range_track.json").read_text())
        pilot = mode.SurvivalPilot(CombatPolicy(AimSettings(reaction_delay_ms=250, aim_error_sd_deg=0.0, seed=0),
                                                fixture["axes"]), spawn_balance=500)
        knives, kites_on_knife = 0, 0
        for row in fixture["rows"]:
            source = row["sample"]
            sample = CombatSample(**{**source, "eye": tuple(source["eye"]),
                                     "targets": tuple(ZombieTarget(t["entity"], tuple(t["position"]))
                                                      for t in source["targets"])})
            decision = pilot.combat.decide(sample, now=row["decision_at"], enabled=row["enabled"])
            move = pilot.movement(decision, row["decision_at"], scene=True, hud_healthy=True, busy=False)
            if decision.action == "knife":
                knives += 1
                kites_on_knife += move is not None
        self.assertGreaterEqual(knives, 1)
        self.assertEqual(kites_on_knife, 0)


class SurvivalTickTests(unittest.TestCase):
    def test_bz_round_lines_open_the_lull_once_each(self):
        pilot = mode.SurvivalPilot(CombatPolicy(AimSettings(), AXES), spawn_balance=500)
        log = "boot\nBZ_EVENT|ROUND_START|round=2;t=9000;epoch=1\n"
        self.assertEqual(pilot.observe_log(log, 10.0), 1)
        self.assertEqual(pilot.observe_log(log, 10.5), 0)
        self.assertFalse(pilot.lull.between_waves(10.5))
        pilot.observe_targets(3, 11.0)
        pilot.observe_targets(0, 20.0)
        self.assertTrue(pilot.lull.between_waves(21.0))

    def test_a_partial_trailing_line_is_read_only_once_complete(self):
        pilot = mode.SurvivalPilot(CombatPolicy(AimSettings(), AXES), spawn_balance=500)
        self.assertEqual(pilot.observe_log("BZ_EVENT|ROUND_START|round=3", 1.0), 0)
        self.assertEqual(pilot.observe_log("BZ_EVENT|ROUND_START|round=3\n", 1.1), 1)

    def test_a_shrunken_log_resets_the_reader(self):
        pilot = mode.SurvivalPilot(CombatPolicy(AimSettings(), AXES), spawn_balance=500)
        # A shorter log is a new log: the reader starts again from its beginning.
        pilot.observe_log("boot and some earlier lines\nBZ_EVENT|ROUND_START|round=4\n", 1.0)
        self.assertEqual(pilot.observe_log("BZ_EVENT|ROUND_START|round=5\n", 2.0), 1)

    def test_tick_records_movement_and_dispatches_only_when_allowed(self):
        from waw_harness.playerbot_combat import CombatDecision
        pilot = mode.SurvivalPilot(CombatPolicy(AimSettings(), AXES), spawn_balance=500)
        owner = FakeOwner()
        result = mode.survival_tick(pilot, sample=None, decision=CombatDecision("wait"), now=1.0,
                                    inputs=(True, True, ""), owner=owner, allowed=lambda: True, busy=False)
        self.assertEqual(result["movement"], "strafe_left")
        self.assertTrue(result["movement_dispatched"])
        self.assertEqual(owner.edges, [("down", "a")], "the piece is released on a later tick, not this one")

    def test_tick_without_scenery_moves_nothing(self):
        from waw_harness.playerbot_combat import CombatDecision
        pilot = mode.SurvivalPilot(CombatPolicy(AimSettings(), AXES), spawn_balance=500)
        owner = FakeOwner()
        result = mode.survival_tick(pilot, sample=None, decision=CombatDecision("wait"), now=1.0,
                                    inputs=(False, True, ""), owner=owner, allowed=lambda: True, busy=False)
        self.assertEqual(result, {"movement": None, "movement_dispatched": False, "advance_gate": "not_considered:wait",
                                  "emergency_gate": "no_zombie", "engine_gate": "no_sample", "kite_source": None,
                                  "engine": None})
        self.assertEqual(owner.edges, [])

    def test_tick_reports_why_the_emergency_was_refused(self):
        # #289 take 5 round 3: 88 ticks with a zombie inside 90 units and a dry gun were refused, and the record could not say why.
        from waw_harness.playerbot_combat import CombatDecision, CombatSample, ZombieTarget
        pilot = mode.SurvivalPilot(CombatPolicy(AimSettings(), AXES), spawn_balance=500)
        owner = FakeOwner()
        dry = CombatSample(1, 1, 0, 100, 0, .1, (0, 0, 60), 0, 0, "zombie_colt", 0, 0, (ZombieTarget(1, (60, 0, 60)),))
        result = mode.survival_tick(pilot, sample=dry, decision=CombatDecision("look"), now=1.0,
                                    inputs=(False, False, ""), owner=owner, allowed=lambda: True, busy=False)
        self.assertIsNone(result["movement"])
        self.assertEqual(result["emergency_gate"], "no_hud")
        self.assertEqual(owner.edges, [])


class GuidedRunnerRefusalTests(unittest.TestCase):
    def test_survival_refuses_the_aid_before_any_rig_action(self):
        import run_playerbot_guided as runner
        with self.assertRaisesRegex(ValueError, "refuses any invulnerability aid"):
            runner.run(Path("/tmp/not-rig"), Path("/tmp/not-rig"), aid="invulnerability", mode="survival")

    def test_unknown_mode_is_refused(self):
        import run_playerbot_guided as runner
        with self.assertRaisesRegex(ValueError, "mode must be one of"):
            runner.run(Path("/tmp/not-rig"), Path("/tmp/not-rig"), mode="arcade")


class GuidedAdapterWiringTests(unittest.TestCase):
    def test_adapter_accepts_survival_and_stays_inert_without_it(self):
        from types import SimpleNamespace
        from waw_harness.playerbot_combat import GuidedGameCombat
        ctx = SimpleNamespace(input=SimpleNamespace(motion=object()))
        adapter = GuidedGameCombat(ctx, None)
        self.assertIsNone(adapter.survival)
        pilot = mode.SurvivalPilot(CombatPolicy(AimSettings(), AXES), spawn_balance=500)
        wired = GuidedGameCombat(ctx, None, survival=pilot, survival_inputs=lambda: (False, True, ""))
        self.assertIs(wired.survival, pilot)


class EvidenceEventTests(unittest.TestCase):
    def test_a_recorded_retreat_becomes_a_witnessed_separation_gain(self):
        from waw_harness import playerbot_survival as survival
        from waw_harness.playerbot_grader import Event
        origin = 100.0
        track = [
            {"decision_at": 100.5, "decision": {"action": "wait"}, "movement": "retreat",
             "movement_dispatched": True,
             "sample": {"eye": [0, 0, 64], "targets": [{"entity": 7, "position": [40, 0, 64]}]},
             "input": [],
             "movement_input": [(100.52, "key_down", "s"), (101.10, "key_up", "s")]},
            {"decision_at": 101.3, "decision": {"action": "wait"},
             "sample": {"eye": [0, 0, 64], "targets": [{"entity": 7, "position": [160, 0, 64]}]},
             "input": [], "movement_input": []},
        ]
        events = mode.evidence_events(track, origin=origin)
        kinds = sorted((e.kind, e.t_ms) for e in events)
        self.assertIn(("kite", 500.0), kinds)
        self.assertEqual(sum(e.kind == "input" for e in events), 2)
        # One round is not enough: the verdict needs two witnessed rounds, so add a round line.
        round_line = Event(0.0, "raw_log", {"line": "BZ_EVENT|ROUND_START|round=1;t=1;epoch=1"}, "log:1")
        spawn = Event(0.0, "start", {"phase": "spawn", "epoch": "1"}, "start")
        witnesses = survival.kite_witnesses([spawn, round_line, *events])
        self.assertEqual([(w.maneuver, w.passed) for w in witnesses], [("retreat", True)])
        self.assertEqual(witnesses[0].gain, 120.0)

    def test_no_walking_edge_means_no_witness(self):
        from waw_harness import playerbot_survival as survival
        track = [{"decision_at": 100.5, "decision": {"action": "wait"}, "movement": "retreat",
                  "movement_dispatched": True, "sample": None, "input": [], "movement_input": []}]
        events = mode.evidence_events(track, origin=100.0)
        witnesses = survival.kite_witnesses(events)
        self.assertEqual([w.reason for w in witnesses], ["no_walking_input"])


class PieceHoldTests(unittest.TestCase):
    """A bounded key piece runs across combat ticks, so it never blocks the look cadence (#289 take 7)."""

    def test_begin_presses_the_key_and_returns_without_waiting(self):
        owner = FakeOwner()
        hold = mode.PieceHold()
        self.assertTrue(hold.begin(owner, "s", 0.4, now=10.0, allowed=lambda: True))
        self.assertEqual(owner.edges, [("down", "s")])
        self.assertTrue(hold.active)

    def test_the_key_is_released_at_its_deadline_not_before(self):
        owner = FakeOwner()
        hold = mode.PieceHold()
        hold.begin(owner, "s", 0.4, now=10.0, allowed=lambda: True)
        self.assertFalse(hold.service(10.39, allowed=lambda: True))
        self.assertEqual(owner.held, {"s"})
        self.assertTrue(hold.service(10.4, allowed=lambda: True))
        self.assertEqual(owner.edges, [("down", "s"), ("up", "s")])
        self.assertFalse(hold.active)

    def test_a_closed_gate_releases_the_key_before_the_deadline(self):
        owner = FakeOwner()
        hold = mode.PieceHold()
        hold.begin(owner, "d", 0.4, now=10.0, allowed=lambda: True)
        self.assertTrue(hold.service(10.05, allowed=lambda: False))
        self.assertEqual(owner.held, set())

    def test_no_second_piece_starts_while_one_is_held_or_the_gate_is_closed(self):
        owner = FakeOwner()
        hold = mode.PieceHold()
        self.assertFalse(hold.begin(owner, "s", 0.4, now=10.0, allowed=lambda: False))
        self.assertEqual(owner.edges, [])
        hold.begin(owner, "s", 0.4, now=10.0, allowed=lambda: True)
        self.assertFalse(hold.begin(owner, "a", 0.4, now=10.1, allowed=lambda: True))
        self.assertEqual(owner.edges, [("down", "s")])

    def test_a_refused_key_down_is_never_followed_by_a_held_key(self):
        owner = FakeOwner(refuse={"s"})
        hold = mode.PieceHold()
        self.assertFalse(hold.begin(owner, "s", 0.4, now=10.0, allowed=lambda: True))
        self.assertEqual(owner.held, set())
        self.assertFalse(hold.active)
        self.assertEqual(owner.edges[-1], ("up", "s"), "an attempted key is always released")

    def test_a_raising_owner_still_releases_before_the_error_propagates(self):
        class Broken(FakeOwner):
            def key_down(self, key):
                super().key_down(key)
                raise RuntimeError("bridge fault")

        owner = Broken()
        hold = mode.PieceHold()
        with self.assertRaises(RuntimeError):
            hold.begin(owner, "s", 0.4, now=10.0, allowed=lambda: True)
        self.assertEqual(owner.held, set())
        self.assertFalse(hold.active)

    def test_release_is_idempotent_and_lifts_the_key_on_the_owner_that_pressed_it(self):
        owner = FakeOwner()
        hold = mode.PieceHold()
        hold.begin(owner, "w", 0.4, now=10.0, allowed=lambda: True)
        hold.release()
        hold.release()
        self.assertEqual(owner.edges, [("down", "w"), ("up", "w")])

    def test_a_kite_piece_is_one_key_for_its_plan_duration(self):
        key, duration = mode.kite_piece("strafe_left")
        self.assertEqual(key, "a")
        self.assertAlmostEqual(duration, mode.kite_plan("strafe_left")[-1][0] / 1000)


class TickHoldTests(unittest.TestCase):
    def test_a_kite_piece_started_on_one_tick_is_still_held_on_the_next_and_released_when_due(self):
        from waw_harness.playerbot_combat import CombatDecision
        pilot = mode.SurvivalPilot(CombatPolicy(AimSettings(), AXES), spawn_balance=500)
        owner = FakeOwner()
        first = mode.survival_tick(pilot, sample=None, decision=CombatDecision("wait"), now=1.0,
                                   inputs=(True, True, ""), owner=owner, allowed=lambda: True, busy=False)
        self.assertEqual(first["movement"], "strafe_left")
        self.assertTrue(first["movement_dispatched"])
        self.assertEqual(owner.edges, [("down", "a")], "the tick returns while the key is still held")
        mid = mode.survival_tick(pilot, sample=None, decision=CombatDecision("wait"), now=1.4,
                                 inputs=(True, True, ""), owner=owner, allowed=lambda: True, busy=True)
        self.assertIsNone(mid["movement"], "a held key is never a second piece")
        self.assertEqual(owner.edges, [("down", "a")])
        mode.survival_tick(pilot, sample=None, decision=CombatDecision("wait"), now=1.0 + mode.kite_piece("strafe_left")[1] + .01,
                           inputs=(True, True, ""), owner=owner, allowed=lambda: True, busy=True)
        self.assertEqual(owner.edges, [("down", "a"), ("up", "a")])
        self.assertEqual(owner.held, set())

    def test_a_tick_run_with_the_gate_closed_releases_a_held_piece(self):
        from waw_harness.playerbot_combat import CombatDecision
        pilot = mode.SurvivalPilot(CombatPolicy(AimSettings(), AXES), spawn_balance=500)
        owner = FakeOwner()
        mode.survival_tick(pilot, sample=None, decision=CombatDecision("wait"), now=1.0,
                           inputs=(True, True, ""), owner=owner, allowed=lambda: True, busy=False)
        mode.survival_tick(pilot, sample=None, decision=CombatDecision("wait"), now=1.05,
                           inputs=(True, True, ""), owner=owner, allowed=lambda: False, busy=True)
        self.assertEqual(owner.held, set())


class GuidedAdapterHoldReleaseTests(unittest.TestCase):
    def test_resetting_the_adapter_lifts_a_piece_pressed_on_an_earlier_tick(self):
        from types import SimpleNamespace
        from waw_harness.playerbot_combat import GuidedGameCombat
        owner = FakeOwner()
        pilot = mode.SurvivalPilot(None)
        adapter = GuidedGameCombat(SimpleNamespace(input=owner), None, survival=pilot,
                                   survival_inputs=lambda: (True, True, ""))
        self.assertTrue(pilot.hold.begin(owner, "s", 0.4, now=1.0, allowed=lambda: True))
        adapter.reset()
        self.assertEqual(owner.held, set())
        self.assertFalse(pilot.hold.active)


class FrameFedInputsTests(unittest.TestCase):
    """Kite and resupply inputs come from the newest completed rendered reading (#289).

    Expected values are literal: a fresh recognized landmark with a readable HUD is the only
    case that may move; stale, unread, or unrecognized frames fail closed.
    """

    @staticmethod
    def reading(t, *, recognized, score=500, wide=None):
        from types import SimpleNamespace
        labels = {} if score is None else {"visible_score": score}
        wide = recognized if wide is None else wide
        return SimpleNamespace(t_mono=t, station={"recognized": recognized},
                               station_wide={"recognized": wide}, wall=None, labels=labels)

    def test_fresh_recognized_landmark_with_readable_hud_is_scene_and_healthy(self):
        inputs = mode.frame_inputs(self.reading(10.0, recognized=True), log_text="x")
        self.assertEqual(inputs, (True, True, "x"))

    def test_facade_seen_only_by_the_navigation_cue_is_still_scene(self):
        # #289 take 2 (fix3c): 43 of 523 frames had the facade in view right of the narrow
        # calibrated region (x > .42). The wide navigation cue sees it with the same thresholds.
        inputs = mode.frame_inputs(self.reading(10.0, recognized=False, wide=True), log_text="")
        self.assertEqual(inputs, (True, True, ""))

    def test_no_recognition_in_either_region_is_no_scene(self):
        inputs = mode.frame_inputs(self.reading(10.0, recognized=False, wide=False), log_text="")
        self.assertEqual(inputs, (False, True, ""))

    def test_unrecognized_landmark_is_no_scene_but_still_healthy_hud(self):
        self.assertEqual(mode.frame_inputs(self.reading(10.0, recognized=False), log_text=""), (False, True, ""))

    def test_absent_reading_fails_closed(self):
        self.assertEqual(mode.frame_inputs(None, log_text="l"), (False, False, "l"))

    def test_unreadable_score_is_unhealthy_hud(self):
        self.assertEqual(mode.frame_inputs(self.reading(10.0, recognized=True, score=None), log_text=""),
                         (True, False, ""))

    def test_pilot_refuses_to_resupply_without_an_observed_spawn_balance(self):
        pilot = mode.SurvivalPilot(combat=None)
        view = ShopView(10.0, None, 500, "kar98k:ammo", "kar98k", 0, 0, ammo_full=False, primaries=("kar98k",))
        with self.assertRaises(ValueError):
            pilot.purchase_plan(view, 10.0)

    def test_observed_spawn_balance_enables_the_walk_back_for_a_dry_kar98k(self):
        pilot = mode.SurvivalPilot(combat=None)
        pilot.set_spawn_balance(500)
        view = ShopView(10.0, None, 500, "none", "kar98k", 0, 0, ammo_full=False, primaries=("kar98k",))
        decision = mode.resupply_request(pilot, view, 10.0)
        self.assertEqual((decision.action, decision.reason, decision.target),
                         ("seek", "matching_wall_refill", "kar98k"))

    def test_resupply_request_is_none_for_a_full_or_unfunded_gun(self):
        pilot = mode.SurvivalPilot(combat=None)
        pilot.set_spawn_balance(500)
        full = ShopView(10.0, None, 500, "none", "kar98k", 8, 40, ammo_full=True, primaries=("kar98k",))
        poor = ShopView(10.0, None, 50, "none", "kar98k", 0, 0, ammo_full=False, primaries=("kar98k",))
        self.assertIsNone(mode.resupply_request(pilot, full, 10.0))
        self.assertIsNone(mode.resupply_request(pilot, poor, 10.0))

    def test_repair_entry_point_fails_closed_without_board_state(self):
        pilot = mode.SurvivalPilot(combat=None)
        pilot.observe_round(2, 9.5)
        pilot.observe_targets(3, 9.6)  # a wave spawned and cleared: the lull is open, so the board state decides
        pilot.observe_targets(0, 9.7)
        decision = pilot.repair_plan(t=10.0, window="w1", prompt="board:repair", balance=500, board=None, now=10.0)
        self.assertEqual((decision.action, decision.reason), ("skip", "board_not_open"))


class FacadeRegionTests(unittest.TestCase):
    """The real recognizer on synthetic pixels: a three-bar green facade right of the narrow region.

    The expected verdicts are literal: the narrow calibrated region must miss a facade at x ~ .65,
    the navigation cue must find it, and a lone green stripe or a green-free frame is never a scene.
    """

    W = H = 200

    @classmethod
    def frame(cls, bar_x):
        from waw_harness.playerbot import VisibleFrame
        dark, green = bytes((30, 30, 30)), bytes((40, 200, 80))
        rows = [bytearray(dark * cls.W) for _ in range(cls.H)]
        for x in bar_x:
            for dx in (0, 1):
                for y in range(80, 120):
                    rows[y][(x + dx) * 3:(x + dx) * 3 + 3] = green
        return VisibleFrame(0.0, cls.W, cls.H, b"".join(bytes(row) for row in rows), 3)

    def test_right_side_facade_is_missed_by_the_narrow_region_and_found_by_the_wide_cue(self):
        from waw_harness.playerbot_navigation import station_scene
        frame = self.frame((120, 130, 140))
        self.assertFalse(station_scene(frame)["recognized"])
        self.assertTrue(station_scene(frame, wide=True)["recognized"])

    def test_survival_scene_follows_the_wide_cue_on_real_pixels(self):
        from types import SimpleNamespace
        from waw_harness.playerbot_navigation import station_scene
        frame = self.frame((120, 130, 140))
        reading = SimpleNamespace(t_mono=0.0, station=station_scene(frame),
                                  station_wide=station_scene(frame, wide=True), wall=None,
                                  labels={"visible_score": 500})
        self.assertEqual(mode.frame_inputs(reading, log_text=""), (True, True, ""))

    def test_a_single_green_stripe_is_not_a_facade(self):
        from waw_harness.playerbot_navigation import station_scene
        self.assertFalse(station_scene(self.frame((140,)), wide=True)["recognized"])

    def test_a_green_free_frame_is_no_scene_in_either_region(self):
        from waw_harness.playerbot_navigation import station_scene
        frame = self.frame(())
        self.assertFalse(station_scene(frame)["recognized"])
        self.assertFalse(station_scene(frame, wide=True)["recognized"])


class UnknownLoadoutResupplyTests(unittest.TestCase):
    """Live take 1 (#289): unread primaries requested four wall-gun trips for a Kar98k already bought at spawn."""

    def test_unknown_primaries_never_request_a_wall_gun(self):
        pilot = mode.SurvivalPilot(combat=None)
        pilot.set_spawn_balance(500)
        view = ShopView(10.0, None, 300, "none", None, 3, None, ammo_full=None, primaries=None)
        self.assertIsNone(mode.resupply_request(pilot, view, 10.0))

    def test_confirmed_spawn_kar98k_is_owned_even_when_hud_loadout_is_unread(self):
        pilot = mode.SurvivalPilot(combat=None)
        pilot.set_spawn_balance(500)
        view = ShopView(10.0, None, 300, "none", None, 3, None, ammo_full=None, primaries=None)
        self.assertIsNone(mode.resupply_request(pilot, view, 10.0, kar98k_owned=True))

    def test_owned_kar98k_with_unknown_weapon_does_not_request_a_refill(self):
        pilot = mode.SurvivalPilot(combat=None)
        pilot.set_spawn_balance(500)
        view = ShopView(10.0, None, 300, "none", None, 0, 0, ammo_full=False, primaries=("kar98k",))
        self.assertIsNone(mode.resupply_request(pilot, view, 10.0))


class SurvivalEvidenceLullFieldsTests(unittest.TestCase):
    """take9 (2026-12-10) crashed writing survival.json: the scenario read RoundLull.round_at, removed in #359."""

    def test_scenario_lull_evidence_reads_only_existing_fields(self):
        import pathlib
        import re
        from waw_harness.playerbot_survival_mode import RoundLull
        source = (pathlib.Path(__file__).resolve().parent / "scenarios" / "playerbot_guided_integration.py").read_text()
        lull = RoundLull()
        for field in set(re.findall(r"survival_pilot\.lull\.(\w+)", source)):
            self.assertTrue(hasattr(lull, field), field)


class ResupplyPendingIsADictTests(unittest.TestCase):
    """take18 (2026-12-10): the first live resupply trip crashed with ``'dict' object has no attribute 'target'``.
    ``resupply["pending"]`` is stored as a plain dict, so the trip block must index it, never read attributes."""

    def test_the_trip_block_never_reads_attributes_off_the_pending_dict(self):
        import pathlib
        import re
        source = (pathlib.Path(__file__).resolve().parent / "scenarios" / "playerbot_guided_integration.py").read_text()
        self.assertIn('resupply["pending"] = {', source)
        start = source.index('request, resupply["pending"] = resupply["pending"], None')
        block = source[start:source.index('resupply["log"].append(trip)', start)]
        self.assertEqual(re.findall(r"\brequest\.(?!get\b)\w+", block), [])
