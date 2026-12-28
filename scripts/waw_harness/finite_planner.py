"""Map-agnostic, verifiable goal planner for assisted Zombies playtesting.

Unifies all shopping, resupply, barrier-opening, Mystery Box, Roguelite, and
Station goals under one lifecycle:

    discover -> afford -> route -> interact -> verify -> recover

Operates purely on ``WorldState`` (runtime-discovered interactables with
catalog fallback), ``CombatSample``, and strategic ``order`` dicts. Contains
zero hardcoded map coordinates, room rectangles, or Nacht-only branches.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Any

from waw_harness import finite_catalog as catalog
from waw_harness import playerbot_navigate as nav
from waw_harness.finite_arbiter import NAV_THREAT_UNITS
from waw_harness.finite_steering import AHEAD_DIST
from waw_harness.finite_world import Interactable, WorldState

SAME_FLOOR_Z_TOL = 90.0
STARTER_FLOOR_MARGIN = 8.0
STANDING_EYE_HEIGHT = 60.0
WALL_INTERACT_RADIUS = 30.0
STATION_INTERACT_RADIUS = 48.0
PERK_APPROACH_RADIUS = 150.0
PERK_APPROACH_SHORTFALL = 200
BARRIER_INTERACT_RADIUS = 62.0
BOX_INTERACT_RADIUS = 46.0

STARTER_PISTOLS = frozenset({"colt", "m1911"})
CARBINE_WALLS = ("m1carbine", "gewehr43")
PREFERRED_STARTER_WALLS = (*CARBINE_WALLS, "kar98k")
LOW_AMMO_TOTAL = 30
URGENT_AMMO_TOTAL = 15
DEFAULT_PERK_PRIORITY: tuple[str, ...] = (
    "juggernog", "quick_revive", "staminup", "double_tap", "speed_cola",
    "brawler", "lightweight", "ap", "mule_kick",
    *(f"t2:{k}" for k in catalog.STANDARD_PERK_COSTS),
    *catalog.APEX_PERK_COSTS,
)

# Minimum reserve before considering an ammo refill on an owned wall gun.
REFILL_STOCK_BY_FAMILY: dict[str, int] = {
    "automatic": 110,
    "semi_rifle": 60,
    "bolt_sniper": 12,
    "shotgun": 18,
    "pistol": 24,
}


@dataclass(frozen=True)
class PlannedGoal:
    """One concrete, verifiable objective selected for navigation & interaction."""

    key: str
    kind: str               # approach | station | wallbuy | stock_wall | box | barrier | roguelite
    item: str               # canonical item / weapon / barrier key
    target: nav.Target      # 3D floor="any" destination
    cost: int
    interact_action: str | None  # None for movement only
    payload: dict[str, Any] = field(default_factory=dict)
    reason: str = ""


def _point_to_segment_2d(px: float, py: float, ax: float, ay: float, bx: float, by: float) -> float:
    dx, dy = bx - ax, by - ay
    len2 = dx * dx + dy * dy
    if len2 <= 1e-6:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / len2))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def _same_floor(z1: float, z2: float, tol: float = SAME_FLOOR_Z_TOL) -> bool:
    return abs(z1 - z2) <= tol


def _refill_approach_threatened(sample: Any, wall: Interactable) -> bool:
    """Would walking toward Use range put a visible enemy inside the combat radius?"""
    x, y, z = sample.eye
    dx, dy = wall.x - x, wall.y - y
    distance = math.hypot(dx, dy)
    reach = min(AHEAD_DIST, distance - WALL_INTERACT_RADIUS)
    if reach <= 0:
        return False
    ux, uy = dx / distance, dy / distance
    for target in sample.targets:
        tx, ty, _ = target.position
        along = min(reach, (tx - x) * ux + (ty - y) * uy)
        if along > 0 and math.dist((x + along * ux, y + along * uy, z), target.position) <= NAV_THREAT_UNITS:
            return True
    return False


def _between_endpoints(dist: float, d_eye: float, d_dest: float, offset: float) -> bool:
    """Reject side doors consistently when detecting and choosing a blocker."""
    if max(d_eye, d_dest) >= dist:
        return False
    # Outside Use range require more distance along the route than across
    # it at both ends. A prior timeout does not make a side door mandatory.
    return offset <= BARRIER_INTERACT_RADIUS or min(d_eye, d_dest) >= math.sqrt(2) * offset


def _target_z(obj: Interactable) -> float:
    # Station and Roguelite probes report floor-snapped origins. Both the
    # planner and Navigator compare their destinations to the player's eye.
    if obj.kind in ("station", "roguelite"):
        return obj.z + STANDING_EYE_HEIGHT
    return obj.z


def _make_target(name: str, obj: Interactable, radius: float) -> nav.Target:
    return nav.Target(name, obj.x, obj.y, _target_z(obj), radius, face=True, floor="any")


class GoalPlanner:
    """Selects the next feasible, verifiable shopping or progression goal on any map."""

    def __init__(self, *, failure_backoff_s: float = 18.0) -> None:
        self.failure_backoff_s = float(failure_backoff_s)
        self._blocked_until: dict[str, float] = {}
        self._needs_barrier_for: set[str] = set()
        self._starter_item: str | None = None

    def reset(self) -> None:
        self._blocked_until.clear()
        self._needs_barrier_for.clear()
        self._starter_item = None

    def note_unreachable(self, goal_key: str, now: float, *, reason: str = "") -> None:
        """Back off a goal that failed navigation, and mark it as potentially barrier-gated."""
        self._blocked_until[goal_key] = now + self.failure_backoff_s
        if reason in ("blocked", "other_floor", "time_cap"):
            self._needs_barrier_for.add(goal_key)

    def note_barrier_opened(self) -> None:
        """A newly opened barrier may have unlocked previously unreachable goals."""
        self._blocked_until.clear()
        self._needs_barrier_for.clear()

    def _is_backed_off(self, key: str, now: float) -> bool:
        return now < self._blocked_until.get(key, 0.0)

    def _find_gating_barrier(
        self,
        world: WorldState,
        eye: tuple[float, float, float],
        dest: Interactable,
        now: float,
    ) -> Interactable | None:
        """Pick a closed barrier on our floor likely separating ``eye`` from ``dest``."""
        closed = [
            b for b in world.interactables.find("barrier", only_closed=True)
            if _same_floor(b.z, eye[2], tol=115.0)
            and not self._is_backed_off(f"barrier:{b.item}", now)
        ]
        if not closed:
            return None

        ex, ey, ez = eye
        dist_dest = math.hypot(dest.x - ex, dest.y - ey)
        dest_z = _target_z(dest)
        different_floor = not _same_floor(dest_z, ez)

        candidates: list[tuple[float, Interactable]] = []
        for barrier in closed:
            seg_dist = _point_to_segment_2d(barrier.x, barrier.y, ex, ey, dest.x, dest.y)
            d_eye = math.hypot(barrier.x - ex, barrier.y - ey)
            d_dest = math.hypot(barrier.x - dest.x, barrier.y - dest.y)
            # A barrier along the corridor between eye and dest, or a debris/stair blocker
            # when the destination is on another floor.
            if different_floor:
                # Prefer stair/elevated debris whose z bridges our floor and the destination floor.
                lo_z, hi_z = min(ez, dest_z), max(ez, dest_z)
                between_z = lo_z + 15.0 <= barrier.z <= hi_z + 15.0
                score = (
                    d_eye * 0.5 + d_dest * 0.25
                    + (0.0 if barrier.item.startswith("debris:") else 220.0)
                    + (0.0 if between_z else 140.0)
                )
                candidates.append((score, barrier))
            elif (_between_endpoints(dist_dest, d_eye, d_dest, seg_dist)
                  and seg_dist < max(260.0, dist_dest * 0.45)):
                score = seg_dist + d_eye * 0.25
                candidates.append((score, barrier))
        if not candidates:
            return None
        candidates.sort(key=lambda row: row[0])
        return candidates[0][1]

    def _barrier_goal(self, barrier: Interactable, reason: str) -> PlannedGoal:
        kind_part, _, key_part = barrier.item.partition(":")
        bkind = "zombie_debris" if kind_part == "debris" else "zombie_door"
        cost = barrier.cost if barrier.cost is not None else 1000
        return PlannedGoal(
            key=f"barrier:{barrier.item}",
            kind="barrier",
            item=barrier.item,
            target=_make_target(f"barrier_{barrier.item}", barrier, BARRIER_INTERACT_RADIUS),
            cost=cost,
            interact_action="barrier",
            payload={"kind": bkind, "key": key_part or barrier.item, "cost": cost},
            reason=reason,
        )

    def _gate_or_return(
        self,
        world: WorldState,
        eye: tuple[float, float, float],
        dest: Interactable,
        goal: PlannedGoal,
        now: float,
        *,
        save_combined: bool = True,
        measured_descent: bool = False,
    ) -> PlannedGoal | None:
        """Return ``goal`` if directly reachable, or its gating barrier if needed & affordable."""
        if self._is_backed_off(goal.key, now):
            return None
        reachable = measured_descent or _same_floor(_target_z(dest), eye[2])
        needs_barrier = (
            not reachable
            or goal.key in self._needs_barrier_for
            or self._ray_clearly_blocked_by_barrier(world, eye, dest, now)
        )
        if needs_barrier:
            barrier = self._find_gating_barrier(world, eye, dest, now)
            if barrier is None:
                return goal if reachable and world.balance >= goal.cost else None
            b_cost = barrier.cost if barrier.cost is not None else 1000
            required = b_cost + goal.cost + goal.payload.get("reserve", 0) if save_combined else b_cost
            if world.balance < required:
                return None
            return self._barrier_goal(barrier, reason=f"unlock_{goal.item}")
        if world.balance < goal.cost:
            return None
        return goal

    def _ray_clearly_blocked_by_barrier(
        self,
        world: WorldState,
        eye: tuple[float, float, float],
        dest: Interactable,
        now: float,
    ) -> bool:
        """True if a same-floor closed barrier sits directly between ``eye`` and a distant ``dest``."""
        dist = math.hypot(dest.x - eye[0], dest.y - eye[1])
        if dist < 240.0:
            return False
        for b in world.interactables.find("barrier", only_closed=True):
            # Ignore barriers on another floor (e.g. upstairs couch debris) for ground-floor rays.
            if not _same_floor(b.z, eye[2], tol=70.0):
                continue
            if self._is_backed_off(f"barrier:{b.item}", now):
                continue
            d_eye = math.hypot(b.x - eye[0], b.y - eye[1])
            d_dest = math.hypot(b.x - dest.x, b.y - dest.y)
            seg = _point_to_segment_2d(b.x, b.y, eye[0], eye[1], dest.x, dest.y)
            if seg <= 185.0 and _between_endpoints(dist, d_eye, d_dest, seg):
                return True
        return False

    def _stock_wall_goal(
        self,
        world: WorldState,
        eye: tuple[float, float, float],
        item: str,
        sample: Any,
        now: float,
        *,
        save_combined: bool = True,
        reason: str = "stock_wall",
    ) -> PlannedGoal | None:
        obj = world.interactables.nearest("stock_wall", eye, item=item, same_floor_tol=None)
        if obj is None:
            return None
        base = catalog.normalize_weapon_base(sample.weapon)
        owned = base == catalog.normalize_weapon_base(item)
        gun_cost, ammo_cost = catalog.STOCK_WALL_COSTS.get(item, (obj.cost or 1000, 500))
        cost = ammo_cost if (owned and item != "stielhandgranate") else gun_cost
        goal = PlannedGoal(
            key=f"stock_wall:{item}",
            kind="stock_wall",
            item=item,
            target=_make_target(f"wall_{item}", obj, WALL_INTERACT_RADIUS),
            cost=cost,
            interact_action="stock_wall",
            payload={"item": item, "owned": owned, "cost": cost},
            reason=reason,
        )
        descent = False
        if (owned and reason in ("routine_refill", "urgent_refill")
                and sample.clip + sample.stock <= LOW_AMMO_TOTAL and eye[2] - obj.z > SAME_FLOOR_Z_TOL):
            descent = world.spatial.descent_heading(
                eye, (*obj.xy, obj.z), sample.targets, sample.engine_ms,
            ) is not None
            if not descent:
                return None
        return self._gate_or_return(world, eye, obj, goal, now, save_combined=save_combined,
                                    measured_descent=descent)

    def _refill_reserve(self, world: WorldState, sample: Any) -> int:
        base = catalog.normalize_weapon_base(sample.weapon)
        if base in catalog.STOCK_WALL_COSTS and world.interactables.get("stock_wall", base) is not None:
            return catalog.STOCK_WALL_COSTS[base][1]
        return 0

    def _needs_ammo_refill(self, world: WorldState, sample: Any, eye: tuple[float, float, float]) -> Interactable | None:
        base = catalog.normalize_weapon_base(sample.weapon)
        if base in STARTER_PISTOLS or base not in catalog.STOCK_WALL_COSTS:
            return None
        obj = world.interactables.nearest("stock_wall", eye, item=base, same_floor_tol=SAME_FLOOR_Z_TOL)
        if obj is None and sample.clip + sample.stock <= LOW_AMMO_TOTAL:
            # A lower wall is usable only with a measured landing. The
            # stock wall goal verifies it before authorizing the trip.
            lower = world.interactables.nearest("stock_wall", eye, item=base, same_floor_tol=None)
            if lower and lower.z < eye[2]:
                return lower
        if obj is None:
            return None
        profile = catalog.classify_weapon(sample.weapon)
        refill_stock = REFILL_STOCK_BY_FAMILY.get(profile.family, 45)
        if sample.clip + sample.stock <= LOW_AMMO_TOTAL:
            return obj
        # Navigation suspends shooting outside the combat radius. With
        # rounds to spare, fight first if the wall route leads into danger.
        if sample.stock <= refill_stock and not _refill_approach_threatened(sample, obj):
            return obj
        return None

    def _starter_gun_goal(
        self,
        world: WorldState,
        sample: Any,
        eye: tuple[float, float, float],
        now: float,
        previous: str | None,
    ) -> PlannedGoal | None:
        """If still holding a starter pistol, arm with the best same-floor starter wall rifle.

        If a semi-auto rifle (M1 Carbine / Gewehr 43, 600 pts) exists on our floor,
        save for the nearest unobstructed one rather than spending 200 pts on a
        slow bolt-action Kar98k.
        """
        base = catalog.normalize_weapon_base(sample.weapon)
        if base not in STARTER_PISTOLS:
            return None
        semi_candidates: list[tuple[bool, float, str, Interactable]] = []
        bolt_candidates: list[tuple[bool, float, str, Interactable]] = []
        for candidate in PREFERRED_STARTER_WALLS:
            obj = world.interactables.get("stock_wall", candidate)
            if obj is None or self._is_backed_off(f"stock_wall:{candidate}", now):
                continue
            dist = math.dist(eye[:2], obj.xy)
            # A new goal resets the Navigator, including its timeout. Keep a
            # trip through small height changes and near ties while travelling.
            continuing = candidate == previous and dist > WALL_INTERACT_RADIUS
            tolerance = SAME_FLOOR_Z_TOL + (STARTER_FLOOR_MARGIN if continuing else 0)
            if not _same_floor(obj.z, eye[2], tolerance):
                continue
            if continuing:
                dist -= WALL_INTERACT_RADIUS
            blocked = self._ray_clearly_blocked_by_barrier(world, eye, obj, now)
            profile = catalog.classify_weapon(candidate)
            if profile.family == "semi_rifle":
                semi_candidates.append((blocked, dist, candidate, obj))
            else:
                bolt_candidates.append((blocked, dist, candidate, obj))

        ranked = sorted(semi_candidates, key=lambda row: (row[0], row[1]))
        if not ranked:
            ranked = sorted(bolt_candidates, key=lambda row: (row[0], row[1]))
        for blocked, _dist, candidate, obj in ranked:
            if blocked:
                continue
            gun_cost = catalog.STOCK_WALL_COSTS.get(candidate, (600, 300))[0]
            if world.balance >= gun_cost:
                return PlannedGoal(
                    key=f"stock_wall:{candidate}",
                    kind="stock_wall",
                    item=candidate,
                    target=_make_target(f"wall_{candidate}", obj, WALL_INTERACT_RADIUS),
                    cost=gun_cost,
                    interact_action="stock_wall",
                    payload={"item": candidate, "owned": False, "cost": gun_cost},
                    reason="arm_starter_weapon",
                )
            # Wait for the nearest unobstructed semi-auto rifle instead of falling back to a bolt rifle.
            return None
        return None

    def _next_unowned_perk(
        self, world: WorldState, tokens: list[str], *, any_affordable: bool, reserve: int,
    ) -> catalog.StationItemSpec | None:
        for token in tokens:
            try:
                spec = catalog.perk_item_spec(token, price_pct=world.price_pct)
            except ValueError:
                continue
            if spec.category == "perk" and spec.item in world.perks:
                continue
            if spec.category == "perk_t2":
                if spec.item in world.perks_t2:
                    continue
                if spec.item not in world.perks:
                    spec = catalog.perk_item_spec(spec.item, price_pct=world.price_pct)
            if spec.category == "apex" and spec.item in world.apex_perks:
                continue
            if any_affordable and world.balance < spec.cost + reserve:
                continue
            return spec
        return None

    def _approach_first_perk(
        self,
        world: WorldState,
        sample: Any,
        eye: tuple[float, float, float],
        order: dict[str, Any],
        now: float,
    ) -> PlannedGoal | None:
        """Use a quiet stretch to shorten the next trip, without spending or opening a menu."""
        if (world.perks or sample.targets or world.reloading or sample.clip <= 0
                or sample.clip + sample.stock <= LOW_AMMO_TOTAL
                or "perk" in order or "first" in order or world.interactables.find("roguelite")):
            return None
        price = catalog.station_price(catalog.STANDARD_PERK_COSTS["quick_revive"], world.price_pct)
        if not 0 < price - world.balance <= PERK_APPROACH_SHORTFALL:
            return None
        key = "approach:perks:quick_revive"
        if self._is_backed_off(key, now):
            return None
        station = world.interactables.nearest("station", eye, item="perks", same_floor_tol=None)
        if (station is None or not _same_floor(_target_z(station), eye[2])
                or math.dist(eye[:2], station.xy) <= PERK_APPROACH_RADIUS
                or self._ray_clearly_blocked_by_barrier(world, eye, station, now)):
            return None
        return PlannedGoal(
            key=key, kind="approach", item="quick_revive", cost=0, interact_action=None,
            target=_make_target("station_perks", station, PERK_APPROACH_RADIUS),
            reason="approach_first_perk",
        )

    def _perk_goal(
        self,
        world: WorldState,
        sample: Any,
        eye: tuple[float, float, float],
        order: dict[str, Any],
        now: float,
        *,
        tokens_override: list[str] | None = None,
        any_affordable: bool = True,
    ) -> PlannedGoal | None:
        reserve = self._refill_reserve(world, sample) if (sample.clip + sample.stock <= LOW_AMMO_TOTAL) else 0
        # 1. Roguelite Perk Machines take precedence when spawned on the map.
        rl_machines = world.interactables.find("roguelite")
        if rl_machines:
            rl_sorted = sorted(
                rl_machines,
                key=lambda m: (not _same_floor(_target_z(m), eye[2]), math.dist(eye[:2], m.xy)),
            )
            rl_by_perk = {m.item: m for m in rl_sorted}
            if tokens_override is not None:
                tokens = list(tokens_override)
            elif "perk" in order:
                raw = order["perk"]
                tokens = [raw] if isinstance(raw, str) else list(raw)
            else:
                tokens = [m.item for m in rl_sorted]
            if not any(catalog.parse_perk_token(t)[1] in rl_by_perk for t in tokens):
                tokens = [m.item for m in rl_sorted]
            spec = self._next_unowned_perk(world, tokens, any_affordable=True, reserve=reserve)
            if spec is not None and spec.item in rl_by_perk:
                machine = rl_by_perk[spec.item]
                if world.balance >= spec.cost + reserve:
                    goal = PlannedGoal(
                        key=f"roguelite:{spec.item}",
                        kind="roguelite",
                        item=spec.item,
                        target=_make_target(f"rl_{spec.item}", machine, STATION_INTERACT_RADIUS),
                        cost=spec.cost,
                        interact_action="roguelite",
                        payload={"perk_id": spec.item, "cost": spec.cost, "reserve": reserve},
                        reason=f"buy_roguelite_{spec.item}",
                    )
                    return self._gate_or_return(world, eye, machine, goal, now, save_combined=True)
            return None

        # 2. Standard Perk Station.
        station = world.interactables.nearest("station", eye, item="perks", same_floor_tol=None)
        if station is None:
            return None
        if tokens_override is not None:
            tokens = list(tokens_override)
        elif "perk" in order:
            raw = order["perk"]
            tokens = [raw] if isinstance(raw, str) else list(raw)
            any_affordable = False
        else:
            first = order.get("first")
            if first in catalog.STANDARD_PERK_COSTS:
                tokens = [first, *(p for p in DEFAULT_PERK_PRIORITY if p != first)]
            else:
                tokens = list(DEFAULT_PERK_PRIORITY)
        spec = self._next_unowned_perk(world, tokens, any_affordable=any_affordable, reserve=reserve)
        if spec is None or world.balance < spec.cost + reserve:
            return None
        goal = PlannedGoal(
            key=f"station:perks:{spec.category}:{spec.item}",
            kind="station",
            item=spec.item,
            target=_make_target("station_perks", station, STATION_INTERACT_RADIUS),
            cost=spec.cost,
            interact_action="station",
            payload={"spec": spec, "reserve": reserve},
            reason=f"buy_perk_{spec.item}",
        )
        return self._gate_or_return(world, eye, station, goal, now, save_combined=True)

    def _station_goal(
        self,
        world: WorldState,
        eye: tuple[float, float, float],
        station_id: str,
        spec: catalog.StationItemSpec,
        now: float,
        *,
        reason: str,
    ) -> PlannedGoal | None:
        station = world.interactables.nearest("station", eye, item=station_id, same_floor_tol=None)
        if station is None:
            return None
        goal = PlannedGoal(
            key=f"station:{station_id}:{spec.item}",
            kind="station",
            item=spec.item,
            target=_make_target(f"station_{station_id}", station, STATION_INTERACT_RADIUS),
            cost=spec.cost,
            interact_action="station",
            payload={"spec": spec, "reserve": 0},
            reason=reason,
        )
        return self._gate_or_return(world, eye, station, goal, now, save_combined=True)

    def _box_goal(
        self,
        world: WorldState,
        eye: tuple[float, float, float],
        now: float,
        *,
        box_state: str,
        box_ready_at: float,
    ) -> PlannedGoal | None:
        box = world.interactables.nearest("box", eye, same_floor_tol=None)
        if box is None:
            return None
        discounted = world.active_class == "broker" or world.price_pct < 100
        cost = catalog.MYSTERY_BOX_DISCOUNT_COST if discounted else catalog.MYSTERY_BOX_COST
        if box_state == "spinning":
            if now < box_ready_at:
                return None
            eff_cost = 0
        else:
            eff_cost = cost
        goal = PlannedGoal(
            key="box:mystery_box",
            kind="box",
            item="mystery_box",
            target=_make_target("mystery_box", box, BOX_INTERACT_RADIUS),
            cost=eff_cost,
            interact_action="box",
            payload={"discounted": discounted, "cost": cost},
            reason="take_box" if box_state == "spinning" else "spin_box",
        )
        return self._gate_or_return(world, eye, box, goal, now, save_combined=True)

    def _custom_wallbuy_goal(
        self,
        world: WorldState,
        eye: tuple[float, float, float],
        item: str,
        now: float,
    ) -> PlannedGoal | None:
        obj = world.interactables.nearest("wallbuy", eye, item=item, same_floor_tol=None)
        if obj is None:
            return None
        cost = catalog.SPECIAL_WALL_COSTS.get(item, obj.cost or 3000)
        goal = PlannedGoal(
            key=f"wallbuy:{item}",
            kind="wallbuy",
            item=item,
            target=_make_target(f"wall_{item}", obj, WALL_INTERACT_RADIUS),
            cost=cost,
            interact_action="wallbuy",
            payload={"item": item, "cost": cost},
            reason=f"buy_wallbuy_{item}",
        )
        return self._gate_or_return(world, eye, obj, goal, now, save_combined=True)

    def plan(
        self,
        world: WorldState,
        sample: Any,
        order: dict[str, Any] | None,
        *,
        now: float,
        box_state: str = "idle",
        box_ready_at: float = 0.0,
        next_shop_at: float = 0.0,
        next_perk_at: float = 0.0,
        coverage_box_spins: int = 0,
    ) -> PlannedGoal | None:
        """Select the highest-priority feasible goal for the current world state."""
        previous_starter, self._starter_item = self._starter_item, None
        if not order or sample is None or sample.weapon == "none":
            return None
        goal_name = order["goal"]
        if goal_name == "hold":
            return None

        eye = (float(sample.eye[0]), float(sample.eye[1]), float(sample.eye[2]))
        base_weapon = catalog.normalize_weapon_base(sample.weapon)

        # 0. Urgent ammo refill on our currently held reachable wall weapon always wins.
        if now >= next_shop_at and sample.clip + sample.stock <= URGENT_AMMO_TOTAL:
            refill_obj = self._needs_ammo_refill(world, sample, eye)
            if refill_obj is not None:
                planned = self._stock_wall_goal(
                    world, eye, refill_obj.item, sample, now, save_combined=False, reason="urgent_refill",
                )
                if planned is not None:
                    return planned

        # 1. Resolve adaptive "explore" goal into the next concrete untested system.
        effective_goal = goal_name
        if goal_name == "explore":
            if base_weapon in STARTER_PISTOLS and world.balance >= 600:
                effective_goal = "carbine"
            elif box_state == "spinning":
                effective_goal = "box"
            elif len(world.perks) < 1 and world.balance >= catalog.station_price(1500, world.price_pct):
                effective_goal = "perks"
            elif coverage_box_spins == 0 and world.balance >= catalog.MYSTERY_BOX_COST:
                effective_goal = "box"
            elif world.melee_slot == "knife" and world.balance >= catalog.MELEE_WALL_COSTS["equip_bowie"]:
                effective_goal = "melee_wall"
            elif world.companions_hired == 0 and world.balance >= catalog.station_price(5000, world.price_pct):
                effective_goal = "squad"
            elif world.active_class is None and world.balance >= catalog.station_price(7000, world.price_pct):
                effective_goal = "class"
            elif not world.pap_weapons and world.balance >= catalog.station_price(5000, world.price_pct):
                effective_goal = "pap"
            else:
                effective_goal = "perks"

        # 2. Save for a semi-auto on a carbine order even when its wall is
        # temporarily backed off. Keep the bolt-action fallback on other maps.
        want_carbine = effective_goal == "carbine" and any(
            world.interactables.get("stock_wall", w) for w in CARBINE_WALLS
        )
        if now >= next_shop_at and base_weapon in STARTER_PISTOLS and effective_goal != "rifle":
            starter = self._starter_gun_goal(world, sample, eye, now, previous_starter)
            if starter is not None and (not want_carbine or starter.item in CARBINE_WALLS):
                self._starter_item = starter.item
                return starter

        # 3. A reload alone should not divert an affordable first perk trip.
        # Urgent refills already won above. At low ammo the perk budget keeps
        # enough for a refill, and a blocked shop still yields to the wall.
        refill = None
        if now >= next_shop_at and effective_goal in ("thompson", "carbine", "center", "perks"):
            refill_obj = self._needs_ammo_refill(world, sample, eye)
            if refill_obj is not None:
                refill = self._stock_wall_goal(
                    world, eye, refill_obj.item, sample, now, save_combined=False, reason="routine_refill",
                )
        first = order.get("first", "save_gun")
        perk_before_smg = (
            effective_goal == "thompson" and base_weapon != "thompson"
            and first in catalog.STANDARD_PERK_COSTS and first not in world.perks
        )
        armed_carbine = effective_goal == "carbine" and base_weapon in CARBINE_WALLS
        if effective_goal in ("center", "perks") or armed_carbine or perk_before_smg:
            perk = self._perk_goal(
                world, sample, eye, order, now, tokens_override=[first] if perk_before_smg else None,
            )
            # Don't leave an affordable purchase within Use range for an
            # optional ammo trip. During the drink cooldown, stay free to
            # fight until we can shop again. Low ammo keeps its priority.
            if (refill is not None and sample.clip + sample.stock > LOW_AMMO_TOTAL
                    and perk is not None and perk.kind != "barrier"
                    and math.dist(eye[:2], perk.target.xy) <= perk.target.radius):
                return perk if now >= next_perk_at else None
            if now < next_perk_at or (refill is not None and world.perks):
                return refill
            if perk is not None and perk.kind != "barrier":
                return perk
            if (perk is None and refill is None and goal_name in ("center", "carbine")
                    and base_weapon in CARBINE_WALLS):
                return self._approach_first_perk(world, sample, eye, order, now)
            return refill or perk
        if refill is not None:
            return refill

        # 4. Goal-specific purchases.
        if effective_goal in ("carbine", "rifle"):
            if now < next_shop_at:
                return None
            target_items = CARBINE_WALLS if want_carbine else ("kar98k",)
            for weapon_item in target_items:
                if base_weapon == weapon_item:
                    # Already own it; pivot to perks when affordable.
                    if now >= next_perk_at:
                        return self._perk_goal(world, sample, eye, order, now, any_affordable=True)
                    return None
                planned = self._stock_wall_goal(
                    world, eye, weapon_item, sample, now, save_combined=True, reason=f"buy_{weapon_item}",
                )
                if planned is not None:
                    return planned
            return None

        if effective_goal == "thompson":
            if base_weapon != "thompson":
                if now >= next_shop_at:
                    save_combined = first != "gun"
                    planned = self._stock_wall_goal(
                        world, eye, "thompson", sample, now, save_combined=save_combined, reason="buy_thompson",
                    )
                    if planned is not None:
                        return planned
                return None
            # Already armed with Thompson: buy affordable perks during healthy ammo lulls.
            if now >= next_perk_at and sample.stock > 80:
                return self._perk_goal(
                    world, sample, eye, order, now,
                    tokens_override=["juggernog", "quick_revive", "staminup", "double_tap", "speed_cola"],
                    any_affordable=True,
                )
            return None

        if "perk" in order:
            if now >= next_perk_at:
                return self._perk_goal(world, sample, eye, order, now)
            return None

        if effective_goal == "class" or "class_id" in order:
            cid = order.get("class_id", "broker")
            if world.active_class != cid:
                spec = catalog.class_item_spec(cid, price_pct=world.price_pct)
                return self._station_goal(world, eye, "class", spec, now, reason=f"buy_class_{cid}")
            return None

        if effective_goal == "pap" or "pap" in order:
            pid = order.get("pap") or ("double_pap" if catalog.is_pap_weapon(sample.weapon) else "single_pap")
            spec = catalog.pap_item_spec(pid, price_pct=world.price_pct)
            return self._station_goal(world, eye, "pap", spec, now, reason=f"buy_pap_{pid}")

        if effective_goal == "squad" or "squad_item" in order:
            sid = order.get("squad_item") or (
                "hire" if world.companions_hired == 0 else f"upgrade_{min(3, world.companion_upgrades + 1)}"
            )
            spec = catalog.squad_item_spec(sid, price_pct=world.price_pct, insurance_renew=world.insurance_used)
            return self._station_goal(world, eye, "arsenal", spec, now, reason=f"buy_squad_{sid}")

        if effective_goal == "box":
            return self._box_goal(world, eye, now, box_state=box_state, box_ready_at=box_ready_at)

        if effective_goal in ("melee_wall", "portal_wall", "shotgun", "bar", "frags") or "wall_item" in order:
            if now < next_shop_at:
                return None
            default_item = {
                "melee_wall": "equip_bowie" if world.melee_slot == "knife" else "war_club",
                "portal_wall": "portal_grenade",
                "shotgun": "doublebarrel",
                "bar": "bar",
                "frags": "stielhandgranate",
            }.get(effective_goal, "equip_bowie")
            item = order.get("wall_item", default_item)
            if item in catalog.SPECIAL_WALL_COSTS:
                return self._custom_wallbuy_goal(world, eye, item, now)
            return self._stock_wall_goal(world, eye, item, sample, now, save_combined=True, reason=f"buy_{item}")

        return None

    def feasible_summary(self, world: WorldState, sample: Any) -> dict[str, Any]:
        """Concise map-agnostic summary of discovered feasible options for the LLM strategist."""
        eye = (float(sample.eye[0]), float(sample.eye[1]), float(sample.eye[2])) if sample else (0.0, 0.0, 0.0)
        same_floor_walls = sorted({
            obj.item for obj in world.interactables.find("stock_wall")
            if sample is None or _same_floor(obj.z, eye[2])
        })
        all_walls = sorted({obj.item for obj in world.interactables.find("stock_wall")})
        stations = sorted({obj.item for obj in world.interactables.find("station")})
        wallbuys = sorted({obj.item for obj in world.interactables.find("wallbuy")})
        rl_perks = sorted({obj.item for obj in world.interactables.find("roguelite")})
        closed_barriers = len(world.interactables.find("barrier", only_closed=True))
        return {
            "map": world.map_name,
            "round": world.round_number,
            "balance": world.balance,
            "perks": sorted(world.perks),
            "melee_slot": world.melee_slot,
            "nearby_walls": same_floor_walls,
            "all_walls": all_walls,
            "stations": stations,
            "special_wallbuys": wallbuys,
            "roguelite_machines": rl_perks,
            "closed_barriers": closed_barriers,
        }
