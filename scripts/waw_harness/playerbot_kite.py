"""Bounded combat kiting from scenery, HUD, elapsed time and recent input (#289).

The policy never reads zombie positions or frames: its inputs are whether a
fixed landmark is recognized this frame, whether the HUD is fresh and healthy,
the clock, and whether a reload or purchase is in progress. Each choice is one
key press of at most 800 ms. Kite plans carry no camera turn, so the aim owner
keeps the view and the motion envelope (<=100 deg/s turns, >=400 ms between
voluntary reversals) is never widened by kiting.
"""

from __future__ import annotations

from dataclasses import dataclass

# Rest between voluntary maneuvers. It is longer than any kite maneuver, so no
# two key presses overlap.
KITE_INTERVAL_S = 1.2
# Voluntary reversals must be at least this far apart. KITE_INTERVAL_S guarantees it.
REVERSAL_DWELL_S = .4
# An unseen landmark gets this long for the bounded search before the bot stops moving.
SCENE_SEARCH_S = 2.0
# Every third maneuver is a backpedal, so retreats are never consecutive.
RETREAT_EVERY = 3

# Key-only maneuvers: (key, duration_ms). Scene-search turns in MANEUVERS are not used here.
KITE_MANEUVERS = {
    "strafe_left": ("a", 800),
    "strafe_right": ("d", 800),
    "retreat": ("s", 650),
}


@dataclass(frozen=True)
class KiteDecision:
    maneuver: str | None
    reason: str


def kite_plan(name: str):
    """Relative-ms key edges for one kite maneuver; no camera movement."""
    if name not in KITE_MANEUVERS:
        raise ValueError("Unknown kite maneuver")
    key, duration = KITE_MANEUVERS[name]
    return [(0, "key_down", key), (duration, "key_up", key)]


class KitePolicy:
    def __init__(self):
        self.started = None  # start time of the last maneuver, kite or otherwise
        self.count = 0
        self.direction = 0  # -1 left, +1 right, last strafe
        self.scene_lost_at = None

    def decide(self, now: float, *, scene: bool, hud_healthy: bool, busy: bool = False) -> KiteDecision:
        if not hud_healthy:
            return KiteDecision(None, "stale_or_unhealthy_hud")
        if scene:
            self.scene_lost_at = None
        elif self.scene_lost_at is None:
            self.scene_lost_at = now
        if self.scene_lost_at is not None and now - self.scene_lost_at >= SCENE_SEARCH_S:
            return KiteDecision(None, "scenery_lost_bounded_stop")
        if not scene:
            # Nothing to kite from until a fixed landmark is recognized again.
            return KiteDecision(None, "scenery_unseen_search")
        if busy:
            return KiteDecision(None, "busy_input")
        if self.started is not None and now - self.started < KITE_INTERVAL_S:
            return KiteDecision(None, "resting")
        if self.count % RETREAT_EVERY == RETREAT_EVERY - 1:
            name = "retreat"
        else:
            # Each strafe flips direction. The rest interval already exceeds REVERSAL_DWELL_S,
            # so the dwell rule holds by construction rather than by a separate check.
            self.direction = -1 if self.direction >= 0 else 1
            name = "strafe_left" if self.direction < 0 else "strafe_right"
        self.count += 1
        self.started = now
        return KiteDecision(name, "kite")
