"""Frame-only shopping decisions for the Enhanced Nacht QA route (#253).

A route recognizer or pilot supplies labels of *rendered* facts. None of the
arguments or decisions accepts a probe, position, game log, or hidden draw.
A prompt label denotes the specific item, interaction AND published price,
not merely an outline, location, or a substring of the prompt.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import math


HELP_COST = 1000
SHOP_PRICES = {
    "kar98k:gun": 200, "kar98k:ammo": 100,
    "carbine:gun": 600, "carbine:ammo": 300, "box:spin": 950,
}
WALL_GUNS = {"kar98k", "carbine"}
FRESH_S = .5
WALL_WAIT_S = 2
BOX_WAIT_S = 20  # animation plus bounded offer wait; not engine-time measurement
USE_MS = 80


@dataclass(frozen=True)
class ShopView:
    t: float
    room: str | None
    balance: int | None
    prompt: str | None
    weapon: str | None
    clip: int | None
    reserve: int | None
    ammo_full: bool | None = None
    primaries: tuple[str, ...] = ()
    crossed: bool = False  # visually witnessed crossing, never observer geometry
    offer: str | None = None  # None = generic; "unrecognized" = unreadable
    healthy: bool = True

    @property
    def depleted(self):
        return self.clip == self.reserve == 0


@dataclass(frozen=True)
class ShopDecision:
    action: str
    reason: str
    hold_ms: int = 0


class ShopPolicy:
    """Single bounded Use per transaction; fresh post-action HUD before advancing.

    The caller dispatches an ordinary tap and release, never retries a pending
    decision. Pause combat and neutralize input while shopping. Journal entries
    describe observations/requests, not independent proof of purchase.
    """
    def __init__(self, spawn_balance: int, *, collect_box=False):
        if type(spawn_balance) is not int or spawn_balance < 0:
            raise ValueError("Expected observed spawn HUD balance")
        self.spawn_balance = spawn_balance
        self.collect_box = collect_box
        self.journal = []
        self.pending = None
        self.box_done = False
        self.box_offer_seen = None
        self.last_t = -math.inf
        self.blocked_prompt = None

    def _decision(self, view, action, reason, **fields):
        self.journal.append({"view": asdict(view), "action": action, "reason": reason, **fields})
        return ShopDecision(action, reason, USE_MS if action in {"use", "reload", "switch"} else 0)

    def _start(self, view, phase):
        self.pending = (phase, view)
        return self._decision(view, "use", phase, price=SHOP_PRICES.get(view.prompt),
                              selected_slot=view.weapon)

    def _finish(self, view, reason, **fields):
        phase, before = self.pending
        self.pending = None
        if phase.startswith("box"):
            self.box_done = True
        self.blocked_prompt = before.prompt
        return self._decision(view, "continue", reason, before=asdict(before), **fields)

    def _pending(self, view):
        phase, before = self.pending
        elapsed = view.t - before.t
        if phase == "wall":
            gun, kind = before.prompt.split(":")
            confirmed = (view.weapon == gun and type(view.balance) is int
                         and view.balance == before.balance - SHOP_PRICES[before.prompt]
                         and type(view.clip) is int and type(view.reserve) is int
                         and (kind == "gun" or view.clip + view.reserve > before.clip + before.reserve))
            if confirmed:
                return self._finish(view, "wall_hud_confirmed")
            if elapsed >= WALL_WAIT_S:
                return self._finish(view, "wall_unresolved")
        elif phase == "box_spin":
            # An animation is not receipt. Record the debit evidence separately.
            if view.prompt == "box:trade":
                if self.box_offer_seen is None:
                    self.box_offer_seen = view.t
                if view.offer == "unrecognized" or (view.offer is None and not before.depleted):
                    return self._finish(view, "decline", offer=view.offer)
                if (view.offer is not None and view.offer in before.primaries
                        or view.weapon != before.weapon):
                    return self._finish(view, "decline", offer=view.offer)
                self.pending = ("box_trade", view)
                return self._decision(view, "use", "box_trade", spin_before=asdict(before),
                                      debit_observed=(view.balance == before.balance - 950),
                                      offer=view.offer)
            if elapsed >= BOX_WAIT_S or (view.prompt == "none" and elapsed >= 12):
                return self._finish(view, "timeout")
        else:  # box_trade
            if view.prompt == "none":
                retained = sorted(set(before.primaries) & set(view.primaries))
                replaced = sorted(set(before.primaries) - set(view.primaries))
                granted = sorted(set(view.primaries) - set(before.primaries))
                # Offhands do not occupy a primary slot. The private observer
                # must corroborate their receipt; the HUD cannot invent it.
                return self._finish(view, "trade_hud_observed" if granted else "trade_unresolved",
                                    granted=granted, replaced=replaced, retained=retained)
            if elapsed >= WALL_WAIT_S:
                return self._finish(view, "trade_unresolved")
        return ShopDecision("wait", "await_fresh_result")

    def decide(self, view: ShopView, now: float) -> ShopDecision:
        if (not view.healthy or not 0 <= now - view.t <= FRESH_S or view.t <= self.last_t
                or type(view.balance) is not int or view.balance < 0):
            return ShopDecision("wait", "stale_or_unknown_hud")
        self.last_t = view.t
        if self.pending:
            return self._pending(view)
        if view.prompt != self.blocked_prompt:
            self.blocked_prompt = None
        if view.room == "spawn" and view.balance - self.spawn_balance >= HELP_COST:
            return self._decision(view, "help", "net_funded")
        if view.prompt == self.blocked_prompt:
            return ShopDecision("skip", "already_attempted")
        if view.prompt in SHOP_PRICES and view.prompt != "box:spin" and view.room == "spawn":
            gun, kind = view.prompt.split(":")
            if type(view.clip) is not int or type(view.reserve) is not int or min(view.clip, view.reserve) < 0:
                return self._decision(view, "skip", "unknown_ammo")
            if view.clip == 0 and view.reserve > 0:
                return self._decision(view, "reload", "reserve_available")
            if kind == "ammo" and (view.weapon != gun or view.ammo_full is not False and not view.depleted):
                return self._decision(view, "skip", "wrong_wall_or_no_refill_needed")
            if kind == "gun" and (gun in view.primaries or view.weapon != "colt" or view.clip + view.reserve > 8):
                return self._decision(view, "skip", "loadout_not_depleted")
            if view.balance < SHOP_PRICES[view.prompt]:
                return self._decision(view, "skip", "short_funds")
            return self._start(view, "wall")
        if view.prompt == "box:spin":
            if view.room != "help" or not view.crossed:
                return self._decision(view, "skip", "help_not_crossed")
            if self.box_done:
                return self._decision(view, "skip", "box_already_attempted")
            if view.balance < SHOP_PRICES["box:spin"]:
                return self._decision(view, "skip", "short_funds")
            if len(view.primaries) >= 2 and view.weapon in WALL_GUNS and not view.depleted:
                if self.collect_box or any(gun not in WALL_GUNS for gun in view.primaries):
                    return self._decision(view, "switch", "protect_stock_wall_gun")
                return self._decision(view, "skip", "usable_loadout")
            if not view.depleted and not self.collect_box:
                return self._decision(view, "skip", "usable_loadout")
            return self._start(view, "box_spin")
        return self._decision(view, "skip", "unknown_or_absent_prompt")
