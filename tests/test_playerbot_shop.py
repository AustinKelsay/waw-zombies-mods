"""Scripted rendered-frame shopping controls; no engine or target inputs."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from waw_harness.playerbot_shop import ShopPolicy, ShopView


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
