"""Independent offline Grader for the Enhanced Nacht Player Bot route.

See tests/fixtures/playerbot_grader/README.md for the observer contract.
No game, display, Player, or evidence writer dependency.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import math
from pathlib import Path


HELP = "nacht_help"
ARSENAL = "bz_station_arsenal"
OTHER_PANELS = {"none", "bz_station_perks", "bz_station_class", "bz_station_pap"}
PRICE = 1000
# Independent expected prices (issue #253, verified retail Nacht + Enhanced).
PURCHASE_PRICES = {"kar98k:gun": 200, "kar98k:ammo": 100,
                   "carbine:gun": 600, "carbine:ammo": 300, "box:spin": 950}
FRESH_MS = 500
PROMPT_MS = 1000
USE_MS = 2000
PANEL_MS = 2500
CROSS_MS = 1000
READ_ONLY_PROBES = {"hud", "perks", "weapons", "world", "players", "ai", "companions", "wall_use"}
AUDIT_SCOPES = {"launch", "settings", "bindings", "bridge", "inputs"}
# Must equal waw_harness.bridge.AID_COMMAND / AID_OWNER (asserted in tests).
AID_COMMAND = "invuln 1"
AID_OWNER = "aid"
AIDED = "aided_movement_diagnostic"
NORMAL_SETTINGS = {
    "map": "nazi_zombie_prototype", "mode": "enhanced",
    "zombie_health": "normal", "zombie_spawns": "normal",
    "economy": "normal", "invulnerability": False, "round_forcing": False,
}


@dataclass(frozen=True)
class Event:
    t_ms: float
    kind: str
    fields: dict
    source: str


@dataclass(frozen=True)
class _ScoreFault:
    outcome: str
    reason: str
    event: Event


@dataclass(frozen=True)
class Eligibility:
    eligible: bool
    reason: str
    proof: tuple[str, ...]


@dataclass(frozen=True)
class Verdict:
    outcome: str
    reason: str
    last_objective: str | None
    t_ms: float | None
    proof: tuple[str, ...]
    eligibility: Eligibility
    economy: dict | None = None

    @property
    def label(self) -> str | None:
        """Diagnostic label: an aided archive is a movement diagnostic, never route credit."""
        return AIDED if self.eligibility.reason == AIDED else None


def _relative_path(root: Path, value: object) -> Path:
    if not isinstance(value, str) or not value or Path(value).is_absolute():
        raise ValueError("expected relative artifact path")
    path = (root / value).resolve()
    if not path.is_relative_to(root):
        raise ValueError("artifact path escapes manifest directory")
    return path


def _load_attempt(path: Path) -> tuple[dict, list[Event]]:
    manifest = json.loads(path.read_text())
    if not isinstance(manifest, dict) or type(manifest.get("schema_version")) is not int or manifest["schema_version"] != 1:
        raise ValueError("unsupported manifest schema")
    for key in ("attempt_id", "build_id", "route_version", "controller_version", "calibration_id"):
        if not isinstance(manifest.get(key), str) or not manifest[key]:
            raise ValueError(f"missing {key}")
    if not isinstance(manifest.get("settings"), dict):
        raise ValueError("missing settings")
    if "clip" not in manifest:
        raise ValueError("missing clip")
    if manifest["clip"] is None:
        reason = manifest.get("clip_reason", manifest.get("clip_missing_reason"))
        if not isinstance(reason, str) or not reason:
            raise ValueError("missing clip reason")
    else:
        _relative_path(path.parent.resolve(), manifest["clip"])
    events = []
    for line in _relative_path(path.parent.resolve(), manifest.get("events")).read_text().splitlines():
        record = json.loads(line)
        if not isinstance(record, dict):
            raise ValueError("invalid event")
        timestamp, kind, fields, source = (record.get(key) for key in ("t_ms", "kind", "fields", "source"))
        if (not _number(timestamp) or timestamp < 0
                or (events and timestamp < events[-1].t_ms)
                or not isinstance(kind, str) or not kind
                or not isinstance(fields, dict)):
            raise ValueError("invalid or unordered event")
        if source is None and kind == "frame" and "capture" in fields:
            # The writer records missed/evicted frames with null artifact
            # references. Without pixels, none of the assessments is proof.
            fields = {**fields, "healthy": None, "selection": None,
                      "help_prompt": None, "station_prompt": None, "panel": None,
                      "shop_prompt": None, "visible_score": None, "equipped": None,
                      "clip": None, "reserve": None, "primaries": None, "offer": None}
            source = "missing-frame:" + str(timestamp)
        if not isinstance(source, str) or not source.strip():
            raise ValueError("invalid or unordered event")
        events.append(Event(timestamp, kind, fields, source))
    if not events:
        raise ValueError("empty timeline")
    return manifest, events


def _read_only_command(value: object, owner: str = "observer") -> bool:
    if not isinstance(value, str):
        return False
    if owner == "combat":
        return value == "probe combat_sample"
    if owner != "observer":
        return False
    parts = value.lower().split()
    if parts and parts[0] == "p0":
        parts = parts[1:]
    return parts == ["ping"] or (len(parts) == 2 and parts[0] == "probe" and parts[1] in READ_ONLY_PROBES)


def _eligibility(settings: dict, events: list[Event]) -> Eligibility:
    aid_events = [event for event in events if _is_aid(event)]
    if settings.get("invulnerability") is True or aid_events:
        return _aided_eligibility(settings, events, aid_events)
    for key, expected in NORMAL_SETTINGS.items():
        actual = settings.get(key)
        if actual != expected or type(actual) is not type(expected):
            return Eligibility(False, "unknown_settings" if actual is None else "assisted_settings",
                               (f"attempt.json#settings/{key}",))
    return _audited(events)


def _is_aid(event: Event) -> bool:
    return event.kind == "audit" and event.fields.get("owner") == AID_OWNER


def _ack_fields(reply: str) -> dict | None:
    """Parse a ``BZT|ACK|k=v;...`` reply; None for any other or ambiguous line."""
    prefix = "BZT|ACK|"
    if not reply.startswith(prefix):
        return None
    fields: dict[str, str] = {}
    for part in reply[len(prefix):].split(";"):
        key, separator, value = part.partition("=")
        if not separator or not key or key in fields:
            return None
        fields[key] = value
    return fields


def _aided_eligibility(settings: dict, events: list[Event], aid_events: list[Event]) -> Eligibility:
    """The declared test-profile aid: every other normal setting stays strict, and the aid itself is proven."""
    refs = tuple(event.source for event in aid_events) or ("attempt.json#settings/invulnerability",)
    for key, expected in NORMAL_SETTINGS.items():
        if key == "invulnerability":
            continue
        actual = settings.get(key)
        if actual != expected or type(actual) is not type(expected):
            return Eligibility(False, "unknown_settings" if actual is None else "assisted_settings",
                               (f"attempt.json#settings/{key}",))
    if settings.get("invulnerability") is not True:
        # Aid evidence without the declared setting is a mismatch, never silently normal play.
        return Eligibility(False, "mismatched_aid_evidence", refs)
    bracket = _audited(events)
    if not bracket.eligible:
        return bracket
    if any(event.fields.get("status") != "normal" for event in aid_events):
        # The aid line is an integrity observation too: unknown or mutated status proves nothing.
        return Eligibility(False, "unknown_audit" if any(
            event.fields.get("status") in (None, "unknown") for event in aid_events) else "audit_mutation", refs)
    # The aid belongs to the connection that finishes the take. After a reconnect it must be re-issued.
    last_begin = max(event.t_ms for event in events if event.kind == "audit" and event.fields.get("phase") == "begin")
    current = [event for event in aid_events if event.t_ms >= last_begin]
    if not current:
        return Eligibility(False, "missing_aid_evidence", refs)
    if len(current) > 1:
        return Eligibility(False, "mismatched_aid_evidence", _refs(*current))
    event = current[0]
    fields = event.fields
    if (fields.get("requested") is None or fields.get("sent") is None
            or not isinstance(fields.get("reply"), str) or not fields["reply"]):
        return Eligibility(False, "missing_aid_evidence", (event.source,))
    if fields["requested"] != AID_COMMAND or fields["sent"] != AID_COMMAND:
        return Eligibility(False, "mismatched_aid_evidence", (event.source,))
    ack = _ack_fields(fields["reply"])
    if (ack is None or ack.get("cmd") != "invuln" or ack.get("ok") != "1" or ack.get("invuln") != "1"
            or ack.get("seq") != str(fields.get("seq")) or ack.get("nonce") != fields.get("nonce")):
        # A refused, other-level, stale-seq or copied-nonce reply cannot prove this request.
        return Eligibility(False, "mismatched_aid_evidence", (event.source,))
    return Eligibility(False, AIDED, (*bracket.proof, event.source))


def _audited(events: list[Event]) -> Eligibility:
    """Integrity of the attempt: every observation normal and the audit bracketing the whole take."""
    audits = [event for event in events if event.kind == "audit" and not _is_aid(event)]
    for event in audits:
        status = event.fields.get("status")
        if status != "normal":
            return Eligibility(False, "unknown_audit" if status in (None, "unknown") else "audit_mutation",
                               (event.source,))
        if event.fields.get("scope") == "bridge":
            requested, sent, reply = (event.fields.get(key) for key in ("requested", "sent", "reply"))
            owner = event.fields.get("owner", "observer")
            if (requested is not None and not _read_only_command(requested, owner)
                    or sent is not None and not _read_only_command(sent, owner)):
                return Eligibility(False, "audit_mutation", (event.source,))
            if requested is None or sent is None or not isinstance(reply, str) or not reply:
                return Eligibility(False, "incomplete_audit", (event.source,))
            if requested.lower().split() != sent.lower().split():
                return Eligibility(False, "unknown_audit", (event.source,))
    start = next((event for event in audits if event.fields.get("phase") == "begin"), None)
    end = next((event for event in reversed(audits) if event.fields.get("phase") == "end"), None)
    if start is None or end is None:
        return Eligibility(False, "missing_audit", tuple(event.source for event in audits))
    for event in (start, end):
        coverage = event.fields.get("coverage")
        if not isinstance(coverage, list) or not all(scope in coverage for scope in AUDIT_SCOPES):
            return Eligibility(False, "incomplete_audit", (event.source,))
    # The audit brackets the whole attempt, including teardown after death.
    if start.t_ms != events[0].t_ms or end.t_ms != events[-1].t_ms:
        return Eligibility(False, "incomplete_audit", (start.source, end.source))
    return Eligibility(True, "normal_audited_play", (start.source, end.source))


def aid_eligibility_from_records(settings: dict, records: list[dict]) -> Eligibility:
    """Judge a live writer's audit records (``AttemptAudit.records``) with the same aid rules.

    The writer's ``bridge_dispatch`` carries the nonce for each ``seq``; the reply carries the ACK.
    """
    if not isinstance(records, list):
        return Eligibility(False, "missing_audit", ())
    # The writer's own integrity verdicts take precedence over any aid line it recorded.
    if any(isinstance(r, dict) and r.get("kind") == "rejected" for r in records):
        return Eligibility(False, "audit_mutation", ("audit.json#records",))
    if any(isinstance(r, dict) and r.get("kind") == "missing" for r in records):
        return Eligibility(False, "incomplete_audit", ("audit.json#records",))
    last = max((r.get("t_ms", 0) for r in records if isinstance(r, dict)), default=0)
    events = [Event(0, "audit", {"phase": "begin", "status": "normal", "coverage": sorted(AUDIT_SCOPES)}, "audit:begin")]
    latest_request = None
    dispatch: dict[int, dict] = {}
    for record in records:
        if not isinstance(record, dict) or record.get("owner") not in (None, AID_OWNER):
            continue
        kind = record.get("kind")
        if kind == "bridge_requested" and record.get("owner") == AID_OWNER:
            latest_request = record.get("requested")
        elif kind == "bridge_dispatch" and record.get("owner") == AID_OWNER:
            dispatch[record.get("seq")] = {"nonce": record.get("nonce"), "cmd": record.get("cmd"),
                                           "requested": latest_request}
        elif kind == "bridge_reply" and record.get("owner") == AID_OWNER:
            seq = record.get("seq")
            sent = dispatch.get(seq, {})
            events.append(Event(record.get("t_ms", last), "audit",
                                {"phase": "observation", "status": "normal", "scope": "bridge", "owner": AID_OWNER,
                                 "requested": sent.get("requested"), "sent": sent.get("cmd"),
                                 "reply": record.get("ack"), "seq": seq, "nonce": sent.get("nonce")},
                                f"audit:aid:{seq}"))
    events.append(Event(last, "audit", {"phase": "end", "status": "normal", "coverage": sorted(AUDIT_SCOPES)},
                        "audit:end"))
    aid_events = [event for event in events if _is_aid(event)]
    return _aided_eligibility(settings, events, aid_events)


def _refs(*events: Event) -> tuple[str, ...]:
    return tuple(dict.fromkeys(event.source for event in events))


def _number(value: object) -> bool:
    return type(value) is int or (type(value) is float and math.isfinite(value))


def _within(fields: dict, key: str, low: float, high: float) -> bool:
    value = fields.get(key)
    return _number(value) and low <= value <= high


def _near_help(event: Event) -> bool:
    return (_within(event.fields, "along", -96, -12)
            and _in_doorway(event)
            and _within(event.fields, "facing_error", -25, 25))


def _in_doorway(event: Event) -> bool:
    return (event.fields.get("corridor_verified") is not False
            and _within(event.fields, "across", -32, 32)
            and _within(event.fields, "floor_delta", -16, 16)
            and _within(event.fields, "along", -96, 96))


def _near_arsenal(event: Event) -> bool:
    return (_within(event.fields, "distance", 0, 96)
            and _within(event.fields, "facing_error", -25, 25))


def _match(record: Event, kind: str, **fields) -> bool:
    return record.kind == kind and all(
        record.fields.get(key) is value if isinstance(value, bool) else record.fields.get(key) == value
        for key, value in fields.items())


def _closed_solid(event: Event) -> bool:
    return event.fields.get("state") == "closed" and event.fields.get("solid") is True


def _open_clear(event: Event) -> bool:
    return event.fields.get("state") == "open" and event.fields.get("solid") is False


def _new_down(event: Event, previous: list[Event], *, requires_release: bool = False) -> bool:
    return (event.fields.get("edge") == "down"
            and (bool(previous) or not requires_release)
            and (not previous or previous[-1].fields.get("edge") == "up"))


def _dense(events: list[Event], start: int, end: int) -> bool:
    """Require observations spanning the window without a capture/probe gap."""
    return bool(events and events[0].t_ms - start <= FRESH_MS
                and end - events[-1].t_ms <= FRESH_MS
                and all(b.t_ms - a.t_ms <= FRESH_MS for a, b in zip(events, events[1:])))


def _window(events: list[Event], start: int, deadline: int) -> list[Event]:
    """Include the first observation at or just after the full observer window."""
    observed = []
    for event in events:
        if event.t_ms < start:
            continue
        if event.t_ms > deadline + FRESH_MS:
            break
        observed.append(event)
        if event.t_ms >= deadline:
            break
    if not observed or observed[-1].t_ms < deadline or not _dense(observed, start, deadline):
        return []
    return observed


class _Route:
    def __init__(self, events: list[Event], eligibility: Eligibility):
        self.events = events
        self.eligibility = eligibility
        self.proof: list[Event] = []
        self.end = events[-1]
        self.index = {id(event): index for index, event in enumerate(events)}
        self.verdict_event = self.end
        self.score_fault: _ScoreFault | None = None
        self.accounts = None
        self.shop_uses = set()
        self.box_spend = None
        self.shop_receipts = {}
        self.strict_hud = False

    def after(self, anchor: Event, kind: str, **fields) -> list[Event]:
        return [item for item in self.events[self.index[id(anchor)] + 1:] if _match(item, kind, **fields)]

    def before(self, anchor: Event, kind: str, **fields) -> list[Event]:
        return [item for item in self.events[:self.index[id(anchor)]] if _match(item, kind, **fields)]

    def verdict(self, outcome: str, reason: str, at: Event, *proof: Event) -> Verdict:
        objectives = self.before(at, "objective")
        objective = objectives[-1].fields.get("name") if objectives else None
        if not isinstance(objective, str):
            objective = None
        self.verdict_event = at
        ordered = sorted((event for event in (*self.proof, *proof, at)
                          if self.index[id(event)] <= self.index[id(at)]),
                         key=lambda event: self.index[id(event)])
        return Verdict(outcome, reason, objective, at.t_ms, _refs(*ordered), self.eligibility, self.accounts)

    def missing(self, reason: str, *proof: Event) -> Verdict:
        return self.verdict("rig_failed", reason, self.end, *proof)

    def first(self, after: Event, kind: str, **fields) -> Event | None:
        return next(iter(self.after(after, kind, **fields)), None)

    def fresh(self, before: Event, kind: str, **fields) -> Event | None:
        matches = self.before(before, kind, **fields)
        if matches and before.t_ms - matches[-1].t_ms <= FRESH_MS:
            return matches[-1]
        return None

    def _visual_before(self, action: Event) -> Event | None:
        frame = self.fresh(action, "frame")
        if frame is None:
            return None
        capture = frame.fields.get("capture")
        if capture is not None:
            if not isinstance(capture, dict):
                return None
            lo, mid, hi = (capture.get(k) for k in ("t_mono_start", "t_mono", "t_mono_end"))
            if (not all(_number(v) for v in (lo, mid, hi)) or not lo <= mid <= hi
                    or frame.t_ms + 1000*(hi-mid) > action.t_ms
                    or action.t_ms - (frame.t_ms + 1000*(lo-mid)) > FRESH_MS):
                return None
        return frame

    def frontend(self) -> Event | None:
        frontend = next((event for event in self.events if _match(event, "start", phase="frontend", fresh=True)), None)
        if frontend is None:
            return None
        selection = self.first(frontend, "frame", selection="ENHANCED: NACHT", healthy=True)
        if selection is None:
            return None
        choose = self.first(selection, "input", action="select_map", edge="down")
        if choose is None or choose.t_ms - selection.t_ms > FRESH_MS:
            return None
        spawn = self.first(choose, "start", phase="spawn", map="nazi_zombie_prototype",
                           mode="enhanced", fresh=True)
        if spawn:
            self.proof.extend((frontend, selection, choose, spawn))
        return spawn

    def _score_at_frame(self, frame: Event, use: Event | None = None):
        """Allow independently ordered score events between frame and action."""
        score = self.before(frame, "score")
        current = self.before(use, "score") if use is not None else []
        balances = [events[-1].fields.get("balance") for events in (score, current) if events]
        value = frame.fields.get("visible_score")
        return type(value) is int and value in balances

    def _shop_proof(self, debit: Event, initial_balance: int):
        """Bind one accepted native interaction and resulting HUD to a new Use."""
        target = debit.fields["target"]
        uses = self.before(debit, "input", action="use")
        while uses and uses[-1].fields.get("edge") == "up":
            uses.pop()
        if not uses or not _new_down(uses[-1], uses[:-1]):
            return False
        use = uses[-1]
        release = self.first(use, "input", action="use")
        if (release is None or release.fields.get("edge") != "up"
                or release.t_ms - use.t_ms > USE_MS
                or id(use) in self.shop_uses or debit.t_ms - use.t_ms > USE_MS):
            return False
        frame = self._visual_before(use)
        if (frame is None or frame.fields.get("healthy") is not True
                or frame.fields.get("shop_prompt") != target
                or type(frame.fields.get("visible_score")) is not int
                or not self._score_at_frame(frame, use)
                or frame.fields["visible_score"] < PURCHASE_PRICES[target]
                or initial_balance < PURCHASE_PRICES[target]
                or not isinstance(frame.fields.get("equipped"), str)
                or not all(type(frame.fields.get(k)) is int and frame.fields[k] >= 0
                           for k in ("clip", "reserve"))):
            return False
        accepted = [event for event in self.after(use, "purchase", target=target)
                    if self.index[id(event)] <= self.index[id(debit)]]
        if len(accepted) != 1:
            return False
        next_use = next((e for e in self.after(use, "input", action="use", edge="down")), None)
        after = [e for e in self.after(debit, "frame")
                 if e.t_ms - debit.t_ms <= USE_MS and e.fields.get("healthy") is True
                 and type(e.fields.get("visible_score")) is int
                 and self._score_at_frame(e)
                 and (next_use is None or self.index[id(e)] < self.index[id(next_use)])]
        if target == "box:spin":
            # Charge and receipt are distinct; receipt is assessed later,
            # after the actual crossing has been independently established.
            after = [e for e in after if e.fields.get("shop_prompt") in
                     ("box:spinning", "box:trade")]
        else:
            weapon, kind = target.split(":")
            after = [e for e in after if e.fields.get("equipped") == weapon
                     and all(type(e.fields.get(k)) is int and e.fields[k] >= 0
                             for k in ("clip", "reserve"))]
            if kind == "ammo":
                if frame.fields.get("equipped") != weapon:
                    return False
                after = [e for e in after if e.fields["clip"] + e.fields["reserve"]
                         > frame.fields["clip"] + frame.fields["reserve"]]
            elif frame.fields.get("equipped") == weapon:
                return False
        if not after:
            return False
        self.shop_uses.add(id(use))
        self.shop_receipts[id(debit)] = {
            "before": frame.source, "use": use.source, "release": release.source, "accepted": accepted[0].source,
            "after": after[0].source, "visible_balance": frame.fields["visible_score"],
            "preselected": frame.fields["equipped"], "before_ammo": [frame.fields["clip"], frame.fields["reserve"]],
            "after_balance": after[0].fields["visible_score"],
            "after_equipped": after[0].fields.get("equipped"),
            "after_ammo": [after[0].fields.get("clip"), after[0].fields.get("reserve")],
        }
        self.proof.extend((frame, use, release, accepted[0], debit, after[0]))
        return True

    def economy(self, spawn: Event) -> tuple[Event, Event | None] | Verdict:
        scores = self.after(spawn, "score")
        if not scores or scores[0].fields.get("change") != "spawn" or scores[0].t_ms - spawn.t_ms > FRESH_MS:
            return self.missing("spawn_balance_missing", spawn)
        initial = scores[0].fields.get("balance")
        if type(initial) is not int or initial < 0:
            return self.missing("score_evidence_incomplete", scores[0])
        self.proof.append(scores[0])
        self.strict_hud = (scores[0].fields.get("economy_version") == 2
                           or any(isinstance(e.fields.get("target"), str) and e.fields["target"] in PURCHASE_PRICES
                                  for e in scores))
        if scores[0].fields.get("economy_version") == 2 and not any(
                e.fields.get("healthy") is True and type(e.fields.get("visible_score")) is int
                and e.fields["visible_score"] == initial and abs(e.t_ms - scores[0].t_ms) <= FRESH_MS
                for e in self.after(spawn, "frame")):
            return self.missing("spawn_hud_evidence_incomplete", scores[0])
        self.accounts = {"spawn": initial, "gross_income": 0, "wall_spend": 0,
                         "ammo_spend": 0, "box_spend": 0, "help_spend": 0,
                         "net_gain": 0, "balance": initial, "first_funded": None,
                         "purchases": [], "box": None,
                         "shop_notes": [{"t_ms": e.t_ms, "source": e.source, **e.fields}
                                        for e in self.after(spawn, "shop_note")]}
        balance = initial
        funded = None
        debit = None
        for event in scores[1:]:
            change, amount, observed = (event.fields.get(key) for key in ("change", "amount", "balance"))
            previous = balance
            reason = None
            if change not in ("income", "spend") or type(amount) is not int or amount <= 0 or type(observed) is not int:
                reason = "score_evidence_incomplete"
            elif (balance + amount if change == "income" else balance - amount) != observed or observed < 0:
                reason = "score_unreconciled"
            if reason:
                self.score_fault = _ScoreFault("rig_failed", reason, event)
                break
            balance = observed
            self.accounts.update(balance=balance, net_gain=balance-initial)
            self.proof.append(event)
            if change == "income":
                self.accounts["gross_income"] += amount
                if funded is None and debit is None and balance - initial >= PRICE:
                    funded = event
                    self.accounts["first_funded"] = {"balance": balance, "round": event.fields.get("round"),
                                                      "t_ms": event.t_ms}
                continue
            target = event.fields.get("target")
            if target == HELP:
                if debit is not None:
                    self.score_fault = _ScoreFault("game_assertion_failed", "help_repeated_charge", event)
                    break
                if previous - initial < PRICE:
                    return self.verdict("controller_stuck", "help_spent_before_earning", event)
                debit = event
                self.accounts["help_spend"] += amount
                if amount != PRICE:
                    self.score_fault = _ScoreFault("game_assertion_failed", "help_wrong_debit", event)
                    break
            elif isinstance(target, str) and target in PURCHASE_PRICES:
                if amount != PURCHASE_PRICES[target] or not self._shop_proof(event, previous):
                    self.score_fault = _ScoreFault("rig_failed", "shop_purchase_evidence_incomplete", event)
                    break
                if target == "box:spin":
                    if self.box_spend is not None:
                        self.score_fault = _ScoreFault("controller_stuck", "box_repeated_spin", event)
                        break
                    self.box_spend = event
                    self.accounts["box_spend"] += amount
                else:
                    if funded is not None:
                        self.score_fault = _ScoreFault("controller_stuck", "discretionary_spend_after_funding", event)
                        break
                    self.accounts["ammo_spend" if target.endswith(":ammo") else "wall_spend"] += amount
                self.accounts["purchases"].append({"target": target, "amount": amount, "t_ms": event.t_ms,
                                                    "balance": balance, "source": event.source,
                                                    **self.shop_receipts[id(event)]})
            else:
                self.score_fault = _ScoreFault("rig_failed", "spend_target_unknown", event)
                break
        if self.score_fault is not None and funded is None:
            fault = self.score_fault
            return self.missing(fault.reason, fault.event)
        if funded is None:
            if self.end.kind == "rig" and self.end.fields.get("state") == "complete":
                return self.verdict("controller_stuck", "points_not_earned", self.end)
            return self.missing("earning_evidence_incomplete")
        return funded, debit

    def _action_in_window(self, action: str, start: Event, end: Event) -> bool:
        prior = self.before(start, "input", action=action)
        return (bool(prior and prior[-1].fields.get("edge") == "down")
                or any(item.fields.get("edge") == "down" for item in self.after(start, "input", action=action)
                       if self.index[id(item)] <= self.index[id(end)]))

    def _prompt_failure(self, funded: Event, closed: Event) -> Verdict:
        positions = self.after(funded, "position", target=HELP)
        frames = self.after(funded, "frame")
        # Search sustained valid approaches. A single absent or ambiguous frame
        # cannot establish a missing prompt.
        for start in positions:
            if not _near_help(start):
                continue
            end_ms = start.t_ms + PROMPT_MS
            window = _window(positions, start.t_ms, end_ms)
            observed = _window(frames, start.t_ms, end_ms)
            if not window or not observed:
                continue
            if (not all(_near_help(item) for item in window)
                    or not all(item.fields.get("healthy") is True for item in observed)):
                continue
            # A current specific closed blocker is needed to judge the prompt.
            doors = self.after(funded, "door", blocker=HELP)
            last = [item for item in doors if item.t_ms <= start.t_ms]
            if not last or start.t_ms - last[-1].t_ms > FRESH_MS or not _closed_solid(last[-1]):
                continue
            door_window = _window(doors, start.t_ms, end_ms)
            if (not door_window
                    or not all(_closed_solid(item) for item in door_window)):
                continue
            witnessed_until = max((window[-1], door_window[-1], observed[-1]),
                                  key=lambda item: self.index[id(item)])
            score = self.before(start, "score")
            if (not score or type(score[-1].fields.get("balance")) is not int
                    or score[-1].fields["balance"] < PRICE
                    or any(type(item.fields.get("balance")) is not int or item.fields["balance"] < PRICE
                           for item in self.after(start, "score")
                           if self.index[id(item)] <= self.index[id(witnessed_until)])):
                continue
            if all(item.fields.get("help_prompt") == "none" for item in observed):
                return self.verdict("game_assertion_failed", "help_prompt_missing", witnessed_until,
                                    closed, last[-1], *door_window, *window, *observed)
            if (all(item.fields.get("help_prompt") == "1000" for item in observed)
                    and not self._action_in_window("use", start, witnessed_until)):
                return self.verdict("controller_stuck", "help_prompt_ignored", witnessed_until,
                                    closed, last[-1], *door_window, *window, *observed)
        wrong = [item for item in positions if _in_doorway(item)
                 and _within(item.fields, "along", -96, -12)
                 and _within(item.fields, "facing_error", -180, 180)
                 and not _near_help(item)]
        if (self.end.kind == "rig" and self.end.fields.get("state") == "complete"
                and wrong and wrong[-1].t_ms - wrong[0].t_ms >= PROMPT_MS
                and _dense(wrong, wrong[0].t_ms, wrong[-1].t_ms)
                and not any(_near_help(item) for item in positions)):
            witnessed = [item for item in frames if wrong[0].t_ms <= item.t_ms <= wrong[-1].t_ms]
            if (_dense(witnessed, wrong[0].t_ms, wrong[-1].t_ms)
                    and all(item.fields.get("healthy") is True and item.fields.get("help_prompt") == "none"
                            for item in witnessed)):
                return self.verdict("controller_stuck", "help_wrong_angle", wrong[-1], *wrong, *witnessed)
        return self.missing("help_purchase_evidence_incomplete", closed)

    def purchase(self, spawn: Event, funded: Event, debit: Event | None) -> tuple[Event, Event | None] | Verdict:
        doors = self.after(spawn, "door", blocker=HELP)
        closed = next((item for item in doors if _closed_solid(item)), None)
        if closed is None:
            return self.missing("help_closed_state_missing")
        if debit is None:
            return self._prompt_failure(funded, closed)
        uses = self.before(debit, "input", action="use")
        if not uses or not _new_down(uses[-1], uses[:-1]):
            prompt_failure = self._prompt_failure(funded, closed)
            if prompt_failure.outcome != "rig_failed":
                return prompt_failure
            return self.missing("help_use_missing", debit)
        use = uses[-1]
        position = self.fresh(use, "position", target=HELP)
        frame = self._visual_before(use)
        scores = self.before(use, "score")
        if (self.index[id(use)] <= self.index[id(funded)] or debit.t_ms - use.t_ms > USE_MS
                or not scores or type(scores[-1].fields.get("balance")) is not int
                or scores[-1].fields["balance"] < PRICE
                or position is None or not _near_help(position)
                or frame is None or frame.fields.get("help_prompt") != "1000"
                or frame.fields.get("healthy") is not True
                or (self.strict_hud and (type(frame.fields.get("visible_score")) is not int
                    or frame.fields["visible_score"] - self.accounts["spawn"] < PRICE
                    or not self._score_at_frame(frame, use)))
                or self.index[id(closed)] >= self.index[id(use)]):
            prompt_failure = self._prompt_failure(funded, closed)
            if prompt_failure.outcome != "rig_failed":
                return prompt_failure
            return self.missing("help_purchase_evidence_incomplete", closed, use, debit)
        door_before = self.fresh(use, "door", blocker=HELP)
        if door_before is None or not _closed_solid(door_before):
            return self.missing("help_closed_state_missing", closed)
        self.proof.extend((closed, door_before, position, frame, use, debit))
        if self.score_fault is not None and self.score_fault.event is debit:
            return self.verdict(self.score_fault.outcome, self.score_fault.reason, self.score_fault.event)
        opened = next((item for item in self.after(debit, "door", blocker=HELP)
                       if _open_clear(item) and item.t_ms - debit.t_ms <= USE_MS), None)
        return debit, opened

    def crossing(self, debit: Event, opened: Event | None) -> Event | Verdict:
        # A traversal attempt must be genuine sustained forward motion from
        # the near side, not a far-side position or unrelated opening.
        anchor = opened or debit
        positions = self.after(anchor, "position", target=HELP)
        moves = self.after(debit, "input", action="move_forward")
        for move in moves:
            prior_moves = self.before(move, "input", action="move_forward")
            if not _new_down(move, prior_moves):
                continue
            release = self.first(move, "input", action="move_forward")
            if release is not None and release.fields.get("edge") != "up":
                continue
            samples = [item for item in positions if self.index[id(item)] > self.index[id(move)]
                       and (release is None or self.index[id(item)] < self.index[id(release)])]
            if not samples or not _near_help(samples[0]) or samples[0].t_ms - move.t_ms > FRESH_MS:
                continue
            trail = [samples[0]]
            for sample in samples[1:]:
                prior = trail[-1]
                if (not _in_doorway(sample) or sample.t_ms - prior.t_ms > FRESH_MS
                        or sample.t_ms == prior.t_ms
                        or math.dist([prior.fields[key] for key in ("along", "across", "floor_delta")],
                                     [sample.fields[key] for key in ("along", "across", "floor_delta")])
                        > min(64, 8 + 0.5 * (sample.t_ms - prior.t_ms))
                        or sample.fields["along"] < prior.fields["along"] - 8):
                    break
                trail.append(sample)
                fresh_open = self.fresh(sample, "door", blocker=HELP)
                if (opened is not None and fresh_open is not None
                        and _open_clear(fresh_open)
                        and samples[0].t_ms - opened.t_ms <= FRESH_MS
                        and len(trail) >= 4
                        and any(-12 < item.fields["along"] < 12 for item in trail[1:-2])
                        and all(item.fields["along"] >= 12 for item in trail[-2:])
                        and sample.t_ms - trail[-2].t_ms >= 100
                        and all(_open_clear(item) for item in self.after(opened, "door", blocker=HELP)
                                if self.index[id(item)] <= self.index[id(sample)])):
                    self.proof.extend((opened, move, *trail, fresh_open))
                    return sample
                if (sample.t_ms - trail[0].t_ms >= CROSS_MS
                        and -16 <= sample.fields["along"] < 12
                        and all(item.fields["along"] < 12 for item in trail)
                        and all(_within(item.fields, "facing_error", -25, 25) for item in trail)):
                    solid = [item for item in self.after(debit, "door", blocker=HELP)
                             if trail[0].t_ms <= item.t_ms <= sample.t_ms]
                    # Close-range failed motion alone may be a zombie shove.
                    # Require independent solid-blocker observations throughout.
                    if (_dense(solid, trail[0].t_ms, sample.t_ms)
                            and all(item.fields.get("solid") is True for item in solid)):
                        return self.verdict("game_assertion_failed", "help_door_still_solid", sample,
                                            move, *trail, *solid)
        if opened and self.end.kind == "rig" and self.end.fields.get("state") == "complete":
            # A proven open passage with a sustained valid approach and healthy
            # capture but no forward edge is a controller stall, not lost evidence.
            doors = self.after(opened, "door", blocker=HELP)
            frames = self.after(opened, "frame")
            for start in positions:
                deadline = start.t_ms + CROSS_MS
                trail = _window(positions, start.t_ms, deadline)
                states = _window(doors, start.t_ms, deadline)
                observed = _window(frames, start.t_ms, deadline)
                if not trail or not states or not observed:
                    continue
                until = max((trail[-1], states[-1], observed[-1]), key=lambda item: self.index[id(item)])
                if (all(_near_help(item) for item in trail) and all(_open_clear(item) for item in states)
                        and all(item.fields.get("healthy") is True for item in observed)
                        and not self._action_in_window("move_forward", start, until)):
                    return self.verdict("controller_stuck", "help_traversal_not_attempted", until,
                                        opened, *trail, *states, *observed)
        return self.missing("help_crossing_evidence_incomplete", anchor)

    @staticmethod
    def _weapon_label(native):
        aliases = {"zombie_m1carbine": "carbine", "zombie_m1garand": "garand",
                   "zombie_shotgun": "trenchgun", "zombie_doublebarrel_sawed": "sawedoff",
                   "m2_flamethrower_zombie": "flamethrower", "ray_gun": "raygun"}
        return aliases.get(native, native.removeprefix("zombie_").removesuffix("_zombie"))

    @staticmethod
    def _inventory_list(event, key):
        values = event.fields.get(key)
        if isinstance(values, list) and all(isinstance(v, str) and v for v in values):
            return set(values)
        return None

    def box_receipt(self, crossed: Event) -> Verdict | None:
        debit = self.box_spend
        if debit is None:
            # Unknown is not a claim that a box opportunity was presented.
            return None
        if self.index[id(debit)] <= self.index[id(crossed)]:
            return self.verdict("controller_stuck", "box_before_help_crossing", debit)
        box = {"outcome": "unknown", "granted": None, "replaced": None, "retained": None,
               "offhand": None, "offer": None, "trade_use": None,
               **self.shop_receipts[id(debit)]}
        self.accounts["box"] = box
        offers = [frame for frame in self.after(debit, "frame")
                  if frame.t_ms - debit.t_ms <= 20000 and frame.fields.get("healthy") is True
                  and frame.fields.get("shop_prompt") == "box:trade"]
        if offers:
            box.update(offer=offers[-1].fields.get("offer"), offer_frame=offers[-1].source)
        trade_uses = []
        for use in self.after(debit, "input", action="use", edge="down"):
            if use.t_ms - debit.t_ms > 20000:
                break
            before = self._visual_before(use)
            if (before is not None and before.fields.get("healthy") is True
                    and before.fields.get("shop_prompt") == "box:trade"
                    and _new_down(use, self.before(use, "input", action="use"), requires_release=True)):
                trade_uses.append((use, before))
        gives = self.after(debit, "box_give")
        if not gives and not trade_uses:
            box["outcome"] = "not_taken"
            return None
        if len(gives) != 1 or len(trade_uses) != 1:
            return self.missing("box_trade_evidence_incomplete", debit, *gives,
                                *(use for use, _ in trade_uses))
        use, before = trade_uses[0]
        give = gives[0]
        native = give.fields.get("weapon")
        if (give.fields.get("fresh") is not True or give.fields.get("map") != "nazi_zombie_prototype"
                or not isinstance(native, str) or not native
                or self.index[id(give)] <= self.index[id(use)]
                or give.t_ms - use.t_ms > USE_MS
                or before.fields.get("equipped") != box["preselected"]
                or type(before.fields.get("visible_score")) is not int):
            return self.missing("box_trade_evidence_incomplete", before, use, give)
        box.update(trade_use=use.source, offer_frame=before.source, offer=before.fields.get("offer"))
        if (before.fields.get("offer") == "unrecognized"
                or before.fields.get("offer") is None
                and (before.fields.get("clip") != 0 or before.fields.get("reserve") != 0)):
            return self.verdict("controller_stuck", "box_unsuitable_trade", use, before)
        release = self.first(use, "input", action="use")
        if release is None or release.fields.get("edge") != "up":
            return self.missing("box_trade_release_missing", use)
        old = self.fresh(use, "inventory")
        if old is None:
            return self.missing("box_inventory_evidence_incomplete", give)
        old_primaries = self._inventory_list(old, "primaries")
        old_weapons = self._inventory_list(old, "weapons")
        if old_primaries is None or old_weapons is None:
            return self.missing("box_inventory_evidence_incomplete", old)
        for inventory in self.after(give, "inventory"):
            if inventory.t_ms - give.t_ms > USE_MS:
                break
            new_primaries = self._inventory_list(inventory, "primaries")
            new_weapons = self._inventory_list(inventory, "weapons")
            if new_primaries is None or new_weapons is None or native not in new_weapons:
                continue
            offhand = native not in new_primaries
            if offhand:
                # A repeated offhand can be an ammo grant rather than a new item.
                # In that case require an independent count increase.
                prior_counts = old.fields.get("ammo")
                new_counts = inventory.fields.get("ammo")
                prior_ammo = prior_counts.get(native) if isinstance(prior_counts, dict) else None
                new_ammo = new_counts.get(native) if isinstance(new_counts, dict) else None
                if old_primaries != new_primaries or (native in old_weapons and (
                        type(prior_ammo) is not int or type(new_ammo) is not int or new_ammo <= prior_ammo)):
                    continue
            elif native in old_primaries:
                continue
            elif len(old_primaries) >= 2 and (old_primaries - new_primaries
                    != {w for w in old_primaries if box["preselected"] in (w, self._weapon_label(w))}):
                continue
            for frame in self.after(use, "frame"):
                if (frame.t_ms < give.t_ms or frame.t_ms - give.t_ms > USE_MS
                        or frame.fields.get("healthy") is not True
                        or frame.fields.get("shop_prompt") != "none"
                        or type(frame.fields.get("visible_score")) is not int):
                    continue
                if offhand:
                    if frame.fields.get("equipped") != before.fields.get("equipped"):
                        continue
                elif (frame.fields.get("equipped") not in (native, self._weapon_label(native))
                      or not all(type(frame.fields.get(k)) is int and frame.fields[k] >= 0
                                 for k in ("clip", "reserve"))):
                    continue
                box.update(outcome="received", granted=native, offhand=offhand,
                           replaced=sorted(old_primaries - new_primaries),
                           retained=sorted(old_primaries & new_primaries),
                           trade_frame=before.source, result_frame=frame.source,
                           grant_source=give.source, inventory_before=old.source,
                           inventory_after=inventory.source)
                self.proof.extend((before, use, release, give, old, inventory, frame))
                return None
        return self.missing("box_receipt_evidence_incomplete", before, use, give, old)

    def station(self, crossed: Event) -> Verdict:
        uses = self.after(crossed, "input", action="use", edge="down")
        for use in uses:
            prior = self.before(use, "input", action="use")
            position = self.fresh(use, "position", target="arsenal")
            frame = self.fresh(use, "frame")
            if (not _new_down(use, prior, requires_release=True)
                    or position is None or not _near_arsenal(position)
                    or frame is None or frame.fields.get("panel") != "none" or frame.fields.get("healthy") is not True):
                continue
            station = self.first(use, "station", station="arsenal", event="STATION_OPEN",
                                 menu=ARSENAL, source="ui")
            release = self.first(use, "input", action="use")
            if (station is None or station.t_ms - use.t_ms > USE_MS
                    or (release is not None and self.index[id(release)] < self.index[id(station)])):
                continue
            self.proof.extend((prior[-1], position, frame, use, station))
            frames = self.after(station, "frame")
            panels = [item for item in frames if item.t_ms - station.t_ms <= PANEL_MS]
            for panel in panels:
                if panel.fields.get("panel") == ARSENAL and panel.fields.get("healthy") is True:
                    if self.end.kind != "rig" or self.end.fields.get("state") != "complete":
                        return self.missing("attempt_completion_missing", panel)
                    return self.verdict("pass", "arsenal_panel_rendered", panel)
            # A confirmed engine open followed by a full healthy capture
            # window without the correct panel is a game assertion failure.
            deadline = station.t_ms + PANEL_MS
            observed = _window(frames, station.t_ms, deadline)
            if (observed
                    and all(item.fields.get("healthy") is True
                            and isinstance(item.fields.get("panel"), str)
                            and item.fields["panel"] in OTHER_PANELS for item in observed)):
                return self.verdict("game_assertion_failed", "arsenal_panel_missing", observed[-1], *observed)
            return self.missing("arsenal_panel_evidence_incomplete", *panels)
        if self.end.kind == "rig" and self.end.fields.get("state") == "complete":
            positions = self.after(crossed, "position", target="arsenal")
            frames = self.after(crossed, "frame")
            for start in positions:
                deadline = start.t_ms + PROMPT_MS
                approach = _window(positions, start.t_ms, deadline)
                observed = _window(frames, start.t_ms, deadline)
                if not approach or not observed:
                    continue
                until = max((approach[-1], observed[-1]), key=lambda item: self.index[id(item)])
                if (all(_near_arsenal(item) for item in approach)
                        and all(item.fields.get("healthy") is True
                                and item.fields.get("station_prompt") == "arsenal"
                                and item.fields.get("panel") == "none" for item in observed)
                        and not self._action_in_window("use", start, until)):
                    return self.verdict("controller_stuck", "arsenal_prompt_ignored", until,
                                        *approach, *observed)
        return self.missing("arsenal_use_evidence_incomplete")

    def grade(self) -> Verdict:
        spawn = self.frontend()
        if spawn is None:
            return self.missing("fresh_frontend_spawn_missing")
        economy = self.economy(spawn)
        if isinstance(economy, Verdict):
            return economy
        purchase = self.purchase(spawn, *economy)
        if isinstance(purchase, Verdict):
            verdict = purchase
        else:
            crossed = self.crossing(*purchase)
            if isinstance(crossed, Verdict):
                verdict = crossed
            else:
                verdict = self.box_receipt(crossed) or self.station(crossed)
        if self.score_fault is not None and (not isinstance(purchase, Verdict)
                                             or self.score_fault.outcome != "game_assertion_failed"):
            fault_event = self.score_fault.event
            if verdict.outcome == "pass" or self.index[id(fault_event)] < self.index[id(self.verdict_event)]:
                return self.verdict(self.score_fault.outcome, self.score_fault.reason, self.score_fault.event)
        return verdict


def grade_attempt(manifest_path: str | Path) -> Verdict:
    """Grade a copied manifest; malformed/missing evidence yields rig_failed."""
    path = Path(manifest_path)
    try:
        manifest, events = _load_attempt(path)
    except (OSError, ValueError, UnicodeError):
        return Verdict("rig_failed", "invalid_attempt_evidence", None, None, (str(path),),
                       Eligibility(False, "missing_audit", (str(path),)))
    eligibility = _eligibility(manifest["settings"], events)
    if eligibility.eligible and any(e.kind == "audit" and e.fields.get("owner") == "combat" for e in events):
        from waw_harness.playerbot_combat import GUIDANCE_VERSIONS

        guidance = manifest.get("guidance")
        required = {"aim_source", "reaction_delay_ms", "aim_error_sd_deg", "error_distribution",
                    "seed", "combat_controller_version", "combat_probe_version", "calibration_digest"}
        if (not isinstance(guidance, dict) or not required <= guidance.keys()
                or guidance["aim_source"] != "engine_guided"
                or guidance["calibration_digest"] != manifest["calibration_id"]
                or type(guidance["reaction_delay_ms"]) is not int
                or not 0 <= guidance["reaction_delay_ms"] <= 3000
                or type(guidance["aim_error_sd_deg"]) not in (int, float)
                or not math.isfinite(guidance["aim_error_sd_deg"]) or not 0 <= guidance["aim_error_sd_deg"] <= 20
                or guidance["error_distribution"] != "independent_normal_per_acquisition"
                or type(guidance["combat_controller_version"]) is not int
                or type(guidance["combat_probe_version"]) is not int
                or (guidance["combat_controller_version"], guidance["combat_probe_version"]) not in GUIDANCE_VERSIONS
                or type(guidance["seed"]) is not int):
            eligibility = Eligibility(False, "missing_guided_provenance", ("attempt.json#guidance",))
    terminal = next((event for event in events if event.kind in ("death", "script_error")
                     or (event.kind == "rig" and event.fields.get("state") == "failed")), None)
    if terminal is not None:
        # Stop the physical route at the first terminal observation; subsequent
        # frames, charges and logs cannot retroactively change that outcome.
        events = events[:next(i for i, event in enumerate(events) if event is terminal) + 1]
    grader = _Route(events, eligibility)
    verdict = grader.grade()
    if terminal is not None and grader.verdict_event is terminal:
        if terminal.kind == "death":
            return grader.verdict("player_died", "player_died", terminal)
        if terminal.kind == "script_error":
            message = terminal.fields.get("message")
            if isinstance(message, str) and message.strip():
                return grader.verdict("game_assertion_failed", "script_error", terminal)
            return grader.verdict("rig_failed", "script_error_evidence_incomplete", terminal)
        return grader.verdict("rig_failed", "rig_failure", terminal)
    return verdict
