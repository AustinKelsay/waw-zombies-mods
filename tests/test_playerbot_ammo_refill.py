"""The combined wall offer as a Kar98k ammo refill (#289 take 21): resolution, the debit verdicts and the replay.

The combined text "For Weapon [Cost: 200], For Ammo [Cost: 100]" is read as ``wall:combined``. The shop resolves it to
``kar98k:ammo`` only when the Kar98k is owned (a HUD-confirmed buy earlier in the take), the engine sample shows the
gun low, and the certified balance covers 100. Take 21's trip state is replayed from its recorded fixture: 1250 points,
clip 2 and reserve 0, the spawn purchase confirmed. Offline only: nothing here presses a key.
"""

from dataclasses import replace
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from waw_harness import playerbot_ocr as ocr, playerbot_resupply as resupply
from waw_harness.playerbot_ocr_worker import OcrWorker
from waw_harness.playerbot_shop import (COMBINED_WALL, LOW_AMMO, REFILL_PRICE, USE_MS, ShopPolicy, ShopView,
                                        resolve_combined, wall_press_may_have_debited)
from waw_harness.playerbot_wallbuy import DebitSettle, WallBuy, ammo_verdict, buy_wall, repress_allowed

FIXTURE = ROOT / "tests" / "fixtures" / "playerbot_take21_refill_state.json"
COMBINED_TOKENS = ("For", "Weapon", "[Cost:", "200],", "For", "Ammo", "[Cost:", "100]")
BEFORE = 1250  # take 21's HUD balance on the trip


def combined_words():
    return [(token, 95) for token in COMBINED_TOKENS]


def replay_state():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def settle_reads(before, price, reads):
    """A DebitSettle judged on the given accepted score reads, in order, after a press at t=0."""
    settle = DebitSettle(before=before, price=price, since=0.0)
    for index, value in enumerate(reads):
        settle.offer(1.0 + 0.5 * index, value)
        if settle.confirmed:
            break
    settle.finish()
    return settle


class CombinedOfferReadTests(unittest.TestCase):
    def test_the_combined_text_reads_wall_combined_for_the_shop_to_resolve(self):
        self.assertEqual(ocr.classify_prompt(combined_words()), COMBINED_WALL)

    def test_the_kar98k_gun_and_the_door_are_unchanged_by_the_combined_rule(self):
        gun = [(t, 95) for t in ("Press", "&", "hold", "F", "or", "O", "to", "buy", "Kar98k", "[Cost:", "200]")]
        self.assertEqual(ocr.classify_prompt(gun), "kar98k:gun")
        door = [(t, 95) for t in ("Press", "&", "hold", "F", "or", "O", "to", "Open", "Door", "[Cost:", "1000]")]
        self.assertEqual(ocr.classify_prompt(door), "unknown")


class ResolveCombinedTests(unittest.TestCase):
    def resolve(self, **overrides):
        fields = dict(owned=True, weapon="kar98k", engine_clip=2, engine_stock=0, balance=BEFORE)
        fields.update(overrides)
        return resolve_combined(COMBINED_WALL, **fields)

    def test_owned_low_and_affordable_resolves_to_the_kar98k_refill(self):
        self.assertEqual(self.resolve(), "kar98k:ammo")

    def test_a_gun_not_owned_abstains(self):
        self.assertIsNone(self.resolve(owned=False))

    def test_a_balance_below_the_refill_price_abstains_and_the_price_itself_resolves(self):
        self.assertEqual(REFILL_PRICE, 100)
        self.assertIsNone(self.resolve(balance=99))
        self.assertIsNone(self.resolve(balance=None))
        self.assertEqual(self.resolve(balance=100), "kar98k:ammo")

    def test_clip_plus_reserve_at_the_low_threshold_resolves_and_above_it_abstains(self):
        self.assertEqual(self.resolve(engine_clip=4, engine_stock=LOW_AMMO - 4), "kar98k:ammo")
        self.assertIsNone(self.resolve(engine_clip=5, engine_stock=LOW_AMMO - 4))

    def test_an_unreadable_engine_ammo_count_abstains(self):
        self.assertIsNone(self.resolve(engine_clip=None))
        self.assertIsNone(self.resolve(engine_stock=None))

    def test_only_fresh_samples_of_the_equipped_kar98k_can_authorize_the_refill(self):
        sample = replay_state()["engine_sample"]
        t = sample["ended"]
        for change in (dict(ended=t-1.01), dict(ended=float("nan")), dict(weapon="zombie_colt"),
                       dict(weapon="zombie_m1carbine"), dict(weapon="unknown"), dict(clip=-1),
                       dict(stock=True), dict(stock=24)):
            with self.subTest(change=change):
                view = resupply.refill_view(t, COMBINED_WALL, BEFORE, {**sample, **change}, owned=True)
                self.assertIsNone(view.prompt)
        for points in (None, 99, True):
            view = resupply.refill_view(t, COMBINED_WALL, points, sample, owned=True)
            self.assertIsNone(view.prompt)

    def test_an_unreadable_balance_or_panel_never_inherits_a_previous_certificate(self):
        worker = OcrWorker()
        self.addCleanup(worker.close)
        with (mock.patch.object(ocr, "station_panel_open", side_effect=lambda f: f.panel),
              mock.patch.object(ocr, "_prompt_label", return_value=COMBINED_WALL),
              mock.patch.object(ocr, "read_score", side_effect=lambda f: f.balance)):
            for t, panel, points, expected in [(1, False, 1250, (COMBINED_WALL, 1250)),
                                               (2, False, None, (COMBINED_WALL, None)),
                                               (3, True, 1250, (None, None)),
                                               (4, None, 1250, (None, None))]:
                frame = SimpleNamespace(t_mono=t, panel=panel, balance=points)
                self.assertEqual(worker.wait_for("refill", frame), expected)

    def test_every_other_label_passes_through_unchanged(self):
        for label in ("kar98k:gun", "station:perk", "none", None):
            self.assertEqual(resolve_combined(label, owned=False, weapon=None, engine_clip=None, engine_stock=None, balance=None),
                             label)


class TakeTwentyOneTripReplayTests(unittest.TestCase):
    """The trip state recorded in take 21: 1250 points, clip 2 and reserve 0, the spawn Kar98k confirmed."""

    def owned_policy(self):
        policy = ShopPolicy(500)
        policy.purchased.add("kar98k:gun")
        return policy

    def test_the_fixture_is_the_recorded_trip_that_bought_nothing(self):
        state = replay_state()
        self.assertEqual(state["trip"]["balance"], BEFORE)
        self.assertEqual((state["trip"]["clip"], state["trip"]["reserve"]), (2, 0))
        self.assertEqual(state["trip"]["ended_reason"], "no_wall_prompt")
        self.assertEqual(state["trip"]["purchases_confirmed_on_trip"], 0)
        self.assertEqual(state["spawn_purchase"]["reason"], "wall_hud_confirmed")

    def test_the_walk_makes_the_trip_sample_stale_and_only_a_new_sample_authorizes_use(self):
        state = replay_state()
        at = state["first_wall_frame"]["at"]
        sample = state["engine_sample"]
        label = ocr.classify_prompt([(state["combined_offer_text"], 95)])
        self.assertEqual(label, COMBINED_WALL)
        self.assertIsNone(resupply.refill_view(at, label, BEFORE, sample, owned=True).prompt)
        # Simulate the handoff's new observation of the same equipped gun.
        fresh = {**sample, "ended": at - .1}
        self.assertIsNone(resupply.refill_view(at, label, BEFORE, fresh, owned=False).prompt)
        shop = self.owned_policy()
        view = resupply.refill_view(at, label, BEFORE, fresh, owned="kar98k:gun" in shop.purchased)
        decision = shop.decide(view, at + .4)
        self.assertEqual((decision.action, decision.reason, decision.hold_ms), ("use", "wall", USE_MS))

    def test_recertification_abstains_if_the_gun_switches_or_the_score_disappears(self):
        for weapon, balance in [("colt", BEFORE), ("kar98k", None), ("kar98k", 99)]:
            sample = dict(weapon=weapon, clip=2, stock=0, ended=1)
            result = buy_wall("kar98k:ammo", next_frame=lambda: SimpleNamespace(t_mono=1), log=[],
                              read_prompt=lambda f: resupply.refill_view(f.t_mono, COMBINED_WALL, balance,
                                                                         sample, owned=True).prompt,
                              press=lambda f: self.fail("unexpected press"), back_up=lambda: self.fail("back up"),
                              max_frames=1)
            self.assertEqual(result.outcome, "no_post_stop_frame")


class RefillVerdictTests(unittest.TestCase):
    def test_an_exact_minus_100_settle_is_the_refill_confirmed(self):
        settle = settle_reads(BEFORE, REFILL_PRICE, [BEFORE - 100, BEFORE - 100])
        self.assertTrue(settle.confirmed)
        self.assertEqual(ammo_verdict(settle, "kar98k:ammo", BEFORE), "refill_confirmed")

    def test_an_exact_minus_200_settle_is_weapon_rebought(self):
        settle = settle_reads(BEFORE, REFILL_PRICE, [BEFORE - 200, BEFORE - 200])
        self.assertEqual(settle.state, "wrong_amount")
        self.assertEqual(settle.settled, BEFORE - 200)
        self.assertEqual(ammo_verdict(settle, "kar98k:ammo", BEFORE), "weapon_rebought")

    def start(self):
        shop = ShopPolicy(500)
        shop.purchased.add("kar98k:gun")
        view = ShopView(1.0, "spawn", 1200, "kar98k:ammo", "kar98k", 2, 0, ammo_full=False)
        self.assertEqual(shop.decide(view, 1.0).action, "use")
        shop.press_started(1.1, balance=BEFORE)
        return shop, view

    def test_rebuy_is_terminal_even_if_dispatch_reports_pressed(self):
        for outcome in ("pressed", "unconfirmed", "prompt_lost", "vetoed", "no_post_stop_frame"):
            with self.subTest(outcome=outcome):
                shop, view = self.start()
                settle = settle_reads(BEFORE, 100, [1050, 1050])
                result = shop.wall_result(view, WallBuy(outcome, [{"pressed": True}]), settle)
                self.assertEqual(result.reason, "weapon_rebought")
                self.assertEqual(shop.journal[-1]["before"]["balance"], BEFORE)
                self.assertTrue(wall_press_may_have_debited(shop.journal))
                self.assertIsNone(shop.pending)
                self.assertIsNone(shop.press_t)
                self.assertIsNone(shop.doubt)
                self.assertNotIn("kar98k:ammo", shop.purchased)
                self.assertFalse(shop.can_resupply("kar98k"))
                self.assertTrue(shop.can_resupply("carbine"))
                for t, prompt in [(2, "kar98k:ammo"), (3, "none"), (4, "kar98k:ammo")]:
                    decision = shop.decide(replace(view, t=t, prompt=prompt), t)
                    self.assertNotEqual(decision.action, "use")
                self.assertEqual(decision.reason, "weapon_rebought_no_retry")

    def test_only_a_confirmed_debit_keeps_the_refill_pending_for_an_ammo_rise(self):
        shop, view = self.start()
        settle = settle_reads(BEFORE, 100, [1150, 1150])
        self.assertIsNone(shop.wall_result(view, WallBuy("pressed", [{"pressed": True}]), settle))
        self.assertEqual(shop.decide(replace(view, t=3, balance=1150), 3).action, "wait")
        self.assertEqual(shop.decide(replace(view, t=4, balance=1150, reserve=50), 4).reason, "wall_hud_confirmed")
        self.assertIsNone(shop.pending)
        self.assertFalse(shop.never_repress)

    def test_abandoned_and_unsettled_presses(self):
        for reads, doubt in [(None, False), ([1250, 1250], False), ([1100, 1100], True),
                             ([1200, 1160], True), ([None], True)]:
            with self.subTest(reads=reads):
                shop, view = self.start()
                settle = settle_reads(BEFORE, 100, reads) if reads else None
                shop.wall_result(view, WallBuy("vetoed", [{"pressed": bool(reads)}]), settle)
                self.assertIsNone(shop.pending)
                self.assertIsNone(shop.press_t)
                self.assertEqual(bool(shop.doubt), doubt)
                self.assertFalse(shop.never_repress)

    def test_late_rebuy_settles_doubt_without_permitting_another_refill(self):
        shop, view = self.start()
        shop.wall_result(view, WallBuy("unconfirmed", [{"pressed": True}]), settle_reads(BEFORE, 100, [1110]))
        self.assertEqual(shop.decide(replace(view, t=7, balance=1050), 7).reason, "weapon_rebought")
        self.assertIsNone(shop.doubt)
        self.assertIn("kar98k:ammo", shop.never_repress)

    def test_a_settled_gun_price_never_counts_as_a_refill_even_if_the_wrong_price_was_polled(self):
        settle = settle_reads(BEFORE, 200, [1050, 1050])
        self.assertEqual(ammo_verdict(settle, "kar98k:ammo", BEFORE), "weapon_rebought")
        self.assertEqual(ammo_verdict(settle, "kar98k:ammo", 1200), "unsettled")

    def test_no_debit_allows_a_retry_only_at_the_same_certified_balance(self):
        settle = settle_reads(BEFORE, 100, [1250, 1250])
        self.assertTrue(repress_allowed(settle, BEFORE, BEFORE))
        self.assertFalse(repress_allowed(settle, 1200, 1200))
        self.assertFalse(repress_allowed(settle, None, BEFORE))

    def test_duplicate_frames_cannot_settle_a_refill(self):
        settle = DebitSettle(before=BEFORE, price=100, since=1)
        settle.offer(2, 1150)
        settle.offer(2, 1150)
        self.assertEqual(settle.finish(), "in_progress")

    def test_no_repress_follows_a_weapon_rebought_debit(self):
        settle = settle_reads(BEFORE, REFILL_PRICE, [BEFORE - 200, BEFORE - 200])
        self.assertFalse(repress_allowed(settle, BEFORE - 200, BEFORE))
        self.assertFalse(repress_allowed(settle, BEFORE, BEFORE))

    def test_a_debit_that_is_neither_100_nor_200_is_not_a_rebuy(self):
        settle = settle_reads(BEFORE, REFILL_PRICE, [BEFORE - 150, BEFORE - 150])
        self.assertEqual(ammo_verdict(settle, "kar98k:ammo", BEFORE), "wrong_amount")
        policy = ShopPolicy(500)
        self.assertNotIn("kar98k:ammo", policy.never_repress)

    def test_the_settle_state_is_kept_for_every_other_prompt(self):
        settle = settle_reads(BEFORE, 200, [BEFORE - 200, BEFORE - 200])
        self.assertEqual(ammo_verdict(settle, "kar98k:gun", BEFORE), "confirmed")
        self.assertIsNone(ammo_verdict(None, "kar98k:ammo", BEFORE))


if __name__ == "__main__":
    unittest.main()
