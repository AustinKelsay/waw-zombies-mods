"""Independent survival and firearm-accuracy Grader for the Enhanced Nacht Player Bot (#289).

Pure logic over private observations and the attempt journal. Nothing here
sends input, reads frames or feeds a decision: the verdicts are evidence for
the Grader only. Eligibility (aided or unknown settings, audit integrity) is
reused from ``playerbot_grader`` rather than restated here.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .logtail import parse_event_line
from .playerbot_grader import Event, Eligibility, _eligibility, _load_attempt

ACCURACY_MIN_SHOTS = 20
# 2/5 == 40 %. Compared as integers so 8 of 20 passes and 7 of 20 fails exactly.
ACCURACY_RATE_NUM, ACCURACY_RATE_DEN = 2, 5
# An ordinary bullet award belongs to a shot whose notification precedes it by at most this long.
SHOT_WINDOW_MS = 150
FIRST_ROUND = 1
TARGET_ROUND = 6
KNIFE_MODS = frozenset({"MOD_MELEE"})
BULLET_EVENTS = frozenset({"damage", "death"})


@dataclass(frozen=True)
class AccuracyReport:
    numerator: int
    denominator: int
    ambiguous_shots: tuple[int, ...]
    raw_awards: int
    kills: int
    repeated_hits: int
    unrelated_awards: int
    excluded_knife_awards: int
    verdict: str


@dataclass(frozen=True)
class SurvivalVerdict:
    eligible: bool
    outcome: str
    reason: str
    last_round: int | None
    t_ms: float | None
    proof: tuple[str, ...]


def _int(value, *, low=0):
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number >= low else None


def _empty(verdict: str, *, ambiguous=(), **counts) -> AccuracyReport:
    base = dict(numerator=0, denominator=0, raw_awards=0, kills=0, repeated_hits=0,
                unrelated_awards=0, excluded_knife_awards=0)
    base.update(counts)
    return AccuracyReport(ambiguous_shots=tuple(ambiguous), verdict=verdict, **base)


def grade_accuracy(records, *, first_t, last_t, epoch, window_ms=SHOT_WINDOW_MS) -> AccuracyReport:
    """Shot-attributed firearm accuracy over ``[first_t, last_t)`` for one match epoch.

    ``records`` are the recorded ``COMBAT_SHOT`` and ``COMBAT_SCORE`` rows (other
    families are ignored). The denominator is every distinct native ``weapon_fired``
    shot in the window, knife shots excluded. A bullet award counts for a shot
    only when exactly one shot's window holds it; an award inside two windows
    makes both shots ambiguous, and an ambiguous shot earns no credit while
    staying in the denominator. A shot is credited once however many bullet
    awards it draws; knife awards and non-bullet awards are never credited.
    """
    if first_t is None or last_t is None:
        return _empty("unattributable")
    first_t, last_t = int(first_t), int(last_t)
    shots = {}
    for record in records:
        if record.get("event_type") != "COMBAT_SHOT" or _int(record.get("epoch")) != epoch:
            continue
        shot_id = _int(record.get("shot"), low=1)
        when = _int(record.get("t"))
        if shot_id is None or when is None:
            raise ValueError("Malformed weapon_fired shot record")
        if shot_id in shots:
            raise ValueError("Duplicate weapon_fired shot identifier")
        shots[shot_id] = (when, str(record.get("weapon", "")))
    counted = {sid: when for sid, (when, weapon) in shots.items()
               if not weapon.lower().startswith("knife") and first_t <= when < last_t}

    raw_awards = kills = excluded_knife = unrelated = 0
    bullets = []
    for record in records:
        if record.get("event_type") != "COMBAT_SCORE" or _int(record.get("epoch")) != epoch:
            continue
        when = _int(record.get("t"))
        event, mod = str(record.get("event", "")), str(record.get("mod", ""))
        if when is None:
            raise ValueError("Malformed combat award record")
        if not first_t <= when < last_t + window_ms:
            continue
        raw_awards += 1
        kills += event == "death"
        if mod in KNIFE_MODS:
            excluded_knife += 1
        elif event in BULLET_EVENTS and mod.endswith("_BULLET"):
            bullets.append(when)
        else:
            unrelated += 1

    attributed = {sid: [] for sid in counted}
    ambiguous = set()
    for when in bullets:
        holders = [sid for sid, shot_t in counted.items() if 0 <= when - shot_t <= window_ms]
        if not holders:
            unrelated += 1
        elif len(holders) > 1:
            ambiguous.update(holders)
        else:
            attributed[holders[0]].append(when)

    numerator = repeated = 0
    for sid, awards in attributed.items():
        if sid in ambiguous or not awards:
            continue
        numerator += 1
        repeated += len(awards) - 1
    denominator = len(counted)
    if denominator < ACCURACY_MIN_SHOTS:
        verdict = "insufficient_shots"
    elif numerator * ACCURACY_RATE_DEN >= denominator * ACCURACY_RATE_NUM:
        verdict = "pass"
    else:
        verdict = "fail"
    return AccuracyReport(numerator=numerator, denominator=denominator,
                          ambiguous_shots=tuple(sorted(ambiguous)), raw_awards=raw_awards,
                          kills=kills, repeated_hits=repeated, unrelated_awards=unrelated,
                          excluded_knife_awards=excluded_knife, verdict=verdict)


def _round_number(event: Event):
    if event.kind != "raw_log":
        return None
    parsed = parse_event_line(str(event.fields.get("line", "")))
    if parsed is None or not parsed.matches("BZ_EVENT", "ROUND_START"):
        return None
    return _int(parsed.fields.get("round"), low=1)


def _is_game_over(event: Event) -> bool:
    if event.kind != "raw_log":
        return False
    parsed = parse_event_line(str(event.fields.get("line", "")))
    return parsed is not None and parsed.matches("BZ_EVENT", "END_GAME")


def _verdict(eligible, outcome, reason, round_reached, event=None, proof=()):
    t = event.t_ms if event is not None else None
    return SurvivalVerdict(eligible, outcome, reason, round_reached, t,
                           (*proof, *((event.source,) if event is not None else ())))


def _after_pass(event: Event):
    """Only faults that invalidate the whole recording can overturn a round-6 pass."""
    if event.kind == "start" and event.fields.get("phase") == "spawn":
        return "restart", "spawn_after_round_six"
    if event.kind == "rig" and event.fields.get("state") == "failed":
        return "rig_failed", event.fields.get("reason", "rig_failure")
    if event.kind == "script_error":
        return "game_assertion_failed", "script_error"
    return None


def grade_survival(events, eligibility: Eligibility) -> SurvivalVerdict:
    """Walk the journal in order to the first terminal observation.

    Passes only on ``ROUND_START round=6`` after a single round-1 spawn, with
    ordinal natural progression and no death, restart, game over, script error
    or rig fault anywhere in the recording. Death outranks a later timeout.
    """
    if not eligibility.eligible:
        return _verdict(False, "ineligible", eligibility.reason, None, proof=eligibility.proof)
    spawns = 0
    last_round = 0
    passed = None
    for event in events:
        if passed is not None:
            after = _after_pass(event)
            if after is not None:
                return _verdict(True, after[0], after[1], TARGET_ROUND, event)
            continue
        number = _round_number(event)
        if number is not None:
            expected = last_round + 1
            if number < expected:
                return _verdict(True, "restart", "round_clock_regressed", last_round, event)
            if number > expected:
                return _verdict(True, "missing_round_evidence", f"round_{expected}_not_witnessed",
                                last_round, event)
            if number == FIRST_ROUND and spawns != 1:
                return _verdict(True, "missing_round_evidence", "no_single_round_one_spawn", None, event)
            last_round = number
            if number == TARGET_ROUND:
                passed = event
            continue
        if event.kind == "start" and event.fields.get("phase") == "spawn":
            spawns += 1
            if spawns > 1:
                return _verdict(True, "restart", "second_spawn", last_round, event)
        elif event.kind == "death":
            return _verdict(True, "player_died", "player_died", last_round, event)
        elif event.kind == "script_error":
            return _verdict(True, "game_assertion_failed", "script_error", last_round, event)
        elif event.kind == "rig" and event.fields.get("state") == "failed":
            return _verdict(True, "rig_failed", event.fields.get("reason", "rig_failure"), last_round, event)
        elif event.kind == "timeout":
            return _verdict(True, "timeout", str(event.fields.get("reason", "timeout")), last_round, event)
        elif _is_game_over(event):
            return _verdict(True, "game_over", "end_game_before_round_six", last_round, event)
    if passed is not None:
        return _verdict(True, "pass", "round_6_reached", TARGET_ROUND, passed)
    if last_round == 0:
        return _verdict(True, "missing_round_evidence", "no_round_evidence", None)
    return _verdict(True, "missing_round_evidence", f"stopped_after_round_{last_round}", last_round)


def grade_survival_attempt(manifest_path: str | Path) -> SurvivalVerdict:
    """Grade a copied attempt manifest; unreadable or malformed evidence is ``rig_failed``."""
    path = Path(manifest_path)
    try:
        manifest, events = _load_attempt(path)
    except (OSError, ValueError, UnicodeError):
        return SurvivalVerdict(False, "rig_failed", "invalid_attempt_evidence", None, None, (str(path),))
    return grade_survival(events, _eligibility(manifest["settings"], events))
