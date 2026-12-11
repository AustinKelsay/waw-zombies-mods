"""Offline contracts for the #289 resupply loadout and trips (blocker 4).

Take 5 (289-night-p3): the Colt reached 0 clip and 0 reserve at 74 s of combat and never got a trip.
The live HUD gave no primaries at all, read no equipped name in combat, and read no zero (a dry clip is
dim, empty pips; a zero reserve is unreadable). The policy therefore never saw a dry gun.

The replays feed the take's engine-guided ammo track (tests/fixtures/playerbot_resupply/take5_ammo_track.json)
through the same loadout merge and trip gates the live loop uses. Expected values are literal.
"""

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from waw_harness import playerbot_resupply as resupply
from waw_harness import playerbot_survival_mode as mode
from waw_harness.playerbot_shop import WALL_CONFIRM_S, ShopPolicy, ShopView

FIXTURE = ROOT / "tests" / "fixtures" / "playerbot_resupply" / "take5_ammo_track.json"


def hud(t, *, room=None, balance=500, weapon=None, clip=None, reserve=None, primaries=None, prompt="none",
        healthy=True):
    return ShopView(t, room, balance, prompt, weapon, clip, reserve, primaries=primaries, healthy=healthy)


def sample(t, weapon, clip, stock):
    """An engine-guided sample that ended at HUD time t (the controller's own ammo state)."""
    return {"weapon": weapon, "clip": clip, "stock": stock, "started": t - .05, "ended": t}


def spent(journal, reason):
    return [entry for entry in journal if entry.get("reason") == reason]


class LoadoutFillTests(unittest.TestCase):
    def test_readable_hud_fields_are_kept_over_the_engine_sample(self):
        view = resupply.loadout_view(hud(10.0, weapon="kar98k", clip=3, reserve=20), sample(10.0, "zombie_colt", 8, 32))
        self.assertEqual((view.weapon, view.clip, view.reserve), ("kar98k", 3, 20))

    def test_unreadable_hud_fields_come_from_the_fresh_engine_sample(self):
        view = resupply.loadout_view(hud(10.0), sample(10.0, "zombie_colt", 0, 0))
        self.assertEqual((view.weapon, view.clip, view.reserve), ("colt", 0, 0))
        self.assertIs(view.ammo_full, False)

    def test_a_low_partly_loaded_gun_is_marked_not_full_so_the_wall_refill_rule_can_see_it(self):
        view = resupply.loadout_view(hud(10.0), sample(10.0, "zombie_kar98k", 3, 3))
        self.assertIs(view.ammo_full, False)

    def test_engine_weapon_ids_map_to_the_shop_names(self):
        self.assertEqual(resupply.engine_loadout(sample(10.0, "zombie_kar98k", 5, 50), 10.0)[0], "kar98k")
        self.assertEqual(resupply.engine_loadout(sample(10.0, "zombie_m1carbine", 10, 40), 10.0)[0], "carbine")
        self.assertEqual(resupply.engine_loadout(sample(10.0, "none", -1, -1), 10.0), (None, None, None))

    def test_a_stale_or_missing_sample_fills_nothing(self):
        self.assertEqual(resupply.engine_loadout(sample(5.0, "zombie_colt", 0, 0), 10.0), (None, None, None))
        self.assertEqual(resupply.engine_loadout(None, 10.0), (None, None, None))
        view = resupply.loadout_view(hud(10.0), None)
        self.assertEqual((view.weapon, view.clip, view.reserve, view.ammo_full), (None, None, None, None))

    def test_primaries_come_from_confirmed_purchases_not_the_hud(self):
        view = resupply.loadout_view(hud(10.0, primaries=None), None, guns_owned=frozenset({"kar98k"}))
        self.assertEqual(view.primaries, ("colt", "kar98k"))

    def test_the_colt_is_always_the_spawn_loadout(self):
        self.assertEqual(resupply.loadout_view(hud(10.0), None).primaries, ("colt",))


class ConfirmedPurchaseTests(unittest.TestCase):
    def test_only_hud_confirmed_gun_debits_count_as_owned(self):
        journal = [
            {"action": "continue", "reason": "wall_hud_confirmed", "before": {"prompt": "kar98k:gun"}},
            {"action": "continue", "reason": "wall_unresolved", "before": {"prompt": "carbine:gun"}},
            {"action": "continue", "reason": "wall_hud_confirmed", "before": {"prompt": "kar98k:ammo"}},
        ]
        self.assertEqual(resupply.confirmed_guns(journal), frozenset({"kar98k"}))

    def test_gun_presses_count_every_use_at_the_prompt_spawn_and_trips_together(self):
        journal = [{"action": "use", "view": {"prompt": "kar98k:gun"}}, {"action": "use", "view": {"prompt": "kar98k:ammo"}},
                   {"action": "continue", "view": {"prompt": "kar98k:gun"}}, {"action": "use", "view": {"prompt": "kar98k:gun"}}]
        self.assertEqual(resupply.gun_presses(journal, "kar98k:gun"), 2)

    def test_latest_sample_is_the_newest_engine_sample_in_the_track(self):
        track = [{"sample": sample(1.0, "zombie_colt", 8, 32)}, {"reset": True}, {"sample": None},
                 {"sample": sample(2.0, "zombie_colt", 7, 32)}, {"sample": None}]
        self.assertEqual(resupply.latest_sample(track)["clip"], 7)


class TripTriggerTests(unittest.TestCase):
    """The trip gates are the live ones: a lull, or a dry gun, then the loadout-specific rules."""

    def pilot(self, balance=500):
        pilot = mode.SurvivalPilot(combat=None)
        pilot.set_spawn_balance(balance)
        return pilot

    def request(self, pilot, t, *, balance=500, clip, stock, owned=frozenset(), weapon="zombie_colt", **trip):
        view = resupply.loadout_view(hud(t, balance=balance), sample(t, weapon, clip, stock), guns_owned=owned)
        return mode.resupply_request(pilot, view, t, **trip)

    def open_lull(self, pilot, t):
        """A wave that had zombies in it and has now cleared: the between-waves evidence (RoundLull)."""
        pilot.observe_round(1, t - 10.0)
        pilot.observe_targets(3, t - 5.0)
        pilot.observe_targets(0, t - 1.0)

    def test_colt_only_low_ammo_in_a_lull_seeks_the_kar98k(self):
        pilot = self.pilot()
        self.open_lull(pilot, 50.0)
        decision = self.request(pilot, 50.0, clip=0, stock=8)
        self.assertEqual((decision.action, decision.reason, decision.target), ("seek", "wall_gun_affordable", "kar98k"))

    def test_the_same_low_ammo_in_combat_waits_for_a_lull(self):
        pilot = self.pilot()
        pilot.observe_round(1, 40.0)
        pilot.observe_targets(3, 45.0)
        self.assertIsNone(self.request(pilot, 46.0, clip=0, stock=8))
        self.assertEqual(pilot.resupply.shop.journal[-1]["reason"], "combat_active")

    def test_a_dry_colt_is_an_emergency_even_in_combat(self):
        pilot = self.pilot()
        pilot.observe_round(1, 40.0)
        pilot.observe_targets(3, 45.0)
        decision = self.request(pilot, 74.0, clip=0, stock=0)
        self.assertEqual((decision.action, decision.target), ("seek", "kar98k"))

    def test_a_full_colt_needs_no_trip(self):
        pilot = self.pilot()
        self.open_lull(pilot, 50.0)
        self.assertIsNone(self.request(pilot, 50.0, clip=8, stock=32))

    def test_after_bounded_kar98k_tries_a_low_colt_with_600_points_seeks_the_carbine(self):
        pilot = self.pilot()
        decision = self.request(pilot, 74.0, balance=650, clip=0, stock=0, kar98k_tries=3)
        self.assertEqual((decision.action, decision.reason, decision.target),
                         ("seek", "carbine_after_kar98k_failed", "carbine"))

    def test_after_bounded_kar98k_tries_a_short_colt_does_nothing(self):
        pilot = self.pilot()
        self.assertIsNone(self.request(pilot, 74.0, balance=400, clip=0, stock=0, kar98k_tries=3))

    def test_a_gun_press_that_may_have_debited_is_never_repeated_as_a_trip(self):
        pilot = self.pilot()
        self.assertIsNone(self.request(pilot, 74.0, clip=0, stock=0, may_have_debited=True))

    def test_an_owned_kar98k_refills_at_the_wall_when_it_is_the_gun_in_hand(self):
        pilot = self.pilot()
        decision = self.request(pilot, 74.0, balance=150, clip=0, stock=0, owned=frozenset({"kar98k"}),
                                weapon="kar98k")
        self.assertEqual((decision.action, decision.reason, decision.target),
                         ("seek", "matching_wall_refill", "kar98k"))

    def test_an_owned_kar98k_is_not_refilled_while_the_colt_is_in_hand(self):
        pilot = self.pilot()
        self.assertIsNone(self.request(pilot, 74.0, balance=150, clip=0, stock=0, owned=frozenset({"kar98k"}),
                                       weapon="zombie_colt"))

    def test_an_owned_kar98k_with_unknown_equipped_gun_does_not_refill(self):
        pilot = self.pilot()
        view = resupply.loadout_view(hud(74.0, balance=150), None, guns_owned=frozenset({"kar98k"}))
        self.assertIsNone(mode.resupply_request(pilot, view, 74.0))


class TakeFiveReplayTests(unittest.TestCase):
    """Replays of take 5's engine ammo track through the live merge and gates (no game, no HUD)."""

    @classmethod
    def setUpClass(cls):
        data = json.loads(FIXTURE.read_text(encoding="utf-8"))
        cls.track = data["track"]

    def state(self, t):
        row = None
        for entry in self.track:
            if entry["t"] <= t:
                row = entry
        return row

    def first_trip(self, *, lull_at=None, kar98k_tries=0, balance=500, hud_only=False):
        pilot = mode.SurvivalPilot(combat=None)
        pilot.set_spawn_balance(balance)
        if lull_at is not None:
            pilot.observe_round(1, 0.0)
            pilot.observe_targets(3, lull_at - 4.0)
            pilot.observe_targets(0, lull_at)
        owned = frozenset()
        t = 0.0
        while t <= 80.0:
            state = self.state(t)
            if state is not None and state["weapon"] != "none":
                if hud_only:
                    view = hud(t, balance=balance)
                else:
                    view = resupply.loadout_view(hud(t, balance=balance), {"weapon": state["weapon"], "clip": state["clip"],
                                                                           "stock": state["stock"], "ended": t},
                                                 guns_owned=owned)
                decision = mode.resupply_request(pilot, view, t, kar98k_tries=kar98k_tries)
                if decision is not None:
                    return round(t, 1), decision.target
            t = round(t + .2, 1)
        return None

    def test_fixture_matches_the_engine_facts_it_was_built_from(self):
        low = next(e for e in self.track if e["clip"] + e["stock"] <= 8 and e["clip"] >= 0)
        dry = next(e for e in self.track if e["clip"] == 0 and e["stock"] == 0)
        self.assertAlmostEqual(low["t"], 46.2, delta=.1)
        self.assertAlmostEqual(dry["t"], 74.4, delta=.1)

    def test_take5_low_ammo_in_a_lull_trips_for_the_kar98k_before_the_colt_is_dry(self):
        # A wave clears at 44 s; the engine reaches 0 clip and 8 reserve at 46.215 s, and the first 0.2 s tick
        # that sees it is 46.4 s. The Colt is fully dry from 74.4 s, so the trip comes long before the dry emergency.
        self.assertEqual(self.first_trip(lull_at=44.0), (46.4, "kar98k"))

    def test_take5_without_a_lull_the_dry_colt_is_the_emergency_trip(self):
        self.assertEqual(self.first_trip(lull_at=None), (74.4, "kar98k"))

    def test_take5_hud_only_view_never_trips_which_is_the_root_cause(self):
        # The live HUD gave no primaries, no reserve at 0 and no equipped name: every view asked for nothing.
        self.assertIsNone(self.first_trip(lull_at=44.0, hud_only=True))

    def test_take5_after_three_failed_kar98k_tries_a_dry_colt_with_600_points_seeks_the_carbine(self):
        self.assertEqual(self.first_trip(lull_at=None, kar98k_tries=3, balance=650), (74.4, "carbine"))


class WallPurchaseConfirmationTests(unittest.TestCase):
    """The wall buys use the merged loadout; a debit confirms the gun, a debit plus an ammo rise confirms a refill."""

    def test_a_dry_owned_kar98k_refill_is_pressed_at_the_wall_then_confirmed_by_debit_and_ammo(self):
        policy = ShopPolicy(500)
        offer = resupply.loadout_view(hud(20.0, room="spawn", prompt="kar98k:ammo", balance=150),
                                      sample(20.0, "kar98k", 0, 0), guns_owned=frozenset({"kar98k"}))
        first = policy.decide(offer, 20.05)
        self.assertEqual((first.action, first.reason, first.hold_ms), ("use", "wall", 80))
        policy.press_started(20.1)
        after = resupply.loadout_view(hud(21.0, room="spawn", prompt="none", balance=50),
                                      sample(21.0, "kar98k", 5, 95), guns_owned=frozenset({"kar98k"}))
        self.assertEqual(policy.decide(after, 21.02).reason, "wall_hud_confirmed")

    def test_a_refill_debit_with_no_ammo_rise_is_unresolved_not_confirmed(self):
        policy = ShopPolicy(500)
        offer = resupply.loadout_view(hud(20.0, room="spawn", prompt="kar98k:ammo", balance=150),
                                      sample(20.0, "kar98k", 0, 0), guns_owned=frozenset({"kar98k"}))
        policy.decide(offer, 20.05)
        policy.press_started(20.1)
        # Unresolved only once the settle window (WALL_CONFIRM_S from the press) has closed.
        late = 20.1 + WALL_CONFIRM_S + .1
        stuck = resupply.loadout_view(hud(late, room="spawn", prompt="none", balance=50),
                                      sample(late, "kar98k", 0, 0), guns_owned=frozenset({"kar98k"}))
        self.assertEqual(policy.decide(stuck, late + .02).reason, "wall_unresolved")

    def test_an_owned_spawn_kar98k_is_never_bought_again_even_with_an_unread_hud(self):
        policy = ShopPolicy(500)
        offer = resupply.loadout_view(hud(20.0, room="spawn", prompt="kar98k:gun", balance=500),
                                      sample(20.0, "zombie_colt", 8, 32), guns_owned=frozenset({"kar98k"}))
        decision = policy.decide(offer, 20.05)
        self.assertEqual((decision.action, decision.reason), ("skip", "loadout_not_depleted"))


if __name__ == "__main__":
    unittest.main()
