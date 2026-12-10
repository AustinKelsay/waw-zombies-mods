"""Bounded retrace to the last recognized facade pose (#252, take 2 blocker).

Navigation consumes only the route's own dispatched input history: walk key
holds (w/a/s/d) and the effective look packets it sent, integrated through the
signed yaw calibration. The engine pose, zombie positions and pixels never steer
it. A frame only confirms the facade, and the caller checks that between steps.

The retrace replays the exact inverse of that history in reverse order, keeping
the original timing. Turns are counter-turned in the same interleaved sequence,
because reversing a walk step is only correct in the heading it was walked in.
"""
from __future__ import annotations

import math

from waw_harness.playerbot_motion import BIN_S, REVERSAL_DWELL_S

WALK_KEYS = ("w", "a", "s", "d")
OPPOSITE = {"w": "s", "s": "w", "a": "d", "d": "a"}
# Walk speed relative to forward, from take 3's own dvars.json: player_backSpeedScale 0.7,
# player_strafeSpeedScale 0.8 (left and right symmetric). Recorded in retrace.json as evidence.
SPEED_SCALE = {"w": 1.0, "s": 0.7, "a": 0.8, "d": 0.8}
AXIS_OF = {"w": "fwd", "s": "fwd", "a": "lat", "d": "lat"}
# One action may not exceed the port's bound (playerbot.ACTION_MAX_S; a test asserts they agree). An inverse
# hold longer than this is replayed as consecutive pieces of the same key, never as one refused action.
MAX_HOLD_S = .5
# The longest walk key hold recorded from the route's own input: the kite retreat holds s for 650 ms, so the
# record must not cut it to MAX_HOLD_S, or its inverse would undo only part of the walk. A stuck key is still bounded.
MAX_RECORDED_HOLD_S = 1.0
# Hard caps: total replay time (dwell included) and total walking time. Take 2's approach was 18.6 s of
# walking and turning (6.0 s of walk holds), so the time cap must cover that after idle compression.
MAX_RETRACE_S = 24.0
MAX_WALK_S = 8.0
# A pause with no input longer than this is replayed as this long: it moves nothing, only wastes time.
IDLE_GAP_S = .5
# While waiting for the next action the retrace keeps sampling frames this often: take 3 slept through
# a 0.5 s idle wait, which stalled frame delivery and scene labels (both gate motion_envelope).
SAMPLE_S = .15
# A scheduled action this late after a stall is re-timed, never executed as a catch-up burst.
LATE_S = .15
YAW_TOLERANCE_DEG = 3.0
TRIM_MAX_S = 2.0


def walk_history(entries, *, since=-math.inf, until=math.inf):
    """Own walk holds and look packets between ``since`` and ``until``, as (start, kind, arg, dur).

    ``entries`` are the route's dispatched input records ``(t, op, detail)``. A key_up whose
    key_down predates the window is not a full hold and is ignored.
    """
    held, out = {}, []
    for at, op, detail in sorted(entries, key=lambda e: e[0]):
        if not since <= at <= until:
            continue
        if op == "key_down" and detail in WALK_KEYS:
            held.setdefault(detail, at)
        elif op == "key_up" and detail in held:
            start = held.pop(detail)
            out.append((start, "hold", detail, min(MAX_RECORDED_HOLD_S, at - start)))
        elif op == "move_relative":
            dx, dy = (int(v) for v in str(detail).split(","))
            out.append((at, "look", (dx, dy), 0.0))
    return sorted(out, key=lambda row: row[0])


def yaw_deg(entries, *, until=math.inf, yaw_scale: float) -> float:
    """Own view yaw: the effective yaw counts it dispatched, through the signed calibration."""
    if not math.isfinite(yaw_scale) or not yaw_scale:
        raise ValueError("Signed yaw calibration required")
    total = 0.0
    for at, op, detail in entries:
        if at <= until and op == "move_relative":
            total += int(str(detail).split(",")[0]) * yaw_scale
    return total


def compress_idle(history):
    """Shorten input-free pauses to ``IDLE_GAP_S``; kinematics and the action order are unchanged."""
    out, previous_end, previous_orig_end = [], None, None
    for start, kind, arg, dur in sorted(history, key=lambda row: row[0]):
        orig_end = start + (dur if kind == "hold" else 0.0)
        if previous_end is None:
            new_start = start
        else:
            gap = start - previous_orig_end
            new_start = previous_end + min(max(gap, 0.0), IDLE_GAP_S)
        out.append((new_start, kind, arg, dur))
        previous_end = new_start + (dur if kind == "hold" else 0.0)
        previous_orig_end = orig_end
    return out


def replay_schedule(history):
    """Inverse of ``history``: (start, kind, arg, dur) in replay order.

    Walk holds are reversed with their own key speeds: a back hold covers ``SPEED_SCALE["s"]`` of a
    forward hold, so its inverse is a forward hold of ``dur * speed(orig) / speed(inverse)``. Gaps
    between the original actions are kept, except idle pauses (``compress_idle``). Walking the opposite
    key straight after the original key on the same axis is a reversal, so the replay waits out the
    motion dwell first, and later actions shift with it.
    """
    if not history:
        return []
    history = compress_idle(history)
    out, cursor, previous_start = [], 0.0, None
    axis_last = {}
    for start, kind, arg, dur in reversed(history):
        orig_end = start + (dur if kind == "hold" else 0.0)
        if previous_start is not None:
            cursor += max(previous_start - orig_end, 0.0)
        previous_start = start
        if kind == "hold":
            key = OPPOSITE[arg]
            replay = dur * SPEED_SCALE[arg] / SPEED_SCALE[key]
            axis = AXIS_OF[key]
            previous = axis_last.get(axis)
            if previous is not None and previous[0] != key:
                gap = cursor - previous[1]
                if gap < REVERSAL_DWELL_S:
                    cursor += REVERSAL_DWELL_S - gap
            # Equal pieces of the same key, each within the action bound: the total distance is unchanged and the
            # pieces follow each other with no gap, so no reversal (and no dwell) happens between them.
            count = max(1, math.ceil(replay / MAX_HOLD_S - 1e-9))
            piece = replay / count
            for _ in range(count):
                out.append((cursor, "hold", key, piece))
                axis_last[axis] = (key, cursor + piece)
                cursor += piece
        else:
            out.append((cursor, "look", (-arg[0], -arg[1]), 0.0))
    return out


def sample_due(now: float, last_sample: float) -> bool:
    """Whether a frame and scene label must be taken now, so no waiting gap reaches the gate limits."""
    return now - last_sample >= SAMPLE_S


def trim_maneuver(yaw_now: float, yaw_target: float, yaw_scale: float):
    """The named turn that moves own yaw toward the recognized yaw, or None within tolerance."""
    error = yaw_target - yaw_now
    if abs(error) <= YAW_TOLERANCE_DEG:
        return None
    return "reacquire_right" if error * yaw_scale > 0 else "reacquire"


class Retrace:
    """Time-driven replay executor. The caller runs each action and checks the facade between them.

    Times are relative to ``started``. Combat or any other stall shifts the remaining schedule;
    it never executes a backlog of late actions at once.
    """

    def __init__(self, history, *, started: float, yaw_target: float, yaw_scale: float):
        self.started = started
        self.yaw_target = yaw_target
        self.yaw_scale = yaw_scale
        self.limit = None
        self.schedule = []
        walked = 0.0
        for row in replay_schedule(history):
            start, kind, key, dur = row
            if start > MAX_RETRACE_S:
                self.limit = "time_cap"
                break
            if kind == "hold":
                # Distance in forward-equivalent walking seconds: a back hold covers 0.7 of a forward one.
                walked += dur * SPEED_SCALE[key]
                if walked > MAX_WALK_S:
                    self.limit = "walk_cap"
                    break
            self.schedule.append(row)
        self.cursor = 0
        self.shift = 0.0
        self.executed = []
        self.stalls = []
        self.outcome = None

    @property
    def finished(self) -> bool:
        return self.cursor >= len(self.schedule)

    def ready(self, now: float) -> bool:
        """Whether the next action is due, without consuming it (avoids a frame capture per spin)."""
        if self.finished or self.outcome is not None:
            return False
        return now - self.started >= self.schedule[self.cursor][0] + self.shift

    def due(self, now: float):
        """The next action whose time has come, as ("hold", key, dur) or ("look", counts), else None."""
        if self.finished or self.outcome is not None:
            return None
        rel = now - self.started
        start, kind, arg, dur = self.schedule[self.cursor]
        if rel < start + self.shift:
            return None
        late = rel - (start + self.shift)
        if late > LATE_S:
            self.shift += late
            self.stalls.append({"at": round(rel, 3), "retimed_by": round(late, 3)})
        self.cursor += 1
        self.executed.append({"at": round(rel, 3), "kind": kind, "arg": arg, "dur": round(dur, 3)})
        return ("hold", arg, dur) if kind == "hold" else ("look", arg)

    def finish(self, outcome: str) -> None:
        """Record why the replay stopped: ``reacquired``, ``replayed``, or a cap or failure reason."""
        self.outcome = outcome

    def evidence(self) -> dict:
        return {"outcome": self.outcome or ("replayed" if self.finished else "unfinished"),
                "limit": self.limit, "scheduled": len(self.schedule), "executed": len(self.executed),
                "speed_scale": dict(SPEED_SCALE), "max_walk_s": MAX_WALK_S, "max_retrace_s": MAX_RETRACE_S,
                "yaw_target_deg": round(self.yaw_target, 2), "stalls": self.stalls,
                "actions": self.executed}


def check_envelope(schedule) -> dict:
    """Envelope invariants on a replay schedule (#252 movement-v1 limits)."""
    looks = [row for row in schedule if row[1] == "look"]
    holds = [row for row in schedule if row[1] == "hold"]
    spacing = [b[0] - a[0] for a, b in zip(looks, looks[1:])]
    reversal_gaps = []
    last = {}
    for start, _, key, dur in holds:
        axis = AXIS_OF[key]
        previous = last.get(axis)
        if previous is not None and previous[0] != key:
            reversal_gaps.append(start - previous[1])
        last[axis] = (key, start + dur)
    return {"min_look_spacing_s": min(spacing) if spacing else None,
            "min_reversal_gap_s": min(reversal_gaps) if reversal_gaps else None,
            "look_packets": len(looks), "holds": len(holds),
            "look_slot_ok": all(gap >= BIN_S - 1e-9 for gap in spacing),
            "reversal_ok": all(gap >= REVERSAL_DWELL_S - 1e-9 for gap in reversal_gaps)}
