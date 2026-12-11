"""Scripted rendered-frame shopping controls; no engine or target inputs."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from playerbot_hud_compose import FIXTURES, compose, manifest  # noqa: E402
from waw_harness.capture import read_png  # noqa: E402
from waw_harness.playerbot_shop import USE_MS, WALL_CONFIRM_S, WALL_HOLD_MS, ShopPolicy, ShopView  # noqa: E402


def view(t, **kwargs):
    defaults = dict(room="spawn", balance=500, prompt="kar98k:gun",
                    weapon="colt", clip=0, reserve=0)
    return ShopView(t, **(defaults | kwargs))


class ShoppingTests(unittest.TestCase):
    def test_exact_funds_and_stale_prompt(self):
        for balance, expected in ((199, "skip"), (200, "use")):
            shop = ShopPolicy(500)
            frame = ShopView(1, "spawn", balance, "kar98k:gun", "colt", 0, 0)
            self.assertEqual(shop.decide(frame, 1).action, expected)
        self.assertEqual(ShopPolicy(500).decide(view(1), 1.6).action, "wait")

    def test_a_full_colt_at_spawn_buys_the_kar98k_wall_gun_without_depletion(self):
        # #253 allows the pilot to buy at spawn; the depleted-pistol rule stays for refills.
        decision = ShopPolicy(500).decide(view(1, clip=8, reserve=32, balance=500), 1)
        self.assertEqual((decision.action, decision.reason), ("use", "wall"))
        self.assertEqual(decision.gameplay_action().duration_s, WALL_HOLD_MS / 1000)

    def test_an_owned_kar98k_or_a_non_starting_gun_is_not_bought_again(self):
        owned = view(1, clip=8, reserve=32, balance=500, primaries=("colt", "kar98k"))
        self.assertEqual(ShopPolicy(500).decide(owned, 1).reason, "loadout_not_depleted")
        held = view(1, clip=8, reserve=32, balance=500, weapon="kar98k")
        self.assertEqual(ShopPolicy(500).decide(held, 1).reason, "loadout_not_depleted")

    def test_the_wall_gun_needs_spawn_funds_and_the_recognized_prompt(self):
        self.assertEqual(ShopPolicy(500).decide(view(1, room=None, clip=8, reserve=32), 1).action, "skip")
        short = ShopPolicy(500).decide(view(1, clip=8, reserve=32, balance=199), 1)
        self.assertEqual((short.action, short.reason), ("skip", "short_funds"))

    def test_the_spawn_buy_needs_the_loadout_and_funds_not_the_ammo_readings(self):
        # The live HUD reserve is often unreadable on a bright background; the Kar98k is still owed.
        unknown_ammo = ShopView(1, "spawn", 500, "kar98k:gun", "colt", None, None)
        self.assertEqual(ShopPolicy(500).decide(unknown_ammo, 1).reason, "wall")

    def test_the_gun_offer_prompt_is_itself_the_not_owned_evidence(self):
        # The stock wall shows the gun offer only while the gun is not owned (the ammo
        # offer replaces it), so an unreadable weapon-name band does not block the buy.
        unknown_weapon = ShopView(1, "spawn", 500, "kar98k:gun", None, 8, 32)
        self.assertEqual(ShopPolicy(500).decide(unknown_weapon, 1).reason, "wall")

    def test_an_owned_kar98k_blocks_the_gun_buy_even_without_the_name_band(self):
        owned = ShopView(1, "spawn", 500, "kar98k:gun", None, 8, 32, primaries=("colt", "kar98k"))
        self.assertEqual(ShopPolicy(500).decide(owned, 1).reason, "loadout_not_depleted")

    def test_an_unknown_ammo_wall_refill_still_does_not_act(self):
        unknown_ammo = ShopView(1, "spawn", 500, "kar98k:ammo", "kar98k", None, None)
        self.assertEqual(ShopPolicy(500).decide(unknown_ammo, 1).reason, "unknown_ammo")

    def test_a_purchase_the_newest_frame_no_longer_supports_is_abandoned_not_pressed(self):
        shop = ShopPolicy(500)
        first = shop.decide(view(1, clip=8, reserve=32, balance=500), 1)
        self.assertEqual(first.reason, "wall")
        abandoned = shop.abandon(view(1.01, clip=8, reserve=32, balance=500, prompt="none"), "prompt_gone_before_press")
        self.assertEqual((abandoned.action, abandoned.reason), ("skip", "prompt_gone_before_press"))
        self.assertIsNone(shop.pending)
        # With no pending purchase, a fresh recognized offer may start again.
        self.assertEqual(shop.decide(view(1.1, clip=8, reserve=32, balance=500), 1.1).reason, "wall")

    def test_the_wall_hold_is_bounded_by_the_held_use_port(self):
        from waw_harness.playerbot import HOLD_USE_MAX_S
        self.assertGreater(WALL_HOLD_MS, USE_MS)
        self.assertLessEqual(WALL_HOLD_MS / 1000, HOLD_USE_MAX_S)

    def test_reload_wrong_wall_and_full_ammo(self):
        for prompt, clip, reserve, expected in (
            ("kar98k:ammo", 0, 5, "reload"),
            ("kar98k:ammo", 0, 0, "use"),
            ("carbine:ammo", 1, 0, "skip"),
            ("kar98k:ammo", 5, 30, "skip"),
            ("unknown", 1, 0, "skip"),
        ):
            frame = ShopView(1, "spawn", 500, prompt, "kar98k", clip, reserve,
                             ammo_full=reserve == 30)
            self.assertEqual(ShopPolicy(500).decide(frame, 1).action, expected)

    def test_carbine_and_net_handoff(self):
        for balance, expected in ((599, "skip"), (600, "use"), (1500, "help")):
            frame = ShopView(1, "spawn", balance, "carbine:gun", "colt", 0, 0)
            self.assertEqual(ShopPolicy(500).decide(frame, 1).action, expected)

    def test_landmark_goal_prefers_kar98k_and_matching_refill(self):
        decision = ShopPolicy(500).decide(view(1, prompt="none"), 1)
        self.assertEqual((decision.action, decision.target), ("seek", "kar98k"))
        decision = ShopPolicy(500).decide(view(1, prompt="none", weapon="carbine"), 1)
        self.assertEqual((decision.action, decision.target), ("seek", "carbine"))

    def test_wall_requires_confirming_hud_without_duplicate_use(self):
        shop = ShopPolicy(500)
        first = shop.decide(view(1), 1)
        self.assertEqual(first.action, "use")
        self.assertEqual(first.gameplay_action().name, "use")
        self.assertEqual(first.chord().controls, ("f",))
        self.assertEqual(shop.decide(view(1.2), 1.2).action, "wait")
        self.assertEqual(shop.decide(view(2, weapon="kar98k", clip=5, reserve=25,
                                          balance=300, prompt="kar98k:ammo"), 2).reason,
                         "wall_hud_confirmed")

    def test_a_gun_purchase_confirms_on_the_exact_debit_alone(self):
        # Live (attempt 1 of the take set): 500 -> 300 read, the weapon band did not.
        # The rendered debit with the known prompt is the confirmation; no band is needed.
        for weapon in (None, "colt", "kar98k"):
            with self.subTest(weapon=weapon):
                shop = ShopPolicy(500)
                self.assertEqual(shop.decide(view(1, clip=8, reserve=32, balance=500), 1).reason, "wall")
                confirmed = shop.decide(ShopView(1.2, "spawn", 300, "none", weapon, None, None), 1.2)
                self.assertEqual(confirmed.reason, "wall_hud_confirmed")

    def test_an_unreadable_hud_after_the_press_resolves_the_wall_purchase_within_the_wait(self):
        # #253 no-shooting regression: a score that never reads must not leave the press pending.
        shop = ShopPolicy(500)
        shop.decide(view(1, clip=8, reserve=32, balance=500), 1)
        shop.press_started(1.0)
        self.assertEqual(shop.decide(ShopView(2.5, "spawn", None, "none", None, None, None), 2.5).action, "wait")
        self.assertIsNotNone(shop.pending)
        # The window is the settle bound (playerbot_wallbuy.DEBIT_SETTLE_MAX_S, 5 s from the press): still pending at 4.1 s.
        self.assertEqual(shop.decide(ShopView(4.1, "spawn", None, "none", None, None, None), 4.1).reason,
                         "stale_or_unknown_hud")
        resolved = shop.decide(ShopView(1.0 + WALL_CONFIRM_S + .1, "spawn", None, "none", None, None, None),
                               1.0 + WALL_CONFIRM_S + .1)
        self.assertEqual(resolved.reason, "wall_unresolved")
        self.assertIsNone(shop.pending)

    def test_the_confirmation_window_runs_from_the_press_not_the_decision(self):
        # Take 1: the decision preceded two certification rounds and a back-up (~2.8 s), so a window
        # timed from the decision expired as the 2 s hold ended. The debit was read 0.2 s later.
        shop = ShopPolicy(500)
        shop.decide(view(1, clip=8, reserve=32, balance=500), 1)
        shop.press_started(3.8)
        late = shop.decide(ShopView(4.0, "spawn", 300, "none", None, None, None), 4.0)
        self.assertEqual(late.reason, "wall_hud_confirmed")
        self.assertIsNone(shop.pending)

    def test_the_wall_hold_is_long_enough_for_the_measured_debit_latency(self):
        # Measured: the debit confirmed 2.09 s after the press (spawn-only), and was read 2.3 s after it in take 1.
        from waw_harness.playerbot_shop import WALL_CONFIRM_S, WALL_HOLD_MS
        self.assertGreaterEqual(WALL_HOLD_MS, 2500)
        self.assertLessEqual(WALL_HOLD_MS, 2500)
        self.assertGreaterEqual(WALL_CONFIRM_S, 3.0)

    def test_a_gun_purchase_without_the_exact_debit_is_not_confirmed(self):
        for balance in (500, 290, None):
            with self.subTest(balance=balance):
                shop = ShopPolicy(500)
                shop.decide(view(1, clip=8, reserve=32, balance=500), 1)
                decision = shop.decide(ShopView(1.2, "spawn", balance, "none", "kar98k", None, None), 1.2)
                self.assertNotEqual(decision.reason, "wall_hud_confirmed")

    def test_offhand_offer_does_not_replace_primary(self):
        shop = ShopPolicy(500, collect_box=True)
        base = dict(room="help", weapon="colt", clip=0, reserve=0, crossed=True,
                    primaries=("colt", "kar98k"))
        shop.decide(ShopView(1, balance=950, prompt="box:spin", **base), 1)
        offer = ShopView(3, balance=0, prompt="box:trade", offer="molotov", offhands=(), **base)
        self.assertEqual(shop.decide(offer, 3).action, "use")
        after = ShopView(4, balance=0, prompt="none", offhands=(("molotov", 2),), **base)
        self.assertEqual(shop.decide(after, 4).reason, "trade_hud_observed")
        self.assertEqual(shop.journal[-1]["offhand"], "molotov")
        self.assertEqual(shop.journal[-1]["replaced"], [])

    def test_box_requires_crossing_and_new_trade_prompt(self):
        shop = ShopPolicy(500, collect_box=True)
        frame = ShopView(1, "help", 950, "box:spin", "colt", 0, 0,
                         primaries=("colt", "kar98k"))
        self.assertEqual(shop.decide(frame, 1).action, "skip")
        crossed = ShopView(2, "help", 950, "box:spin", "colt", 0, 0,
                           primaries=("colt", "kar98k"), crossed=True)
        self.assertEqual(shop.decide(crossed, 2).action, "use")
        self.assertEqual(shop.decide(crossed, 2.1).action, "wait")
        spin = ShopView(3, "help", 0, "box:spinning", "colt", 0, 0, crossed=True)
        self.assertEqual(shop.decide(spin, 3).action, "wait")
        trade = ShopView(4, "help", 0, "box:trade", "colt", 0, 0,
                         primaries=("colt", "kar98k"), crossed=True)
        self.assertEqual(shop.decide(trade, 4).action, "use")
        self.assertEqual(shop.decide(trade, 4.1).action, "wait")
        after = ShopView(5, "help", 0, "none", "thompson", 20, 100,
                         primaries=("thompson", "kar98k"), crossed=True)
        self.assertEqual(shop.decide(after, 5).action, "continue")
        self.assertEqual(shop.journal[-1]["retained"], ["kar98k"])

    def test_box_decline_timeout_and_protect_active_wall_gun(self):
        shop = ShopPolicy(500, collect_box=True)
        active = ShopView(1, "help", 950, "box:spin", "kar98k", 5, 25,
                          primaries=("kar98k", "colt"), crossed=True)
        self.assertEqual(shop.decide(active, 1).action, "switch")
        for offer, expected in (("unrecognized", "decline"), (None, "timeout")):
            with self.subTest(offer=offer):
                shop = ShopPolicy(500, collect_box=True)
                shop.decide(ShopView(1, "help", 950, "box:spin", "colt", 0, 0,
                                     crossed=True), 1)
                shop.decide(ShopView(2, "help", 0, "box:spinning", "colt", 0, 0,
                                     crossed=True), 2)
                frame = ShopView(15, "help", 0, "box:trade" if offer else "none",
                                 "colt", 0, 0, crossed=True, offer=offer)
                self.assertEqual(shop.decide(frame, 15).reason, expected)


if __name__ == "__main__":
    unittest.main()


class RenderedFrameViewTests(unittest.TestCase):
    """The shopping view is built only from one exact rendered frame (#253)."""

    def setUp(self):
        from types import SimpleNamespace
        self.SimpleNamespace = SimpleNamespace

    def fixture(self, index=0):
        entry = manifest()["frames"][index]
        return compose({name: read_png(FIXTURES / path) for name, path in entry["crops"].items()})

    def test_fixture_frame_builds_a_view_of_only_the_rendered_numbers(self):
        from waw_harness.playerbot_shop import view_from_frame
        view = view_from_frame(4.0, self.fixture(), room="spawn")
        # The composed canvas carries the score, name, pips and reserve bands; its prompt band is flat, so the
        # prompt is unreadable, not "none". The clip digit is not in these crops (the pips row is not a digit),
        # so clip is not asserted here: real frames carry the digit (see test_playerbot_hud).
        self.assertEqual((view.room, view.balance, view.weapon, view.prompt), ("spawn", 500, "colt", None))
        # Clip and reserve are informational OCR evidence only: no decision label carries them (#289 2026-12-10).
        self.assertIsNone(view.reserve)

    def test_unknown_frame_gives_a_view_that_does_not_act(self):
        from waw_harness.playerbot_shop import ShopPolicy, view_from_frame
        blank = self.SimpleNamespace(width=1280, height=720, channels=3, pixels=bytes(1280 * 720 * 3))
        view = view_from_frame(4.0, blank, room="spawn")
        self.assertIsNone(view.balance)
        self.assertEqual(ShopPolicy(500).decide(view, 4.0).action, "wait")

    def test_the_unknown_prompt_never_looks_like_no_prompt(self):
        from waw_harness.playerbot_shop import view_from_frame
        view = view_from_frame(4.0, self.fixture(), room="spawn")
        self.assertIsNone(view.prompt)  # absent prompt stays unknown, not "none"


class RoomFromPromptTests(unittest.TestCase):
    def test_a_recognized_spawn_wall_prompt_places_the_view_in_the_spawn_room(self):
        from waw_harness.playerbot_shop import spawn_room_for_prompt
        self.assertEqual(spawn_room_for_prompt(ShopView(1.0, None, 500, "kar98k:gun", "colt", 8, 32)), "spawn")
        self.assertEqual(spawn_room_for_prompt(ShopView(1.0, None, 500, "kar98k:ammo", "kar98k", 0, 0)), "spawn")

    def test_no_prompt_or_unknown_prompt_does_not_place_the_view(self):
        from waw_harness.playerbot_shop import spawn_room_for_prompt
        self.assertIsNone(spawn_room_for_prompt(ShopView(1.0, None, 500, None, "colt", 8, 32)))
        self.assertIsNone(spawn_room_for_prompt(ShopView(1.0, None, 500, "none", "colt", 8, 32)))
        self.assertEqual(spawn_room_for_prompt(ShopView(1.0, "help", 500, "box:spin", "colt", 8, 32)), "help")


class UnreadPromptTests(unittest.TestCase):
    """Take 1 (#289): an unreadable prompt returned ``already_attempted`` once a lost prompt cleared the block."""

    def test_unreadable_prompt_is_unknown_not_already_attempted(self):
        from waw_harness.playerbot_shop import ShopPolicy, ShopView
        policy = ShopPolicy(500)
        view = ShopView(10.0, None, 500, None, None, 8, None, healthy=True)
        decision = policy.decide(view, 10.0)
        self.assertEqual(decision.reason, "unknown_or_absent_prompt")

    def test_a_readable_blocked_prompt_is_still_blocked(self):
        from waw_harness.playerbot_shop import ShopPolicy, ShopView
        policy = ShopPolicy(500)
        policy.blocked_prompt = "kar98k:gun"
        view = ShopView(10.0, "spawn", 500, "kar98k:gun", None, 8, None, healthy=True)
        self.assertEqual(policy.decide(view, 10.0).reason, "already_attempted")


class SpawnRetryEvidenceTests(unittest.TestCase):
    """#289 take 5: a spawn Kar98k press that left the rendered balance at 500 was never re-approached.

    The scenario treated any wall press (held_s present, debit confirmed or not) as a possible debit, so SPAWN_GUN_TRIES
    never ran. Only a press that may have debited blocks the retry.
    """

    def resolved(self, reason, before_balance, after_balance):
        return {"action": "continue", "reason": reason, "before": {"balance": before_balance, "prompt": "kar98k:gun"},
                "view": {"balance": after_balance, "prompt": "none"}}

    def test_unconfirmed_press_with_the_balance_unchanged_is_no_debit(self):
        # take 5: pressed at 500, resolved unconfirmed at 500 on a healthy frame; the post-press screenshot shows no purchase.
        from waw_harness.playerbot_shop import wall_press_may_have_debited
        self.assertFalse(wall_press_may_have_debited([self.resolved("wall_unresolved", 500, 500)]))

    def test_a_lower_or_unreadable_balance_may_be_a_debit(self):
        from waw_harness.playerbot_shop import wall_press_may_have_debited
        self.assertTrue(wall_press_may_have_debited([self.resolved("wall_unresolved", 500, 300)]))
        self.assertTrue(wall_press_may_have_debited([self.resolved("wall_unresolved", 500, None)]))

    def test_a_confirmed_debit_is_always_a_possible_debit(self):
        from waw_harness.playerbot_shop import wall_press_may_have_debited
        self.assertTrue(wall_press_may_have_debited([self.resolved("wall_hud_confirmed", 500, 300)]))

    def test_abandoned_presses_and_empty_journals_are_no_debit(self):
        from waw_harness.playerbot_shop import wall_press_may_have_debited
        abandoned = {"action": "skip", "reason": "wall_transactions_exhausted", "phase": "wall",
                     "before": {"balance": 500, "prompt": "kar98k:gun"}, "view": {"balance": 500, "prompt": "kar98k:gun"}}
        self.assertFalse(wall_press_may_have_debited([abandoned]))
        self.assertFalse(wall_press_may_have_debited([]))

    def test_a_late_debit_seen_by_the_shop_counts_as_a_debit(self):
        from waw_harness.playerbot_shop import wall_press_may_have_debited
        self.assertTrue(wall_press_may_have_debited([{"action": "skip", "reason": "wall_debit_late"}]))


class UnsettledPressDoubtTests(unittest.TestCase):
    """Take 15: the -200 landed after the poll window, and the press was reported unconfirmed. Until a fresh balance
    settles it, the shop must not decide a second purchase: a late debit is recorded, never repeated."""

    def unconfirmed_wall_press(self):
        shop = ShopPolicy(500)
        shop.decide(view(1.0, balance=500, prompt="kar98k:gun"), now=1.0)
        self.assertIsNotNone(shop.pending)
        shop.abandon(view(1.5, balance=500, prompt="kar98k:gun"), "unconfirmed", in_doubt=True)
        return shop

    def test_a_late_debit_is_recorded_and_the_gun_is_not_bought_again(self):
        shop = self.unconfirmed_wall_press()
        decision = shop.decide(view(2.0, balance=300, prompt="kar98k:gun", weapon="Kar98k"), now=2.0)
        self.assertEqual((decision.action, decision.reason), ("skip", "wall_debit_late"))
        # take 15's HUD still listed colt as the only primary after the debit: the bought gun must still not be re-bought.
        again = shop.decide(view(2.2, balance=300, prompt="kar98k:gun", weapon="colt", primaries=("colt",)), now=2.2)
        self.assertEqual((again.action, again.reason), ("skip", "loadout_not_depleted"))

    def test_a_count_in_progress_keeps_the_shop_waiting_and_never_buys(self):
        shop = self.unconfirmed_wall_press()
        # take 15's rolling count, before it settles at 300: each is a fresh frame, so each is decided on its own time.
        for t, balance in ((2.0, 318), (2.1, 310), (2.2, 304)):
            with self.subTest(balance=balance):
                decision = shop.decide(view(t, balance=balance, prompt="kar98k:gun"), now=t)
                self.assertEqual((decision.action, decision.reason), ("skip", "debit_in_doubt"))

    def test_a_balance_still_at_the_pre_press_level_settles_as_no_debit(self):
        shop = self.unconfirmed_wall_press()
        decision = shop.decide(view(2.0, balance=500, prompt="kar98k:gun"), now=2.0)
        self.assertEqual(decision.action, "use")  # no debit landed: the shop may decide a buy again
        self.assertIsNone(shop.doubt)

    def test_a_purchase_that_was_never_pressed_leaves_no_doubt(self):
        shop = ShopPolicy(500)
        shop.decide(view(1.0, balance=500, prompt="kar98k:gun"), now=1.0)
        shop.abandon(view(1.1, balance=500, prompt="kar98k:gun"), "vetoed", in_doubt=False)
        self.assertIsNone(shop.doubt)
        self.assertEqual(shop.decide(view(1.2, balance=500, prompt="kar98k:gun"), now=1.2).action, "use")
