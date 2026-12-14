"""Between-waves repair trip to one stock board (#289): an engine-guided walk, one held Use, and a return.

Navigation is engine-guided (the operator's 2026-12-10 contract update; see playerbot_navigate). The bot's own pose from
the test build's combat sample steers a bounded navigation to the board's origin, within the wall-buy reach and facing
it. The return is a navigation to the fighting spot. No dead-reckoned route, facade anchor or inverse retrace remains.
The window is chosen from static map data only, and a trip never starts while a zombie is inside the threat radius.

Every input goes through the caller's one input owner, one bounded piece at a time, and each piece is preceded by a fresh
observation. Engine zombie distance is read only between pieces (never while a key or Use is held), and it may refuse a
trip or abort one to combat. The stopped player needs a complete Rebuild Barrier prompt and score from one fresh
rendered frame. Only a score increase captured after the press can confirm a repair.
Every trip is written to the survival evidence.

``RepairLoop`` is the survival loop's entry point: between waves, one trip per round, never while a resupply trip is
pending or the gun is dry (resupply has priority).
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, replace
from pathlib import Path

from . import playerbot_navigate as navigate
from . import playerbot_repair as repair
from . import playerbot_survival_mode as survival_mode

FIXTURE = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "stock_map_entities.json"
# Nacht der Untoten. The window and the walk are for this map only.
MAP_NAME = "nazi_zombie_prototype"

# Signed look calibration (take 2). The navigator owns the constant; the trip re-exports it for its evidence.
YAW_DEG_PER_COUNT = navigate.YAW_DEG_PER_COUNT
# Boards on the spawn floor are within this height of the spawn point (the upstairs board sits 100+ units above it).
SPAWN_FLOOR_UNITS = 40.0
# The bot's usual standing area: the centre of PR #345's round-3 track bounds (x -88..187, y 394..517). It is also the
# fighting spot the trip returns to (playerbot_navigate.NACHT_TARGETS["fighting_spot"], pinned by its tests).
STANDING_CENTRE = (49.5, 455.5)
# A zombie this close ends the lull for a trip: no trip starts with one inside it, and a walk aborts to combat.
REPAIR_THREAT_UNITS = navigate.THREAT_UNITS
MAX_TRIPS_PER_ROUND = 1
# Board trips start from round 2: round 1's boards have not yet been attacked by a wave (#289 pass 4).
REPAIR_FIRST_ROUND = 2
# Seconds between trip checks in a lull (the loop never checks more often than this).
REPAIR_CHECK_S = 2.0
LOOK_STEP_S = .1
# The prompt can take a few observations to read (each costs a frame and an engine sample), so the look is bounded
# in time and in frames: it stops at the deadline, or once CAPTURE_MAX_FRAMES unread frames are saved.
LOOK_MAX_S = 3.0
CAPTURE_MAX_FRAMES = 8
DISPATCH_STEP_S = .05
# The whole trip's time budget: the outbound navigation, the look and the repair hold, then the return navigation.
# Each navigation draws on what is left, so no trip runs unbounded because its legs each had their own clock.
TRIP_MAX_S = 60.0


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
    """Where the bot would stand to repair: on the repair trigger's edge, on the side away from the exterior goal.

    The bot walks to the trigger's edge (playerbot_navigate.board_target), so the stand is the edge: evidence only.
    """
    ox, oy, _ = board["origin"]
    ex, ey, _ = board["barricade_footprint"]["exterior_goal"]
    length = math.hypot(ox - ex, oy - ey)
    ux, uy = (ox - ex) / length, (oy - ey) / length
    inset = float(board["barricade_footprint"]["radius"])
    sx, sy = ox + ux * inset, oy + uy * inset
    return sx, sy, math.degrees(math.atan2(oy - sy, ox - sx))


def trip_gate(*, lull_between: bool, nearest_units, trips_this_round: int, window_attempted: bool,
              sampled: bool = False, round_number: int | None = None):
    """None when a trip may start, else the reason it may not. Unknown inputs fail closed (no engine sample).

    A board trip needs evidence that the boards were attacked: a lull after a cleared wave (RoundLull), and never in
    round 1, where no board has had a wave against it yet (#289 pass 4). The start pose comes from the engine sample,
    so the trip needs that sample; the facade is no longer a gate (it was only the dead-reckoning anchor).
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
    return None


@dataclass(frozen=True)
class TripObservation:
    """One fresh observation, read by the caller between input dispatches.

    ``nearest_units`` (engine sample, not a pixel) and ``sampled`` gate and abort the trip only. ``facade`` is the
    narrow facade recognition on this frame, kept as scenery evidence. ``prompt`` and ``balance`` come from the newest
    completed reading.
    """

    t: float
    prompt: str | None
    balance: int | None
    nearest_units: float | None
    facade: bool = False
    sampled: bool = False
    frame: object = None
    # The engine sample's eye and yaw. Steers the navigation (playerbot_navigate) and is also grading evidence.
    # None without a sample.
    eye: tuple | None = None
    yaw: float | None = None
    # Background OCR can finish after a newer scene has already arrived.
    score_t: float | None = None


def observe_frame(frame, reading, sample, *, recognized: bool) -> TripObservation:
    """The caller's one observation: a frame, its newest completed scene reading, and an engine sample or None.

    Prompt and balance come only from the reading's own labels (None when the reading is stale or absent). The engine
    sample supplies the zombie distance, the bot's pose and whether it was read at all.
    """
    labels = reading.labels if reading is not None else {}
    distance, _ = survival_mode.nearest_aim(sample)
    return TripObservation(t=reading.t_mono if reading is not None else frame.t_mono,
                           prompt=labels.get("shop_prompt"), balance=labels.get("visible_score"),
                           score_t=labels.get("score_t"),
                           nearest_units=distance, facade=bool(recognized and reading is not None),
                           sampled=sample is not None, frame=frame,
                           eye=tuple(sample.eye) if sample is not None else None,
                           yaw=float(sample.yaw) if sample is not None else None)


def observe_board(frame, balance, sample, *, recognized: bool) -> TripObservation:
    """Only an exact-frame repair reading can grant Use. Never reuse the scene reader's last prompt."""
    scene = observe_frame(frame, None, sample, recognized=False)
    if type(balance) is not int or balance < 0:
        return scene
    return replace(scene, prompt=repair.REPAIR_PROMPT, balance=balance, score_t=frame.t_mono, facade=recognized)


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

    def __init__(self, board, *, round_number: int):
        self.board = board
        self.window = board["targetname"]
        self.round_number = round_number
        self.stand = stand_point(board)
        self.target = navigate.board_target(board)
        self.start_pose = None
        self.start_units_from_board = None
        self.captured = 0
        self.started = None

    def record_start_evidence(self, observation) -> None:
        """Grading evidence only: the engine pose at trip start and its distance from the board origin."""
        if observation.eye is None or observation.yaw is None:
            return
        start = (float(observation.eye[0]), float(observation.eye[1]), float(observation.yaw))
        self.start_pose = [round(v, 3) for v in start]
        self.start_units_from_board = round(math.dist(start[:2], self.target.xy), 1)

    def _record(self) -> dict:
        return {"window": self.window, "round": self.round_number, "stand": [round(v, 3) for v in self.stand],
                "target": self.target.name, "navigation_source": "engine_guided",
                "start_pose": self.start_pose, "start_units_from_board": self.start_units_from_board,
                "gate": None, "start": None, "arrival": None, "arrival_eye": None, "arrival_units": None,
                "arrival_stand_units": None, "prompt_read": None, "captured_frames": 0,
                "use_hold_ms": 0, "balance_before": None, "balance_after": None, "score_delta": None,
                "outcome": None, "abort_reason": None, "navigation": None, "return": None, "end": None}

    def run(self, pilot, owner, *, observe, read_frame, clock, sleep, capture=None, arrival=None) -> dict:
        try:
            return self._run(pilot, owner, observe=observe, read_frame=read_frame, clock=clock, sleep=sleep,
                             capture=capture, arrival=arrival or observe)
        finally:
            # Every exit, abort included, leaves no input held by the trip.
            owner.release()

    def _run(self, pilot, owner, *, observe, read_frame, clock, sleep, capture, arrival):
        self.started = clock()
        trips = sum(1 for r in pilot.repair_trips if r["round"] == self.round_number and r["gate"] is None)
        first = observe()
        gate = trip_gate(lull_between=pilot.lull.between_waves(clock()), nearest_units=first.nearest_units,
                         trips_this_round=trips, window_attempted=self.window in pilot.repair.attempted,
                         sampled=first.sampled, round_number=self.round_number)
        self.record_start_evidence(first)
        rec = self._record()
        rec["start"] = round(self.started, 3)
        pilot.repair_trips.append(rec)
        if gate:
            return self._close(rec, clock, outcome=f"skipped:{gate}", gate=gate, abort=None)
        rec["navigation"] = self._navigate(owner, self.target, observe=observe, clock=clock, sleep=sleep)
        if rec["navigation"]["outcome"] != "arrived":
            abort = rec["navigation"]["abort_reason"]
            return self._close(rec, clock, outcome=f"aborted:{abort}", gate=None, abort=abort)
        rec["arrival"] = round(clock(), 3)
        abort, decision, last = self._look(pilot, observe=arrival, clock=clock, sleep=sleep, capture=capture, rec=rec)
        if abort:
            return self._close(rec, clock, outcome=f"aborted:{abort}", gate=None, abort=abort)
        if decision.action != "use":
            outcome = decision.reason
        else:
            outcome = self._repair(pilot, owner, observe=observe, read_frame=read_frame, clock=clock, sleep=sleep,
                                   rec=rec, press=last)
        rec["return"] = self._navigate(owner, navigate.target("fighting_spot"), observe=observe, clock=clock,
                                       sleep=sleep)
        return self._close(rec, clock, outcome=outcome, gate=None, abort=None)

    def _close(self, rec, clock, *, outcome, gate, abort):
        rec["outcome"], rec["gate"], rec["abort_reason"] = outcome, gate, abort
        rec["captured_frames"] = self.captured
        rec["end"] = round(clock(), 3)
        return rec

    def _navigate(self, owner, target, *, observe, clock, sleep) -> dict:
        """One engine-guided navigation to ``target`` (playerbot_navigate), within what is left of the trip budget."""
        remaining = TRIP_MAX_S - (clock() - self.started)
        navigator = navigate.Navigator(target, started=clock(), max_s=min(navigate.NAV_MAX_S, remaining))
        if remaining <= 0:
            navigator.fail("time_cap")
            return navigator.evidence()
        return navigate.drive(navigator, owner, observe=observe, clock=clock, sleep=sleep)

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
            # Keep both successful and unread arrival frames for independent review.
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
        rec["arrival_units"] = round(math.dist(eye[:2], self.target.xy), 1)
        rec["arrival_stand_units"] = round(math.dist(eye[:2], self.stand[:2]), 1)

    def _repair(self, pilot, owner, *, observe, read_frame, clock, sleep, rec, press):
        before = press.balance
        rec["balance_before"] = before
        started = clock()

        def after_press(obs):
            stamp = obs.score_t if obs.score_t is not None else obs.t
            return obs.balance if started <= stamp <= clock() else None

        def confirmed() -> bool:
            # Polled between frames by the port's held Use: a positive score delta ends the hold early.
            balance = after_press(read_frame())
            return balance is not None and before is not None and balance > before

        held = owner.hold_use(repair.REPAIR_HOLD_MS / 1000, confirmed)
        rec["use_hold_ms"] = round((held or 0.0) * 1000)
        deadline = clock() + repair.REPAIR_CONFIRM_S
        while True:
            obs = observe()
            balance = after_press(obs)
            post = pilot.repair_plan(t=obs.t, window=self.window, prompt=obs.prompt, balance=balance,
                                     board="open" if obs.prompt == repair.REPAIR_PROMPT else None, now=clock())
            if post.action == "continue" or clock() >= deadline:
                break
            sleep(LOOK_STEP_S)
        rec["balance_after"] = balance
        if before is not None and balance is not None:
            rec["score_delta"] = balance - before
        if post.action != "continue":
            # No readable post-press score. A later pickup cannot retroactively
            # confirm the trip, and the attempted window stays spent.
            pilot.repair.pending = None
        return post.reason if post.action == "continue" else "repair_unresolved"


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

    def step(self, now: float, *, owner, observe, read_frame, clock, sleep, capture=None, arrival=None,
             resupply_busy: bool = False, gun_dry: bool = False):
        if not self.due(now, resupply_busy=resupply_busy, gun_dry=gun_dry):
            return None
        self.next_check = now + self.check_s
        trip = RepairTrip(self.window, round_number=self.pilot.round_number)
        return trip.run(self.pilot, owner, observe=observe, read_frame=read_frame, clock=clock, sleep=sleep,
                        capture=capture, arrival=arrival)
