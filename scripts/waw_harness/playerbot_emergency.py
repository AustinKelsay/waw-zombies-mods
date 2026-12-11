"""Emergency backpedal without scenery (#289 take 3 round-3 death; orchestrator decision 4).

Kiting needs a recognized landmark. Take 3 recognized the facade on 39 of 3,533 ticks and never in its final
345 s, so the kite policy stayed on ``scenery_unseen_search`` for the whole of round 3. In the last 30 s the bot pressed
no walk key while 3 to 7 zombies closed to 31-52 units: 221 of 280 ticks were ``look``, 9 were knife, 1 was fire, and
86 of the 128 ticks with a zombie inside 64 units read ``weapon_busy``.

The emergency is one bounded backpedal piece of ``EMERGENCY_PIECE_S`` on the back key when the nearest engine-guided
zombie is inside ``EMERGENCY_RANGE_UNITS`` and the bot cannot fire or knife it on that tick. The spacing and budget
are those of the advance (one piece, then a rest; a per-round cap), and the key is always released. The policy reads
no frame for its distance: the range comes from the same engine-guided sample the aim already uses.

Every emergency piece is recorded as ``emergency_retreat``. It is not a kite maneuver and never a landmark witness.
"""

from __future__ import annotations

from .playerbot_advance import ADVANCE_PIECE_S
from .playerbot_motion import dwell_clear

# Inside this the zombie can reach the bot before the rifle or the knife can land (the knife range is 64 units).
EMERGENCY_RANGE_UNITS = 90.0
EMERGENCY_PIECE_S = ADVANCE_PIECE_S
EMERGENCY_REST_S = 0.8
EMERGENCY_MAX_PIECES_PER_ROUND = 12
EMERGENCY_KEY = "s"
MANEUVER = "emergency_retreat"


class EmergencyPolicy:
    def __init__(self):
        self.round = None
        self.pieces = 0
        self.last = None
        self.reason = None  # why the last decision refused, or "emergency"

    def observe_round(self, number: int) -> None:
        if number != self.round:
            self.round = number
            self.pieces = 0
            self.last = None

    def decide(self, now: float, *, distance: float | None, cannot_engage: bool, hud_healthy: bool,
               busy: bool, last_walk_end: float | None, wall_blocked: bool = False,
               last_walk_key: str | None = None) -> bool:
        self.reason = self._reason(now, distance=distance, cannot_engage=cannot_engage, hud_healthy=hud_healthy,
                                   busy=busy, last_walk_end=last_walk_end, wall_blocked=wall_blocked,
                                   last_walk_key=last_walk_key)
        if self.reason != "emergency":
            return False
        self.pieces += 1
        self.last = now
        return True

    def _reason(self, now, *, distance, cannot_engage, hud_healthy, busy, last_walk_end, wall_blocked,
                last_walk_key):
        if distance is None:
            return "no_zombie"
        if distance > EMERGENCY_RANGE_UNITS:
            return "far"
        if not cannot_engage:
            return "can_engage"
        if not hud_healthy:
            return "no_hud"
        if busy:
            return "busy"
        # A backpedal into a window board does nothing but stall: the engine-guided kite plans a sidestep instead.
        if wall_blocked:
            return "wall_blocked"
        if self.pieces >= EMERGENCY_MAX_PIECES_PER_ROUND:
            return "budget"
        if self.last is not None and now - self.last < EMERGENCY_PIECE_S + EMERGENCY_REST_S:
            return "rest"
        # A backpedal may follow a same-key piece at once (no reversal); any other walk waits the reversal dwell.
        if not dwell_clear(EMERGENCY_KEY, now, None if last_walk_end is None else (last_walk_key, last_walk_end)):
            return "walk_dwell"
        return "emergency"
