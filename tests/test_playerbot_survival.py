"""Offline contracts for the #289 survival and firearm-accuracy Grader.

Expected values are literals chosen from the issue's rules, never recomputed
with the same arithmetic the Grader uses.
"""

import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from waw_harness import playerbot_survival as survival
from waw_harness.playerbot_grader import Eligibility, Event

FIXTURES = ROOT / "tests" / "fixtures" / "playerbot_survival"
ELIGIBLE = Eligibility(True, "normal", ("attempt.json#settings",))
EPOCH = 1


def shot(t, n, weapon="kar98k", epoch=EPOCH):
    return {"event_type": "COMBAT_SHOT", "t": str(t), "shot": str(n), "weapon": weapon, "epoch": epoch}


def award(t, mod, event="damage", epoch=EPOCH):
    return {"event_type": "COMBAT_SCORE", "t": str(t), "event": event, "mod": mod,
            "points": "10", "epoch": epoch}


def grade(shots, awards, *, first=0, last=100000):
    return survival.grade_accuracy(shots + awards, first_t=first, last_t=last, epoch=EPOCH)


def hits_then_misses(hits, misses):
    """A round window of ``hits + misses`` shots, the first ``hits`` each drawing one bullet award."""
    shots, awards = [], []
    for index in range(hits + misses):
        t = 1000 + index * 1000
        shots.append(shot(t, index + 1))
        if index < hits:
            awards.append(award(t + 50, "MOD_PISTOL_BULLET"))
    return shots, awards


class AccuracyAttributionTests(unittest.TestCase):
    def test_miss_is_denominator_with_zero_credit(self):
        report = grade([shot(1000, 1)], [])
        self.assertEqual((report.numerator, report.denominator), (0, 1))
        self.assertEqual(report.ambiguous_shots, ())

    def test_lethal_bullet_death_credits_its_shot(self):
        report = grade([shot(1000, 1)], [award(1080, "MOD_RIFLE_BULLET", event="death")])
        self.assertEqual((report.numerator, report.denominator, report.kills), (1, 1, 1))

    def test_knife_award_is_excluded_from_the_numerator(self):
        report = grade([shot(1000, 1)], [award(1040, "MOD_MELEE"), award(1050, "MOD_MELEE", "death")])
        self.assertEqual((report.numerator, report.denominator), (0, 1))
        self.assertEqual(report.excluded_knife_awards, 2)
        self.assertEqual(report.kills, 1, "raw kill record is published even when it is a knife kill")

    def test_repeated_hits_credit_a_shot_once_and_are_counted(self):
        report = grade([shot(1000, 1)], [award(1030, "MOD_PISTOL_BULLET"), award(1090, "MOD_PISTOL_BULLET"),
                                         award(1120, "MOD_RIFLE_BULLET", "death")])
        self.assertEqual((report.numerator, report.denominator), (1, 1))
        self.assertEqual(report.repeated_hits, 2)
        self.assertEqual(report.raw_awards, 3)

    def test_unrelated_award_outside_every_window_is_not_credited(self):
        report = grade([shot(1000, 1)], [award(1500, "MOD_PISTOL_BULLET"), award(900, "MOD_PISTOL_BULLET")])
        self.assertEqual((report.numerator, report.unrelated_awards), (0, 2))

    def test_non_bullet_explosive_award_is_unrelated_not_firearm_credit(self):
        report = grade([shot(1000, 1)], [award(1020, "MOD_EXPLOSIVE")])
        self.assertEqual((report.numerator, report.unrelated_awards), (0, 1))

    def test_award_matching_two_shots_is_ambiguous_and_zero_credit(self):
        # Two shots 30 ms apart; one award at 1100 falls inside both 150 ms windows.
        report = grade([shot(1000, 1), shot(1030, 2)], [award(1100, "MOD_PISTOL_BULLET")])
        self.assertEqual((report.numerator, report.denominator), (0, 2))
        self.assertEqual(report.ambiguous_shots, (1, 2))

    def test_unique_award_still_credits_when_a_neighbour_shot_is_clear(self):
        # The second shot is 400 ms later: only the first shot's window holds the award.
        report = grade([shot(1000, 1), shot(1400, 2)], [award(1060, "MOD_PISTOL_BULLET")])
        self.assertEqual((report.numerator, report.denominator), (1, 2))
        self.assertEqual(report.ambiguous_shots, ())

    def test_shot_from_another_match_epoch_is_not_in_the_denominator(self):
        report = grade([shot(1000, 1), shot(1000, 2, epoch=2)], [])
        self.assertEqual(report.denominator, 1)

    def test_knife_weapon_shots_are_excluded_from_the_denominator(self):
        report = grade([shot(1000, 1, weapon="knife_ballistic"), shot(2000, 2)], [])
        self.assertEqual(report.denominator, 1)

    def test_shots_outside_rounds_1_to_5_are_excluded(self):
        report = survival.grade_accuracy([shot(500, 1), shot(1500, 2), shot(2500, 3)],
                                         first_t=1000, last_t=2000, epoch=EPOCH)
        self.assertEqual(report.denominator, 1)

    def test_duplicate_shot_identifier_is_refused(self):
        with self.assertRaises(ValueError):
            grade([shot(1000, 1), shot(2000, 1)], [])


class AccuracyThresholdTests(unittest.TestCase):
    def test_nineteen_shots_never_pass_even_when_all_hit(self):
        shots, awards = hits_then_misses(19, 0)
        report = grade(shots, awards)
        self.assertEqual((report.numerator, report.denominator), (19, 19))
        self.assertEqual(report.verdict, "insufficient_shots")

    def test_exactly_forty_percent_of_twenty_passes(self):
        shots, awards = hits_then_misses(8, 12)
        report = grade(shots, awards)
        self.assertEqual((report.numerator, report.denominator), (8, 20))
        self.assertEqual(report.verdict, "pass")

    def test_just_under_forty_percent_fails(self):
        shots, awards = hits_then_misses(7, 13)
        self.assertEqual(grade(shots, awards).verdict, "fail")

    def test_ambiguous_shots_stay_in_the_denominator_and_fail_the_threshold(self):
        shots, awards = hits_then_misses(8, 12)
        ambiguous = [shot(90000 + i * 40, 100 + i) for i in range(2)]
        # One award inside two new shots 40 ms apart: both become ambiguous with zero credit.
        report = survival.grade_accuracy(shots + awards + ambiguous + [award(90060, "MOD_PISTOL_BULLET")],
                                         first_t=0, last_t=100000, epoch=EPOCH)
        self.assertEqual(report.denominator, 22)
        self.assertEqual(report.numerator, 8)
        self.assertEqual(report.ambiguous_shots, (100, 101))
        self.assertEqual(report.verdict, "fail")

    def test_missing_round_window_is_unattributable(self):
        report = survival.grade_accuracy([shot(1000, 1)], first_t=None, last_t=None, epoch=EPOCH)
        self.assertEqual(report.verdict, "unattributable")


def _ev(t, kind, **fields):
    return Event(float(t), kind, fields, f"fixture:{t}")


def _round(t, number, *, epoch=1, engine=None, t_field=True):
    """A ROUND_START line with the engine clock and match epoch the Grader requires."""
    body = f"round={number}"
    if t_field:
        body += f";t={t if engine is None else engine};epoch={epoch}"
    return _ev(t, "raw_log", line=f"BZ_EVENT|ROUND_START|{body}")


def _spawn(t, epoch=1):
    return _ev(t, "start", phase="spawn", fresh=True, epoch=str(epoch))


def _progress(through, start=1000, step=1000):
    return [_round(start + i * step, n) for i, n in enumerate(range(1, through + 1))]


class SurvivalVerdictTests(unittest.TestCase):
    def verdict(self, events, eligibility=ELIGIBLE):
        return survival.grade_survival(events, eligibility)

    def test_round_six_with_same_player_alive_passes(self):
        events = [_spawn(0)] + _progress(6, start=5000)
        verdict = self.verdict(events)
        self.assertEqual((verdict.outcome, verdict.last_round), ("pass", 6))
        self.assertEqual(verdict.t_ms, 10000)

    def test_round_five_only_then_timeout_does_not_pass(self):
        events = [_spawn(0)] + _progress(5, start=5000) + [_ev(40000, "timeout", reason="bridge")]
        verdict = self.verdict(events)
        self.assertEqual((verdict.outcome, verdict.last_round), ("timeout", 5))

    def test_death_followed_by_timeout_is_player_died(self):
        events = [_spawn(0)] + _progress(3, start=5000) + [
            _ev(9000, "death", player="0"), _ev(40000, "timeout", reason="bridge")]
        verdict = self.verdict(events)
        self.assertEqual(verdict.outcome, "player_died")

    def test_restart_across_a_recording_cannot_pass(self):
        events = [_spawn(0)] + _progress(6, start=5000) + [_spawn(20000)]
        self.assertEqual(self.verdict(events).outcome, "restart")

    def test_restart_before_round_six_is_restart_not_pass(self):
        events = [_spawn(0)] + _progress(3, start=5000) + [_spawn(9000)] + _progress(6, start=10000)
        self.assertEqual(self.verdict(events).outcome, "restart")

    def test_round_clock_going_backwards_is_restart(self):
        events = [_spawn(0), _round(5000, 1), _round(6000, 2), _round(7000, 1)]
        self.assertEqual(self.verdict(events).outcome, "restart")

    def test_skipped_round_is_missing_round_evidence(self):
        events = [_spawn(0), _round(5000, 1), _round(6000, 2), _round(7000, 4), _round(8000, 5), _round(9000, 6)]
        self.assertEqual(self.verdict(events).outcome, "missing_round_evidence")

    def test_no_round_one_witness_is_missing_round_evidence(self):
        events = [_spawn(0), _round(5000, 2)]
        self.assertEqual(self.verdict(events).outcome, "missing_round_evidence")

    def test_aided_or_unknown_settings_are_ineligible_even_with_round_six(self):
        events = [_spawn(0)] + _progress(6, start=5000)
        for reason in ("aided_movement_diagnostic", "assisted_settings", "unknown_settings"):
            with self.subTest(reason=reason):
                verdict = self.verdict(events, Eligibility(False, reason, ("attempt.json#settings",)))
                self.assertEqual(verdict.outcome, "ineligible")
                self.assertFalse(verdict.eligible)

    def test_game_over_before_round_six_fails(self):
        events = [_spawn(0)] + _progress(2, start=5000) + [
            _ev(7000, "raw_log", line="BZ_EVENT|END_GAME|map=nacht")]
        self.assertEqual(self.verdict(events).outcome, "game_over")

    def test_script_error_and_rig_failure_are_not_passes(self):
        base = [_spawn(0)] + _progress(2, start=5000)
        self.assertEqual(self.verdict(base + [_ev(7000, "script_error", message="bad syntax")]).outcome,
                         "game_assertion_failed")
        self.assertEqual(self.verdict(base + [_ev(7000, "rig", state="failed", reason="focus_lost")]).outcome,
                         "rig_failed")

    def test_round_without_engine_time_or_epoch_is_missing_evidence(self):
        events = [_spawn(0), _round(5000, 1, t_field=False), _round(6000, 2)]
        self.assertEqual(self.verdict(events).outcome, "missing_round_evidence")

    def test_spawn_without_epoch_is_missing_evidence(self):
        events = [_ev(0, "start", phase="spawn", fresh=True), _round(5000, 1)]
        self.assertEqual(self.verdict(events).outcome, "missing_round_evidence")

    def test_round_from_another_match_epoch_is_a_restart(self):
        events = [_spawn(0, epoch=1), _round(5000, 1, epoch=1), _round(6000, 2, epoch=2)]
        self.assertEqual(self.verdict(events).outcome, "restart")

    def test_engine_clock_regression_inside_one_epoch_is_a_restart(self):
        events = [_spawn(0), _round(5000, 1, engine=9000), _round(6000, 2, engine=8000)]
        self.assertEqual(self.verdict(events).outcome, "restart")

    def test_fault_after_round_six_still_blocks_the_pass(self):
        events = [_spawn(0)] + _progress(6, start=5000) + [_ev(12000, "rig", state="failed", reason="focus_lost")]
        self.assertEqual(self.verdict(events).outcome, "rig_failed")


def _player_spawn(t, epoch=1):
    """The first player spawn of a match, as the mod logs it with the match epoch (#289)."""
    return _ev(t, "raw_log", line=f"BZ_EVENT|PLAYER_SPAWN|t={t};epoch={epoch}")


class SpawnIdentityTests(unittest.TestCase):
    """Live spawn evidence has no epoch on its ``start`` row; the PLAYER_SPAWN line carries it."""

    def verdict(self, events):
        return survival.grade_survival(events, ELIGIBLE)

    def test_live_spawn_row_with_player_spawn_line_passes_round_six(self):
        events = [_ev(0, "start", phase="spawn", fresh=True), _player_spawn(100, epoch="abc-7")]
        events += [_round(5000 + i * 1000, n, epoch="abc-7") for i, n in enumerate(range(1, 7))]
        verdict = self.verdict(events)
        self.assertEqual((verdict.outcome, verdict.last_round), ("pass", 6))

    def test_round_from_another_match_than_the_spawn_is_a_restart(self):
        events = [_ev(0, "start", phase="spawn", fresh=True), _player_spawn(100, epoch="abc-7"),
                  _round(5000, 1, epoch="zzz-9")]
        self.assertEqual(self.verdict(events).outcome, "restart")

    def test_spawn_line_without_epoch_is_missing_evidence(self):
        events = [_ev(0, "start", phase="spawn", fresh=True),
                  _ev(100, "raw_log", line="BZ_EVENT|PLAYER_SPAWN|t=100"), _round(5000, 1)]
        self.assertEqual(self.verdict(events).outcome, "missing_round_evidence")

    def test_spawn_epoch_changing_within_the_match_is_a_restart(self):
        events = [_ev(0, "start", phase="spawn", fresh=True), _player_spawn(100, epoch="abc-7"),
                  _player_spawn(200, epoch="def-8"), _round(5000, 1, epoch="abc-7")]
        self.assertEqual(self.verdict(events).outcome, "restart")

    def test_round_line_with_spawn_only_in_the_future_is_missing_evidence(self):
        events = [_round(5000, 1, epoch="abc-7"), _ev(6000, "start", phase="spawn", fresh=True)]
        self.assertEqual(self.verdict(events).outcome, "missing_round_evidence")


class SurvivalAttemptTests(unittest.TestCase):
    def test_round_six_good_replay_from_disk(self):
        verdict = survival.grade_survival_attempt(FIXTURES / "round6_pass" / "attempt.json")
        self.assertEqual((verdict.outcome, verdict.last_round, verdict.t_ms), ("pass", 6, 6000.0))

    def test_missing_or_corrupt_attempt_is_rig_failed(self):
        verdict = survival.grade_survival_attempt(FIXTURES / "does-not-exist" / "attempt.json")
        self.assertEqual(verdict.outcome, "rig_failed")


def _input(t, action, edge):
    return _ev(t, "input", action=action, edge=edge)


def _sep(t, entity, distance, alive=True):
    return _ev(t, "separation", entity=entity, distance=distance, alive=alive)


def _kite(t, maneuver):
    return _ev(t, "kite", maneuver=maneuver)


class KiteSeparationWitnessTests(unittest.TestCase):
    """A bounded maneuver is witnessed only by walking input and a real separation gain."""

    def _retreat_events(self, *, before=40, after=120, rounds=(1, 2)):
        events = [_spawn(0)]
        for index, number in enumerate(rounds):
            base = 10000 * (index + 1)
            events.append(_round(base - 1000, number, engine=base - 1000))
            events += [_sep(base - 200, 7, before), _sep(base - 100, 7, before)]
            events += [_kite(base, "retreat"), _input(base + 20, "back", "down"),
                       _input(base + 600, "back", "up")]
            events += [_sep(base + 700, 7, after), _sep(base + 900, 7, after)]
        return events

    def test_walking_input_and_a_real_gain_witness_a_retreat(self):
        witnesses = survival.kite_witnesses(self._retreat_events(rounds=(3,)))
        self.assertEqual([(w.round, w.passed) for w in witnesses], [(3, True)])
        self.assertEqual(witnesses[0].gain, 80)

    def test_two_rounds_with_witnesses_pass_the_separation_objective(self):
        verdict = survival.kite_separation_verdict(self._retreat_events())
        self.assertEqual(verdict.outcome, "pass")
        self.assertEqual(verdict.rounds, (1, 2))

    def test_one_round_is_not_enough(self):
        verdict = survival.kite_separation_verdict(self._retreat_events(rounds=(4,)))
        self.assertEqual(verdict.outcome, "insufficient_rounds")

    def test_no_walking_input_means_no_witness(self):
        events = [e for e in self._retreat_events(rounds=(1, 2)) if e.kind != "input"]
        self.assertEqual(survival.kite_separation_verdict(events).outcome, "insufficient_rounds")

    def test_too_small_a_gain_is_refused(self):
        verdict = survival.kite_separation_verdict(self._retreat_events(before=40, after=60, rounds=(1, 2)))
        self.assertEqual(verdict.outcome, "insufficient_rounds")

    def test_death_of_the_tracked_zombie_invalidates_the_maneuver(self):
        events = self._retreat_events(rounds=(1, 2))
        events.append(_sep(10000 + 400, 7, 60, alive=False))
        self.assertEqual(survival.kite_separation_verdict(events).outcome, "insufficient_rounds")

    def test_two_candidate_zombies_are_ambiguous_and_refused(self):
        events = self._retreat_events(rounds=(1, 2))
        events += [_sep(10000 - 200, 9, 40), _sep(10000 - 100, 9, 40), _sep(10000 + 700, 9, 130),
                   _sep(10000 + 900, 9, 130)]
        self.assertEqual(survival.kite_separation_verdict(events).outcome, "insufficient_rounds")


class Take6CombatFixtureTests(unittest.TestCase):
    """Real COMBAT_SHOT / COMBAT_SCORE rows from a #252 recording, copied verbatim."""

    def setUp(self):
        self.rows = json.loads((FIXTURES / "take6_combat_events.json").read_text())

    def test_fixture_rows_are_the_recorded_events(self):
        kinds = {row["event_type"] for row in self.rows}
        self.assertEqual(kinds, {"COMBAT_SHOT", "COMBAT_SHOT_TARGET", "COMBAT_SCORE"})

    def test_take6_firearm_accuracy_from_raw_rows(self):
        # Literals read off the recorded rows by hand, not by the Grader:
        # 10 kar98k shots. Bullet awards land 0 ms after shots 4 (lethal, t=54550),
        # 6 (damage, t=225100) and 10 (lethal, t=233300). Two MOD_EXPLOSIVE rows at
        # t=230200 are unrelated to any firearm shot. Shot 9 and the others stay misses.
        report = survival.grade_accuracy(self.rows, first_t=0, last_t=10**9, epoch=1)
        self.assertEqual((report.numerator, report.denominator), (3, 10))
        self.assertEqual(report.ambiguous_shots, ())
        self.assertEqual((report.raw_awards, report.kills, report.unrelated_awards), (5, 3, 2))
        self.assertEqual(report.verdict, "insufficient_shots")
