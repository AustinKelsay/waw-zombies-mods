"""Frame-only shopping decisions for the Enhanced Nacht QA route (#253).

A route recognizer or pilot supplies labels of *rendered* facts. None of the
arguments or decisions accepts a probe, position, game log, or hidden draw.
A prompt label denotes the specific item, interaction AND published price,
not merely an outline, location, or a substring of the prompt.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, replace
import math

from waw_harness.playerbot_hud import shop_labels
from waw_harness.playerbot_ocr import COMBINED_WALL
from waw_harness.playerbot_wallbuy import AMMO_REFILL, DEBIT_SETTLE_MAX_S, REBUY_DEBIT, REFILL_PRICE, ammo_verdict


HELP_COST = 1000
SHOP_PRICES = {
    "kar98k:gun": REBUY_DEBIT, AMMO_REFILL: REFILL_PRICE,
    "carbine:gun": 600, "carbine:ammo": 300, "box:spin": 950,
}
WALL_GUNS = {"kar98k", "carbine"}
# Rendered offer identities, not a query of an in-progress random draw.
PRIMARY_OFFERS = frozenset(("357", "kar98k", "kar98k_scoped", "springfield", "ptrs41",
    "carbine", "garand", "garand_launcher", "gewehr43", "stg44", "thompson", "mp40",
    "doublebarrel", "sawedoff", "trenchgun", "fg42", "mg42", "30cal", "bar",
    "panzerschreck", "flamethrower", "raygun", "arisaka", "type100", "ppsh41",
    "deployable_bar", "wunderwaffe", "acid_sprayer", "cryo_cannon", "multi_crossbow"))
OFFHAND_OFFERS = frozenset(("molotov", "stick_grenade"))
VISUAL_PROMPTS = frozenset((*SHOP_PRICES, "box:trade", "box:spinning", "none"))
FRESH_S = .5
WALL_WAIT_S = 2
BOX_WAIT_S = 20  # animation plus bounded offer wait; not engine-time measurement
USE_MS = 80
# A wall buy's prompt says "Press & hold". Use is held until the rendered -200 debit
# or this bound (playerbot.HOLD_USE_MAX_S); a shorter hold is never assumed. The
# measured requirement is the held time to the observed debit (the PR's hold table).
WALL_HOLD_MS = 2500
# The rendered debit is read this long after the press at most: the settle window of playerbot_wallbuy (take 16 measured
# the settled pair 2.22 s after the press). The window runs from the press, not the decision.
WALL_CONFIRM_S = DEBIT_SETTLE_MAX_S
LOW_AMMO = 8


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
    primaries: tuple[str, ...] | None = None
    crossed: bool = False  # visually witnessed crossing, never observer geometry
    offer: str | None = None  # None = generic; "unrecognized" = unreadable
    healthy: bool = True
    offhands: tuple[tuple[str, int], ...] | None = None

    @classmethod
    def from_labels(cls, t, fields, *, room, crossed=False, healthy=True):
        """Attach only scene-recognized room/crossing and visible HUD labels."""
        labels = validate_visual_labels(fields)
        return cls(t, room, labels.get("visible_score"), labels.get("shop_prompt"),
                   labels.get("equipped"), labels.get("clip"), labels.get("reserve"),
                   ammo_full=labels.get("ammo_full"), primaries=tuple(labels["primaries"]) if labels.get("primaries") is not None else None,
                   crossed=crossed, offer=labels.get("offer"), healthy=healthy,
                   offhands=tuple(labels["offhands"].items()) if labels.get("offhands") is not None else None)

    @property
    def depleted(self):
        return type(self.clip) is int and type(self.reserve) is int and self.clip == self.reserve == 0


@dataclass(frozen=True)
class ShopDecision:
    action: str
    reason: str
    hold_ms: int = 0
    target: str | None = None

    def gameplay_action(self):
        from waw_harness.playerbot import GameplayAction
        return GameplayAction(self.action, self.hold_ms / 1000) if self.hold_ms else None

    def chord(self):
        from waw_harness.playerbot import KEY_ACTIONS
        from waw_harness.playerbot_controls import Chord
        return Chord((KEY_ACTIONS[self.action][0],), hold_s=self.hold_ms / 1000) if self.hold_ms else None


def resolve_combined(label, *, owned: bool, weapon, engine_clip, engine_stock, balance):
    """The purchase a rendered label means once the shop has its state, or None to abstain.

    Only the combined wall offer is resolved. It is ``kar98k:ammo`` when the Kar98k is owned (a HUD-confirmed buy
    earlier in the take), the engine sample shows the gun low (clip + reserve <= LOW_AMMO, #353) and the certified
    balance covers the refill. Every other case abstains: a gun not owned, an unknown or high ammo count, or too few
    points. Other labels pass through unchanged.
    """
    if label != COMBINED_WALL:
        return label
    if not owned or weapon != "kar98k":
        return None
    if (type(engine_clip) is not int or type(engine_stock) is not int
            or min(engine_clip, engine_stock) < 0 or engine_clip + engine_stock > LOW_AMMO):
        return None
    if type(balance) is not int or balance < REFILL_PRICE:
        return None
    return AMMO_REFILL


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
        self.switch_requested = False
        self.last_t = -math.inf
        self.blocked_prompt = None
        self.press_t = None
        # {"before", "price"} while an unconfirmed wall press may still debit (#289 take 15: the -200 landed after the
        # poll window). The next fresh balance settles it before any new purchase is decided.
        self.doubt = None
        # Wall prompts this shop has bought (confirmed, or a late debit settled). A wall gun is offered only while not owned,
        # and the HUD's weapon list can lag a purchase (take 15 kept primaries == ["colt"] after the debit), so it cannot
        # be the only evidence that the gun is owned.
        self.purchased = set()
        # Prompts whose purchase came back as a weapon rebuy: never pressed again in this take (weapon_rebought).
        self.never_repress = set()

    def _decision(self, view, action, reason, *, hold_ms=None, **fields):
        self.journal.append({"view": asdict(view), "action": action, "reason": reason, **fields})
        if hold_ms is None:
            hold_ms = USE_MS if action in {"use", "reload", "switch"} else 0
        return ShopDecision(action, reason, hold_ms, fields.get("target"))

    def decision(self, view, action, reason, **fields):
        """Public journaled decision for resupply and other callers of this policy."""
        return self._decision(view, action, reason, **fields)

    def _start(self, view, phase, *, hold_ms=None):
        self.pending = (phase, view)
        return self._decision(view, "use", phase, hold_ms=hold_ms, price=SHOP_PRICES.get(view.prompt),
                              selected_slot=view.weapon)

    def press_started(self, t, balance=None, *, refill=None):
        """The monotonic time the Use press began; the wall confirmation window runs from here.

        ``balance`` is the score certified on the frame read just before the press. The purchase is judged against it:
        the decision read can be seconds older (take 16 decided at 500, then pressed at 510, and the -200 settled at 310).
        """
        self.press_t = t
        if self.pending is not None and self.pending[0] == "wall" and type(balance) is int:
            phase, view = self.pending
            # Compare the ammo rise with the same pre-press observation as the debit.
            self.pending = (phase, refill if refill is not None else replace(view, balance=balance))

    def can_resupply(self, weapon):
        """The trip planner has a separate policy. Do not send it back for a blocked refill."""
        return self.pending is None and self.doubt is None and f"{weapon}:ammo" not in self.never_repress

    def _wall_elapsed(self, view):
        since = self.press_t if self.press_t is not None else self.pending[1].t
        return view.t - since

    def _finish(self, view, reason, **fields):
        phase, before = self.pending
        self.pending = None
        self.press_t = None
        if phase.startswith("box"):
            self.box_done = True
        if phase == "wall" and reason == "wall_unresolved":
            self._doubt_from(before)
        if phase == "wall" and reason == "wall_hud_confirmed":
            self.purchased.add(before.prompt)
        self.blocked_prompt = before.prompt
        return self._decision(view, "continue", reason, before=asdict(before), **fields)

    def _doubt_from(self, before):
        if type(before.balance) is int and before.prompt in SHOP_PRICES:
            self.doubt = {"before": before.balance, "price": SHOP_PRICES[before.prompt], "prompt": before.prompt}

    def _resolve_doubt(self, view):
        """Settle an unconfirmed wall press by the next fresh balance: a late debit, no debit, or still unknown.

        The balance that reads the price below the pre-press balance is the late debit: the purchase happened and is
        not repeated. The balance still at the pre-press level means nothing was charged. Any other reading (a count in
        progress, or none) keeps the shop waiting, never buying.
        """
        before, price, prompt = self.doubt["before"], self.doubt["price"], self.doubt["prompt"]
        if prompt == AMMO_REFILL and view.balance == before - REBUY_DEBIT:
            return self.record_weapon_rebought(view, debit={"before": before, "settled": view.balance, "late": True})
        if type(view.balance) is int and view.balance == before - price:
            self.doubt = None
            if prompt == AMMO_REFILL:
                # A late debit alone cannot prove that ammo rose.
                self.blocked_prompt = prompt
            else:
                self.purchased.add(prompt)
            return self._decision(view, "skip", "wall_debit_late", before=before, price=price)
        if view.balance == before:
            self.doubt = None
            return None
        return self._decision(view, "skip", "debit_in_doubt", before=before, price=price)

    def record_weapon_rebought(self, view, *, debit):
        """A known rebuy ends the transaction and blocks this refill for the rest of the take."""
        before = asdict(self.pending[1]) if self.pending else self.doubt
        self.pending = self.press_t = self.doubt = None
        self.never_repress.add(AMMO_REFILL)
        self.blocked_prompt = AMMO_REFILL
        return self._decision(view, "skip", "weapon_rebought", before=before, debit=debit)

    def wall_result(self, view, outcome, settle):
        """Close a wall attempt, or keep a confirmed debit pending for the post-press HUD."""
        before = self.pending[1]
        verdict = ammo_verdict(settle, before.prompt, before.balance)
        if verdict == "weapon_rebought":
            return self.record_weapon_rebought(view, debit=settle.summary())
        if outcome.outcome == "pressed" and verdict in ("confirmed", "refill_confirmed"):
            return None
        return self.abandon(view, outcome.outcome, in_doubt=any(e.get("pressed") for e in outcome.trace),
                            debit=settle.summary() if settle is not None else None)

    def _pending(self, view):
        phase, before = self.pending
        elapsed = view.t - before.t
        if phase == "wall":
            if self._wall_elapsed(view) <= 0:
                return ShopDecision("wait", "await_fresh_result")
            gun, kind = before.prompt.split(":")
            # A gun is confirmed by the exact rendered debit alone on a fresh post-press frame
            # (#253). The weapon band is not used: it is unreliable on the wall scenery.
            if kind == "gun":
                confirmed = (type(view.balance) is int
                             and view.balance == before.balance - SHOP_PRICES[before.prompt])
            else:
                confirmed = (view.weapon == gun and type(view.balance) is int
                             and view.balance == before.balance - SHOP_PRICES[before.prompt]
                             and type(view.clip) is int and type(view.reserve) is int
                             and view.clip + view.reserve > before.clip + before.reserve)
            if confirmed:
                return self._finish(view, "wall_hud_confirmed")
            if self._wall_elapsed(view) >= WALL_CONFIRM_S:
                return self._finish(view, "wall_unresolved")
        elif phase == "box_spin":
            # An animation is not receipt. Record the debit evidence separately.
            if view.prompt == "box:trade":
                if (view.offer is not None and view.offer not in PRIMARY_OFFERS | OFFHAND_OFFERS
                        or view.offer is None and not before.depleted):
                    return self._finish(view, "decline", offer=view.offer)
                if (view.offer is not None and view.offer in (before.primaries or ())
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
                retained = replaced = granted = None
                if before.primaries is not None and view.primaries is not None:
                    retained = sorted(set(before.primaries) & set(view.primaries))
                    replaced = sorted(set(before.primaries) - set(view.primaries))
                    granted = sorted(set(view.primaries) - set(before.primaries))
                # Offhands do not occupy a primary slot. The private observer
                # must corroborate their receipt; the HUD cannot invent it.
                offhand = before.offer if before.offer in OFFHAND_OFFERS else None
                received_offhand = (offhand is not None and view.offhands is not None and before.offhands is not None
                                     and dict(view.offhands).get(offhand, 0) > dict(before.offhands).get(offhand, 0))
                return self._finish(view, "trade_hud_observed" if granted or received_offhand else "trade_unresolved",
                                    granted=granted, replaced=replaced, retained=retained,
                                    offhand=offhand if received_offhand else None)
            if elapsed >= WALL_WAIT_S:
                return self._finish(view, "trade_unresolved")
        return ShopDecision("wait", "await_fresh_result")

    def abandon(self, view, reason, *, in_doubt=False, debit=None):
        """Cancel a pending purchase that the newest frame no longer supports; nothing is dispatched.

        ``in_doubt`` says a tap of this purchase was made and not confirmed: its debit is unsettled until a later
        balance reads it (``decide`` resolves it before any new purchase). ``debit`` is the press's settled verdict
        (``DebitSettle.summary()``): a verdict other than ``no_debit`` keeps the doubt open against the press-time balance.
        """
        if self.pending is None:
            return self._decision(view, "skip", reason)
        phase, before = self.pending
        self.pending = None
        self.press_t = None
        self.blocked_prompt = None
        if in_doubt and phase == "wall" and (debit is None or debit.get("state") != "no_debit"):
            self._doubt_from(before)
        fields = {"before": asdict(before), "phase": phase, "in_doubt": in_doubt}
        if debit is not None:
            fields["debit"] = debit
        return self._decision(view, "skip", reason, **fields)

    def decide(self, view: ShopView, now: float) -> ShopDecision:
        if not view.healthy or not 0 <= now - view.t <= FRESH_S or view.t <= self.last_t:
            return ShopDecision("wait", "stale_or_unknown_hud")
        if type(view.balance) is not int or view.balance < 0:
            # An unreadable score cannot confirm a pending wall purchase, but the wait is still
            # bounded by fresh frames: the purchase resolves as unresolved after WALL_WAIT_S (#253).
            if self.pending and self.pending[0] == "wall" and self._wall_elapsed(view) >= WALL_CONFIRM_S:
                self.last_t = view.t
                return self._finish(view, "wall_unresolved")
            return ShopDecision("wait", "stale_or_unknown_hud")
        self.last_t = view.t
        if self.doubt is not None:
            settled = self._resolve_doubt(view)
            if settled is not None:
                return settled
        if self.pending:
            return self._pending(view)
        if view.prompt != self.blocked_prompt:
            self.blocked_prompt = None
        if view.room == "spawn" and view.balance - self.spawn_balance >= HELP_COST:
            return self._decision(view, "help", "net_funded")
        if view.prompt in self.never_repress:
            return self._decision(view, "skip", "weapon_rebought_no_retry")
        if self.blocked_prompt is not None and view.prompt == self.blocked_prompt:
            # Only a readable prompt can be blocked: an unreadable one is unknown, never already attempted (#289 take 1).
            return ShopDecision("skip", "already_attempted")
        if view.prompt in SHOP_PRICES and view.prompt != "box:spin" and view.room == "spawn":
            gun, kind = view.prompt.split(":")
            ammo_known = (type(view.clip) is int and type(view.reserve) is int
                          and min(view.clip, view.reserve) >= 0)
            if kind == "ammo" and not ammo_known:
                return self._decision(view, "skip", "unknown_ammo")
            if ammo_known and view.clip == 0 and view.reserve > 0:
                return self._decision(view, "reload", "reserve_available")
            if kind == "ammo" and (view.weapon != gun or view.ammo_full is True
                                   or view.clip + view.reserve > LOW_AMMO
                                   or view.ammo_full is not False and not view.depleted):
                return self._decision(view, "skip", "wrong_wall_or_no_refill_needed")
            # The first Kar98k is bought at spawn (#253) whatever the clip: the gun offer
            # is rendered only while the gun is not owned, so a recognized offer, its
            # funds and the spawn room are the evidence. A known owned gun is never re-bought.
            if kind == "gun" and (gun in (view.primaries or ()) or view.weapon == gun or view.prompt in self.purchased):
                return self._decision(view, "skip", "loadout_not_depleted")
            if view.balance < SHOP_PRICES[view.prompt]:
                return self._decision(view, "skip", "short_funds")
            return self._start(view, "wall", hold_ms=WALL_HOLD_MS if kind == "gun" else None)
        if view.prompt == "box:spin":
            if view.room != "help" or not view.crossed:
                return self._decision(view, "skip", "help_not_crossed")
            if self.box_done:
                return self._decision(view, "skip", "box_already_attempted")
            if (not view.weapon or type(view.clip) is not int or type(view.reserve) is not int
                    or min(view.clip, view.reserve) < 0):
                return self._decision(view, "skip", "unknown_loadout")
            if view.clip == 0 and view.reserve > 0 and not self.collect_box:
                return self._decision(view, "reload", "reserve_available")
            if view.balance < SHOP_PRICES["box:spin"]:
                return self._decision(view, "skip", "short_funds")
            if len(view.primaries or ()) >= 2 and view.weapon in WALL_GUNS and not view.depleted:
                if any(gun not in WALL_GUNS for gun in (view.primaries or ())) and not self.switch_requested:
                    self.switch_requested = True
                    return self._decision(view, "switch", "protect_stock_wall_gun")
                return self._decision(view, "skip", "usable_loadout")
            if not view.depleted and not self.collect_box:
                return self._decision(view, "skip", "usable_loadout")
            return self._start(view, "box_spin")
        if view.prompt == "none":
            # These are landmark goals, not motion commands or engine coordinates.
            if view.room == "spawn" and type(view.clip) is int and type(view.reserve) is int:
                if view.clip == 0 and view.reserve > 0:
                    return self._decision(view, "reload", "reserve_available")
                if view.weapon == "colt" and view.clip + view.reserve <= LOW_AMMO and view.balance >= 200:
                    return self._decision(view, "seek", "prefer_kar98k", target="kar98k")
                if view.weapon in WALL_GUNS and view.depleted and view.balance >= SHOP_PRICES[view.weapon + ":ammo"]:
                    return self._decision(view, "seek", "matching_wall_refill", target=view.weapon)
            if view.room == "help" and view.crossed:
                if not self.box_done and view.balance >= 950 and (view.depleted or self.collect_box):
                    return self._decision(view, "seek", "box_opportunity", target="box")
                return self._decision(view, "continue", "box_skipped")
        return self._decision(view, "skip", "unknown_or_absent_prompt")


WALL_PROMPTS = frozenset(("kar98k:gun", "kar98k:ammo", "carbine:gun", "carbine:ammo"))


def wall_press_may_have_debited(journal) -> bool:
    """True when a resolved wall press could have debited, so the purchase must not be re-approached (#289 take 5).

    A confirmed press may have debited. An unconfirmed press whose resolving frame still reads the pre-press balance
    or higher shows no debit, so a bounded retry is safe: take 5 pressed at 500 and resolved unconfirmed at 500 on a
    healthy frame, and the spawn gun was never retried. An unreadable or lower balance may be the debit. A tap that was
    made is in doubt until its settle verdict is ``no_debit`` (take 16: prompt_lost while the count was still moving).
    """
    for entry in journal:
        if entry.get("reason") in ("wall_debit_late", "weapon_rebought"):
            return True
        # A tap that was made and not confirmed may still be debited until its settle verdict says no debit (take 16:
        # prompt_lost with the count still in progress, and the spawn retry re-approached the wall).
        if entry.get("in_doubt") and (entry.get("debit") or {}).get("state") != "no_debit":
            return True
        if entry.get("action") != "continue" or entry.get("reason") not in ("wall_hud_confirmed", "wall_unresolved"):
            continue
        if entry["reason"] == "wall_hud_confirmed":
            return True
        before = (entry.get("before") or {}).get("balance")
        after = (entry.get("view") or {}).get("balance")
        if type(before) is not int or type(after) is not int or after < before:
            return True
    return False


def spawn_room_for_prompt(view):
    """A recognized spawn wall prompt is itself the rendered evidence of the spawn room.

    The Kar98k and Carbine walls are the only spawn-room prompts on this route,
    so the exact label places the view. Anything else keeps the caller's room.
    """
    if view.prompt in WALL_PROMPTS:
        return "spawn"
    return view.room


def view_from_frame(t, frame, *, room, crossed=False, weapon_exemplars=(), prompt_exemplars=()):
    """One ShopView from one exact rendered frame; every unreadable field stays None.

    ``room`` and ``crossed`` are scene-recognition results from the caller. The
    HUD readers never invent a prompt, so an unread prompt is not "none".
    """
    labels = shop_labels(frame, weapon_exemplars=weapon_exemplars, prompt_exemplars=prompt_exemplars,
                         room=room, crossed=crossed)
    if labels.get("shop_prompt") == COMBINED_WALL:
        labels.pop("shop_prompt")  # Only the stopped resupply check can resolve this offer.
    return ShopView.from_labels(t, labels or {"clip": None}, room=room, crossed=crossed)


def validate_visual_labels(fields):
    """Validated JSON labels for exact captured frames, with unknowns preserved."""
    allowed = {"shop_prompt", "visible_score", "equipped", "clip", "reserve",
               "ammo_full", "primaries", "offer", "offhands"}
    if not isinstance(fields, dict) or not fields or not fields.keys() <= allowed:
        raise ValueError("Unknown shopping frame labels")
    for key, value in fields.items():
        if value is None:
            continue
        if key in {"visible_score", "clip", "reserve"}:
            valid = type(value) is int and value >= 0
        elif key == "ammo_full":
            valid = type(value) is bool
        elif key == "shop_prompt":
            valid = isinstance(value, str) and value in VISUAL_PROMPTS
        elif key in {"equipped", "offer"}:
            valid = isinstance(value, str) and bool(value.strip())
        elif key == "primaries":
            valid = isinstance(value, list) and all(isinstance(x, str) and x for x in value)
        else:
            valid = (isinstance(value, dict) and all(isinstance(k, str) and type(v) is int and v >= 0
                                                     for k, v in value.items()))
        if not valid:
            raise ValueError("Invalid shopping frame label: " + key)
    return dict(fields)
