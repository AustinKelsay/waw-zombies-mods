"""Static-facade approach to the Station (#252 take 4 stall).

Decisions come only from the rendered static facade (its bounds and relative height in each
frame) and the bot's own last-seen side. No station coordinate, engine pose or pixel aim is used.
The caller executes each decision through the route's named maneuvers and its one forward piece.
"""
from __future__ import annotations

import math

CENTER_LOW, CENTER_HIGH = .43, .57
HEIGHT_GATE = .42
# Once the facade reads at the Use distance, the frame centre only needs to stay inside this wider
# band: close up the facade fills the view and drifts off centre (#319 take 1: centre 0.37 at height 0.48).
CLOSE_CENTER_LOW, CLOSE_CENTER_HIGH = .30, .70
PIECE_S = .18
# A cue dropout shorter than this holds the view. Take 4's facade detection flickered on alternate
# readings, and the old rule turned the view right on every dropout (576 right-turn packets against
# 69 left) while the facade sat on the left, so it slid off the frame and was never found again.
COAST_S = .6
# Frames show the bot's own input about 0.4 s late (#252 notes: _common.py:113). A reading captured
# before the last command had time to show is held, never acted on: take 5 turned on every reading,
# overshot the band and oscillated (centre 0.60 -> 0.12 -> 0.70 -> 0.07 in 40 s).
LAG_S = .45


# One burst covers the whole named reacquire ramp (eight 100 ms slots, 0.8 s). Take 2 sent only the first
# four slots (0.4 s) before a 0.45 s settle: about 27 counts/s, so the facade took 20 s to centre.
TURN_BURST_S = .8
# Attempts the Station approach may make per take; each entry waits for a fresh detection.
MAX_ATTEMPTS = 3
# How long a blind sweep turns toward the remembered side before reversing (take 4-6 search timing).
SWEEP_FIRST_S = 7.0


# Middle of the strict recognizer's x region (calibration.STATION_REGION 0.07-0.42). Recovery centres the facade here.
RECOGNIZER_CENTRE = (.07 + .42) / 2


def turn_toward(center: float, target: float = .5) -> str:
    """The turn that moves a facade at ``center`` (0..1 of the frame width) toward ``target``.

    A facade left of the target needs a left turn ("reacquire"): turning left moves the scene right.
    """
    return "reacquire" if center < target else "reacquire_right"


def recovery_turn(center: float) -> str:
    """The turn a recovery search makes for a visible facade: toward the strict recognizer's region, not the frame middle.

    Centring at 0.5 turned a facade at 0.42-0.5 further out of the strict region (#319 take 3).
    """
    return turn_toward(center, RECOGNIZER_CENTRE)


class FacadeMemory:
    """The last rendered sighting of the static facade, shared across the Station and search states.

    It survives the approach controller being recreated and every route phase change. Only the
    frame's own facade centre is stored; no engine data is involved.
    """

    def __init__(self):
        self.last_center = None
        self.last_seen_at = None

    def observe(self, now: float, center: float) -> None:
        self.last_center = center
        self.last_seen_at = now

    def side(self):
        """The maneuver that turns back toward the last sighting, or None if never seen."""
        return None if self.last_center is None else turn_toward(self.last_center)


def sweep_maneuver(memory: FacadeMemory, elapsed: float) -> str:
    """The blind sweep's turn: toward the last-seen side first, then the opposite way."""
    first = memory.side() or "reacquire_right"
    if elapsed < SWEEP_FIRST_S:
        return first
    return "reacquire" if first == "reacquire_right" else "reacquire_right"


def turn_needs_frame(phase_now: str) -> bool:
    """Whether a centring turn must take a new rendered frame before its look packet.

    Only a phase change clears the frame the port needs. An unchanged recovery phase keeps the reading's own
    frame, so a second wait there only stretched the packet cadence (#319 take 2: a 150-180 ms gap at every turn start).
    """
    return phase_now != "recovery"


def station_entry_due(*, now: float, detected: bool, walked: bool, attempts: int, not_before: float,
                      shot: bool = True) -> bool:
    """The Station approach starts only on a fresh facade detection, with the walk coverage, budget and a shot.

    ``shot`` is False until the bot has fired at least once. Without a shot
    there is no post-shot displacement to recover from, so the Station would run before the evidence exists.
    """
    return bool(detected and walked and shot and attempts < MAX_ATTEMPTS and now >= not_before)


class StationApproach:
    """One decision per rendered reading. Times are the caller's monotonic clock.

    A centring turn is a short burst (about four packets, about 4.4 degrees, inside the band) and a
    forward step is one piece. After either, readings captured before its effect has had time to show
    (``LAG_S``) are held, never acted on again.
    """

    def __init__(self, settle_s: float = LAG_S, memory: "FacadeMemory | None" = None):
        self.settle_s = settle_s
        self.memory = memory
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
            if self.memory is not None:
                self.memory.observe(now, reading["center"])
            center, height = reading["center"], reading["relative_height"]
            if height >= HEIGHT_GATE and CLOSE_CENTER_LOW <= center <= CLOSE_CENTER_HIGH:
                # Already at the Use distance: a settling reading still shows the bot is close enough to
                # press. Waiting on it lets the close facade drop to one bar (#319 take 1).
                self.last_center = center
                self.lost = False
                return ("use", None)
            captured = reading.get("captured")
            if captured is not None and captured < self.settle_from:
                return ("hold", None)
            self.last_center = center
            self.lost = False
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
        # Turn back toward the side the facade was last seen on, from the remembered sighting if any.
        if self.memory is not None and self.memory.side() is not None:
            return self._turn(now, self.memory.side())
        if self.last_center is not None:
            return self._turn(now, turn_toward(self.last_center))
        return self._turn(now, "reacquire_right")
