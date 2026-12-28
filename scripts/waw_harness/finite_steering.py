"""Pure, map-agnostic open-space trajectory steerer.

Evaluates the 8 WASD movement headings plus standing still against live zombie
positions, cached 16-ray wall scans (``SpatialMap``), visited floor memory,
recent stall edges, heading continuity, firing-line strafing, and optional
soft goal pull where survival always dominates at close threat range.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any

from waw_harness.finite_world import SpatialMap

# Relative heading offsets in degrees (WaW convention: +90 is left / CCW, -90 is right / CW).
HEADINGS: dict[str, float] = {
    "w": 0.0,
    "wa": 45.0,
    "a": 90.0,
    "sa": 135.0,
    "s": 180.0,
    "sd": -135.0,
    "d": -90.0,
    "wd": -45.0,
}

_STRAFE_KEYS = frozenset({"a", "d", "wa", "wd", "sa", "sd"})

# Trajectory geometry (world units)
STEP_DIST = 80.0
AHEAD_DIST = 150.0

# Safety & engagement thresholds (world units)
HARD_WALL_DIST = 46.0
MAX_SINGLE_STALL = 160.0  # SpatialMap.stall_penalty at the point of impact
TIGHT_WALL_DIST = 75.0
WALL_REWARD_CAP = 180.0
PATH_CLEAR_CAP = 68.0
PACK_CLEAR_CAP = 100.0
PATH_CLEAR_TOL = 6.0
ADS_PLANT_DIST = 190.0
ADS_STAY_PLANTED_DIST = 175.0
ADS_REPLANT_DIST = 200.0
IDLE_ENGAGE_RELOADING = 280.0
IDLE_ENGAGE_MOVING = 210.0
IDLE_ENGAGE_STILL = 175.0


def _clamp(value: float, lo: float, hi: float) -> float:
    return lo if value < lo else (hi if value > hi else value)


def _wrap_rad(rad: float) -> float:
    return math.atan2(math.sin(rad), math.cos(rad))


def _stride_clearance_deficit(
    eye: tuple[float, float, float],
    ux: float,
    uy: float,
    stride: float,
    foes: list[tuple[float, float, float]],
    clearance_cap: float,
) -> float:
    """Largest shortfall below any target's own minimum safe distance."""
    ex, ey, ez = eye
    deficit = 0.0
    for x, y, z in foes:
        dx, dy = x - ex, y - ey
        # Project onto the movement segment. Even an exit with a clear end
        # can lead straight through a zombie during the first few steps.
        along = _clamp(dx * ux + dy * uy, 0.0, stride)
        clearance = math.hypot(dx - along * ux, dy - along * uy, z - ez)
        # A zombie already beside us needs room to peel away. Its proximity
        # must not lower the clearance required for the rest of the pack.
        limit = min(clearance_cap, math.hypot(dx, dy, z - ez) - PATH_CLEAR_TOL)
        deficit = max(deficit, limit - clearance)
    return deficit


def _target_positions(targets: Any) -> list[tuple[float, float, float]]:
    out: list[tuple[float, float, float]] = []
    if not targets:
        return out
    for target in targets:
        pos = getattr(target, "position", target)
        out.append((float(pos[0]), float(pos[1]), float(pos[2])))
    return out


@dataclass(frozen=True)
class SteeringDecision:
    keys: str  # "" for still, or one of HEADINGS
    heading_rad: float | None
    score: float
    reason: str  # "ads_plant" | "open_space" | "goal_steer" | "no_threats" | "cornered"
    candidate_scores: dict[str, float]


class OpenSpaceSteerer:
    """Map-agnostic local steering controller with ADS plant hysteresis."""

    def __init__(self) -> None:
        self._planted: bool = False
        self._broke_plant: bool = False

    def reset(self) -> None:
        self._planted = False
        self._broke_plant = False

    def choose(
        self,
        sample: Any,
        spatial: SpatialMap | None = None,
        *,
        goal_xy: tuple[float, ...] | None = None,
        current_heading: float | None = None,
        blocked_key: str | None = None,
        reloading: bool = False,
        prefer_ads_plant: bool = False,
        engine_ms: int | None = None,
    ) -> SteeringDecision:
        """Choose the best WASD key combination (or ``""``) for the current combat/navigation tick."""
        eye_raw = sample.eye
        ex, ey, ez = float(eye_raw[0]), float(eye_raw[1]), float(eye_raw[2])
        eye = (ex, ey, ez)
        yaw_rad = math.radians(float(sample.yaw))
        foes = _target_positions(getattr(sample, "targets", ()))
        distances = [math.dist(eye, f) for f in foes]
        nearest = min(distances, default=1000.0)
        ts = int(engine_ms) if engine_ms is not None else int(getattr(sample, "engine_ms", 0))

        # 1. ADS plant-and-shoot check (with hysteresis: stay planted down to 175u, re-plant above 200u).
        if prefer_ads_plant and not reloading and goal_xy is None and foes:
            if self._planted:
                if nearest >= ADS_STAY_PLANTED_DIST:
                    return SteeringDecision(
                        keys="",
                        heading_rad=None,
                        score=0.0,
                        reason="ads_plant",
                        candidate_scores={"": 0.0},
                    )
                self._planted = False
                self._broke_plant = True
            else:
                threshold = ADS_REPLANT_DIST if (self._broke_plant or current_heading is not None) else ADS_PLANT_DIST
                if nearest >= threshold:
                    self._planted = True
                    self._broke_plant = False
                    return SteeringDecision(
                        keys="",
                        heading_rad=None,
                        score=0.0,
                        reason="ads_plant",
                        candidate_scores={"": 0.0},
                    )
        else:
            self._planted = False
            if not prefer_ads_plant or goal_xy is not None:
                self._broke_plant = False

        # 2. Idle check when there is no navigation goal and no threats inside engage_dist.
        if goal_xy is None:
            if reloading:
                engage_dist = IDLE_ENGAGE_RELOADING
            elif current_heading is not None:
                engage_dist = IDLE_ENGAGE_MOVING
            else:
                engage_dist = IDLE_ENGAGE_STILL
            if not foes or nearest > engage_dist:
                return SteeringDecision(
                    keys="",
                    heading_rad=None,
                    score=0.0,
                    reason="no_threats",
                    candidate_scores={"": 0.0},
                )

        # Precompute goal bearing and threat-attenuated goal pull.
        goal_bearing: float | None = None
        threat_scale = 0.0
        if goal_xy is not None:
            gx, gy = float(goal_xy[0]), float(goal_xy[1])
            goal_dist = math.hypot(gx - ex, gy - ey)
            if goal_dist >= 1.0:
                goal_bearing = math.atan2(gy - ey, gx - ex)
                threat_scale = _clamp((nearest - 100.0) / 180.0, 0.0, 1.0)
            elif not foes:
                return SteeringDecision(
                    keys="",
                    heading_rad=None,
                    score=0.0,
                    reason="no_threats",
                    candidate_scores={"": 0.0},
                )

        # With multiple zombies in reach, a wide lane can lead back into the
        # pack. Preserve the buffer we have, up to 100u. Keep the usual
        # per-zombie limits when already squeezed into melee range.
        clearance_cap = PATH_CLEAR_CAP
        if sum(d <= AHEAD_DIST for d in distances) >= 2:
            clearance_cap = _clamp(nearest - PATH_CLEAR_TOL, PATH_CLEAR_CAP, PACK_CLEAR_CAP)

        # 3. Evaluate all 8 movement headings + "still".
        # Under close threat, standing still is fatal — always pick the best non-wall exit.
        still_score = -260.0 if (foes and nearest < 130.0) else 0.0
        candidate_scores: dict[str, float] = {"": still_score}
        heading_rads: dict[str, float] = {}
        hard_blocked: set[str] = set()
        short_exits: list[str] = []

        for key, rel_deg in HEADINGS.items():
            world_rad = _wrap_rad(yaw_rad + math.radians(rel_deg))
            heading_rads[key] = world_rad
            ux, uy = math.cos(world_rad), math.sin(world_rad)
            score = 0.0

            # Wall clearance & hard wall filter
            wall_dist = spatial.ray_clearance(eye, world_rad) if spatial is not None else None
            openness = spatial.sector_openness(eye, world_rad) if spatial is not None else 0.5

            if wall_dist is not None:
                if wall_dist < HARD_WALL_DIST:
                    hard_blocked.add(key)
                score += min(WALL_REWARD_CAP, wall_dist) * 0.45
                if wall_dist < TIGHT_WALL_DIST:
                    score -= (TIGHT_WALL_DIST - wall_dist) * 4.0
            else:
                # Neutral baseline when unmapped so headings compare purely on threats/goal/continuity.
                score += 120.0 * 0.45

            score += openness * 95.0

            # A wall can end the escape before either forecast point. Never
            # credit separation or familiar floor on the other side of it.
            reach = min(AHEAD_DIST, wall_dist) if wall_dist is not None else AHEAD_DIST
            stride = min(STEP_DIST, reach)
            end = (ex + stride * ux, ey + stride * uy, ez)

            # Reward separation while penalizing paths that cut through a threat.
            if foes:
                ahead = (ex + reach * ux, ey + reach * uy, ez)
                end_clear = min(math.dist(end, f) for f in foes)
                deficit = _stride_clearance_deficit(eye, ux, uy, stride, foes, clearance_cap)
                ahead_clear = min(math.dist(ahead, f) for f in foes)
                score += (end_clear - nearest) + 0.35 * min(130.0, ahead_clear - nearest)
                if deficit > 0.0:
                    score -= 220.0 + deficit * 3.0

            # Visited traversable floor bonus
            if spatial is not None and spatial.is_visited(end[0], end[1], ez):
                score += 15.0

            # Stall / blocked-edge penalty
            if spatial is not None:
                stall = spatial.stall_penalty(eye, world_rad, ts)
                score -= stall
                # A short lateral step can break a loop between two blocked
                # directions. Only consider it if the whole step is clear
                # and increases separation. Keep it out of normal routing.
                if (foes and nearest < 130.0 and key in hard_blocked and key != blocked_key
                        and stride >= STEP_DIST / 2 and not stall and deficit == 0 and end_clear > nearest):
                    short_exits.append(key)

            # Heading continuity
            if current_heading is not None:
                score += 42.0 * math.cos(world_rad - current_heading)

            # Firing-line strafe preference when zombies are visible
            if foes and key in _STRAFE_KEYS:
                score += 18.0

            # Soft goal pull (survival always dominates when nearest < 100u -> threat_scale == 0)
            if goal_bearing is not None and threat_scale > 0.0:
                score += 110.0 * threat_scale * math.cos(world_rad - goal_bearing)

            candidate_scores[key] = round(score, 3)

        # Pick best viable candidate (reject hard-blocked headings and blocked_key when alternatives exist).
        viable = [k for k in HEADINGS if k not in hard_blocked and k != blocked_key]
        if not viable and blocked_key in HEADINGS and blocked_key not in hard_blocked:
            viable = [blocked_key]

        if not viable:
            return SteeringDecision(
                keys="",
                heading_rad=None,
                score=still_score,
                reason="cornered",
                candidate_scores=candidate_scores,
            )

        best_key = max(viable, key=lambda k: candidate_scores[k])
        if short_exits and spatial is not None and spatial.stall_penalty(eye, heading_rads[best_key], ts) > MAX_SINGLE_STALL:
            best_key = max(short_exits, key=lambda k: candidate_scores[k])
        best_score = candidate_scores[best_key]
        if best_score <= still_score:
            return SteeringDecision(
                keys="",
                heading_rad=None,
                score=still_score,
                reason="cornered",
                candidate_scores=candidate_scores,
            )

        reason = "goal_steer" if (goal_bearing is not None and threat_scale > 0.0) else "open_space"
        return SteeringDecision(
            keys=best_key,
            heading_rad=heading_rads[best_key],
            score=best_score,
            reason=reason,
            candidate_scores=candidate_scores,
        )
