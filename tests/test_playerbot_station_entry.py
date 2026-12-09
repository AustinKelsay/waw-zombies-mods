"""Offline contract for the Station entry gate, the persistent last-seen facade side, and the blind sweep.

Takes 4, 5 and 6 (#252) are replayed from their own rendered facade timelines and inputs. Guidance
comes only from the static facade in frames and the bot's own inputs. No station coordinate, engine
pose or pixel aim is used.
"""

import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from waw_harness import playerbot_station as station

FIXTURES = ROOT / "tests" / "fixtures" / "playerbot_station"
WIDTH = 1280


def timeline(name):
    return json.loads((FIXTURES / f"{name}_facade_timeline.json").read_text())


def center_of(bounds):
    return (bounds[0] + bounds[2]) / 2 / WIDTH


def losses(readings):
    """Visible-to-lost transitions that stay lost for more than 0.5 s: (last centre, time)."""
    out, last, was_visible = [], None, False
    for row in readings:
        if row["bounds"]:
            last = (center_of(row["bounds"]), row["at"])
            was_visible = True
            continue
        if was_visible and last is not None and row["at"] - last[1] > 0.5:
            out.append(last)
            was_visible = False
    return out


def old_search_maneuver(center):
    """The take 4-6 visible-facade rule: right whenever the facade is right of the left 24.5% of the frame."""
    return "reacquire_right" if center > .245 else "reacquire"


class TurnRuleTests(unittest.TestCase):
    def test_a_facade_left_of_centre_is_turned_back_into_the_centre(self):
        self.assertEqual(station.turn_toward(.30), "reacquire")
        self.assertEqual(station.turn_toward(.49), "reacquire")
        self.assertEqual(station.turn_toward(.51), "reacquire_right")
        self.assertEqual(station.turn_toward(.70), "reacquire_right")

    def test_the_old_search_rule_turned_away_from_a_left_side_facade(self):
        # The defect: a facade at 0.30 was turned right, which moves it further left and out of view.
        self.assertEqual(old_search_maneuver(.30), "reacquire_right")
        self.assertNotEqual(station.turn_toward(.30), old_search_maneuver(.30))


class FacadeMemoryTests(unittest.TestCase):
    def test_unknown_until_the_facade_is_seen(self):
        memory = station.FacadeMemory()
        self.assertIsNone(memory.side())
        self.assertIsNone(memory.last_seen_at)

    def test_the_last_seen_side_survives_later_losses(self):
        memory = station.FacadeMemory()
        memory.observe(1.0, .41)
        self.assertEqual(memory.side(), "reacquire")
        memory.observe(9.0, .62)
        self.assertEqual(memory.side(), "reacquire_right")
        self.assertEqual(memory.last_seen_at, 9.0)


class SweepTests(unittest.TestCase):
    def test_the_blind_sweep_starts_toward_the_last_seen_side_then_reverses(self):
        memory = station.FacadeMemory()
        memory.observe(0.0, .40)
        self.assertEqual(station.sweep_maneuver(memory, 1.0), "reacquire")
        self.assertEqual(station.sweep_maneuver(memory, 8.0), "reacquire_right")

    def test_without_a_sighting_the_sweep_keeps_the_original_order(self):
        memory = station.FacadeMemory()
        self.assertEqual(station.sweep_maneuver(memory, 1.0), "reacquire_right")
        self.assertEqual(station.sweep_maneuver(memory, 8.0), "reacquire")


class EntryGateTests(unittest.TestCase):
    def test_entry_needs_a_fresh_detection_not_a_timer(self):
        self.assertFalse(station.station_entry_due(now=500.0, detected=False, walked=True, attempts=0, not_before=0))
        self.assertTrue(station.station_entry_due(now=500.0, detected=True, walked=True, attempts=0, not_before=0))

    def test_entry_still_needs_the_walk_coverage_and_the_attempt_budget(self):
        self.assertFalse(station.station_entry_due(now=5.0, detected=True, walked=False, attempts=0, not_before=0))
        self.assertFalse(station.station_entry_due(now=5.0, detected=True, walked=True, attempts=3, not_before=0))
        self.assertFalse(station.station_entry_due(now=5.0, detected=True, walked=True, attempts=0, not_before=9.0))


class PersistentStateTests(unittest.TestCase):
    def test_a_fresh_controller_turns_toward_the_remembered_side_during_a_loss(self):
        memory = station.FacadeMemory()
        memory.observe(0.0, .40)
        # The controller is recreated on every station entry; the memory keeps the side.
        approach = station.StationApproach(memory=memory)
        self.assertEqual(approach.step(10.0, None), ("turn", "reacquire"))

    def test_without_the_memory_a_fresh_controller_has_no_side(self):
        approach = station.StationApproach()
        self.assertEqual(approach.step(10.0, None), ("turn", "reacquire_right"))


class TakeReplayTests(unittest.TestCase):
    def test_losses_were_mostly_on_the_left_side_and_the_old_sweep_turned_away_from_them(self):
        # Measured on the fixtures: take 4 11 of 12 left, take 5 7 of 9, take 6 3 of 4 (21 of 25 overall).
        left_total = total = old_wrong = 0
        for name in ("take4", "take5", "take6"):
            ls = losses(timeline(name)["readings"])
            left = [c for c, _ in ls if c < .5]
            left_total += len(left)
            total += len(ls)
            # The old rule turned right for a left-side facade only when it sat in the 24.5-50% band.
            wrong = [c for c in left if old_search_maneuver(c) != "reacquire"]
            old_wrong += len(wrong)
            self.assertEqual(len(wrong), sum(1 for c in left if c >= .245), name)
        self.assertEqual((left_total, total), (21, 25))
        self.assertEqual(old_wrong, 21 - sum(1 for name in ("take4", "take5", "take6")
                                              for c, _ in losses(timeline(name)["readings"]) if c < .245))

    def test_every_recorded_loss_now_sweeps_back_toward_its_side(self):
        for name in ("take4", "take5", "take6"):
            with self.subTest(take=name):
                mismatches = 0
                for c, at in losses(timeline(name)["readings"]):
                    replay = station.FacadeMemory()
                    replay.observe(at, c)
                    if station.sweep_maneuver(replay, 1.0) != station.turn_toward(c):
                        mismatches += 1
                self.assertEqual(mismatches, 0)

    def test_take6_station_window_waits_for_detection_instead_of_spinning_right(self):
        data = timeline("take6")
        start, end = data["station_window"]
        window = [r for r in data["readings"] if start <= r["at"] <= end]
        self.assertGreater(len(window), 600)
        self.assertEqual(sum(1 for r in window if r["bounds"]), 0, "take 6 had no facade in its station window")
        memory = station.FacadeMemory()
        for row in data["readings"]:
            if row["at"] >= start:
                break
            if row["bounds"]:
                memory.observe(row["at"], center_of(row["bounds"]))
        self.assertIsNotNone(memory.side(), "a sighting before the window is remembered")
        entered = [r["at"] for r in window if station.station_entry_due(
            now=r["at"], detected=bool(r["bounds"]), walked=True, attempts=0, not_before=0)]
        self.assertEqual(entered, [], "the Station approach must not start without a fresh detection")

    def test_take6_window_remembers_the_side_so_its_first_loss_turn_is_back_toward_it(self):
        data = timeline("take6")
        start, _ = data["station_window"]
        memory = station.FacadeMemory()
        for row in data["readings"]:
            if row["at"] >= start:
                break
            if row["bounds"]:
                memory.observe(row["at"], center_of(row["bounds"]))
        approach = station.StationApproach(memory=memory)
        first = approach.step(start, None)
        self.assertEqual(first, ("turn", memory.side()))


if __name__ == "__main__":
    unittest.main()


class TestCloseFacadeAndSettleLag(unittest.TestCase):
    """#319 take 1: the facade reached the Use distance while the post-step settle window held every reading.

    Take 1 (ed13c10, 14.35 s): height 0.479 and centre 0.368 in the wide band, captured 0.1 s after
    the last forward piece. The old rule held it (settle), then the facade dropped to one bar and the
    approach turned away for the rest of its budget. No Use was ever dispatched.
    """

    def test_a_close_facade_off_centre_presses_use_inside_the_settle_window(self):
        approach = station.StationApproach()
        self.assertEqual(approach.step(0.0, {"center": .50, "relative_height": .30, "captured": 0.0}),
                         ("forward", station.PIECE_S))
        # Captured after the piece ended but before the settle lag clears: the take-1 reading.
        close = {"center": .368, "relative_height": .479, "captured": .30}
        self.assertEqual(approach.step(.30, close), ("use", None))

    def test_a_far_facade_off_centre_still_turns_back_toward_the_centre(self):
        approach = station.StationApproach()
        self.assertEqual(approach.step(0.0, {"center": .368, "relative_height": .30, "captured": 0.0}),
                         ("turn", "reacquire"))

    def test_the_close_wide_band_is_not_the_centring_band(self):
        self.assertLess(station.CLOSE_CENTER_LOW, station.CENTER_LOW)
        self.assertGreater(station.CLOSE_CENTER_HIGH, station.CENTER_HIGH)


class TestTurnBurstCoversTheReacquireRamp(unittest.TestCase):
    """#319 take 2: a 0.4 s turn burst sent only the ramp's first 28 counts, then 0.45 s of settle.

    That was about 27 counts/s against a ~100/s envelope, so a facade at centre 0.24 took about 20 s to
    reach the forward band and the Station budget ended first. A burst that covers the whole named
    reacquire plan (eight slots over 0.8 s) sends most of the arc in one lag-aware step.
    """

    def test_a_turn_burst_covers_every_slot_of_the_reacquire_plan(self):
        from waw_harness.playerbot_motion import maneuver_plan
        last_slot_ms = max(offset for offset, op, _ in maneuver_plan("reacquire") if op == "move_relative")
        self.assertGreaterEqual(station.TURN_BURST_S * 1000, last_slot_ms)

    def test_a_turn_burst_sends_at_least_fifty_counts(self):
        from waw_harness.playerbot_motion import maneuver_plan
        counts = sum(abs(value[0]) for offset, op, value in maneuver_plan("reacquire")
                     if op == "move_relative" and offset < station.TURN_BURST_S * 1000)
        self.assertGreaterEqual(counts, 50)


class TestStationEntryNeedsAShotOrABoundedWait(unittest.TestCase):
    """#319 take 2 entered the Station before any shot, so no post-shot displacement could be measured."""

    def test_entry_waits_for_a_shot_when_the_gate_is_given_one(self):
        base = dict(now=50., detected=True, walked=True, attempts=0, not_before=0.)
        self.assertFalse(station.station_entry_due(**base, shot=False))
        self.assertTrue(station.station_entry_due(**base, shot=True))

    def test_the_shot_gate_defaults_open_for_existing_callers(self):
        self.assertTrue(station.station_entry_due(now=50., detected=True, walked=True, attempts=0, not_before=0.))
