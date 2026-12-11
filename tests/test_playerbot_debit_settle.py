"""The wall debit is judged from settled score reads, against the balance read at the press (#289 take 16).

Take 16 (``289-day-d10/take16``, ``shop.json``): the bot decided the Kar98k from a balance of 500 read about 2 s before its
press. The rendered score was 510 at the press (engine ``BZT|COMBAT_SCORE ... score=510`` and the video), so the -200
debit settled at 310, not at the 300 the stale balance expected. The poll stopped unconfirmed, the spawn retry re-approached
the wall, and the purchase had already happened.

Video clock (``integration.mp4``, 20 fps, read with the repo's ``read_score_band``): clip seconds = monotonic - VIDEO_OFFSET.
The clip counts 510 -> 471 (81.15 s) -> 440 (81.25 s) -> 367 (81.50) -> 326 (82.00) -> 310 (83.00) and holds 310 until
88.75 s. The first stable pair at the floor is 83.00 and 83.05, 2.22 s after the press at 80.83 s.
"""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from waw_harness.playerbot_shop import ShopPolicy, ShopView, wall_press_may_have_debited  # noqa: E402
from waw_harness.playerbot_wallbuy import (  # noqa: E402
    DEBIT_SETTLE_MAX_S, DebitSettle, WallHoldScene, await_debit, repress_allowed, weapon_corroboration,
)

VIDEO_OFFSET = 1834562.163   # monotonic = clip seconds + VIDEO_OFFSET (the 440 read at 1834643.413 is clip 81.25)
PRESS = 1834642.992          # key_down f: clip 80.83
RELEASE = 1834643.386        # key_up f: clip 81.22

# The score band at 20 fps, clip seconds -> the repo's score OCR reading (take 16 integration.mp4).
VIDEO_SCORE = [
    (81.00, 510), (81.05, 510), (81.10, 510), (81.15, 471), (81.20, 471), (81.25, 440), (81.30, 415),
    (81.35, 395), (81.40, 395), (81.45, 379), (81.50, 367), (81.55, 357), (81.60, 345), (81.65, 345),
    (81.70, 343), (81.75, 338), (81.80, 334), (81.85, 331), (81.90, 331), (81.95, 328), (82.00, 326),
    (82.05, 324), (82.10, 323), (82.15, 323), (82.20, 322), (82.25, 311), (82.30, 311), (82.35, 320),
    (82.40, 3198), (82.45, 318), (82.50, 37), (82.55, 7), (82.60, 316), (82.65, 315), (82.70, 314),
    (82.75, 314), (82.80, 313), (82.85, 312), (82.90, 312), (82.95, 311), (83.00, 310), (83.05, 310),
]


class Stub:
    """The scene reader's offer and newest, for replays that read only the score."""

    def offer(self, frame):
        pass

    def latest(self, now=None):
        return None


def replay_frames(reads):
    """(monotonic time, value) pairs -> a next_frame source and a read_score that returns each value on its frame."""
    times = [t for t, _ in reads]
    values = dict(reads)
    queue = list(times)

    def next_frame():
        if not queue:
            return None
        return SimpleNamespace(t_mono=queue.pop(0), label=None)

    return next_frame, (lambda frame: values[frame.t_mono])


class Take16ReplayTests(unittest.TestCase):
    """The reads the live poll logged (shop.json dispatched_use debit_reads), then the settled 310 the next poll reads."""

    LOGGED = [(1834643.413, 440), (1834643.813, None), (1834644.463, 4), (1834644.963, None), (1834645.613, 310)]
    NEXT_POLL = (1834646.063, 310)  # the video holds 310 from clip 83.0 to 88.75; the next live read is the same

    def settle(self, before, reads):
        settle = DebitSettle(before=before, price=200, since=PRESS)
        for t, value in reads:
            if settle.offer(t, value):
                break
        return settle

    def test_the_logged_reads_settle_at_310_from_the_press_balance_and_confirm(self):
        settle = self.settle(510, self.LOGGED + [self.NEXT_POLL])
        self.assertTrue(settle.confirmed)
        self.assertEqual(settle.confirmed_t, self.NEXT_POLL[0])  # the second 310 is the settled pair
        self.assertAlmostEqual(settle.confirmed_t - PRESS, 3.07, delta=.01)

    def test_the_same_reads_judged_against_the_stale_decision_balance_never_confirm(self):
        # take 16: the decision read 500 two seconds before the press. The rendered 310 is then a 190 drop, not 200.
        settle = self.settle(500, self.LOGGED + [self.NEXT_POLL])
        self.assertFalse(settle.confirmed)
        settle.finish()
        self.assertEqual((settle.state, settle.settled), ("wrong_amount", 310))

    def test_the_misread_4_is_not_a_settled_value_and_does_not_hide_the_310(self):
        settle = self.settle(510, self.LOGGED)
        self.assertFalse(settle.confirmed)  # one 310 is not yet a settled pair
        self.assertIn(4, [r["score"] for r in settle.reads])
        self.assertFalse(next(r for r in settle.reads if r["score"] == 4)["accepted"])


class MeasuredSettleTests(unittest.TestCase):
    """The clip read at 20 fps: the debit settles at 310, the first stable pair at the floor, 2.22 s after the press."""

    def video_reads(self):
        return [(VIDEO_OFFSET + clip, value) for clip, value in VIDEO_SCORE]

    def test_the_first_stable_pair_at_the_floor_confirms_at_the_measured_settle_time(self):
        settle = DebitSettle(before=510, price=200, since=PRESS)
        confirmed_clip = None
        for t, value in self.video_reads():
            if settle.offer(t, value):
                confirmed_clip = round(t - VIDEO_OFFSET, 2)
                break
        self.assertEqual(confirmed_clip, 83.05)
        self.assertAlmostEqual(settle.confirmed_t - PRESS, 2.22, delta=.06)

    def test_the_first_310_alone_does_not_confirm(self):
        settle = DebitSettle(before=510, price=200, since=PRESS)
        for t, value in self.video_reads():
            if round(t - VIDEO_OFFSET, 2) > 83.00:
                break
            settle.offer(t, value)
        self.assertEqual(settle.valid_values()[-1], 310)
        self.assertFalse(settle.confirmed)

    def test_the_window_covers_the_measured_settle_plus_two_live_polls(self):
        # Live polls were 0.4-0.65 s apart in take 16; a settled pair can need two of them after the 2.22 s settle.
        self.assertGreaterEqual(DEBIT_SETTLE_MAX_S, 2.22 + 2 * .65)
        self.assertLessEqual(DEBIT_SETTLE_MAX_S, 6.0)


class OutlierFilterTests(unittest.TestCase):
    def offer_all(self, before, values, start=PRESS + .5, step=.45):
        settle = DebitSettle(before=before, price=200, since=PRESS)
        t = start
        for value in values:
            settle.offer(t, value)
            t += step
        return settle

    def test_reads_above_the_pre_press_balance_are_rejected(self):
        settle = self.offer_all(510, [5461, 5347])
        self.assertEqual(settle.valid_values(), [])
        self.assertEqual([r["accepted"] for r in settle.reads], [False, False])

    def test_an_implausibly_low_read_is_rejected_and_does_not_break_the_pair(self):
        settle = self.offer_all(510, [310, 4, 310])
        self.assertTrue(settle.confirmed)
        self.assertEqual(settle.valid_values(), [310, 310])

    def test_low_misreads_during_the_count_are_rejected_but_a_plausible_wrong_amount_is_kept(self):
        for value in (37, 7, 0):
            with self.subTest(value=value):
                self.assertFalse(self.offer_all(510, [value]).reads[0]["accepted"])
        self.assertTrue(self.offer_all(510, [250]).reads[0]["accepted"])

    def test_an_unreadable_read_is_neither_accepted_nor_counted(self):
        settle = self.offer_all(510, [None, 310, None])
        self.assertEqual(settle.valid_values(), [310])
        self.assertFalse(settle.confirmed)


class SettleVerdictTests(unittest.TestCase):
    def window(self, before, values):
        settle = DebitSettle(before=before, price=200, since=PRESS)
        t = PRESS + .5
        for value in values:
            settle.offer(t, value)
            t += .45
        settle.finish()
        return settle

    def test_a_count_still_moving_at_the_window_end_is_in_progress_and_not_confirmed(self):
        settle = self.window(510, [440, 415, 395])
        self.assertEqual((settle.state, settle.confirmed), ("in_progress", False))
        self.assertFalse(repress_allowed(settle, 510, 510))

    def test_a_stable_balance_at_the_pre_press_level_at_the_window_end_is_no_debit(self):
        settle = self.window(510, [510, 510])
        self.assertEqual(settle.state, "no_debit")
        self.assertTrue(repress_allowed(settle, 510, 510))
        self.assertFalse(repress_allowed(settle, 500, 510))  # the frame must still read the pre-press balance

    def test_a_stable_wrong_amount_is_recorded_and_not_confirmed(self):
        settle = self.window(510, [250, 250])
        self.assertEqual((settle.state, settle.settled, settle.confirmed), ("wrong_amount", 250, False))
        self.assertFalse(repress_allowed(settle, 510, 510))

    def test_no_valid_read_at_all_is_unread_and_blocks_a_retry(self):
        settle = self.window(510, [None, 5461])
        self.assertEqual(settle.state, "unread")
        self.assertFalse(repress_allowed(settle, 510, 510))


class BoundedWindowTests(unittest.TestCase):
    def test_await_debit_stops_at_the_bound_and_returns_the_unsettled_verdict(self):
        clock = {"t": PRESS}
        polls = []

        def next_frame():
            clock["t"] += .05
            polls.append(clock["t"])
            return SimpleNamespace(t_mono=clock["t"], label=None)

        def read_score(frame):
            return 440 - int((frame.t_mono - PRESS) * 40)  # a count that never settles inside the window

        scene = WallHoldScene(Stub(), [], phase="wall_buy")
        until = PRESS + DEBIT_SETTLE_MAX_S
        settle = await_debit(scene, next_frame, until=until, before=510, price=200, since=PRESS, read_score=read_score,
                             clock=lambda: clock["t"])
        self.assertEqual(settle.state, "in_progress")
        self.assertLessEqual(polls[-1], until + .05)
        self.assertLessEqual(len(polls), int(DEBIT_SETTLE_MAX_S / .05) + 2)


class WeaponCorroborationTests(unittest.TestCase):
    def test_the_equipped_name_corroborates_the_bought_wall_gun_when_readable(self):
        self.assertEqual(weapon_corroboration("kar98k:gun", "Kar98k"), "corroborated")
        self.assertEqual(weapon_corroboration("carbine:gun", "M1 Carbine"), "corroborated")
        self.assertEqual(weapon_corroboration("kar98k:gun", "Colt M1911"), "conflict")
        self.assertEqual(weapon_corroboration("kar98k:gun", None), "unreadable")


class NoRetryGateTests(unittest.TestCase):
    """A press whose debit may still land must block the spawn retry and the resupply trip (#289 take 16)."""

    def spawn_view(self, t, balance, prompt="kar98k:gun"):
        return ShopView(t, "spawn", balance, prompt, "colt", 7, 32)

    def press(self, shop, reads, *, before=510, at=1.2):
        """A decided purchase whose tap was made at ``at``; ``reads`` are the (time, value) polls after it."""
        settle = DebitSettle(before=before, price=200, since=at)
        for t, value in reads:
            settle.offer(t, value)
        settle.finish()
        return settle

    def test_the_take16_press_that_is_still_counting_blocks_the_retry(self):
        shop = ShopPolicy(500)
        shop.decide(self.spawn_view(1.0, 500), now=1.0)
        shop.press_started(1.2, balance=510)
        settle = self.press(shop, [(1.6, 440), (2.0, 4), (2.4, 310)], at=1.2)
        self.assertEqual(settle.state, "in_progress")
        shop.abandon(self.spawn_view(2.6, 500, prompt="none"), "prompt_lost", in_doubt=True, debit=settle.summary())
        self.assertTrue(wall_press_may_have_debited(shop.journal))

    def test_a_press_that_settled_at_the_pre_press_balance_allows_the_retry(self):
        shop = ShopPolicy(500)
        shop.decide(self.spawn_view(1.0, 500), now=1.0)
        shop.press_started(1.2, balance=510)
        settle = self.press(shop, [(1.6, 510), (2.0, 510), (2.4, 510), (2.8, 510), (3.2, 510), (3.6, 510)], at=1.2)
        self.assertEqual(settle.state, "no_debit")
        shop.abandon(self.spawn_view(3.8, 510, prompt="none"), "prompt_lost", in_doubt=True, debit=settle.summary())
        self.assertFalse(wall_press_may_have_debited(shop.journal))

    def test_a_tap_that_was_never_made_is_no_debit(self):
        shop = ShopPolicy(500)
        shop.decide(self.spawn_view(1.0, 500), now=1.0)
        shop.abandon(self.spawn_view(1.1, 500), "vetoed", in_doubt=False)
        self.assertFalse(wall_press_may_have_debited(shop.journal))

    def test_the_settle_that_lands_late_is_recorded_as_a_debit_and_the_gun_is_not_bought_again(self):
        shop = ShopPolicy(500)
        shop.decide(self.spawn_view(1.0, 500), now=1.0)
        shop.press_started(1.2, balance=510)
        settle = self.press(shop, [(1.6, 440), (2.4, 310)], at=1.2)
        shop.abandon(self.spawn_view(2.6, 500, prompt="none"), "prompt_lost", in_doubt=True, debit=settle.summary())
        late = shop.decide(self.spawn_view(3.0, 310), now=3.0)
        self.assertEqual((late.action, late.reason), ("skip", "wall_debit_late"))
        self.assertTrue(wall_press_may_have_debited(shop.journal))

    def test_a_pending_purchase_confirms_on_the_balance_read_at_the_press(self):
        # The shop's own confirmation used the decision balance (500): a settled 310 then never matched 300.
        shop = ShopPolicy(500)
        shop.decide(self.spawn_view(1.0, 500), now=1.0)
        shop.press_started(1.2, balance=510)
        decision = shop.decide(self.spawn_view(1.9, 310), now=1.9)
        self.assertEqual(decision.reason, "wall_hud_confirmed")
        self.assertIn("kar98k:gun", shop.purchased)


if __name__ == "__main__":
    unittest.main()
