"""Static-facade approach to the Station (#252 take 4 stall).

Decisions come only from the rendered static facade (its bounds and relative height in each
frame) and the bot's own last-seen side. No station coordinate, engine pose or pixel aim is used.
The caller executes each decision through the route's named maneuvers and its one forward piece.
"""
from __future__ import annotations

CENTER_LOW, CENTER_HIGH = .43, .57
HEIGHT_GATE = .42
PIECE_S = .18
# A cue dropout shorter than this holds the view. Take 4's facade detection flickered on alternate
# readings, and the old rule turned the view right on every dropout (576 right-turn packets against
# 69 left) while the facade sat on the left, so it slid off the frame and was never found again.
COAST_S = .6


class StationApproach:
    """One decision per rendered reading. Times are the caller's monotonic clock."""

    def __init__(self):
        self.last_center = None
        self.last_seen_at = None
        self.lost = False

    def step(self, now: float, reading):
        """``reading``: None when the cue is absent, else {"center", "relative_height"} from a fresh frame.

        Returns ("turn", maneuver), ("forward", seconds), ("use", None) or ("hold", None).
        """
        if reading is not None:
            self.last_center = reading["center"]
            self.last_seen_at = now
            self.lost = False
            center, height = reading["center"], reading["relative_height"]
            if center < CENTER_LOW:
                return ("turn", "reacquire")
            if center > CENTER_HIGH:
                return ("turn", "reacquire_right")
            if height >= HEIGHT_GATE:
                return ("use", None)
            return ("forward", PIECE_S)
        if self.last_seen_at is not None and now - self.last_seen_at <= COAST_S:
            return ("hold", None)
        self.lost = True
        # Turn back toward the side the facade left the frame on: a turn left brings a left-edge facade back.
        if self.last_center is not None and self.last_center < .5:
            return ("turn", "reacquire")
        return ("turn", "reacquire_right")
