"""Deterministic offline trace recording, replay, and benchmark metrics.

Replays recorded ``trace.jsonl`` ticks through ``CombatProposer`` and
``ActionArbiter`` with zero game process or XInput access, verifies all
action-arbitration invariants, and summarizes both new ``trace.jsonl`` and
legacy ``reflex.jsonl`` traces into benchmark metrics.
"""
from __future__ import annotations

from collections import Counter
import json
import math
from pathlib import Path
from typing import Any, Callable

from waw_harness import playerbot_combat as combat
from waw_harness.logtail import LogTail
from waw_harness.finite_arbiter import (
    ActionArbiter,
    AimProposal,
    CombatProposer,
    FORWARD_SPRINT_KEYS,
    InteractProposal,
    MovementProposal,
    SPRINT_BLOCKING_WEAPON_ACTIONS,
    TickPlan,
    TickRecord,
    WeaponProposal,
    deserialize_sample,
    serialize_plan,
)

MAX_SPEED_YAW_THRESHOLD = 240
FINAL_WINDOW_S = 3.0
STALL_MIN_DT_S = 0.15
STALL_MIN_DIST_UNITS = 2.0


def record_tick(path: str | Path, record_dict: dict[str, Any] | TickRecord) -> None:
    """Append a single JSONL tick record to ``path``."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = record_dict.to_dict() if isinstance(record_dict, TickRecord) else dict(record_dict)
    with target.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(payload, sort_keys=True) + "\n")


def load_trace(path: str | Path) -> list[dict[str, Any]]:
    """Load a JSONL trace file into a list of dictionaries."""
    target = Path(path)
    records: list[dict[str, Any]] = []
    with target.open("r", encoding="utf-8") as handle:
        for line in handle:
            stripped = line.strip()
            if not stripped:
                continue
            records.append(json.loads(stripped))
    return records


def _reconstruct_proposals(raw: dict[str, Any]) -> tuple[
    list[MovementProposal],
    list[AimProposal],
    list[WeaponProposal],
    list[InteractProposal],
]:
    movements = [MovementProposal(**item) for item in raw.get("movement", ())]
    aims = [
        AimProposal(
            look=(int(item["look"][0]), int(item["look"][1])),
            source=str(item.get("source", "none")),
            priority=int(item.get("priority", 0)),
            respects_settle=bool(item.get("respects_settle", True)),
            reason=str(item.get("reason", "")),
        )
        for item in raw.get("aim", ())
    ]
    weapons = [WeaponProposal(**item) for item in raw.get("weapon", ())]
    interacts = [InteractProposal(**item) for item in raw.get("interact", ())]
    return movements, aims, weapons, interacts


def _check_plan_invariants(
    plan: TickPlan,
    *,
    reloading: bool,
    was_look_in_flight: bool,
) -> list[str]:
    violations: list[str] = []
    if plan.aim is not None and plan.aim.respects_settle and was_look_in_flight:
        violations.append("double_queued_look")
    if reloading and plan.movement.sprint:
        violations.append("sprint_during_reload")
    if plan.movement.sprint and plan.movement.keys not in FORWARD_SPRINT_KEYS:
        violations.append("sprint_without_forward")
    if plan.movement.crouch and (plan.movement.keys != "" or plan.movement.sprint or plan.movement.jump):
        violations.append("crouch_while_moving")
    if plan.movement.sprint and plan.weapon.action in SPRINT_BLOCKING_WEAPON_ACTIONS:
        violations.append("sprint_during_weapon_action")
    if plan.interact is not None:
        if plan.movement.keys != "" or plan.movement.sprint or plan.movement.crouch or plan.movement.jump:
            violations.append("movement_during_interact")
        if plan.weapon.action != "wait":
            violations.append("weapon_during_interact")
    return violations


def replay_trace(
    records: list[dict[str, Any]],
    *,
    arbiter_factory: Callable[[], ActionArbiter] | None = None,
    proposer_factory: Callable[[], CombatProposer] | None = None,
) -> list[dict[str, Any]]:
    """Deterministically replay recorded ticks through ``CombatProposer`` + ``ActionArbiter``."""
    arbiter = (arbiter_factory or ActionArbiter)()
    proposer = (proposer_factory or CombatProposer)()
    results: list[dict[str, Any]] = []

    previous_stage = None
    previous_fire_ms = 0
    for index, record in enumerate(records):
        sample = deserialize_sample(record.get("sample"))
        now = float(record.get("now", record.get("at", float(index) * 0.05)))
        at = float(record.get("at", now))
        ctx = record.get("context") or {}
        raw_proposals = record.get("proposals") or {}
        movements, recorded_aims, recorded_weapons, interacts = _reconstruct_proposals(raw_proposals)

        if sample is not None:
            stage = (sample.generation, sample.epoch)
            if previous_stage is not None and stage != previous_stage:
                previous_fire_ms = 0
                proposer.reset()
                arbiter.reset()
            previous_stage = stage

        if "threat_distance" in ctx and ctx["threat_distance"] is not None:
            threat_distance = float(ctx["threat_distance"])
        elif sample is not None and sample.targets:
            threat_distance = min(math.dist(t.position, sample.eye) for t in sample.targets)
        else:
            threat_distance = math.inf

        # Earlier Reflex logs sampled cooldowns *after* dispatch. The preceding
        # tick has the actual fire deadline and the sample determines reload eligibility.
        legacy = "order" in ctx and "combat_enabled" not in ctx
        fire_ms = int(ctx.get("next_fire_ms", 0))
        next_fire_ms = previous_fire_ms if legacy else fire_ms
        previous_fire_ms = fire_ms

        # The live controller skips combat while navigating out of danger. Older
        # Reflex traces include a combat weapon (even "wait") whenever it ran.
        legacy_skip = (legacy and "weapon" in raw_proposals
                       and not any(w.source == "combat" for w in recorded_weapons))
        aim_proposals = [a for a in recorded_aims if a.source != "combat"]
        weapon_proposals = [w for w in recorded_weapons if w.source != "combat"]
        if ctx.get("combat_enabled", not legacy_skip):
            combat_aim, combat_weapon = proposer.propose(
                sample,
                now=now,
                round_number=ctx.get("round_number", ctx.get("round", 1)),
                style=str(ctx.get("style", "aggressive")),
                melee_slot=str(ctx.get("melee_slot", "knife")),
                perks=set(ctx.get("perks", ())),
                evading=bool(ctx.get("evading", any(m.keys for m in movements))),
                next_fire_ms=next_fire_ms,
                radius=ctx.get("radius"),
                want_reload_window=(proposer.want_reload_window(sample, threat_distance)
                                    if legacy and sample else bool(ctx.get("want_reload_window", False))),
            )
            # Live combat proposals precede tactical ones in priority ties.
            if combat_aim is not None:
                aim_proposals.append(combat_aim)
            weapon_proposals.insert(0, combat_weapon)

        reloading = bool(ctx["reloading"]) if "reloading" in ctx else proposer.is_reloading(sample)
        was_look_in_flight = arbiter.look_in_flight(sample, now)
        plan = arbiter.resolve(
            sample,
            now=now,
            reloading=reloading,
            movement_proposals=movements,
            aim_proposals=aim_proposals,
            weapon_proposals=weapon_proposals,
            interact_proposals=interacts,
            threat_distance=threat_distance,
        )
        violations = _check_plan_invariants(
            plan,
            reloading=reloading,
            was_look_in_flight=was_look_in_flight,
        )

        # Failed dispatches (for example a lost ADS target) start no cooldown.
        actual = record.get("dispatched") or {}
        if plan.aim is not None and sample is not None and actual.get("look", True):
            arbiter.commit_look(sample, now, plan.aim.look[0], plan.aim.look[1])
        if actual.get("ads_look_flight"):
            arbiter.look_flight = tuple(actual["ads_look_flight"])
        if actual.get("weapon_action", plan.weapon.action) == plan.weapon.action:
            proposer.commit_dispatched(plan, sample, now)

        serialized_plan = serialize_plan(plan)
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
        matches_recorded = None
        if "plan" in record:
            matches_recorded = (
                json.dumps(serialized_plan, sort_keys=True)
                == json.dumps(record["plan"], sort_keys=True)
            )
        results.append({
            "index": index,
            "at": at,
            "now": now,
            "sample": record.get("sample"),
            "context": dict(ctx),
            "plan": serialized_plan,
            "dispatched": dispatched,
            "violations": violations,
            "matches_recorded": matches_recorded,
        })

    return results


def _record_timestamp(record: dict[str, Any], index: int) -> float:
    if "at" in record and record["at"] is not None:
        return float(record["at"])
    if "now" in record and record["now"] is not None:
        return float(record["now"])
    return float(index) * 0.05


def _extract_look(record: dict[str, Any]) -> tuple[tuple[int, int] | None, bool]:
    """Return ``((dx, dy) | None, respects_settle)`` for both new and legacy records."""
    if "dispatched" in record:
        disp = record["dispatched"] or {}
        look = disp.get("look")
        if look and (int(look[0]) != 0 or int(look[1]) != 0):
            respects = disp.get("aim_respects_settle")
            if respects is None and isinstance(record.get("plan"), dict) and record["plan"].get("aim"):
                respects = bool(record["plan"]["aim"].get("respects_settle", True))
            return (int(look[0]), int(look[1])), True if respects is None else bool(respects)
        return None, True
    if "plan" in record and isinstance(record["plan"], dict):
        aim = record["plan"].get("aim")
        if aim and aim.get("look"):
            lx, ly = int(aim["look"][0]), int(aim["look"][1])
            if lx != 0 or ly != 0:
                return (lx, ly), bool(aim.get("respects_settle", True))
        return None, True
    # Legacy reflex.jsonl row
    if record.get("kind") == "look" and record.get("look"):
        lx, ly = int(record["look"][0]), int(record["look"][1])
        if lx != 0 or ly != 0:
            return (lx, ly), True
    return None, True


def _sample_or_minimal(record: dict[str, Any], ts: float) -> combat.CombatSample | None:
    if record.get("sample") is not None:
        return deserialize_sample(record["sample"])
    if "yaw" in record and "pitch" in record:
        eye_raw = record.get("eye") or (0, 0, 0)
        return combat.CombatSample(
            seq=0,
            epoch=1,
            generation=0,
            engine_ms=int(record.get("t", 0)),
            started=ts,
            ended=ts,
            eye=(int(eye_raw[0]), int(eye_raw[1]), int(eye_raw[2])),
            yaw=float(record["yaw"]),
            pitch=float(record["pitch"]),
            weapon=str(record.get("weapon", "none")),
            clip=int(record.get("clip", 0)),
            stock=int(record.get("stock", 0)),
            targets=(),
        )
    return None


def final_engagement(records: list[dict[str, Any]], *, tail: LogTail | None = None) -> dict[str, Any] | None:
    """Describe the last three game seconds observed on a single map.

    Engine time can run slower than wall time. A visible target is evidence
    of proximity only, not proof of which actor dealt the killing hit.
    """
    window = []
    for row in reversed(records):
        sample = row.get("sample")
        if not sample or "engine_ms" not in sample:
            continue
        if not window:
            last = sample
            context = row.get("context") or {}
        elif (sample.get("epoch") != last.get("epoch")
              or sample.get("generation") != last.get("generation")
              or not 0 <= last["engine_ms"] - sample["engine_ms"] <= FINAL_WINDOW_S * 1000):
            break
        window.append(row)
    if not window:
        return None

    closest = None
    peak_nearby = 0
    actions = Counter()
    for row in window:
        sample = row["sample"]
        distances = [math.dist(sample["eye"], target["position"]) for target in sample.get("targets", ())]
        if distances:
            nearest = min(distances)
            closest = nearest if closest is None else min(closest, nearest)
            peak_nearby = max(peak_nearby, sum(d <= 130 for d in distances))
        action = (row.get("dispatched") or {}).get("weapon_action")
        if action and action != "wait":
            actions[action] += 1

    first_ms = window[-1]["sample"]["engine_ms"]
    # One fire dispatch can send multiple clicks or be ignored during a reload.
    # Without a matching log, the number of engine shots is unknown.
    shots = None
    vitals = {"health": None, "solo_charges": None, "last_qr_ms": None}
    if tail is not None and tail.generation == last.get("generation"):
        for event in tail.events:
            if event.family != "BZT" or event.epoch != last.get("epoch"):
                continue
            if context.get("map") and event.map_name != context["map"]:
                continue
            if shots is None:
                shots = 0
            t = event.fields.get("t", "")
            if not t.isdecimal() or int(t) > last["engine_ms"]:
                continue
            if event.event_type == "COMBAT_SHOT" and int(t) >= first_ms:
                shots += 1
            elif event.event_type == "COMBAT_VITALS":
                # Change-only snapshots remain current across quiet stretches.
                for key in vitals:
                    value = event.fields.get(key, "")
                    vitals[key] = int(value) if value.isdecimal() else None
    return {
        "observed_ms": last["engine_ms"] - first_ms,
        "engine_shots": shots,
        **vitals,
        "samples": len(window),
        "map": context.get("map"), "round": context.get("round"), "balance": context.get("balance"),
        "weapon": last.get("weapon"), "clip": last.get("clip"), "reserve": last.get("stock"),
        "reloading": context.get("reloading"), "perks": context.get("perks"),
        "nearest_visible_units": round(closest, 1) if closest is not None else None,
        "peak_visible_within_130": peak_nearby,
        "weapon_actions": dict(actions),
    }


def empty_clip_windows(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Track empty magazines with reserve ammo, including interrupted escapes.

    A reload input can be ignored. Confirm the transfer only when the same
    gun shows both rounds in the magazine and a decrease in reserve.
    """
    windows = []
    active = None
    for row in records:
        sample = row.get("sample") or {}
        context = row.get("context") or {}
        ms, eye = sample.get("engine_ms"), sample.get("eye")
        clip, stock = sample.get("clip"), sample.get("stock")
        weapon = sample.get("weapon")
        if (not eye or not weapon or weapon == "none" or ms is None
                or clip is None or stock is None or clip < 0 or stock < 0):
            active = None
            continue
        identity = (sample.get("generation"), sample.get("epoch"), context.get("map"), weapon)
        if active and (identity != key or ms < previous_ms):
            active = None
        previous_ms = ms
        if clip == 0 and stock > 0:
            if active is None:
                key, origin, reserve = identity, eye, stock
                active = dict(map=context.get("map"), round=context.get("round"), weapon=weapon,
                              start_ms=ms, refill_ms=None, stalls=0, peak_visible_within_130=0)
                windows.append(active)
            nearby = sum(math.dist(eye, t["position"]) <= 130 for t in sample.get("targets", ()))
            active["peak_visible_within_130"] = max(active["peak_visible_within_130"], nearby)
            active["stalls"] += int(bool(context.get("stalled")))
        elif active and clip > 0 and stock < reserve:
            active["refill_ms"] = ms
        else:
            active = None
        if active:
            active["observed_ms"] = ms - active["start_ms"]
            active["displacement"] = round(math.dist(origin[:2], eye[:2]), 1)
            if clip > 0:
                active = None
    return windows


def summarize_trace(
    records: list[dict[str, Any]],
    *,
    events: list[dict[str, Any]] | None = None,
    tail: LogTail | None = None,
) -> dict[str, Any]:
    """Compute benchmark metrics from a ``trace.jsonl`` or legacy ``reflex.jsonl`` trace."""
    timestamps = [_record_timestamp(r, i) for i, r in enumerate(records)]
    max_t = max(timestamps) if timestamps else 0.0
    final_cutoff = max_t - FINAL_WINDOW_S

    ticks = len(records)
    samples = 0
    looks = 0
    fires = 0
    ads_fires = 0
    knives = 0
    reloads = 0
    dodges = 0
    sprints = 0
    max_speed_yaws_final_3s = 0
    yaw_reversals_final_3s = 0
    sprint_during_reload_violations = 0
    double_queued_look_violations = 0
    stalled_ticks = 0
    stall_events = []
    rejection_counts: Counter[str] = Counter()
    weapons_seen: set[str] = set()
    rounds_seen: set[int] = set()

    last_final_dx: int | None = None
    last_moving_sample: tuple[float, tuple[int, int, int]] | None = None
    settle_tracker = ActionArbiter()

    for idx, record in enumerate(records):
        ts = timestamps[idx]
        now_val = float(record.get("now", ts))
        ctx = record.get("context") or {}
        plan = record.get("plan") if isinstance(record.get("plan"), dict) else None
        disp = record.get("dispatched") if isinstance(record.get("dispatched"), dict) else None

        sample = _sample_or_minimal(record, now_val)
        if record.get("sample") is not None or ("yaw" in record and "eye" in record):
            samples += 1

        # Weapons & rounds tracking.
        weapon_name = None
        if sample is not None and sample.weapon and sample.weapon != "none":
            weapon_name = sample.weapon
        elif isinstance(record.get("weapon"), str) and record["weapon"] != "none":
            weapon_name = record["weapon"]
        if weapon_name:
            weapons_seen.add(weapon_name)

        rnd_val = ctx.get("round_number") if ctx.get("round_number") is not None else ctx.get("round")
        if rnd_val is not None:
            rounds_seen.add(int(rnd_val))
        if record.get("kind") == "round":
            rounds_field = record.get("rounds")
            if isinstance(rounds_field, list):
                for r_val in rounds_field:
                    if str(r_val).isdigit():
                        rounds_seen.add(int(r_val))

        # Rejections.
        if plan is not None:
            for rej in plan.get("rejections", ()):
                reason = rej.get("reason")
                if reason:
                    rejection_counts[str(reason)] += 1

        # Weapon actions.
        weapon_action = None
        if disp is not None:
            weapon_action = disp.get("weapon_action")
        elif plan is not None and isinstance(plan.get("weapon"), dict):
            weapon_action = plan["weapon"].get("action")
        else:
            kind = record.get("kind")
            if kind in ("fire", "ads_fire", "knife", "reload"):
                weapon_action = kind

        if weapon_action == "fire":
            fires += 1
        elif weapon_action == "ads_fire":
            ads_fires += 1
        elif weapon_action == "knife":
            knives += 1
        elif weapon_action == "reload":
            reloads += 1

        # Movement, sprint, reload-sprint violations, stalls.
        keys = ""
        sprint = False
        if disp is not None:
            keys = str(disp.get("keys") or "")
            sprint = bool(disp.get("sprint", False))
        elif plan is not None and isinstance(plan.get("movement"), dict):
            keys = str(plan["movement"].get("keys") or "")
            sprint = bool(plan["movement"].get("sprint", False))
        else:
            if record.get("kind") == "dodge":
                keys = str(record.get("key") or "a")
            elif record.get("kind") == "tactic" and record.get("action") == "sprint":
                sprint = True

        # The detector observes the previous key hold before steering picks
        # a new direction. Older traces only recorded the latter.
        if ctx.get("stalled") and sample is not None:
            stall_events.append(dict(
                map=ctx.get("map"), round=rnd_val, engine_ms=sample.engine_ms,
                eye=list(sample.eye), goal=ctx.get("goal"), threat_distance=ctx.get("threat_distance"),
                blocked_keys=ctx.get("blocked_keys"), next_keys=keys,
            ))
        if keys:
            dodges += 1
        if sprint:
            sprints += 1

        reloading = bool(ctx.get("reloading", False)) or (weapon_action == "reload")
        if sprint and reloading:
            sprint_during_reload_violations += 1

        if keys and sample is not None:
            if last_moving_sample is not None:
                prev_ts, prev_eye = last_moving_sample
                if (now_val - prev_ts) >= STALL_MIN_DT_S and math.dist(sample.eye, prev_eye) < STALL_MIN_DIST_UNITS:
                    stalled_ticks += 1
            last_moving_sample = (now_val, sample.eye)
        elif not keys:
            last_moving_sample = None

        # Looks, double-queued look violations, and final-3s oscillation metrics.
        look, respects_settle = _extract_look(record)
        in_flight = settle_tracker.look_in_flight(sample, now_val)
        if look is not None:
            looks += 1
            dx, dy = look
            if respects_settle and in_flight:
                double_queued_look_violations += 1
            if sample is not None:
                settle_tracker.commit_look(sample, now_val, dx, dy)
            if ts >= final_cutoff:
                if abs(dx) >= MAX_SPEED_YAW_THRESHOLD:
                    max_speed_yaws_final_3s += 1
                if dx != 0:
                    if last_final_dx is not None and (last_final_dx * dx < 0):
                        yaw_reversals_final_3s += 1
                    last_final_dx = dx

    # Optional external events (e.g. ROUND_START from LogTail).
    if events:
        for ev in events:
            if ev.get("event_type") == "ROUND_START":
                r_val = str(ev.get("round", ev.get("fields", {}).get("round", "")))
                if r_val.isdigit():
                    rounds_seen.add(int(r_val))

    return {
        "ticks": ticks,
        "final_engagement": final_engagement(records, tail=tail),
        "empty_clip_windows": empty_clip_windows(records),
        "samples": samples,
        "looks": looks,
        "fires": fires,
        "ads_fires": ads_fires,
        "knives": knives,
        "reloads": reloads,
        "dodges": dodges,
        "sprints": sprints,
        "max_speed_yaws_final_3s": max_speed_yaws_final_3s,
        "yaw_reversals_final_3s": yaw_reversals_final_3s,
        "sprint_during_reload_violations": sprint_during_reload_violations,
        "double_queued_look_violations": double_queued_look_violations,
        "stalled_ticks": stalled_ticks,
        "stall_events": stall_events,
        "rejection_counts": dict(rejection_counts),
        "weapons_seen": sorted(weapons_seen),
        "rounds_seen": sorted(rounds_seen),
    }
