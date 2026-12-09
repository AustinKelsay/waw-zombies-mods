"""Private post-run verdicts for the integrated Player Bot diagnostic.

The rendered route never receives these pose, event or input measurements.
"""
from __future__ import annotations

import math

# A combat pose counts as fresh at a loss only within this window (recovery_verdict).
FRESH_POSE_S = .5
# The search walk is a bounded burst with no combat pose. Shorter than the freshness window, so a loss
# during the burst is still measured from the combat tick that preceded it (#319 take 1 attempt 2).
WALK_BURST_S = .4


def current_loss(scene):
    """Start of the trailing unrecognised run, or None while the facade shows.

    A search that never reacquired leaves its old loss stamp behind, so the
    sequence-exit fallback must re-derive the episode it is actually in.
    """
    if not scene or scene[-1]["recognized"]:
        return None
    start = scene[-1]["at"]
    for entry in reversed(scene):
        if entry["recognized"]:
            break
        start = entry["at"]
    return start


def match_continuity(track, terminal_events):
    """A native restart can reset game time without a fresh log epoch.

    An uncut clip alone is not proof that combat, recovery, and interaction
    occurred in the same Solo match. Never certify across terminal events.
    """
    samples = [r for r in track if r.get("sample")]
    regressions, transitions = [], []
    for a, b in zip(samples, samples[1:]):
        before, after = a["sample"], b["sample"]
        if (before["epoch"], before.get("generation")) != (after["epoch"], after.get("generation")):
            transitions.append({"at": b["decision_at"], "before": before["epoch"], "after": after["epoch"]})
        elif after["engine_ms"] < before["engine_ms"]:
            regressions.append({"at": b["decision_at"], "before_ms": before["engine_ms"],
                                "after_ms": after["engine_ms"]})
    return {"sample_count": len(samples), "terminal_events": terminal_events,
            "clock_regressions": regressions, "identity_transitions": transitions,
            "passed": bool(len(samples) >= 2 and not terminal_events and not regressions and not transitions)}


def recovery_verdict(track, shot_brackets, attempts, scene, audit_records):
    """Require a witnessed shot, recent displacement, loss, search and recovery."""
    witnessed = [b["observed_by_host"] for b in shot_brackets if b.get("observed_by_host") is not None]
    first_shot = min(witnessed, default=None)
    samples = [r for r in track if r.get("sample")]
    route_edges = [edge for r in audit_records if r["kind"] == "maneuver_dispatched"
                   for edge in r.get("input", [])]
    evidence = []
    for attempt in attempts:
        lost, search, recovered = (attempt.get(k) for k in ("loss_at", "search_started", "reacquired_at"))
        prior_seen = max((s["at"] for s in scene if s["recognized"] and lost is not None and s["at"] < lost),
                         default=None)
        recent = [r for r in samples if first_shot is not None and lost is not None
                  and max(first_shot, lost-5) <= r["decision_at"] <= lost]
        displacement = max((math.dist(recent[0]["sample"]["eye"][:2], r["sample"]["eye"][:2])
                            for r in recent), default=0) if recent else 0
        fresh_pose = bool(recent and lost - recent[-1]["decision_at"] < FRESH_POSE_S)
        deliberate = bool(search is not None and recovered is not None and any(
            search <= edge[0] < recovered and (edge[1] == "move_relative" or
               edge[1] == "key_down" and edge[2] in {"w", "a", "s", "d"}) for edge in route_edges))
        fresh_recovery = any(s["at"] == recovered and s["recognized"] and s["phase"] == "recovery" for s in scene)
        lost_frame = any(s["at"] == lost and not s["recognized"] for s in scene)
        passed = bool(first_shot is not None and lost is not None and search is not None and recovered is not None
                      and first_shot <= lost <= search < recovered and prior_seen is not None
                      and lost-prior_seen < 1 and lost_frame and fresh_pose and displacement > 5 and deliberate and fresh_recovery)
        evidence.append({**attempt, "prior_recognized_at": prior_seen, "first_shot_observed_at": first_shot,
                         "recent_post_shot_horizontal_excursion": displacement,
                         "fresh_pose_at_loss": fresh_pose, "deliberate_search_input": deliberate,
                         "fresh_recovery_frame": fresh_recovery, "passed": passed})
    return evidence


def station_arbitration_verdict(windows, opens, audit_records, combat_track):
    """Correlate actual Use, native open and blocked combat inside one interval."""
    blocked = [r["at"] for r in audit_records if r["kind"] == "combat_arbitration"
               and r.get("phase") == "station" and r.get("blocked") and r.get("at") is not None]
    combat_edges = [edge for r in combat_track for edge in r.get("input", [])]
    evidence = []
    for window in windows:
        down = [edge[0] for edge in window["input"] if tuple(edge[1:]) == ("key_down", "f")]
        up = [edge[0] for edge in window["input"] if tuple(edge[1:]) == ("key_up", "f")]
        correlated = [e for e in opens if window["before_offset"] <= e["source_offset"] < window["after_offset"]]
        interfering = [edge for edge in combat_edges if window["started"] <= edge[0] <= window["ended"]]
        passed = bool(len(down) == len(up) == 1 and down[0] < up[0] and correlated and not interfering
                      and any(window["started"] <= at <= down[0] for at in blocked)
                      and any(up[0] <= at <= window["ended"] for at in blocked))
        evidence.append({**window, "native_opens": correlated, "combat_edges": interfering, "passed": passed})
    return evidence


def measure_maneuver_dwell(audit_records):
    """Actual movement and walk/reload overlap per named maneuver dispatch."""
    reports = {}
    for record in audit_records:
        if record["kind"] != "maneuver_dispatched":
            continue
        name = record["maneuver"]
        report = reports.setdefault(name, {"ticks": 0, "moving_s": 0., "reload_overlap_s": 0., "look_packets": 0})
        report["ticks"] += 1
        held = set()
        last = None
        for at, operation, control in record.get("input", []):
            if last is not None:
                elapsed = max(0., at-last)
                if held & {"w", "a", "s", "d"}:
                    report["moving_s"] += elapsed
                    if "r" in held:
                        report["reload_overlap_s"] += elapsed
            if operation == "move_relative":
                report["look_packets"] += 1
            elif operation == "key_down":
                held.add(control)
            elif operation == "key_up":
                held.discard(control)
            last = at
    return reports


def engine_weapons_corroborate(weapons, gun) -> bool:
    """Private evidence only: the engine's own weapon list holds ``gun`` as an exact name.

    The probe reports the list as comma-separated text (``-`` when empty). This verdict
    corroborates a HUD-confirmed purchase after the take; the bot never reads it to decide.
    """
    if isinstance(weapons, str):
        names = [name.strip() for name in weapons.split(",")]
    elif isinstance(weapons, (list, tuple)):
        names = [str(name).strip() for name in weapons]
    else:
        return False
    return gun in names


def purchase_corroborated(purchases, corroboration, gun="kar98k") -> bool:
    """A HUD-confirmed purchase counts when a private engine weapon list, recorded at a HUD
    confirmation, holds ``gun``. Evidence only: the rendered debit decides the purchase."""
    return bool(purchases) and any(engine_weapons_corroborate(entry.get("engine_weapons_private"), gun)
                                   for entry in corroboration)
