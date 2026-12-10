"""Between-waves repair trip to one stock board (#289): a pre-planned walk, one held Use, and a return.

Planning uses static map data only: the stock barricade footprints (tests/fixtures/stock_map_entities.json, written
by scripts/refresh_barricade_footprints.py), the spawn point, and the facade anchor measured from the bot's own pose
at fresh narrow facade recognitions (tests/fixtures/playerbot_landmark/facade_anchor289.json). The walk is
dead-reckoned with the walk model in ``playerbot_retrace`` (forward speed, back and strafe scales, the signed look
calibration), and the return is the exact inverse of the outbound route.

Every input goes through the caller's one input owner, one bounded action at a time, and each piece is preceded by a
fresh observation. Engine zombie distance is read only between pieces (never while a key or Use is held), and it may
refuse a trip or abort one to combat. It never chooses the window or the route. A trip starts only from a fresh facade
recognition. The repair prompt is read from a fresh HUD frame, and no Use is pressed until a labelled
``board:repair`` exemplar reads (fail closed; the first live take captures the frames). A repair is confirmed only by a
positive score delta during the hold, and every trip is written to the survival evidence.

``RepairLoop`` is the survival loop's entry point: between waves, one trip per round, never while a resupply trip is
pending or the gun is dry (resupply has priority).
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path

from . import playerbot_repair as repair
from . import playerbot_retrace as retrace
from . import playerbot_survival_mode as survival_mode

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
# The facade pose the route starts from (x, y, yaw): the geometric median of the bot's own position, and the circular
# mean of its yaw, at each fresh narrow facade recognition in the #289 night takes (19 rising edges from four takes;
# tests/fixtures/playerbot_landmark/facade_anchor289.json). Measured offline, for choosing this constant only.
# The spread is wide: the median miss from this point is ~109 units against a 28-unit reach, so a dead-reckoned walk
# from any single constant cannot be relied on to reach the window. The first live take must show where the bot stops.
FACADE_ANCHOR = (-6.5, 473.2, -165.1)
# The bot's usual standing area: the centre of PR #345's round-3 track bounds (x -88..187, y 394..517).
STANDING_CENTRE = (49.5, 455.5)
# Boards on the spawn floor are within this height of the spawn point (the upstairs board sits 100+ units above it).
SPAWN_FLOOR_UNITS = 40.0
# A zombie this close ends the lull for a trip: no trip starts with one inside it, and a walk aborts to combat.
REPAIR_THREAT_UNITS = 400.0
MAX_TRIPS_PER_ROUND = 1
# Board trips start from round 2: round 1's boards have not yet been attacked by a wave (#289 pass 4).
REPAIR_FIRST_ROUND = 2
# Seconds between trip checks in a lull (the loop never checks more often than this).
REPAIR_CHECK_S = 2.0
LOOK_STEP_S = .1
# The prompt can take a few observations to read (each costs a frame and an engine sample), so the look is bounded
# in time and in frames: it stops at the deadline, or once CAPTURE_MAX_FRAMES unread frames are saved.
LOOK_MAX_S = 3.0
TRIP_MAX_S = 20.0
CAPTURE_MAX_FRAMES = 8
DISPATCH_STEP_S = .05
# A turn is reissued until the port has applied the planned counts; the motion envelope applies at most one packet
# per request, so a large turn takes several requests.
TURN_REISSUE_MAX = 40


def _wrap(degrees: float) -> float:
    return (degrees + 180.0) % 360.0 - 180.0


def load_barricades(map_name: str = MAP_NAME, fixture: Path = FIXTURE) -> list[dict]:
    """The stock repair-trigger footprints of one map (the same records the refresh script writes)."""
    data = json.loads(Path(fixture).read_text(encoding="utf-8"))
    return [entry for entry in data[map_name] if "barricade_footprint" in entry]


def load_spawn(map_name: str = MAP_NAME, fixture: Path = FIXTURE) -> list[float]:
    """The map's player start (the spawn point), from the same static entity data as the footprints."""
    entities = json.loads(Path(fixture).read_text(encoding="utf-8"))[map_name]
    return next(e["origin"] for e in entities if e["classname"] == "info_player_start")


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


def trip_gate(*, lull_between: bool, nearest_units, trips_this_round: int, window_attempted: bool,
              facade: bool = False, sampled: bool = False, round_number: int | None = None):
    """None when a trip may start, else the reason it may not. Unknown inputs fail closed (no facade, no sample).

    A board trip needs evidence that the boards were attacked: a lull after a cleared wave (RoundLull), and never in
    round 1, where no board has had a wave against it yet (#289 pass 4; no board-state reader exists to test it).
    The trip starts only from a fresh narrow facade recognition (``facade``), so its route is dead-reckoned from the
    scenery-confirmed FACADE_ANCHOR pose, never from engine positions.
    """
    if round_number is not None and round_number < REPAIR_FIRST_ROUND:
        return "round_one"
    if not lull_between:
        return "combat_active"
    if nearest_units is not None and nearest_units <= REPAIR_THREAT_UNITS:
        return "zombie_near"
    if trips_this_round >= MAX_TRIPS_PER_ROUND:
        return "round_cap"
    if window_attempted:
        return "already_attempted"
    if not sampled:
        return "no_engine_sample"
    if not facade:
        return "no_facade"
    return None


@dataclass(frozen=True)
class TripObservation:
    """One fresh observation, read by the caller between input dispatches.

    ``nearest_units`` (engine sample, not a pixel) and ``sampled`` gate and abort the trip only. ``facade`` is the
    narrow facade recognition on this frame. ``prompt`` and ``balance`` come from the newest completed reading.
    """

    t: float
    prompt: str | None
    balance: int | None
    nearest_units: float | None
    facade: bool = False
    sampled: bool = False
    frame: object = None
    # The engine sample's eye and yaw. Grading evidence only (start pose and arrival): never a route or gate input.
    # None without a sample.
    eye: tuple | None = None
    yaw: float | None = None


def observe_frame(frame, reading, sample, *, recognized: bool) -> TripObservation:
    """The caller's one observation: a frame, its newest completed scene reading, and an engine sample or None.

    Prompt and balance come only from the reading's own labels (None when the reading is stale or absent). The engine
    sample supplies only the zombie distance and whether it was read at all.
    """
    labels = reading.labels if reading is not None else {}
    distance, _ = survival_mode.nearest_aim(sample)
    return TripObservation(t=reading.t_mono if reading is not None else frame.t_mono,
                           prompt=labels.get("shop_prompt"), balance=labels.get("visible_score"),
                           nearest_units=distance, facade=bool(recognized and reading is not None),
                           sampled=sample is not None, frame=frame,
                           eye=tuple(sample.eye) if sample is not None else None,
                           yaw=float(sample.yaw) if sample is not None else None)


def _threat(observation: TripObservation) -> bool:
    return observation.nearest_units is not None and observation.nearest_units <= REPAIR_THREAT_UNITS


def _unsafe(observation: TripObservation):
    """The reason to stop before the next piece, or None. Unknown zombie positions stop the trip too."""
    if _threat(observation):
        return "zombie_closed"
    if not observation.sampled:
        return "no_engine_sample"
    return None


class RepairTrip:
    """One bounded repair trip to one board. ``run`` executes it; every outcome lands in ``pilot.repair_trips``.

    ``owner`` is the one input path: ``walk(key, seconds)`` (one bounded press, returns True when sent), ``look(counts)``
    (one look request, returns the counts applied), ``hold_use(max_s, confirmed)`` and ``release()``.
    """

    def __init__(self, board, *, round_number: int, anchor=FACADE_ANCHOR):
        self.board = board
        self.window = board["targetname"]
        self.round_number = round_number
        self.stand = stand_point(board)
        self.target = (board["origin"][0], board["origin"][1])
        self.route = plan_route(anchor, self.target, self.stand[2])
        self.anchor = anchor
        self.start_pose = None
        self.start_units_from_anchor = None
        self.captured = 0
        self.started = None

    def record_start_evidence(self, observation) -> None:
        """Grading evidence only (#289 pass 4): the engine pose at trip start and its offset from the anchor.

        Live private positions must not steer a trip, so this never changes the route. The route is always planned
        from FACADE_ANCHOR, the facade pose the trip starts from once the facade is recognized in the scene. The
        offset shows how far the actual start was from that anchor when the arrival miss is read later.
        """
        if observation.eye is None or observation.yaw is None:
            return
        start = (float(observation.eye[0]), float(observation.eye[1]), float(observation.yaw))
        self.start_pose = [round(v, 3) for v in start]
        self.start_units_from_anchor = round(math.dist(start[:2], self.anchor[:2]), 1)

    def _record(self) -> dict:
        return {"window": self.window, "round": self.round_number, "stand": [round(v, 3) for v in self.stand],
                "anchor": [round(v, 3) for v in self.anchor], "route_pieces": len(self.route),
                "route_units": round(route_length(self.route), 2),
                "start_pose": self.start_pose, "start_units_from_anchor": self.start_units_from_anchor,
                "gate": None, "start": None, "arrival": None, "arrival_eye": None, "arrival_units": None,
                "arrival_stand_units": None, "prompt_read": None, "captured_frames": 0,
                "use_hold_ms": 0, "balance_before": None, "balance_after": None, "score_delta": None,
                "outcome": None, "abort_reason": None, "return": None, "end": None}

    def run(self, pilot, owner, *, observe, read_frame, clock, sleep, capture=None) -> dict:
        try:
            return self._run(pilot, owner, observe=observe, read_frame=read_frame, clock=clock, sleep=sleep,
                             capture=capture)
        finally:
            # Every exit, abort included, leaves no input held by the trip.
            owner.release()

    def _run(self, pilot, owner, *, observe, read_frame, clock, sleep, capture):
        self.started = clock()
        trips = sum(1 for r in pilot.repair_trips if r["round"] == self.round_number and r["gate"] is None)
        first = observe()
        gate = trip_gate(lull_between=pilot.lull.between_waves(clock()), nearest_units=first.nearest_units,
                         trips_this_round=trips, window_attempted=self.window in pilot.repair.attempted,
                         facade=first.facade, sampled=first.sampled, round_number=self.round_number)
        self.record_start_evidence(first)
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
            outcome = self._repair(pilot, owner, observe=observe, read_frame=read_frame, clock=clock, sleep=sleep,
                                   rec=rec, press=last)
        rec["return"] = self._return(owner, observe=observe, clock=clock, sleep=sleep)
        return self._close(rec, clock, outcome=outcome, gate=None, abort=None)

    def _close(self, rec, clock, *, outcome, gate, abort):
        rec["outcome"], rec["gate"], rec["abort_reason"] = outcome, gate, abort
        rec["captured_frames"] = self.captured
        rec["end"] = round(clock(), 3)
        return rec

    def _turn(self, owner, counts: int):
        """Turn by ``counts``, reissuing the remainder until the port has applied the whole plan (bounded)."""
        remaining = counts
        for _ in range(TURN_REISSUE_MAX):
            if remaining == 0:
                return None
            applied = owner.look(remaining)
            if not applied or applied * remaining < 0 or abs(applied) > abs(remaining):
                return "look_refused"
            remaining -= applied
        return None if remaining == 0 else "turn_unfinished"

    def _outbound(self, owner, *, observe, clock, sleep):
        for piece in self.route:
            reason = _unsafe(observe())
            if reason:
                return reason
            if piece[0] == "turn":
                reason = self._turn(owner, piece[1])
                if reason:
                    return reason
                sleep(retrace.SAMPLE_S)
                continue
            if not owner.walk(piece[1], piece[2]):
                return "input_refused"
            if clock() - self.started > TRIP_MAX_S:
                return "time_cap"
        return None

    def _look(self, pilot, *, observe, clock, sleep, capture, rec):
        deadline = clock() + LOOK_MAX_S
        arriving = True
        while True:
            obs = observe()
            reason = _unsafe(obs)
            if reason:
                return reason, None, None
            if arriving:
                # The first observation after the walk is the arrival: log where the engine put the bot.
                arriving = False
                self._log_arrival(rec, obs.eye)
            # Every arrival frame is saved (up to CAPTURE_MAX_FRAMES) whatever the prompt reads: "none" is a matched
            # label, not an unread one, and a board:repair exemplar can only be labelled from a saved frame (#289 take 7).
            if capture is not None and self.captured < CAPTURE_MAX_FRAMES:
                capture(obs)
                self.captured += 1
            rec["prompt_read"] = obs.prompt
            decision = pilot.repair_plan(t=obs.t, window=self.window, prompt=obs.prompt, balance=obs.balance,
                                         board="open" if obs.prompt == repair.REPAIR_PROMPT else None, now=clock())
            if decision.action == "use" or clock() >= deadline:
                return None, decision, obs
            sleep(LOOK_STEP_S)

    def _log_arrival(self, rec, eye):
        """Evidence only: the bot's distance to the board origin and to the stand point at arrival, when sampled."""
        if eye is None:
            return
        rec["arrival_eye"] = [round(v, 1) for v in eye]
        rec["arrival_units"] = round(math.dist(eye[:2], self.target), 1)
        rec["arrival_stand_units"] = round(math.dist(eye[:2], self.stand[:2]), 1)

    def _repair(self, pilot, owner, *, observe, read_frame, clock, sleep, rec, press):
        before = press.balance
        rec["balance_before"] = before

        def confirmed() -> bool:
            # Polled between frames by the port's held Use: a positive score delta ends the hold early.
            now = read_frame()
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
        """Replay the exact inverse of the outbound route with the retrace executor. Any unsafe reading stops it."""
        history = retrace.walk_history(route_history(self.route))
        schedule = retrace.Retrace(history, started=clock(), yaw_target=0.0, yaw_scale=YAW_DEG_PER_COUNT)
        while not schedule.finished:
            if not schedule.ready(clock()):
                sleep(DISPATCH_STEP_S)
                continue
            reason = _unsafe(observe())
            if reason:
                schedule.finish(reason)
                return schedule.evidence()
            action = schedule.due(clock())
            if action is None:
                continue
            if action[0] == "look":
                reason = self._turn(owner, action[1][0])
                if reason:
                    schedule.finish(reason)
                    return schedule.evidence()
                sleep(retrace.SAMPLE_S)
                continue
            _, key, duration = action
            if not owner.walk(key, duration):
                schedule.finish("input_refused")
                return schedule.evidence()
        schedule.finish("replayed")
        return schedule.evidence()


class RepairLoop:
    """The survival loop's between-waves entry point (#289): one trip per round, resupply first.

    ``step`` is cheap and does nothing unless a trip may be checked: a lull with a round, not more often than
    ``check_s``, no resupply trip pending, the gun not dry, the window not yet attempted, and the round cap not used.
    A check that starts runs the trip to its end (or abort) before anything else in the loop runs, so only one
    trip is ever in flight and its inputs are the only inputs dispatched.
    """

    def __init__(self, pilot, *, barricades, spawn, check_s: float = REPAIR_CHECK_S):
        self.pilot = pilot
        self.window = choose_window(barricades, spawn=spawn)
        self.check_s = check_s
        self.next_check = -math.inf

    def due(self, now: float, *, resupply_busy: bool, gun_dry: bool) -> bool:
        pilot = self.pilot
        if resupply_busy or gun_dry or pilot.round_number is None or now < self.next_check:
            return False
        if not pilot.lull.between_waves(now):
            return False
        if self.window["targetname"] in pilot.repair.attempted:
            return False
        trips = sum(1 for r in pilot.repair_trips if r["round"] == pilot.round_number and r["gate"] is None)
        return trips < MAX_TRIPS_PER_ROUND

    def step(self, now: float, *, owner, observe, read_frame, clock, sleep, capture=None,
             resupply_busy: bool = False, gun_dry: bool = False):
        if not self.due(now, resupply_busy=resupply_busy, gun_dry=gun_dry):
            return None
        self.next_check = now + self.check_s
        trip = RepairTrip(self.window, round_number=self.pilot.round_number)
        return trip.run(self.pilot, owner, observe=observe, read_frame=read_frame, clock=clock, sleep=sleep,
                        capture=capture)
