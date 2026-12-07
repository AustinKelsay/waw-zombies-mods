"""Nacht static-scenery adapter for the local bounded navigation policy.

Consumes only the public PlayerPort's rendered frame and accepted HUD labels.
No engine probes, actor recognition, combat decisions or pixel-directed aim.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from waw_harness.capture import Image
from waw_harness.playerbot import VisibleFrame
from waw_harness.playerbot_calibration import recognize_station_landmark
from waw_harness.playerbot_controls import Chord
from waw_harness.playerbot_motion import ManeuverCursor, NavigationCue, NavigationPolicy

INTERACTION_PHASES = frozenset(("price", "crossing", "station", "menu", "paused"))


@dataclass(frozen=True)
class NavigationTick:
    landmark: str | None
    maneuver: str
    chord: Chord


def station_visible(frame: VisibleFrame) -> bool:
    """Conservative fixed facade recognition; no screen coordinate output."""
    if (frame.channels not in (3, 4) or frame.width <= 0 or frame.height <= 0
            or len(frame.pixels) != frame.width * frame.height * frame.channels):
        return False
    stride = frame.width * frame.channels
    rows = [frame.pixels[i:i + stride] for i in range(0, len(frame.pixels), stride)]
    return recognize_station_landmark(Image(frame.width, frame.height, frame.channels, rows))["recognized"]


class VisibleNavigation:
    """Consume a fresh frame for every tick; cancel rather than resume old plans.

    The caller owns input dispatch and must release on neutral chords, including
    when the capture producer stops. Only the calibrated fixed facade is
    recognized directly; other landmark names require accepted HUD/scene labels.
    """

    def __init__(self):
        self.policy = NavigationPolicy()
        self.cursor = None
        self.maneuver = "wait"
        self.last_frame = -math.inf

    def invalidate(self, now):
        if self.cursor is not None:
            self.cursor.tick(now, safe=False)
        self.cursor = None
        self.maneuver = "wait"
        if math.isfinite(now):
            self.last_frame = max(self.last_frame, now)
            self.policy.invalidate(self.last_frame)

    def step(self, frame: VisibleFrame, *, now: float, phase="navigation") -> NavigationTick:
        if phase != "navigation" and phase not in INTERACTION_PHASES:
            raise ValueError("Unknown navigation phase")
        accepted = (math.isfinite(now) and math.isfinite(frame.t_mono)
                    and self.last_frame < frame.t_mono <= now < frame.t_mono + .5)
        if not accepted or phase != "navigation":
            self.invalidate(now)
            return NavigationTick(None, "wait", Chord())
        self.last_frame = frame.t_mono
        labels = dict(frame.hud)
        if labels.get("shop_prompt", "none") != "none":
            self.invalidate(now)
            return NavigationTick(None, "wait", Chord())

        landmark = "recovery" if station_visible(frame) else None
        if landmark is None and labels.get("landmark") in {"window", "room", "wall"}:
            landmark = labels["landmark"]
        if self.cursor is not None:
            if landmark is None and self.maneuver != "reacquire":
                self.invalidate(now)
                return NavigationTick(None, "wait", Chord())
            if self.maneuver == "reacquire" and landmark is not None:
                # No further search turn once the known scene reappears.
                self.invalidate(now)
                return NavigationTick(landmark, "wait", Chord())
            chord = self.cursor.tick(now)
            if not self.cursor.cancelled:
                return NavigationTick(landmark, self.maneuver, chord)
            self.cursor = None

        low_ammo = labels.get("low_ammo") == "true"
        self.maneuver = self.policy.choose(NavigationCue(landmark, frame.t_mono, low_ammo=low_ammo), now=now)
        if self.maneuver == "wait":
            return NavigationTick(landmark, "wait", Chord())
        self.cursor = ManeuverCursor(self.maneuver, started=now)
        return NavigationTick(landmark, self.maneuver, self.cursor.tick(now))
