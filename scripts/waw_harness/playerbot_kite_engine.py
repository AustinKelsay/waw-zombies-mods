"""Engine-guided kiting for survival (#289 take 19): retreat and strafe from the engine feed and the window walls.

Take 19 round 2 had no recognized facade for 1,203 of its 1,222 samples, so the landmark kite never moved while four or
five zombies closed in. This module never reads a frame. Its inputs are the engine-guided sample the aim already uses
(the eye, the view yaw and the zombie positions) and the static Nacht window boards from the stock map data.

Each choice is one ordinary WASD piece relative to the view: ``s`` backpedals, ``a`` and ``d`` strafe. The piece is the
one that increases the distance to the nearest zombie the most, keeps the zombies roughly in front so aim stays engaged,
and never crosses a window wall. Every piece is key-only and carries no camera packet, so the shared motion envelope is
untouched. When no piece gains distance the bot is cornered and stops; the caller then fights or knifes as before.
"""

from __future__ import annotations

import functools
import json
import math
from dataclasses import dataclass
from pathlib import Path

from .playerbot_kite import KITE_MANEUVERS
from .playerbot_motion import dwell_clear
from .playerbot_navigate import SPEED_UNITS_S, wrap

ENGINE_SOURCE = "engine_guided"
# Two zombies inside this range trigger a kite; one inside the second range triggers it while the bot cannot fire.
SWARM_RANGE_UNITS = 500.0
SWARM_COUNT = 2
CANNOT_ENGAGE_RANGE_UNITS = 300.0
# A piece must gain at least this much distance to the nearest zombie, or the bot is cornered.
MIN_GAIN_UNITS = 12.0
# Each lateral unit of the nearest zombie, off the view centre after the piece, costs this much gain.
LATERAL_WEIGHT = 0.25
# A backpedal is refused while the nearest zombie is further off the view centre than this: it would take the zombie
# out of the aim (take 19 replay). Strafes are not refused here; a zombie behind the view gets its own no_gain.
FRONT_CONE_DEG = 60.0
# A window board's wall keeps the body this far off it (player half-width plus margin).
WALL_CLEARANCE_UNITS = 48.0
# Take 20's round 3 asked for 69 pieces through its death at 149 s, replayed open loop with no budget (round 2 asked for
# 67). 80 covers round 3 with margin, and the count stays bounded per round.
MAX_PIECES_PER_ROUND = 80
# Key -> maneuver name. The names are KITE_MANEUVERS', so kite_piece() and the witness vocabulary are shared.
ENGINE_KEYS = {"s": "retreat", "a": "strafe_left", "d": "strafe_right"}

NACHT = "nazi_zombie_prototype"
STOCK_FIXTURE = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "stock_map_entities.json"


@dataclass(frozen=True)
class Wall:
    name: str
    a: tuple[float, float]
    b: tuple[float, float]


@dataclass(frozen=True)
class EnginePlan:
    maneuver: str
    key: str
    heading_deg: float            # world heading of the piece
    relative_heading_deg: float   # 0 is straight ahead of the view, 180 is the backpedal
    gain_units: float             # predicted increase in distance to the nearest zombie
    trigger: str


def window_walls(entities) -> tuple[Wall, ...]:
    """One wall per stock window board: the line through the board, perpendicular to its exterior goal.

    The board's footprint radius is the half-length of that line. It is coarse by design: the stock data carries
    no brush geometry, so the room walls beyond the boards are not modelled.
    """
    walls = []
    for entity in entities:
        footprint = entity.get("barricade_footprint")
        if not footprint:
            continue
        ox, oy, _ = entity["origin"]
        ex, ey, _ = footprint["exterior_goal"]
        length = math.hypot(ox - ex, oy - ey)
        if length == 0:
            raise ValueError(f"{entity['targetname']}: board origin sits on its exterior goal")
        tx, ty = -(oy - ey) / length, (ox - ex) / length
        half = float(footprint["radius"])
        walls.append(Wall(entity["targetname"], (ox - tx * half, oy - ty * half), (ox + tx * half, oy + ty * half)))
    return tuple(walls)


@functools.lru_cache(maxsize=None)
def nacht_walls() -> tuple[Wall, ...]:
    return window_walls(json.loads(STOCK_FIXTURE.read_text(encoding="utf-8"))[NACHT])


def _cross(o, a, b) -> float:
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def _point_segment(p, a, b) -> float:
    ax, ay = a
    dx, dy = b[0] - ax, b[1] - ay
    length2 = dx * dx + dy * dy
    t = 0.0 if length2 == 0 else max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / length2))
    return math.hypot(p[0] - (ax + t * dx), p[1] - (ay + t * dy))


def segment_distance(p, q, a, b) -> float:
    """The least distance between the segments pq and ab (0 when they cross)."""
    d1, d2 = _cross(p, q, a), _cross(p, q, b)
    d3, d4 = _cross(a, b, p), _cross(a, b, q)
    if d1 * d2 < 0 and d3 * d4 < 0:
        return 0.0
    return min(_point_segment(p, a, b), _point_segment(q, a, b), _point_segment(a, p, q), _point_segment(b, p, q))


def _view_unit(key: str, yaw_deg: float) -> tuple[float, float]:
    """The world unit vector of a view-relative key. Forward is (cos, sin); the right side is (sin, -cos)."""
    yaw = math.radians(yaw_deg)
    if key == "s":
        return -math.cos(yaw), -math.sin(yaw)
    if key == "a":
        return -math.sin(yaw), math.cos(yaw)
    if key == "d":
        return math.sin(yaw), -math.cos(yaw)
    raise ValueError("Unknown engine key")


def _piece_units(key: str) -> float:
    return SPEED_UNITS_S * KITE_MANEUVERS[ENGINE_KEYS[key]][1] / 1000


def blocking_wall(start, end, walls) -> str | None:
    """The first wall the path start->end comes closer to than the clearance, unless the path only moves away.

    A body already within the clearance of a board may step away from it. It is refused only if the path gets
    nearer to the board than the start was.
    """
    for w in walls:
        start_clearance = _point_segment(start, w.a, w.b)
        limit = min(WALL_CLEARANCE_UNITS, start_clearance)
        if segment_distance(start, end, w.a, w.b) < limit:
            return w.name
    return None


def backpedal_blocked(eye, yaw_deg: float, seconds: float, walls) -> str | None:
    """The wall a straight backpedal held for ``seconds`` would run into, or None."""
    ux, uy = _view_unit("s", yaw_deg)
    distance = SPEED_UNITS_S * seconds
    end = (eye[0] + ux * distance, eye[1] + uy * distance)
    return blocking_wall((eye[0], eye[1]), end, walls)


def trigger_for(distances, *, cannot_engage: bool) -> str | None:
    """Why the bot should move now: a swarm, or one zombie close while it cannot fire. None otherwise."""
    if sum(1 for d in distances if d <= SWARM_RANGE_UNITS) >= SWARM_COUNT:
        return "swarm"
    if cannot_engage and distances and min(distances) <= CANNOT_ENGAGE_RANGE_UNITS:
        return "cannot_engage_close"
    return None


def plan_piece(eye, yaw_deg: float, zombies, walls, *, trigger: str):
    """``(plan, refusals)``: the best piece, or None with the reason each key was refused.

    Scores each key by the gain to the nearest zombie minus a lateral penalty (so the zombies stay roughly in
    front). A piece that crosses a board, or gains less than MIN_GAIN_UNITS, is refused.
    """
    refusals = {}
    if not zombies:
        return None, {key: "no_zombie" for key in ENGINE_KEYS}
    nearest_now = min(math.dist(eye, z) for z in zombies)
    nearest_zombie = min(zombies, key=lambda z: math.dist(eye, z))
    bearing = wrap(math.degrees(math.atan2(nearest_zombie[1] - eye[1], nearest_zombie[0] - eye[0])) - yaw_deg)
    candidates = []
    for key in ENGINE_KEYS:
        if key == "s" and abs(bearing) > FRONT_CONE_DEG:
            refusals[key] = "off_front"
            continue
        ux, uy = _view_unit(key, yaw_deg)
        distance = _piece_units(key)
        end = (eye[0] + ux * distance, eye[1] + uy * distance, eye[2])
        wall_name = blocking_wall((eye[0], eye[1]), (end[0], end[1]), walls)
        if wall_name is not None:
            refusals[key] = f"wall:{wall_name}"
            continue
        after = min(zombies, key=lambda z: math.dist(end, z))
        gain = math.dist(end, after) - nearest_now
        if gain < MIN_GAIN_UNITS:
            refusals[key] = "no_gain"
            continue
        yaw = math.radians(yaw_deg)
        dx, dy = after[0] - end[0], after[1] - end[1]
        lateral = dx * math.sin(yaw) - dy * math.cos(yaw)
        score = gain - LATERAL_WEIGHT * abs(lateral)
        heading = math.degrees(math.atan2(uy, ux)) % 360.0
        candidates.append((score, key, gain, heading))
    if not candidates:
        return None, refusals
    # max() keeps the first of equal scores, so the order of ENGINE_KEYS breaks ties.
    score, key, gain, heading = max(candidates, key=lambda c: c[0])
    plan = EnginePlan(ENGINE_KEYS[key], key, heading, (heading - yaw_deg) % 360.0, gain, trigger)
    return plan, refusals


class EngineKitePolicy:
    """Gates for engine-guided pieces: trigger, busy, a reversal dwell, a per-round budget, and the cornered stop.

    ``decide`` returns the chosen EnginePlan or None. ``reason`` names the gate that decided, for the per-tick record.
    A cornered refusal is distinct from the others: the caller stops all body movement on it, not just this piece.
    """

    def __init__(self, walls=None):
        self.walls = nacht_walls() if walls is None else tuple(walls)
        self.round = None
        self.pieces = 0
        self.reason = None
        self.refusals = {}

    def observe_round(self, number: int) -> None:
        if number != self.round:
            self.round = number
            self.pieces = 0

    def decide(self, now: float, *, eye, yaw: float, zombies, cannot_engage: bool, hud_healthy: bool,
               busy: bool, last_walk=None):
        """The chosen EnginePlan or None. ``last_walk`` is ``(key, end)`` of the last walk piece of any kind, or None."""
        self.refusals = {}
        distances = [math.dist(eye, z) for z in zombies]
        trigger = trigger_for(distances, cannot_engage=cannot_engage)
        plan = None
        if not hud_healthy:
            self.reason = "no_hud"
        elif trigger is None:
            self.reason = "no_trigger"
        elif busy:
            self.reason = "busy"
        elif self.pieces >= MAX_PIECES_PER_ROUND:
            self.reason = "budget"
        else:
            plan, self.refusals = plan_piece(eye, yaw, zombies, self.walls, trigger=trigger)
            if plan is None:
                self.reason = "cornered"
            elif not dwell_clear(plan.key, now, last_walk):
                self.reason = "walk_dwell"
                plan = None
            else:
                self.reason = "kite"
        if plan is None:
            return None
        self.pieces += 1
        return plan
