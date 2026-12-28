"""Private, versioned observations from the leased WaW test build.

Neither this module nor its samples are part of the Player/pilot frame port.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
from pathlib import Path
import re
import threading
import time

from waw_harness.bridge import COMBAT_COMMAND, BridgeError

PROBE_VERSION = 3
CONTROLLER_VERSION = 13
GUIDANCE_VERSIONS = ((1, 1), (2, 2), (3, 2), (3, 3), (4, 3), (5, 3), (6, 3), (7, 3), (8, 3), (9, 3), (10, 3), (11, 3), (12, 3), (13, 3))
FRESH_S = .5
MAX_TARGETS = 8
COMBAT_EVIDENCE_EVENTS = frozenset({"COMBAT_SHOT", "COMBAT_SHOT_TARGET", "COMBAT_SCORE", "COMBAT_RELOAD_START", "COMBAT_VITALS"})
# v4: a reload tap issued just after a shot can be dropped by the engine, and a
# fixed 2 s cooldown then leaves an empty clip while a zombie closes. The retry
# window is bounded and evidence-based instead: re-arm as soon as a fresh sample
# shows the clip restored, otherwise allow one more tap after RELOAD_RETRY_S.
RELOAD_RETRY_S = .6
IDLE_RELOAD_S = 2.0
# v10 (#289 take 3): one reload per dry clip. Take 3 pressed r 25 times for 6 completions: in the four dry bursts with a
# recorded restore, the clip came back 2.87, 2.98, 2.86 and 3.93 s after the first press, and v9 re-pressed every
# 0.6-0.7 s meanwhile (21 dry presses for 4 reloads). A reload stays pending until the clip is restored or this window
# passes without a restore, so a dropped first press is still retried, once per window, and never sooner.
RELOAD_PENDING_S = 4.0
# v4: a round is only spent when the current aim solution can plausibly land.
# The per-acquisition error is fixed, so this bounds the useful engagement
# distance instead of emptying a clip into a zombie 800 units away. Measured
# on the #260 final guard take, 30 of 58 dispatched rounds were beyond 640
# units at a 40+ unit miss; a 10 unit bound starved the take to 8 rounds, so
# the bound sits where it removes that waste and keeps mid-range fire.
FIRE_MISS_UNITS = 20.0
# v8 (#289 round 3, grading-only evidence, 29 Kar98k shots): a shot whose pre-shot lateral error was under 5
# units hit 6 of 7 times; none of 9 shots at 5-10 units hit. The rifle therefore gets its own 5 unit gate.
# The pistol keeps FIRE_MISS_UNITS. One take, so the constant is a measured starting point to re-check live.
RIFLE_FIRE_MISS_UNITS = 5.0
RIFLE_WEAPONS = frozenset({"kar98k"})
# Close knife (v5): the existing 64-unit knife range, and a lateral-offset cone
# (distance x sin(aim error)) instead of the 1.5 degree firing gate. Policy
# constants, not measured melee geometry: the live take must confirm them.
KNIFE_RANGE_UNITS = 64
KNIFE_LATERAL_UNITS = 24.0
# The knife is a frontal arc: a zombie behind the view never counts, however close.
KNIFE_ARC_DEG = 60.0
KNIFE_COOLDOWN_S = .75
# Natural close knife (v7, #319 take 4): in early rounds a zombie inside the hold radius and closing is held (no fire)
# until it reaches knife range, then knifed. Crowding, later rounds and an over-long hold all fall back to fire.
KNIFE_HOLD_ROUNDS = (1, 2)
KNIFE_HOLD_RADIUS_UNITS = 120.0
KNIFE_HOLD_MAX_S = 3.0
KNIFE_CLOSING_UNITS = 1.0
CLOSING_WINDOW_S = .6
CLOSING_MIN_SPAN_S = .2
# v13 (#289 take 19): the camera realises a look about two samples late. Take 19 round 2 issued a look on 195 of its 353
# look ticks while the previous look was still in flight (take 18: 703 of 1205; take 5 on the v10 stack: 270 of 503), so
# the same error was steered twice and the camera overshot into a limit cycle the 5-unit rifle gate rarely caught. A new
# look waits until the last one has landed (commanded yaw and pitch realised within LOOK_LANDED_DEG) or LOOK_SETTLE_S passes.
LOOK_SETTLE_S = .35
LOOK_LANDED_DEG = .5


def fire_miss_units(weapon, controller_version):
    """Lateral-error bound for a fire decision. Only controller v8 and later gate rifles separately."""
    if controller_version >= 8 and weapon in RIFLE_WEAPONS:
        return RIFLE_FIRE_MISS_UNITS
    return FIRE_MISS_UNITS


def _int(fields, key, lo, hi):
    value = fields[key]
    if not re.fullmatch(r"-?[0-9]{1,10}", value):
        raise ValueError(f"Malformed {key}")
    number = int(value)
    if not lo <= number <= hi:
        raise ValueError(f"Out of range {key}")
    return number


def _vec(fields, key, *, limit=100000):
    parts = fields[key].split(",")
    if len(parts) != 3:
        raise ValueError("Malformed vector")
    return tuple(_int({"v": part}, "v", -limit, limit) for part in parts)


@dataclass(frozen=True)
class ZombieTarget:
    entity: int
    position: tuple[int, int, int]


@dataclass(frozen=True)
class CombatSample:
    seq: int
    epoch: int
    generation: int
    engine_ms: int
    started: float
    ended: float
    eye: tuple[int, int, int]
    yaw: float
    pitch: float
    weapon: str
    clip: int
    stock: int
    targets: tuple[ZombieTarget, ...]
    weapon_busy: bool = False
    ack_offset: int | None = None

    @classmethod
    def from_reply(cls, reply, *, started, ended, epoch, generation, cursor):
        try:
            if (not math.isfinite(started) or not math.isfinite(ended)
                    or not 0 <= ended-started <= FRESH_S
                    or reply.cmd != COMBAT_COMMAND or not reply.ok or reply.presses != 1
                    or reply.ack.epoch != epoch or reply.ack.offset < cursor
                    or not reply.ack.matches("BZT", "ACK", seq=str(reply.seq), nonce=reply.nonce,
                                             cmd="probe", kind="combat_sample")):
                raise ValueError("Uncorrelated combat acknowledgement")
            probes = reply.probes
            if not 1 <= len(probes) <= MAX_TARGETS+1:
                raise ValueError("Unbounded combat reply")
            for event in probes:
                if (event.epoch != epoch or not cursor <= event.offset < reply.ack.offset
                        or not event.matches("BZT", "PROBE", seq=str(reply.seq))):
                    raise ValueError("Uncorrelated combat observation")
            if len({e.offset for e in probes}) != len(probes):
                raise ValueError("Duplicate combat observation")
            fields = probes[-1].fields
            if (fields.get("kind") != "combat_sample" or fields.get("version") != str(PROBE_VERSION)
                    or fields.get("solo") != "1" or fields.get("alive") != "1"):
                raise ValueError("Not a live Solo combat sample")
            engine_ms = _int(fields, "t", 0, 2147483647)
            if not 0 <= _int(reply.ack.fields, "t", 0, 2147483647)-engine_ms <= 50:
                raise ValueError("Combat observation and ACK disagree")
            if _int(fields, "count", 0, MAX_TARGETS) != len(probes)-1:
                raise ValueError("Incomplete target sample")
            targets = []
            for event in probes[:-1]:
                target = event.fields
                if (target.get("kind") != "combat_target" or target.get("visible") != "1"
                        or target.get("t") != str(engine_ms)):
                    raise ValueError("Occluded or uncorrelated target")
                targets.append(ZombieTarget(_int(target, "id", 0, 2047), _vec(target, "target")))
            if len({t.entity for t in targets}) != len(targets):
                raise ValueError("Duplicate target entity")
            weapon = fields["weapon"]
            if not re.fullmatch(r"[a-zA-Z0-9_]{1,80}", weapon):
                raise ValueError("Malformed held weapon")
            return cls(reply.seq, epoch, generation, engine_ms, started, ended, _vec(fields, "eye"),
                       _int(fields, "yaw_cdeg", -36000, 36000)/100,
                       _int(fields, "pitch_cdeg", -18000, 18000)/100, weapon,
                       _int(fields, "clip", -1, 1000), _int(fields, "stock", -1, 10000),
                       tuple(targets), bool(_int(fields, "combat_busy", 0, 1)), reply.ack.offset)
        except (KeyError, TypeError, AttributeError) as exc:
            raise ValueError("Malformed combat reply") from exc


def sample_game(ctx, *, clock=time.monotonic):
    """One bounded request, called only between gameplay dispatches.

    The caller owns the prefix and input and serializes this with observer
    traffic. No retries, Escape, refocus or acquisition of combat controls here.
    """
    if not ctx.session.owns_prefix or not ctx.input.is_focused(ctx.window):
        return None
    started = clock()
    ctx.tail.poll()
    generation, epoch, cursor = ctx.tail.generation, ctx.tail.epoch, ctx.tail.cursor()
    try:
        reply = ctx.bridge.send(COMBAT_COMMAND, owner="combat", timeout_s=.26, max_presses=1,
                                press_key=lambda key: ctx.input.press(key, .04))
        ended = clock()
        if (not ctx.session.owns_prefix or not ctx.input.is_focused(ctx.window)
                or ctx.tail.generation != generation or ctx.tail.epoch != epoch):
            return None
        return CombatSample.from_reply(reply, started=started, ended=ended,
                                       generation=generation, epoch=epoch, cursor=cursor)
    except (BridgeError, ValueError):
        return None


@dataclass(frozen=True)
class AimSettings:
    reaction_delay_ms: int = 250
    aim_error_sd_deg: float = 1.25
    seed: int = 0

    def __post_init__(self):
        if (type(self.reaction_delay_ms) is not int or not 0 <= self.reaction_delay_ms <= 3000
                or type(self.aim_error_sd_deg) not in (int, float)
                or not math.isfinite(self.aim_error_sd_deg) or not 0 <= self.aim_error_sd_deg <= 20
                or type(self.seed) is not int):
            raise ValueError("Invalid game combat settings")

    def provenance(self, calibration_digest, *, controller_version=CONTROLLER_VERSION,
                   probe_version=PROBE_VERSION):
        if (type(controller_version) is not int or type(probe_version) is not int
                or (controller_version, probe_version) not in GUIDANCE_VERSIONS):
            raise ValueError("Unsupported guided game provenance version")
        return {"aim_source": "engine_guided", "reaction_delay_ms": self.reaction_delay_ms,
                "aim_error_sd_deg": self.aim_error_sd_deg, "error_distribution": "independent_normal_per_acquisition",
                "seed": self.seed, "combat_controller_version": controller_version, "combat_probe_version": probe_version,
                "calibration_digest": calibration_digest}


@dataclass(frozen=True)
class CombatDecision:
    action: str = "wait"
    look: tuple[int, int] = (0, 0)
    entity: int | None = None
    reaction_ms: float | None = None
    angular_error_deg: float | None = None


class CombatPolicy:
    """Pure local game decision; consumes no frames or route geometry."""

    def __init__(self, settings, axes, *, controller_version=CONTROLLER_VERSION):
        import random
        if controller_version not in (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13):
            raise ValueError("Unsupported private game controller version")
        self.controller_version = controller_version
        self.max_clip = {}
        self.settings = settings
        self.random = random.Random(settings.seed)
        self.axes = tuple(axes[name] for name in ("yaw", "pitch"))
        for axis in self.axes:
            rate = axis["small_step_median"]
            if (not math.isfinite(rate) or rate == 0
                    or axis["max_count_supported"] not in (64, 256, 512)):
                raise ValueError("Invalid signed camera calibration")
        # The camera moves in whole counts: the largest single-count step bounds how far it can land from a target point.
        self.aim_quantum_deg = max(abs(axis["small_step_median"]) for axis in self.axes)
        self.last_identity = None
        self.last_engine_ms = None
        self.target = None
        self.acquired = None
        self.error = (0., 0.)
        self.next_action = 0.
        self.reload_at = None
        self.reload_clip = None
        self.reload_weapon = None
        # v7 natural close knife: round from ROUND_START (set by the caller), per-target hold start and spend,
        # and the last distance per target for the closing test.
        self.round_number = None
        self.hold_started = {}
        self.last_distance = {}  # entity -> [(t, distance)] over CLOSING_WINDOW_S
        self.last_hold = False
        # v13: (time, yaw, pitch, commanded yaw, commanded pitch) of the last look, until it has landed.
        self.look_flight = None

    @classmethod
    def calibrated(cls, settings, root, effective):
        from waw_harness.playerbot_calibration import load_latest
        from waw_harness.playerbot_recorder import digest
        path, record = load_latest(root, effective)
        return cls(settings, record["measurements"]["axes"]), settings.provenance(digest(path))

    def reset(self):
        self.target = self.acquired = None
        # v10: a reload in flight belongs to the weapon, not to the target. A target lost for one sample must not
        # forget it, or the next dry tick presses r again (#289 take 3). Only a new epoch or generation clears it.
        if self.controller_version < 10:
            self.reload_at = None

    @staticmethod
    def wrap(angle):
        return (angle + 180) % 360 - 180

    def _in_knife_cone(self, sample, other):
        off = pose_error(other.position, sample.eye, sample.yaw, sample.pitch)
        if off is None:
            return False
        angle = math.hypot(*off)
        return (angle <= KNIFE_ARC_DEG
                and math.dist(other.position, sample.eye) * math.sin(math.radians(angle)) <= KNIFE_LATERAL_UNITS)

    def _nearest_threat(self, sample, target):
        """v7: switch to the nearest zombie in the hold radius when the tracked one is outside it, or to a closer
        zombie inside knife range and the frontal arc. Reaction and aim error restart for the new target."""
        tracked = math.dist(target.position, sample.eye)
        if tracked <= KNIFE_HOLD_RADIUS_UNITS and tracked <= KNIFE_RANGE_UNITS:
            return target
        near = [(math.dist(other.position, sample.eye), other.entity, other) for other in sample.targets
                if other.entity != target.entity and math.dist(other.position, sample.eye) <= KNIFE_HOLD_RADIUS_UNITS]
        if not near:
            return target
        near.sort(key=lambda row: (row[0], row[1]))
        chosen = None
        if tracked > KNIFE_HOLD_RADIUS_UNITS:
            chosen = near[0][2]
        elif tracked > KNIFE_RANGE_UNITS:
            in_range = [row for row in near if row[0] <= KNIFE_RANGE_UNITS and self._in_knife_cone(sample, row[2])]
            chosen = in_range[0][2] if in_range else None
        if chosen is None:
            return target
        self.target = chosen.entity
        self.acquired = sample.ended
        self.error = tuple(self.random.gauss(0, self.settings.aim_error_sd_deg) for _ in range(2))
        return chosen

    def _closing(self, entity, distance, now):
        """Whether the tracked zombie is closing: over the last 0.6 s, at least 0.2 s of samples, nearer by > 1 unit."""
        history = self.last_distance.setdefault(entity, [])
        history.append((now, distance))
        while history and now - history[0][0] > CLOSING_WINDOW_S:
            history.pop(0)
        oldest_at, oldest = history[0]
        return now - oldest_at >= CLOSING_MIN_SPAN_S and distance < oldest - KNIFE_CLOSING_UNITS

    def _hold_for_knife(self, sample, target, distance, now, closing):
        """v7: hold fire while a lone, closing zombie in the hold radius comes into knife range (early rounds only)."""
        if self.round_number not in KNIFE_HOLD_ROUNDS or sample.clip <= 0:
            return False
        if not (KNIFE_RANGE_UNITS < distance <= KNIFE_HOLD_RADIUS_UNITS) or not closing:
            return False
        if sum(1 for other in sample.targets
               if math.dist(other.position, sample.eye) <= KNIFE_HOLD_RADIUS_UNITS) != 1:
            return False  # crowding: more than one zombie inside the hold radius
        started = self.hold_started.setdefault(target.entity, now)
        return now - started <= KNIFE_HOLD_MAX_S

    def _reload_pending(self):
        """v10: a reload press is still in flight, so no further ``r`` press is issued until it lands or times out."""
        return self.controller_version >= 10 and self.reload_at is not None

    def _look_in_flight(self, sample, now):
        """v13: whether the last look is still landing. It is in flight until the camera has realised its commanded
        yaw and pitch (within LOOK_LANDED_DEG) or LOOK_SETTLE_S has passed; a look that has landed clears the flight."""
        if self.look_flight is None:
            return False
        started, yaw_at, pitch_at, yaw_cmd, pitch_cmd = self.look_flight
        if now - started > LOOK_SETTLE_S:
            self.look_flight = None
            return False
        pending_yaw = yaw_cmd - self.wrap(sample.yaw - yaw_at)
        pending_pitch = pitch_cmd - (sample.pitch - pitch_at)
        if abs(pending_yaw) <= LOOK_LANDED_DEG and abs(pending_pitch) <= LOOK_LANDED_DEG:
            self.look_flight = None
            return False
        return True

    def _reload_evidence(self, sample, now):
        """Re-arm a pending reload from the observed clip, not a blind timer."""
        if self.controller_version < 4 or self.reload_at is None:
            return
        if sample.weapon != self.reload_weapon or sample.clip > self.reload_clip:
            # The transfer landed (or the held weapon changed): act immediately.
            self.next_action = min(self.next_action, now)
            self.reload_at = None
        elif now - self.reload_at >= (RELOAD_PENDING_S if self.controller_version >= 10 else RELOAD_RETRY_S):
            # A dropped tap is retried once the bounded retry window elapses.
            self.reload_at = None

    def decide(self, sample, *, now, enabled):
        if (not enabled or sample is None or not math.isfinite(now)
                or not sample.started <= sample.ended <= now <= sample.started + FRESH_S):
            self.reset()
            return CombatDecision()
        identity = (sample.generation, sample.epoch, sample.seq)
        if self.last_identity is not None:
            if (identity[:2] != self.last_identity[:2]
                    or identity[2] <= self.last_identity[2]
                    or sample.engine_ms <= self.last_engine_ms):
                self.reset()
                if identity[:2] != self.last_identity[:2]:
                    self.reload_at = None
                if identity[:2] > self.last_identity[:2]:
                    self.max_clip.clear()
                    self.last_identity = identity
                    self.last_engine_ms = sample.engine_ms
                return CombatDecision()
        self.last_identity = identity
        self.last_engine_ms = sample.engine_ms
        if self.controller_version >= 3 and sample.clip >= 0:
            self.max_clip[sample.weapon] = max(sample.clip, self.max_clip.get(sample.weapon, 0))
        self._reload_evidence(sample, now)
        if not sample.targets:
            self.reset()
            if (self.controller_version >= 3 and not sample.weapon_busy and sample.stock > 0
                    and (sample.clip == 0 or 0 < sample.clip <= self.max_clip.get(sample.weapon, 0) - 2)
                    and now >= self.next_action and not self._reload_pending()):
                self.next_action = now + IDLE_RELOAD_S
                if self.controller_version >= 4:
                    self.reload_at, self.reload_clip = now, sample.clip
                    self.reload_weapon = sample.weapon
                return CombatDecision("reload")
            return CombatDecision()
        targets = {target.entity: target for target in sample.targets}
        target = targets.get(self.target)
        if target is None:
            target = min(sample.targets, key=lambda t: (math.dist(t.position, sample.eye), t.entity))
            self.target = target.entity
            self.acquired = sample.ended
            self.error = tuple(self.random.gauss(0, self.settings.aim_error_sd_deg) for _ in range(2))
        elif self.controller_version >= 7:
            target = self._nearest_threat(sample, target)
        distance = math.dist(target.position, sample.eye)
        # v7: the closing history starts at acquisition, so the first sample after the reaction delay can judge it.
        closing = self._closing(target.entity, distance, now) if self.controller_version >= 7 else False
        age = (now-self.acquired)*1000
        if age < self.settings.reaction_delay_ms:
            return CombatDecision(entity=target.entity)
        if self.controller_version < 4 and now < self.next_action:
            return CombatDecision(entity=target.entity)
        offset = pose_error(target.position, sample.eye, sample.yaw, sample.pitch)
        if offset is None:
            self.reset()
            return CombatDecision()
        yaw, pitch = offset
        errors = (self.wrap(yaw + self.error[0]), pitch + self.error[1])
        angular_error = math.hypot(yaw, pitch)
        self.last_hold = False
        if (self.controller_version >= 5 and distance <= KNIFE_RANGE_UNITS
                and not sample.weapon_busy and now >= self.next_action
                and math.hypot(*errors) <= KNIFE_ARC_DEG
                and distance * math.sin(math.radians(math.hypot(*errors))) <= KNIFE_LATERAL_UNITS):
            # Inside the close cone the knife does not wait for the firing-grade
            # aim solution: a zombie circling at 30 units never settles inside 1.5 degrees.
            self.next_action = now + KNIFE_COOLDOWN_S
            return CombatDecision("knife", (0, 0), target.entity, age, angular_error)
        # v9 (#289 take 2r): a dry rifle reloads now. The v4 reload sat behind the 1.5 degree aim gate below, so a
        # 30 degree slew to a new zombie 80 units out held the reload for 3.15 s while the zombie closed. A reload
        # needs no aim, and the look branch below keeps tracking the acquisition while the reload runs.
        if (self.controller_version >= 9 and sample.clip == 0 and sample.stock > 0
                and not sample.weapon_busy and now >= self.next_action and not self._reload_pending()):
            self.next_action = now + RELOAD_RETRY_S
            self.reload_at, self.reload_clip = now, sample.clip
            self.reload_weapon = sample.weapon
            return CombatDecision("reload", (0, 0), target.entity, age, angular_error)
        # v6 (#289 take 1): the fire gate tests the raw angle, the look gate the noisy one. Between them a
        # 1.6 degree raw error at 1370 units sat in a dead band (139 waits, zero shots). When the fire gate
        # refuses, steer the raw error instead of stopping inside the noisy tolerance.
        miss_units = fire_miss_units(sample.weapon, self.controller_version)
        refused = (self.controller_version >= 6 and sample.clip > 0
                   and distance * math.radians(angular_error) > miss_units)
        # v11 (#289 take 6): steer to the noisy aim point only while that point is itself inside the fire gate. v10
        # steered to it at range too: the gate refused it, the raw steer then moved the camera back off the noise,
        # and the two steers alternated forever (0 shots in 160 s). A noisy point the gate refuses is not aimed at.
        # One look count of margin: the camera lands within a count of the noisy point, and a point at the gate's edge would
        # otherwise land outside it and cycle again (seed 154 at 100 units, 4.92 units + a 0.14 unit count residual).
        noisy_landable = (self.controller_version < 11
                          or distance * math.radians(math.hypot(*self.error) + self.aim_quantum_deg) <= miss_units)
        aim_offset = errors if noisy_landable else (yaw, pitch)
        if math.hypot(*aim_offset) > 1.5 or refused:
            if self.controller_version >= 13 and self._look_in_flight(sample, now):
                # v13: the last look has not landed yet; steering the same error again would double count it.
                return CombatDecision(entity=target.entity)
            steer = aim_offset if math.hypot(*aim_offset) > 1.5 else (yaw, pitch)
            # v11 and older asked for at most 4 degrees per sample (a turn cap in disguise). v12 (#289 take 7) asks for
            # the whole error: the shared motion envelope owns the turn speed and brakes onto the target. From v4 the
            # camera keeps tracking the acquisition while a reload is pending.
            scale = 1 if self.controller_version >= 12 else min(1, 4/max(math.hypot(*steer), .01))
            counts = tuple(max(-axis["max_count_supported"], min(axis["max_count_supported"],
                               round(error*scale/axis["small_step_median"])))
                           for axis, error in zip(self.axes, steer))
            if self.controller_version >= 13:
                self.look_flight = (now, sample.yaw, sample.pitch,
                                    counts[0] * self.axes[0]["small_step_median"],
                                    counts[1] * self.axes[1]["small_step_median"])
            return CombatDecision("look", counts, target.entity, age, angular_error)
        if self.controller_version >= 2 and sample.weapon_busy:
            return CombatDecision(entity=target.entity)
        if now < self.next_action:
            return CombatDecision(entity=target.entity)
        if self.controller_version >= 7 and self._hold_for_knife(sample, target, distance, now, closing):
            self.last_hold = True
            return CombatDecision(entity=target.entity)
        if math.dist(target.position, sample.eye) <= 64:
            action, cooldown = "knife", .75
        elif sample.clip > 0:
            if (self.controller_version >= 4
                    and math.dist(target.position, sample.eye) * math.radians(angular_error) > miss_units):
                # Keep tracking the acquisition, but do not spend a round the
                # current aim solution cannot land at this distance.
                return CombatDecision(entity=target.entity)
            action, cooldown = "fire", .16
        elif sample.clip == 0 and sample.stock > 0:
            if self._reload_pending():
                return CombatDecision(entity=target.entity)
            action, cooldown = "reload", RELOAD_RETRY_S if self.controller_version >= 4 else 2.0
        else:
            return CombatDecision(entity=target.entity)
        self.next_action = now + cooldown
        if action == "reload" and self.controller_version >= 4:
            self.reload_at, self.reload_clip = now, sample.clip
            self.reload_weapon = sample.weapon
        return CombatDecision(action, (0, 0), target.entity, age, angular_error)


def dispatch_combat(owner, decision, *, allowed, sleep=time.sleep, pace_look=False):
    """Dispatch a bounded game action using only the caller's leased input owner.

    Never retain an acquisition across sample/observer/phase boundaries.
    The gate is checked again after acquisition; every down has a finally-up.
    """
    if decision.action == "wait" or not allowed():
        return False
    if decision.action == "look":
        if pace_look:
            from waw_harness.playerbot_motion import paced_look
            return any(paced_look(owner, decision.look, allowed=allowed, sleep=sleep))
        owner.move_relative(*decision.look)
        return True
    if decision.action == "fire":
        down, up, control = owner.button_down, owner.button_up, 1
    elif decision.action in {"knife", "reload"}:
        down, up = owner.key_down, owner.key_up
        control = {"knife": "v", "reload": "r"}[decision.action]
    else:
        raise ValueError("Unknown game combat decision")
    # The release deadline cannot depend on a responsive game bridge, the
    # caller's gate or even the driver thread finishing its bounded sleep.
    # An acquisition still in flight at expiry is ambiguous: neutralize
    # immediately, retry once it settles and fail the diagnostic.
    from waw_harness.input import InputError

    finished = threading.Event()
    acquired = threading.Event()
    expired = threading.Event()
    ambiguous = threading.Event()
    release_errors = []

    def watch():
        if finished.wait(.06):
            return
        expired.set()
        if not acquired.is_set():
            ambiguous.set()
        try:
            up(control)
        except BaseException as exc:
            release_errors.append(exc)

    watchdog = threading.Thread(target=watch, name="playerbot-combat-release", daemon=True)
    watchdog.start()
    try:
        down(control)
        acquired.set()
        if expired.is_set():
            return False
        if not allowed() or expired.is_set():
            return False
        sleep(.06)
        return True
    finally:
        finished.set()
        watchdog.join()
        if not expired.is_set() or ambiguous.is_set() or release_errors:
            up(control)
        if ambiguous.is_set():
            raise InputError("Game input acquisition exceeded its release deadline")
        if release_errors:
            raise InputError("Independent game input release failed") from release_errors[0]


def replay_decisions(track, settings, axes, *, controller_version=CONTROLLER_VERSION):
    """Recompute the private controller decisions without game or frame access."""
    from dataclasses import asdict
    import json
    controller = CombatPolicy(settings, axes, controller_version=controller_version)
    for record in track:
        if record.get("reset") is True:
            controller.reset()
            continue
        source = record["sample"]
        if source is None:
            sample = None
        else:
            fields = dict(source)
            fields["eye"] = tuple(fields["eye"])
            fields["targets"] = tuple(ZombieTarget(t["entity"], tuple(t["position"])) for t in fields["targets"])
            sample = CombatSample(**fields)
        expected = controller.decide(sample, now=record["decision_at"], enabled=record["enabled"])
        if json.dumps(asdict(expected), sort_keys=True) != json.dumps(record["decision"], sort_keys=True):
            raise ValueError("Private combat policy replay mismatch")


@dataclass(frozen=True)
class GuidedCombatConfig:
    """Trusted restricted-runner opt-in, never a PlayerPort capability."""
    calibration_root: Path
    settings: AimSettings = AimSettings()

    def provenance(self, dist_test_dir):
        from waw_harness.playerbot_calibration import latest_for_test_build
        from waw_harness.playerbot_recorder import digest, read_json

        candidate = latest_for_test_build(self.calibration_root, read_json(dist_test_dir / "manifest.json"))
        return self.settings.provenance(digest(candidate))


class GuidedGameCombat:
    """Private PlayerPort adapter for the leased test game and calibrated input.

    This is deliberately not a background actor. Each bounded tick is called
    under the port's serialization lock, with the existing dispatch watchdog.
    Neither the decision nor the private trace is returned to the visual route.
    """

    def __init__(self, ctx, policy, *, clock=time.monotonic, survival=None, survival_inputs=None):
        if policy is not None and ctx.input.motion is None:
            raise ValueError("Guided gameplay requires the shared calibrated motion owner")
        self.ctx = ctx
        self.policy = policy
        self.clock = clock
        self.track = []
        self.pending = None
        # Survival mode (#289): a pilot that adds bounded kiting to the same tick, and the
        # caller's (scenery, HUD freshness, BZ log text) inputs. Absent, the tick is unchanged.
        self.survival = survival
        self.survival_inputs = survival_inputs
        # v7 natural close knife: the round comes from the match's ROUND_START log lines (#289 RoundLull evidence).
        self.round_cursor = 0

    @classmethod
    def deferred(cls, ctx, configuration, guidance):
        """Frontend boots in menus; bind exact calibration after real Solo spawn."""
        adapter = cls(ctx, None)
        adapter.pending = (configuration.settings, configuration.calibration_root, guidance["calibration_digest"])
        return adapter

    def prepare(self):
        if self.policy is None:
            settings, root, expected = self.pending
            self.policy = self.calibrated(self.ctx, settings, root, expected_digest=expected).policy
            self.pending = None

    @classmethod
    def calibrated(cls, ctx, settings, root, *, expected_digest):
        from waw_harness.playerbot_calibration import effective_settings, load_latest
        from waw_harness.playerbot_motion import MotionEnvelope
        from waw_harness.playerbot_recorder import digest

        path, record = load_latest(root, effective_settings(ctx))
        if digest(path) != expected_digest:
            raise ValueError("In-game calibration differs from launch selection")
        policy = CombatPolicy(settings, record["measurements"]["axes"])
        envelope = MotionEnvelope.from_calibration(record)
        if ctx.input.motion is None:
            ctx.input.motion = envelope
        elif ctx.input.motion.scales != envelope.scales:
            raise ValueError("Shared motion owner does not match measured calibration")
        return cls(ctx, policy)

    def reset(self):
        if self.policy is not None:
            self.policy.reset()
        if self.survival is not None:
            # A piece pressed on a tick is lifted here, whatever took over the loop (#289 take 7 hold model).
            self.survival.hold.release()
        if self.track and not self.track[-1].get("reset"):
            self.track.append({"reset": True, "decision_at": self.clock()})

    def _observe_rounds(self):
        tail = getattr(self.ctx, "tail", None)
        if tail is None:
            return
        tail.poll()
        for event in tail.events_since(self.round_cursor, family="BZ_EVENT", event_type="ROUND_START"):
            number = str(event.fields.get("round", ""))
            if number.isdigit():
                self.policy.round_number = int(number)
        self.round_cursor = tail.cursor()

    def tick(self, allowed):
        from dataclasses import asdict

        if not allowed():
            self.reset()
            return
        self.prepare()
        if not allowed() or self.ctx.input.motion is None:
            self.reset()
            return
        self._observe_rounds()
        sample = sample_game(self.ctx, clock=self.clock)
        now = self.clock()
        enabled = allowed()
        decision = self.policy.decide(sample, now=now, enabled=enabled)
        entry = {"sample": asdict(sample) if sample else None,
                 "decision": asdict(decision), "decision_at": now,
                 "enabled": enabled, "owner": "engine_guided",
                 "round": self.policy.round_number, "knife_hold": self.policy.last_hold}
        self.track.append(entry)
        first = len(self.ctx.input.log)
        motion_first = len(self.ctx.input.motion.events)

        def fresh():
            return (allowed() and sample is not None
                    and sample.ended <= self.clock() <= sample.started + FRESH_S)

        try:
            entry["dispatched"] = dispatch_combat(self.ctx.input, decision, allowed=fresh, pace_look=True)
        except Exception as exc:
            entry["dispatch_error"] = str(exc)
            self.reset()
            raise
        finally:
            entry["input"] = self.ctx.input.log[first:]
            entry["motion_events"] = self.ctx.input.motion.events[motion_first:]
        if self.survival is not None and self.survival_inputs is not None:
            from waw_harness.playerbot_survival_mode import survival_tick
            movement_first = len(self.ctx.input.log)
            try:
                entry.update(survival_tick(self.survival, sample=sample, decision=decision, now=now,
                                           inputs=self.survival_inputs(), owner=self.ctx.input,
                                           allowed=allowed,
                                           busy=bool(self.ctx.input.held or self.ctx.input.held_buttons)))
            except BaseException:
                self.survival.hold.release()
                raise
            entry["movement_input"] = self.ctx.input.log[movement_first:]


def pose_error(target, eye, yaw, pitch):
    """Signed observation-space yaw/pitch difference, not calibration counts."""
    x, y, z = (a-b for a,b in zip(target, eye))
    if x == y == z == 0:
        return None
    return (CombatPolicy.wrap(math.degrees(math.atan2(y, x)) - yaw),
            -math.degrees(math.atan2(z, math.hypot(x, y))) - pitch)


def shot_notification_error(shot, targets, entity):
    """Measure native notification-tick pose, distinguishing dead targets.

    This is not sub-tick ballistic telemetry. A defined corpse can be
    observed at the event tick, but it is not a live pre-impact pose.
    Missing or ambiguous notification payloads remain unmeasured.
    """
    if entity is None or not shot.get("shot"):
        return None, None
    matched = [target for target in targets
               if all(target.get(key) == shot.get(key) for key in ("epoch", "t", "shot"))
               and target.get("id") == str(entity)]
    if len(matched) != 1:
        return None, None
    try:
        eye = tuple(v/100 for v in _vec(shot, "eye_cu", limit=10000000))
        target = tuple(v/100 for v in _vec(matched[0], "target_cu", limit=10000000))
        yaw = _int(shot, "yaw_cdeg", -36000, 36000) / 100
        pitch = _int(shot, "pitch_cdeg", -18000, 18000) / 100
        alive = bool(_int(matched[0], "alive", 0, 1)) if "alive" in matched[0] else None
        offset = pose_error(target, eye, yaw, pitch)
        return (math.hypot(*offset), alive) if offset is not None else (None, None)
    except (KeyError, ValueError, TypeError, AttributeError):
        return None, None


def summarize_combat(track, events, *, console_text=""):
    """Summarize private game observations, never infer hits from input requests.

    A shot is matched only inside the next witnessed engine-time bracket for
    the same map epoch and weapon. Native notification pose and preceding probe error are distinct metrics.
    """
    from statistics import median

    # The engine console's effective dvar dump is evidence of the server clock
    # resolution, not the host probe interval or the shot correlation window.
    rates = {int(value) for value in re.findall(
        r'^[ \t]*(?:dvar set )?sv_fps "?([0-9]{1,5})"?[ \t\r]*$', console_text, re.MULTILINE)}
    rate = next(iter(rates)) if len(rates) == 1 else 0
    tick_period = 1000 / rate if rate > 0 else None

    shots = [e for e in events if e["event_type"] == "COMBAT_SHOT"]
    scores = [e for e in events if e["event_type"] == "COMBAT_SCORE"]
    targets = [e for e in events if e["event_type"] == "COMBAT_SHOT_TARGET"]
    native_reloads = [e for e in events if e["event_type"] == "COMBAT_RELOAD_START"]
    actions = [r["decision"] for r in track if r.get("dispatched")]
    samples = [r["sample"] for r in track if r.get("sample")]
    shot_age, sample_age, sample_age_upper, error, pre_shot_error, shot_brackets = [], [], [], [], [], []
    first_responses = {}
    completed_reloads = 0
    pending = None
    for index, entry in enumerate(track):
        sample = entry.get("sample")
        if sample is None:
            pending = None
            continue
        if pending:
            if (sample["epoch"], sample["weapon"]) != (pending["epoch"], pending["weapon"]):
                pending = None
            elif sample["clip"] > pending["clip"] and sample["stock"] < pending["stock"]:
                completed_reloads += 1
                pending = None
        if not entry.get("dispatched"):
            continue
        decision = entry["decision"]
        if (decision["action"] in {"look", "fire", "knife"} and decision["reaction_ms"] is not None
                and entry.get("input")):
            acquired = entry["decision_at"] - decision["reaction_ms"] / 1000
            key = (sample["epoch"], sample.get("generation"), decision.get("entity"), round(acquired, 6))
            first_responses.setdefault(key, (entry["input"][0][0] - acquired) * 1000)
        if decision["action"] == "reload":
            pending = sample
        elif decision["action"] == "fire" and index + 1 < len(track):
            # The native shot notification can be one engine tick later
            # than the next poll. Close the observation bracket at the next
            # action, identity change, or bounded 150ms shot window.
            after = None
            for later in track[index + 1:]:
                following = later.get("sample")
                if following is None:
                    # A route-phase reset revokes new commands, not a shot
                    # already dispatched. Seek the next correlated sample;
                    # the engine-time window still bounds attribution.
                    if later.get("reset") is True:
                        continue
                    break
                if (following["epoch"] != sample["epoch"]
                        or following.get("generation") != sample.get("generation")
                        or following["weapon"] != sample["weapon"]
                        or (sample.get("ack_offset") is not None and following.get("ack_offset") is None)):
                    break
                after = following
                if (later.get("decision", {}).get("action") in {"fire", "knife", "reload"}
                        or following["engine_ms"] >= sample["engine_ms"] + 150):
                    break
            if after is None:
                continue
            def in_bracket(event):
                if event["epoch"] != sample["epoch"] or event.get("weapon") != sample["weapon"]:
                    return False
                shot_at = int(event["t"])
                if not 0 <= shot_at - sample["engine_ms"] <= 150:
                    return False
                # WaW timestamps advance in server ticks: a shot can share the
                # following observation's time. Use log offsets to disambiguate.
                if (sample.get("ack_offset") is not None and after.get("ack_offset") is not None
                        and event.get("source_offset") is not None):
                    return (sample["engine_ms"] <= shot_at <= after["engine_ms"]
                            and sample["ack_offset"] < event["source_offset"] < after["ack_offset"])
                return sample["engine_ms"] <= shot_at < after["engine_ms"]

            matches = [event for event in shots if in_bracket(event)]
            for event in matches:
                if decision["reaction_ms"] is not None:
                    shot_age.append(decision["reaction_ms"])
                if sample.get("ended") is not None and entry.get("decision_at") is not None:
                    sample_age.append((entry["decision_at"] - sample["ended"]) * 1000)
                if sample.get("started") is not None and entry.get("decision_at") is not None:
                    sample_age_upper.append((entry["decision_at"] - sample["started"]) * 1000)
                if decision["angular_error_deg"] is not None:
                    pre_shot_error.append(decision["angular_error_deg"])
                measured, alive = shot_notification_error(event, targets, decision.get("entity"))
                if measured is not None:
                    error.append(measured)
                shot_brackets.append({"shot_engine_ms": int(event["t"]),
                                      "decision_at": entry.get("decision_at"),
                                      "notification_error_deg": measured,
                                      "notification_target_alive": alive,
                                      "shot_id": event.get("shot"),
                                      "observed_by_host": after.get("ended"),
                                      "target_entity": decision.get("entity"),
                                      "probe_engine_ms": sample["engine_ms"],
                                      "next_probe_engine_ms": after["engine_ms"]})
    return {
        "shots": len(shots),
        "hit_awards": sum(e.get("event") == "damage" for e in scores),
        "kills": sum(e.get("event") == "death" for e in scores),
        "knife_attempts": sum(a["action"] == "knife" for a in actions),
        "reload_attempts": sum(a["action"] == "reload" for a in actions),
        "reload_completions": completed_reloads,
        "reload_native_starts": len(native_reloads),
        "native_reload_readiness_observed": False,
        "reload_readiness_clock": "clip restoration and reserve consumption; no native ready observation",
        "remaining_clip": samples[-1]["clip"] if samples else None,
        "remaining_stock": samples[-1]["stock"] if samples else None,
        "reaction_clock": "host monotonic, per acquisition to first actual look/fire/knife edge",
        "acquisition_to_fire_decision_age_ms": shot_age,
        "median_acquisition_to_fire_decision_age_ms": median(shot_age) if shot_age else None,
        "fire_sample_age_ms": sample_age,
        "median_fire_sample_age_ms": median(sample_age) if sample_age else None,
        "fire_sample_age_denominator": len(sample_age),
        "fire_observation_age_upper_ms": sample_age_upper,
        "median_fire_observation_age_upper_ms": median(sample_age_upper) if sample_age_upper else None,
        "max_fire_observation_age_upper_ms": max(sample_age_upper, default=None),
        "fire_observation_age_upper_denominator": len(sample_age_upper),
        "angular_error_clock": "native weapon_fired notification server tick; centidegree and centi-unit precision; within-tick order unknown",
        "server_tick_period_ms": tick_period,
        "server_tick_period_source": "console sv_fps" if tick_period is not None else None,
        "pre_shot_angular_error_deg": pre_shot_error,
        "median_pre_shot_angular_error_deg": median(pre_shot_error) if pre_shot_error else None,
        "pre_shot_angular_error_denominator": len(pre_shot_error),
        "reaction_ms": list(first_responses.values()),
        "angular_error_deg": error,
        "median_reaction_ms": median(first_responses.values()) if first_responses else None,
        "median_angular_error_deg": median(error) if error else None,
        "matched_shot_count": len(shot_brackets),
        "first_response_ms": list(first_responses.values()),
        "median_first_response_ms": median(first_responses.values()) if first_responses else None,
        "first_response_denominator": len(first_responses),
        "reaction_denominator": len(first_responses),
        "acquisition_to_fire_decision_age_denominator": len(shot_age),
        "angular_error_denominator": len(error),
        "live_target_notification_pose_count": sum(b["notification_error_deg"] is not None and b["notification_target_alive"] is True for b in shot_brackets),
        "dead_target_notification_pose_count": sum(b["notification_error_deg"] is not None and b["notification_target_alive"] is False for b in shot_brackets),
        "unknown_liveness_notification_pose_count": sum(b["notification_error_deg"] is not None and b["notification_target_alive"] is None for b in shot_brackets),
        "shot_brackets": shot_brackets,
        "sample_count": len(samples),
    }
