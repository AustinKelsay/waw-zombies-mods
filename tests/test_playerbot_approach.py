"""The bounded spawn approach hands control back after the wall buy (#253 no-shooting regression).

Take 1 of 252-wallbuy-takes-20261208T000645Z pressed the Kar98k wall at spawn and the HUD
debit read (500 -> 300), but the weapon band did not. The approach waited for a confirmed
purchase, so it kept stepping into the still-visible outline for its whole 60 s bound, with
no combat window and zero shots. The replay below uses that take's recorded timeline.
"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from waw_harness.playerbot_approach import (  # noqa: E402
    APPROACH_S, COMBAT, COMBAT_EVERY_S, COMBAT_WINDOW_S, END, NO_TRANSACTION, OUTLINE, OUTLINE_GIVE_UP_S,
    PENDING, RESOLVED, SHOP_WAIT, SpawnApproach, spawn_transaction, transaction_state,
)
from waw_harness.playerbot_shop import WALL_CONFIRM_S, ShopPolicy, ShopView  # noqa: E402

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "playerbot_approach" / "take1_wallbuy_timeline.json"


def take1():
    return json.loads(FIXTURE.read_text())


class Take1ReplayTests(unittest.TestCase):
    """Replays take 1's recorded press and post-press frame through the shop and the approach."""

    def replay_after_press(self, post_balance):
        timeline = take1()
        press = timeline["wall_press"]
        start = timeline["spawn_balance"]["at"]
        approach = SpawnApproach(start)
        shop = ShopPolicy(timeline["spawn_balance"]["balance"])
        view = ShopView(press["at"], press["room"], press["balance"], press["prompt"], None,
                        press["clip"], press["reserve"])
        self.assertEqual(shop.decide(view, press["at"] + .02).reason, "wall")
        # The blocking press holds Use for about 2 s, then the outline is still in view.
        self.assertEqual(approach.step(press["press_at"] + 2.0, outline=True,
                                       transaction=transaction_state(shop, True)), SHOP_WAIT)
        post = timeline["post_press_frame"]
        # An unreadable HUD resolves the purchase only once the settle window has closed (WALL_CONFIRM_S from the press).
        when = post["at"] if post_balance is not None else max(post["at"], press["at"] + WALL_CONFIRM_S + .1)
        fresh = ShopView(when, post["room"], post_balance, None, None, post["clip"], None)
        shop.decide(fresh, when + .01)
        action = approach.step(when + .01, outline=True, transaction=transaction_state(shop, True))
        return approach, shop, action, when, start

    def test_the_approach_ends_on_take1s_post_press_frame_and_control_returns(self):
        # The take's HUD debit read 300 on that frame. The buy is confirmed on the debit alone.
        approach, shop, action, post_at, start = self.replay_after_press(300)
        self.assertEqual(action, END)
        self.assertEqual(approach.end_reason, "purchase_resolved")
        self.assertTrue(any(entry.get("reason") == "wall_hud_confirmed" for entry in shop.journal))
        self.assertLess(post_at - start, 25)

    def test_an_unresolved_purchase_also_returns_control_not_the_60s_bound(self):
        # The HUD never reads a score after the press: the policy resolves the wall
        # purchase as unresolved, and the approach ends there (it must not walk on).
        approach, shop, action, post_at, start = self.replay_after_press(None)
        self.assertEqual(action, END)
        self.assertEqual(approach.end_reason, "purchase_resolved")
        self.assertTrue(any(entry.get("reason") == "wall_unresolved" for entry in shop.journal))
        self.assertLess(post_at - start, APPROACH_S)

    def test_the_outline_is_never_stepped_into_after_the_purchase_resolves(self):
        # Take 1 stepped 203 times for 41 s after the buy. Replay the same outline stream
        # (about 7.7 frames per second, as recorded) after the resolution: no further movement.
        approach, shop, _, post_at, _ = self.replay_after_press(300)
        movement = []
        for index in range(314):
            now = post_at + .13 * index
            movement.append(approach.step(now, outline=True, transaction=transaction_state(shop, True)))
        self.assertEqual(set(movement), {END})


class EngagementDepartureTests(unittest.TestCase):
    def test_a_visible_facade_keeps_the_bounded_natural_engagement(self):
        from waw_harness.playerbot_approach import ENGAGEMENT_S, departure_deadline
        self.assertEqual(departure_deadline(100.0, 130.0, facade_visible=True), 100.0 + ENGAGEMENT_S)

    def test_an_approach_that_ends_without_the_facade_searches_at_once(self):
        # Take 1 (#252): the wall purchase ended with the facade out of view, and the bot stood for 65 s.
        from waw_harness.playerbot_approach import ENGAGEMENT_S, POST_APPROACH_SEARCH_S, departure_deadline
        self.assertEqual(departure_deadline(100.0, 130.0, facade_visible=False), 130.0 + POST_APPROACH_SEARCH_S)
        self.assertLess(departure_deadline(100.0, 130.0, facade_visible=False), 100.0 + ENGAGEMENT_S)


class SpawnApproachTests(unittest.TestCase):
    def test_an_outline_without_any_purchase_gives_up_and_grants_combat(self):
        approach = SpawnApproach(0.)
        actions = []
        now = 0.
        while approach.end_reason is None and now < APPROACH_S:
            actions.append(approach.step(now, outline=True, transaction=NO_TRANSACTION))
            now += .13
        self.assertEqual(approach.end_reason, "outline_gave_up")
        self.assertGreaterEqual(now, OUTLINE_GIVE_UP_S)
        self.assertLessEqual(now, OUTLINE_GIVE_UP_S + .2)
        self.assertIn(COMBAT, actions)

    def test_combat_windows_keep_running_while_the_outline_is_stepped_into(self):
        approach = SpawnApproach(0.)
        worst_gap = 0.
        last_combat = None
        now = 0.
        while now < OUTLINE_GIVE_UP_S - .2:
            action = approach.step(now, outline=True, transaction=NO_TRANSACTION)
            if action == COMBAT:
                if last_combat is not None:
                    worst_gap = max(worst_gap, now - last_combat)
                last_combat = now
            now += .13
        self.assertGreater(worst_gap, 0)
        self.assertLessEqual(worst_gap, COMBAT_EVERY_S + COMBAT_WINDOW_S + .2)
        self.assertIsNotNone(last_combat)

    def test_a_sweep_without_an_outline_ends_at_the_bound_and_returns_control(self):
        approach = SpawnApproach(0.)
        now = 0.
        while approach.end_reason is None:
            approach.step(now, outline=False, transaction=NO_TRANSACTION, reading_t=now)
            now += .25
        self.assertEqual(approach.end_reason, "timeout")
        self.assertGreaterEqual(now, APPROACH_S)
        self.assertLessEqual(now, APPROACH_S + .5)

    def test_a_pending_purchase_waits_for_its_hud_reading_only(self):
        approach = SpawnApproach(0.)
        self.assertEqual(approach.step(1., outline=True, transaction=PENDING), SHOP_WAIT)
        self.assertIsNone(approach.end_reason)

    def test_a_resolved_transaction_ends_the_approach_at_once(self):
        approach = SpawnApproach(0.)
        self.assertEqual(approach.step(3., outline=True, transaction=RESOLVED), END)
        self.assertEqual(approach.end_reason, "purchase_resolved")

    def test_transaction_state_tracks_the_shop_pending_phase(self):
        shop = ShopPolicy(500)
        self.assertIs(transaction_state(shop, False), NO_TRANSACTION)
        self.assertIs(transaction_state(None, True), NO_TRANSACTION)
        shop.decide(ShopView(1., "spawn", 500, "kar98k:gun", None, 8, None), 1.)
        self.assertEqual(transaction_state(shop, True), PENDING)
        shop.abandon(ShopView(1.1, "spawn", 500, "none", None, 8, None), "prompt_lost")
        self.assertEqual(transaction_state(shop, True), RESOLVED)

    def test_outline_stepping_is_the_only_movement_while_the_outline_is_in_view(self):
        approach = SpawnApproach(0.)
        actions = {approach.step(now, outline=True, transaction=NO_TRANSACTION) for now in (0.2, 0.4, 0.6)}
        self.assertEqual(actions, {OUTLINE})


class Take13RetryReplayTests(unittest.TestCase):
    """#289 take 13 (main 8b2db48): the first Kar98k press was vetoed and abandoned, then all three spawn retries and
    both resupply trips ended on their first step with ``purchase_resolved``: no walk and no new prompt sighting.

    The approach compared the take-level press count with zero, so any press earlier in the take made every later
    approach start RESOLVED. A retry must judge only the presses made inside its own approach.
    """

    def abandoned_veto(self):
        """The take-13 shop after its first press was vetoed: the policy holds no pending purchase."""
        shop = ShopPolicy(500)
        view = ShopView(10.0, "spawn", 500, "kar98k:gun", "colt", 8, None, primaries=("colt",))
        self.assertEqual(shop.decide(view, 10.0).reason, "wall")
        shop.press_started(10.0)
        shop.abandon(view, "vetoed")
        self.assertIsNone(shop.pending)
        return shop

    def test_a_retry_with_no_press_of_its_own_is_not_resolved(self):
        shop = self.abandoned_veto()
        self.assertEqual(spawn_transaction(shop, presses_now=1, presses_at_start=1), NO_TRANSACTION)

    def test_the_retry_walks_on_its_first_fresh_reading_instead_of_ending(self):
        shop = self.abandoned_veto()
        approach = SpawnApproach(30.0)
        action = approach.step(30.0, outline=False,
                               transaction=spawn_transaction(shop, presses_now=1, presses_at_start=1),
                               reading_t=29.95)
        self.assertNotEqual(action, END)
        self.assertIsNone(approach.end_reason)

    def test_a_press_made_inside_this_approach_still_ends_it_once_resolved(self):
        shop = self.abandoned_veto()
        self.assertEqual(spawn_transaction(shop, presses_now=2, presses_at_start=1), RESOLVED)
        approach = SpawnApproach(30.0)
        self.assertEqual(approach.step(30.0, outline=True, transaction=RESOLVED, center=.5, reading_t=29.95), END)
        self.assertEqual(approach.end_reason, "purchase_resolved")

    def test_the_old_take_level_comparison_is_what_ended_every_retry(self):
        """Documents the bug: with any earlier press in the take, the take-level flag is RESOLVED on the first step."""
        shop = self.abandoned_veto()
        self.assertEqual(transaction_state(shop, wall_dispatched=True), RESOLVED)


if __name__ == "__main__":
    unittest.main()
