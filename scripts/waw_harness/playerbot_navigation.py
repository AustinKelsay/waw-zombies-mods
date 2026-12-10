"""Nacht static-scenery adapter for the local bounded navigation policy.

Consumes only the public PlayerPort's rendered frame and accepted HUD labels.
No engine probes, actor recognition, combat decisions or pixel-directed aim.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from waw_harness.capture import Image
from waw_harness.playerbot import FRESH_FRAME_S, ROUTE_PHASES, VisibleFrame
from waw_harness.playerbot_calibration import WIDE_REGION, WIDE_TOLERANCE, recognize_station_landmark
from waw_harness.playerbot_controls import Chord
from waw_harness.playerbot_motion import ManeuverCursor, NavigationCue, NavigationPolicy

@dataclass(frozen=True)
class NavigationTick:
    landmark: str | None
    maneuver: str
    chord: Chord


def valid_frame(frame: VisibleFrame) -> bool:
    return (frame.channels in (3, 4) and frame.width > 0 and frame.height > 0
            and len(frame.pixels) == frame.width * frame.height * frame.channels)


def station_visible(frame: VisibleFrame) -> bool:
    """Conservative fixed facade recognition; no screen coordinate output."""
    return station_scene(frame)["recognized"]


def station_scene(frame: VisibleFrame, *, wide=False):
    """Recognize the fixed facade using the calibrated shape thresholds.

    The wide cue (#344) searches WIDE_REGION and accepts the facade over the
    distance range measured on the #289 labelled set (WIDE_TOLERANCE). It is only
    a navigation cue. Recovery certification still requires the calibrated narrow
    facade to be recognized in a fresh frame.
    """
    if not valid_frame(frame):
        return {"recognized": False, "lit_pixels": 0}
    stride = frame.width * frame.channels
    rows = [frame.pixels[i:i + stride] for i in range(0, len(frame.pixels), stride)]
    image = Image(frame.width, frame.height, frame.channels, rows)
    if wide:
        return recognize_station_landmark(image, region=WIDE_REGION, tolerance=WIDE_TOLERANCE)
    return recognize_station_landmark(image)


def station_approach_cue(scene):
    """Static facade alignment cue, including a close or partly occluded face.

    Unlike the calibrated recovery predicate, an approach cue may be cropped
    by the close camera. It cannot establish a successful reacquisition.
    """
    if scene.get("recognized"):
        return True
    return (scene.get("vertical_bars") in {2, 3}
            and .08 <= scene.get("relative_height", 0) <= .70
            and .18 <= scene.get("aspect", 0) <= .85
            and .10 <= scene.get("fill", 0) <= .65)


def recovery_reposition(scene, previous_maneuver):
    """A partially occluded static facade permits one bounded return arc.

    Two bars never certify recovery. They only support reversing the most
    recent known displacement instead of endlessly turning at the same spot.
    """
    partial = (scene.get("vertical_bars") == 2
               and .08 <= scene.get("relative_height", 0) <= .32
               and .20 <= scene.get("aspect", 0) <= .70
               and .12 <= scene.get("fill", 0) <= .55)
    if not (scene.get("recognized") or partial):
        return None
    return {"strafe_left": "strafe_right", "strafe_right": "strafe_left",
            "retreat": "approach", "reposition": "retreat",
            "reload_walk": "retreat", "approach": "retreat"}.get(previous_maneuver)


class VisibleNavigation:
    """Consume a fresh frame for every tick; cancel rather than resume old plans.

    The caller owns input dispatch and must release on neutral chords, including
    when the capture producer stops. Only the calibrated fixed facade is
    recognized directly; other landmark names require accepted HUD/scene labels.
    """

    def __init__(self):
        self.policy = NavigationPolicy(max_searches=3)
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
        if not valid_frame(frame):
            self.invalidate(now)
            return NavigationTick(None, "wait", Chord())
        labels = dict(frame.hud)
        landmark = "recovery" if phase == "navigation" and station_visible(frame) else None
        if landmark is None and labels.get("landmark") in {"window", "room", "wall"}:
            landmark = labels["landmark"]
        cue = NavigationCue(landmark, frame.t_mono,
                            prompt=labels.get("shop_prompt", "none") != "none",
                            low_ammo=labels.get("low_ammo") == "true")
        return self.step_cue(cue, now=now, phase=phase)

    def step_cue(self, cue: NavigationCue, *, now: float, phase="navigation") -> NavigationTick:
        """Accept only the static-scene/HUD cue from the rendered frame reader."""
        if phase not in ROUTE_PHASES:
            self.invalidate(now)
            raise ValueError("Unknown navigation phase")
        accepted = (math.isfinite(now) and math.isfinite(cue.captured_at)
                    and self.last_frame < cue.captured_at <= now < cue.captured_at + FRESH_FRAME_S)
        if not accepted or phase != "navigation" or cue.prompt:
            self.invalidate(now)
            return NavigationTick(None, "wait", Chord())
        self.last_frame = cue.captured_at
        landmark = cue.landmark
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

        self.maneuver = self.policy.choose(cue, now=now)
        if self.maneuver == "wait":
            return NavigationTick(landmark, "wait", Chord())
        self.cursor = ManeuverCursor(self.maneuver, started=now)
        return NavigationTick(landmark, self.maneuver, self.cursor.tick(now))
