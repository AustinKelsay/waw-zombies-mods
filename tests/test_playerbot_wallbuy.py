"""Stop-then-certify wall purchase for the guided Player Bot (#252/#253 overshoot fix).

The timings below are copied from the attempt-6 artifacts
(``252-spawnbuy-20261207/attempt-6``: ``input_log.json`` and ``shop.json``), where the
bot pressed F from a frame captured 0.27 ms after its last ``w`` key-up and the stock
purchase never charged.
"""
import sys
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from waw_harness.playerbot_wallbuy import (  # noqa: E402
    BACK_PIECE_S, BACK_PIECES, DEBIT_SETTLE_MAX_S, FORWARD_PIECE_S, FRAME_LAG_S, TAP_HOLD_S, WALL_PRESSES, WALL_RETRIES,
    DebitSettle, WallHoldScene, await_debit, buy_wall, debit_confirmed, last_movement_edge,
)

# attempt-6 input_log.json tail, verbatim (monotonic seconds, action, detail).
ATTEMPT6_LOG = [
    (1557931.021345354, "key_up", "w"),
    (1557931.025667125, "key_down", "w"),
    (1557931.207940615, "key_up", "w"),        # last movement edge: the bot stops here
    (1557931.272272725, "focus", "37748746"),
    (1557931.272291742, "key_down", "f"),      # F, 64 ms after the stop
]
ATTEMPT6_LAST_EDGE = 1557931.207940615
ATTEMPT6_PRESS_FRAME = 1557931.208208178       # the stale press-check frame (+0.27 ms after the edge)
ATTEMPT6_DECISION_FRAME = 1557931.1998224258   # the frame whose reading decided "use"
FPS = 20


class Rig:
    """A 20 fps capture on a fake monotonic clock; back-ups are real input-log edges.

    ``label_at(t, backups)`` says what the prompt reader makes of the frame captured at
    ``t`` after ``backups`` back-ups have been dispatched, so the rendered scene follows
    the bot's own movement rather than a fixed script.
    """

    def __init__(self, label_at, log, *, start, max_frames=400):
        self.label_at = label_at
        self.log = log
        self.now = start
        self.max_frames = max_frames
        self.served = 0
        self.backups = 0
        self.pressed = []

    def next_frame(self):
        if self.served >= self.max_frames:
            return None
        self.served += 1
        self.now += 1 / FPS
        return SimpleNamespace(t_mono=self.now, label=self.label_at(self.now, self.backups))

    @staticmethod
    def read_prompt(frame):
        return frame.label

    def back_up(self):
        self.backups += 1
        t = self.now + .05
        for _ in range(BACK_PIECES):
            self.log.append((t, "key_down", "s"))
            t += BACK_PIECE_S
            self.log.append((t, "key_up", "s"))
            t += .05
        self.now = t

    def press(self, frame):
        self.pressed.append(frame)
        return True

    def buy(self, expected="kar98k:gun"):
        return buy_wall(expected, next_frame=self.next_frame, log=self.log, read_prompt=self.read_prompt,
                        press=self.press, back_up=self.back_up)


def stopped_at_attempt6():
    return list(ATTEMPT6_LOG), ATTEMPT6_LAST_EDGE - .3


class LastMovementEdgeTests(unittest.TestCase):
    def test_the_stop_is_the_last_w_key_up_not_the_later_focus_or_use(self):
        self.assertEqual(last_movement_edge(ATTEMPT6_LOG), ATTEMPT6_LAST_EDGE)

    def test_look_packets_count_as_movement_and_no_movement_means_no_edge(self):
        log = [(10.0, "key_up", "w"), (10.5, "move_relative", "3,0"), (11.0, "key_down", "f")]
        self.assertEqual(last_movement_edge(log), 10.5)
        self.assertIsNone(last_movement_edge([(1.0, "focus", "1"), (2.0, "key_down", "f")]))


class StaleFrameTests(unittest.TestCase):
    def test_attempt6_press_frame_captured_just_after_the_stop_is_not_certified(self):
        # Attempt 6 pressed from this frame. It shows the prompt, but its picture still
        # reflects the walk that ended 0.27 ms before its capture (display lag ~0.4 s).
        self.assertLess(ATTEMPT6_PRESS_FRAME - ATTEMPT6_LAST_EDGE, FRAME_LAG_S)
        log, start = stopped_at_attempt6()
        rig = Rig(lambda t, b: "kar98k:gun", log, start=start)
        result = rig.buy()
        self.assertEqual(result.outcome, "pressed")
        self.assertEqual(len(rig.pressed), 1)
        self.assertGreaterEqual(rig.pressed[0].t_mono, ATTEMPT6_LAST_EDGE + FRAME_LAG_S)
        self.assertGreater(rig.pressed[0].t_mono, ATTEMPT6_PRESS_FRAME)
        self.assertEqual(rig.backups, 0)

    def test_a_frame_captured_before_the_stop_settles_is_never_pressed_from(self):
        log, _ = stopped_at_attempt6()
        # Only frames captured inside the lag window: every one reads the prompt, none may press.
        rig = Rig(lambda t, b: "kar98k:gun", log, start=ATTEMPT6_DECISION_FRAME - .2, max_frames=3)
        result = rig.buy()
        self.assertEqual(result.outcome, "no_post_stop_frame")
        self.assertEqual(rig.pressed, [])
        self.assertEqual(rig.backups, 0)


class OvershootTests(unittest.TestCase):
    def test_prompt_gone_after_the_stop_backs_up_then_presses_on_a_later_certified_frame(self):
        log, start = stopped_at_attempt6()
        rig = Rig(lambda t, b: "kar98k:gun" if b >= 1 else "none", log, start=start)
        result = rig.buy()
        self.assertEqual(result.outcome, "pressed")
        self.assertEqual(rig.backups, 1)
        self.assertEqual(len(rig.pressed), 1)
        # The back-up edges are movement: the second certificate waits for their own lag.
        last_back_edge = [e for e in log if e[1] == "key_up" and e[2] == "s"][-1][0]
        self.assertGreaterEqual(rig.pressed[0].t_mono, last_back_edge + FRAME_LAG_S)

    def test_a_prompt_that_never_returns_gives_up_after_bounded_back_ups_without_pressing(self):
        log, start = stopped_at_attempt6()
        rig = Rig(lambda t, b: "none", log, start=start)
        result = rig.buy()
        self.assertEqual(result.outcome, "prompt_lost")
        self.assertEqual(rig.pressed, [])
        self.assertEqual(rig.backups, WALL_RETRIES - 1)  # bounded: a finite number of back-ups
        self.assertLess(rig.served, rig.max_frames)      # and the frame loop itself terminates

    def test_unreadable_post_stop_frames_are_not_treated_as_gone_and_do_not_back_up(self):
        log, start = stopped_at_attempt6()
        readable_from = ATTEMPT6_LAST_EDGE + FRAME_LAG_S + .15
        rig = Rig(lambda t, b: None if t < readable_from else "kar98k:gun", log, start=start)
        result = rig.buy()
        self.assertEqual(result.outcome, "pressed")
        self.assertEqual(rig.backups, 0)

    def test_an_exhausted_frame_source_ends_the_purchase_instead_of_waiting_forever(self):
        log, start = stopped_at_attempt6()
        rig = Rig(lambda t, b: "kar98k:gun", log, start=start, max_frames=0)
        result = rig.buy()
        self.assertEqual((result.outcome, rig.pressed), ("no_post_stop_frame", []))


class TapAndRepressTests(unittest.TestCase):
    """The wall purchase is a short tap, and a re-press needs its own fresh, OCR-confirmed prompt (#289 item 4)."""

    def scripted(self, labels, taps, debit_absent=lambda frame: True):
        """buy_wall over scripted frames: ``labels`` per frame, ``taps`` the HUD confirmation per tap.

        ``debit_absent`` is the certified evidence that the score still reads the pre-press balance (True: nothing was
        charged, so a re-press is allowed); pass None to model a shop that cannot show it."""
        frames = iter(SimpleNamespace(t_mono=10.0 + i * .1, label=label) for i, label in enumerate(labels))
        tapped, backups = [], []
        tap_results = iter(taps)

        def press(frame):
            tapped.append(frame.t_mono)
            return next(tap_results)

        result = buy_wall("kar98k:gun", next_frame=lambda: next(frames, None), log=[],
                          read_prompt=lambda frame: frame.label, press=press,
                          back_up=lambda: backups.append(1), debit_absent=debit_absent)
        return result, tapped, backups

    def test_a_tap_is_short_and_the_debit_is_polled_after_it(self):
        self.assertEqual(TAP_HOLD_S, .35)
        self.assertGreater(DEBIT_SETTLE_MAX_S, TAP_HOLD_S)

    def test_a_confirmed_first_tap_is_the_only_press(self):
        result, tapped, _ = self.scripted(["kar98k:gun"], [True])
        self.assertEqual(result.outcome, "pressed")
        self.assertEqual(len(tapped), 1)

    def test_an_unconfirmed_tap_represses_only_on_a_fresh_confirmed_prompt(self):
        result, tapped, _ = self.scripted(["kar98k:gun", "kar98k:gun", "kar98k:gun"], [False, False, True])
        self.assertEqual(result.outcome, "pressed")
        self.assertEqual(len(tapped), 3)
        self.assertLess(tapped[0], tapped[1])  # each re-press follows a newer frame

    def test_an_unconfirmed_tap_is_not_repressed_without_evidence_the_debit_is_absent(self):
        # Take 15: the -200 landed after the poll window. Without the certified score showing no debit, a re-press
        # could buy the same gun twice, so the purchase stops unconfirmed after one tap.
        result, tapped, _ = self.scripted(["kar98k:gun", "kar98k:gun"], [False, True], debit_absent=None)
        self.assertEqual((result.outcome, len(tapped)), ("unconfirmed", 1))
        self.assertEqual(result.trace[-1].get("repress_blocked"), "debit_not_shown_absent")

    def test_a_late_debit_blocks_the_repress_even_when_the_prompt_still_reads(self):
        # The score certified on the re-press frame reads the debit (300, not the pre-press 500): no second tap.
        result, tapped, _ = self.scripted(["kar98k:gun", "kar98k:gun"], [False, True],
                                          debit_absent=lambda frame: False)
        self.assertEqual((result.outcome, len(tapped)), ("unconfirmed", 1))

    def test_no_re_press_without_the_prompt_on_a_fresh_frame(self):
        result, tapped, backups = self.scripted(["kar98k:gun", "none", "none", "none"], [False])
        self.assertEqual(len(tapped), 1)            # never a second tap on an unread or missing prompt
        self.assertEqual(result.outcome, "prompt_lost")
        self.assertEqual(len(backups), 1)           # round 2 backs up; the last round ends the purchase, no back-up

    def test_re_presses_are_bounded_then_the_purchase_is_unconfirmed(self):
        result, tapped, _ = self.scripted(["kar98k:gun"] * (WALL_PRESSES + 2), [False] * (WALL_PRESSES + 2))
        self.assertEqual(result.outcome, "unconfirmed")
        self.assertEqual(len(tapped), WALL_PRESSES)


class ConstantsTests(unittest.TestCase):
    def test_the_approach_step_is_short_enough_to_stop_within_one_piece(self):
        # A blocking 0.18 s step carried attempt 6 past the zone; pieces end the walk promptly.
        self.assertLessEqual(FORWARD_PIECE_S, .08)

    def test_the_back_up_is_bounded_and_retries_are_finite(self):
        self.assertGreaterEqual(WALL_RETRIES, 2)
        self.assertLessEqual(WALL_RETRIES, 4)
        self.assertLessEqual(BACK_PIECES * BACK_PIECE_S, .5)


class HudConfirmationTests(unittest.TestCase):
    """The rendered -200 debit on a frame after the press confirms the Kar98k buy by itself (#253).

    The weapon band is not read for the decision: the name band is unreliable on the
    wall scenery, and the engine's weapon list is recorded only as private evidence.
    """

    def test_the_debit_on_a_later_frame_confirms_the_purchase(self):
        # The live diagnostic's outcome: 500 -> 300, with no band reading at all.
        self.assertTrue(debit_confirmed({"visible_score": 300}, before=500, price=200,
                                        frame_t=12.0, since=11.0))
        # A band that reads colt, or is unreadable, does not matter to the decision.
        for equipped in ("colt", None):
            with self.subTest(equipped=equipped):
                self.assertTrue(debit_confirmed({"visible_score": 300, "equipped": equipped},
                                                before=500, price=200, frame_t=12.0, since=11.0))

    def test_no_exact_debit_is_not_confirmed(self):
        cases = [
            {"visible_score": 500},                       # no debit (attempt 6)
            {"visible_score": 290},                       # a different spend, not the wall price
            {"visible_score": None},                      # score unreadable
        ]
        for labels in cases:
            with self.subTest(labels=labels):
                self.assertFalse(debit_confirmed(labels, before=500, price=200,
                                                 frame_t=12.0, since=11.0))

    def test_a_frame_captured_before_the_press_never_confirms_it(self):
        self.assertFalse(debit_confirmed({"visible_score": 300}, before=500, price=200,
                                         frame_t=11.0, since=11.0))


class WallHoldSceneTests(unittest.TestCase):
    """The scene timeline keeps its 10 Hz cadence across the blocking wall hold (#253)."""

    def test_a_two_second_hold_records_the_scene_without_a_gap(self):
        from collections import namedtuple
        from waw_harness.playerbot_scene import SceneReader, SceneReading
        from waw_harness.playerbot_wallbuy import WallHoldScene

        Frame = namedtuple("Frame", "t_mono width height channels pixels")
        # A deterministic fake frame source at 20 Hz, like the capture pipe.
        clock = {"t": 0.}

        def next_frame():
            time.sleep(.05)
            clock["t"] = time.monotonic()
            return Frame(clock["t"], 2, 2, 3, b"\0" * 12)

        def analyze(frame):
            # A reading per frame with the score still at 500: the debit never arrives in this hold.
            return SceneReading(frame.t_mono, {"recognized": False}, {"recognized": False}, None,
                                {"visible_score": 500})

        reader = SceneReader(analyze)
        scene = []
        hold = WallHoldScene(reader, scene)
        since = time.monotonic()
        held = None
        settle = DebitSettle(before=500, price=200, since=since)
        try:
            while time.monotonic() < since + 2.0:
                if hold.poll(next_frame, settle=settle, read_score=lambda f: 500) is not None:
                    held = True
                    break
                time.sleep(.05)  # hold_until's poll interval
        finally:
            reader.close()
        self.assertIsNone(held)
        gaps = [(a["at"], b["at"]) for a, b in zip(scene, scene[1:]) if b["at"] - a["at"] >= .5]
        self.assertEqual(gaps, [])
        self.assertGreaterEqual(len(scene), 15)  # about 10 readings per second over the 2 s hold

    def test_the_certification_frames_before_the_hold_keep_the_scene_timeline_too(self):
        from collections import namedtuple
        from waw_harness.playerbot_scene import SceneReader, SceneReading
        from waw_harness.playerbot_wallbuy import WallHoldScene

        Frame = namedtuple("Frame", "t_mono width height channels pixels")

        def next_frame():
            time.sleep(.05)
            return Frame(time.monotonic(), 2, 2, 3, b"\0" * 12)

        def analyze(frame):
            return SceneReading(frame.t_mono, {"recognized": False}, {"recognized": False}, None,
                                {"visible_score": 500})

        reader = SceneReader(analyze)
        scene = []
        wall = WallHoldScene(reader, scene, phase="wall_buy")
        try:
            end = time.monotonic() + 2.0
            while time.monotonic() < end:
                wall.frame(next_frame)  # certification and back-up frames, not a hold poll
        finally:
            reader.close()
        gaps = [(a["at"], b["at"]) for a, b in zip(scene, scene[1:]) if b["at"] - a["at"] >= .5]
        self.assertEqual(gaps, [])
        self.assertTrue(all(entry["phase"] == "wall_buy" for entry in scene))

    def test_the_debit_confirms_the_hold_and_the_frame_is_kept(self):
        from collections import namedtuple
        from waw_harness.playerbot_scene import SceneReader, SceneReading
        from waw_harness.playerbot_wallbuy import WallHoldScene

        Frame = namedtuple("Frame", "t_mono width height channels pixels")
        score = {"value": 500}

        def next_frame():
            time.sleep(.05)
            if time.monotonic() > since + .3:
                score["value"] = 300
            return Frame(time.monotonic(), 2, 2, 3, b"\0" * 12)

        def analyze(frame):
            return SceneReading(frame.t_mono, {"recognized": False}, {"recognized": False}, None,
                                {"visible_score": score["value"]})

        reader = SceneReader(analyze)
        scene = []
        hold = WallHoldScene(reader, scene)
        since = time.monotonic()
        settle = DebitSettle(before=500, price=200, since=since)
        try:
            confirmed = None
            while time.monotonic() < since + 2.0 and confirmed is None:
                confirmed = hold.poll(next_frame, settle=settle, read_score=lambda f: score["value"])
                time.sleep(.05)
        finally:
            reader.close()
        self.assertIsNotNone(confirmed)
        self.assertIs(hold.confirmed, confirmed)


class TakeFifteenDebitReplay(unittest.TestCase):
    """Take 15 (289-day-d9/take15, integration.mp4 read with the repo's score OCR): the -200 counted down over ~2 s.

    Clip time is aligned on the tap: the input log's key_down f is clip 12.27 s, released 0.38 s later. The rendered
    score read 500 through 12.0 s, then 5461 and 5347 (OCR over the red bar), 318, 310, 304 and exactly 300 from
    14.4 s. The old 1.5 s poll window closed at 14.15 s, so the purchase was never confirmed. The replay drives the
    real await_debit loop over those readings on a fake clock at 20 fps. It does not model OCR latency; certified
    reads are tested against real threads in test_playerbot_ocr_worker.
    """

    KEY_DOWN = 12.27
    RELEASE = KEY_DOWN + .38
    # (clip time from which the score reads this value, the rendered value)
    TIMELINE = [(0.0, 500), (12.4, 5461), (12.8, 5347), (13.2, 318), (13.6, 310), (14.0, 304), (14.4, 300)]

    class StubReader:
        """The scene reader's offer and newest, with no completed readings (this replay reads the score only)."""

        def offer(self, frame):
            pass

        def latest(self, now=None):
            return None

        def newest(self):
            return None

    def score_at(self, t):
        value = None
        for start, reading in self.TIMELINE:
            if t >= start:
                value = reading
        return value

    def replay(self, window_s):
        origin = 100.0  # clip time zero on the fake monotonic clock: every time below is clip seconds + origin
        clock = {"t": origin + self.RELEASE}  # the poll starts at the tap's release (hold_use returns there)
        scene = WallHoldScene(self.StubReader(), [], phase="wall_buy")

        def next_frame():
            clock["t"] += .05  # 20 fps: each frame is captured a frame period after the last
            return SimpleNamespace(t_mono=clock["t"], label=None)

        def read_score(frame):
            return self.score_at(frame.t_mono - origin)

        settle = await_debit(scene, next_frame, until=origin + self.KEY_DOWN + window_s, before=500, price=200,
                             since=origin + self.KEY_DOWN, read_score=read_score, clock=lambda: clock["t"])
        return settle, scene, origin

    def test_the_window_confirms_the_exact_300_that_take_15_showed_after_the_count(self):
        settle, scene, origin = self.replay(DEBIT_SETTLE_MAX_S)
        self.assertTrue(settle.confirmed)
        self.assertAlmostEqual(settle.confirmed_t - origin, 14.45, delta=.06)  # the second 300: a settled pair
        self.assertEqual([r["score"] for r in scene.reads][-1], 300)

    def test_the_window_covers_the_settled_debit_with_margin(self):
        self.assertGreater(self.KEY_DOWN + DEBIT_SETTLE_MAX_S, 14.4 + .3)

    def test_take_15s_old_window_closed_before_the_debit_settled(self):
        settle, _, _ = self.replay(1.5)
        self.assertFalse(settle.confirmed)

    def test_an_intermediate_count_is_never_a_confirmation(self):
        settle, scene, origin = self.replay(DEBIT_SETTLE_MAX_S)
        seen = [r["score"] for r in scene.reads]
        self.assertIn(318, seen)
        self.assertIn(304, seen)
        self.assertLess(settle.confirmed_t - origin, 14.5)  # confirmed only at 300, never at 318/310/304


if __name__ == "__main__":
    unittest.main()
