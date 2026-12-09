"""Bounded advance toward a far zombie, inside the walking envelope (#289 take 1: zero shots at 830-1370 units).

The advance is one forward key press of ``ADVANCE_PIECE_S`` with a rest between pieces. It moves
only when the nearest engine-guided target is beyond ``ADVANCE_RANGE_UNITS``, the camera is already
within ``ADVANCE_AIM_DEG`` of it (so forward walking closes the distance rather than sideways), a
fixed landmark is recognized and the HUD is fresh, and no other input is held. The camera is owned by
the combat controller; the advance plan carries no look packet. Inside the range the kite policy owns
the body. The per-round piece budget bounds the total walk.
"""

from __future__ import annotations

import time

# Beyond this the Kar98k's aim solution cannot land without a long look; kiting or fire owns the body inside it.
ADVANCE_RANGE_UNITS = 700
ADVANCE_AIM_DEG = 20.0
ADVANCE_PIECE_S = 0.4
ADVANCE_REST_S = 0.8
ADVANCE_MAX_PIECES_PER_ROUND = 12
DISPATCH_STEP_S = .05


class AdvancePolicy:
    def __init__(self):
        self.round = None
        self.pieces = 0
        self.last = None
        self.reason = None  # why the last decision refused, or "advance"

    def observe_round(self, number: int) -> None:
        if number != self.round:
            self.round = number
            self.pieces = 0
            self.last = None

    def decide(self, now: float, *, distance: float, aim_error_deg: float, scene: bool,
               hud_healthy: bool, busy: bool) -> str | None:
        self.reason = self._reason(now, distance=distance, aim_error_deg=aim_error_deg, scene=scene,
                                   hud_healthy=hud_healthy, busy=busy)
        if self.reason != "advance":
            return None
        self.pieces += 1
        self.last = now
        return "advance"

    def _reason(self, now, *, distance, aim_error_deg, scene, hud_healthy, busy):
        if not scene:
            return "no_scene"
        if not hud_healthy:
            return "no_hud"
        if busy:
            return "busy"
        if distance <= ADVANCE_RANGE_UNITS:
            return "near"
        if aim_error_deg > ADVANCE_AIM_DEG:
            return "aim_off"
        if self.pieces >= ADVANCE_MAX_PIECES_PER_ROUND:
            return "budget"
        if self.last is not None and now - self.last < ADVANCE_REST_S + ADVANCE_PIECE_S:
            return "rest"
        return "advance"


def dispatch_advance(owner, *, allowed, sleep=time.sleep) -> bool:
    """Hold forward for one piece; the key is always released if it was pressed."""
    attempted = False
    try:
        if not allowed():
            return False
        attempted = True
        if not owner.key_down("w"):
            return False
        elapsed = 0.0
        while elapsed < ADVANCE_PIECE_S and allowed():
            sleep(DISPATCH_STEP_S)
            elapsed += DISPATCH_STEP_S
        return True
    finally:
        if attempted:
            owner.key_up("w")
