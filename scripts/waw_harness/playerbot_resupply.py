"""Combat resupply for a dry Kar98k (#289): walk back to the wall, then buy through ShopPolicy.

Away from the spawn wall the only decision is to walk back, and only when the
equipped Kar98k is low and the 100-point ammo refill is affordable. Every
purchase happens at the spawn wall through ``ShopPolicy``, so the fresh-prompt,
funds and single-debit rules are the ones already verified in #253 and #278.
"""

from __future__ import annotations

from .playerbot_shop import FRESH_S, LOW_AMMO, SHOP_PRICES, ShopDecision, ShopPolicy, ShopView


class ResupplyPolicy:
    def __init__(self, spawn_balance: int):
        self.shop = ShopPolicy(spawn_balance)
        self.journal = self.shop.journal

    def decide(self, view: ShopView, now: float) -> ShopDecision:
        if view.room == "spawn":
            return self.shop.decide(view, now)
        if not view.healthy or not 0 <= now - view.t <= FRESH_S or type(view.balance) is not int:
            return ShopDecision("wait", "stale_or_unknown_hud")
        if view.weapon != "kar98k":
            # A dry or other gun may be replaced by an affordable Kar98k (200) it does not own yet.
            owned = "kar98k" in (view.primaries or ())
            if not owned and type(view.balance) is int and view.balance >= SHOP_PRICES["kar98k:gun"]:
                return self.shop.decision(view, "seek", "wall_gun_affordable", target="kar98k")
            return self.shop.decision(view, "skip", "not_wall_gun")
        if type(view.clip) is not int or type(view.reserve) is not int or min(view.clip, view.reserve) < 0:
            return self.shop.decision(view, "skip", "unknown_ammo")
        if view.ammo_full is True or view.clip + view.reserve > LOW_AMMO:
            return self.shop.decision(view, "skip", "no_refill_needed")
        if view.balance < SHOP_PRICES["kar98k:ammo"]:
            return self.shop.decision(view, "skip", "short_funds")
        return self.shop.decision(view, "seek", "matching_wall_refill", target="kar98k")
