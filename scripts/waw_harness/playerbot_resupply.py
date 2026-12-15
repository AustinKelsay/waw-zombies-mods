"""Combat resupply for the survival take (#289): walk back to the wall, then buy through ShopPolicy.

Three trips, all decided away from the spawn wall and bought at it:

* (a) Colt only, low on ammo, at least 200 points: walk back for the Kar98k, bounded by ``KAR98K_BUY_TRIES``.
* (b) Kar98k owned and equipped, low on ammo, at least 100 points: walk back for the 100-point refill.
* (c) Colt only, low on ammo, at least 600 points, and the Kar98k buy has used its tries: walk back for the Carbine.

The loadout is HUD-first. A readable HUD field is used as read. An unreadable one (the equipped name,
a dry clip or reserve) is filled from the engine-guided combat sample that the controller already fires
and reloads with, because the HUD readers cannot see a dry clip (0 renders as dim, empty pips), a zero
reserve, or the equipped name in combat (#289 take 5: the Colt sat dry from 74 s with no trip). Owned guns
come only from confirmed wall purchases, never from the HUD: no reader produces HUD primaries.

Every purchase still happens at the spawn wall through ``ShopPolicy``, so the fresh-prompt, funds, held-Use
and single-debit rules stay as verified in #253, #278 and #350. The HUD debit confirms each purchase.
"""

from __future__ import annotations

import dataclasses

from .playerbot_shop import (COMBINED_WALL, FRESH_S, LOW_AMMO, SHOP_PRICES, ShopDecision, ShopPolicy, ShopView,
                             resolve_combined)

# Bounded Kar98k gun presses (spawn and trips together) before the Carbine is considered.
KAR98K_BUY_TRIES = 3
# The engine-guided sample is used for a fill only when it is this recent, on the HUD's clock.
SAMPLE_FRESH_S = 1.0
# Engine weapon ids from the combat sample to the HUD/shop names.
ENGINE_GUN_NAMES = {
    "zombie_colt": "colt", "colt": "colt",
    "kar98k": "kar98k", "zombie_kar98k": "kar98k",
    "zombie_m1carbine": "carbine", "carbine": "carbine",
}


def engine_loadout(sample, t: float):
    """``(weapon, clip, stock)`` from the newest engine-guided sample, or Nones when stale, absent or invalid."""
    if not isinstance(sample, dict):
        return None, None, None
    ended = sample.get("ended")
    if type(ended) not in (int, float) or not abs(t - ended) <= SAMPLE_FRESH_S:
        return None, None, None
    clip, stock = sample.get("clip"), sample.get("stock")
    clip = clip if type(clip) is int and clip >= 0 else None
    stock = stock if type(stock) is int and stock >= 0 else None
    return ENGINE_GUN_NAMES.get(sample.get("weapon")), clip, stock


def refill_view(t, label, balance, sample, *, owned):
    """A stopped refill check uses the exact frame and one sample of the gun in hand.

    Keep the new ammo count even when it is too high for another purchase.
    The pending shop needs it to confirm that the previous refill worked.
    """
    weapon, clip, stock = engine_loadout(sample, t)
    prompt = None
    if label == COMBINED_WALL:
        prompt = resolve_combined(label, owned=owned, weapon=weapon, engine_clip=clip,
                                  engine_stock=stock, balance=balance)
    return ShopView(t, "spawn", balance, prompt, weapon, clip, stock, ammo_full=False if prompt else None)


def loadout_view(hud: ShopView, sample, *, guns_owned=()) -> ShopView:
    """A HUD-first ShopView: readable HUD fields stay, unreadable ones come from the engine sample.

    ``guns_owned`` is the confirmed purchase set (see ``confirmed_guns``). The Colt is the spawn loadout.
    ``ammo_full`` is set False only when the engine fill says the gun is low, so the wall refill rule
    can see that a partly loaded gun needs ammo. A HUD ``ammo_full`` is never overridden.
    """
    weapon, engine_clip, engine_stock = engine_loadout(sample, hud.t)
    clip = hud.clip if type(hud.clip) is int else engine_clip
    reserve = hud.reserve if type(hud.reserve) is int else engine_stock
    filled = (type(hud.clip) is not int and clip is not None) or (type(hud.reserve) is not int and reserve is not None)
    ammo_full = hud.ammo_full
    if ammo_full is None and filled and type(clip) is int and type(reserve) is int and clip + reserve <= LOW_AMMO:
        ammo_full = False
    owned = ["colt"] + [gun for gun in ("kar98k", "carbine") if gun in guns_owned]
    primaries = tuple(dict.fromkeys(owned + list(hud.primaries or ())))
    return dataclasses.replace(hud, weapon=hud.weapon if hud.weapon is not None else weapon,
                               clip=clip, reserve=reserve, ammo_full=ammo_full, primaries=primaries)


def confirmed_guns(journal) -> frozenset:
    """Guns whose wall purchase a HUD debit confirmed. This is the only loadout evidence trips use."""
    return frozenset(entry["before"]["prompt"].split(":")[0] for entry in journal
                     if entry.get("reason") == "wall_hud_confirmed"
                     and (entry.get("before") or {}).get("prompt") in ("kar98k:gun", "carbine:gun"))


def gun_presses(journal, prompt: str) -> int:
    """How many Use presses the journal recorded at a wall prompt, spawn and trips together."""
    return sum(1 for entry in journal
               if entry.get("action") == "use" and (entry.get("view") or {}).get("prompt") == prompt)


def latest_sample(track):
    """The newest engine-guided sample in a combat track, or None."""
    for row in reversed(track or ()):
        sample = row.get("sample") if isinstance(row, dict) else None
        if sample:
            return sample
    return None


class ResupplyPolicy:
    def __init__(self, spawn_balance: int):
        self.shop = ShopPolicy(spawn_balance)
        self.journal = self.shop.journal

    def decide(self, view: ShopView, now: float, *, kar98k_tries: int = 0, may_have_debited: bool = False) -> ShopDecision:
        if view.room == "spawn":
            return self.shop.decide(view, now)
        if not view.healthy or not 0 <= now - view.t <= FRESH_S or type(view.balance) is not int:
            return ShopDecision("wait", "stale_or_unknown_hud")
        if view.primaries is None:
            # An unread loadout asks for nothing: a Kar98k already bought must never be requested again (#289 take 1).
            return self.shop.decision(view, "skip", "unknown_loadout")
        owned_wall_guns = [gun for gun in ("kar98k", "carbine") if gun in view.primaries]
        if owned_wall_guns:
            return self._refill(view, owned_wall_guns)
        # Colt only: no wall gun is confirmed, so the next gun is a trip, bounded and never over a pressed-but-unresolved buy.
        if may_have_debited:
            return self.shop.decision(view, "skip", "press_may_have_debited")
        if type(view.clip) is not int or type(view.reserve) is not int or min(view.clip, view.reserve) < 0:
            return self.shop.decision(view, "skip", "unknown_ammo")
        if view.clip + view.reserve > LOW_AMMO:
            return self.shop.decision(view, "skip", "no_refill_needed")
        if kar98k_tries < KAR98K_BUY_TRIES:
            if view.balance >= SHOP_PRICES["kar98k:gun"]:
                return self.shop.decision(view, "seek", "wall_gun_affordable", target="kar98k")
            return self.shop.decision(view, "skip", "short_funds")
        if view.balance >= SHOP_PRICES["carbine:gun"]:
            return self.shop.decision(view, "seek", "carbine_after_kar98k_failed", target="carbine")
        return self.shop.decision(view, "skip", "kar98k_tries_exhausted")

    def _refill(self, view: ShopView, owned_wall_guns) -> ShopDecision:
        """A refill is bought for the equipped wall gun only, because the wall refills the gun in hand."""
        if view.weapon not in owned_wall_guns:
            reason = "unknown_weapon" if view.weapon is None else "not_wall_gun"
            return self.shop.decision(view, "skip", reason)
        if type(view.clip) is not int or type(view.reserve) is not int or min(view.clip, view.reserve) < 0:
            return self.shop.decision(view, "skip", "unknown_ammo")
        if view.ammo_full is True or view.clip + view.reserve > LOW_AMMO:
            return self.shop.decision(view, "skip", "no_refill_needed")
        if view.balance < SHOP_PRICES[view.weapon + ":ammo"]:
            return self.shop.decision(view, "skip", "short_funds")
        return self.shop.decision(view, "seek", "matching_wall_refill", target=view.weapon)
