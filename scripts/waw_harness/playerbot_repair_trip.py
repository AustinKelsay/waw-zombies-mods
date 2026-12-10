"""Between-waves repair trip to one stock board (#289): a pre-planned walk, one held Use, and a return.

Planning uses static map data only: the stock barricade footprints (tests/fixtures/stock_map_entities.json, written
by scripts/refresh_barricade_footprints.py), the spawn point, and the bot's standing area measured from PR #345's
round-3 track. The walk is dead-reckoned with the walk model in ``playerbot_retrace`` (forward speed, back and strafe
scales, the signed look calibration, one action bound), and the return is the exact inverse of the outbound route.

Live zombie distance may refuse a trip or abort one to combat. It never chooses the window or the route. The repair
prompt is read by the caller from a fresh HUD frame, and no Use is pressed until a labelled ``board:repair`` exemplar
reads (fail closed; the first live take captures the frames). A repair is confirmed only by a positive score delta
during the hold, and every trip is written to the survival evidence.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path

from . import playerbot_repair as repair
from . import playerbot_retrace as retrace

FIXTURE = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "stock_map_entities.json"
# Nacht der Untoten. The window and the walk are for this map only.
MAP_NAME = "nazi_zombie_prototype"

# Forward walk speed: g_speed 190 from the take dvars (playerbot.py, playerbot_retrace.SPEED). The back and strafe
# speeds come from retrace.SPEED_SCALE (take 3 dvars). The walk model is nominal: the reach budget below absorbs error.
SPEED_UNITS_S = 190.0
# Signed look calibration from take 2 (tests/fixtures/playerbot_retrace/take2_post_recognition.json).
YAW_DEG_PER_COUNT = -0.11
# The facing point: this far inside the board origin, on the side away from the exterior goal. The walk aims at the
# board itself and the barricade stops it here. The stock repair trigger has a 36-unit footprint radius on this map.
STAND_INSET_UNITS = 24.0
REACH_MARGIN_UNITS = 8.0
# The bot's usual standing area: the centre of PR #345's round-3 track bounds (x -88..187, y 394..517).
STANDING_CENTRE = (49.5, 455.5)
# The facade pose the route starts from. ASSUMED from the standing area, with its yaw facing the window. Not verified
# against a recognized facade frame: the first live take must confirm it before the route is trusted.
FACADE_ANCHOR = (49.5, 455.5, 180.0)
# Boards on the spawn floor are within this height of the spawn point (the upstairs board sits 100+ units above it).
SPAWN_FLOOR_UNITS = 40.0
# A zombie this close ends the lull for a trip: no trip starts with one inside it, and a walk aborts to combat.
REPAIR_THREAT_UNITS = 400.0
MAX_TRIPS_PER_ROUND = 1
LOOK_MAX_S = 1.5
LOOK_STEP_S = .1
TRIP_MAX_S = 20.0
CAPTURE_MAX_FRAMES = 8
DISPATCH_STEP_S = .05


def _wrap(degrees: float) -> float:
    return (degrees + 180.0) % 360.0 - 180.0


def load_barricades(map_name: str = MAP_NAME, fixture: Path = FIXTURE) -> list[dict]:
    """The stock repair-trigger footprints of one map (the same records the refresh script writes)."""
    data = json.loads(Path(fixture).read_text(encoding="utf-8"))
    return [entry for entry in data[map_name] if "barricade_footprint" in entry]


def choose_window(barricades, *, spawn, centre=STANDING_CENTRE) -> dict:
    """The spawn-floor board nearest the standing area. Static inputs only: no live position enters this."""
    floor = [b for b in barricades if abs(b["origin"][2] - spawn[2]) <= SPAWN_FLOOR_UNITS]
    if not floor:
        raise ValueError("no barricade on the spawn floor")
    return min(floor, key=lambda b: (math.dist(b["origin"][:2], centre), b["targetname"]))


def stand_point(board) -> tuple[float, float, float]:
    """Where the bot stands to repair: inside the board on the side away from its exterior goal, facing it."""
    ox, oy, _ = board["origin"]
    ex, ey, _ = board["barricade_footprint"]["exterior_goal"]
    length = math.hypot(ox - ex, oy - ey)
    ux, uy = (ox - ex) / length, (oy - ey) / length
    sx, sy = ox + ux * STAND_INSET_UNITS, oy + uy * STAND_INSET_UNITS
    return sx, sy, math.degrees(math.atan2(oy - sy, ox - sx))


def plan_route(start, goal, final_yaw: float) -> list[tuple]:
    """Pieces from a facade pose to a goal point, then a turn to the final yaw.

    Each piece is ("turn", look_counts) or ("walk", key, seconds). Walking is forward only, and each walk piece stays
    within the port's one-action bound (retrace.MAX_HOLD_S). The goal is the board itself, not the stand point: the
    barricade stops the bot in front of it, so a walk that is short or long by ~10% still ends inside the reach.
    """
    x, y, yaw = start
    gx, gy = goal
    pieces: list[tuple] = []

    def turn_to(target: float) -> None:
        nonlocal yaw
        counts = round(_wrap(target - yaw) / YAW_DEG_PER_COUNT)
        if counts:
            pieces.append(("turn", counts))
            yaw += counts * YAW_DEG_PER_COUNT

    turn_to(math.degrees(math.atan2(gy - y, gx - x)))
    duration = math.hypot(gx - x, gy - y) / SPEED_UNITS_S
    count = max(1, math.ceil(duration / retrace.MAX_HOLD_S - 1e-9))
    pieces.extend(("walk", "w", duration / count) for _ in range(count))
    turn_to(final_yaw)
    return pieces


def route_length(pieces) -> float:
    """Forward-equivalent walking distance of a route, in units."""
    return sum(piece[2] for piece in pieces if piece[0] == "walk") * SPEED_UNITS_S


def pose_after(pieces, start, *, speed_factor: float = 1.0) -> tuple[float, float, float]:
    """Dead-reckoned pose after the pieces. Same frame as playerbot_retrace (yaw 0 along +x)."""
    x, y, yaw = start
    for piece in pieces:
        if piece[0] == "turn":
            yaw += piece[1] * YAW_DEG_PER_COUNT
            continue
        _, key, duration = piece
        distance = SPEED_UNITS_S * speed_factor * retrace.SPEED_SCALE[key] * duration
        sign = {"w": 1, "s": -1}.get(key, 0)
        side = {"a": 1, "d": -1}.get(key, 0)
        heading = math.radians(yaw)
        x += sign * distance * math.cos(heading) - side * distance * math.sin(heading)
        y += sign * distance * math.sin(heading) + side * distance * math.cos(heading)
    return x, y, yaw


def route_history(pieces, *, start_t: float = 0.0) -> list[tuple]:
    """The outbound route as the dispatched input record that playerbot_retrace replays in reverse."""
    entries, t = [], start_t
    for piece in pieces:
        if piece[0] == "turn":
            entries.append((t, "move_relative", f"{piece[1]},0"))
            continue
        _, key, duration = piece
        entries.append((t, "key_down", key))
        t += duration
        entries.append((t, "key_up", key))
    return entries


def schedule_pieces(rows) -> list[tuple]:
    """Replay-schedule rows from playerbot_retrace as pieces that pose_after can integrate."""
    return [("walk", arg, dur) if kind == "hold" else ("turn", arg[0]) for _, kind, arg, dur in rows]


def trip_gate(*, lull_between: bool, nearest_units, trips_this_round: int, window_attempted: bool):
    """None when a trip may start, else the reason it may not."""
    if not lull_between:
        return "combat_active"
    if nearest_units is not None and nearest_units <= REPAIR_THREAT_UNITS:
        return "zombie_near"
    if trips_this_round >= MAX_TRIPS_PER_ROUND:
        return "round_cap"
    if window_attempted:
        return "already_attempted"
    return None


@dataclass(frozen=True)
class TripObservation:
    """One fresh frame's readings, supplied by the caller. ``nearest_units`` gates and aborts only."""

    t: float
    prompt: str | None
    balance: int | None
    nearest_units: float | None


def _threat(observation: TripObservation) -> bool:
    return observation.nearest_units is not None and observation.nearest_units <= REPAIR_THREAT_UNITS


def _hold(owner, key: str, duration: float, *, observe, clock, sleep):
    """Hold one walk key, stepping so a closing zombie ends it at once. The key is always released."""
    if not owner.key_down(key):
        return "input_refused"
    try:
        elapsed = 0.0
        while elapsed < duration:
            step = min(DISPATCH_STEP_S, duration - elapsed)
            sleep(step)
            elapsed += step
            if _threat(observe()):
                return "zombie_closed"
        return None
    finally:
        owner.key_up(key)


class RepairTrip:
    """One bounded repair trip to one board. ``run`` executes it; every outcome lands in ``pilot.repair_trips``."""

    def __init__(self, board, *, round_number: int, anchor=FACADE_ANCHOR):
        self.board = board
        self.window = board["targetname"]
        self.round_number = round_number
        self.stand = stand_point(board)
        self.target = (board["origin"][0], board["origin"][1])
        self.route = plan_route(anchor, self.target, self.stand[2])
        self.captured = 0
        self.started = None

    def _record(self) -> dict:
        return {"window": self.window, "round": self.round_number, "stand": [round(v, 3) for v in self.stand],
                "route_pieces": len(self.route), "route_units": round(route_length(self.route), 2),
                "gate": None, "start": None, "arrival": None, "prompt_read": None, "captured_frames": 0,
                "use_hold_ms": 0, "balance_before": None, "balance_after": None, "score_delta": None,
                "outcome": None, "abort_reason": None, "return": None, "end": None}

    def run(self, pilot, owner, *, observe, clock, sleep, capture=None) -> dict:
        self.started = clock()
        trips = sum(1 for r in pilot.repair_trips if r["round"] == self.round_number and r["gate"] is None)
        gate = trip_gate(lull_between=pilot.lull.between_waves(clock()), nearest_units=observe().nearest_units,
                         trips_this_round=trips, window_attempted=self.window in pilot.repair.attempted)
        rec = self._record()
        rec["start"] = round(self.started, 3)
        pilot.repair_trips.append(rec)
        if gate:
            return self._close(rec, clock, outcome=f"skipped:{gate}", gate=gate, abort=None)
        abort = self._outbound(owner, observe=observe, clock=clock, sleep=sleep)
        if abort:
            return self._close(rec, clock, outcome=f"aborted:{abort}", gate=None, abort=abort)
        rec["arrival"] = round(clock(), 3)
        abort, decision, last = self._look(pilot, observe=observe, clock=clock, sleep=sleep, capture=capture, rec=rec)
        if abort:
            return self._close(rec, clock, outcome=f"aborted:{abort}", gate=None, abort=abort)
        if decision.action != "use":
            outcome = decision.reason
        else:
            outcome = self._repair(pilot, owner, observe=observe, clock=clock, sleep=sleep, rec=rec, press=last)
        rec["return"] = self._return(owner, observe=observe, clock=clock, sleep=sleep)
        return self._close(rec, clock, outcome=outcome, gate=None, abort=None)

    def _close(self, rec, clock, *, outcome, gate, abort):
        rec["outcome"], rec["gate"], rec["abort_reason"] = outcome, gate, abort
        rec["captured_frames"] = self.captured
        rec["end"] = round(clock(), 3)
        return rec

    def _outbound(self, owner, *, observe, clock, sleep):
        for piece in self.route:
            if _threat(observe()):
                return "zombie_closed"
            if piece[0] == "turn":
                owner.look(piece[1])
                sleep(retrace.SAMPLE_S)
                continue
            reason = _hold(owner, piece[1], piece[2], observe=observe, clock=clock, sleep=sleep)
            if reason:
                return reason
            if clock() - self.started > TRIP_MAX_S:
                return "time_cap"
        return None

    def _look(self, pilot, *, observe, clock, sleep, capture, rec):
        deadline = clock() + LOOK_MAX_S
        while True:
            obs = observe()
            if _threat(obs):
                return "zombie_closed", None, None
            if obs.prompt is None and capture is not None and self.captured < CAPTURE_MAX_FRAMES:
                capture(obs)
                self.captured += 1
            rec["prompt_read"] = obs.prompt
            decision = pilot.repair_plan(t=obs.t, window=self.window, prompt=obs.prompt, balance=obs.balance,
                                         board="open" if obs.prompt == repair.REPAIR_PROMPT else None, now=clock())
            if decision.action == "use" or clock() >= deadline:
                return None, decision, obs
            sleep(LOOK_STEP_S)

    def _repair(self, pilot, owner, *, observe, clock, sleep, rec, press):
        before = press.balance
        rec["balance_before"] = before

        def confirmed() -> bool:
            # Polled between frames by the port's held Use: a positive score delta ends the hold early.
            now = observe()
            return now.balance is not None and before is not None and now.balance > before

        held = owner.hold_use(repair.REPAIR_HOLD_MS / 1000, confirmed)
        rec["use_hold_ms"] = round((held or 0.0) * 1000)
        deadline = clock() + repair.REPAIR_CONFIRM_S
        while True:
            obs = observe()
            post = pilot.repair_plan(t=obs.t, window=self.window, prompt=obs.prompt, balance=obs.balance,
                                     board="open" if obs.prompt == repair.REPAIR_PROMPT else None, now=clock())
            if post.action == "continue" or clock() >= deadline:
                break
            sleep(LOOK_STEP_S)
        rec["balance_after"] = obs.balance
        if before is not None and obs.balance is not None:
            rec["score_delta"] = obs.balance - before
        return post.reason if post.action == "continue" else "repair_unresolved"

    def _return(self, owner, *, observe, clock, sleep):
        """Replay the exact inverse of the outbound route with the retrace executor. A closing zombie stops it."""
        history = retrace.walk_history(route_history(self.route))
        schedule = retrace.Retrace(history, started=clock(), yaw_target=0.0, yaw_scale=YAW_DEG_PER_COUNT)
        while not schedule.finished:
            if _threat(observe()):
                schedule.finish("zombie_closed")
                return schedule.evidence()
            if not schedule.ready(clock()):
                sleep(DISPATCH_STEP_S)
                continue
            action = schedule.due(clock())
            if action[0] == "look":
                owner.look(action[1][0])
                sleep(retrace.SAMPLE_S)
                continue
            _, key, duration = action
            reason = _hold(owner, key, duration, observe=observe, clock=clock, sleep=sleep)
            if reason:
                schedule.finish(reason)
                return schedule.evidence()
        schedule.finish("replayed")
        return schedule.evidence()
