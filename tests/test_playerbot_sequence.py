"""Offline replay of the integrated phase decision (#319 sequencing).

The live loop takes one decision per fresh rendered reading. These tests drive the same ``Sequence``
with a fake clock, the recorded rendered readings (takes 1-3) and the bot's own dispatched fire and
named movement edges. Fixtures hold only bot-side data: no engine pose, engine event or host-witnessed
shot. Anything marked CONSTRUCTED is assembled from recorded segments and labelled as such.
"""

import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from waw_harness import playerbot_retrace as retrace
from waw_harness import playerbot_station as station
from waw_harness import playerbot_sequence as seq_mod
from waw_harness.playerbot_sequence import Sequence, WALK_NAMES

FIXTURES = ROOT / "tests" / "fixtures" / "playerbot_sequence"
# Replay stand-ins for each live attempt's own duration (the loop, not the controller, ends an attempt).
ATTEMPT_REPLAY_S = {"retrace": 10.0, "recover": 14.0}


def load(name):
    return json.loads((FIXTURES / f"{name}_sequence.json").read_text())


def replay(data, *, readings=None, fires=None, moves=None, debit="default", until=None):
    """Feed the controller on one fake clock. Returns (sequence, decisions, station entries).

    A reading triggers one decision. The station ends the take, as it does live, so the replay stops there.
    """
    readings = data["readings"] if readings is None else readings
    fires = data["fires"] if fires is None else fires
    moves = data["walks"] if moves is None else moves
    debit = data["debit"] if debit == "default" else debit
    events = [(debit, 0, "debit", None)] if debit is not None else []
    events += [(t, 1, "fire", None) for t in fires]
    events += [(t, 1, "move", name) for t, name in moves]
    events += [(row[0], 2, "reading", row) for row in readings]
    events.sort(key=lambda event: (event[0], event[1]))
    sequence = Sequence(started=0.0)
    decisions, entries = [], 0
    for t, _, kind, payload in events:
        if until is not None and t > until:
            break
        if sequence.active is not None and t - sequence.active.started >= ATTEMPT_REPLAY_S[sequence.active.kind]:
            sequence.finish(t, "timeout")
        if kind == "debit":
            sequence.mark_debited(t)
        elif kind == "fire":
            sequence.note_fire(t)
        elif kind == "move":
            sequence.note_move(t, payload)
        else:
            sequence.on_reading(t, recognized=bool(payload[1]))
            if sequence.active is not None and sequence.loss is None:
                sequence.finish(t, "reacquired")
            action = sequence.next_action(t)
            if action.kind in ("retrace", "recover", "station"):
                decisions.append((round(t, 3), action.kind, action.trigger))
            if action.kind == "station":
                entries += 1
                sequence.finish(t, "opened")
                break
    return sequence, decisions, entries


def engaged_sequence(at=0.0):
    sequence = Sequence(started=0.0)
    sequence.mark_debited(0.0)
    sequence.on_reading(at, recognized=True)
    return sequence


def walks_all_four(sequence, at):
    for offset, name in enumerate(WALK_NAMES):
        sequence.note_move(at + .1 * offset, name)


class LossAndCoastRules(unittest.TestCase):
    def test_a_dropout_inside_the_coast_window_is_not_a_loss(self):
        sequence = engaged_sequence(1.0)
        sequence.on_reading(1.3, recognized=False)
        sequence.on_reading(1.5, recognized=True)
        self.assertIsNone(sequence.loss)
        self.assertEqual(sequence.losses, [])

    def test_a_loss_is_timestamped_at_its_first_unrecognised_reading(self):
        sequence = engaged_sequence(1.0)
        for at in (1.2, 1.4, 1.9):
            sequence.on_reading(at, recognized=False)
        self.assertEqual(sequence.loss.at, 1.2)

    def test_a_shot_during_a_pre_shot_loss_never_makes_that_loss_eligible(self):
        sequence = engaged_sequence(1.0)
        sequence.on_reading(1.2, recognized=False)
        sequence.on_reading(2.0, recognized=False)
        self.assertFalse(sequence.loss.eligible)
        sequence.note_fire(2.2)
        sequence.note_move(2.4, "retreat")
        sequence.on_reading(2.5, recognized=False)
        self.assertFalse(sequence.loss.eligible)

    def test_a_post_shot_loss_needs_named_movement_after_the_shot(self):
        still = engaged_sequence(1.0)
        still.note_fire(1.1)
        still.on_reading(1.3, recognized=False)
        still.on_reading(2.0, recognized=False)
        self.assertFalse(still.loss.eligible)

        moved = engaged_sequence(1.0)
        moved.note_fire(1.1)
        moved.note_move(1.2, "retreat")
        moved.on_reading(1.3, recognized=False)
        moved.on_reading(2.0, recognized=False)
        self.assertTrue(moved.loss.eligible)


class WalkDeferral(unittest.TestCase):
    def test_walks_wait_for_a_dispatched_fire_and_a_fresh_landmark(self):
        sequence = engaged_sequence(0.0)
        self.assertEqual(sequence.next_action(0.5).kind, "combat")
        sequence.note_fire(1.0)
        sequence.on_reading(1.1, recognized=True)
        self.assertEqual(sequence.next_action(1.1).kind, "walk")

    def test_no_walk_starts_without_a_fresh_landmark_even_after_a_fire(self):
        sequence = engaged_sequence(0.0)
        sequence.note_fire(1.0)
        sequence.on_reading(1.1, recognized=False)
        self.assertNotEqual(sequence.next_action(1.1).kind, "walk")

    def test_no_walk_starts_before_the_debit_and_a_sighting(self):
        sequence = Sequence(started=0.0)
        sequence.note_fire(1.0)
        sequence.on_reading(1.1, recognized=True)
        self.assertEqual(sequence.next_action(1.1).kind, "combat")


class StationGate(unittest.TestCase):
    def test_the_first_shot_alone_leaves_the_station_closed(self):
        sequence = engaged_sequence(0.0)
        sequence.note_fire(1.0)
        walks_all_four(sequence, 1.1)
        sequence.on_reading(1.2, recognized=True)
        self.assertNotEqual(sequence.next_action(1.2).kind, "station")
        self.assertEqual(sequence.station_block(1.2), "no_eligible_recovery")

    def test_station_opens_only_after_an_eligible_recovery_walk_coverage_and_a_sighting(self):
        sequence = engaged_sequence(0.0)
        sequence.note_fire(1.0)
        sequence.note_move(1.1, "retreat")
        sequence.on_reading(3.0, recognized=False)
        sequence.on_reading(4.0, recognized=False)
        self.assertEqual(sequence.next_action(4.0).kind, "recover")
        walks_all_four(sequence, 4.2)
        sequence.on_reading(5.0, recognized=True)  # the attempt's own reading returns the facade
        sequence.finish(5.0, "reacquired")
        self.assertEqual(sequence.station_block(5.0), None)
        self.assertEqual(sequence.next_action(5.0).kind, "station")

    def test_ordinary_combat_reacquiring_the_facade_does_not_open_the_station(self):
        sequence = engaged_sequence(0.0)
        sequence.note_fire(1.0)
        sequence.note_move(1.1, "retreat")
        sequence.on_reading(3.0, recognized=False)
        sequence.on_reading(4.0, recognized=False)
        walks_all_four(sequence, 4.2)
        sequence.on_reading(5.0, recognized=True)  # no attempt is running, so this is not a recovery
        self.assertEqual(sequence.station_block(5.0), "no_eligible_recovery")
        self.assertNotEqual(sequence.next_action(5.0).kind, "station")

    def test_a_sighting_older_than_the_freshness_bound_is_not_a_current_sighting(self):
        sequence = engaged_sequence(0.0)
        sequence.note_fire(1.0)
        sequence.note_move(1.1, "retreat")
        sequence.on_reading(3.0, recognized=False)
        sequence.on_reading(4.0, recognized=False)
        sequence.next_action(4.0)
        walks_all_four(sequence, 4.2)
        sequence.on_reading(5.0, recognized=True)
        sequence.finish(5.0, "reacquired")
        self.assertIsNone(sequence.station_block(5.2))
        self.assertNotEqual(sequence.next_action(6.0).kind, "station")
        self.assertEqual(sequence.station_block(6.0), "no_sighting")

    def test_a_recovery_attempt_that_cannot_finish_within_the_loss_budget_is_not_started(self):
        sequence = engaged_sequence(0.0)
        sequence.note_fire(1.0)
        sequence.note_move(1.1, "retreat")
        sequence.on_reading(2.0, recognized=False)
        self.assertEqual(sequence.next_action(2.0).kind, "recover")
        sequence.finish(3.0, "timeout")
        late = 2.0 + seq_mod.LOSS_BUDGET_S - seq_mod.ATTEMPT_MAX_S + .5
        sequence.on_reading(late, recognized=False)
        self.assertNotEqual(sequence.next_action(late).kind, "recover")

    def test_nothing_starts_that_cannot_finish_before_the_loop_ends(self):
        sequence = Sequence(started=0.0, end_at=100.0)
        sequence.mark_debited(0.0)
        sequence.on_reading(0.0, recognized=True)
        sequence.on_reading(1.0, recognized=False)
        sequence.on_reading(90.0, recognized=False)
        self.assertNotEqual(sequence.next_action(90.0).kind, "retrace")
        sequence.note_fire(91.0)
        sequence.note_move(91.1, "retreat")
        sequence.on_reading(92.0, recognized=False)
        self.assertNotEqual(sequence.next_action(92.0).kind, "recover")

    def test_missing_walk_coverage_keeps_the_station_closed_after_a_recovery(self):
        sequence = engaged_sequence(0.0)
        sequence.note_fire(1.0)
        sequence.note_move(1.1, "retreat")
        sequence.on_reading(3.0, recognized=False)
        sequence.on_reading(4.0, recognized=False)
        sequence.next_action(4.0)
        sequence.on_reading(5.0, recognized=True)
        sequence.finish(5.0, "reacquired")
        self.assertEqual(sequence.station_block(5.0), "walk_coverage")
        self.assertNotEqual(sequence.next_action(5.0).kind, "station")

    def test_no_shot_deadline_is_reported_as_unmet_and_never_opens_the_station(self):
        sequence = engaged_sequence(0.0)
        self.assertNotEqual(sequence.next_action(121.0).kind, "station")
        events = [entry for entry in sequence.log if entry["event"] == "shot_deadline"]
        self.assertEqual(len(events), 1)
        self.assertEqual((events[0]["phase"], events[0]["reason"], events[0]["unmet"]), ("shot", "no_shot_within_120s", True))

    def test_a_failed_station_entry_waits_before_it_retries(self):
        sequence = engaged_sequence(0.0)
        sequence.note_fire(1.0)
        sequence.note_move(1.1, "retreat")
        sequence.on_reading(3.0, recognized=False)
        sequence.on_reading(4.0, recognized=False)
        sequence.next_action(4.0)
        walks_all_four(sequence, 4.2)
        sequence.on_reading(5.0, recognized=True)
        sequence.finish(5.0, "reacquired")
        self.assertEqual(sequence.next_action(5.0).kind, "station")
        sequence.finish(5.1, "not_opened")
        sequence.on_reading(5.5, recognized=True)
        self.assertEqual(sequence.station_block(5.5), "retry_wait")
        later = 5.1 + seq_mod.STATION_RETRY_S + .1
        sequence.on_reading(later, recognized=True)
        self.assertEqual(sequence.next_action(later).kind, "station")
        self.assertEqual(sequence.station_entries, 2)


class BoundedRecovery(unittest.TestCase):
    def test_a_pre_shot_loss_gets_one_bounded_retrace_then_bounded_recovery_attempts(self):
        # Live take 1 (#319): combat turned the view off the facade before the first shot. The single retrace
        # restored only ~4 degrees and combat took over, so an unrecovered pre-shot loss blocked the take for
        # 160 s. A pre-shot loss therefore also gets the bounded attempts, but it still never opens the Station.
        sequence = engaged_sequence(0.0)
        sequence.on_reading(1.0, recognized=False)
        sequence.on_reading(2.0, recognized=False)
        action = sequence.next_action(2.0)
        self.assertEqual((action.kind, action.trigger), ("retrace", "pre_shot_loss"))
        sequence.finish(3.0, "replayed")
        sequence.on_reading(4.0, recognized=False)
        action = sequence.next_action(4.0)
        self.assertEqual((action.kind, action.trigger), ("recover", "pre_shot_loss"))
        sequence.finish(4.1, "timeout")
        sequence.on_reading(5.0, recognized=False)
        self.assertEqual(sequence.next_action(5.0).kind, "recover")
        sequence.finish(5.1, "timeout")
        sequence.on_reading(6.0, recognized=False)
        self.assertEqual(sequence.next_action(6.0).kind, "combat")
        self.assertEqual(sequence.loss.attempts, seq_mod.LOSS_ATTEMPTS)
        self.assertFalse(sequence.eligible_recovery)

    def test_a_pre_shot_recovery_closes_the_loss_but_never_makes_the_station_eligible(self):
        sequence = engaged_sequence(0.0)
        sequence.on_reading(1.0, recognized=False)
        sequence.on_reading(2.0, recognized=False)
        sequence.next_action(2.0)  # the pre-shot retrace
        sequence.finish(3.0, "replayed")
        sequence.on_reading(4.0, recognized=False)
        self.assertEqual(sequence.next_action(4.0).trigger, "pre_shot_loss")  # recovery attempt
        sequence.on_reading(4.5, recognized=True)  # the attempt's own strict return
        sequence.finish(4.6, "reacquired")
        self.assertIsNone(sequence.loss)
        self.assertFalse(sequence.eligible_recovery)
        # The shot now comes after the recovery. A post-shot loss must still be its own eligible loss.
        sequence.note_fire(5.0)
        walks_all_four(sequence, 5.1)
        sequence.on_reading(16.0, recognized=False)
        sequence.on_reading(17.0, recognized=False)
        action = sequence.next_action(17.0)
        self.assertEqual((action.kind, action.trigger), ("recover", "post_shot_loss"))
        self.assertTrue(sequence.loss.eligible)

    def test_post_shot_recovery_attempts_are_bounded_per_loss(self):
        sequence = engaged_sequence(0.0)
        sequence.note_fire(1.0)
        sequence.note_move(1.1, "retreat")
        sequence.on_reading(2.0, recognized=False)
        self.assertEqual(sequence.next_action(2.0).kind, "recover")
        sequence.finish(2.1, "timeout")
        sequence.on_reading(3.0, recognized=False)
        self.assertEqual(sequence.next_action(3.0).kind, "recover")
        sequence.finish(3.1, "timeout")
        sequence.on_reading(4.0, recognized=False)
        self.assertEqual(sequence.next_action(4.0).kind, "combat")
        self.assertEqual(sequence.loss.attempts, seq_mod.LOSS_ATTEMPTS)

    def test_a_pre_shot_reacquisition_does_not_start_the_post_shot_dwell(self):
        sequence = engaged_sequence(0.0)
        sequence.on_reading(1.0, recognized=False)
        sequence.on_reading(2.0, recognized=False)
        sequence.next_action(2.0)  # a pre-shot retrace is now active
        sequence.on_reading(2.5, recognized=True)
        sequence.finish(2.6, "reacquired")
        sequence.note_fire(3.0)
        sequence.note_move(3.1, "retreat")
        sequence.on_reading(3.2, recognized=False)
        sequence.on_reading(4.0, recognized=False)
        self.assertEqual(sequence.next_action(4.0).kind, "recover")

    def test_a_reacquisition_during_an_attempt_ends_it_before_the_next_decision(self):
        sequence = engaged_sequence(0.0)
        sequence.note_fire(1.0)
        sequence.note_move(1.1, "retreat")
        sequence.on_reading(2.0, recognized=False)
        self.assertEqual(sequence.next_action(2.0).kind, "recover")
        sequence.on_reading(2.4, recognized=True)  # the search's own reading, fed as the loop does
        self.assertIsNone(sequence.loss)
        sequence.finish(2.5, "reacquired")
        self.assertNotEqual(sequence.next_action(2.5).kind, "recover")

    def test_a_strict_return_closes_the_loss_as_recovered(self):
        sequence = engaged_sequence(0.0)
        sequence.note_fire(1.0)
        sequence.note_move(1.1, "retreat")
        sequence.on_reading(2.0, recognized=False)
        sequence.next_action(2.0)
        sequence.on_reading(2.5, recognized=True)
        self.assertIsNone(sequence.loss)
        self.assertEqual(sequence.losses[-1].closed, "reacquired")
        self.assertEqual(sequence.losses[-1].recovered_at, 2.5)


class TakeReplays(unittest.TestCase):
    def test_take1_shot_then_loss_then_return_is_one_eligible_recovery(self):
        sequence, decisions, _ = replay(load("take1"), until=60.0)
        losses = [loss for loss in sequence.losses if abs(loss.at - 51.4) < .2]
        self.assertEqual(len(losses), 1)
        self.assertTrue(losses[0].eligible)
        self.assertEqual(losses[0].closed, "reacquired")
        self.assertAlmostEqual(losses[0].recovered_at, 54.15, delta=.2)
        # The loss opens a recovery attempt at once. An earlier reacquisition must not hold it back.
        # The loss is stamped at 51.4 s and opens once the coast window has passed (about 0.5 s later).
        recover = [at for at, kind, trigger in decisions if kind == "recover" and trigger == "post_shot_loss"]
        self.assertTrue(recover and 51.4 <= recover[0] <= 52.5, decisions)

    def test_take1_close_frame_requests_use_before_the_one_bar_dropout(self):
        data = load("take1")
        # #319 take 1 at 73.7 s: height 0.479, centre 0.368, captured 0.1 s after the last forward piece.
        # The close facade reads on the wide cue, so the strict recognizer is not required for this frame.
        frame = [row for row in data["readings"] if row[2] is not None and row[3] is not None
                 and abs(row[2] - .368) < .002 and abs(row[3] - .479) < .002]
        self.assertTrue(frame, "take 1's close frame is in the recording")
        at, _, center, height, _ = frame[0]
        dropout = [row for row in data["readings"] if row[0] > at and (row[3] is None or row[3] < station.HEIGHT_GATE)]
        self.assertTrue(dropout and dropout[0][0] > at, "the one-bar dropout comes after the close frame")
        approach = station.StationApproach()
        self.assertEqual(approach.step(at, {"center": center, "relative_height": height, "captured": at - .1}),
                         ("use", None))

    def test_take2_visible_facade_and_completed_walks_at_39s_leave_combat_running(self):
        data = load("take2")
        sequence, decisions, entries = replay(data, fires=[], until=39.0)
        self.assertEqual(entries, 0)
        self.assertEqual([d for d in decisions if d[1] == "station"], [])
        self.assertIsNone(sequence.active)

    def test_take2_first_fire_alone_leaves_the_station_closed(self):
        sequence, decisions, entries = replay(load("take2"), until=110.0)
        self.assertEqual(entries, 0)
        self.assertNotIn("station", [kind for _, kind, _ in decisions])
        self.assertIn(sequence.station_block(110.0), ("no_eligible_recovery", "walk_coverage"))

    def test_take2_with_fire_withheld_past_120s_never_opens_the_station(self):
        data = load("take2")
        sequence, decisions, entries = replay(data, fires=[])
        self.assertEqual(entries, 0)
        self.assertNotIn("station", [kind for _, kind, _ in decisions])
        self.assertNotEqual(sequence.next_action(245.0).kind, "station")
        self.assertTrue(any(entry["event"] == "shot_deadline" and entry["unmet"] for entry in sequence.log))

    def test_take3_pre_shot_loss_selects_one_bounded_retrace(self):
        sequence, decisions, _ = replay(load("take3"), until=60.0)
        # A 0.65 s dropout at 26.9 s is longer than the coast window, so it is a pre-shot loss too. It
        # reacquires on the next reading. The loss at 39.3 s gets its single bounded retrace at 39.75 s.
        at_loss = [(at, trigger) for at, kind, trigger in decisions if kind == "retrace" and at >= 39.0]
        self.assertEqual(len(at_loss), 1)
        self.assertEqual(at_loss[0][1], "pre_shot_loss")
        self.assertTrue(39.2 <= at_loss[0][0] <= 41.0, at_loss)
        # After the retrace the unrecovered pre-shot loss gets only the bounded attempts, never a post-shot trigger.
        recovers = [d for d in decisions if d[1] == "recover"]
        self.assertTrue(all(d[2] == "pre_shot_loss" for d in recovers), recovers)
        self.assertLessEqual(len(recovers), seq_mod.LOSS_ATTEMPTS)

    def test_take3_later_fire_leaves_that_loss_ineligible_and_opens_no_station(self):
        sequence, decisions, entries = replay(load("take3"))
        self.assertEqual(entries, 0)
        self.assertEqual(len([d for d in decisions if d[1] == "retrace" and d[0] >= 39.0]), 1)
        loss = sequence.loss
        self.assertIsNotNone(loss)
        self.assertAlmostEqual(loss.at, 39.3, delta=.2)
        self.assertFalse(loss.eligible)
        # The shot lands inside the open loss (recorded at 89.5 s) and must not upgrade it.
        self.assertAlmostEqual(sequence.fires[0], 89.5, delta=.1)
        self.assertLess(loss.at, sequence.fires[0])

    def test_take3_retrace_replays_the_recorded_inverse_and_stops_on_reacquisition(self):
        data = load("take3")["retrace"]
        history = [(at, kind, tuple(arg) if isinstance(arg, list) else arg, dur)
                   for at, kind, arg, dur in data["history"]]
        schedule = retrace.replay_schedule(history)
        self.assertEqual(len(schedule), data["scheduled"])
        executed = [(kind, tuple(arg) if isinstance(arg, list) else arg) for kind, arg, _ in data["executed"]]
        self.assertEqual(executed, [(kind, arg) for _, kind, arg, _ in schedule[:len(executed)]])
        self.assertEqual(data["outcome"], "reacquired")
        self.assertLess(len(executed), data["scheduled"], "the replay stops early once the facade returns")


class ConstructedPositiveTransition(unittest.TestCase):
    """CONSTRUCTED: fire, then a fresh strict sighting, named movement, a new loss, a dispatched
    recovery movement and a strict return, assembled from take 1's recorded readings and walk edges.
    The three walk names take 1 did not dispatch after its shot are constructed pieces inside the
    recorded sighting. Everything else is recorded: the shot, the loss at 51.4 s and the return at 54.15 s."""

    def test_the_transition_opens_exactly_one_eligible_station_entry(self):
        data = load("take1")
        readings = [row for row in data["readings"] if row[0] >= 45.0]
        recorded_walks = [(t, name) for t, name in data["walks"] if 46.0 < t < 51.5]
        constructed = [(48.0, "strafe_left"), (48.5, "reposition"), (49.0, "reload_walk")]
        recovery_move = [(51.6, "strafe_right")]
        moves = recorded_walks + constructed + recovery_move
        sequence, decisions, entries = replay(data, readings=readings, fires=[46.299], moves=moves)
        self.assertEqual(entries, 1)
        station_at = [at for at, kind, _ in decisions if kind == "station"]
        self.assertEqual(len(station_at), 1)
        self.assertGreaterEqual(station_at[0], 54.1)
        losses = [loss for loss in sequence.losses if loss.eligible and abs(loss.at - 51.4) < .2]
        self.assertEqual(len(losses), 1)
        self.assertTrue(set(WALK_NAMES) <= {name for t, name in moves if t > 46.299})


class StationExitTakeTwo(unittest.TestCase):
    """Live take 2 (#319, 4b5109b): the Station opened at 727.3 s, 44 s into a 245 s window, and the
    loop ended there. The controller must not end the engagement with the Station: after one opened entry
    it never enters again and starts no retrace or recovery, while ordinary combat and walks run to the end."""

    def take_two_until_opened(self):
        # Timeline from take 2's sequence log, rebased to the loop start (s): debit 0, engaged 8.2,
        # post-shot eligible loss 27.7 with its recovery reacquiring at 30.4, Station begin 34.3 and open 44.0.
        sequence = engaged_sequence(0.0)
        sequence.mark_debited(0.0)
        sequence.note_fire(1.0)
        walks_all_four(sequence, 1.1)
        sequence.on_reading(2.0, recognized=False)
        self.assertEqual(sequence.next_action(2.0).trigger, "post_shot_loss")
        sequence.on_reading(4.0, recognized=True)
        sequence.finish(4.1, "reacquired")
        self.assertTrue(sequence.eligible_recovery)
        self.assertEqual(sequence.next_action(4.2).kind, "station")
        sequence.finish(12.0, "opened")
        return sequence

    def test_after_an_opened_station_the_sequence_never_enters_again(self):
        sequence = self.take_two_until_opened()
        for now in (12.5, 20.0, 60.0, 120.0, 200.0):
            self.assertNotIn(sequence.next_action(now).kind, ("station", "retrace", "recover"), now)

    def test_after_an_opened_station_a_later_loss_starts_no_recovery_or_retrace(self):
        sequence = self.take_two_until_opened()
        sequence.on_reading(30.0, recognized=False)
        sequence.on_reading(31.0, recognized=False)
        self.assertEqual(sequence.next_action(31.0).kind, "combat")
        self.assertEqual(sequence.loss.attempts, 0)

    def test_the_engagement_keeps_running_to_the_window_end_after_the_station(self):
        sequence = self.take_two_until_opened()
        kinds = {sequence.next_action(now).kind for now in (13.0, 40.0, 100.0, 180.0, 245.0)}
        self.assertTrue(kinds <= {"combat", "walk"}, kinds)
        self.assertIn("combat", kinds)

    def test_a_station_that_did_not_open_is_still_retried_by_the_budget(self):
        sequence = engaged_sequence(0.0)
        sequence.mark_debited(0.0)
        sequence.note_fire(1.0)
        walks_all_four(sequence, 1.1)
        sequence.on_reading(2.0, recognized=False)
        sequence.next_action(2.0)
        sequence.on_reading(4.0, recognized=True)
        sequence.finish(4.1, "reacquired")
        self.assertEqual(sequence.next_action(4.2).kind, "station")
        sequence.finish(12.0, "not_opened")
        self.assertFalse(sequence.station_done)


if __name__ == "__main__":
    unittest.main()
