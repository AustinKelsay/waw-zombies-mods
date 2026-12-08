"""Static-facade approach to the Station (#252 take 4 stall).

Decisions come only from the rendered static facade (its bounds and relative height in each
frame) and the bot's own last-seen side. No station coordinate, engine pose or pixel aim is used.
The caller executes each decision through the route's named maneuvers and its one forward piece.
"""
from __future__ import annotations

import math

CENTER_LOW, CENTER_HIGH = .43, .57
HEIGHT_GATE = .42
PIECE_S = .18
# A cue dropout shorter than this holds the view. Take 4's facade detection flickered on alternate
# readings, and the old rule turned the view right on every dropout (576 right-turn packets against
# 69 left) while the facade sat on the left, so it slid off the frame and was never found again.
COAST_S = .6
# Frames show the bot's own input about 0.4 s late (#252 notes: _common.py:113). A reading captured
# before the last command had time to show is held, never acted on: take 5 turned on every reading,
# overshot the band and oscillated (centre 0.60 -> 0.12 -> 0.70 -> 0.07 in 40 s).
LAG_S = .45


TURN_BURST_S = .4


class StationApproach:
    """One decision per rendered reading. Times are the caller's monotonic clock.

    A centring turn is a short burst (about four packets, about 4.4 degrees, inside the band) and a
    forward step is one piece. After either, readings captured before its effect has had time to show
    (``LAG_S``) are held, never acted on again.
    """

    def __init__(self, settle_s: float = LAG_S):
        self.settle_s = settle_s
        self.last_center = None
        self.last_seen_at = None
        self.busy_kind = None
        self.busy_name = None
        self.busy_until = -math.inf
        self.settle_from = -math.inf
        self.lost = False

    def _turn(self, now, name):
        self.busy_kind, self.busy_name = "turn", name
        self.busy_until = now + TURN_BURST_S
        self.settle_from = self.busy_until + self.settle_s
        return ("turn", name)

    def _forward(self, now):
        # A forward piece does not change the bearing, so it only waits for the piece itself to end.
        # The gate may then lag by a little, which is harmless: a few tens of units past the gate.
        self.busy_kind, self.busy_name = "forward", None
        self.busy_until = now + PIECE_S
        self.settle_from = self.busy_until
        return ("forward", PIECE_S)

    def step(self, now: float, reading):
        """``reading``: None when the cue is absent, else {"center", "relative_height", "captured"}.

        ``captured`` is the frame's capture time on the caller's monotonic clock. Returns ("turn", maneuver),
        ("forward", seconds), ("use", None) or ("hold", None).
        """
        if reading is not None:
            # Any cue reading, held or during a committed burst, shows the facade in view and keeps the coast window open.
            self.last_seen_at = now
        if now < self.busy_until:
            return ("turn", self.busy_name) if self.busy_kind == "turn" else ("hold", None)
        if reading is not None:
            captured = reading.get("captured")
            if captured is not None and captured < self.settle_from:
                return ("hold", None)
            self.last_center = reading["center"]
            self.lost = False
            center, height = reading["center"], reading["relative_height"]
            if center < CENTER_LOW:
                return self._turn(now, "reacquire")
            if center > CENTER_HIGH:
                return self._turn(now, "reacquire_right")
            if height >= HEIGHT_GATE:
                return ("use", None)
            return self._forward(now)
        if self.last_seen_at is not None and now - self.last_seen_at <= COAST_S:
            return ("hold", None)
        self.lost = True
        # Turn back toward the side the facade left the frame on: a turn left brings a left-edge facade back.
        if self.last_center is not None and self.last_center < .5:
            return self._turn(now, "reacquire")
        return self._turn(now, "reacquire_right")
