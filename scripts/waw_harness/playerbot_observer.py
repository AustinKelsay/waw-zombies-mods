"""Harness-only observations for the virtual Enhanced Nacht route.

The Player receives pixels and dispatched actions, never this recorder or its
metadata. The observer's public producers take capture, read-only probe,
dispatch and log records; the same producers accept archived records offline.
"""
from __future__ import annotations

import hashlib
import math
import struct
import threading
import zlib
from dataclasses import dataclass
from typing import Callable, Mapping

from waw_harness import capture, logtail, oracles
from waw_harness.playerbot import ObserverPort, VisibleFrame, KEY_ACTIONS, REQUIRED_EFFECTIVE
from waw_harness.playerbot_grader import ARSENAL, HELP, PURCHASE_PRICES
from waw_harness.playerbot_terminal import game_over_title

MAP = "nazi_zombie_prototype"
# Stock entity fixture: the two opposing zombie_door triggers. _matrix.py
# and _world_state.py verify the spawn-side stand (178,540,1), yaw 90.
HELP_TRIGGERS = ((178, 574), (176, 607))
HELP_CENTER = (177, 590.5, 1)
# The conservative Grader traversal corridor is narrower than the approach
# envelope. Neither trigger deletion nor a far-side sample proves traversal.
STATION = (860, 993, 9)  # _bz_stations.gsc, prototype Squad Station
FRESH_S = 0.5
MAX_CAPTURE_S = 0.25
TERMINAL_WINDOW_S = 2
COVERAGE = ["launch", "settings", "bindings", "bridge", "inputs"]
SHOP_VISUAL_FIELDS = ("shop_prompt", "visible_score", "equipped", "clip", "reserve",
                      "ammo_full", "primaries", "offer", "offhands")
NATIVE_SHOP_NAMES = {"zombie_kar98k": "kar98k", "zombie_m1carbine": "carbine"}


def _shop_target(raw):
    if raw == "box:spin":
        return raw
    if isinstance(raw, str):
        weapon, _, kind = raw.partition(":")
        if weapon in NATIVE_SHOP_NAMES and kind in {"gun", "ammo"}:
            return NATIVE_SHOP_NAMES[weapon] + ":" + kind
    return None



@dataclass(frozen=True)
class ProbeSample:
    started: float
    ended: float
    fields: Mapping[str, str]
    raw: str

    @classmethod
    def from_line(cls, started, ended, line):
        event = logtail.parse_event_line(line)
        if event is None or not event.matches("BZT", "PROBE"):
            raise ValueError("expected BZT probe reply")
        return cls(started, ended, event.fields, event.raw)

    @property
    def usable(self):
        return 0 <= self.ended - self.started <= FRESH_S


@dataclass(frozen=True)
class PixelExample:
    image: capture.Image
    fields: Mapping[str, object]
    # Normalized client-area rectangle (left, top, right, bottom).
    region: tuple[float, float, float, float] = (0, 0, 1, 1)


@dataclass(frozen=True)
class HumanLabel:
    """Independent human reference annotation bound to one exact capture."""
    t_mono: float
    sha256: str
    fields: Mapping[str, object]
    author: str


def _signature(image, region):
    # Bounded normalized pixel grid, independent of Player HUD recognition.
    left, top, right, bottom = region
    return tuple(channel for y in range(16) for x in range(16)
                 for channel in image.pixel(
                     int((left + (right-left)*(x+0.5)/16)*image.width),
                     int((top + (bottom-top)*(y+0.5)/16)*image.height))[:3])


class PixelRecognizer:
    """Conservative exemplar classifier, not a calibrated live OCR system.

    Use independently labelled positive AND negative game-window exemplars.
    An unmatched or conflicting exemplar is unknown, never an absent prompt.
    Synthetic controls exercise the algorithm; live hold-outs calibrate it.
    """

    def __init__(self, examples=(), *, max_error=12, ambiguity=4):
        if len(examples) > 32:
            raise ValueError("too many visual exemplars")
        self.examples = []
        for ex in examples:
            left, top, right, bottom = ex.region
            if not (0 <= left < right <= 1 and 0 <= top < bottom <= 1):
                raise ValueError("invalid exemplar region")
            self.examples.append((_signature(ex.image, ex.region), dict(ex.fields), ex.region))
        self.max_error = max_error
        self.ambiguity = ambiguity

    def recognize(self, image):
        signatures = {}
        candidates = []
        for ref, fields, region in self.examples:
            if region not in signatures:
                signatures[region] = _signature(image, region)
            signature = signatures[region]
            if len(ref) == len(signature):
                distance = sum(abs(a-b) for a, b in zip(ref, signature)) / len(ref)
                candidates.append((distance, fields))
        out = {}
        keys = {key for _, fields in candidates for key in fields}
        for key in keys:
            matches = sorted(((d, f[key]) for d, f in candidates if key in f
                              and f[key] is not None), key=lambda item: item[0])
            if not matches or matches[0][0] > self.max_error:
                continue
            best, label = matches[0]
            if not any(other != label and d <= best + self.ambiguity for d, other in matches):
                out[key] = label
        return out


def _integer(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _origin(fields):
    try:
        origin = tuple(float(part) for part in fields["origin"].split(","))
        yaw = float(fields["yaw"])
        if len(origin) == 3 and all(math.isfinite(v) for v in (*origin, yaw)):
            return origin, yaw
    except (KeyError, TypeError, ValueError):
        pass
    return None


def _angle_error(origin, yaw, target):
    dx, dy = target[0] - origin[0], target[1] - origin[1]
    if dx == dy == 0:
        return None
    return (yaw - math.degrees(math.atan2(dy, dx)) + 180) % 360 - 180


def _positions(fields):
    parsed = _origin(fields)
    if parsed is None:
        return {"target": HELP}, {"target": "arsenal"}
    origin, yaw = parsed
    # +y enters the HELP room; the midpoint of the two stock trigger origins
    # defines the doorway plane. Bounds are checked by the independent Grader.
    x, y, z = origin
    hx, hy, hz = HELP_CENTER
    return (
        {"target": HELP, "along": y-hy, "across": x-hx, "floor_delta": z-hz,
         "facing_error": _angle_error(origin, yaw, HELP_CENTER)},
        {"target": "arsenal", "distance": math.dist(origin, STATION),
         "facing_error": _angle_error(origin, yaw, STATION)},
    )


def _is_help(blocker):
    return blocker.kind == "door" and blocker.cost == 1000 and any(
        abs(blocker.x-x) <= 4 and abs(blocker.y-y) <= 4 for x, y in HELP_TRIGGERS)


def _world(fields, previously_seen):
    if fields.get("map") != MAP or fields.get("players") != "1":
        raise ValueError("not a fresh Solo Nacht world")
    lists = []
    for key, count, parser in (("door_list", "doors", oracles.parse_door_list),
                               ("debris_list", "debris_left", oracles.parse_debris_list),
                               ("ddoor_list", "ddoors_left", oracles.parse_debris_list)):
        value = fields[key]
        if not value or (key == "door_list" and value != "-" and
                         any(len(item.split("/")) != 5 or item.split("/")[3] not in {"0", "1"}
                             for item in value.split(","))):
            raise ValueError("malformed blocker list")
        entries = parser(value)
        if _integer(fields[count]) != len(entries):
            raise ValueError("incomplete blocker list")
        lists.append(entries)
    doors, debris, double = lists
    help_doors = [door for door in doors if _is_help(door)]
    closed = any(not door.open for door in help_doors)
    state = "closed" if closed else "open" if help_doors or previously_seen else None
    solid = {"solid": True, "clear": False}.get(fields.get("help_trace"))
    others = frozenset((kind, b.x, b.y, b.cost) for kind, entries in
                       (("door", doors), ("debris", debris), ("ddoor", double))
                       for b in entries if not b.open and not (kind == "door" and _is_help(b)))
    return {"blocker": HELP, "state": state, "solid": solid}, others, closed


@dataclass(frozen=True)
class EndGameWitness:
    observed: float
    source: str
    player: str
    epoch: str


@dataclass(frozen=True)
class TerminalFrame:
    started: float
    ended: float
    sha256: str
    png: bytes | Callable[[], bytes]
    path: str


class NachtObserver:
    """Translate independent producers to a PlayerBotEvidence timeline."""

    def __init__(self, writer, recognizer: PixelRecognizer):
        self.writer = writer
        self.recognizer = recognizer
        self.spawned = False
        self.seen_closed = False
        self.balance = None
        self.last_snapshot = None
        self.last_frame = None
        self.last_use = None
        self.last_input = {}
        self.last_log = None
        self.purchase_log = []
        self.shop_serial = None
        self.shop_version = False
        self.serial = 0
        self.pending_world = None
        self.menu_pending = False
        self.panel_seen = False
        self.last_probe_end = None
        self.last_log_sources = set()
        self.station_event_at = None
        self.frontend_epoch = None
        self.input_cursor = 0
        self.spawn_source = None
        self.spawned_at = None
        self.solo_player = None
        self.end_game = None
        self.death_lock = threading.Lock()
        self.death_seen = False
        self.recent_terminal_frame = None

    def _event(self, t, kind, fields, source):
        self.writer.record_event(t, kind, fields, source)

    def begin(self, t, source):
        self._event(t, "audit", {"phase": "begin", "status": "normal", "coverage": COVERAGE}, source)
        self._event(t, "start", {"phase": "frontend", "fresh": True}, source)

    def spawn(self, t, map_name, mode, source):
        self.spawned = map_name == MAP and mode == "enhanced"
        self.spawn_source = source if self.spawned else None
        self.spawned_at = t if self.spawned else None
        self.solo_player = self.end_game = self.recent_terminal_frame = None
        self._event(t, "start", {"phase": "spawn", "map": map_name, "mode": mode, "fresh": True}, source)

    def frame(self, frame, png, *, focused, label: HumanLabel | None = None):
        fields = {"healthy": None, "selection": None, "help_prompt": None,
                  "station_prompt": None, "panel": None,
                  **dict.fromkeys(SHOP_VISUAL_FIELDS)}
        image = None
        if focused is True and png is not None and 0 <= frame.t_mono_end-frame.t_mono_start <= MAX_CAPTURE_S:
            try:
                if hashlib.sha256(png).hexdigest() == frame.sha256:
                    image = capture.decode_png(png)
            except (ValueError, capture.CaptureError, OSError, IndexError, struct.error, zlib.error):
                pass
        if image is not None:
            fields["healthy"] = True
            observed = self.recognizer.recognize(image)
            fields.update({key: observed[key] for key in fields if key != "healthy" and key in observed})
            if label is not None and label.author and label.t_mono == frame.t_mono and label.sha256 == frame.sha256:
                fields.update({key: label.fields[key] for key in fields if key != "healthy" and key in label.fields})
                fields["human_label"] = {"author": label.author, "sha256": label.sha256, "t_mono": label.t_mono}
        else:
            fields["healthy"] = False
        # If the capture straddles the engine event, its panel is not a
        # confirmed *subsequent* render. Do not move the frame timestamp.
        if self.station_event_at is not None and frame.t_mono_start < self.station_event_at <= frame.t_mono_end:
            fields["panel"] = None
        proof = image is not None and any(fields[key] is not None for key in
                                          ("selection", "help_prompt", "station_prompt", "panel", *SHOP_VISUAL_FIELDS))
        # Normal observer already decoded this image; retain prospective title
        # proof even if the matching console line arrives one poll later.
        terminal_candidate = (self.spawned and not self.death_seen and image is not None
                              and game_over_title(image))
        path = self.writer.record_frame(frame, png, proof=proof or terminal_candidate, fields=fields)
        self.terminal_frame(frame.t_mono_start, frame.t_mono_end, frame.sha256, png,
                            path, healthy=fields["healthy"])
        if self.menu_pending and fields["panel"] not in (None, "none"):
            self.panel_seen = True
        if self.panel_seen and fields["panel"] == "none":
            self.menu_pending = self.panel_seen = False
        self.last_frame = (frame.t_mono, fields, frame.t_mono_start, frame.t_mono_end)
        if focused is False:
            self._event(frame.t_mono, "rig", {"state": "failed", "reason": "focus_lost"}, "capture:focus")
        if image is not None:
            return VisibleFrame(frame.t_mono, image.width, image.height, b"".join(image.rows), image.channels)
        return None

    def reference_frame(self, frame, png, *, focused):
        """Archive the full game-client reference while visual labels are deferred.

        No prompt/selection/panel is inferred from an unlabelled frame.
        The #224 reviewer can bind HumanLabel fields to these exact images
        for independent offline replay, without changing the raw journal.
        """
        fields = {"healthy": bool(focused and 0 <= frame.t_mono_end-frame.t_mono_start <= MAX_CAPTURE_S),
                  "selection": None, "help_prompt": None, "station_prompt": None, "panel": None,
                  **dict.fromkeys(SHOP_VISUAL_FIELDS)}
        path = self.writer.record_frame(frame, png, proof=True, fields=fields)
        self.last_frame = (frame.t_mono, fields, frame.t_mono_start, frame.t_mono_end)
        self.terminal_frame(frame.t_mono_start, frame.t_mono_end, frame.sha256, png,
                            path, healthy=fields["healthy"])
        return path

    def _death(self, t, fields, source):
        with self.death_lock:
            if not self.death_seen:
                self._event(t, "death", fields, source)
                self.death_seen = True

    def terminal_frame(self, started, ended, sha256, png, path, *, healthy):
        """Remember the latest complete capture and check overlapping log evidence."""
        previous = self.recent_terminal_frame
        if (healthy is True and path and png is not None
                and 0 <= ended-started <= MAX_CAPTURE_S):
            self.recent_terminal_frame = TerminalFrame(started, ended, sha256, png, path)
        self._check_terminal_frame(previous)
        self.check_recent_terminal()

    def check_recent_terminal(self):
        self._check_terminal_frame(self.recent_terminal_frame)

    def _check_terminal_frame(self, frame):
        witness = self.end_game
        if (self.death_seen or witness is None or frame is None
                or self.spawned_at is None or frame.started < self.spawned_at
                or abs(frame.ended-witness.observed) > TERMINAL_WINDOW_S):
            return
        try:
            png = frame.png() if callable(frame.png) else frame.png
            if hashlib.sha256(png).hexdigest() != frame.sha256:
                return
            rendered = game_over_title(capture.decode_png(png))
        except (ValueError, capture.CaptureError, OSError, IndexError, struct.error, zlib.error):
            return
        # A render preceding log arrival supports death only once both
        # observations exist. Never backdate to END_GAME alone.
        if rendered and self.end_game is witness:
            self._death(max(frame.ended, witness.observed),
                        {"player": witness.player, "map": MAP, "epoch": witness.epoch,
                         "end_game_log": witness.source, "frame_sha256": frame.sha256,
                         "witness": "rendered_game_over"}, frame.path)

    def input_edge(self, t, action, edge, source):
        if edge not in {"down", "up"} or self.last_input.get(action) == edge:
            return
        self.last_input[action] = edge
        self._event(t, "input", {"action": action, "edge": edge}, source)
        if action == "use" and edge == "down":
            self.last_use = (t, self.last_snapshot, self.last_frame)

    def input_log(self, records, *, dispatch_ok: bool):
        """Translate the sole XInput owner's actual dispatched edge journal.

        Poll only after successful dispatch; backend errors are rig failures.
        F11 is observation traffic, not gameplay. A Return selection must be
        preceded by a fresh independent picture of the selected map.
        """
        if len(records) < self.input_cursor or not dispatch_ok:
            self._event(self.writer.started_mono if not records else records[-1][0],
                        "rig", {"state": "failed", "reason": "input_dispatch_unconfirmed"}, "input-log")
            self.input_cursor = len(records)
            return
        actions = {key.lower(): {"forward": "move_forward", "back": "move_back",
                                  "left": "move_left", "right": "move_right"}.get(name, name)
                   for name, (key, _) in KEY_ACTIONS.items() if not name.startswith("menu_")}
        for index, (t, operation, control) in enumerate(records[self.input_cursor:], self.input_cursor):
            if t < self.writer.started_mono:
                continue
            source = f"input-log:{index}"
            if operation in {"key_down", "key_up"}:
                control = control.lower()
                edge = operation.removeprefix("key_")
                action = actions.get(control)
                if control == "return" and self.last_frame is not None:
                    if (self.last_frame[1]["selection"] == "ENHANCED: NACHT"
                            and 0 <= t-self.last_frame[0] <= FRESH_S):
                        action = "select_map"
                if action:
                    self.input_edge(t, action, edge, source)
            elif operation in {"button_down", "button_up"}:
                self.input_edge(t, "button:" + str(control), operation.removeprefix("button_"), source)
            self._event(t, "raw_input", {"operation": operation, "control": control}, source)
        self.input_cursor = len(records)

    def objective(self, t, name, source):
        self._event(t, "objective", {"name": name}, source)

    def sample(self, port: ObserverPort, t: float):
        """Take at most one timed probe through the existing sole input owner.

        Call between dispatches, not from the release/watchdog path. Menus
        swallow F11; when gameplay is not independently visible, poll logs
        and record frames instead. No Escape/refocus/retry is requested here.
        """
        if (not self.spawned or self.menu_pending or self.last_frame is None
                or not 0 <= t-self.last_frame[0] <= FRESH_S
                or self.last_frame[1]["healthy"] is not True
                or self.last_frame[1]["panel"] != "none"):
            self.pending_world = None
            return
        if port.measure is None:
            raise ValueError("observer port has no timed measurement adapter")
        # One atomic world observation is preferred. For archived replies,
        # fall back to consecutive independent world/player samples.
        kind = "players" if self.pending_world is not None else "world"
        sample = port.measure(kind)
        if sample is None or not sample.usable:
            self.pending_world = None
            self._missing_sample(t, "missing_or_slow_probe", f"probe:{kind}")
            return
        if kind == "world":
            # Current world probes include atomic Solo origin/score. Older
            # archives use the separate players probe supplied on the next
            # sampling call. Both paths share the same translation.
            if all("solo_" + key in sample.fields for key in ("origin", "yaw", "score", "alive", "player")):
                player_fields = {key: sample.fields["solo_" + key] for key in
                                 ("origin", "yaw", "score", "alive", "player")}
                player = ProbeSample(sample.started, sample.ended,
                                     {**player_fields, "kind": "players", "index": "0"}, sample.raw)
                self.snapshot(sample, player)
            else:
                self.pending_world = sample
        else:
            self.snapshot(self.pending_world, sample)
            self.pending_world = None

    def _missing_sample(self, t, reason, source):
        self._event(t, "measurement_missing", {"reason": reason}, source)
        self._event(t, "door", {"blocker": HELP, "state": None, "solid": None}, source)
        self._event(t, "position", {"target": HELP}, source)
        self._event(t, "position", {"target": "arsenal"}, source)
        self.last_snapshot = None
        self.solo_player = None

    def snapshot(self, world: ProbeSample, players: ProbeSample, hud: ProbeSample | None = None):
        """A coherent read-only observation; never infer causality from stale probes."""
        samples = (world, players) if hud is None else (world, players, hud)
        t = max(p.ended for p in samples)
        self.serial += 1
        source = f"probe-window:{self.serial}"
        self._event(t, "raw_probe", {"id": source, "samples": [
            {"started": p.started, "ended": p.ended, "raw": p.raw} for p in samples]}, source)
        if (not self.spawned or not all(p.usable for p in samples)
                or t-min(p.started for p in samples) > FRESH_S
                or tuple(p.fields.get("kind") for p in samples) != (("world", "players") if hud is None else ("world", "players", "hud"))
                or players.fields.get("index") != "0"
                or (self.last_probe_end is not None and min(world.started, players.started) < self.last_probe_end)):
            self._missing_sample(t, "stale_or_incomplete_probe", source)
            return
        try:
            door, others, closed = _world(world.fields, self.seen_closed)
        except (KeyError, ValueError):
            self._missing_sample(t, "invalid_world_probe", source)
            return
        self.last_probe_end = t
        self.seen_closed |= closed
        help_pos, station_pos = _positions(players.fields)
        # A clear three-ray sweep witnesses only the center stripe. Samples
        # outside it cannot establish a doorway crossing from this metadata.
        if door["solid"] is False and help_pos.get("across") is not None:
            help_pos["corridor_verified"] = abs(help_pos["across"]) <= 16
        balance = _integer(players.fields.get("score"))
        # A fresh HUD reply corroborates the player score; disagreement is
        # uncertain, not an exact independent debit.
        valid_score = (balance is not None and balance >= 0
                       and (hud is None or balance == _integer(hud.fields.get("score"))))
        current = (t, door, others, help_pos, balance if valid_score else None, min(world.started, players.started))
        # The test-profile counter advances only at native stock acceptance.
        # A jump, reset, missing counter or net mixed delta is unresolved.
        serial = _integer(world.fields.get("solo_shop_serial"))
        self.shop_version |= "solo_shop_serial" in world.fields
        round_number = _integer(world.fields.get("round"))
        extra = {"round": round_number} if self.shop_version else {}
        changed = self.shop_version and serial != self.shop_serial
        if not valid_score or (self.shop_version and (serial is None or serial < 0)):
            self._event(t, "score", {"change": None, "balance": balance}, source)
        elif self.balance is None:
            if self.shop_version and serial != 0:
                self._event(t, "score", {"change": None, "balance": balance}, source)
            else:
                self._event(t, "score", {"change": "spawn", "balance": balance,
                                          **({"economy_version": 2, **extra} if self.shop_version else {})}, source)
            self.balance = balance
        elif (changed or balance != self.balance or
              any(self.last_snapshot and self.last_snapshot[0] < high <= t
                  for _, high, _ in self.purchase_log) or
              (self.last_snapshot and self.last_snapshot[1]["state"] == "closed" and door["state"] == "open")):
            native = None
            if changed:
                raw_target = world.fields.get("solo_shop_target")
                native = {"target": _shop_target(raw_target),
                          "native_target": raw_target,
                          "cost": _integer(world.fields.get("solo_shop_cost")),
                          "serial": serial, "previous_serial": self.shop_serial}
                self._event(t, "purchase", native, source)
            self._score_change(t, balance, current, source, native=native, extra=extra)
            self.balance = balance
        self.shop_serial = serial
        if self.shop_version:
            inventory = {}
            for label in ("weapons", "primaries"):
                raw = world.fields.get("solo_" + label)
                inventory[label] = (None if raw is None else [] if raw == "-" else raw.split(","))
            raw_ammo = world.fields.get("solo_ammo")
            ammo = None
            if raw_ammo is not None:
                ammo = {}
                for entry in [] if raw_ammo == "-" else raw_ammo.split(","):
                    name, _, count = entry.partition(":")
                    amount = _integer(count)
                    if amount is None or amount < 0 or not name or name in ammo:
                        ammo = None
                        break
                    ammo[name] = amount
            inventory["equipped"] = world.fields.get("solo_equipped")
            inventory["ammo"] = ammo
            self._event(t, "inventory", inventory, source)
        self._event(t, "door", door, source)
        self._event(t, "position", help_pos, source)
        self._event(t, "position", station_pos, source)
        player = players.fields.get("player")
        # Only an atomic world probe can establish a terminal Solo death.
        atomic = (world.raw == players.raw and world.started == players.started
                  and world.ended == players.ended
                  and all("solo_"+key in world.fields
                          and world.fields["solo_"+key] == players.fields.get(key)
                          for key in ("player", "alive", "origin", "yaw", "score")))
        if atomic and player and self.spawn_source:
            if players.fields.get("alive") == "1":
                self.solo_player = (t, player)
                if self.end_game and world.started > self.end_game.observed:
                    self.end_game = None
            elif players.fields.get("alive") == "0":
                self.check_recent_terminal()
                self._death(t, {"player": player, "map": MAP, "epoch": self.spawn_source,
                                "witness": "atomic_dead_player_probe"}, source)
        else:
            self.solo_player = None
        self.last_snapshot = current

    def _score_change(self, t, balance, current, source, *, native=None, extra=None):
        delta = balance - self.balance
        previous = self.last_snapshot
        _, door, others, _, _, started = current
        transition = bool(previous and previous[1]["state"] == "closed" and door["state"] == "open")
        removed = previous[2] - others if previous else set()
        fields = {"balance": balance, "amount": abs(delta), "change": "income" if delta > 0 else "spend",
                  **(extra or {})}
        purchases = [(low, high, event) for low, high, event in self.purchase_log
                     if previous and low <= t and high >= previous[0]
                     and _integer(event.get("cost")) is not None and _integer(event.get("cost")) > 0]
        if native is not None:
            target = native["target"]
            expected = PURCHASE_PRICES.get(target)
            if (previous is not None and type(native["previous_serial"]) is int
                    and native["serial"] == native["previous_serial"] + 1
                    and expected is not None and delta == -expected
                    and not (transition or removed or purchases)
                    and native["cost"] == (expected if target == "box:spin" else -1)):
                fields["target"] = target
            else:
                fields["change"] = None
                fields["target"] = target
        elif (not removed and not purchases and delta == -1000
                and door["state"] in {"closed", "open"} and self._help_use(started, t)):
            # The verified specific prompt + genuine Use + exact score debit
            # can witness a paid-but-solid defect even if the trigger remains.
            fields["target"] = HELP
        elif transition or removed:
            # A net score delta concurrent with multiple purchases or income
            # is insufficient to invent separate transactions.
            if not transition and not purchases and len(removed) == 1 and delta == -next(iter(removed))[3]:
                kind, x, y, _ = next(iter(removed))
                fields["target"] = f"{kind}:{x}:{y}"
            else:
                fields["change"] = None
        elif delta < 0:
            matches = [event for low, high, event in purchases
                       if previous is not None and previous[0] <= low <= high <= t and high-low <= FRESH_S
                       and _integer(event.get("cost")) == -delta
                       and _integer(event.get("score")) == balance]
            fields["target"] = matches[0].get("item") if len(matches) == len(purchases) == 1 else None
        elif purchases or previous is None:
            fields["change"] = None
        self._event(t, "score", fields, source)

    def _help_use(self, started, t):
        if self.last_use is None:
            return False
        use, sample, frame = self.last_use
        if sample is None or frame is None or not use <= started <= t <= use + FRESH_S:
            return False
        when, door, _, pos, balance, start = sample
        if not use-FRESH_S <= start <= when <= use or not use-FRESH_S <= frame[2] <= frame[3] <= use:
            return False
        along, across, floor, facing = (pos.get(key) for key in ("along", "across", "floor_delta", "facing_error"))
        return (balance is not None and balance >= 1000 and None not in (along, across, floor, facing)
                and -96 <= along <= -12 and abs(across) <= 32 and abs(floor) <= 16 and abs(facing) <= 25
                and door["state"] == "closed" and door["solid"] is True
                and frame[1]["healthy"] is True and frame[1]["help_prompt"] == "1000")

    def log_line(self, t, line, *, source, observed_since):
        """Arrival time, not engine time; uncertain/duplicate lines cannot prove Use."""
        if source in self.last_log_sources:
            return
        self.last_log_sources.add(source)
        event = logtail.parse_event_line(line)
        self._event(t, "raw_log", {"line": line, "observed_since": observed_since}, source)
        # Even an uncertain menu-open observation is enough to avoid F11;
        # it is not sufficient for a positive Grader event.
        if event is not None and event.matches("BZ_EVENT", "STATION_OPEN"):
            self.menu_pending = True
        fresh = 0 <= t-observed_since <= FRESH_S
        fatal = logtail.fatal_errors(line)
        if fatal:
            if fresh:
                self._event(t, "script_error", {"message": fatal[0]}, source)
            else:
                self._event(t, "rig", {"state": "failed", "reason": "script_error_time_uncertain",
                                        "message": fatal[0]}, source)
        # The spawn's READY offset identifies the attempt's map epoch even in
        # legacy archives without an explicit numeric LogTail epoch.
        try:
            after_spawn = (int(source.removeprefix("console.log:"))
                           > int(self.spawn_source.removeprefix("console.log:")))
        except (ValueError, AttributeError):
            after_spawn = False
        if after_spawn and logtail.SERVER_INIT_MARKER in line:
            self.spawn_source = None
            self.solo_player = self.end_game = self.recent_terminal_frame = None
        if event is None:
            return
        if (event.matches("BZ_EVENT", "END_GAME") and fresh and after_spawn
                and event.fields.get("map") == MAP and self.solo_player is not None
                and 0 <= t-self.solo_player[0] <= TERMINAL_WINDOW_S and self.end_game is None):
            self.end_game = EndGameWitness(t, source, self.solo_player[1], self.spawn_source)
        if event.matches("BZ_EVENT", "BOX_GIVE"):
            self._event(t, "box_give", {"weapon": event.fields.get("weapon"),
                                        "map": event.fields.get("map"),
                                        "player": event.fields.get("player"),
                                        "fresh": fresh}, source)
        elif event.matches("BZ_EVENT", "STATION_OPEN"):
            if fresh and self.last_use and observed_since >= self.last_use[0]:
                self.station_event_at = t
                self._event(t, "station", {**event.fields, "event": "STATION_OPEN"}, source)
        elif (event.family == "BZ_EVENT" and event.event_type in {"WALLBUY_PURCHASE", "STATION_PURCHASE"}
              and event.fields.get("status") == "ok"):
            self.purchase_log.append((observed_since, t, event.fields))

    def logs(self, t, tail, *, reference=False, diagnostic_map=False):
        """Consume an incremental LogTail, refusing reset/stale epochs."""
        tail.poll()
        cursor = tail.cursor()
        if self.last_log is None:
            self.last_log = (tail.generation, tail.epoch, cursor, t)
            self.frontend_epoch = tail.epoch
            if diagnostic_map:
                self._observe_spawn(t, tail, 0, deferred=True)
            return
        generation, epoch, previous, since = self.last_log
        self.last_log = (tail.generation, tail.epoch, cursor, t)
        if generation != tail.generation or cursor < previous or (self.spawned and epoch != tail.epoch):
            self.spawn_source = None
            self.solo_player = self.end_game = self.recent_terminal_frame = None
            self._event(t, "rig", {"state": "failed", "reason": "log_cursor_reset"}, "console.log")
            return
        if not self.spawned and tail.epoch > self.frontend_epoch:
            self._observe_spawn(t, tail, previous, deferred=reference)
        offset = previous
        for line in tail.text[previous:cursor].splitlines(keepends=True):
            self.log_line(t, line, source=f"console.log:{offset}", observed_since=since)
            offset += len(line)

    def _observe_spawn(self, t, tail, previous, *, deferred):
        if self.spawned or tail.current_map != MAP:
            return
        ready = next((event for event in tail.events_since(previous, "BZT", "READY", map=MAP)
                      if event.epoch == tail.epoch), None)
        dvars = tail.dvar_snapshot()
        # Human reference selection will be labelled after play. This only
        # witnesses the fresh engine epoch, not a rendered menu choice.
        if (ready is not None and (deferred or self.last_input.get("select_map") in {"down", "up"})
                and dvars.get("bz_enabled", "").strip('"') == "1"
                and dvars.get("gauntlet_enabled", "").strip('"') == "0"):
            self.spawn(t, MAP, "enhanced", f"console.log:{ready.offset}")

    def finish(self, t, audit, *, complete):
        # Recorder calls finish after releasing controls and stopping capture.
        # A final probe may have observed END_GAME after the last saved image.
        self.check_recent_terminal()
        records = audit.get("records", [])
        # An aided take is a deliberate settings change: fail closed as a mutation, never as unknown.
        status = {"eligible": "normal", "contaminated": "mutation", "aided": "mutation"}.get(
            audit.get("eligibility"), "unknown")
        def has(kind, predicate):
            return any(r.get("kind") == kind and predicate(r) for r in records)

        def effective(r):
            values = r.get("values", {})
            return (r.get("frontend_ready") is True and r.get("generation") is not None
                    and all(str(values.get(key, "missing")).strip('"') == value
                            for key, value in REQUIRED_EFFECTIVE.items()))

        if status == "normal" and not (
                has("launch_executed", lambda r: bool(r.get("argv")))
                and has("effective_dvars", effective)
                and has("config", lambda r: bool(r.get("source")) and bool(r.get("text")))
                and has("bridge_binds", lambda r: bool(r.get("text")))
                and self.last_input):
            status = "unknown"
        # Preserve the actual bridge commands/replies as explicit Grader audit
        # records, rather than allowing a clean summary to conceal them.
        requested = None
        owner = None
        sent = {}
        for index, record in enumerate(records):
            kind = record.get("kind")
            if kind == "bridge_requested":
                requested = record.get("requested")
                owner = record.get("owner", "observer")
            elif kind == "bridge_dispatch":
                sent[record.get("seq")] = (requested, record.get("cmd"), owner, record.get("owner", "observer"))
            elif kind == "bridge_reply":
                request, command, request_owner, dispatch_owner = sent.pop(record.get("seq"), (None, None, None, None))
                self._event(t, "audit", {"status": "normal", "scope": "bridge",
                                         "requested": request, "sent": command,
                                         "owner": request_owner if request_owner == dispatch_owner == record.get("owner", "observer") else "mismatch",
                                         "reply": record.get("ack")},
                            f"integrity:record:{index}")
            elif kind in {"missing", "rejected"} and status != "mutation":
                status = "unknown"
        if sent and status == "normal":
            status = "unknown"
        self._event(t, "audit", {"phase": "end", "status": status, "coverage": COVERAGE,
                                 "records": records}, "integrity:report")
        self._event(t, "rig", {"state": "complete" if complete else "failed"}, "rig:end")
