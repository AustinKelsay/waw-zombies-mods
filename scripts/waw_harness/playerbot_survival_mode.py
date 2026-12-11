"""Survival mode for the guided Player Bot take (#289): launch audit and policy composition.

Survival never declares the invulnerability aid, and its launch must record
``aim_source: engine_guided``. The pilot composes the offline policies for the
live combat tick. Its inputs (scenery, HUD freshness, round evidence, target
sightings) are supplied by the caller from frames, the BZ log or private probes,
as each policy documents. Nothing here opens a device or a lease.
"""

from __future__ import annotations

import dataclasses
import math

from .playerbot_grader import Event
from .playerbot_advance import ADVANCE_PIECE_S, AdvancePolicy
from .playerbot_emergency import EMERGENCY_KEY, EMERGENCY_PIECE_S, MANEUVER as EMERGENCY_MANEUVER, EmergencyPolicy
from .playerbot_kite import KITE_MANEUVERS, KitePolicy, kite_plan
from .playerbot_kite_engine import ENGINE_SOURCE, EngineKitePolicy, backpedal_blocked
from .playerbot_repair import RepairPolicy, RepairView
from .playerbot_resupply import ResupplyPolicy

MODES = ("standard", "survival")
NAVIGATION_SOURCE = "engine_guided"
# The aided diagnostic keeps its 245 s bound. Survival has to reach round 6 (#289 take 1 stopped in round 2).
STANDARD_RUN_S = 245
SURVIVAL_RUN_S = 25 * 60
TARGET_ROUND = 6


def station_terminus_enabled(mode: str) -> bool:
    """The Station panel and HELP belong to #225; survival ends at round 6 and never opens them."""
    return mode != "survival"


def run_seconds(mode: str) -> int:
    return SURVIVAL_RUN_S if mode == "survival" else STANDARD_RUN_S


def station_checks_applicable(mode: str) -> bool:
    """Station-only checks (#225) do not describe a survival take, which never enters the Station."""
    return mode != "survival"


def launch_fields(mode: str) -> dict:
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}")
    fields = {"mode": mode, "invulnerability": False}
    if mode == "survival":
        # Survival trips (spawn, resupply, repair, return) steer from the engine pose (playerbot_navigate, #289).
        fields["navigation_source"] = NAVIGATION_SOURCE
    return fields


def audit_launch(launch: dict) -> None:
    """Refuse any survival launch that declares an aid, a missing mode or non-engine-guided aim."""
    if launch.get("mode") != "survival":
        raise ValueError("Survival audit requires the survival launch declaration")
    if launch.get("invulnerability") is not False:
        raise ValueError("Survival refuses any invulnerability aid")
    if launch.get("aim_source") != "engine_guided":
        raise ValueError("Survival requires engine-guided aim")
    if launch.get("navigation_source") != NAVIGATION_SOURCE:
        raise ValueError("Survival requires engine-guided navigation")


class RoundLull:
    """Between-waves evidence: a zombie wave was seen this round and has cleared (#289 pass 4).

    A round change alone is not a lull. Take 8 opened a board trip 7.4 s into round 1, before any zombie had
    attacked the boards, so the lull opens only once a wave has spawned and cleared.
    """

    def __init__(self):
        self.wave_active = False
        self.cleared_at = None

    def observe_round(self, number: int, t: float) -> None:
        self.wave_active = False
        self.cleared_at = None

    def observe_targets(self, count: int, t: float) -> None:
        if count > 0:
            self.wave_active = True
            self.cleared_at = None
        elif self.wave_active:
            self.wave_active = False
            self.cleared_at = t

    def between_waves(self, now: float) -> bool:
        return not self.wave_active and self.cleared_at is not None


def kite_piece(maneuver: str) -> tuple[str, float]:
    """The one key and the duration of a kite maneuver, from its plan (the plan holds a single key)."""
    plan = kite_plan(maneuver)
    return plan[0][2], plan[-1][0] / 1000


class PieceHold:
    """One bounded key piece that runs across combat ticks instead of sleeping through one (#289 take 7).

    The synchronous holds this replaces slept for the whole piece inside a single tick. Take 7 showed that
    stall in 11 of 13 active-look gaps: no camera packet, fire decision or fresh frame could land while the
    key was down. ``begin`` presses the key and sets its deadline; ``service`` releases it at the start of a
    later tick, once the deadline passes or the gate closes. ``release`` always lifts the key and is the
    failure path. At most one piece is held at a time.
    """

    def __init__(self):
        self.key = None
        self.owner = None
        self.release_at = None

    @property
    def active(self) -> bool:
        return self.key is not None

    def begin(self, owner, key: str, duration_s: float, now: float, *, allowed) -> bool:
        if self.active or not allowed():
            return False
        self.key, self.owner, self.release_at = key, owner, now + duration_s
        try:
            pressed = owner.key_down(key)
        except BaseException:
            self.release()
            raise
        if not pressed:
            # A refused key is never held, but an attempted key is always released.
            self.release()
            return False
        return True

    def service(self, now: float, *, allowed) -> bool:
        """Release the held key once its deadline passes or the gate closes. True when it was released."""
        if not self.active or (now < self.release_at and allowed()):
            return False
        self.release()
        return True

    def release(self) -> None:
        if not self.active:
            return
        key, owner = self.key, self.owner
        self.key = self.owner = self.release_at = None
        owner.key_up(key)


class SurvivalPilot:
    """Composes the offline policies for the live combat tick, one decision owner at a time.

    ``combat`` is the calibrated controller. Resupply needs the spawn balance
    observed at the wall, so it stays unavailable until the caller supplies one.
    """

    def __init__(self, combat, *, spawn_balance=None):
        self.combat = combat
        self.kite = KitePolicy()
        # Engine-guided kiting (#289 take 19): triggers from the zombie feed, planned against the window walls.
        self.engine = EngineKitePolicy()
        self.advance = AdvancePolicy()
        self.emergency = EmergencyPolicy()
        self.hold = PieceHold()
        # Key and end of the last walk piece of any kind: a key change waits out the motion dwell (#289 envelope).
        self.last_walk_key = None
        self.last_walk_end = None
        self.resupply = None if spawn_balance is None else ResupplyPolicy(spawn_balance)
        self.repair = RepairPolicy()
        # One record per between-waves repair trip (playerbot_repair_trip), skipped trips included (#289 evidence).
        self.repair_trips = []
        # One record per engine-guided navigation (spawn, resupply, repair and return), aborts included (#289).
        self.navigation_trips = []
        self.lull = RoundLull()
        self._log_offset = 0
        self.round_number = None
        self.game_over = False

    def observe_round(self, number: int, t: float) -> None:
        self.lull.observe_round(number, t)
        self.advance.observe_round(number)
        self.engine.observe_round(number)
        self.emergency.observe_round(number)
        self.round_number = number

    def finished(self) -> bool:
        """The survival take ends on round 6 or game over, never on a timer alone."""
        return self.game_over or (self.round_number is not None and self.round_number >= TARGET_ROUND)

    def set_spawn_balance(self, balance: int) -> None:
        """Enable resupply once the spawn HUD balance has been observed (the same baseline as shopping)."""
        self.resupply = ResupplyPolicy(balance)

    def observe_targets(self, count: int, t: float) -> None:
        self.lull.observe_targets(count, t)

    def observe_log(self, text: str, now: float) -> int:
        """Read only the complete BZ log lines added since the last call; returns round events seen."""
        if len(text) < self._log_offset:
            self._log_offset = 0
        complete = text.rfind("\n") + 1
        fresh = text[self._log_offset:complete]
        self._log_offset = max(self._log_offset, complete)
        seen = 0
        for line in fresh.splitlines():
            if "BZ_EVENT|END_GAME|" in line:
                self.game_over = True
            if "BZ_EVENT|ROUND_START|" not in line or "round=" not in line:
                continue
            number = line.split("round=", 1)[1].split(";", 1)[0]
            if number.isdigit():
                self.observe_round(int(number), now)
                seen += 1
        return seen

    def movement(self, decision, now: float, *, scene: bool, hud_healthy: bool, busy: bool):
        """A kite maneuver, or None. Fire and knife ticks own the body exclusively."""
        if decision.action in {"fire", "knife"}:
            return None
        return self.kite.decide(now, scene=scene, hud_healthy=hud_healthy, busy=busy).maneuver

    def purchase_plan(self, view, now: float, **trip):
        """A trip waits for a lull unless the gun is dry; a dry gun may always walk back to the wall (#289)."""
        if self.resupply is None:
            raise ValueError("Resupply requires the spawn balance observed at the wall")
        if not view.depleted and not self.lull.between_waves(now):
            return self.resupply.shop.decision(view, "skip", "combat_active")
        return self.resupply.decide(view, now, **trip)

    def last_walk(self):
        """``(key, end)`` of the last walk piece of any kind, or None before the first one."""
        return None if self.last_walk_end is None else (self.last_walk_key, self.last_walk_end)

    def repair_plan(self, *, t: float, window: str, prompt, balance, board, now: float):
        view = RepairView(t, window, prompt, balance, board, not self.lull.between_waves(now))
        return self.repair.decide(view, now)


def nearest_aim(sample):
    """``(distance, aim_error_deg)`` for the nearest visible target, or ``(None, None)``."""
    from .playerbot_combat import pose_error

    if sample is None or not sample.targets:
        return None, None
    target = min(sample.targets, key=lambda t: (math.dist(t.position, sample.eye), t.entity))
    offset = pose_error(target.position, sample.eye, sample.yaw, sample.pitch)
    if offset is None:
        return None, None
    return math.dist(target.position, sample.eye), math.hypot(*offset)


def cannot_engage(sample, decision, distance, aim_error) -> bool:
    """True when this tick cannot fire or knife the nearest zombie: dry, reloading, busy, or aimed too far off.

    The fire gate is the controller's own lateral test (distance x aim error against the weapon's miss bound), so
    the emergency and the rifle agree on what a landed shot needs.
    """
    from .playerbot_combat import fire_miss_units, CONTROLLER_VERSION

    if sample is None or decision.action in {"fire", "knife"}:
        return False
    if sample.clip <= 0 or sample.weapon_busy or decision.action == "reload":
        return True
    if aim_error is None or distance is None:
        return True
    return distance * math.radians(aim_error) > fire_miss_units(sample.weapon, CONTROLLER_VERSION)


def combat_arbitration_blocks(*, allowed: bool, held, held_buttons, owned_key) -> bool:
    """True when this combat tick yields the input owner (playerbot.py releases every key then).

    A survival piece holds its own key across combat ticks (PieceHold), so that key is not a foreign hold: the tick
    goes on, and PieceHold lifts the key at its deadline or when the gate closes. Any other held key, a held button or
    a closed gate still yields the tick. Before this, any held key yielded, so every piece was cut on the next tick
    (#289 take 20: all 97 engine pieces lasted about 0.1 s and the eye did not move).
    """
    foreign = [key for key in held if key != owned_key]
    return (not allowed) or bool(foreign) or bool(held_buttons)


def engine_record(plan) -> dict:
    return {"maneuver": plan.maneuver, "key": plan.key, "heading_deg": plan.heading_deg,
            "relative_heading_deg": plan.relative_heading_deg, "gain_units": plan.gain_units,
            "trigger": plan.trigger}


def survival_tick(pilot, *, sample, decision, now, inputs, owner, allowed, busy) -> dict:
    """One combat tick under survival: lull evidence, then at most one bounded body move.

    Order: a far target with the camera on it earns a forward advance; a close zombie that this tick cannot fire
    or knife earns one emergency backpedal piece, unless a window board blocks the backpedal; otherwise the
    engine-guided kite plans a retreat or strafe from the zombie feed and the window walls. A cornered bot stops
    all body movement. Only when the engine declines for another reason does the landmark kite (scenery only) run.
    ``inputs`` is ``(scene_recognized, hud_fresh_and_healthy, bz_log_text)`` supplied by the caller from frames or
    the log; zombie range, aim and the walls come from the engine-guided sample only.
    """
    scene, hud_healthy, log_text = inputs
    pilot.observe_log(log_text, now)
    if sample is not None:
        pilot.observe_targets(len(sample.targets), now)
    # A piece pressed on an earlier tick is released here, when due, before any new decision is made.
    pilot.hold.service(now, allowed=allowed)
    busy = busy or pilot.hold.active
    distance, aim_error = nearest_aim(sample)
    maneuver = None
    gate = "not_considered:" + str(decision.action)
    if decision.action in {"wait", "look"} and distance is not None:
        if pilot.advance.decide(now, distance=distance, aim_error_deg=aim_error, scene=scene,
                                hud_healthy=hud_healthy, busy=busy):
            maneuver = "advance"
        gate = pilot.advance.reason
    emergency_gate = None
    if maneuver is None:
        blocked = (sample is not None
                   and backpedal_blocked(sample.eye, sample.yaw, EMERGENCY_PIECE_S, pilot.engine.walls) is not None)
        emergency = pilot.emergency.decide(
            now, distance=distance, cannot_engage=cannot_engage(sample, decision, distance, aim_error),
            hud_healthy=hud_healthy, busy=busy, last_walk_end=pilot.last_walk_end, wall_blocked=blocked,
            last_walk_key=pilot.last_walk_key)
        # The refusal reason is recorded per tick: take 5's last 30 s could not be attributed without it.
        emergency_gate = pilot.emergency.reason
        if emergency:
            maneuver = EMERGENCY_MANEUVER
    engine = None
    engine_gate = None
    cornered = False
    if maneuver is None:
        if sample is None:
            engine_gate = "no_sample"
        elif decision.action in {"fire", "knife"}:
            # Fire and knife ticks own the body, as they do for the landmark kite: no piece starts on them.
            engine_gate = "owned_by_" + decision.action
        else:
            engine = pilot.engine.decide(
                now, eye=sample.eye, yaw=sample.yaw, zombies=[t.position for t in sample.targets],
                cannot_engage=cannot_engage(sample, decision, distance, aim_error),
                hud_healthy=hud_healthy, busy=busy, last_walk=pilot.last_walk())
            engine_gate = pilot.engine.reason
            # A cornered bot, or one that must wait out a reversal dwell, starts no other piece on this tick either.
            cornered = engine_gate in ("cornered", "walk_dwell")
            if engine is not None:
                maneuver = engine.maneuver
    if maneuver is None and not cornered:
        maneuver = pilot.movement(decision, now, scene=scene, hud_healthy=hud_healthy, busy=busy)
    nominal = 0.0
    dispatched = False
    key = None
    if maneuver == "advance":
        key, nominal = "w", ADVANCE_PIECE_S
    elif maneuver == EMERGENCY_MANEUVER:
        key, nominal = EMERGENCY_KEY, EMERGENCY_PIECE_S
    elif maneuver:
        key, nominal = kite_piece(maneuver)
    if key is not None:
        dispatched = pilot.hold.begin(owner, key, nominal, now, allowed=allowed)
    if dispatched and maneuver is not None:
        pilot.last_walk_key = key
        pilot.last_walk_end = now + nominal
    # Provenance: an engine piece is recorded as engine_guided only when it was actually pressed.
    source = ENGINE_SOURCE if (engine is not None and dispatched) else None
    return {"movement": maneuver, "movement_dispatched": dispatched, "advance_gate": gate,
            "emergency_gate": emergency_gate, "engine_gate": engine_gate, "kite_source": source,
            "engine": engine_record(engine) if engine is not None else None}


def frame_inputs(reading, *, log_text: str):
    """``(scene_recognized, hud_fresh_and_healthy, bz_log_text)`` from the newest completed rendered reading.

    ``reading`` is ``SceneReader.latest()``: None when absent or older than the reader's bound, so a
    missing reading fails closed. Scenery is the same calibrated facade shape read from either the narrow
    calibrated region or the wide navigation cue (#289 take 2: the facade sat right of the narrow region in
    43 frames, and the wide cue found it with identical thresholds). A facade in neither region is no scene.
    HUD health requires a readable score on that same fresh frame. No zombie position or engine value enters here.
    """
    if reading is None:
        return False, False, log_text
    scene = reading.station.get("recognized") is True or reading.station_wide.get("recognized") is True
    healthy = reading.labels.get("visible_score") is not None
    return scene, healthy, log_text


def resupply_request(pilot, view, now: float, *, kar98k_owned: bool = False, kar98k_tries: int = 0,
                     may_have_debited: bool = False):
    """The walk-back decision for a non-spawn-room view when it asks for a trip, else None.

    The live view is ``playerbot_resupply.loadout_view``: its primaries come from confirmed purchases, so
    an unread HUD loadout never blocks a trip there. A bare HUD view with unread primaries still asks for
    nothing, and a Kar98k bought and confirmed at spawn counts as owned (#289 take 1: four wasted trips).
    """
    if view.primaries is None:
        if not kar98k_owned:
            return None
        view = dataclasses.replace(view, primaries=("kar98k",))
    decision = pilot.purchase_plan(view, now, kar98k_tries=kar98k_tries, may_have_debited=may_have_debited)
    if decision.action == "seek" and decision.target in ("kar98k", "carbine"):
        return decision
    return None


WALK_ACTIONS = {"a": "left", "d": "right", "s": "back", "w": "forward"}


def evidence_events(track, *, origin: float) -> list[Event]:
    """Grader events built from the live track: kite decisions, walking edges and separations.

    Times are milliseconds from ``origin`` on the same monotonic clock as the track.
    Separation comes from private samples and is evidence only, never a decision input.
    """
    events = []
    for index, entry in enumerate(track):
        if entry.get("reset") is True:
            continue
        source = f"track:{index}"
        now = entry.get("decision_at")
        t_ms = (now - origin) * 1000 if now is not None else None
        if (entry.get("movement_dispatched") and entry.get("movement") not in (None, "advance")
                and t_ms is not None):
            # An emergency piece and an engine-guided piece are their own kinds: the landmark kite witnesses (#289)
            # never read either. The engine kind keeps its provenance so the evidence can name the heading and gain.
            fields = {"maneuver": entry["movement"]}
            if entry["movement"] == EMERGENCY_MANEUVER:
                kind = "emergency_retreat"
            elif entry.get("kite_source") == ENGINE_SOURCE and entry.get("engine"):
                kind = "engine_kite"
                fields.update(kite_source=ENGINE_SOURCE, heading_deg=entry["engine"]["heading_deg"],
                              gain_units=entry["engine"]["gain_units"], trigger=entry["engine"]["trigger"])
            else:
                kind = "kite"
            events.append(Event(t_ms, kind, fields, source))
        sample = entry.get("sample")
        if sample and t_ms is not None:
            eye = tuple(sample["eye"])
            for target in sample.get("targets", []):
                distance = math.dist(tuple(target["position"]), eye)
                events.append(Event(t_ms, "separation",
                                    {"entity": target["entity"], "distance": distance, "alive": True},
                                    source))
        for record in (*entry.get("input", ()), *entry.get("movement_input", ())):
            when, action, detail = record
            if action in {"key_down", "key_up"} and detail in WALK_ACTIONS:
                events.append(Event((when - origin) * 1000, "input",
                                    {"action": WALK_ACTIONS[detail],
                                     "edge": "down" if action == "key_down" else "up"}, source))
    return sorted(events, key=lambda e: e.t_ms)
