"""Versioned, calibration-backed camera envelope and dispatch measurements.

This module knows mouse counts, monotonic time and ordinary movement keys only.
It does not consume pixels, world coordinates or gameplay state.
"""
from __future__ import annotations

import math
import time
from collections import deque
from dataclasses import dataclass

MOTION_VERSION = "movement-v2"
BIN_S = .1
# Contract limits checked by measure_motion. Nothing the bot does may exceed them.
TURN_CAP_DEG_S = 100
REVERSAL_DWELL_S = .4

CHANGE_CAP_DEG_S = 30
# The one tunable: the bot's top look speed. Every per-packet cap derives from it, so stepping
# to 90 deg/s is a one-constant change; the contract limits above never move.
MAX_TURN_DEG_PER_S = 60.0
if not 0 < MAX_TURN_DEG_PER_S <= TURN_CAP_DEG_S:
    raise RuntimeError("MAX_TURN_DEG_PER_S must stay within the TURN_CAP_DEG_S contract")
PACKET_DEGREES = MAX_TURN_DEG_PER_S * BIN_S
# The most adjacent packets may differ: the change limit over one bin. The small margin keeps float
# rounding in measure_motion from landing one ulp over the contract.
STEP_DEGREES = CHANGE_CAP_DEG_S * BIN_S * (1 - 1e-9)
# Speed carries over only from the slot just before. A slipped slot starts again from rest.
CONTINUITY_S = BIN_S + .02
# The angle inside which a caller stops asking for look (the combat aim gate). A packet that leaves less than
# this to go must already be within the change limit, because the stop after it is a bin change too.
SETTLE_DEG = 1.5
AXES = (("a", "d"), ("w", "s"))


def _stop_distance(speed):
    """Angle covered braking from ``speed`` to rest, shedding one change-limit step per packet."""
    total, step = 0., speed - STEP_DEGREES
    while step > 0:
        total += step
        step -= STEP_DEGREES
    return total


def _packet_speed(remaining, speed, slack):
    """Speed for one packet: as fast as allowed, but the angle left must still cover the stop.

    ``slack`` is one whole count: a caller's request is rounded to counts, so its angle can exceed the true remainder.
    """
    cap = max(remaining - SETTLE_DEG - slack, STEP_DEGREES)
    low, high = 0., min(remaining, PACKET_DEGREES, speed + STEP_DEGREES, cap)
    for _ in range(60):
        mid = (low + high) / 2
        if remaining - mid >= _stop_distance(mid):
            low = mid
        else:
            high = mid
    # If the request is already shorter than the braking the last packet needs, the change limit wins.
    return max(low, speed - STEP_DEGREES)


def _truncate(count):
    return int(count + math.copysign(1e-9, count))


def _within_bounds(counts, before, scales):
    """The contract's own arithmetic for one packet: the speed cap and the change limit from ``before``."""
    now = counts[0] * scales[0], counts[1] * scales[1]
    return (math.hypot(*now) <= PACKET_DEGREES
            and math.hypot(now[0] - before[0], now[1] - before[1]) <= STEP_DEGREES)


def dwell_clear(key: str, now: float, last_walk) -> bool:
    """May a walk piece press ``key`` now, after the last walk piece ``last_walk`` = ``(key, end)``?

    The previous piece must be up. The same key is no reversal, so it may follow at once. A key change waits the
    reversal dwell after the previous piece ends. ``None`` means no earlier walk piece.
    """
    if last_walk is None:
        return True
    last_key, end = last_walk
    if now < end:
        return False
    return key == last_key or now - end >= REVERSAL_DWELL_S


class MotionEnvelope:
    """One envelope per active input owner; requests never accumulate credit.

    A look request is the angle the caller still wants to turn. The envelope ramps its speed toward the top
    look speed and brakes early enough to stop on that angle, never moving more than STEP_DEGREES between
    packets. Requests are rounded to counts by the caller, so an angle a few counts short is normal.
    """

    def __init__(self, signed_scales, *, clock=time.monotonic):
        if len(signed_scales) != 2 or any(not math.isfinite(s) or not s for s in signed_scales):
            raise ValueError("Two nonzero signed calibration scales required")
        self.scales = tuple(signed_scales)
        self.clock = clock
        self.last_packet = -math.inf
        self.last_counts = (0, 0)
        self.direction = {}
        self.events = []

    @classmethod
    def from_calibration(cls, record, **kwargs):
        axes = record["measurements"]["axes"]
        # Largest measured magnitude is conservative while retaining each sign.
        return cls(tuple(max((axes[axis]["min_deg_per_count"],
                              axes[axis]["max_deg_per_count"]), key=abs)
                         for axis in ("yaw", "pitch")), **kwargs)

    def next_slot_delay(self):
        """Wait for one real packet slot, without accumulated credit."""
        return max(0., self.last_packet + BIN_S + .001 - self.clock())

    def look(self, dx, dy):
        now = self.clock()
        if now - self.last_packet + 1e-9 < BIN_S:
            self.events.append((now, "look_suppressed", "shared camera tick"))
            return (0, 0)
        counts = self._packet(dx, dy, now)
        if any(counts):
            self.last_packet = now
            self.last_counts = counts
        if counts != (dx, dy):
            self.events.append((now, "look_limited", {"requested": [dx, dy], "effective": list(counts)}))
        return counts

    def _packet(self, dx, dy, now):
        """Counts for one packet: the request as far as the top speed and the change limit allow.

        The request is the angle still to cover, so the speed ramps up toward the top speed and brakes
        early enough to stop on the request. Whole-count rounding can break a bound by one count, so the
        result backs off toward the previous packet, which already satisfies every bound.
        """
        sx, sy = self.scales
        previous = self.last_counts if now - self.last_packet <= CONTINUITY_S else (0, 0)
        before = (previous[0] * sx, previous[1] * sy)
        want = (dx * sx, dy * sy)
        remaining = math.hypot(*want)
        speed = math.hypot(*before)
        if remaining:
            heading = (want[0] / remaining, want[1] / remaining)
        elif speed:
            heading = (before[0] / speed, before[1] / speed)
        else:
            return (0, 0)
        aim_speed = _packet_speed(remaining, speed, max(abs(sx), abs(sy)))
        delta = (heading[0] * aim_speed - before[0], heading[1] * aim_speed - before[1])
        reach = math.hypot(*delta)
        if reach > STEP_DEGREES:
            delta = (delta[0] * STEP_DEGREES / reach, delta[1] * STEP_DEGREES / reach)
        # Truncate toward zero, so a quantized packet never grows past the bound. The float nudge keeps an exact
        # whole count (0.44 deg / 0.11) from dropping one count to rounding.
        counts = [_truncate((before[0] + delta[0]) / sx), _truncate((before[1] + delta[1]) / sy)]
        while not _within_bounds(counts, before, self.scales):
            counts = [c - (c > p) + (c < p) for c, p in zip(counts, previous)]
        return tuple(counts)

    def safety_release(self, held, reason="owner release"):
        if held:
            self.events.append((self.clock(), "safety_release", {"reason": reason, "held": list(held)}))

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


def paced_look(owner, counts, *, allowed, sleep=time.sleep):
    """Use the next single shared camera slot without accumulating turn credit.

    A request arriving just before the slot would otherwise be discarded,
    often creating a gap of two probe/capture cycles. Wait at most one slot,
    with no buttons held by this action, and recheck the caller's authority.
    """
    if not allowed():
        return (0, 0)
    envelope = owner.motion
    delay = envelope.next_slot_delay()
    if delay:
        sleep(delay)
    if not allowed():
        return (0, 0)
    return owner.move_relative(*counts)


def _p95(values):
    ordered = sorted(values)
    return ordered[max(0, math.ceil(.95 * len(ordered)) - 1)] if ordered else None


def measure_motion(dispatch, signed_scales, *, start, end, expect_look=True, expected_look_samples=None):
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
            if b - a > .15 + 1e-9] if expect_look else []
    missing = max(0, expected_look_samples - len(rates)) if expected_look_samples is not None else 0
    peak = max(rates, default=0.)
    p95 = _p95(changes)
    return {"version": MOTION_VERSION, "bin_s": BIN_S, "look_samples": len(rates),
            "velocity_change_samples": len(changes), "peak_turn_deg_s": peak,
            "p95_turn_deg_s": _p95(rates), "p95_velocity_change_deg_s": p95,
            "reversal_intervals_s": reversals, "moving_fraction": moving_s / (end - start),
            "moving_s": moving_s, "elapsed_s": end - start,
            "dropped_intervals": gaps, "missing_look_samples": missing,
            "passed": bool((rates or not expect_look) and changes and not gaps and not missing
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
    "reacquire_right": (None, 1, 800),
    "reload_walk": ("w", 0, 650),
    "approach": ("w", 0, 650),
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

    def __init__(self, *, max_searches=1):
        if type(max_searches) is not int or not 1 <= max_searches <= 3:
            raise ValueError("Stationary search allows at most three bounded arcs")
        self.max_searches = max_searches
        self.last_frame = -math.inf
        self.window_since = None
        self.window_left = False
        self.last_action = "wait"
        self.next_at = -math.inf
        self.searches = 0

    def invalidate(self, now):
        """A pause, shove, focus loss, or interaction requires a newer cue."""
        self.last_frame = now
        self.window_since = None
        self.window_left = False
        self.next_at = now
        self.searches = 0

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
            self.searches = 0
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
                action = "wait" if self.searches >= self.max_searches else "reacquire"
                if action == "reacquire":
                    self.searches += 1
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


class ManeuverCursor:
    """Translate a shared named plan to a bounded local-controller chord.

    Deliver only the latest due look, not an accumulated backlog. A caller
    must pass safe=False on stale observation, pause or lost focus; that
    cancels the plan permanently, allowing the independent watchdog to release.
    """

    def __init__(self, name, *, started):
        self.plan = maneuver_plan(name)
        self.started = started
        self.duration = MANEUVERS[name][2] / 1000
        self.last_look = -1
        self.missed_look_slots = []
        self.cancelled = False

    def next_look_delay(self, now):
        """Time to the next unconsumed look slot, with no catch-up credit."""
        if self.cancelled:
            return None
        for offset, operation, _ in self.plan:
            if operation == "move_relative" and offset > self.last_look:
                return max(0., self.started + offset / 1000 - now)
        return None

    def tick(self, now, *, safe=True):
        from waw_harness.playerbot_controls import Chord

        elapsed = now - self.started
        if self.cancelled or not safe or not 0 <= elapsed < self.duration:
            if not self.cancelled and safe and elapsed >= self.duration:
                self.missed_look_slots.extend(offset for offset, op, _ in self.plan
                                              if op == "move_relative" and offset > self.last_look)
            self.cancelled = True
            return Chord()
        controls = {}
        latest = None
        for offset, operation, value in self.plan:
            if offset / 1000 > elapsed:
                break
            if operation == "key_down":
                controls[value] = None
            elif operation == "key_up":
                controls.pop(value, None)
            else:
                latest = offset, value
        look = (0, 0)
        if latest is not None and latest[0] > self.last_look:
            self.missed_look_slots.extend(offset for offset, op, _ in self.plan
                                          if op == "move_relative" and self.last_look < offset < latest[0])
            self.last_look, counts = latest
            # Do not deliver a look from a slot that has already expired.
            if elapsed - self.last_look / 1000 < BIN_S:
                look = tuple(counts)
            else:
                self.missed_look_slots.append(self.last_look)
        return Chord(tuple(controls), look, min(.15, self.duration - elapsed))


def look_clock_pace(cursor, now):
    """Seconds to hold before the next camera frame so the arc's look clock is on time.

    While a look slot is due within the next bin, the caller waits for that slot
    before taking a frame; a frame that arrives late would otherwise push the
    packet a whole frame period late. Once the last slot is out, the arc is held
    until its end, so the next arc's first slot follows on time. Zero otherwise.
    """
    if cursor is None or cursor.cancelled:
        return 0.
    delay = cursor.next_look_delay(now)
    if delay is None:
        delay = max(0., cursor.started + cursor.duration - now)
    return delay if 0 < delay <= BIN_S else 0.


def certify_active_look(track, audit_records):
    """Check actual packets in continuous requested-look segments.

    A sub-100ms request suppressed by the shared envelope is not a dropped
    slot. A gap in the actual packet stream still fails coverage. Deliberate
    idle/phase changes separate episodes. Named route slots are independently
    certified against their dispatched effective counts.
    """
    requests = 0
    suppressed = 0
    missing = 0
    gaps = []
    episode = []

    def finish():
        if not episode:
            return
        packets = [e[0] for row in episode for e in row.get("input", [])
                   if e[1] == "move_relative"]
        first, last = episode[0]["decision_at"], episode[-1]["decision_at"]
        times = [first, *packets, max(last, packets[-1] if packets else last)]
        gaps.extend((a, b) for a, b in zip(times, times[1:]) if b-a > .15 + 1e-9)
        episode.clear()

    for row in track:
        if row.get("decision", {}).get("action") != "look":
            finish()
            continue
        requests += 1
        episode.append(row)
        if any(e[1] == "move_relative" for e in row.get("input", [])):
            continue
        if any(e[1] == "look_suppressed" for e in row.get("motion_events", [])):
            suppressed += 1
        else:
            missing += 1
    finish()
    route_missed = [r for r in audit_records if r["kind"] == "maneuver_missed_slots"]
    route_looks = [r for r in audit_records if r["kind"] == "maneuver_look"]
    route_suppressed = sum(not any(r["effective"]) for r in route_looks)
    route_gaps = []
    last_packet = None
    for record in audit_records:
        kind = record["kind"]
        if (kind == "route_phase" or kind == "gameplay_requested" or kind == "route_idle"
                or kind == "bridge_dispatch" and record.get("owner") == "combat"
                or kind == "maneuver_requested" and record.get("maneuver") in MANEUVERS
                   and not MANEUVERS[record["maneuver"]][1]):
            # These explicitly relinquish route look or request no-look
            # movement. A cursor restart alone is *not* an idle boundary.
            last_packet = None
        elif kind == "maneuver_look":
            at = record.get("packet_at")
            if at is not None:
                if last_packet is not None and at-last_packet > .15 + 1e-9:
                    route_gaps.append((last_packet, at))
                last_packet = at
    return {"active_look_requests": requests, "combat_suppressed_requests": suppressed,
            "missing_active_look_packets": missing, "active_look_gaps": gaps,
            "route_look_requests": len(route_looks), "route_missed_look_slots": route_missed,
            "route_suppressed_requests": route_suppressed,
            "route_active_look_gaps": route_gaps,
            "passed": bool(requests and not missing and not gaps and not route_missed and not route_suppressed and not route_gaps)}
