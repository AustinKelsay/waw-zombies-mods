"""Generic offline-replayable Gauntlet AI reflex controller.

Architecture (5 generic primitives, zero map-specific hardcoding):
1. Observe: ``WorldState`` + ``SpatialMap`` (16-ray wall scans, walkable cells,
   stall memory) + ``InteractableRegistry`` (live ``probe interactables`` +
   event discovery with catalog fallback).
2. Plan: ``GoalPlanner`` (discover -> afford -> route -> interact -> verify -> recover).
3. Steer: ``OpenSpaceSteerer`` (potential-field trajectory scoring with exit
   openness, stall avoidance, heading continuity, and ADS plant hysteresis).
4. Combat: ``CombatProposer`` (weapon-family-aware, zero post-hoc policy mutation).
5. Arbitrate & Record: ``ActionArbiter`` (single camera owner, settle tracking,
   reload-safe sprint invariants) + full ``trace.jsonl`` logging for offline replay.
"""
from __future__ import annotations

from collections import Counter
import json
import math
from types import SimpleNamespace
import time

from waw_harness import bridge, playerbot_combat as combat, playerbot_navigate as nav
from waw_harness import finite_arbiter as arbiter
from waw_harness import finite_behaviors as behaviors
from waw_harness import finite_catalog as catalog
from waw_harness import finite_planner as planner
from waw_harness import finite_replay as replay
from waw_harness import finite_steering as steering
from waw_harness import finite_world as world_mod

STRATEGY = """Play solo WaW Zombies on any map. Choose a high-level goal and combat style from
this screenshot and your current loadout/options. Local controls handle aim, open-space
movement, reloads, and verified shopping.
Goals:
- thompson: buy an affordable starter rifle if needed, save for barrier + Thompson, buy perks in lulls.
- center: stay in the current area, keep ammo topped up, and buy affordable perks.
- carbine / rifle / shotgun / bar: acquire and maintain that wall weapon.
- perks / box / melee_wall / portal_wall / squad / class / pap / explore: target those mod systems.
- hold: fight and kite without shopping.
Styles: aggressive (engage at full range) or careful (shorter range).
Optional first (for goal thompson): save_gun (save barrier + gun cost first), gun, quick_revive, or juggernog.
Reply ONLY with compact JSON: {"goal": "...", "style": "...", ...}. Previous order: """

STRATEGY_ALL = """Play solo WaW Zombies and test the mod's weapons, perks, stations and play styles.
Local controls handle aim, open-space movement, combat and verified shopping.
Pick goal: explore (adaptive sweep across guns, perks, Mystery Box, wall buys, Squad Station, Class Altar, PaP),
box, perks, class, pap, squad, melee_wall, portal_wall, thompson, carbine, shotgun, bar, frags, center, or hold.
Pick style: careful, aggressive, melee, crouch, mobile, or grenadier.
Optional fields: perk (e.g. speed_cola, staminup, brawler, t2:juggernog, grenadier), class_id (medic/titan/assassin/broker),
pap (single_pap/double_pap/pap_cluster), squad_item (hire/upgrade_1/upgrade_2/upgrade_3/supply_drop/adrenaline/apex_insurance),
wall_item (equip_bowie/war_club/blade_boomerang/portal_grenade/doublebarrel/bar),
tactics (subset of: sprint, slide, crouch, jump, grenade, tactical, switch_weapon, war_club_smash, companion_order, unstuck).
Reply ONLY with compact JSON. Previous order: """

AXES = arbiter.DEFAULT_AXES
THOMPSON = "thompson"
ALLOWED_ORDER_KEYS = frozenset({
    "goal", "style", "first", "perk", "class_id", "pap", "squad_item", "wall_item", "tactics",
})

WALL_SCAN_INTERVAL_S = 1.2
WALL_SCAN_SAFE_THREAT_U = 140.0
NAV_THREAT_UNITS = arbiter.NAV_THREAT_UNITS
NAV_Z_TOL = 88.0
HIGH_GROUND_HOLD_S = 3.0
# Measured from Gewehr turns on the private profile. After the zoom
# transition, both axes move about 0.04 degrees per count instead of 0.11.
GEWEHR_ADS_SCALE = 0.04 / abs(nav.YAW_DEG_PER_COUNT)


def parse_order(raw: str) -> dict:
    data = json.loads(raw.removeprefix("```json").removeprefix("```").removesuffix("```"))
    if (not isinstance(data, dict) or not {"goal", "style"}.issubset(data)
            or not set(data).issubset(ALLOWED_ORDER_KEYS)
            or any(not isinstance(v, str) for k, v in data.items() if k not in ("perk", "tactics"))
            or data["goal"] not in catalog.GOALS
            or data["style"] not in catalog.STYLES):
        raise ValueError("invalid strategic order")
    if "first" in data:
        if data["first"] not in ("juggernog", "quick_revive", "gun", "save_gun"):
            raise ValueError("invalid strategic order")
        if data["first"] in ("gun", "save_gun") and data["goal"] != THOMPSON:
            raise ValueError("invalid strategic order")
    if "perk" in data:
        raw_perks = [data["perk"]] if isinstance(data["perk"], str) else data["perk"]
        if not isinstance(raw_perks, list) or not raw_perks or not all(isinstance(p, str) for p in raw_perks):
            raise ValueError("invalid strategic order")
        for token in raw_perks:
            catalog.parse_perk_token(token)
    if "class_id" in data and data["class_id"] not in catalog.CLASS_COSTS:
        raise ValueError("invalid strategic order")
    if "pap" in data and data["pap"] not in catalog.PAP_COSTS:
        raise ValueError("invalid strategic order")
    if "squad_item" in data and data["squad_item"] not in catalog.SQUAD_ITEMS:
        raise ValueError("invalid strategic order")
    if "wall_item" in data and (
        data["wall_item"] not in catalog.SPECIAL_WALL_COSTS
        and data["wall_item"] not in catalog.STOCK_WALL_COSTS
    ):
        raise ValueError("invalid strategic order")
    if "tactics" in data:
        tactics = data["tactics"]
        if not isinstance(tactics, list) or not all(isinstance(t, str) and t in catalog.TACTICS for t in tactics):
            raise ValueError("invalid strategic order")
    return data


def evidence(tail) -> dict:
    scores = tail.events_since(0, "BZT", "COMBAT_SCORE")
    return dict(
        kills=sum(e.matches(event="death") for e in scores),
        damage_awards=sum(e.fields.get("event") in ("damage", "damage_ads") for e in scores),
        shots=len(tail.events_since(0, "BZT", "COMBAT_SHOT")),
        rounds=[e.fields["round"] for e in tail.events_since(0, "BZ_EVENT", "ROUND_START")],
    )


class Reflex:
    """Single-arbiter, spatially-sensed generic Zombies playtester controller."""

    def __init__(self, player) -> None:
        self.p = player
        self.x = player.x
        self.tail = player.engine.tail
        self.ctx = SimpleNamespace(
            session=player.engine,
            input=self.x,
            window=player.win,
            tail=self.tail,
            bridge=bridge.Bridge(player.engine.appdata, self.tail, self.x.press),
        )
        self.counts: Counter = Counter()
        self.misses = 0
        self.purchases: list[dict] = []
        self.last_weapon: str | None = None
        self.order: dict | None = None
        self.loadout: dict | None = None
        self.coverage = behaviors.CoverageTracker()
        self.station_shopper = behaviors.StationShopper(self.p, self.tail, self.x, self.log, self.coverage)
        self.wall_box_shopper = behaviors.WallAndBoxShopper(
            self.p, self.ctx, self.tail, self.x, self.log, self.coverage,
        )
        self.weapons = behaviors.WeaponBehavior(self.coverage)
        self.tactics_ctrl = behaviors.TacticalActions(self.p, self.tail, self.x, self.log, self.coverage)
        self.steerer = steering.OpenSpaceSteerer()
        self.goal_planner = planner.GoalPlanner()
        self.combat_proposer = arbiter.CombatProposer(axes=AXES, weapon_behavior=self.weapons)
        self.arbiter = arbiter.ActionArbiter(axes=AXES)
        self.world = world_mod.WorldState()
        self.reset()

    def acted(self) -> bool:
        return any(self.counts[k] for k in ("fire", "ads_fire", "knife", "reload", "walk", "dodge", "look", "use"))

    def reset(self) -> None:
        map_name = self.tail.current_map or ""
        self.order = None
        self.loadout = None
        self.last_weapon = None
        self.misses = 0
        self.world = world_mod.WorldState(map_name=map_name)
        if map_name:
            self.coverage.maps_visited.add(map_name)
            self.world.interactables.seed_fallback_from_catalog(map_name)
        stage_cursor = getattr(self.p, "stage_cursor", 0)
        map_cursor = self.tail.map_cursor() if hasattr(self.tail, "map_cursor") else 0
        self.world.sync_from_events(
            self.tail.events,
            0,
            stage_cursor=stage_cursor,
            map_cursor=map_cursor,
        )
        self.steerer.reset()
        self.goal_planner.reset()
        self.combat_proposer.reset()
        self.arbiter.reset()
        self.active_goal: planner.PlannedGoal | None = None
        self.route: nav.Navigator | None = None
        self._route_interrupted_at: float | None = None
        self._last_nav_eye: tuple[float, float] | None = None
        self._held_keys: str = ""
        self._move_anchor: tuple[str, int, tuple[float, float, float]] | None = None
        self._blocked_key: str | None = None
        self._pending_drink = None
        self._interactables_probed = False
        self._next_wall_scan_at = 0.0
        self._sense_ms = 0
        self._next_shop_at = 0.0
        self._next_perk_at = 0.0
        self._next_rifle_ms = 0
        self._next_view_at = 0.0
        self._sight_frame = False
        self.round: int | None = self.world.round_number
        self.wall_box_shopper.box_state = "idle"
        self.tactics_ctrl.crouched = False
        self.tactics_ctrl.sprinting = False
        self.tactics_ctrl.reset_recovery()

    def log(self, kind: str, **fields) -> None:
        row = dict(at=self.p.elapsed(), kind=kind, **fields)
        with (self.p.out / "reflex.jsonl").open("a") as f:
            print(json.dumps(row), file=f)
        if kind in ("round", "shop", "route", "weapon", "order", "perk", "station", "wallbuy", "barrier", "box"):
            print(row, flush=True)

    def _record_trace(self, record: arbiter.TickRecord) -> None:
        replay.record_tick(self.p.out / "trace.jsonl", record.to_dict())

    def set_order(self, order: dict) -> None:
        self.coverage.goals_used.add(order["goal"])
        self.coverage.styles_used.add(order["style"])
        prev_goal = self.order["goal"] if self.order else None
        self.order = order
        if prev_goal != order["goal"]:
            self.active_goal = None
            self.route = None
            self._route_interrupted_at = None
        self.log("order", **order)

    def feasible_summary(self) -> dict:
        return self.goal_planner.feasible_summary(self.world, self.world.sample)

    def allowed(self) -> bool:
        self.p.check()
        return True

    # ------------------------------------------------------------------
    # Read-only runtime sensing (interactables & 16-ray wall scans)
    # ------------------------------------------------------------------

    def _note_probe_time(self, reply) -> None:
        # Sampling and both map probes happen before we press a new key.
        # Only the time after the last acknowledgement can count as walking.
        stamp = reply.ack.fields.get("t")
        if isinstance(stamp, str) and stamp.isdecimal():
            self._sense_ms = int(stamp)

    def _probe_interactables_once(self) -> None:
        if self._interactables_probed:
            return
        self._interactables_probed = True
        try:
            reply = self.ctx.bridge.send(
                "probe interactables",
                owner="observer",
                timeout_s=0.6,
                max_presses=1,
                press_key=lambda key: self.x.press(key, 0.04),
            )
            self._note_probe_time(reply)
            if reply.ok and reply.probes:
                self.world.interactables.ingest_probe_records(reply.probe_records(), map_name=self.world.map_name)
                self.log(
                    "sense",
                    probe="interactables",
                    count=len(self.world.interactables.all_items()),
                    map=self.world.map_name,
                )
        except Exception:
            # Catalog fallback is already seeded; degrade cleanly if offline/busy.
            pass

    def _maybe_scan_walls(self, sample: combat.CombatSample, distance: float, now: float) -> dict | None:
        if now < self._next_wall_scan_at:
            return
        if not self.world.spatial.needs_wall_scan(sample.eye):
            return
        # A long empty reload can carry us beyond the last wall scan.
        # Refresh while we cannot shoot, keeping the close-threat cutoff.
        if self.world.reloading and not (sample.clip == 0 and sample.stock > 0):
            return
        if sample.targets and distance < WALL_SCAN_SAFE_THREAT_U:
            return
        self._next_wall_scan_at = now + WALL_SCAN_INTERVAL_S
        try:
            reply = self.ctx.bridge.send(
                "probe walls",
                owner="observer",
                timeout_s=0.3,
                max_presses=1,
                press_key=lambda key: self.x.press(key, 0.04),
            )
            self._note_probe_time(reply)
            if reply.ok and reply.probes:
                fields = reply.probe_fields()
                if self.world.spatial.ingest_wall_probe(fields, engine_ms=sample.engine_ms):
                    self.counts["wall_scan"] += 1
                    return {k: fields[k] for k in ("x", "y", "z", "floor", "walls", "drops") if k in fields}
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Movement & Stance Helpers (only called from the single dispatch site)
    # ------------------------------------------------------------------

    def _apply_movement(self, proposal: arbiter.MovementProposal, sample: combat.CombatSample | None) -> None:
        desired = proposal.keys
        if desired != self._held_keys:
            for ch in self._held_keys:
                if ch not in desired:
                    self.x.key_up(ch)
            if desired:
                self.p.check()
                for ch in desired:
                    if ch not in self._held_keys:
                        self.x.key_down(ch)
                tag = "walk" if proposal.source == "navigation" else "dodge"
                self.counts[tag] += 1
            self._held_keys = desired

        if proposal.sprint != self.tactics_ctrl.sprinting:
            self.tactics_ctrl.set_sprint(proposal.sprint)
        if proposal.crouch != self.tactics_ctrl.crouched:
            self.tactics_ctrl.set_crouch(proposal.crouch)
        if proposal.jump:
            self.tactics_ctrl.try_jump(sample, time.monotonic())

        if desired and sample is not None and desired in steering.HEADINGS:
            if self._move_anchor is None or self._move_anchor[0] != desired:
                self._move_anchor = (desired, max(sample.engine_ms, self._sense_ms), tuple(float(v) for v in sample.eye))
        else:
            self._move_anchor = None

    def _release_movement(self) -> None:
        if self._held_keys:
            for ch in self._held_keys:
                self.x.key_up(ch)
            self._held_keys = ""
        self._move_anchor = None
        if self.tactics_ctrl.sprinting:
            self.tactics_ctrl.set_sprint(False)
        if self.tactics_ctrl.crouched:
            self.tactics_ctrl.set_crouch(False)

    def _movement_heading(self, sample: combat.CombatSample) -> float | None:
        # WASD follows the camera even when the same key stays down through a turn.
        if self._move_anchor is None:
            return None
        return math.radians(sample.yaw + steering.HEADINGS[self._move_anchor[0]])

    def _update_stall_detector(self, sample: combat.CombatSample) -> None:
        self._blocked_key = None
        heading = self._movement_heading(sample)
        if heading is None:
            return
        prev_keys, started_ms, start_eye = self._move_anchor
        elapsed = sample.engine_ms - started_ms
        moved = math.dist(sample.eye, start_eye)
        # Time a stall from the last meaningful progress, even on a long
        # continuous key hold that started well before we reached a wall.
        if moved >= 7.0:
            self._move_anchor = (prev_keys, sample.engine_ms, sample.eye)
        elif elapsed >= 170:
            self.world.spatial.record_stall(sample.eye, heading, sample.engine_ms)
            self._blocked_key = prev_keys
            self._move_anchor = (prev_keys, sample.engine_ms, sample.eye)
            self.counts["stall"] += 1

    # ------------------------------------------------------------------
    # ADS Rifle Bounded Burst & Weapon Dispatch
    # ------------------------------------------------------------------

    def aim_rifle(self, original: combat.CombatSample, entity: int | None) -> bool:
        """Hold ADS for a bounded accurate burst, rechecking fresh samples every shot."""
        base = catalog.normalize_weapon_base(original.weapon)
        semi = catalog.classify_weapon(original.weapon).family == "semi_rifle"
        deadline = time.monotonic() + (2.1 if semi else 1.6)
        shots = 0
        last_shot = 0
        last_look = 0
        with self.x.hold_button(3):
            while time.monotonic() < deadline:
                self.p.check()
                fresh = combat.sample_game(self.ctx)
                self.p.check()
                if (not fresh or fresh.weapon != original.weapon or fresh.clip <= 0
                        or fresh.epoch != original.epoch or fresh.generation != original.generation
                        or time.monotonic() >= deadline):
                    return shots > 0
                if any(math.dist(t.position, fresh.eye) < (155 if semi else 95) for t in fresh.targets):
                    return shots > 0
                if fresh.weapon_busy:
                    if semi:
                        continue
                    return shots > 0
                target = next((t for t in fresh.targets if t.entity == entity), None)
                if target is None:
                    return shots > 0
                x, y, z = target.position
                aim = (x, y, z + (10 if semi else 8))
                errors = combat.pose_error(aim, fresh.eye, fresh.yaw, fresh.pitch)
                if errors is None:
                    return shots > 0
                miss = math.dist(aim, fresh.eye) * math.radians(math.hypot(*errors))
                if miss > 4.5:
                    if fresh.engine_ms - last_look >= 110:
                        sighted = base == "gewehr43" and fresh.engine_ms - original.engine_ms >= 350
                        scale = GEWEHR_ADS_SCALE if sighted else 1.0
                        limit = round(60 / scale)  # Keep the same angular bound.
                        dx = max(-limit, min(limit, round(errors[0] / (self.arbiter.yaw_rate * scale))))
                        dy = max(-limit, min(limit, round(errors[1] / (self.arbiter.pitch_rate * scale))))
                        self.x.move_relative(dx, dy)
                        self.arbiter.commit_look(fresh, time.monotonic(), dx, dy, sensitivity_scale=scale)
                        last_look = fresh.engine_ms
                    continue
                if fresh.engine_ms - original.engine_ms >= 420 and fresh.engine_ms - last_shot >= 175:
                    fired = combat.dispatch_combat(self.x, combat.CombatDecision("fire"), allowed=self.allowed)
                    if fired:
                        shots += 1
                        last_shot = fresh.engine_ms
                        self._next_rifle_ms = fresh.engine_ms + (155 if semi else 1100)
                        self.counts["aimed"] += 1
                        self.coverage.note_weapon_fired(fresh.weapon)
                        if not self._sight_frame:
                            self.p.snap("sights")
                            self._sight_frame = True
                    if not semi or shots >= 4 or not fired or base == "kar98k":
                        return shots > 0
        return shots > 0

    def _dispatch_weapon(self, proposal: arbiter.WeaponProposal, sample: combat.CombatSample,
                         distance: float, now: float, all_perks: set[str]) -> bool:
        action = proposal.action
        if action == "wait":
            return False
        if action == "switch_weapon":
            self.weapons.switch_weapon(self.x, self.p.check, proposal.reason or "swap", now)
            self.log("tactic", action="switch_weapon", reason=proposal.reason, weapon=sample.weapon)
            return True
        if action == "war_club_smash":
            return self.tactics_ctrl.try_war_club_smash(sample, self.world.melee_slot, all_perks, now)
        if action == "frag":
            return self.tactics_ctrl.try_frag(sample, all_perks, now, allow_look=False)
        if action == "tactical":
            return self.tactics_ctrl.try_tactical(sample, now, force_if_any=self.world.has_portal_grenade)
        if action == "ads_fire":
            if sample.engine_ms < self._next_rifle_ms:
                return False
            return self.aim_rifle(sample, proposal.entity)
        if action == "fire":
            decision = combat.CombatDecision("fire", entity=proposal.entity)
            fired, next_ms = self.weapons.dispatch_fire(
                self.x,
                decision,
                sample,
                distance,
                evading=bool(self._held_keys),
                next_fire_ms=self._next_rifle_ms,
                perks=all_perks,
                aim_rifle_fn=self.aim_rifle,
                allowed_fn=self.allowed,
                check_fn=self.p.check,
                sleep_fn=time.sleep,
            )
            if fired:
                profile = catalog.classify_weapon(sample.weapon)
                if profile.family == "semi_rifle" and distance <= 165.0:
                    next_ms = min(next_ms, sample.engine_ms + 100)
                self._next_rifle_ms = max(self._next_rifle_ms, next_ms)
            return fired
        if action == "knife":
            self.coverage.melee_weapons_used.add(self.world.melee_slot)
            return combat.dispatch_combat(self.x, combat.CombatDecision("knife", entity=proposal.entity), allowed=self.allowed)
        if action == "reload":
            return combat.dispatch_combat(self.x, combat.CombatDecision("reload"), allowed=self.allowed)
        return False

    # ------------------------------------------------------------------
    # Verified Interaction Execution
    # ------------------------------------------------------------------

    def _credit_purchase(self, spec: catalog.StationItemSpec | None, receipt: dict) -> None:
        if spec is None:
            self.coverage.roguelite_perks_bought.add(receipt["perk"])
        else:
            self.coverage.note_station_purchase(spec)
            self.purchases.append(dict(receipt, round=self.round))

    def _sync_events(self) -> None:
        # Apply each debit, hire and upgrade once, including events received inside a click.
        start = self.world.score_index
        self.world.sync_from_events(self.tail.events, start)
        if self._pending_drink is None:
            return
        spec, receipt = self._pending_drink
        item = receipt.get("item") if spec else receipt["perk"]
        for event in self.tail.events[start:]:
            if not event.matches("GAUNTLET_EVENT", "PERK_DRINK", perk=item, category=receipt["category"]):
                continue
            result = event.fields.get("result")
            if result in ("applied", "stage_clear"):
                self._credit_purchase(spec, receipt)
            self.log("drink", item=item, result=result, balance=self.world.balance)
            self._pending_drink = None
            break

    def _accept_receipt(self, spec: catalog.StationItemSpec | None, receipt: dict) -> None:
        # Keep moving during the bottle animation. A down can still refund it.
        if self.world.has_perk_bottles() and receipt.get("category") in ("perk", "perk_t2", "apex"):
            self._pending_drink = (spec, receipt)
        else:
            self._credit_purchase(spec, receipt)
        self._sync_events()

    def _dispatch_interact(self, proposal: arbiter.InteractProposal, sample: combat.CombatSample, now: float) -> bool:
        action = proposal.action
        payload = proposal.payload
        self.counts["use"] += 1
        if action == "station":
            spec = payload["spec"]
            receipt = self.station_shopper.buy(sample, spec, reserve=int(payload.get("reserve", 0)))
            if receipt:
                self._accept_receipt(spec, receipt)
            self._next_perk_at = time.monotonic() + 8.0
            self.active_goal = None
            self.route = None
            return bool(receipt)
        if action == "wallbuy":
            item = payload["item"]
            receipt = self.wall_box_shopper.buy_mod_wallbuy(sample, item, self.world.balance, cost=payload.get("cost"))
            if receipt:
                self.world.balance = int(receipt["score"])
                if item == "equip_bowie":
                    self.world.melee_slot = "bowie"
                elif item == "war_club":
                    self.world.melee_slot = "war_club"
                elif item == "blade_boomerang":
                    self.world.melee_slot = "boomerang"
                elif item == "portal_grenade":
                    self.world.has_portal_grenade = True
                elif item == "pap_cluster":
                    self.world.has_pap_cluster = True
            self._next_shop_at = time.monotonic() + 5.0
            self.active_goal = None
            self.route = None
            return bool(receipt)
        if action == "stock_wall":
            item = payload["item"]
            owned = bool(payload.get("owned", False))
            paid = self.wall_box_shopper.buy_stock_wall(sample, item, self.world.balance, owned)
            if paid:
                self.world.balance = max(0, self.world.balance - paid)
            else:
                if self.active_goal:
                    self.goal_planner.note_unreachable(self.active_goal.key, now, reason="unconfirmed")
            self._next_shop_at = time.monotonic() + 4.0
            self.active_goal = None
            self.route = None
            return bool(paid)
        if action == "box":
            discounted = bool(payload.get("discounted", False))
            status = self.wall_box_shopper.interact_mystery_box(sample, self.world.balance, discounted=discounted, now=now)
            if status == "spun":
                cost = catalog.MYSTERY_BOX_DISCOUNT_COST if discounted else catalog.MYSTERY_BOX_COST
                self.world.balance = max(0, self.world.balance - cost)
            self.active_goal = None
            self.route = None
            return status in ("spun", "taken")
        if action == "barrier":
            bkind = payload["kind"]
            bkey = payload["key"]
            cost = int(payload["cost"])
            opened = self.wall_box_shopper.open_barrier(sample, self.world.map_name, bkind, bkey, cost, self.world.balance)
            if opened:
                self.world.interactables.mark_barrier_open(bkind, bkey)
                self.world.spatial.invalidate_near(sample.eye[0], sample.eye[1], sample.eye[2], radius=260.0)
                self.goal_planner.note_barrier_opened()
                self.world.balance = max(0, self.world.balance - cost)
            elif self.active_goal:
                self.goal_planner.note_unreachable(self.active_goal.key, now, reason="barrier_failed")
            self.active_goal = None
            self.route = None
            return opened
        if action == "roguelite":
            perk_id = payload["perk_id"]
            cost = int(payload["cost"])
            receipt = self.wall_box_shopper.buy_roguelite_machine(sample, perk_id, self.world.balance, cost)
            if receipt:
                self._accept_receipt(None, receipt)
            self._next_perk_at = time.monotonic() + 8.0
            self.active_goal = None
            self.route = None
            return bool(receipt)
        if action == "companion_order":
            return self.tactics_ctrl.try_companion_order(sample, self.world.companions_hired, now)
        if action == "unstuck":
            return self.tactics_ctrl.try_unstuck(sample, self.ctx)
        return False

    # ------------------------------------------------------------------
    # Navigation Proposal Generation (no direct XInput calls!)
    # ------------------------------------------------------------------

    def _propose_navigation(
        self,
        sample: combat.CombatSample,
        distance: float,
        now: float,
        style: str,
        tactics: set[str],
    ) -> tuple[arbiter.MovementProposal | None, arbiter.AimProposal | None, arbiter.InteractProposal | None]:
        previous_xy, self._last_nav_eye = self._last_nav_eye, sample.eye[:2]
        planned = self.goal_planner.plan(
            self.world,
            sample,
            self.order,
            now=now,
            box_state=self.wall_box_shopper.box_state,
            box_ready_at=self.wall_box_shopper.box_ready_at,
            next_shop_at=self._next_shop_at,
            next_perk_at=self._next_perk_at,
            coverage_box_spins=self.coverage.box_spins,
        )
        if planned is None:
            self.active_goal = None
            self.route = None
            self._route_interrupted_at = None
            return (None, None, None)

        if self.active_goal is None or self.active_goal.key != planned.key:
            self.active_goal = planned
            self.route = nav.Navigator(planned.target, started=now, z_tol=NAV_Z_TOL, max_s=28.0)
            self._route_interrupted_at = None

        if distance <= NAV_THREAT_UNITS:
            if self._route_interrupted_at is None:
                self._route_interrupted_at = now
            # A lateral dodge away from enemies a floor below can strand
            # us against a railing. Give the loaded starter a brief firing
            # stop before descending. Combat still owns the camera.
            if (planned.reason == "arm_starter_weapon" and planned.target.z is not None
                    and sample.eye[2] - planned.target.z >= planner.STANDING_EYE_HEIGHT
                    and now - self._route_interrupted_at < HIGH_GROUND_HOLD_S
                    and distance >= steering.AHEAD_DIST and sample.clip > 0 and not self.world.reloading
                    and sample.targets and all(sample.eye[2] - t.position[2] >= NAV_Z_TOL for t in sample.targets)):
                return (
                    arbiter.MovementProposal(keys="", source="navigation", priority=50, reason="hold_high_ground"),
                    None,
                    None,
                )
            return (None, None, None)

        if self._route_interrupted_at is not None and self.route is not None:
            # Pause during combat without granting extra travel time on each interruption.
            remaining = max(0.0, self.route.max_s - (self._route_interrupted_at - self.route.started))
            self.route = nav.Navigator(self.active_goal.target, started=now, z_tol=NAV_Z_TOL, max_s=remaining)
            self._route_interrupted_at = None

        if self.route is None:
            return (None, None, None)

        # Wait for any in-flight camera turn to settle before advancing Navigator,
        # otherwise Navigator counts unchanged yaw ticks as false turn_stalled aborts.
        # Let Navigator report the timeout even while steering around an obstacle.
        expired = self.route.expired(now)
        if not expired and self.arbiter.look_in_flight(sample, now):
            return (
                arbiter.MovementProposal(keys="", source="navigation", priority=30, reason="nav_settle"),
                None,
                None,
            )

        # The shortest line to a wall weapon below can run along the
        # upper railing. Use a measured lower landing while the way is safe.
        descend = planned.reason == "arm_starter_weapon" or (
            planned.reason in ("routine_refill", "urgent_refill")
            and sample.clip + sample.stock <= planner.LOW_AMMO_TOTAL
        )
        if (not expired and descend and planned.target.z is not None
                and sample.eye[2] - planned.target.z >= planner.STANDING_EYE_HEIGHT):
            bearing = self.world.spatial.descent_heading(
                sample.eye, (*planned.target.xy, planned.target.z), sample.targets, sample.engine_ms,
            )
            if bearing is not None:
                keys = min(steering.HEADINGS, key=lambda k: abs(
                    combat.CombatPolicy.wrap(bearing - sample.yaw - steering.HEADINGS[k])))
                if keys != self._blocked_key:
                    return arbiter.MovementProposal(
                        keys=keys, source="navigation", priority=38, reason="nav_descent",
                    ), None, None

        # If an obstacle sits directly between us and a distant goal (sensed by 16-ray
        # wall scan or a recent Navigator side-step), let OpenSpaceSteerer flow around
        # the obstacle toward goal_xy instead of walking straight into the divider.
        dist_xy = math.hypot(self.active_goal.target.x - sample.eye[0], self.active_goal.target.y - sample.eye[1])
        # Navigator latches arrival. Release movement and let the player
        # coast to a stop before locking the bearing for a close wall buy.
        if not expired and planned.interact_action == "stock_wall" and dist_xy <= planned.target.radius:
            if self._held_keys or (previous_xy is not None and math.dist(previous_xy, sample.eye[:2]) > 1):
                return (
                    arbiter.MovementProposal(keys="", source="navigation", priority=35, reason="nav_brake"),
                    None,
                    None,
                )
        if not expired and dist_xy > max(55.0, self.active_goal.target.radius * 1.6):
            goal_bearing = math.atan2(self.active_goal.target.y - sample.eye[1], self.active_goal.target.x - sample.eye[0])
            ahead_wall = self.world.spatial.ray_clearance(sample.eye, goal_bearing)
            obstacle_ahead = (ahead_wall is not None and ahead_wall < min(95.0, dist_xy - 15.0))
            # A single sidestep clears _blocked_key long before we clear the wall.
            stalled_ahead = self.world.spatial.stall_penalty(sample.eye, goal_bearing, sample.engine_ms) > 0
            if obstacle_ahead or stalled_ahead or self.route.side_steps > 0 or self._blocked_key is not None:
                steer_nav = self.steerer.choose(
                    sample,
                    self.world.spatial,
                    goal_xy=self.active_goal.target.xy,
                    current_heading=self._movement_heading(sample),
                    blocked_key=self._blocked_key,
                    reloading=self.world.reloading,
                    prefer_ads_plant=False,
                    engine_ms=sample.engine_ms,
                )
                if steer_nav.keys:
                    # Keep Navigator's stall & turn history fresh while bypassing the obstacle.
                    self.route._anchor = None
                    self.route._prev_err = None
                    self.route._turn_stalls = 0
                    return (
                        arbiter.MovementProposal(
                            keys=steer_nav.keys,
                            sprint=False,
                            source="navigation",
                            priority=38,
                            reason="nav_obstacle_bypass",
                        ),
                        None,
                        None,
                    )

        cmd = self.route.tick(now, sample.eye, sample.yaw)
        if cmd.kind == "done":
            if cmd.reason:
                self.log("route", name=self.active_goal.target.name, result=cmd.reason, eye=sample.eye)
                self.goal_planner.note_unreachable(self.active_goal.key, now, reason=cmd.reason)
                self.active_goal = None
                self.route = None
                return (None, None, None)
            self.log("route", name=self.active_goal.target.name, result="arrived", eye=sample.eye)
            if self.active_goal.interact_action is None:
                self.active_goal = None
                self.route = None
                return (None, None, None)
            # Level pitch slightly before interacting if looking steeply up/down.
            if abs(sample.pitch) > 12.0:
                dy = max(-180, min(180, round(-sample.pitch / 0.11)))
                return (
                    arbiter.MovementProposal(keys="", source="navigation", priority=40, reason="level_before_use"),
                    arbiter.AimProposal(look=(0, dy), source="navigation", priority=40, reason="level_pitch"),
                    None,
                )
            return (
                arbiter.MovementProposal(keys="", source="navigation", priority=50, reason="interact_stop"),
                None,
                arbiter.InteractProposal(
                    action=self.active_goal.interact_action,
                    target_name=self.active_goal.target.name,
                    payload=dict(self.active_goal.payload),
                    source="planner",
                    priority=60,
                    reason=self.active_goal.reason,
                ),
            )

        if cmd.kind == "turn":
            dx = max(-256, min(256, cmd.counts))
            dy = max(-120, min(120, round(-sample.pitch / 0.11))) if abs(sample.pitch) > 8.0 else 0
            return (
                arbiter.MovementProposal(keys="", source="navigation", priority=30, reason="nav_turn"),
                arbiter.AimProposal(look=(dx, dy), source="navigation", priority=30, reason="nav_turn"),
                None,
            )

        if cmd.kind == "walk" and cmd.key:
            want_sprint = (
                cmd.key == "w"
                and (style == "mobile" or "sprint" in tactics)
                and distance > 290.0
                and not self.world.reloading
            )
            return (
                arbiter.MovementProposal(
                    keys=cmd.key,
                    sprint=want_sprint,
                    source="navigation",
                    priority=35,
                    reason=f"nav_{self.active_goal.item}",
                ),
                None,
                None,
            )
        return (None, None, None)

    # ------------------------------------------------------------------
    # Main Single-Arbiter Tick
    # ------------------------------------------------------------------

    def tick(self) -> None:
        self.p.check()
        sample = combat.sample_game(self.ctx)
        self.p.check()
        if sample is None:
            self._release_movement()
            self.misses += 1
            self.counts["miss"] += 1
            if self.misses >= 20:
                raise RuntimeError("no fresh solo combat sample")
            return

        self.misses = 0
        self.counts["sample"] += 1
        now = time.monotonic()

        # 1. Sync WorldState (events, round, weapon, spatial breadcrumbs, stalls).
        self.loadout = dict(weapon=sample.weapon, loaded=sample.clip, reserve=sample.stock)
        self._sync_events()
        reloading = self.combat_proposer.is_reloading(sample)
        self.world.update_sample(sample, reloading=reloading)
        self._update_stall_detector(sample)

        if self.world.round_number != self.round:
            self.round = self.world.round_number
            self.log("round", **evidence(self.tail), eye=sample.eye, map=self.world.map_name)

        if self.last_weapon != sample.weapon:
            self.log("weapon", weapon=sample.weapon, clip=sample.clip, stock=sample.stock)
            self.last_weapon = sample.weapon

        if not self.order or sample.weapon == "none":
            self._release_movement()
            return

        # 2. Passive read-only sensing (interactables once per stage; wall scans on new cells).
        distance = min((math.dist(t.position, sample.eye) for t in sample.targets), default=math.inf)
        self._sense_ms = sample.engine_ms
        self._probe_interactables_once()
        wall_scan = self._maybe_scan_walls(sample, distance, now)

        style = self.order["style"]
        tactics = set(self.order.get("tactics", ()))
        all_perks = self.world.perks | {f"t2:{p}" for p in self.world.perks_t2} | self.world.apex_perks
        profile = catalog.classify_weapon(sample.weapon)
        radius = self.weapons.effective_range(sample.weapon, style)

        movement_proposals: list[arbiter.MovementProposal] = []
        aim_proposals: list[arbiter.AimProposal] = []
        weapon_proposals: list[arbiter.WeaponProposal] = []
        interact_proposals: list[arbiter.InteractProposal] = []

        # 3. Navigation proposals (only when safe & goal exists).
        nav_move, nav_aim, nav_interact = self._propose_navigation(sample, distance, now, style, tactics)
        if nav_move is not None:
            movement_proposals.append(nav_move)
        if nav_aim is not None:
            aim_proposals.append(nav_aim)
        if nav_interact is not None:
            interact_proposals.append(nav_interact)

        # 4. Open-space steering proposal (always computed for combat/evasion; highest priority when threats close).
        current_heading = self._movement_heading(sample)
        prefer_ads_plant = bool(profile.ads and sample.clip > 0 and nav_move is None)
        goal_xy = self.active_goal.target.xy if (self.active_goal is not None and nav_move is None) else None
        steer = self.steerer.choose(
            sample,
            self.world.spatial,
            goal_xy=goal_xy,
            current_heading=current_heading,
            blocked_key=self._blocked_key,
            reloading=reloading or (sample.clip == 0 and sample.stock > 0),
            prefer_ads_plant=prefer_ads_plant,
            engine_ms=sample.engine_ms,
        )
        want_crouch = bool((style == "crouch" or "crouch" in tactics) and steer.keys == "" and distance <= radius)
        want_jump = bool((style == "mobile" or "jump" in tactics) and distance > 200.0 and nav_move is None)
        # Forward-only sprint during open-space movement ONLY if already facing escape heading & not reloading.
        want_sprint = bool(
            (style == "mobile" or "sprint" in tactics)
            and steer.keys in arbiter.FORWARD_SPRINT_KEYS
            and not reloading
            and distance > 160.0
        )
        steer_priority = 45 if (nav_move is None or distance <= NAV_THREAT_UNITS) else 15
        movement_proposals.append(
            arbiter.MovementProposal(
                keys=steer.keys,
                sprint=want_sprint,
                crouch=want_crouch,
                jump=want_jump,
                source="steering",
                priority=steer_priority,
                reason=steer.reason,
            )
        )

        # 5. Combat & Tactical proposals (skip combat camera/fire when safely navigating
        # with no threats inside NAV_THREAT_UNITS so shopping/doors complete promptly).
        nav_active_safe = (nav_move is not None or nav_aim is not None or nav_interact is not None) and distance > NAV_THREAT_UNITS
        evading_next = bool((nav_move.keys if (nav_move and nav_move.priority >= steer_priority) else steer.keys))
        # ADS bursts advance the rifle timer and reloads change eligibility during dispatch.
        # Preserve the inputs used for this decision, before committing either action.
        next_fire_ms = self._next_rifle_ms
        want_reload = not nav_active_safe and self.combat_proposer.want_reload_window(sample, distance)
        if not nav_active_safe:
            c_aim, c_weapon = self.combat_proposer.propose(
                sample,
                now=now,
                round_number=self.round,
                style=style,
                melee_slot=self.world.melee_slot,
                perks=all_perks,
                evading=evading_next,
                next_fire_ms=next_fire_ms,
                radius=radius,
                want_reload_window=want_reload,
            )
            if c_aim is not None:
                aim_proposals.append(c_aim)
            weapon_proposals.append(c_weapon)

        swap_reason = self.weapons.should_switch_weapon(sample, distance, all_perks, tactics, now)
        if swap_reason and (swap_reason == "splash_avoid" or "switch_weapon" in tactics):
            weapon_proposals.append(
                arbiter.WeaponProposal(
                    action="switch_weapon",
                    source="tactical",
                    priority=65 if swap_reason == "splash_avoid" else 25,
                    reason=swap_reason,
                )
            )
        if (style == "melee" or "war_club_smash" in tactics) and self.world.melee_slot == "war_club":
            reach = 200.0 if "t2:brawler" in all_perks else 135.0
            if any(55.0 <= math.dist(t.position, sample.eye) <= reach for t in sample.targets):
                weapon_proposals.append(
                    arbiter.WeaponProposal(action="war_club_smash", source="tactical", priority=55, reason="war_club_smash")
                )
        if style == "grenadier" or "grenade" in tactics:
            frag_plan = self.tactics_ctrl.plan_frag(sample, all_perks, now)
            if frag_plan is not None:
                dx, dy, _cluster = frag_plan
                if dx or dy:
                    aim_proposals.append(arbiter.AimProposal(look=(dx, dy), source="tactical", priority=35, reason="frag_aim"))
                weapon_proposals.append(arbiter.WeaponProposal(action="frag", source="tactical", priority=42, reason="frag_cluster"))
        if style == "grenadier" or "tactical" in tactics:
            nearby = sum(math.dist(t.position, sample.eye) < 320.0 for t in sample.targets)
            if nearby >= (1 if self.world.has_portal_grenade else 3) and now >= self.tactics_ctrl.next_tactical_at:
                weapon_proposals.append(arbiter.WeaponProposal(action="tactical", source="tactical", priority=40, reason="tactical"))
        if "companion_order" in tactics and self.world.companions_hired > 0 and now >= self.tactics_ctrl.next_companion_order_at:
            interact_proposals.append(
                arbiter.InteractProposal(action="companion_order", target_name="companion", payload={}, source="tactical", priority=20)
            )

        if self.tactics_ctrl.recovery_due(sample, moving="unstuck" in tactics and bool(self._held_keys)):
            interact_proposals.append(arbiter.InteractProposal(
                action="unstuck", target_name="previous_floor", source="tactical", priority=100,
            ))

        # 6. Single Action Arbiter resolves all proposals under engine invariants!
        plan = self.arbiter.resolve(
            sample,
            now=now,
            reloading=reloading,
            movement_proposals=movement_proposals,
            aim_proposals=aim_proposals,
            weapon_proposals=weapon_proposals,
            interact_proposals=interact_proposals,
            threat_distance=distance,
        )

        # 7. Dispatch the single resolved plan & commit state ONLY on actual dispatch!
        dispatched = {
            "keys": plan.movement.keys,
            "sprint": plan.movement.sprint,
            "crouch": plan.movement.crouch,
            "jump": plan.movement.jump,
            "look": None,
            "aim_respects_settle": None,
            "weapon_action": "wait",
            "interact_action": None,
        }

        if plan.interact is not None:
            self._release_movement()
            if self._dispatch_interact(plan.interact, sample, now):
                dispatched["interact_action"] = plan.interact.action
        else:
            self._apply_movement(plan.movement, sample)
            if plan.aim is not None and plan.aim.look != (0, 0):
                dx, dy = plan.aim.look
                self.x.move_relative(dx, dy)
                self.arbiter.commit_look(sample, now, dx, dy)
                if plan.aim.source == "navigation" and self.route is not None:
                    self.route.note_turn(dx, dx)
                self.counts["look"] += 1
                dispatched["look"] = [dx, dy]
                dispatched["aim_respects_settle"] = plan.aim.respects_settle
            elif nav_aim is not None and self.route is not None:
                # Navigation proposed a turn that the arbiter suppressed (e.g. settle or
                # combat priority) — do not let suppressed ticks count as a turn stall.
                self.route._prev_err = None
                self.route._turn_stalls = 0
            if plan.weapon.action != "wait":
                before_aim = self.arbiter.look_flight
                before_clicks = self.counts["aimed"]
                if self._dispatch_weapon(plan.weapon, sample, distance, now, all_perks):
                    self.combat_proposer.commit_dispatched(plan, sample, now)
                    self.counts[plan.weapon.action] += 1
                    dispatched["weapon_action"] = plan.weapon.action
                    self.log(
                        plan.weapon.action,
                        distance=round(distance) if sample.targets else None,
                        eye=sample.eye,
                        yaw=sample.yaw,
                        pitch=sample.pitch,
                        weapon=sample.weapon,
                        clip=sample.clip,
                        stock=sample.stock,
                        t=sample.engine_ms,
                    )

                # One sighted burst can include several clicks, or lose its target
                # before the first click. Only COMBAT_SHOT confirms actual fire.
                if plan.weapon.action == "ads_fire":
                    dispatched["ads_clicks"] = self.counts["aimed"] - before_clicks
                # ADS can adjust aim several times between ticks, even on a missed shot.
                # Replay needs the last pending camera movement for the next tick.
                if self.arbiter.look_flight != before_aim:
                    dispatched["ads_look_flight"] = self.arbiter.look_flight

        # 8. Log complete tick record for exact offline replay & benchmark metrics.
        record = arbiter.TickRecord.build(
            at=self.p.elapsed(),
            now=now,
            sample=sample,
            movement_proposals=movement_proposals,
            aim_proposals=aim_proposals,
            weapon_proposals=weapon_proposals,
            interact_proposals=interact_proposals,
            plan=plan,
            dispatched=dispatched,
            context={
                **({"wall_scan": wall_scan} if wall_scan else {}),
                "round": self.round,
                "map": self.world.map_name,
                "balance": self.world.balance,
                "reloading": reloading,
                "goal": self.active_goal.key if self.active_goal else None,
                "order": dict(self.order),
                "style": style,
                "melee_slot": self.world.melee_slot,
                "perks": sorted(all_perks),
                "evading": evading_next,
                "combat_enabled": not nav_active_safe,
                "next_fire_ms": next_fire_ms,
                "radius": radius,
                "want_reload_window": want_reload,
                "threat_distance": distance if math.isfinite(distance) else None,
                "stalled": self._blocked_key is not None,
                **({"blocked_keys": self._blocked_key} if self._blocked_key else {}),
            },
        )
        self._record_trace(record)

        if distance < 260.0 and now >= self._next_view_at:
            self.p.snap(f"contact-{sample.seq}")
            self._next_view_at = now + 12.0
