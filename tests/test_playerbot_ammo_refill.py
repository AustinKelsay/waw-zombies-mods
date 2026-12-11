"""The combined wall offer as a Kar98k ammo refill (#289 take 21): resolution, the debit verdicts and the replay.

The combined text "For Weapon [Cost: 200], For Ammo [Cost: 100]" is read as ``wall:combined``. The shop resolves it to
``kar98k:ammo`` only when the Kar98k is owned (a HUD-confirmed buy earlier in the take), the engine sample shows the
gun low, and the certified balance covers 100. Take 21's trip state is replayed from its recorded fixture: 1250 points,
clip 2 and reserve 0, the spawn purchase confirmed. Offline only: nothing here presses a key.
"""

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from waw_harness import playerbot_ocr as ocr
from waw_harness.playerbot_shop import (COMBINED_WALL, LOW_AMMO, REFILL_PRICE, USE_MS, ShopPolicy, ShopView,
                                        WEAPON_REBOUGHT_DEBIT, resolve_combined)
from waw_harness.playerbot_wallbuy import DebitSettle, ammo_verdict, repress_allowed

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
        fields = dict(owned=True, engine_clip=2, engine_stock=0, balance=BEFORE)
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

    def test_every_other_label_passes_through_unchanged(self):
        for label in ("kar98k:gun", "station:perk", "none", None):
            self.assertEqual(resolve_combined(label, owned=False, engine_clip=None, engine_stock=None, balance=None),
                             label)


class TakeTwentyOneTripReplayTests(unittest.TestCase):
    """The trip state recorded in take 21: 1250 points, clip 2 and reserve 0, the spawn Kar98k confirmed."""

    def owned_policy(self):
        policy = ShopPolicy(500)
        policy.purchased.add("kar98k:gun")
        return policy

    def trip_view(self, balance=BEFORE):
        return ShopView(1881906.667, "spawn", balance, "kar98k:ammo", "kar98k", 2, 0, ammo_full=False,
                        primaries=("colt", "kar98k"))

    def test_the_fixture_is_the_recorded_trip_that_bought_nothing(self):
        state = replay_state()
        self.assertEqual(state["trip"]["balance"], BEFORE)
        self.assertEqual((state["trip"]["clip"], state["trip"]["reserve"]), (2, 0))
        self.assertEqual(state["trip"]["ended_reason"], "no_wall_prompt")
        self.assertEqual(state["trip"]["purchases_confirmed_on_trip"], 0)
        self.assertEqual(state["spawn_purchase"]["reason"], "wall_hud_confirmed")

    def test_the_recorded_offer_reads_combined_and_resolves_to_the_refill_in_the_trip_state(self):
        state = replay_state()
        self.assertEqual(state["combined_offer_text"], "For Weapon [Cost: 200], For Ammo [Cost: 100]")
        self.assertEqual(ocr.classify_prompt(combined_words()), COMBINED_WALL)
        engine = state["engine_sample"]
        label = resolve_combined(COMBINED_WALL, owned="kar98k:gun" in self.owned_policy().purchased,
                                 engine_clip=engine["clip"], engine_stock=engine["stock"], balance=BEFORE)
        self.assertEqual(label, "kar98k:ammo")

    def test_the_shop_taps_once_for_the_refill_in_the_trip_state(self):
        decision = self.owned_policy().decide(self.trip_view(), 1881906.667)
        self.assertEqual((decision.action, decision.reason), ("use", "wall"))
        self.assertEqual(decision.hold_ms, USE_MS, "the refill is a single tap, not a hold")

    def test_without_the_spawn_purchase_the_same_state_abstains(self):
        engine = replay_state()["engine_sample"]
        self.assertIsNone(resolve_combined(COMBINED_WALL, owned=False, engine_clip=engine["clip"],
                                           engine_stock=engine["stock"], balance=BEFORE))


class RefillVerdictTests(unittest.TestCase):
    def test_an_exact_minus_100_settle_is_the_refill_confirmed(self):
        settle = settle_reads(BEFORE, REFILL_PRICE, [BEFORE - 100, BEFORE - 100])
        self.assertTrue(settle.confirmed)
        self.assertEqual(ammo_verdict(settle, "kar98k:ammo", BEFORE), "refill_confirmed")

    def test_an_exact_minus_200_settle_is_weapon_rebought(self):
        settle = settle_reads(BEFORE, REFILL_PRICE, [BEFORE - 200, BEFORE - 200])
        self.assertEqual(settle.state, "wrong_amount")
        self.assertEqual(settle.settled, BEFORE - WEAPON_REBOUGHT_DEBIT)
        self.assertEqual(ammo_verdict(settle, "kar98k:ammo", BEFORE), "weapon_rebought")

    def test_a_weapon_rebought_is_never_pressed_again_and_opens_no_debit_doubt(self):
        policy = ShopPolicy(500)
        policy.purchased.add("kar98k:gun")
        view = ShopView(1.0, "spawn", BEFORE, "kar98k:ammo", "kar98k", 2, 0, ammo_full=False,
                        primaries=("colt", "kar98k"))
        policy.pending = ("wall", view)
        settle = settle_reads(BEFORE, REFILL_PRICE, [BEFORE - 200, BEFORE - 200])
        policy.record_weapon_rebought(view, debit=settle.summary())
        policy.abandon(view, "wall_unresolved", in_doubt=True, debit=settle.summary())
        self.assertIsNone(policy.doubt, "a settled rebuy is a known verdict, not an open doubt")
        again = policy.decide(ShopView(2.0, "spawn", BEFORE, "kar98k:ammo", "kar98k", 2, 0, ammo_full=False,
                                       primaries=("colt", "kar98k")), 2.0)
        self.assertEqual((again.action, again.reason), ("skip", "weapon_rebought_no_retry"))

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
