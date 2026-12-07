"""Versioned, calibration-backed camera envelope and dispatch measurements.

This module knows mouse counts, monotonic time and ordinary movement keys only.
It does not consume pixels, world coordinates or gameplay state.
"""
from __future__ import annotations

import math
import time
from collections import deque
from dataclasses import dataclass

MOTION_VERSION = "movement-v1"
BIN_S = .1
TURN_CAP_DEG_S = 100
REVERSAL_DWELL_S = .4
CHANGE_CAP_DEG_S = 30
# Conservative per-packet bound: even two opposite adjacent single-packet
# velocities differ by at most 30 deg/s, including quantization and idle bins.
PACKET_DEGREES = CHANGE_CAP_DEG_S * BIN_S / 2
AXES = (("a", "d"), ("w", "s"))


class MotionEnvelope:
    """One envelope per active input owner; requests never accumulate credit."""

    def __init__(self, signed_scales, *, clock=time.monotonic):
        if len(signed_scales) != 2 or any(not math.isfinite(s) or not s for s in signed_scales):
            raise ValueError("Two nonzero signed calibration scales required")
        self.scales = tuple(signed_scales)
        self.clock = clock
        self.last_packet = -math.inf
        self.direction = {}
        self.events = []

    @classmethod
    def from_calibration(cls, record, **kwargs):
        axes = record["measurements"]["axes"]
        # Largest measured magnitude is conservative while retaining each sign.
        return cls(tuple(max((axes[axis]["min_deg_per_count"],
                              axes[axis]["max_deg_per_count"]), key=abs)
                         for axis in ("yaw", "pitch")), **kwargs)

    def look(self, dx, dy):
        now = self.clock()
        magnitude = math.hypot(dx * self.scales[0], dy * self.scales[1])
        if now - self.last_packet + 1e-9 < BIN_S:
            self.events.append((now, "look_suppressed", "shared camera tick"))
            return (0, 0)
        # Truncation toward zero cannot exceed the calibrated angular bound.
        factor = min(1., PACKET_DEGREES / magnitude) if magnitude else 0.
        counts = int(dx * factor), int(dy * factor)
        if any(counts):
            self.last_packet = now
        return counts

    def allow_down(self, key, held):
        now = self.clock()
        for axis in AXES:
            if key not in axis:
                continue
            previous, changed = self.direction.get(axis, (None, -math.inf))
            if key != previous:
                if now - changed < REVERSAL_DWELL_S or any(other != key and other in held for other in axis):
                    self.events.append((now, "reversal_suppressed", key))
                    return False
                self.direction[axis] = key, now
        return True


def _p95(values):
    ordered = sorted(values)
    return ordered[max(0, math.ceil(.95 * len(ordered)) - 1)] if ordered else None


def measure_motion(dispatch, signed_scales, *, start, end):
    """Measure actual owner log entries on half-open host-monotonic bins.

    Look gaps are visible as empty bins. This API measures a continuous
    requested-look segment; callers split intentional idle/pause segments.
    """
    if end <= start:
        raise ValueError("Empty gameplay segment")
    bins = [[0., 0.] for _ in range(math.ceil((end - start) / BIN_S - 1e-9))]
    window = deque()
    rates, reversals, look_times = [], [], []
    distance = 0.
    last_direction = {}
    held = set()
    moving_s = 0.
    last = start
    for at, op, control in dispatch:
        if not start <= at < end:
            continue
        if held:
            moving_s += at - last
        last = at
        if op == "move_relative":
            dx, dy = map(int, control.split(","))
            delta = dx * signed_scales[0], dy * signed_scales[1]
            magnitude = math.hypot(*delta)
            index = min(len(bins) - 1, int((at - start) / BIN_S + 1e-9))
            for axis in range(2):
                bins[index][axis] += delta[axis] / BIN_S
            while window and at - window[0][0] >= BIN_S - 1e-9:
                distance -= window.popleft()[1]
            window.append((at, magnitude))
            distance += magnitude
            rates.append(distance / BIN_S)
            look_times.append(at)
        elif op in ("key_down", "key_up"):
            for axis in AXES:
                if control not in axis:
                    continue
                if op == "key_up":
                    held.discard(control)
                else:
                    prior, changed = last_direction.get(axis, (None, None))
                    if prior != control:
                        if prior is not None:
                            reversals.append(at - changed)
                        last_direction[axis] = control, at
                    held.add(control)
    if held:
        moving_s += end - last
    changes = [math.dist(a, b) for a, b in zip(bins, bins[1:])]
    gaps = [(a, b) for a, b in zip([start, *look_times], [*look_times, end])
            if b - a > .2 + 1e-9]
    peak = max(rates, default=0.)
    p95 = _p95(changes)
    return {"version": MOTION_VERSION, "bin_s": BIN_S, "look_samples": len(rates),
            "velocity_change_samples": len(changes), "peak_turn_deg_s": peak,
            "p95_turn_deg_s": _p95(rates), "p95_velocity_change_deg_s": p95,
            "reversal_intervals_s": reversals, "moving_fraction": moving_s / (end - start),
            "dropped_intervals": gaps, "passed": bool(rates and changes and not gaps
                and peak <= TURN_CAP_DEG_S and p95 <= CHANGE_CAP_DEG_S
                and all(t >= REVERSAL_DWELL_S for t in reversals))}


# The pilot and local visual-policy adapter share the exact same bounded
# maneuver names and ordinary walk-speed input schedule. No sprint key.
MANEUVERS = {
    "strafe_left": ("a", -1, 800),
    "strafe_right": ("d", 1, 800),
    "retreat": ("s", 0, 650),
    "reposition": ("w", 1, 800),
    "reacquire": (None, -1, 800),
    "reload_walk": ("w", 0, 650),
}


def maneuver_plan(name):
    """Relative-ms edges; bounded scene-search turns ramp in and out."""
    if name not in MANEUVERS:
        raise ValueError("Unknown movement maneuver")
    key, turn, duration = MANEUVERS[name]
    plan = [(0, "key_down", key)] if key else []
    if name == "reload_walk":
        plan.extend([(0, "key_down", "r"), (80, "key_up", "r")])
    if turn:
        counts = (4, 6, 8, 10, 10, 8, 6, 4)
        plan.extend((i * 100, "move_relative", [turn * n, 0]) for i, n in enumerate(counts))
    if key:
        plan.append((duration, "key_up", key))
    return sorted(plan, key=lambda edge: edge[0])


@dataclass(frozen=True)
class NavigationCue:
    """Accepted static scenery/HUD labels only, from the frame reader."""
    landmark: str | None
    captured_at: float
    prompt: bool = False
    low_ammo: bool = False


class NavigationPolicy:
    """Bounded scene loop; an unknown landmark never authorizes blind walking."""

    def __init__(self):
        self.last_frame = -math.inf
        self.window_since = None
        self.window_left = False
        self.last_action = "wait"
        self.next_at = -math.inf
        self.searched = False

    def choose(self, cue: NavigationCue, *, now=None):
        now = cue.captured_at if now is None else now
        if (not math.isfinite(cue.captured_at) or cue.captured_at <= self.last_frame
                or not 0 <= now - cue.captured_at < .5):
            return "wait"
        self.last_frame = cue.captured_at
        if cue.prompt:
            return "wait"
        if now < self.next_at:
            return "wait"
        if cue.landmark is not None:
            self.searched = False
        if cue.landmark == "window":
            if self.window_since is None:
                self.window_since = now
                self.window_left = False
            if not self.window_left and now - self.window_since >= 3:
                self.window_left = True  # Do not stay at the same window indefinitely.
                action = "strafe_left"
            else:
                action = "wait"
        else:
            self.window_since = None
            if cue.landmark is None:
                action = "wait" if self.searched else "reacquire"
                self.searched = True
            elif cue.landmark == "recovery":
                action = "reposition"
            elif cue.landmark == "room":
                action = "reload_walk" if cue.low_ammo else (
                    "strafe_right" if self.last_action == "retreat" else "retreat")
            else:
                action = "wait"
        if action != "wait":
            self.last_action = action
            # Voluntary direction changes are independently gated at dispatch.
            self.next_at = now + MANEUVERS[action][2] / 1000
        return action
