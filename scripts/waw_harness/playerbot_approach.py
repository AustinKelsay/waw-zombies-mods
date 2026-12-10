"""Bounded spawn-room approach for the guided Kar98k wall buy (#253 no-shooting fix).

The approach walks toward the spawn wall's chalk outline and sweeps for it, so the
rendered prompt can offer the purchase. It is a shop phase, and it hands control back
to the combat/route sequence when one of these holds:

* the wall transaction is resolved (the rendered debit confirmed it, or the HUD never
  resolved it and the policy gave up): control returns after the buy, whatever its
  outcome, rather than walking on into the still-visible outline;
* the outline stays in view for ``OUTLINE_GIVE_UP_S`` without a transaction to resolve;
* the overall bound ``APPROACH_S`` expires.

While the outline is in view, combat windows still run every ``COMBAT_EVERY_S``, so the
approach never starves combat. Only the bounded post-press HUD wait pauses combat, as
ShopPolicy requires.

The planner is pure timing and decision logic. It takes rendered-frame facts (is the
outline recognized, what the shop transaction state is) and returns the next step. It
never reads an engine coordinate, a probe or a private sample.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .playerbot_wallbuy import FRAME_LAG_S

APPROACH_S = 60
# Bounded natural engagement before the first landmark search while the facade is in view (#252).
ENGAGEMENT_S = 85
# A search may start this soon after a spawn approach that ends without the facade in view.
POST_APPROACH_SEARCH_S = 1.0
# Continuous outline-in-view time without a purchase transaction before the approach gives up.
OUTLINE_GIVE_UP_S = 10
COMBAT_WINDOW_S = 1.5
COMBAT_EVERY_S = 4.0
SWEEP_TURN_S = 8
SWEEP_STEP_S = 6
SWEEP = ("reacquire_right", "forward", "reacquire", "forward")

# Transaction states the caller derives from the shop policy after each frame.
NO_TRANSACTION = None
PENDING = "pending"
RESOLVED = "resolved"

END = "end"
SHOP_WAIT = "shop_wait"
COMBAT = "combat"
OUTLINE = "outline"
# A forward piece is held, not taken, until the newest scene reading shows the previous piece (#289 pass 4).
READING_WAIT = "reading_wait"
FORWARD_LAG_S = FRAME_LAG_S
# Longest continuous hold for a settled reading before the approach ends rather than walk on an unread scene.
READING_WAIT_S = 1.0
# An outline centre inside this band is aimed: the approach steps forward there and turns outside it.
CENTRE_BAND = (.42, .58)


@dataclass
class SpawnApproach:
    """One bounded approach. Call ``step`` once per fresh rendered frame."""
    started: float
    bound_s: float = APPROACH_S
    give_up_s: float = OUTLINE_GIVE_UP_S
    end_reason: str | None = None
    steps: list = field(default_factory=list)
    _index: int = 0
    _sweep_until: float = 0.
    _combat_until: float = 0.
    _next_combat: float | None = None
    _outline_since: float | None = None
    _last_forward: float | None = None
    _unread_since: float | None = None

    def __post_init__(self):
        self.bound = self.started + self.bound_s
        self._next_combat = self.started + COMBAT_EVERY_S

    def end(self, reason):
        self.end_reason = reason
        return END

    def step(self, now, *, outline, transaction=NO_TRANSACTION, center=None, reading_t=None):
        """Next action for this frame: END, SHOP_WAIT, COMBAT, READING_WAIT, OUTLINE, or a sweep move.

        ``transaction`` is NO_TRANSACTION before a wall press, PENDING while the press is
        awaiting its HUD reading, and RESOLVED once the policy has finished it (confirmed,
        unresolved, or abandoned).

        ``reading_t`` is the capture time of the newest completed scene reading, or None when there is none
        fresh. A forward piece (an aimed outline step, or the sweep's forward move) is taken only from a reading
        captured at least FORWARD_LAG_S after the previous forward piece, so the approach never walks on a frame
        that does not show its last step. Until then it returns READING_WAIT and does not move.
        """
        if self.end_reason is None:
            if transaction == RESOLVED:
                return self._record(self.end("purchase_resolved"))
            if now >= self.bound:
                return self._record(self.end("timeout"))
            if (outline and transaction == NO_TRANSACTION and self._outline_since is not None
                    and now - self._outline_since >= self.give_up_s):
                return self._record(self.end("outline_gave_up"))
        if self.end_reason is not None:
            return self._record(END)
        if transaction == PENDING:
            return self._record(SHOP_WAIT)
        if now < self._combat_until:
            return self._record(COMBAT)
        if outline:
            if self._outline_since is None:
                self._outline_since = now
            if now >= self._next_combat:
                self._combat_until = now + COMBAT_WINDOW_S
                self._next_combat = now + COMBAT_EVERY_S
                return self._record(COMBAT)
            if _aimed(center) and not self._take_step(now, reading_t):
                return self._record(self._hold(now))
            self._unread_since = None
            return self._record(OUTLINE)
        self._outline_since = None
        action = self._sweep(now)
        if action == "forward" and not self._take_step(now, reading_t):
            return self._record(self._hold(now))
        self._unread_since = None
        return self._record(action)

    def _take_step(self, now, reading_t) -> bool:
        """Claim one forward piece: False (no movement) unless the newest reading is later than the last piece's lag."""
        if reading_t is None:
            return False
        if self._last_forward is not None and reading_t < self._last_forward + FORWARD_LAG_S:
            return False
        self._last_forward = now
        return True

    def _hold(self, now):
        """No movement this frame. A continuous hold past READING_WAIT_S ends the approach (no blind walking)."""
        if self._unread_since is None:
            self._unread_since = now
        if now - self._unread_since >= READING_WAIT_S:
            return self.end("no_fresh_reading")
        return READING_WAIT

    def _sweep(self, now):
        if now >= self._sweep_until:
            self._index += 1
            name = SWEEP[self._index % len(SWEEP)]
            self._sweep_until = now + (SWEEP_TURN_S if name.startswith("reacquire") else SWEEP_STEP_S)
            if self._index % (2 * len(SWEEP)) == 0:
                self._combat_until = now + COMBAT_WINDOW_S
        return SWEEP[self._index % len(SWEEP)]

    def _record(self, action):
        self.steps.append(action)
        return action


def _aimed(center) -> bool:
    """True when an outline centre is inside CENTRE_BAND, the aimed case where the approach steps forward."""
    return center is not None and CENTRE_BAND[0] <= center <= CENTRE_BAND[1]


def departure_deadline(start: float, approach_ended: float, *, facade_visible: bool) -> float:
    """When the first landmark search may begin.

    While the facade is visible the route keeps its bounded natural engagement. If the spawn approach
    ended with the facade out of view, nothing is gained by waiting, so the search begins right after it.
    """
    if facade_visible:
        return start + ENGAGEMENT_S
    return approach_ended + POST_APPROACH_SEARCH_S


def transaction_state(shop, wall_dispatched: bool):
    """The transaction state the planner needs, from the shop policy after a frame.

    ``wall_dispatched`` is whether a wall press has been made in the approach being planned. Before any press
    there is no transaction; while the policy holds a pending wall purchase it is PENDING;
    otherwise the press has been finished and it is RESOLVED.
    """
    if not wall_dispatched or shop is None:
        return NO_TRANSACTION
    return PENDING if shop.pending is not None else RESOLVED


def spawn_transaction(shop, presses_now: int, presses_at_start: int):
    """The transaction state for one spawn approach: only a press made inside that approach counts (#289 take 13).

    The take-level press count stays above zero after the first press. Comparing it with zero ended every later
    approach (the spawn retries and the resupply trips) RESOLVED on its first step, so none of them walked the wall.
    """
    return transaction_state(shop, presses_now > presses_at_start)
