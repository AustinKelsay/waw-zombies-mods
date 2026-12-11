"""Offline contracts for combat resupply and paid board repair (#289).

Resupply reuses the ShopPolicy wall rules (fresh prompt, funds, single debit)
at the spawn wall, and adds only the walk back when a Kar98k runs dry away from
it. Repair is a between-waves, held Use with a confirmed, attributable score delta.
"""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from waw_harness import playerbot_repair as repair
from waw_harness import playerbot_resupply as resupply
from waw_harness.playerbot_shop import WALL_CONFIRM_S, ShopView


def view(t, *, room="field", prompt="none", weapon="kar98k", clip=0, reserve=0, balance=150,
         primaries=("kar98k",), ammo_full=False, healthy=True):
    return ShopView(t, room, balance, prompt, weapon, clip, reserve, ammo_full=ammo_full,
                    primaries=primaries, healthy=healthy)


class ResupplyWalkBackTests(unittest.TestCase):
    def test_dry_kar98k_with_funds_walks_back_to_the_wall(self):
        policy = resupply.ResupplyPolicy(spawn_balance=500)
        decision = policy.decide(view(10.0), now=10.1)
        self.assertEqual((decision.action, decision.reason, decision.target), ("seek", "matching_wall_refill", "kar98k"))

    def test_low_total_ammo_also_triggers_the_walk_back(self):
        policy = resupply.ResupplyPolicy(spawn_balance=500)
        decision = policy.decide(view(10.0, clip=3, reserve=3), now=10.1)
        self.assertEqual(decision.action, "seek")

    def test_dry_pistol_walks_back_to_buy_an_affordable_kar98k(self):
        policy = resupply.ResupplyPolicy(spawn_balance=500)
        decision = policy.decide(view(10.0, weapon="colt", primaries=("colt",), balance=250), now=10.1)
        self.assertEqual((decision.action, decision.reason, decision.target), ("seek", "wall_gun_affordable", "kar98k"))

    def test_owned_kar98k_held_as_the_colt_never_walks_back_for_a_gun(self):
        policy = resupply.ResupplyPolicy(spawn_balance=500)
        self.assertEqual(policy.decide(view(10.0, weapon="colt", primaries=("kar98k",), balance=250),
                                       now=10.1).reason, "not_wall_gun")

    def test_a_colt_with_too_few_points_for_the_kar98k_is_short_funds(self):
        # #289 blocker 4: the Kar98k gun trip is a Colt-only decision and is funded at 200 (was reason not_wall_gun).
        policy = resupply.ResupplyPolicy(spawn_balance=500)
        self.assertEqual(policy.decide(view(10.0, weapon="colt", primaries=("colt",), balance=150),
                                       now=10.1).reason, "short_funds")

    def test_healthy_stock_needs_no_refill(self):
        policy = resupply.ResupplyPolicy(spawn_balance=500)
        decision = policy.decide(view(10.0, clip=10, reserve=40), now=10.1)
        self.assertEqual(decision.reason, "no_refill_needed")

    def test_short_funds_never_walk_back(self):
        policy = resupply.ResupplyPolicy(spawn_balance=500)
        decision = policy.decide(view(10.0, balance=60), now=10.1)
        self.assertEqual((decision.action, decision.reason), ("skip", "short_funds"))

    def test_other_guns_are_not_refilled_from_the_kar98k_wall(self):
        # A Colt with no wall gun owned is a gun trip (or short of funds), never a refill: no target is a refill.
        policy = resupply.ResupplyPolicy(spawn_balance=500)
        decision = policy.decide(view(10.0, weapon="colt", primaries=()), now=10.1)
        self.assertEqual((decision.action, decision.reason), ("skip", "short_funds"))

    def test_stale_or_unhealthy_hud_waits(self):
        policy = resupply.ResupplyPolicy(spawn_balance=500)
        self.assertEqual(policy.decide(view(10.0), now=11.0).reason, "stale_or_unknown_hud")
        self.assertEqual(policy.decide(view(12.0, healthy=False), now=12.1).reason, "stale_or_unknown_hud")


class ResupplyAtTheWallTests(unittest.TestCase):
    def test_fresh_ammo_offer_buys_once_and_the_debit_is_confirmed(self):
        policy = resupply.ResupplyPolicy(spawn_balance=500)
        offer = view(20.0, room="spawn", prompt="kar98k:ammo", clip=0, reserve=0, balance=150)
        first = policy.decide(offer, now=20.05)
        self.assertEqual((first.action, first.reason), ("use", "wall"))
        confirmed = view(21.0, room="spawn", prompt="none", clip=5, reserve=25, balance=50)
        self.assertEqual(policy.decide(confirmed, now=21.02).reason, "wall_hud_confirmed")

    def test_a_repeated_offer_after_the_debit_is_never_charged_again(self):
        policy = resupply.ResupplyPolicy(spawn_balance=500)
        policy.decide(view(20.0, room="spawn", prompt="kar98k:ammo", clip=0, reserve=0, balance=150), now=20.05)
        policy.decide(view(21.0, room="spawn", prompt="none", clip=5, reserve=25, balance=50), now=21.02)
        again = policy.decide(view(22.0, room="spawn", prompt="kar98k:ammo", clip=5, reserve=25, balance=50),
                              now=22.02)
        self.assertNotEqual(again.action, "use")

    def test_unresolved_purchase_is_not_retried_at_the_same_prompt(self):
        policy = resupply.ResupplyPolicy(spawn_balance=500)
        policy.decide(view(20.0, room="spawn", prompt="kar98k:ammo", clip=0, reserve=0, balance=150), now=20.05)
        # Unresolved only once the settle window (WALL_CONFIRM_S from the decision's press) has closed: 20.0 + 5 s.
        late = 20.0 + WALL_CONFIRM_S + .1
        unresolved = policy.decide(view(late, room="spawn", prompt="kar98k:ammo", clip=0, reserve=0, balance=150),
                                   now=late + .02)
        self.assertEqual(unresolved.reason, "wall_unresolved")
        self.assertNotEqual(policy.decide(view(late + .1, room="spawn", prompt="kar98k:ammo", clip=0, reserve=0,
                                               balance=150), now=late + .12).action, "use")
        self.assertEqual(len([j for j in policy.journal if j.get("action") == "use"]), 1)


class BoardRepairTests(unittest.TestCase):
    def test_fresh_repair_prompt_between_waves_uses_a_held_press(self):
        policy = repair.RepairPolicy()
        decision = policy.decide(repair.RepairView(10.0, "window_a", "board:repair", 500, "open", False), now=10.05)
        self.assertEqual((decision.action, decision.hold_ms), ("use", repair.REPAIR_HOLD_MS))

    def test_no_repair_while_zombies_are_engaged(self):
        policy = repair.RepairPolicy()
        decision = policy.decide(repair.RepairView(10.0, "window_a", "board:repair", 500, "open", True), now=10.05)
        self.assertEqual((decision.action, decision.reason), ("skip", "combat_active"))

    def test_unreadable_prompt_is_unknown_not_absent(self):
        # #343 shop fix applied to repair: an unread prompt (None) is not a prompt-less window.
        policy = repair.RepairPolicy()
        self.assertEqual(policy.decide(repair.RepairView(10.0, "w", None, 500, "open", False), now=10.05).reason,
                         "prompt_unknown")
        self.assertEqual(policy.decide(repair.RepairView(10.0, "w", "none", 500, "open", False), now=10.05).reason,
                         "no_repair_prompt")

    def test_stale_hud_waits(self):
        policy = repair.RepairPolicy()
        self.assertEqual(policy.decide(repair.RepairView(10.0, "w", "board:repair", 500, "open", False),
                                       now=11.0).reason, "stale_or_unhealthy_hud")

    def test_confirmed_paid_repair_is_an_attributable_positive_delta(self):
        policy = repair.RepairPolicy()
        policy.decide(repair.RepairView(10.0, "window_a", "board:repair", 500, "open", False), now=10.05)
        done = policy.decide(repair.RepairView(10.6, "window_a", "none", 510, "restored", False), now=10.62)
        self.assertEqual((done.action, done.reason), ("continue", "repair_confirmed"))
        self.assertEqual(done.delta, 10)

    def test_a_positive_score_delta_during_the_hold_confirms_without_a_board_read(self):
        # No board-state reader exists yet (#345): the score delta during the hold is the confirmation (#289).
        policy = repair.RepairPolicy()
        policy.decide(repair.RepairView(10.0, "window_a", "board:repair", 500, "open", False), now=10.05)
        done = policy.decide(repair.RepairView(10.4, "window_a", "board:repair", 510, None, False), now=10.42)
        self.assertEqual((done.action, done.reason, done.delta), ("continue", "repair_confirmed", 10))

    def test_zero_delta_without_a_restored_board_is_not_a_capped_award(self):
        # A zero award is logged as capped only once the board is read as restored, never on silence.
        policy = repair.RepairPolicy()
        policy.decide(repair.RepairView(10.0, "window_a", "board:repair", 500, "open", False), now=10.05)
        waiting = policy.decide(repair.RepairView(10.4, "window_a", "board:repair", 500, None, False), now=10.42)
        self.assertEqual(waiting.action, "wait")

    def test_capped_repair_is_logged_at_its_actual_zero_award(self):
        policy = repair.RepairPolicy()
        policy.decide(repair.RepairView(10.0, "window_a", "board:repair", 500, "open", False), now=10.05)
        capped = policy.decide(repair.RepairView(10.6, "window_a", "none", 500, "restored", False), now=10.62)
        self.assertEqual((capped.action, capped.reason, capped.delta), ("continue", "capped_zero_award", 0))

    def test_unconfirmed_repair_is_unresolved_and_not_retried(self):
        policy = repair.RepairPolicy()
        policy.decide(repair.RepairView(10.0, "window_a", "board:repair", 500, "open", False), now=10.05)
        stuck = policy.decide(repair.RepairView(14.0, "window_a", "board:repair", 500, "open", False), now=14.02)
        self.assertEqual(stuck.reason, "repair_unresolved")
        again = policy.decide(repair.RepairView(15.0, "window_a", "board:repair", 500, "open", False), now=15.02)
        self.assertEqual((again.action, again.reason), ("skip", "already_attempted"))

    def test_each_window_is_repaired_once_and_another_window_is_fair_game(self):
        policy = repair.RepairPolicy()
        self.assertEqual(policy.decide(repair.RepairView(10.0, "window_a", "board:repair", 500, "open", False),
                                       now=10.05).action, "use")
        policy.decide(repair.RepairView(10.6, "window_a", "none", 510, "restored", False), now=10.62)
        self.assertEqual(policy.decide(repair.RepairView(12.0, "window_b", "board:repair", 510, "open", False),
                                       now=12.05).action, "use")


if __name__ == "__main__":
    unittest.main()
