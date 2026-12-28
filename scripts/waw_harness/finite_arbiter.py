"""Single-owner action arbitration and non-mutating combat proposer.

Replaces scattered camera/input writers and post-hoc ``CombatPolicy`` mutations
with explicit typed proposals resolved by a single ``ActionArbiter`` per tick.
``ActionArbiter`` is the sole owner of camera settle (``look_flight``) and
engine-physics invariants (reload vs. sprint, forward-only sprint, crouch vs.
movement, blocking interactions, single camera writer per tick).
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field, replace
import math
from typing import Any, Iterable

from waw_harness import finite_catalog as catalog
from waw_harness import playerbot_combat as combat
from waw_harness import playerbot_navigate as nav
from waw_harness.finite_behaviors import CoverageTracker, WeaponBehavior

YAW_DEG_PER_COUNT = nav.YAW_DEG_PER_COUNT  # -0.11
PITCH_DEG_PER_COUNT = 0.11

DEFAULT_AXES: dict[str, dict[str, float | int]] = {
    "yaw": {"small_step_median": YAW_DEG_PER_COUNT, "max_count_supported": 256},
    "pitch": {"small_step_median": PITCH_DEG_PER_COUNT, "max_count_supported": 256},
}

CLOSE_PITCH_DIST_UNITS = 55.0
CLOSE_PITCH_MAX_COUNTS = 60
# On the slow playtest rig the Gewehr and Carbine transferred ammo 2100–2350
# game ms after R, sometimes later than the four-second wall-clock retry.
SEMI_RELOAD_MIN_MS = 2500
# WaW raw/weapons/sp reloadTime and reloadEmptyTime. The clip updates at
# reloadAddTime (2050/2200 ms), well before the engine accepts another shot.
RIFLE_RELOAD_MS = {"gewehr43": (3000, 4000), "m1carbine": (2900, 3700)}
SEMI_UNSPENT_WINDOW_MS = 1000
SEMI_UNSPENT_LIMIT = 4
# Both Der Riese traces put the Gewehr weapon_fired notification two
# 50 ms game frames after the hipfire sample.
GEWEHR_FIRE_DELAY_MS = 100
RIFLE_HIPFIRE_HALF_WIDTH = 9.0
RIFLE_HIPFIRE_YAW_CAP = 12.0
INTERACT_SAFE_THREAT_UNITS = 235.0
# The planner stops proposing combat aim outside this radius when navigating.
# A larger camera exclusion zone would reject the only available turn.
NAV_THREAT_UNITS = 240.0
FORWARD_SPRINT_KEYS = frozenset({"w", "wa", "wd"})
FORBIDDEN_ESCAPE_CAMERA_SOURCES = frozenset({"sprint_breakaway", "evade_spin", "escape_spin"})
WEAPON_BUSY_BLOCKED_ACTIONS = frozenset({
    "fire", "ads_fire", "knife", "reload", "frag", "tactical", "switch_weapon",
})
SPRINT_BLOCKING_WEAPON_ACTIONS = frozenset({"fire", "ads_fire", "reload"})

VALID_WEAPON_ACTIONS = frozenset({
    "wait", "fire", "ads_fire", "knife", "reload",
    "switch_weapon", "frag", "tactical", "war_club_smash",
})

VALID_INTERACT_ACTIONS = frozenset({
    "station", "wallbuy", "stock_wall", "box", "barrier",
    "roguelite", "companion_order", "unstuck",
})

_AIM_SOURCE_RANK = {
    "unstuck": 4,
    "combat": 3,
    "tactical": 2,
    "navigation": 1,
}


# ---------------------------------------------------------------------------
# Frozen Proposal & Plan Dataclasses
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class MovementProposal:
    keys: str = ""
    sprint: bool = False
    crouch: bool = False
    jump: bool = False
    source: str = "idle"
    priority: int = 0
    reason: str = ""


@dataclass(frozen=True)
class AimProposal:
    look: tuple[int, int] = (0, 0)
    source: str = "none"
    priority: int = 0
    respects_settle: bool = True
    reason: str = ""


@dataclass(frozen=True)
class WeaponProposal:
    action: str = "wait"
    entity: int | None = None
    reason: str = ""
    source: str = "combat"
    priority: int = 0
    angular_error_deg: float | None = None

    def __post_init__(self) -> None:
        if self.action not in VALID_WEAPON_ACTIONS:
            raise ValueError(f"Unsupported weapon action: {self.action!r}")


@dataclass(frozen=True)
class InteractProposal:
    action: str
    target_name: str
    payload: dict[str, Any] = field(default_factory=dict)
    source: str = "planner"
    priority: int = 50
    reason: str = ""

    def __post_init__(self) -> None:
        if self.action not in VALID_INTERACT_ACTIONS:
            raise ValueError(f"Unsupported interact action: {self.action!r}")


@dataclass(frozen=True)
class TickPlan:
    movement: MovementProposal
    aim: AimProposal | None
    weapon: WeaponProposal
    interact: InteractProposal | None
    rejections: list[dict[str, str]] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Complete Sample & Tick Serialization (for deterministic offline replay)
# ---------------------------------------------------------------------------


def serialize_sample(sample: combat.CombatSample | None) -> dict[str, Any] | None:
    """Serialize a full ``CombatSample`` (including all targets) to plain JSON types."""
    if sample is None:
        return None
    return {
        "seq": int(sample.seq),
        "epoch": int(sample.epoch),
        "generation": int(sample.generation),
        "engine_ms": int(sample.engine_ms),
        "started": float(sample.started),
        "ended": float(sample.ended),
        "eye": [int(v) for v in sample.eye],
        "yaw": float(sample.yaw),
        "pitch": float(sample.pitch),
        "weapon": str(sample.weapon),
        "clip": int(sample.clip),
        "stock": int(sample.stock),
        "targets": [
            {"entity": int(t.entity), "position": [int(v) for v in t.position]}
            for t in sample.targets
        ],
        "weapon_busy": bool(sample.weapon_busy),
        "ack_offset": None if sample.ack_offset is None else int(sample.ack_offset),
    }


def deserialize_sample(data: dict[str, Any] | None) -> combat.CombatSample | None:
    """Reconstruct a ``CombatSample`` from a serialized dictionary."""
    if data is None:
        return None
    targets = tuple(
        combat.ZombieTarget(
            int(t["entity"]),
            (int(t["position"][0]), int(t["position"][1]), int(t["position"][2])),
        )
        for t in data.get("targets", ())
    )
    eye_raw = data["eye"]
    eye = (int(eye_raw[0]), int(eye_raw[1]), int(eye_raw[2]))
    return combat.CombatSample(
        seq=int(data["seq"]),
        epoch=int(data["epoch"]),
        generation=int(data["generation"]),
        engine_ms=int(data["engine_ms"]),
        started=float(data["started"]),
        ended=float(data["ended"]),
        eye=eye,
        yaw=float(data["yaw"]),
        pitch=float(data["pitch"]),
        weapon=str(data["weapon"]),
        clip=int(data["clip"]),
        stock=int(data["stock"]),
        targets=targets,
        weapon_busy=bool(data.get("weapon_busy", False)),
        ack_offset=data.get("ack_offset"),
    )


def serialize_plan(plan: TickPlan) -> dict[str, Any]:
    return {
        "movement": asdict(plan.movement),
        "aim": None if plan.aim is None else {
            **asdict(plan.aim),
            "look": [int(plan.aim.look[0]), int(plan.aim.look[1])],
        },
        "weapon": asdict(plan.weapon),
        "interact": None if plan.interact is None else asdict(plan.interact),
        "rejections": [dict(r) for r in plan.rejections],
    }


def deserialize_plan(data: dict[str, Any]) -> TickPlan:
    mv_data = data.get("movement") or {}
    movement = MovementProposal(**mv_data)
    aim_data = data.get("aim")
    aim = None
    if aim_data is not None:
        look = aim_data.get("look", (0, 0))
        aim = AimProposal(
            look=(int(look[0]), int(look[1])),
            source=str(aim_data.get("source", "none")),
            priority=int(aim_data.get("priority", 0)),
            respects_settle=bool(aim_data.get("respects_settle", True)),
            reason=str(aim_data.get("reason", "")),
        )
    wp_data = data.get("weapon") or {}
    weapon = WeaponProposal(**wp_data)
    ix_data = data.get("interact")
    interact = InteractProposal(**ix_data) if ix_data is not None else None
    rejections = [dict(r) for r in data.get("rejections", ())]
    return TickPlan(
        movement=movement,
        aim=aim,
        weapon=weapon,
        interact=interact,
        rejections=rejections,
    )


@dataclass(frozen=True)
class TickRecord:
    """Complete per-tick trace record for deterministic offline replay & metrics."""

    at: float
    now: float
    sample: dict[str, Any] | None
    proposals: dict[str, list[dict[str, Any]]]
    plan: dict[str, Any]
    dispatched: dict[str, Any]
    context: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def build(
        cls,
        *,
        at: float,
        now: float,
        sample: combat.CombatSample | None,
        movement_proposals: Iterable[MovementProposal],
        aim_proposals: Iterable[AimProposal | None],
        weapon_proposals: Iterable[WeaponProposal | None],
        interact_proposals: Iterable[InteractProposal | None],
        plan: TickPlan,
        dispatched: dict[str, Any] | None = None,
        context: dict[str, Any] | None = None,
    ) -> TickRecord:
        proposals = {
            "movement": [asdict(p) for p in movement_proposals if p is not None],
            "aim": [
                {**asdict(p), "look": [int(p.look[0]), int(p.look[1])]}
                for p in aim_proposals if p is not None
            ],
            "weapon": [asdict(p) for p in weapon_proposals if p is not None],
            "interact": [asdict(p) for p in interact_proposals if p is not None],
        }
        if dispatched is None:
            dispatched = {
                "keys": plan.movement.keys,
                "sprint": plan.movement.sprint,
                "crouch": plan.movement.crouch,
                "jump": plan.movement.jump,
                "look": list(plan.aim.look) if plan.aim is not None else None,
                "aim_respects_settle": plan.aim.respects_settle if plan.aim is not None else None,
                "weapon_action": plan.weapon.action,
                "interact_action": plan.interact.action if plan.interact is not None else None,
            }
        return cls(
            at=float(at),
            now=float(now),
            sample=serialize_sample(sample),
            proposals=proposals,
            plan=serialize_plan(plan),
            dispatched=dict(dispatched),
            context=dict(context or {}),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "at": self.at,
            "now": self.now,
            "sample": self.sample,
            "proposals": self.proposals,
            "plan": self.plan,
            "dispatched": self.dispatched,
            "context": self.context,
        }


# ---------------------------------------------------------------------------
# CombatProposer (weapon-family-aware, zero post-hoc CombatPolicy mutation)
# ---------------------------------------------------------------------------


class CombatProposer:
    """Proposes combat aim and weapon actions without mutating ``CombatPolicy`` post-hoc.

    Camera settle (``look_flight``) is owned exclusively by ``ActionArbiter``.
    Action cooldowns and reload tracking are committed ONLY when
    ``commit_dispatched(plan, sample, now)`` is called for actually dispatched actions.
    """

    def __init__(
        self,
        axes: dict[str, dict[str, float | int]] | None = None,
        *,
        policy: combat.CombatPolicy | None = None,
        weapon_behavior: WeaponBehavior | None = None,
        close_pitch_dist: float = CLOSE_PITCH_DIST_UNITS,
        close_pitch_max_counts: int = CLOSE_PITCH_MAX_COUNTS,
    ) -> None:
        if policy is not None and axes is None:
            yaw_axis, pitch_axis = policy.axes
            self.axes: dict[str, dict[str, float | int]] = {
                "yaw": dict(yaw_axis),
                "pitch": dict(pitch_axis),
            }
        else:
            src = axes or DEFAULT_AXES
            self.axes = {
                "yaw": dict(src["yaw"]),
                "pitch": dict(src["pitch"]),
            }
        self.policy = policy
        self.yaw_rate = float(self.axes["yaw"]["small_step_median"])
        self.pitch_rate = float(self.axes["pitch"]["small_step_median"])
        self.max_yaw_counts = int(self.axes["yaw"]["max_count_supported"])
        self.max_pitch_counts = int(self.axes["pitch"]["max_count_supported"])
        self.weapons = weapon_behavior or WeaponBehavior(CoverageTracker())
        self.close_pitch_dist = float(close_pitch_dist)
        self.close_pitch_max_counts = int(close_pitch_max_counts)

        self.max_clip: dict[str, int] = {}
        self.target: int | None = None
        self.next_action: float = 0.0
        self.reload_at: float | None = None
        self.reload_retry_ms = 0
        self.reload_ready_ms = 0
        self._reload_multiplier = 1.0
        self.reload_clip: int | None = None
        self.reload_weapon: str | None = None
        self._fired_clip: tuple[str, int, int] | None = None
        self._unspent_ms: list[int] = []
        self._last_sample: combat.CombatSample | None = None
        self.hold_started: dict[int, float] = {}
        self.last_distance: dict[int, list[tuple[float, float]]] = {}
        self._last_identity: tuple[int, int, int] | None = None
        self._last_engine_ms: int | None = None

    def reset(self) -> None:
        self.max_clip.clear()
        self.target = None
        self.next_action = 0.0
        self._clear_reload()
        self._reload_multiplier = 1.0
        self._fired_clip = None
        self._unspent_ms.clear()
        self._last_sample = None
        self.hold_started.clear()
        self.last_distance.clear()
        self._last_identity = None
        self._last_engine_ms = None

    def is_reloading(self, sample: combat.CombatSample | None) -> bool:
        """True while a previously dispatched reload for the held weapon is still pending."""
        if sample is None or self.reload_at is None:
            return False
        if sample.weapon != self.reload_weapon:
            return False
        return sample.clip <= (self.reload_clip or 0) or sample.engine_ms < self.reload_ready_ms

    def _clear_reload(self) -> None:
        self.reload_at = None
        self.reload_clip = None
        self.reload_weapon = None
        self.reload_retry_ms = 0
        self.reload_ready_ms = 0

    def _reload_evidence(self, sample: combat.CombatSample, now: float) -> None:
        if self.reload_at is None:
            return
        if not self.is_reloading(sample):
            self.next_action = min(self.next_action, now)
            self._clear_reload()
        elif (sample.clip <= (self.reload_clip or 0) and now - self.reload_at >= combat.RELOAD_PENDING_S
              and sample.engine_ms >= self.reload_retry_ms):
            self._clear_reload()

    def _in_knife_cone(self, sample: combat.CombatSample, target: combat.ZombieTarget) -> bool:
        off = combat.pose_error(target.position, sample.eye, sample.yaw, sample.pitch)
        if off is None:
            return False
        angle = math.hypot(*off)
        return (
            angle <= combat.KNIFE_ARC_DEG
            and math.dist(target.position, sample.eye) * math.sin(math.radians(angle)) <= combat.KNIFE_LATERAL_UNITS
        )

    def _select_target(
        self,
        sample: combat.CombatSample,
        visible: tuple[combat.ZombieTarget, ...],
    ) -> combat.ZombieTarget:
        ranked = sorted(visible, key=lambda t: (math.dist(t.position, sample.eye), t.entity))
        nearest = ranked[0]
        nearest_dist = math.dist(nearest.position, sample.eye)
        tracked = next((t for t in ranked if t.entity == self.target), nearest)
        tracked_dist = math.dist(tracked.position, sample.eye)
        chosen = tracked
        if nearest_dist <= combat.KNIFE_RANGE_UNITS:
            # The cone gates the strike, not the turn. Keep a reachable target in
            # front, otherwise turn to face an immediate threat before it hits.
            reachable = [t for t in ranked if math.dist(t.position, sample.eye) <= combat.KNIFE_RANGE_UNITS]
            aligned = [t for t in reachable if self._in_knife_cone(sample, t)]
            candidates = aligned or reachable
            chosen = tracked if tracked in candidates else candidates[0]
        elif nearest_dist <= combat.KNIFE_HOLD_RADIUS_UNITS < tracked_dist:
            chosen = nearest
        elif nearest_dist <= INTERACT_SAFE_THREAT_UNITS and tracked_dist > 2 * nearest_dist:
            # Break a distant lock for a closing threat, without switching on
            # every small change in the ordering of a group.
            chosen = nearest
        self.target = chosen.entity
        return chosen

    def _closing(self, entity: int, distance: float, now: float) -> bool:
        history = self.last_distance.setdefault(entity, [])
        history.append((now, distance))
        while history and now - history[0][0] > combat.CLOSING_WINDOW_S:
            history.pop(0)
        oldest_at, oldest = history[0]
        return now - oldest_at >= combat.CLOSING_MIN_SPAN_S and distance < oldest - combat.KNIFE_CLOSING_UNITS

    def _hold_for_knife(
        self,
        sample: combat.CombatSample,
        target: combat.ZombieTarget,
        distance: float,
        round_number: int | None,
        now: float,
        closing: bool,
    ) -> bool:
        if round_number not in combat.KNIFE_HOLD_ROUNDS or sample.clip <= 0:
            return False
        if not (combat.KNIFE_RANGE_UNITS < distance <= combat.KNIFE_HOLD_RADIUS_UNITS) or not closing:
            return False
        if sum(1 for other in sample.targets
               if math.dist(other.position, sample.eye) <= combat.KNIFE_HOLD_RADIUS_UNITS) != 1:
            return False
        started = self.hold_started.setdefault(target.entity, now)
        return now - started <= combat.KNIFE_HOLD_MAX_S

    def want_reload_window(self, sample: combat.CombatSample, distance: float) -> bool:
        profile = catalog.classify_weapon(sample.weapon)
        if profile.family not in ("automatic", "semi_rifle", "shotgun", "flame_acid", "wonder_beam"):
            return False
        threshold = 6 if profile.family == "semi_rifle" else profile.reload_at
        min_gap = 180.0 if profile.family == "semi_rifle" else 210.0
        # Don't spend three seconds topping off a rifle while a pack is
        # close enough to interrupt the route. A dry clip still forces a reload.
        if profile.family == "semi_rifle" and len(sample.targets) > 1 and distance <= NAV_THREAT_UNITS:
            return False
        return (
            0 < sample.clip <= threshold
            and sample.stock >= 8
            and distance >= min_gap
            and not sample.weapon_busy
            and not self.is_reloading(sample)
        )

    def _reload_threshold(self, weapon: str, profile: catalog.WeaponProfile) -> int:
        base = catalog.normalize_weapon_base(weapon)
        if base == "thompson":
            return 7
        if base == "m1carbine":
            return 6
        return profile.reload_at

    def _make_aim(
        self,
        yaw_err: float,
        pitch_err: float,
        distance: float,
        *,
        reason: str,
        priority: int,
    ) -> AimProposal | None:
        dx = max(-self.max_yaw_counts, min(self.max_yaw_counts, round(yaw_err / self.yaw_rate)))
        pitch_cap = self.close_pitch_max_counts if distance < self.close_pitch_dist else self.max_pitch_counts
        dy = max(-pitch_cap, min(pitch_cap, round(pitch_err / self.pitch_rate)))
        if dx == 0 and dy == 0:
            return None
        return AimProposal(
            look=(int(dx), int(dy)),
            source="combat",
            priority=priority,
            respects_settle=True,
            reason=reason,
        )

    def _passing_aim(
        self,
        previous: combat.CombatSample | None,
        sample: combat.CombatSample,
        candidate: combat.ZombieTarget,
        half_width: float,
        yaw_cap: float | None = None,
    ) -> AimProposal | None:
        """Follow lateral motion through the click without postponing the shot."""
        if previous is None or previous.weapon != sample.weapon:
            return None
        dt = sample.engine_ms - previous.engine_ms
        if not 0 < dt <= GEWEHR_FIRE_DELAY_MS:
            return None
        prior = next((t for t in previous.targets if t.entity == candidate.entity), None)
        if prior is None:
            return None
        # Compare relative positions in world coordinates. A camera turn
        # alone should never look like movement across the firing line.
        x, y = (candidate.position[i] - sample.eye[i] for i in (0, 1))
        dx = x - (prior.position[0] - previous.eye[0])
        dy = y - (prior.position[1] - previous.eye[1])
        if math.hypot(dx, dy) > 0.4 * dt:  # Reject discontinuities above 400 units/s.
            return None
        x += dx * GEWEHR_FIRE_DELAY_MS / dt
        y += dy * GEWEHR_FIRE_DELAY_MS / dt
        yaw = math.radians(sample.yaw)
        if abs(y * math.cos(yaw) - x * math.sin(yaw)) <= half_width:
            return None
        offset = combat.CombatPolicy.wrap(math.degrees(math.atan2(y, x)) - sample.yaw)
        if yaw_cap is not None:
            offset = max(-yaw_cap, min(yaw_cap, offset))
        return self._make_aim(offset, 0, math.hypot(x, y), reason="passing_lead", priority=70)

    def propose(
        self,
        sample: combat.CombatSample | None,
        *,
        now: float,
        round_number: int | None = 1,
        style: str = "aggressive",
        melee_slot: str = "knife",
        perks: set[str] | frozenset[str] = frozenset(),
        evading: bool = False,
        next_fire_ms: int = 0,
        radius: float | None = None,
        want_reload_window: bool = False,
    ) -> tuple[AimProposal | None, WeaponProposal]:
        """Compute combat ``(AimProposal | None, WeaponProposal)`` without mutating cooldowns."""
        if (
            sample is None
            or not math.isfinite(now)
            or not (sample.started <= sample.ended <= now <= sample.started + combat.FRESH_S)
            or sample.weapon == "none"
        ):
            self.target = None
            return (None, WeaponProposal(action="wait", reason="invalid_sample"))

        identity = (sample.generation, sample.epoch, sample.seq)
        if self._last_identity is not None:
            if identity[:2] != self._last_identity[:2]:
                self.target = None
                self._last_sample = None
                self._unspent_ms.clear()
                self._clear_reload()
                self.hold_started.clear()
                self.last_distance.clear()
                if identity[:2] > self._last_identity[:2]:
                    self.max_clip.clear()
                    self._last_identity = identity
                    self._last_engine_ms = sample.engine_ms
                return (None, WeaponProposal(action="wait", reason="epoch_changed"))
            if identity[2] < self._last_identity[2] or (
                self._last_engine_ms is not None and sample.engine_ms < self._last_engine_ms
            ):
                return (None, WeaponProposal(action="wait", reason="stale_sample"))

        self._last_identity = identity
        self._last_engine_ms = sample.engine_ms
        previous, self._last_sample = self._last_sample, sample
        if sample.clip >= 0:
            self.max_clip[sample.weapon] = max(sample.clip, self.max_clip.get(sample.weapon, 0))
        self._reload_evidence(sample, now)
        if self._fired_clip != (sample.weapon, sample.clip, sample.stock):
            self._unspent_ms.clear()
        while self._unspent_ms and sample.engine_ms - self._unspent_ms[0] > SEMI_UNSPENT_WINDOW_MS:
            self._unspent_ms.pop(0)

        profile = catalog.classify_weapon(sample.weapon)
        base = catalog.normalize_weapon_base(sample.weapon)
        perk_set = set(perks)
        # Solo perk_weapReloadMultiplier, captured at dispatch for the entire animation.
        self._reload_multiplier = 0.35 if "t2:speed_cola" in perks else 0.5 if "speed_cola" in perks else 1.0
        eff_radius = radius if radius is not None else self.weapons.effective_range(sample.weapon, style)
        visible = tuple(t for t in sample.targets if math.dist(t.position, sample.eye) <= eff_radius)

        # Proactive reload window during a safe gap.
        if want_reload_window:
            threshold = self._reload_threshold(sample.weapon, profile)
            if (
                not sample.weapon_busy
                and sample.stock > 0
                and self.reload_at is None
                and now >= self.next_action
                and 0 <= sample.clip <= threshold
            ):
                return (
                    None,
                    WeaponProposal(
                        action="reload",
                        reason="reload_window",
                        source="combat",
                        priority=55,
                    ),
                )

        if not visible:
            self.target = None
            if (
                not sample.weapon_busy
                and sample.stock > 0
                and self.reload_at is None
                and now >= self.next_action
                and (sample.clip == 0 or 0 < sample.clip <= self.max_clip.get(sample.weapon, 0) - 2)
            ):
                return (
                    None,
                    WeaponProposal(
                        action="reload",
                        reason="idle_reload",
                        source="combat",
                        priority=50,
                    ),
                )
            return (None, WeaponProposal(action="wait", reason="no_targets"))

        target = self._select_target(sample, visible)
        distance = math.dist(target.position, sample.eye)
        closing = self._closing(target.entity, distance, now)
        raw_offset = combat.pose_error(target.position, sample.eye, sample.yaw, sample.pitch)
        if raw_offset is None:
            self.target = None
            return (None, WeaponProposal(action="wait", reason="zero_offset"))
        raw_yaw, raw_pitch = raw_offset
        raw_angle = math.hypot(raw_yaw, raw_pitch)

        # Aim at upper chest/head when steady at range; torso when strafing or close.
        aim_point = target.position
        if (
            not evading
            and distance > 85.0
            and (base in ("m1carbine", "thompson") or (profile.headshot_z >= 10 and profile.family != "pistol"))
        ):
            aim_point = (target.position[0], target.position[1], target.position[2] + profile.headshot_z)
        aim_offset = combat.pose_error(aim_point, sample.eye, sample.yaw, sample.pitch) or raw_offset
        aim_yaw, aim_pitch = aim_offset
        angular_error = math.hypot(aim_yaw, aim_pitch)

        # 1. Melee preference (melee style, Bowie/War Club + Brawler, Blade Boomerang).
        nearest_dist = min(math.dist(t.position, sample.eye) for t in visible)
        if self.weapons.prefer_melee(sample, nearest_dist, style, melee_slot, perk_set):
            # Keep the strike selected above even if another zombie is closer behind us.
            melee_target = target
            if nearest_dist > combat.KNIFE_RANGE_UNITS:
                melee_target = min(visible, key=lambda t: (math.dist(t.position, sample.eye), t.entity))
            m_dist = math.dist(melee_target.position, sample.eye)
            m_off = combat.pose_error(melee_target.position, sample.eye, sample.yaw, sample.pitch) or raw_offset
            m_angle = math.hypot(*m_off)
            melee_reach = 240.0 if melee_slot == "boomerang" else 80.0
            if m_dist <= melee_reach:
                in_arc = (
                    (abs(m_off[0]) <= 24.0 and abs(m_off[1]) <= 30.0)
                    if melee_slot == "boomerang"
                    else (m_angle <= combat.KNIFE_ARC_DEG)
                )
                if in_arc:
                    if not sample.weapon_busy and now >= self.next_action:
                        return (
                            None,
                            WeaponProposal(
                                action="knife",
                                entity=melee_target.entity,
                                reason="prefer_melee",
                                source="combat",
                                priority=70,
                                angular_error_deg=m_angle,
                            ),
                        )
                    return (
                        None,
                        WeaponProposal(
                            action="wait",
                            entity=melee_target.entity,
                            reason="melee_cooldown",
                            angular_error_deg=m_angle,
                        ),
                    )
                aim = self._make_aim(m_off[0], m_off[1], m_dist, reason="melee_align", priority=70)
                return (
                    aim,
                    WeaponProposal(
                        action="wait",
                        entity=melee_target.entity,
                        reason="melee_align",
                        angular_error_deg=m_angle,
                    ),
                )
            aim = self._make_aim(m_off[0], m_off[1], m_dist, reason="melee_track", priority=65) if m_angle > 4.0 else None
            return (
                aim,
                WeaponProposal(
                    action="wait",
                    entity=melee_target.entity,
                    reason="melee_closing",
                    angular_error_deg=m_angle,
                ),
            )

        use_close_gun = (round_number is not None and round_number >= 2) and (
            profile.close_fire or base in ("m1carbine", "thompson")
        )

        # 2. Dry clip reload BEFORE aiming or close-range knife override (except round-1 knife-range pistol).
        # A partial semi-auto reload can still report rounds in the old magazine.
        pending_semi = profile.family == "semi_rifle" and self.reload_at is not None
        # Once the rounds have transferred, a close knife can interrupt the
        # rest of the animation without forfeiting the fresh magazine.
        reload_knife = (
            pending_semi and sample.clip > (self.reload_clip or 0)
            and melee_slot == "knife" and distance <= combat.KNIFE_RANGE_UNITS
        )
        if (sample.clip == 0 and sample.stock > 0) or (pending_semi and not reload_knife):
            round1_close_knife = (
                distance <= combat.KNIFE_RANGE_UNITS
                and (round_number or 1) == 1
                and not use_close_gun
            )
            if not round1_close_knife:
                if not sample.weapon_busy and now >= self.next_action and self.reload_at is None:
                    return (
                        None,
                        WeaponProposal(
                            action="reload",
                            entity=target.entity,
                            reason="dry_reload",
                            source="combat",
                            priority=75,
                            angular_error_deg=angular_error,
                        ),
                    )
                aim = (
                    self._make_aim(aim_yaw, aim_pitch, distance, reason="track_during_reload", priority=50)
                    if angular_error > 1.5 else None
                )
                return (
                    aim,
                    WeaponProposal(
                        action="wait",
                        entity=target.entity,
                        reason="reload_pending",
                        angular_error_deg=angular_error,
                    ),
                )

        # 3. Splash safety (Ray Gun / Panzerschrek / M1 GL).
        if self.weapons.splash_danger(sample.weapon, distance, perk_set):
            if (
                distance <= combat.KNIFE_RANGE_UNITS
                and raw_angle <= combat.KNIFE_ARC_DEG
                and distance * math.sin(math.radians(raw_angle)) <= combat.KNIFE_LATERAL_UNITS
                and not sample.weapon_busy
                and now >= self.next_action
            ):
                return (
                    None,
                    WeaponProposal(
                        action="knife",
                        entity=target.entity,
                        reason="splash_fallback_knife",
                        source="combat",
                        priority=70,
                        angular_error_deg=raw_angle,
                    ),
                )
            return (
                None,
                WeaponProposal(
                    action="wait",
                    entity=target.entity,
                    reason="splash_danger",
                    source="combat",
                    priority=60,
                    angular_error_deg=angular_error,
                ),
            )

        # A dispatched click does not guarantee a shot. After repeated ignored
        # semi-auto clicks, take a ready knife strike instead of clicking again.
        stalled_fire = (
            len(self._unspent_ms) >= SEMI_UNSPENT_LIMIT and melee_slot == "knife"
            and self.reload_at is None and self._in_knife_cone(sample, target)
        )
        # 4. Close knife cone for non-close-fire weapons (or round 1 / empty gun).
        if distance <= combat.KNIFE_RANGE_UNITS and (
            not use_close_gun or sample.clip <= 0 or stalled_fire or reload_knife
        ):
            if (
                raw_angle <= combat.KNIFE_ARC_DEG
                and distance * math.sin(math.radians(raw_angle)) <= combat.KNIFE_LATERAL_UNITS
            ):
                if not sample.weapon_busy and now >= self.next_action:
                    return (
                        None,
                        WeaponProposal(
                            action="knife",
                            entity=target.entity,
                            reason="close_knife",
                            source="combat",
                            priority=70,
                            angular_error_deg=raw_angle,
                        ),
                    )
                return (
                    None,
                    WeaponProposal(
                        action="wait",
                        entity=target.entity,
                        reason="knife_cooldown",
                        angular_error_deg=raw_angle,
                    ),
                )
            aim = self._make_aim(raw_yaw, raw_pitch, distance, reason="close_knife_align", priority=65)
            return (
                aim,
                WeaponProposal(
                    action="wait",
                    entity=target.entity,
                    reason="close_knife_align",
                    angular_error_deg=raw_angle,
                ),
            )

        # 5. Close-range passing hipfire shots (while strafing or fighting close with close_fire guns).
        if use_close_gun and sample.clip > 0 and self.reload_at is None:
            max_close = 220.0 if profile.family == "automatic" else 165.0
            half_width = 16.0 if profile.family == "automatic" else RIFLE_HIPFIRE_HALF_WIDTH
            yaw_cap = 18.0 if profile.family == "automatic" else RIFLE_HIPFIRE_YAW_CAP
            for candidate in sorted(visible, key=lambda t: (math.dist(t.position, sample.eye), t.entity)):
                cand_dist = math.dist(sample.eye, candidate.position)
                if cand_dist > max_close:
                    continue
                if self.weapons.splash_danger(sample.weapon, cand_dist, perk_set):
                    continue
                cand_err = combat.pose_error(candidate.position, sample.eye, sample.yaw, sample.pitch)
                if cand_err is None:
                    continue
                yaw_tol = min(yaw_cap, math.degrees(math.atan2(half_width, max(cand_dist, 1.0))))
                pitch_tol = min(26.0, math.degrees(math.atan2(28.0, max(cand_dist, 1.0))))
                if abs(cand_err[0]) <= yaw_tol and abs(cand_err[1]) <= pitch_tol:
                    cand_angle = math.hypot(*cand_err)
                    if not sample.weapon_busy and sample.engine_ms >= next_fire_ms and now >= self.next_action:
                        aim = None
                        if evading and base == "gewehr43":
                            aim = self._passing_aim(previous, sample, candidate, half_width, yaw_cap)
                        return (
                            aim,
                            WeaponProposal(
                                action="fire",
                                entity=candidate.entity,
                                reason="close_passing_fire",
                                source="combat",
                                priority=70,
                                angular_error_deg=cand_angle,
                            ),
                        )
                    return (
                        None,
                        WeaponProposal(
                            action="wait",
                            entity=candidate.entity,
                            reason="close_fire_cooldown",
                            angular_error_deg=cand_angle,
                        ),
                    )

            # Inside knife range with a close_fire weapon: align torso with bounded pitch or hipfire.
            if distance <= combat.KNIFE_RANGE_UNITS:
                if abs(raw_yaw) <= 14.0 and abs(raw_pitch) <= 24.0:
                    if not sample.weapon_busy and sample.engine_ms >= next_fire_ms and now >= self.next_action:
                        # This wider cone catches targets already outside the
                        # passing cone. Allow the usual bounded close turn.
                        aim = None
                        if evading and base == "gewehr43":
                            aim = self._passing_aim(previous, sample, target, half_width)
                        return (
                            aim,
                            WeaponProposal(
                                action="fire",
                                entity=target.entity,
                                reason="close_hipfire",
                                source="combat",
                                priority=70,
                                angular_error_deg=raw_angle,
                            ),
                        )
                    return (
                        None,
                        WeaponProposal(
                            action="wait",
                            entity=target.entity,
                            reason="close_fire_cooldown",
                            angular_error_deg=raw_angle,
                        ),
                    )
                aim = self._make_aim(raw_yaw, raw_pitch, distance, reason="close_aim", priority=70)
                return (
                    aim,
                    WeaponProposal(
                        action="wait",
                        entity=target.entity,
                        reason="close_aim",
                        angular_error_deg=raw_angle,
                    ),
                )

        # 6. Standard ranged aim & fire / ADS fire.
        miss_units = combat.fire_miss_units(sample.weapon, combat.CONTROLLER_VERSION)
        refused = sample.clip > 0 and distance * math.radians(angular_error) > miss_units
        if angular_error > 1.5 or refused:
            aim = self._make_aim(aim_yaw, aim_pitch, distance, reason="target_align", priority=60)
            return (
                aim,
                WeaponProposal(
                    action="wait",
                    entity=target.entity,
                    reason="aiming",
                    angular_error_deg=angular_error,
                ),
            )

        if sample.weapon_busy:
            return (
                None,
                WeaponProposal(
                    action="wait",
                    entity=target.entity,
                    reason="weapon_busy",
                    angular_error_deg=angular_error,
                ),
            )
        if now < self.next_action or sample.engine_ms < next_fire_ms:
            return (
                None,
                WeaponProposal(
                    action="wait",
                    entity=target.entity,
                    reason="fire_cooldown",
                    angular_error_deg=angular_error,
                ),
            )
        if self._hold_for_knife(sample, target, distance, round_number, now, closing):
            return (
                None,
                WeaponProposal(
                    action="wait",
                    entity=target.entity,
                    reason="knife_hold",
                    angular_error_deg=angular_error,
                ),
            )
        if sample.clip > 0:
            if profile.ads and not evading and distance >= profile.ads_min_dist:
                return (
                    None,
                    WeaponProposal(
                        action="ads_fire",
                        entity=target.entity,
                        reason="ads_rifle",
                        source="combat",
                        priority=65,
                        angular_error_deg=angular_error,
                    ),
                )
            # Evasion keeps the rifle at the hip even outside the passing
            # cone. Relative motion during the click still shifts the target.
            aim = None
            if evading and base == "gewehr43":
                aim = self._passing_aim(previous, sample, target, RIFLE_HIPFIRE_HALF_WIDTH, RIFLE_HIPFIRE_YAW_CAP)
            return (
                aim,
                WeaponProposal(
                    action="fire",
                    entity=target.entity,
                    reason="ranged_fire",
                    source="combat",
                    priority=65,
                    angular_error_deg=angular_error,
                ),
            )
        return (
            None,
            WeaponProposal(
                action="wait",
                entity=target.entity,
                reason="out_of_ammo",
                angular_error_deg=angular_error,
            ),
        )

    def commit_dispatched(
        self,
        plan: TickPlan,
        sample: combat.CombatSample | None,
        now: float,
    ) -> None:
        """Commit cooldowns and reload tracking ONLY for actions that actually dispatched."""
        action = plan.weapon.action
        if action == "fire" and sample is not None and catalog.classify_weapon(sample.weapon).family == "semi_rifle":
            self._fired_clip = (sample.weapon, sample.clip, sample.stock)
            self._unspent_ms.append(sample.engine_ms)
            self._unspent_ms = self._unspent_ms[-SEMI_UNSPENT_LIMIT:]
        elif action != "wait":
            self._unspent_ms.clear()
        if action == "knife":
            if sample is not None and self.is_reloading(sample) and sample.clip > (self.reload_clip or 0):
                # An interrupted reload must not later clear the new melee cooldown.
                self._clear_reload()
            self.next_action = now + combat.KNIFE_COOLDOWN_S
        elif action in ("fire", "ads_fire"):
            self.next_action = now + 0.16
        elif action == "reload":
            idle = plan.weapon.reason in ("idle_reload", "reload_window")
            self.next_action = now + (combat.IDLE_RELOAD_S if idle else combat.RELOAD_RETRY_S)
            if sample is not None:
                self.reload_at = now
                semi = catalog.classify_weapon(sample.weapon).family == "semi_rifle"
                self.reload_retry_ms = sample.engine_ms + SEMI_RELOAD_MIN_MS if semi else 0
                partial_ms, empty_ms = RIFLE_RELOAD_MS.get(catalog.normalize_weapon_base(sample.weapon), (0, 0))
                duration = empty_ms if sample.clip == 0 else partial_ms
                self.reload_ready_ms = sample.engine_ms + round(duration * self._reload_multiplier)
                self.reload_clip = sample.clip
                self.reload_weapon = sample.weapon


# ---------------------------------------------------------------------------
# ActionArbiter (single camera owner + engine-physics invariants)
# ---------------------------------------------------------------------------


class ActionArbiter:
    """Resolves per-tick proposals into a single valid ``TickPlan``.

    Sole owner of ``look_flight`` camera settle state across all subsystems
    (combat, navigation, tactical frag throws, unstuck).
    """

    def __init__(
        self,
        axes: dict[str, dict[str, float | int]] | None = None,
        *,
        look_settle_s: float = combat.LOOK_SETTLE_S,
        look_landed_deg: float = combat.LOOK_LANDED_DEG,
        interact_safe_threat: float = INTERACT_SAFE_THREAT_UNITS,
    ) -> None:
        src = axes or DEFAULT_AXES
        self.axes = {
            "yaw": dict(src["yaw"]),
            "pitch": dict(src["pitch"]),
        }
        self.yaw_rate = float(self.axes["yaw"]["small_step_median"])
        self.pitch_rate = float(self.axes["pitch"]["small_step_median"])
        self.look_settle_s = float(look_settle_s)
        self.look_landed_deg = float(look_landed_deg)
        self.interact_safe_threat = float(interact_safe_threat)
        # (started_at, yaw_at, pitch_at, yaw_cmd_deg, pitch_cmd_deg)
        self.look_flight: tuple[float, float, float, float, float] | None = None
        self._last_epoch_gen: tuple[int, int] | None = None

    def reset(self) -> None:
        self.look_flight = None
        self._last_epoch_gen = None

    def _sync_epoch(self, sample: combat.CombatSample | None) -> None:
        if sample is None:
            return
        eg = (sample.generation, sample.epoch)
        if self._last_epoch_gen is not None and eg != self._last_epoch_gen:
            self.look_flight = None
        self._last_epoch_gen = eg

    def look_in_flight(self, sample: combat.CombatSample | None, now: float) -> bool:
        """True while the last committed look has neither landed nor timed out."""
        self._sync_epoch(sample)
        if self.look_flight is None:
            return False
        started, yaw_at, pitch_at, yaw_cmd, pitch_cmd = self.look_flight
        if now < started or (now - started) > self.look_settle_s:
            self.look_flight = None
            return False
        if sample is None:
            return True
        pending_yaw = yaw_cmd - combat.CombatPolicy.wrap(sample.yaw - yaw_at)
        pending_pitch = pitch_cmd - (sample.pitch - pitch_at)
        if abs(pending_yaw) <= self.look_landed_deg and abs(pending_pitch) <= self.look_landed_deg:
            self.look_flight = None
            return False
        return True

    def commit_look(
        self,
        sample: combat.CombatSample,
        now: float,
        dx: int,
        dy: int,
        *,
        sensitivity_scale: float = 1.0,
    ) -> None:
        """Record an actually-dispatched look so subsequent ticks wait for settle."""
        if dx == 0 and dy == 0:
            return
        self._last_epoch_gen = (sample.generation, sample.epoch)
        self.look_flight = (
            float(now),
            float(sample.yaw),
            float(sample.pitch),
            float(dx) * self.yaw_rate * sensitivity_scale,
            float(dy) * self.pitch_rate * sensitivity_scale,
        )

    def resolve(
        self,
        sample: combat.CombatSample | None,
        *,
        now: float,
        reloading: bool = False,
        movement_proposals: Iterable[MovementProposal | None] = (),
        aim_proposals: Iterable[AimProposal | None] = (),
        weapon_proposals: Iterable[WeaponProposal | None] = (),
        interact_proposals: Iterable[InteractProposal | None] = (),
        threat_distance: float = math.inf,
    ) -> TickPlan:
        self._sync_epoch(sample)
        rejections: list[dict[str, str]] = []

        def reject(kind: str, source: str, reason: str) -> None:
            rejections.append({"kind": kind, "source": source, "reason": reason})

        mv_list = [p for p in movement_proposals if p is not None]
        aim_list = [p for p in aim_proposals if p is not None and p.look != (0, 0)]
        wp_list = [p for p in weapon_proposals if p is not None and p.action != "wait"]
        ix_list = [p for p in interact_proposals if p is not None]

        # 1. Blocking interaction gate.
        winning_interact: InteractProposal | None = None
        if ix_list:
            ranked_ix = sorted(enumerate(ix_list), key=lambda pair: (-pair[1].priority, pair[0]))
            candidate_ix = ranked_ix[0][1]
            for _, loser in ranked_ix[1:]:
                reject("interact", loser.source, "lower_priority")
            if reloading:
                reject("interact", candidate_ix.source, "reloading")
            elif sample is not None and sample.weapon_busy:
                reject("interact", candidate_ix.source, "weapon_busy")
            elif candidate_ix.action != "unstuck" and threat_distance <= self.interact_safe_threat:
                reject("interact", candidate_ix.source, "threat_close")
            else:
                winning_interact = candidate_ix

        if winning_interact is not None:
            for mv in mv_list:
                if mv.keys or mv.sprint or mv.crouch or mv.jump:
                    reject("movement", mv.source, "blocked_by_interact")
            for wp in wp_list:
                reject("weapon", wp.source, "blocked_by_interact")
            surviving_aims: list[AimProposal] = []
            for aim in aim_list:
                if aim.priority < winning_interact.priority:
                    reject("aim", aim.source, "blocked_by_interact")
                else:
                    surviving_aims.append(aim)
            winning_aim: AimProposal | None = None
            if surviving_aims:
                ranked_aim = sorted(
                    enumerate(surviving_aims),
                    key=lambda pair: (-pair[1].priority, -_AIM_SOURCE_RANK.get(pair[1].source, 0), pair[0]),
                )
                top_aim = ranked_aim[0][1]
                for _, loser in ranked_aim[1:]:
                    reject("aim", loser.source, "lower_priority")
                if top_aim.respects_settle and self.look_in_flight(sample, now):
                    reject("aim", top_aim.source, "look_in_flight")
                else:
                    winning_aim = top_aim
            return TickPlan(
                movement=MovementProposal(
                    keys="",
                    sprint=False,
                    crouch=False,
                    jump=False,
                    source="interact_gate",
                    priority=winning_interact.priority,
                    reason=f"interact:{winning_interact.action}",
                ),
                aim=winning_aim,
                weapon=WeaponProposal(
                    action="wait",
                    source="interact_gate",
                    reason=f"interact:{winning_interact.action}",
                ),
                interact=winning_interact,
                rejections=rejections,
            )

        # 2. Movement winner & stance invariants.
        if mv_list:
            ranked_mv = sorted(enumerate(mv_list), key=lambda pair: (-pair[1].priority, pair[0]))
            movement = ranked_mv[0][1]
            for _, loser in ranked_mv[1:]:
                if loser.keys or loser.sprint or loser.crouch or loser.jump:
                    reject("movement", loser.source, "lower_priority")
        else:
            movement = MovementProposal()

        if reloading and movement.sprint:
            movement = replace(movement, sprint=False)
            reject("movement", movement.source, "reload_blocks_sprint")

        if movement.sprint and movement.keys not in FORWARD_SPRINT_KEYS:
            movement = replace(movement, sprint=False)
            reject("movement", movement.source, "sprint_requires_forward")

        if movement.crouch and (movement.keys != "" or movement.sprint or movement.jump):
            movement = replace(movement, crouch=False)
            reject("movement", movement.source, "crouch_requires_still")

        # 3. Single camera owner per tick.
        threats_active = (sample is not None and bool(sample.targets)) or math.isfinite(threat_distance)
        eligible_aims: list[AimProposal] = []
        has_combat_aim = any(a.source == "combat" for a in aim_list)
        for aim in aim_list:
            if aim.source in FORBIDDEN_ESCAPE_CAMERA_SOURCES and threats_active:
                reject("aim", aim.source, "escape_cannot_spin_camera")
                continue
            if aim.source == "navigation" and threats_active and (has_combat_aim or threat_distance <= NAV_THREAT_UNITS):
                reject("aim", aim.source, "combat_owns_camera")
                continue
            eligible_aims.append(aim)

        winning_aim = None
        if eligible_aims:
            ranked_aim = sorted(
                enumerate(eligible_aims),
                key=lambda pair: (-pair[1].priority, -_AIM_SOURCE_RANK.get(pair[1].source, 0), pair[0]),
            )
            top_aim = ranked_aim[0][1]
            for _, loser in ranked_aim[1:]:
                reject("aim", loser.source, "lower_priority")

            if (
                reloading
                and movement.keys != ""
                and sample is not None
                and sample.clip == 0
                and top_aim.source == "combat"
            ):
                reject("aim", top_aim.source, "hold_heading_during_dry_reload")
            elif top_aim.respects_settle and self.look_in_flight(sample, now):
                reject("aim", top_aim.source, "look_in_flight")
            else:
                winning_aim = top_aim
        else:
            # Advance settle timer / clear landed flight even on ticks without a look proposal.
            self.look_in_flight(sample, now)

        # 4. Weapon winner & action-movement coupling.
        if wp_list:
            ranked_wp = sorted(enumerate(wp_list), key=lambda pair: (-pair[1].priority, pair[0]))
            weapon = ranked_wp[0][1]
            for _, loser in ranked_wp[1:]:
                reject("weapon", loser.source, "lower_priority")
        else:
            weapon = WeaponProposal()

        if sample is not None and sample.weapon_busy and weapon.action in WEAPON_BUSY_BLOCKED_ACTIONS:
            reject("weapon", weapon.source, "weapon_busy")
            weapon = WeaponProposal(
                action="wait",
                entity=weapon.entity,
                reason="weapon_busy",
                source=weapon.source,
                angular_error_deg=weapon.angular_error_deg,
            )

        if weapon.action == "ads_fire" and movement.keys != "":
            if "ads_only" in weapon.reason:
                reject("weapon", weapon.source, "ads_requires_still")
                weapon = WeaponProposal(
                    action="wait",
                    entity=weapon.entity,
                    reason="ads_requires_still",
                    source=weapon.source,
                    angular_error_deg=weapon.angular_error_deg,
                )
            else:
                reject("weapon", weapon.source, "ads_downgraded_while_moving")
                weapon = replace(weapon, action="fire", reason=f"{weapon.reason}:hipfire_fallback")

        if movement.sprint and weapon.action in SPRINT_BLOCKING_WEAPON_ACTIONS:
            movement = replace(movement, sprint=False)
            reject("movement", movement.source, "action_disables_sprint")

        return TickPlan(
            movement=movement,
            aim=winning_aim,
            weapon=weapon,
            interact=None,
            rejections=rejections,
        )
