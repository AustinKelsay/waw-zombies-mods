"""End-of-game evidence writer for the guided Player Bot take (#289).

Extracted from ``tests/scenarios/playerbot_guided_integration.py`` (no behaviour change in the JSON
written): the shop, survival and report payloads, the evidence files, and the report checks. A
live take saves its results through this module, so it is covered offline by
``tests/test_playerbot_evidence_writer.py`` with realistic state, including a real ``RoundLull``.

Each file is written on its own: a payload that cannot be serialised is recorded in
``evidence-errors.json`` and never stops the other files (take 9 crashed while saving survival.json).
"""
from __future__ import annotations

import collections
import json
from pathlib import Path

from .playerbot_kite_engine import ENGINE_SOURCE

ERRORS_FILE = "evidence-errors.json"


def engine_kite_record(entry) -> dict:
    """One pressed engine-guided piece: what it was, where it pointed and what it was predicted to gain (#289)."""
    plan = entry["engine"]
    return {"maneuver": entry["movement"], "kite_source": ENGINE_SOURCE, "key": plan["key"],
            "heading_deg": plan["heading_deg"], "relative_heading_deg": plan["relative_heading_deg"],
            "gain_units": plan["gain_units"], "trigger": plan["trigger"],
            "round": entry.get("round"), "decision_at": entry.get("decision_at")}


def shop_evidence(*, enabled, spawn_balance, name_labels, prompt_labels, wall_cues, ticks,
                  dispatched_use, journal, spawn_approach, purchase_corroboration, ocr_informational=None) -> dict:
    """The shop.json payload. ``name_labels`` and ``prompt_labels`` are the sorted exemplar labels in use.

    ``ocr_informational`` (clip and reserve readings) is evidence only: no decision reads it.
    """
    evidence = {
        "enabled": enabled,
        "spawn_balance": spawn_balance,
        "exemplar_labels": {"name": list(name_labels), "prompt": list(prompt_labels)},
        "wall_cues": wall_cues,
        "ticks": ticks,
        "dispatched_use": dispatched_use,
        "purchases": [entry for entry in journal if entry.get("reason") == "wall_hud_confirmed"],
        "journal": journal,
    }
    evidence["spawn_approach"] = spawn_approach
    evidence["purchase_corroboration"] = purchase_corroboration
    evidence["dispatched_use"] = dispatched_use
    evidence["ocr_informational"] = dict(ocr_informational or {})
    return evidence


def survival_evidence(*, pilot, resupply_log, resupply_pending, repair_log, repair_frames, track,
                      scene_status, spawn_gun_tries, run_s) -> dict:
    """The survival.json payload for a survival take.

    ``pilot`` exposes ``lull``, ``navigation_trips`` (one record per engine-guided navigation, aborts
    included, #372), ``repair_trips`` (each carrying its own ``navigation`` block) and ``finished()``.
    """
    return {
        "resupply_trips": resupply_log,
        "resupply_pending": resupply_pending,
        "navigation_trips": pilot.navigation_trips,
        "repair": repair_log,
        "repair_trips": pilot.repair_trips,
        "repair_frames": repair_frames,
        "lull": {"wave_active": pilot.lull.wave_active, "cleared_at": pilot.lull.cleared_at},
        # Landmark kites and emergency pieces only: an engine plan (#289 take 19) is listed in engine_kites, never here.
        "kite_decisions": [e.get("movement") for e in track if e.get("movement") and e.get("engine") is None],
        "engine_kites": [engine_kite_record(e) for e in track
                         if e.get("kite_source") == ENGINE_SOURCE and e.get("movement_dispatched")],
        "engine_gates": dict(collections.Counter(e.get("engine_gate") for e in track if e.get("engine_gate"))),
        "advance_gates": dict(collections.Counter(e.get("advance_gate") for e in track if e.get("advance_gate"))),
        "emergency_gates": dict(collections.Counter(e.get("emergency_gate") for e in track if e.get("emergency_gate"))),
        "scene_status": dict(scene_status),
        "spawn_gun_tries": spawn_gun_tries,
        "run_s": run_s,
        "finished": pilot.finished(),
    }


def report_checks(report, *, continuity, motion, recoveries, shop_evidence=None) -> list[tuple[str, bool, str]]:
    """The live-take checks as ``(name, passed, detail)``, in the order the scenario reports them."""
    checks = [
        ("real_shots", report["shots"] > 0, ""),
        ("real_hit_awards", report["hit_awards"] > 0, ""),
        ("real_kills", report["kills"] > 0, ""),
        ("real_reload", report["reload_completions"] > 0, ""),
        ("close_knife_attempt", report["knife_attempts"] > 0, ""),
        ("combat_displacement_and_recovery", any(row["passed"] for row in recoveries), ""),
        ("single_match_continuity", continuity["passed"], ""),
        ("motion_envelope", motion["passed"], ""),
        ("walk_reload_overlap",
         motion["maneuver_dwell"].get("reload_walk", {}).get("reload_overlap_s", 0) > 0, ""),
        ("shot_notification_pose",
         report["angular_error_denominator"] == report["shots"] and report["shots"] > 0, ""),
    ]
    return checks


def write_evidence_files(directory, files, *, filename=ERRORS_FILE) -> dict:
    """Write each ``name -> payload`` as strict JSON under ``directory``, isolated per file.

    A payload that cannot be serialised (NaN, a non-JSON object, a circular reference) is skipped and its
    error recorded under ``filename``; the other files are still written. Returns the errors written.
    """
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    errors = {}
    for name, payload in files.items():
        try:
            text = json.dumps(payload, indent=2, allow_nan=False)
        except (TypeError, ValueError, RecursionError) as exc:
            errors[name] = f"{type(exc).__name__}: {exc}"
            continue
        (directory / name).write_text(text)
    if errors:
        (directory / filename).write_text(json.dumps(errors, indent=2, allow_nan=False, default=str))
    return errors
