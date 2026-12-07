"""Explicit leased test-only combat QA diagnostic, outside any route cohort."""
import json
import os
from dataclasses import asdict
from pathlib import Path
import time

import _common as common
from waw_harness.playerbot_calibration import effective_settings
from waw_harness.playerbot_combat import COMBAT_EVIDENCE_EVENTS, AimSettings, CombatPolicy, CombatDecision, dispatch_combat, sample_game
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="playerbot_combat_diagnostic",
    title="Player Bot: real engine-guided shot, award and reload (#250)",
    map_name="nazi_zombie_prototype", dvars=common.ENHANCED_DVARS,
    launch_cmd="+map", fresh_boot=True, explicit_only=True, guided_diagnostic=True, tiers=(), timeout_s=180,
)


def run(ctx):
    root = Path(os.environ["WAW_COMBAT_CALIBRATION_ROOT"])
    artifact = ctx.evidence.ensure() / "combat-diagnostic.json"
    settings = AimSettings()
    report = {"guidance": ctx.evidence.meta["guidance"], "samples": [], "events": [], "input": []}
    cursor = ctx.tail.cursor()
    input_cursor = len(ctx.input.log)
    start = time.monotonic()
    try:
        # Enhanced FOV may be set after the initial spawn callback.
        time.sleep(2)
        policy, guidance = CombatPolicy.calibrated(settings, root, effective_settings(ctx))
        if guidance != report["guidance"]:
            raise ValueError("In-game calibration differs from launch selection")
        shot_clip = None
        pending_reload = False
        reload_sent = False
        reload_observed = False
        shots = []
        awards = []
        while time.monotonic()-start < 110 and not reload_observed:
            if not ctx.session.alive() or not ctx.input.is_focused(ctx.window):
                break
            sample = sample_game(ctx)
            if sample is None:
                policy.reset()
                continue
            now = time.monotonic()
            ctx.tail.poll()
            shots = ctx.tail.events_since(cursor, family="BZT", event_type="COMBAT_SHOT")
            awards = ctx.tail.events_since(cursor, family="BZT", event_type="COMBAT_SCORE")
            if (shots and shot_clip is not None and sample.clip < shot_clip and sample.stock > 0
                    and (awards or len(shots) >= 8 or sample.clip == 0)):
                pending_reload = True
            if pending_reload and not reload_sent:
                decision = CombatDecision("reload")
            elif reload_sent:
                decision = CombatDecision()
                reload_observed = sample.clip >= shot_clip
            else:
                decision = policy.decide(sample, now=now, enabled=True)
            if decision.action == "fire" and shot_clip is None:
                shot_clip = sample.clip
            allowed = lambda: (ctx.session.owns_prefix and ctx.input.is_focused(ctx.window)
                               and 0 <= time.monotonic()-sample.started <= .5)
            sent = dispatch_combat(ctx.input, decision, allowed=allowed)
            if pending_reload and decision.action == "reload" and sent:
                reload_sent = True
            report["samples"].append({"sample": asdict(sample), "decision": asdict(decision),
                                      "dispatched": sent, "host_ms": (now-start)*1000})
            time.sleep(.03)
        ctx.check("real_shot", bool(shots), f"{len(shots)} engine weapon_fired events")
        ctx.check("stock_award", bool(awards), f"{len(awards)} observed stock awards")
        ctx.check("reload_observed", reload_observed, f"reload sent={reload_sent}; clip restoration={reload_observed}")
    finally:
        ctx.input.release_all()
        ctx.tail.poll()
        report["events"] = [e.raw for e in ctx.tail.events_since(cursor, family="BZT")
                            if e.event_type in COMBAT_EVIDENCE_EVENTS]
        report["input"] = ctx.input.log[input_cursor:]
        artifact.write_text(json.dumps(report, indent=2, allow_nan=False))
