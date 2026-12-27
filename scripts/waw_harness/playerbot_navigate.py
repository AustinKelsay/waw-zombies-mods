"""Engine-guided coarse navigation to fixed Nacht targets (#289, operator contract update 2026-12-10).

The navigator steers toward a fixed map target from the test build's own pose (the combat sample's eye and yaw,
read between dispatches). It replaces the open-loop dead reckoning of the FACADE_ANCHOR route, the inverse retrace
replays and the chalk-outline heuristic for the spawn, resupply, repair and fighting-spot moves. It is coarse by
design: it chooses a bearing and one bounded piece at a time. It never presses Use. Every interaction stays behind
the rendered prompt path (playerbot_repair, playerbot_shop), and the walk never teleports or sets a position.

Each tick decides one command from a fresh pose:
  turn  - one look request for the bearing error, paced by the shared MotionEnvelope (60 deg/s top speed, ramped)
  walk  - one forward or strafe key piece (<= 0.5 s, the port's action bound)
  wait  - nothing this tick (a reversal dwell is still running)
  done  - arrived (inside the target's reach, facing it when the target asks for it) or aborted with a reason

Aborts: a zombie inside the threat radius, no engine pose, the time cap, a blocked path after the bounded side-steps,
a turn that does not close, or a refused input. ``drive`` runs a navigation to its end, one piece per fresh
observation, and releases every key on exit. A caller that aborted to combat resumes by starting a new navigation to
the same target from the pose it then reads.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from . import playerbot_retrace as retrace
from .playerbot_motion import REVERSAL_DWELL_S

# Signed look calibration (take 2): degrees of yaw per mouse count. The sign is part of the contract (see
# playerbot_repair_trip, which uses the same constant for its own turns).
YAW_DEG_PER_COUNT = -0.11
# Forward walk speed from the take dvars (g_speed 190), units per second. Strafe and back use retrace.SPEED_SCALE.
SPEED_UNITS_S = 190.0
# The wall-buy prompt reach (about 28 units from the trigger). Barricades and Stations use the same reach.
INTERACT_REACH_UNITS = 28.0
# The fighting spot needs no prompt, only to be near the bot's usual standing area.
FIGHTING_REACH_UNITS = 64.0
# Turning stops inside this error, and a target needing a facing is faced inside it.
TURN_TOL_DEG = 4.0
# Walk forward only while the bearing error is inside this; larger errors turn first.
WALK_ALIGN_DEG = 15.0
# Within this range a lateral offset beyond half the reach is corrected by a strafe piece, not a turn.
STRAFE_RANGE_UNITS = 150.0
PIECE_MAX_S = retrace.MAX_HOLD_S
PIECE_MIN_S = .1
SIDE_STEP_S = .4
# An obstacle is a window with forward walking requested and less than STALL_UNITS of progress.
STALL_WINDOW_S = 1.0
STALL_UNITS = 6.0
MAX_SIDE_STEPS = 4
# A turn is abandoned when the bearing error fails to shrink over this many consecutive turn commands.
TURN_STALL_TICKS = 6
# The threat radius: the same bound the repair trip has always used for a zombie near the walk.
THREAT_UNITS = 400.0
NAV_MAX_S = 45.0
TICK_MAX = 2000
PATH_MAX = 200
TURN_REISSUE_MAX = 80
LOOK_REFUSALS_MAX = 3
# A refused look waits one envelope slot before it is asked again, so a busy camera is not spun on.
REFUSED_LOOK_S = .1
OPPOSITE = {"w": "s", "s": "w", "a": "d", "d": "a"}


def wrap(degrees: float) -> float:
    return (degrees + 180.0) % 360.0 - 180.0


def bearing_deg(dx: float, dy: float) -> float:
    return math.degrees(math.atan2(dy, dx))


def _frame(dx: float, dy: float, yaw_deg: float) -> tuple[float, float]:
    """(lateral, forward) of a planar offset in the heading's frame. Lateral is positive to the right of the heading."""
    yaw = math.radians(yaw_deg)
    forward = dx * math.cos(yaw) + dy * math.sin(yaw)
    lateral = dx * math.sin(yaw) - dy * math.cos(yaw)
    return lateral, forward


@dataclass(frozen=True)
class Target:
    """A fixed map point. ``face`` asks for the bot to end facing the point (a wall buy, Station or board)."""

    name: str
    x: float
    y: float
    z: float | None
    radius: float
    face: bool = False
    # "ground" is the spawn floor, "any" allows any floor (checked by z_tol at arrival), and "upper" is refused up front.
    floor: str = "ground"

    @property
    def xy(self) -> tuple[float, float]:
        return (self.x, self.y)

    @property
    def xyz(self) -> tuple:
        return (self.x, self.y, self.z)


# Nacht der Untoten, from static repo data. Each value is pinned by tests/test_playerbot_navigate.py against its source:
# stock weapon_upgrade and treasure_chest_use triggers (tests/fixtures/stock_map_entities.json), the Station spawn points
# (mod/maps/_bz_stations.gsc), the standing area (playerbot_repair_trip.STANDING_CENTRE). The HELP door is not a named
# entity: it is the midpoint of the stock zombie_door trigger pair, and the first live take must confirm it.
NACHT_TARGETS = {
    "kar98k_wall": Target("kar98k_wall", -206.0, 242.0, 60.0, INTERACT_REACH_UNITS, face=True),
    "m1carbine_wall": Target("m1carbine_wall", -94.0, -412.0, 59.0, INTERACT_REACH_UNITS, face=True),
    "help_door": Target("help_door", 177.0, 590.5, 51.0, INTERACT_REACH_UNITS),
    "mystery_box": Target("mystery_box", -118.0, 694.0, 38.0, INTERACT_REACH_UNITS),
    "station_perks": Target("station_perks", -188.0, 330.0, 24.0, INTERACT_REACH_UNITS, face=True),
    "station_class": Target("station_class", 148.0, 594.0, 153.0, INTERACT_REACH_UNITS, face=True, floor="upper"),
    "station_squad": Target("station_squad", 860.0, 993.0, 9.0, INTERACT_REACH_UNITS, face=True),
    "fighting_spot": Target("fighting_spot", 49.5, 455.5, None, FIGHTING_REACH_UNITS),
}


def target(name: str) -> Target:
    """A named Nacht target. Unknown names are refused, never guessed."""
    return NACHT_TARGETS[name]


def board_target(board) -> Target:
    """A stock barricade as a target: its origin, reached within the repair trigger and faced.

    The repair trigger is a circle of the footprint radius about the origin (refresh_barricade_footprints spawns it
    there), not the 28-unit wall-buy prompt reach. The board's own collision stops the walk about 34 units out on
    Nacht (take 20's two aborted:blocked walks), so a 28-unit arrival could never pass.
    """
    ox, oy, oz = board["origin"]
    radius = float(board["barricade_footprint"]["radius"])
    return Target(board["targetname"], float(ox), float(oy), float(oz), radius, face=True)


@dataclass(frozen=True)
class Command:
    kind: str                     # "turn" | "walk" | "wait" | "done"
    counts: int = 0
    key: str | None = None
    seconds: float = 0.0
    reason: str | None = None


class Navigator:
    """One navigation to one target. ``tick`` decides one command from a fresh pose; it never sleeps or dispatches."""

    def __init__(self, target: Target, *, started: float, yaw_per_count: float = YAW_DEG_PER_COUNT,
                 threat_units: float = THREAT_UNITS, max_s: float = NAV_MAX_S, z_tol: float = 88.0):
        if not math.isfinite(started):
            raise ValueError("A navigation needs a finite start time")
        self.target = target
        self.started = started
        self.yaw_per_count = yaw_per_count
        self.threat_units = threat_units
        self.max_s = max_s
        self.z_tol = z_tol
        self.outcome = None
        self.abort_reason = None
        self.arrival = None
        self.start = None
        self.path = []
        self.pieces = {"turn": 0, "forward": 0, "strafe": 0, "side_step": 0}
        self.turn_applied = 0
        self.side_steps = 0
        self._last_piece = None      # (key, start time)
        self._anchor = None          # [t, x, y, forward_walked] for stall detection
        self._prev_err = None
        self._turn_stalls = 0
        self._side_key = None        # the side chosen for this obstacle, kept for every side-step

    def expired(self, now: float) -> bool:
        return now - self.started > self.max_s

    def tick(self, now: float, eye, yaw, *, nearest_units=None) -> Command:
        if self.outcome is not None:
            return Command("done", reason=self.abort_reason)
        if eye is None or yaw is None:
            return self._abort("no_engine_sample")
        if self.target.floor not in ("ground", "any"):
            return self._abort("other_floor")
        x, y = float(eye[0]), float(eye[1])
        if self.start is None:
            self.start = [round(x, 1), round(y, 1), round(float(yaw), 2)]
        if len(self.path) < PATH_MAX:
            self.path.append([round(now - self.started, 3), round(x, 1), round(y, 1), round(float(yaw), 2)])
        if nearest_units is not None and nearest_units <= self.threat_units:
            return self._abort("zombie_closed")
        if self.expired(now):
            return self._abort("time_cap")
        dx, dy = self.target.x - x, self.target.y - y
        dist = math.hypot(dx, dy)
        err = wrap(bearing_deg(dx, dy) - yaw) if dist > 1e-6 else 0.0
        if dist <= self.target.radius:
            z_diff = None
            if self.target.z is not None and len(eye) >= 3:
                z_diff = abs(float(eye[2]) - float(self.target.z))
                if z_diff > self.z_tol:
                    return self._abort("other_floor")
            if not self.target.face or abs(err) <= TURN_TOL_DEG:
                return self._arrive(dist, z_diff=z_diff)
            return self._turn(err, now)
        lateral, _ = _frame(dx, dy, yaw)
        if self._stalled(now, x, y):
            return self._side_step(now, lateral)
        if abs(err) > WALK_ALIGN_DEG:
            return self._turn(err, now)
        self._prev_err, self._turn_stalls = None, 0
        half = self.target.radius / 2
        if dist <= STRAFE_RANGE_UNITS and abs(lateral) > half:
            key = "d" if lateral > 0 else "a"
            seconds = _clamp((abs(lateral) - half) / (SPEED_UNITS_S * retrace.SPEED_SCALE[key]))
            return self._walk(now, key, seconds, kind="strafe")
        seconds = _clamp((dist - self.target.radius) / SPEED_UNITS_S)
        if self._anchor is not None:
            self._anchor[3] = True
        return self._walk(now, "w", seconds, kind="forward")

    def note_turn(self, requested: int, applied: int) -> None:
        self.turn_applied += int(applied)

    def fail(self, reason: str) -> Command:
        return self._abort(reason)

    def evidence(self) -> dict:
        return {"target": self.target.name, "outcome": self.outcome or "unfinished",
                "abort_reason": self.abort_reason, "start": self.start, "arrival": self.arrival,
                "pieces": dict(self.pieces), "side_steps": self.side_steps,
                "turn_applied_counts": self.turn_applied, "path": list(self.path),
                "path_truncated": len(self.path) >= PATH_MAX}

    def _arrive(self, dist: float, *, z_diff: float | None = None) -> Command:
        self.outcome = "arrived"
        self.arrival = {"units": round(dist, 1), "reach": self.target.radius}
        if z_diff is not None:
            self.arrival["z_diff"] = round(z_diff, 1)
        return Command("done")

    def _abort(self, reason: str) -> Command:
        self.outcome = "aborted"
        self.abort_reason = reason
        return Command("done", reason=reason)

    def _turn(self, err: float, now: float) -> Command:
        counts = round(err / self.yaw_per_count)
        if counts == 0:
            return Command("wait")
        # Turning in place is not walking: a turn restarts the stall window, so it is never read as a blocked path.
        self._anchor = None
        if self._prev_err is not None and abs(err) >= abs(self._prev_err) - 1.0:
            self._turn_stalls += 1
        else:
            self._turn_stalls = 0
        self._prev_err = err
        if self._turn_stalls >= TURN_STALL_TICKS:
            return self._abort("turn_stalled")
        self.pieces["turn"] += 1
        return Command("turn", counts=counts)

    def _walk(self, now: float, key: str, seconds: float, *, kind: str) -> Command:
        last = self._last_piece
        if last is not None and OPPOSITE.get(key) == last[0] and now < last[1] + REVERSAL_DWELL_S:
            return Command("wait")
        self._last_piece = (key, now)
        self.pieces[kind] += 1
        return Command("walk", key=key, seconds=seconds)

    def _stalled(self, now: float, x: float, y: float) -> bool:
        if self._anchor is None:
            self._anchor = [now, x, y, False]
            return False
        t0, x0, y0, walked = self._anchor
        if math.hypot(x - x0, y - y0) >= STALL_UNITS or now - t0 < STALL_WINDOW_S:
            if math.hypot(x - x0, y - y0) >= STALL_UNITS:
                self._anchor = [now, x, y, False]
            return False
        self._anchor = [now, x, y, False]
        return walked

    def _side_step(self, now: float, lateral: float) -> Command:
        """One bounded strafe around an obstacle. The side is chosen once, toward the target, and kept: a wide block
        is cleared by continuing one way, not by stepping back and forth into it."""
        if self.side_steps >= MAX_SIDE_STEPS:
            return self._abort("blocked")
        if self._side_key is None:
            self._side_key = "d" if lateral > 0 else "a"
        command = self._walk(now, self._side_key, SIDE_STEP_S, kind="side_step")
        if command.kind == "walk":
            self.side_steps += 1
        return command


def _clamp(seconds: float) -> float:
    return min(PIECE_MAX_S, max(PIECE_MIN_S, seconds))


def turn_to(owner, counts: int, *, sleep=None, max_reissue: int = TURN_REISSUE_MAX) -> int:
    """Request ``counts`` from the owner until the plan is applied; the envelope paces each packet.

    Returns the applied total. A sign change or an overshoot stops it, and three refusals in a row stop it too; each
    refusal waits one envelope slot first when ``sleep`` is given.
    """
    remaining, total, refusals = counts, 0, 0
    for _ in range(max_reissue):
        if remaining == 0:
            break
        applied = int(owner.look(remaining))
        if applied == 0:
            refusals += 1
            if refusals >= LOOK_REFUSALS_MAX:
                break
            if sleep is not None:
                sleep(REFUSED_LOOK_S)
            continue
        refusals = 0
        if applied * remaining < 0 or abs(applied) > abs(remaining):
            break
        total += applied
        remaining -= applied
    return total


def drive(navigator: Navigator, owner, *, observe, clock, sleep, poll_s: float = .05) -> dict:
    """Run one navigation to its end, one bounded piece per fresh observation. Every key is released on exit.

    ``observe()`` returns an object with ``eye``, ``yaw`` and ``nearest_units`` (the caller's one probe read, taken
    only between dispatches). ``owner.walk(key, seconds)`` and ``owner.look(counts)`` are the one input path.
    """
    try:
        for _ in range(TICK_MAX):
            observation = observe()
            command = navigator.tick(clock(), observation.eye, observation.yaw,
                                     nearest_units=observation.nearest_units)
            if command.kind == "done":
                break
            if command.kind == "turn":
                navigator.note_turn(command.counts, turn_to(owner, command.counts, sleep=sleep))
            elif command.kind == "walk":
                if not owner.walk(command.key, command.seconds):
                    navigator.fail("input_refused")
                    break
            else:
                sleep(poll_s)
        else:
            navigator.fail("tick_cap")
    finally:
        owner.release()
    return navigator.evidence()
